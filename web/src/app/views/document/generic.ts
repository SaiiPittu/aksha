// The generic expander: any artifact content → a block document, with no per-kind spec.
//
// Shape testers recognise what the agents repeat (cites, unknowns, labelled claims,
// statuses, counsel questions, sourced values, record lists, refs, file paths, dates) and
// the expander orders the result so the decision-relevant facts come first: the verdict or
// status, then callouts (counsel questions, conflicts, flags, absences), then summaries, then
// lists, then everything else. Kind hints are keyed on the part of the kind after the first
// dot (`matrix`, `packet`), so `research.matrix` and `research_agent.matrix` read the same,
// and they only choose order and titles. A kind with a view spec is expanded on the server
// (server.ts); this expander then renders only the top-level keys the spec left unbound.

import { humanize, enumLabel, isKnownEnum } from "./labels"
import type { ArtifactMeta, Block, Cite, EntryLineBlock, Inline, TableBlock, Tone } from "./types"

type Obj = Record<string, unknown>
const isObj = (v: unknown): v is Obj => !!v && typeof v === "object" && !Array.isArray(v)
const isStr = (v: unknown): v is string => typeof v === "string"
const isScalar = (v: unknown) => v == null || ["string", "number", "boolean"].includes(typeof v)
const esc = (k: string) => k.replace(/~/g, "~0").replace(/\//g, "~1")
const at = (p: string, k: string | number) => `${p}/${esc(String(k))}`

export const REF_RE = /^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*(?:\/[^\s@]+)?@v\d+$/
const allDates = (v: Obj) => Object.values(v).length >= 2 && Object.values(v).every((x) => isStr(x) && DATE_RE.test(x))
const DATE_RE = /^\d{4}-\d{2}-\d{2}(?:T[\d:.]+Z?)?$/
const FILE_RE = /^input\/[^\s]+\.[A-Za-z0-9]{1,5}$/
const ENUM_RE = /^[a-z]+(?:_[a-z]+)+$/

/** The part of the kind after the first dot: "research_agent.matrix" → "matrix". */
export const kindSuffix = (kind: string) => (kind.includes(".") ? kind.slice(kind.indexOf(".") + 1) : kind)

// ---- kind hints (by suffix): a title, and which top-level keys lead -----------------------

const TITLES: Record<string, string> = {
  scope: "Research brief", competitors: "Competitors found", needs: "What customers say", matrix: "Competitor matrix",
  findings: "Findings", tests: "What to test next", portfolio: "Plan for this run", extraction: "What the notes say",
  prior_art: "Prior art", comparison: "Invention against prior-art families", recommendation: "Recommendation",
  table: "Candidates and next actions", selection: "Your choice", packet: "Counsel-review packet", handoff: "Delivery",
  triage: "Invention candidates", priority: "Priority for counsel", counsel_note: "Counsel note", directive: "Supervisor directive",
  round: "Portfolio round",
}
/** Keys that lead the body, in order, after the callouts. */
const LEAD: Record<string, string[]> = {
  scope: ["segment", "geography", "plan", "boundary", "dimensions", "themes", "asked"],
  competitors: ["companies"], profile: ["prices", "price_notes", "cells"], matrix: ["rows"], needs: ["sample", "needs"],
  findings: ["findings", "unknowns"], tests: ["tests"], recommendation: ["why", "would_change_if", "risks", "business_importance"],
  extraction: ["implementation", "business_priority", "conception", "mechanism", "contributors", "disclosures", "missing_documents"],
  packet: ["sections"], form: ["fields"], table: ["rows"], triage: ["candidates"], counsel_note: ["points", "priority"],
  portfolio: ["plan", "candidates", "notes"], prior_art: ["comparison", "families", "publications"], comparison: ["cells"],
}
/** Headings for a top-level list, where the key alone reads poorly ("" = no heading). */
const KEY_TITLES: Record<string, Record<string, string>> = {
  matrix: { rows: "Companies" }, table: { rows: "Candidates" }, profile: { cells: "By dimension", prices: "Pricing" },
  findings: { findings: "", unknowns: "Still unknown" }, tests: { tests: "" }, triage: { candidates: "" }, form: { fields: "" },
  needs: { needs: "Needs" }, competitors: { companies: "" },
}
/** Keys that close the document. */
const TAIL = ["based_on", "inputs", "coverage", "unread", "hits", "excluded", "template_version", "checked"]
/** Keys the header already shows. */
const HEADER_KEYS = ["key", "name"]

/** Finding ids start with what they are about (fake runs); the order puts the riskiest first. */
const FINDING_GROUPS: [string, string][] = [
  ["instruction-like", "Flagged page content"], ["price-conflict", "Price conflicts"], ["claim-vs-fact", "Claims against specifications"],
  ["same-company", "Same company"], ["price-range", "Price ranges as listed"], ["need", "Customer needs"],
]

/** Keys whose value names a record, so they title a card or lead a table row. */
const NAME_KEYS = ["company", "canonical", "name", "title", "need", "hypothesis", "item", "code", "candidate", "element", "id", "field", "family", "person_id", "key"]

// ---- the expander -------------------------------------------------------------------------

interface Ctx {
  suffix: string
  cites: Map<string, { n: number; recordId?: string; quote?: string; form?: string; target?: string }>
  counsel: { text: string; where?: string; form?: string }[]
  consumed: Set<string>
  /** The content's own column order (`columns: [...]`), when it has one. */
  columns?: string[]
  /** The object a value sits in, for joins inside it (a grid's closest families). */
  siblings?: Obj
  /** Texts already shown as a note, so a part that only repeats one is left out. */
  shown: Set<string>
}

type Row = { label: string; value: Inline[]; pointer?: string }

/** `x` with `pointer` set, when there is one (absent keys keep the blocks' shape small). */
const withPointer = <T extends object>(x: T, pointer: string | undefined): T => (pointer ? { ...x, pointer } : x)

/** The pointer of the value a person sees for `v` at `p`: a sourced value's own value (or
 *  statement), else `v` itself. None for a cite or a quote from a file (a source, not a
 *  value), and none for the content root. */
export function valuePointer(v: unknown, p: string): string | undefined {
  if (!p || isCiteObj(v) || fileQuoteOf(v)) return undefined
  const s = sourcedOf(v)
  if (s) return s.value != null ? at(p, "value") : isStr(s.statement) ? at(p, "statement") : undefined
  return p
}

/** Content plus what the read response says about it → blocks, header first. */
export function expandGeneric(content: unknown, meta: ArtifactMeta): Block[] {
  const suffix = kindSuffix(meta.kind)
  const ctx: Ctx = { suffix, cites: new Map(), counsel: [], consumed: new Set(), shown: new Set() }
  for (const c of meta.citations ?? []) if (c.pointer) ctx.cites.set(c.pointer, { n: c.n, recordId: c.recordId, quote: c.quote, form: c.form, target: c.target })
  const blocks: Block[] = [header(content, meta, suffix)]
  if (!isObj(content)) {
    blocks.push(...valueBlocks("content", content, "", ctx, 0))
    return blocks
  }
  collectCounsel(content, "", ctx, undefined, undefined)
  blocks.push(...topLevel(content, ctx), { type: "raw_hint", pointer: "" })
  return blocks
}

/** The document header for an artifact; `title` (a view spec's) replaces the kind's title. */
export function docHeader(content: unknown, meta: ArtifactMeta, title?: string): Block {
  const h = header(content, meta, kindSuffix(meta.kind))
  return title && h.type === "doc_header" ? { ...h, title } : h
}

function header(content: unknown, meta: ArtifactMeta, suffix: string): Block {
  const c = isObj(content) ? content : {}
  const key = meta.key ?? undefined
  const named = isStr(c.name) ? c.name : isStr(c.form) && suffix === "form" ? c.form : undefined
  const base = named ?? TITLES[suffix] ?? humanize(suffix)
  const candidate = isStr(c.candidate) ? c.candidate : undefined
  const tag = candidate ?? (key ? key.replace(/~.*$/, "") : undefined)
  const title = named || !tag ? base : `${base} · ${tag}`
  const ownKey = isStr(c.key) ? c.key : key
  const subtitle = named ? [candidate && `Candidate ${candidate}`, ownKey].filter(Boolean).join(" · ") || undefined : isStr(c.title) ? c.title : undefined
  return {
    type: "doc_header", title, subtitle, kind: meta.kind, ref: meta.ref,
    version: meta.version ? `v${meta.version}` : undefined, versions: meta.versions,
    freshness: meta.freshness, writer: meta.writer, saved_at: meta.savedAt, run: meta.run,
  }
}

function topLevel(c: Obj, ctx: Ctx): Block[] {
  const hero: Block[] = [], callouts: Block[] = [], notes: Block[] = [], summary: Block[] = []
  const props: Row[] = [], tail: Row[] = []
  const body: [string, Block[]][] = []
  const done = new Set<string>(HEADER_KEYS.filter((k) => isStr(c[k])))
  const take = (k: string) => done.add(k)
  if (isStr(c.candidate)) take("candidate")
  if (ctx.suffix === "form" && isStr(c.form)) take("form")
  if (isStr(c.title) && !isStr(c.name)) take("title")
  if (Array.isArray(c.columns) && c.columns.every(isStr) && Array.isArray(c.rows)) { ctx.columns = c.columns as string[]; take("columns") }

  // 1. The verdict or status.
  if (isStr(c.next_action)) {
    const l = enumLabel(c.next_action)
    hero.push({ type: "pull_quote", text: l.text, pill: isStr(c.rule) ? { type: "pill", text: `Rule ${c.rule}`, tone: "info" } : { type: "pill", text: "Checked against the rule table", tone: "muted" }, pointer: "/next_action" })
    take("next_action")
    if (isStr(c.rule)) take("rule")
  }
  if (isStr(c.status) && !isStr(c.next_action)) {
    const l = enumLabel(c.status)
    if (c.status === "not_checked") {
      callouts.push({ type: "callout", tone: "muted", title: `Not checked${isStr(c.question) ? "" : " yet"}`, body: isStr(c.question) ? [para(c.question, undefined, "/question")] : undefined, icon: "–" })
      take("question")
    } else {
      const to = isStr(c.recipient) ? ` to ${c.recipient}` : ""
      hero.push({ type: "pull_quote", text: `${l.text}${c.status === "sent" ? to : ""}`, pill: { type: "pill", text: l.text, tone: l.tone, icon: l.icon }, pointer: "/status" })
      if (isStr(c.question)) { callouts.push({ type: "callout", tone: "warn", title: "Waiting on a person", body: [para(c.question, undefined, "/question")] }); take("question") }
    }
    take("status")
  }
  if (isStr(c.question) && !done.has("question")) { hero.push({ type: "pull_quote", text: c.question, pointer: "/question" }); take("question") }

  // 2. Callouts: counsel questions, conflicts, flags, absences.
  if (ctx.counsel.length) {
    callouts.push({
      type: "callout", tone: "warn", title: `Needs counsel confirmation (${ctx.counsel.length})`,
      body: [{ type: "list", ordered: true, checklist: true, items: ctx.counsel.map((q) => [
        { type: "text", text: q.text } as Inline,
        ...(q.where ? [{ type: "text", text: `· ${q.where}`, muted: true } as Inline] : []),
        ...(q.form ? [{ type: "ref", ref: q.form, label: formLabel(q.form) } as Inline] : []),
      ]) }],
    })
  }
  if (Array.isArray(c.conflicts) && c.conflicts.length) { callouts.push(...c.conflicts.map((x, i) => conflictCallout(x, at("/conflicts", i), ctx))); take("conflicts") }
  if (Array.isArray(c.flags) && c.flags.length) { callouts.push(...c.flags.map((x, i) => flagCallout(x, at("/flags", i), ctx))); take("flags") }
  if (isObj(c.absence)) { callouts.push(absenceCallout(c.absence, ctx)); take("absence") }

  // 3. Notes and summaries.
  for (const [k, v] of Object.entries(c)) {
    if (done.has(k)) continue
    if (isStr(v) && (k === "note" || k.endsWith("_note")) && !FILE_RE.test(v)) {
      ctx.shown.add(v.trim())
      notes.push(k === "scope_note" ? { type: "callout", tone: "info", title: "Scope", body: [para(v, undefined, at("", k))], icon: "ⓘ" } : { type: "paragraph", text: [{ type: "text", text: v }], tone: "muted", pointer: at("", k) })
      take(k)
    }
  }
  const stats = statItems(c, done, ctx.suffix)
  if (stats.length) summary.push({ type: "stat_strip", items: stats })
  if (isObj(c.counts) && countsProgress(c.counts)) { summary.push(countsProgress(c.counts)!); take("counts") }

  // 4. The body: leading keys first, then compact values as properties, then the rest.
  const lead = LEAD[ctx.suffix] ?? []
  const order = [...lead.filter((k) => k in c), ...Object.keys(c).filter((k) => !lead.includes(k) && !TAIL.includes(k)), ...TAIL.filter((k) => k in c && !lead.includes(k))]
  for (const k of order) {
    if (done.has(k)) continue
    const v = c[k], p = at("", k)
    if (ctx.consumed.has(p)) continue
    const label = k === "cite" ? "Source" : humanize(k)
    const empty = Array.isArray(v) && !v.length
    const row = (): Row => withPointer({ label, value: inl(v, p, ctx) }, valuePointer(v, p))
    if (compact(v) && TAIL.includes(k)) { tail.push(row()); continue }
    if (compact(v) && (!lead.includes(k) || empty)) { props.push(row()); continue }
    if (compact(v)) { body.push([k, [{ type: "properties", rows: [row()] }]]); continue }
    ctx.siblings = c
    const kids = valueBlocks(k, v, p, ctx, 0)
    if (!kids.length) continue
    const heading = KEY_TITLES[ctx.suffix]?.[k] ?? (label === TITLES[ctx.suffix] || kids.every((b) => b.type === "section") ? "" : label)
    if (TAIL.includes(k)) body.push([k, [{ type: "section", title: label, collapsed: true, count: Array.isArray(v) ? v.length : undefined, children: kids }]])
    else body.push([k, [...(heading ? [{ type: "heading", level: 2, text: heading, count: Array.isArray(v) && v.length > 1 ? v.length : undefined } as Block] : []), ...kids]])
  }
  // Leading body parts come before the property rows; the rest after them.
  const leadBody = body.filter(([k]) => lead.includes(k)).flatMap(([, b]) => b)
  const restBody = body.filter(([k]) => !lead.includes(k)).flatMap(([, b]) => b)
  const properties: Block[] = props.length ? [{ type: "properties", rows: props }] : []
  const ordered = lead.length ? [...leadBody, ...properties, ...restBody] : [...properties, ...restBody]
  const closing: Block[] = tail.length ? [{ type: "section", title: "Details", collapsed: true, children: [{ type: "properties", rows: tail }] }] : []
  return [...hero, ...callouts, ...notes, ...summary, ...mergeProps(ordered), ...closing]
}

/** Two properties blocks in a row read as one. */
function mergeProps(bs: Block[]): Block[] {
  const out: Block[] = []
  for (const b of bs) {
    const last = out.at(-1)
    if (b.type === "properties" && last?.type === "properties") out[out.length - 1] = { ...last, rows: [...last.rows, ...b.rows] }
    else out.push(b)
  }
  return out
}

// ---- summaries -----------------------------------------------------------------------------

function statItems(c: Obj, done: Set<string>, suffix: string): { label: string; value: string; tone?: Tone }[] {
  const items: { label: string; value: string; tone?: Tone }[] = []
  const counted: string[] = []
  for (const [k, v] of Object.entries(c)) {
    if (typeof v === "number" && !done.has(k) && /(found|resolved|count|total|pages|rows)/.test(k)) { items.push({ label: humanize(k).toLowerCase(), value: String(v) }); counted.push(k) }
  }
  // A list of labelled claims: how many, of which kind; and what is still unknown.
  for (const [k, v] of Object.entries(c)) {
    if (!Array.isArray(v) || !v.length) continue
    if (v.every((x) => claimOf(x))) {
      const facts = v.filter((x) => (x as Obj).label === "fact").length, inf = v.filter((x) => (x as Obj).label === "inference").length
      items.unshift({ label: humanize(k).toLowerCase(), value: String(v.length) })
      if (facts) items.push({ label: facts === 1 ? "fact" : "facts", value: String(facts), tone: "info" })
      if (inf) items.push({ label: inf === 1 ? "inference" : "inferences", value: String(inf) })
    } else if (v.every((x) => unknownOf(x))) items.push({ label: "still unknown", value: String(v.length), tone: "muted" })
    else if (k === "rows" || k === "companies" || k === "candidates") items.unshift({ label: (KEY_TITLES[suffix]?.[k] || humanize(k)).toLowerCase(), value: String(v.length) })
  }
  // A strip of one number says little; the number then shows as a property instead.
  if (items.length < 2) return []
  counted.forEach((k) => done.add(k))
  return items
}

function countsProgress(counts: Obj): Block | undefined {
  const n = (k: string) => (typeof counts[k] === "number" ? (counts[k] as number) : 0)
  if (!["complete", "missing", "needs_counsel_confirmation"].some((k) => k in counts)) return undefined
  return { type: "progress", segments: [
    { label: "complete", count: n("complete"), tone: "success" },
    { label: "missing", count: n("missing"), tone: "danger" },
    { label: "for counsel", count: n("needs_counsel_confirmation"), tone: "warn" },
  ] }
}

// ---- counsel questions, collected from anywhere in the tree -------------------------------

const GENERIC_Q = /^counsel to confirm\.?$/i

function collectCounsel(v: unknown, p: string, ctx: Ctx, parentKey: string | undefined, field: string | undefined) {
  const add = (text: string, where?: string, form?: string) => {
    const t = text.trim()
    if (!t) return
    const full = GENERIC_Q.test(t) && where ? `${where}: counsel to confirm.` : t
    if (ctx.counsel.some((q) => q.text.toLowerCase() === full.toLowerCase())) return
    ctx.counsel.push({ text: full, where: GENERIC_Q.test(t) ? undefined : where, form })
  }
  if (Array.isArray(v)) {
    v.forEach((x, i) => (isStr(x) && parentKey && /^counsel_questions?$/.test(parentKey) ? add(x) : collectCounsel(x, at(p, i), ctx, parentKey, field)))
    return
  }
  if (!isObj(v)) return
  // A packet section titled for counsel: its questions are hoisted, the section is not repeated.
  if (isStr(v.title) && /counsel/i.test(v.title) && (Array.isArray(v.questions) || Array.isArray(v.items))) {
    // Only the hoisted texts are consumed; every other key of the section still renders.
    const items = Array.isArray(v.items) ? v.items : []
    items.forEach((it, i) => {
      if (isObj(it) && isStr(it.question)) { add(it.question, isStr(it.field) ? humanize(it.field) : undefined, isStr(it.form) ? it.form : undefined); ctx.consumed.add(at(at(at(p, "items"), i), "question")) }
    })
    if (Array.isArray(v.questions) && v.questions.every(isStr)) { v.questions.forEach((q) => add(q as string)); ctx.consumed.add(at(p, "questions")) }
    for (const [k, x] of Object.entries(v)) if (k !== "items" && k !== "questions") collectCounsel(x, at(p, k), ctx, k, field)
    return
  }
  const own = isStr(v.field) ? humanize(v.field) : undefined
  const where = own ?? (parentKey === "value" ? field : parentKey && !/counsel/.test(parentKey) ? humanize(parentKey) : undefined)
  for (const [k, x] of Object.entries(v)) if (/^counsel_questions?$/.test(k) && Array.isArray(x) && x.length && x.every(isStr)) ctx.consumed.add(at(p, k))
  if (v.status === "needs_counsel_confirmation" && (isStr(v.question) || isStr(v.counsel_question))) add((v.counsel_question ?? v.question) as string, where)
  else if (isStr(v.counsel_question)) add(v.counsel_question, where)
  for (const [k, x] of Object.entries(v)) collectCounsel(x, at(p, k), ctx, k, own ?? field)
}

const formLabel = (ref: string) => {
  const m = /~([^@]+)@/.exec(ref)
  return m ? humanize(m[1]) : ref
}

// ---- callouts ------------------------------------------------------------------------------

const para = (text: string, tone?: "muted", pointer?: string): Block => withPointer({ type: "paragraph", text: [{ type: "text", text }], tone }, pointer)

function conflictCallout(x: unknown, p: string, ctx: Ctx): Block {
  if (isObj(x) && Array.isArray(x.values)) {
    const what = isStr(x.field) ? humanize(x.field) : "Value"
    const state = x.status == null || x.status === "open" ? "left open" : isStr(x.status) ? enumLabel(x.status).text.toLowerCase() : String(x.status)
    return { type: "callout", tone: "warn", title: `${what} conflict, ${state}`, body: [
      { type: "list", items: x.values.map((v, i) => inl(v, at(at(p, "values"), i), ctx)), pointers: x.values.map((v, i) => valuePointer(v, at(at(p, "values"), i))) },
      ...(isStr(x.per) ? [para(`Per ${x.per}. Both values are kept as listed; neither is converted or averaged.`, "muted")] : []),
      ...objectBlocks(Object.fromEntries(Object.entries(x).filter(([k]) => !["values", "field", "per", "status"].includes(k))), p, ctx, 2),
    ] }
  }
  return { type: "callout", tone: "warn", title: "Conflict, left open", body: [withPointer({ type: "paragraph", text: inl(x, p, ctx) }, valuePointer(x, p))] }
}

function flagCallout(x: unknown, p: string, ctx: Ctx): Block {
  if (!isObj(x)) return { type: "callout", tone: "warn", title: "Flagged", body: [{ type: "paragraph", text: inl(x, p, ctx) }] }
  const kind = isStr(x.kind) ? enumLabel(x.kind).text : "Flagged page content"
  const body: Block[] = []
  if (isStr(x.handling)) body.push(para(x.handling.charAt(0).toUpperCase() + x.handling.slice(1) + "."))
  if (isStr(x.record)) body.push(para(`On ${x.record.replace(/^web\//, "")}${x.hidden === true ? ", hidden on the page" : x.hidden === false ? ", shown on the page" : ""}`, "muted"))
  const text = x.text
  const inner = text !== undefined ? valueBlocks("text", text, at(p, "text"), ctx, 2) : []
  if (inner.length) body.push({ type: "section", title: "Show quoted text", collapsed: true, children: inner })
  return { type: "callout", tone: isStr(x.kind) ? "danger" : "warn", title: kind, body }
}

function absenceCallout(a: Obj, ctx: Ctx): Block {
  return { type: "callout", tone: "muted", title: "Not found", icon: "○", body: [absenceBlock(a, ctx)] }
}

function absenceBlock(a: Obj, ctx: Ctx): Block {
  const scope = isObj(a.scope) ? Object.values(a.scope).filter(isStr).join(", ") : isStr(a.scope) ? a.scope : undefined
  return { type: "absence", statement: isStr(a.statement) ? a.statement : "Nothing was found.", scope, not_new: ["comparison", "prior_art", "packet"].includes(ctx.suffix) }
}

// ---- shape testers -------------------------------------------------------------------------

const CITE_KEYS = new Set(["quote", "span", "artifact", "path", "statement", "record_id", "file", "record"])
const isCiteObj = (o: unknown): o is Obj =>
  isObj(o) && Object.keys(o).length > 0 && Object.keys(o).every((k) => CITE_KEYS.has(k)) &&
  (isStr(o.span) || isStr(o.artifact) || isStr(o.statement) || (isStr(o.quote) && (isStr(o.file) || isStr(o.span))))

/** What a sourced value says about its source: shown with the chip, in its hover card. */
const sourceMeta = (s: Obj): Partial<Cite> => ({
  label: isStr(s.label) ? s.label : undefined, passage: isStr(s.passage) ? s.passage : undefined,
  date: isStr(s.date) ? s.date : isStr(s.published) ? s.published : undefined,
  page: isStr(s.page) ? s.page : isStr(s.record) ? s.record : undefined,
})
/** Keys a sourced value shows through its text, chip and pills. Any other key is shown beside it. */
const SOURCED_KEYS = new Set(["value", "statement", "cite", "label", "date", "published", "page", "record", "passage", "basis", "normalised", "kind", "currency", "number", "per", "item", "terms"])

function citeOf(o: Obj, p: string, ctx: Ctx, highlight?: string, meta: Partial<Cite> = {}): Cite {
  const bound = ctx.cites.get(p)
  const form: Cite["form"] = isStr(o.artifact) ? "artifact" : isStr(o.statement) ? "statement" : isStr(o.span) ? "span" : isStr(o.file) ? "file" : "span"
  return {
    type: "cite", form, n: bound?.n,
    quote: isStr(o.quote) ? o.quote : bound?.quote,
    target: isStr(o.span) ? o.span : isStr(o.statement) ? o.statement : isStr(o.record_id) && isStr(o.file) ? o.record_id : bound?.target,
    recordId: bound?.recordId ?? (isStr(o.record_id) && !isStr(o.file) ? o.record_id : undefined),
    artifact: isStr(o.artifact) ? o.artifact : undefined, path: isStr(o.path) ? o.path : undefined,
    file: isStr(o.file) ? o.file : undefined, highlight, ...meta,
  }
}

interface UnknownShape { question: string; reason?: string; status?: string; cite?: Obj; checked?: string[]; extra?: Obj }

const UNKNOWN_KEYS = new Set(["question", "reason", "cite", "checked", "status", "value", "statement"])
const extrasOf = (o: Obj): Obj | undefined => {
  const e = Object.fromEntries(Object.entries(o).filter(([k]) => !UNKNOWN_KEYS.has(k)))
  return Object.keys(e).length ? e : undefined
}
const checkedOf = (o: Obj): string[] | undefined => (Array.isArray(o.checked) && o.checked.length ? o.checked.map(String) : undefined)
export function unknownOf(v: unknown): UnknownShape | undefined {
  if (!isObj(v)) return undefined
  if (isObj(v.unknown) && isStr(v.unknown.question)) {
    const u = v.unknown, outer = Object.fromEntries(Object.entries(v).filter(([k]) => k !== "unknown" && k !== "cite"))
    return { question: u.question as string, reason: isStr(u.reason) ? u.reason : undefined, status: isStr(u.status) ? u.status : isStr(v.status) ? v.status : undefined, cite: isObj(v.cite) ? v.cite : isObj(u.cite) ? u.cite : undefined,
      checked: checkedOf(u), extra: extrasOf({ ...u, ...outer }) }
  }
  if (isStr(v.question) && v.value === undefined && v.statement === undefined && v.status !== "needs_counsel_confirmation" &&
      (isStr(v.reason) || v.status === "unknown" || v.status === "not_checked" || (isObj(v.cite) && Object.keys(v).length <= 3)))
    return { question: v.question, reason: isStr(v.reason) ? v.reason : v.status === "not_checked" ? "not_checked" : undefined, status: isStr(v.status) ? v.status : undefined, cite: isObj(v.cite) ? v.cite : undefined,
      checked: checkedOf(v), extra: extrasOf(v) }
  return undefined
}

export function claimOf(v: unknown): Obj | undefined {
  return isObj(v) && (v.label === "fact" || v.label === "inference") && (isStr(v.statement) || isStr(v.value)) && Array.isArray(v.evidence) ? v : undefined
}

/** A value with its source: `{value, cite, label?, date?, page?}`, or a bare `{cite}`. */
function sourcedOf(v: unknown): Obj | undefined {
  if (!isObj(v)) return undefined
  const hasVal = isScalar(v.value) && v.value != null && !isObj(v.value)
  if ((hasVal || isStr(v.statement)) && (isObj(v.cite) || isStr(v.label) || isStr(v.basis))) return v
  if (isObj(v.cite) && Object.keys(v).every((k) => ["cite", "label", "date", "published", "page", "record", "passage", "kind"].includes(k))) return v
  return undefined
}

/** A listed price: `{currency, number, per?, item?, terms?}`. Shown as listed, never converted. */
const priceText = (v: Obj): string | undefined =>
  isStr(v.currency) && (isStr(v.number) || typeof v.number === "number")
    ? `${v.currency} ${v.number}${isStr(v.per) ? ` per ${v.per}` : ""}` : undefined
const priceMeta = (v: Obj): string | undefined => [v.item, v.terms].filter(isStr).join(" · ") || undefined

/** `{file, quote, ...}`: a quote from an input file. */
const fileQuoteOf = (v: unknown): Obj | undefined => (isObj(v) && isStr(v.file) && isStr(v.quote) ? v : undefined)

/** A bare counsel question: `{status: needs_counsel_confirmation, question}` and nothing more.
 *  A record that also holds facts (a disclosure, a contribution) is not bare: it renders
 *  whole, with its question as one of its fields. */
const COUNSEL_KEYS = new Set(["status", "question", "counsel_question", "field", "topic"])
const counselOf = (v: unknown): Obj | undefined =>
  isObj(v) && v.status === "needs_counsel_confirmation" && (isStr(v.question) || isStr(v.counsel_question)) && Object.keys(v).every((k) => COUNSEL_KEYS.has(k)) ? v : undefined

/** Records with a state and two naming keys (element × family) form a grid. */
function gridOf(arr: unknown[]): { row: string; col: string } | undefined {
  if (arr.length < 2 || !arr.every((x) => isObj(x) && isStr(x.state))) return undefined
  const keys = Object.keys(arr[0] as Obj).filter((k) => k !== "state" && arr.every((x) => isStr((x as Obj)[k])))
  const row = keys.find((k) => k === "element") ?? keys[0], col = keys.find((k) => k === "family") ?? keys.find((k) => k !== row)
  return row && col ? { row, col } : undefined
}

const pageOf = (v: unknown): Obj | undefined =>
  isObj(v) && (isStr(v.url) || isStr(v.record)) && Object.keys(v).every((k) => ["url", "record", "published", "date", "version"].includes(k)) ? v : undefined

// ---- compact values → inline runs ----------------------------------------------------------

/** Fits on a line: a scalar, a sourced value, a cite, an unknown, a short list of short strings. */
function compact(v: unknown): boolean {
  if (v == null || typeof v === "number" || typeof v === "boolean") return true
  if (isStr(v)) return v.length <= 160 && !clauses(v)
  if (Array.isArray(v)) return v.length === 0 || (v.length <= 8 && v.every((x) => (isStr(x) && x.length <= 48) || typeof x === "number"))
  if (sourcedOf(v) || isCiteObj(v) || unknownOf(v) || counselOf(v) || pageOf(v)) return true
  if (fileQuoteOf(v)) return Object.keys(v).length <= 4
  if (isObj(v)) {
    if (allDates(v)) return false
    const e = Object.entries(v)
    return e.length > 0 && e.length <= 3 && e.every(([, x]) => isScalar(x) && (!isStr(x) || x.length <= 60))
  }
  return false
}

/** "a; b; c" written as one string → its clauses, when it is clearly a list. */
function clauses(s: string): string[] | undefined {
  const parts = s.split(/;\s+/)
  return parts.length >= 3 ? parts : undefined
}

/** Keys whose string value is a state: shown as a pill. */
const STATE_KEYS = new Set(["status", "state", "next_action", "label", "reason", "kind", "send_status", "from_research", "document", "passage"])

function strRuns(s: string, key?: string): Inline[] {
  if (REF_RE.test(s)) return [{ type: "ref", ref: s }]
  if (FILE_RE.test(s)) return [{ type: "file", path: s }]
  if (DATE_RE.test(s)) return [{ type: "date", iso: s }]
  if (/^sha256:[0-9a-f]{16,}$/.test(s)) return [{ type: "text", text: `${s.slice(0, 19)}…`, mono: true, muted: true }]
  if (ENUM_RE.test(s) && (isKnownEnum(s) || (key && STATE_KEYS.has(key)))) { const l = enumLabel(s); return [{ type: "pill", text: l.text, tone: l.tone, icon: isKnownEnum(s) ? l.icon : undefined }] }
  if (ENUM_RE.test(s) && key && /status|implementation|type|plan|field/.test(key)) return [{ type: "text", text: humanize(s) }]
  return [{ type: "text", text: s }]
}

/** A value as inline runs (for property values, table cells and list items). */
export function inlOf(v: unknown, p: string, ctx: Ctx): Inline[] {
  return inl(v, p, ctx)
}

function inl(v: unknown, p: string, ctx: Ctx): Inline[] {
  if (v == null) return [{ type: "text", text: "Not filled", muted: true }]
  if (typeof v === "boolean") return [{ type: "text", text: v ? "Yes" : "No" }]
  if (typeof v === "number") return [{ type: "text", text: String(v) }]
  if (isStr(v)) return strRuns(v, lastKey(p))
  if (Array.isArray(v)) {
    if (!v.length) return [{ type: "text", text: "None", muted: true }]
    return v.flatMap((x, i) => {
      const r = inl(x, at(p, i), ctx)
      const plain = r.length === 1 && r[0].type === "text" && i < v.length - 1
      return plain ? [{ ...r[0], text: `${(r[0] as { text: string }).text},` } as Inline] : r
    })
  }
  if (!isObj(v)) return [{ type: "text", text: String(v) }]
  const u = unknownOf(v)
  if (u) return [
    { type: "pill", text: `? ${u.question}`, tone: "muted" },
    ...(u.reason ? [{ type: "text", text: enumLabel(u.reason).text.toLowerCase(), muted: true } as Inline] : []),
    ...statusRuns(u),
    ...(u.checked ? [{ type: "text", text: `· checked ${u.checked.map(recordWhere).join(", ")}`, muted: true } as Inline] : []),
    ...(u.extra ? inl(u.extra, p, ctx) : []),
    ...(u.cite ? [citeOf(u.cite, at(p, "cite"), ctx)] : []),
  ]
  const cq = counselOf(v)
  if (cq) { const l = enumLabel("needs_counsel_confirmation"); return [{ type: "pill", text: l.text, tone: l.tone, icon: l.icon }, { type: "text", text: String(cq.counsel_question ?? cq.question) }] }
  if (isCiteObj(v)) {
    const c = citeOf(v, p, ctx)
    if (c.form === "artifact") return [{ type: "ref", ref: c.artifact!, label: `see ${c.artifact!.split("@")[0].split("/").pop()}` }, c]
    return [c]
  }
  const s = sourcedOf(v)
  if (s) {
    const cite = isObj(s.cite) ? s.cite : undefined
    const value = s.value != null ? String(s.value) : isStr(s.statement) ? s.statement : undefined
    const meta = sourceMeta(s)
    const rest = Object.fromEntries(Object.entries(s).filter(([k]) => !SOURCED_KEYS.has(k)))
    const restRuns = Object.keys(rest).length ? inl(rest, p, ctx) : []
    if (value === undefined && cite) {
      const kind: Inline[] = isStr(s.kind) ? [{ type: "pill", text: enumLabel(s.kind).text, tone: enumLabel(s.kind).tone, icon: enumLabel(s.kind).icon }] : []
      // A pointer-only entry: a link to the output it lives in, and a chip naming the place.
      if (isStr(cite.artifact)) return [...kind, { type: "ref", ref: cite.artifact, label: `see ${cite.artifact.split("@")[0].split("/").pop()}` }, citeOf(cite, at(p, "cite"), ctx, undefined, meta), ...restRuns]
      return [...kind, { type: "text", text: String(cite.quote ?? "") }, citeOf(cite, at(p, "cite"), ctx, undefined, meta), ...restRuns]
    }
    const price = priceText(s)
    const runs: Inline[] = price ? [{ type: "text", text: price }] : [...strRuns(value ?? "")]
    if (price && priceMeta(s)) runs.push({ type: "text", text: `· ${priceMeta(s)}`, muted: true })
    if (price && value !== undefined && value !== String(s.number)) runs.push({ type: "text", text: `(value ${value})`, muted: true })
    if (isStr(s.normalised) && s.normalised !== value) runs.push({ type: "text", text: `(${s.normalised})`, muted: true })
    if (isStr(s.basis)) runs.push({ type: "text", text: s.basis === "answer" ? "· from your answer" : `· from the ${s.basis}`, muted: true })
    if (isStr(s.label) && s.label !== "fact") { const l = enumLabel(s.label); runs.push({ type: "pill", text: l.text, tone: l.tone, icon: l.icon }) }
    if (cite) runs.push(citeOf(cite, at(p, "cite"), ctx, isStr(s.number) ? s.number : value, meta))
    return [...runs, ...restRuns]
  }
  const fq = fileQuoteOf(v)
  if (fq) {
    const rest = Object.entries(fq).filter(([k, x]) => k !== "file" && k !== "quote" && k !== "n" && x !== fq.quote && isScalar(x))
    return [...(typeof fq.n === "number" ? [{ type: "text", text: `${fq.n}.`, muted: true } as Inline] : []), { type: "text", text: fq.quote as string }, citeOf({ file: fq.file, quote: fq.quote, ...(isStr(fq.record_id) ? { record_id: fq.record_id } : {}) }, p, ctx), ...rest.filter(([k]) => k !== "record_id").map(([k, x]) => ({ type: "text", text: `· ${humanize(k)} ${x}`, muted: true } as Inline))]
  }
  const pg = pageOf(v)
  if (pg) {
    const where = String(pg.url ?? pg.record).replace(/^https?:\/\//, "").replace(/^web\//, "")
    const d = pg.published ?? pg.date
    const record = isStr(pg.url) && isStr(pg.record) && recordWhere(pg.record) !== where ? [{ type: "text", text: `(record ${pg.record})`, muted: true } as Inline] : []
    return [{ type: "text", text: where }, ...record, ...(isStr(d) ? [{ type: "date", iso: d } as Inline] : [{ type: "text", text: "undated", muted: true } as Inline]),
      ...(isStr(pg.version) ? strRuns(pg.version) : [])]
  }
  // A small flat object: "Label value · Label value".
  return Object.entries(v).flatMap(([k, x], i) => [{ type: "text", text: `${i ? "· " : ""}${humanize(k)}`, muted: true } as Inline, ...inl(x, at(p, k), ctx)])
}

// ---- values → blocks -----------------------------------------------------------------------

/** The blocks for one value under a key (the caller adds the heading). */
function valueBlocks(key: string, v: unknown, p: string, ctx: Ctx, depth: number): Block[] {
  if (ctx.consumed.has(p)) return []
  if (isStr(v)) {
    const parts = clauses(v)
    // A string written as clauses is still one value: every clause points at it.
    return parts ? [{ type: "list", items: parts.map((x) => strRuns(x)), pointers: parts.map(() => p || undefined) }] : [withPointer({ type: "paragraph", text: strRuns(v) }, p || undefined)]
  }
  if (compact(v) && !Array.isArray(v)) {
    const u = unknownOf(v)
    if (u) return [unknownBlock(u, p, ctx)]
    const s = sourcedOf(v)
    if (s) return [entry(s, p, ctx)]
    return [withPointer({ type: "paragraph", text: inl(v, p, ctx) }, valuePointer(v, p))]
  }
  if (Array.isArray(v)) return arrayBlocks(key, v, p, ctx, depth)
  if (isObj(v)) {
    if (isObj(v.absence) && Object.keys(v).length === 1) return [absenceBlock(v.absence, ctx)]
    if (isStr(v.statement) && isObj(v.scope)) {
      if (key === "absence") return [absenceBlock(v, ctx)]
      const scope = Object.values(v.scope).flatMap((x) => (isStr(x) ? [x] : Array.isArray(x) ? x.filter(isStr).map(recordWhere) : [])).join(", ")
      const n = typeof v.count === "number" ? (typeof v.of === "number" ? ` (${v.count} of ${v.of})` : ` (${v.count})`) : ""
      return [{ type: "paragraph", text: [{ type: "text", text: `✓ ${v.statement}${n}` }, ...(scope ? [{ type: "text", text: `· checked with ${scope}`, muted: true } as Inline] : [])], pointer: at(p, "statement") }]
    }
    if (Object.keys(v).length === 1 && isObj(Object.values(v)[0])) {
      const [k, x] = Object.entries(v)[0]
      return valueBlocks(k, x, at(p, k), ctx, depth)
    }
    if (allDates(v))
      return [{ type: "timeline", events: Object.entries(v).map(([k, d]) => ({ date: d as string, label: humanize(k), pointer: at(p, k) })).sort((a, b) => a.date.localeCompare(b.date)) }]
    if (key === "counts") { const pr = countsProgress(v); if (pr) return [pr] }
    return objectBlocks(v, p, ctx, depth + 1)
  }
  return [withPointer({ type: "paragraph", text: inl(v, p, ctx) }, valuePointer(v, p))]
}

/** An object's fields: compact ones as properties, the rest as titled parts. */
function objectBlocks(o: Obj, p: string, ctx: Ctx, depth: number): Block[] {
  const rows: Row[] = []
  const parts: Block[] = []
  for (const [k, x] of Object.entries(o)) {
    const q = at(p, k)
    if (ctx.consumed.has(q)) continue
    if (k === "counts" && isObj(x) && countsProgress(x)) { parts.unshift(countsProgress(x)!); continue }
    if (compact(x)) { rows.push(withPointer({ label: k === "cite" ? "Source" : humanize(k), value: inl(x, q, ctx) }, valuePointer(x, q))); continue }
    ctx.siblings = o
    const kids = valueBlocks(k, x, q, ctx, depth)
    if (!kids.length) continue
    if (depth >= 2) parts.push({ type: "section", title: humanize(k), collapsed: true, count: Array.isArray(x) ? x.length : undefined, children: kids })
    else parts.push({ type: "heading", level: 3, text: humanize(k), count: Array.isArray(x) && x.length > 1 ? x.length : undefined }, ...kids)
  }
  return [...(rows.length ? [{ type: "properties", rows } as Block] : []), ...parts]
}

/** A record a search looked in, by host and path: "record:web/a.example/p@sha256:…" → "a.example/p". */
export const recordWhere = (r: string) =>
  r.replace(/^record:/, "").replace(/^web\//, "").replace(/^https?:\/\//, "").replace(/@sha256:([0-9a-f]{8})[0-9a-f]*$/, " @$1")

/** The status, when the reason does not already say it ("not_checked" twice reads once). */
const statusRuns = (u: UnknownShape): Inline[] => (u.status && u.status !== u.reason ? [{ type: "text", text: enumLabel(u.status).text.toLowerCase(), muted: true }] : [])

function unknownBlock(u: UnknownShape, p: string, ctx: Ctx): Block {
  const extra = [...statusRuns(u), ...(u.extra ? inl(u.extra, p, ctx) : [])]
  return {
    type: "unknown", question: u.question, reason: u.reason, cite: u.cite ? citeOf(u.cite, at(p, "cite"), ctx) : undefined,
    checked: u.checked?.map(recordWhere), extra: extra.length ? extra : undefined, ...(p ? { pointer: p } : {}),
  }
}

function entry(s: Obj, p: string, ctx: Ctx): EntryLineBlock {
  const cite = isObj(s.cite) ? s.cite : undefined
  const raw = s.value != null ? String(s.value) : undefined
  const value = priceText(s) ? `${priceText(s)}${raw !== undefined && raw !== String(s.number) ? ` (value ${raw})` : ""}` : (raw ?? (isStr(s.statement) ? s.statement : isStr(cite?.quote) ? (cite!.quote as string) : ""))
  const page = isStr(s.page) ? s.page : isStr(s.record) ? s.record : undefined
  const date = isStr(s.date) ? s.date : isStr(s.published) ? s.published : undefined
  const fromArtifact = cite && isStr(cite.artifact) ? cite.artifact : undefined
  return {
    type: "entry_line", value: value || (fromArtifact ? `See ${fromArtifact}` : ""), label: isStr(s.label) ? s.label : undefined, date, page,
    cite: cite ? citeOf(cite, at(p, "cite"), ctx, priceText(s) ? String(s.number) : value, sourceMeta(s)) : undefined, from_artifact: fromArtifact,
    note: [isStr(s.kind) ? enumLabel(s.kind).text : undefined, priceMeta(s), isStr(s.passage) && s.passage !== "text" ? `${s.passage} passage` : undefined, isStr(s.basis) ? (s.basis === "answer" ? "from your answer" : `from the ${s.basis}`) : undefined,
      ...Object.entries(s).filter(([k, x]) => !SOURCED_KEYS.has(k) && isScalar(x)).map(([k, x]) => `${humanize(k)} ${x}`)].filter(Boolean).join(" · ") || undefined,
    ...(valuePointer(s, p) ? { pointer: valuePointer(s, p) } : {}),
  }
}

/** An item without the keys already shown elsewhere (hoisted counsel questions). */
const strip = (x: unknown, p: string, ctx: Ctx): unknown =>
  isObj(x) ? Object.fromEntries(Object.entries(x).filter(([k]) => !ctx.consumed.has(at(p, k)))) : x

function arrayBlocks(key: string, raw: unknown[], p: string, ctx: Ctx, depth: number): Block[] {
  const arr = raw.map((x, i) => strip(x, at(p, i), ctx))
  if (!arr.length) return [{ type: "paragraph", text: [{ type: "text", text: "None", muted: true }] }]
  const k0 = isObj(arr[0]) ? Object.keys(arr[0])[0] : undefined
  if (k0 && arr.every((x) => isObj(x) && Object.keys(x).length === 1 && isObj(x[k0]) && !isCiteObj(x[k0]) && k0 !== "unknown"))
    return arr.flatMap((x, i) => valueBlocks(k0, (x as Obj)[k0], at(at(p, i), k0), ctx, depth))
  const all = (f: (x: unknown) => unknown) => arr.every((x) => !!f(x))
  if (all((x) => isScalar(x))) {
    if (arr.length > 12 && arr.every((x) => String(x).length <= 24)) return [{ type: "paragraph", text: [{ type: "text", text: arr.map(String).join(", ") }] }]
    return [{ type: "list", items: arr.map((x, i) => inl(x, at(p, i), ctx)), pointers: arr.map((_, i) => at(p, i)) }]
  }
  if (all(unknownOf)) return arr.map((x, i) => unknownBlock(unknownOf(x)!, at(p, i), ctx))
  if (all(claimOf)) return claimBlocks(arr as Obj[], p, ctx)
  // Evidence: only quotes.
  if (all((x) => isObj(x) && isObj(x.cite) && isStr((x.cite as Obj).quote) && Object.keys(x).length === 1))
    return [{ type: "quote_list", show: 3, quotes: arr.map((x, i) => { const c = citeOf((x as Obj).cite as Obj, at(at(p, i), "cite"), ctx); return { text: c.quote!, cite: { ...c, quote: c.quote } } }) }]
  if (all((x) => sourcedOf(x) || unknownOf(x))) return arr.map((x, i) => (unknownOf(x) ? valueBlocks(key, x, at(p, i), ctx, depth)[0] : entry(x as Obj, at(p, i), ctx)))
  if (all((x) => fileQuoteOf(x) && compact(x))) return [{ type: "list", items: arr.map((x, i) => inl(x, at(p, i), ctx)) }]
  if (all((x) => isObj(x) && isStr(x.field) && ("status" in x || "value" in x))) return [fieldList(arr as Obj[], p, ctx)]
  const grid = gridOf(arr)
  if (grid) return [stateGrid(arr as Obj[], grid, p, ctx)]
  // Titled parts (packet sections): one part each.
  if (all((x) => isObj(x) && isStr(x.title))) {
    return arr.flatMap((x, i) => {
      const q = at(p, i)
      if (ctx.consumed.has(q)) return []
      const { title, ...rest } = x as Obj
      const keys = Object.keys(rest)
      // A part that only repeats a note already shown is left out.
      if (keys.length === 1 && isStr(rest[keys[0]]) && ctx.shown.has((rest[keys[0]] as string).trim()))
        return [{ type: "section", title: title as string, collapsed: true, children: [para("Same text as the note above.", "muted")] } as Block]
      let kids = keys.length === 1 && isStr(rest[keys[0]]) ? [para(rest[keys[0]] as string, undefined, at(q, keys[0]))] : valueBlocks(key, rest, q, ctx, 0)
      // "Contributors" holding `contributors`: one heading is enough.
      if (kids[0]?.type === "heading" && kids[0].text === title) kids = kids.slice(1)
      return [{ type: "section", title: title as string, children: kids.length ? kids : [para("Nothing else in this part.", "muted")] } as Block]
    })
  }
  if (all(isObj)) return records(arr as Obj[], p, ctx, depth)
  // Mixed: one item at a time.
  return [{ type: "list", ordered: true, items: arr.map((x, i) => (compact(x) ? inl(x, at(p, i), ctx) : [{ type: "text", text: summaryText(x) } as Inline])),
    pointers: arr.map((x, i) => (compact(x) ? valuePointer(x, at(p, i)) : undefined)) }]
}

const lastKey = (p: string) => p.split("/").pop()?.replace(/~1/g, "/").replace(/~0/g, "~")

const summaryText = (x: unknown) => (Array.isArray(x) ? `${x.length} items` : isObj(x) ? `${Object.keys(x).length} fields` : String(x))

function claimBlocks(arr: Obj[], p: string, ctx: Ctx): Block[] {
  const CLAIM_KEYS = new Set(["label", "statement", "value", "evidence", "id"])
  const one = (x: Obj, i: number): Block => ({
    type: "claim", label: x.label as string, text: (x.statement ?? x.value) as string, id: isStr(x.id) ? x.id : undefined,
    pointer: at(at(p, i), x.statement != null ? "statement" : "value"),
    details: (() => { const rest = Object.fromEntries(Object.entries(x).filter(([k]) => !CLAIM_KEYS.has(k))); return Object.keys(rest).length ? objectBlocks(rest, at(p, i), ctx, 2) : undefined })(),
    evidence: (x.evidence as unknown[]).flatMap((e, j) => (isObj(e) && isObj(e.cite) ? [citeOf(e.cite, at(at(at(p, i), "evidence"), j) + "/cite", ctx)] : isCiteObj(e) ? [citeOf(e as Obj, at(at(at(p, i), "evidence"), j), ctx)] : [])),
  })
  const indexed = arr.map((x, i) => [x, i] as const)
  if (arr.every((x) => isStr(x.id))) {
    const out: Block[] = []
    const groupOf = (id: string) => FINDING_GROUPS.find(([pre]) => id.startsWith(pre))
    for (const [pre, title] of [...FINDING_GROUPS, ["", "Other findings"] as [string, string]]) {
      const items = indexed.filter(([x]) => (pre ? groupOf(x.id as string)?.[0] === pre : !groupOf(x.id as string)))
      if (!items.length) continue
      out.push({ type: "heading", level: 3, text: title, count: items.length > 1 ? items.length : undefined }, ...items.map(([x, i]) => one(x, i)))
    }
    return out
  }
  // Without ids: inferences (the agent's reasoning) first, then facts.
  return [...indexed.filter(([x]) => x.label === "inference"), ...indexed.filter(([x]) => x.label !== "inference")].map(([x, i]) => one(x, i))
}

function fieldList(arr: Obj[], p: string, ctx: Ctx): Block {
  return {
    type: "field_list",
    fields: arr.map((f, i) => {
      const q = at(p, i)
      const v = f.value
      const big = v !== undefined && !compact(v) && !(Array.isArray(v) && v.every((x) => isScalar(x) || sourcedOf(x) || isCiteObj(x)))
      const listy = Array.isArray(v) && v.length > 0 && !compact(v) && !big
      const status = isStr(f.status) ? f.status : undefined
      const counsel = isStr(f.counsel_question) ? f.counsel_question : undefined
      // Every other key of the field (a gap's question, a quote and its file) shows under it.
      const FIELD_KEYS = ["field", "value", "status", "required", "counsel_question", "source", "question"]
      const rest = Object.fromEntries(Object.entries(f).filter(([k]) => !FIELD_KEYS.includes(k)))
      const extra = Object.keys(rest).length ? objectBlocks(rest, q, ctx, 2) : []
      const main = big ? valueBlocks(String(f.field), v, at(q, "value"), ctx, 2)
        : listy ? [{ type: "list", items: (v as unknown[]).map((x, j) => inl(x, at(at(q, "value"), j), ctx)), pointers: (v as unknown[]).map((x, j) => valuePointer(x, at(at(q, "value"), j))) } as Block] : []
      return {
        label: humanize(String(f.field)),
        value: big || listy ? [] : v === null && status === "missing" ? [{ type: "text", text: isStr(f.question) ? f.question : "Not filled", muted: true }] : [...inl(v, at(q, "value"), ctx), ...(isStr(f.question) ? [{ type: "text", text: `· ${f.question}`, muted: true } as Inline] : [])],
        blocks: main.length || extra.length ? [...(main.length ? main : big || listy ? [] : []), ...extra] : undefined,
        status, required: f.required === true ? true : f.required === false ? false : undefined,
        note: counsel ? [{ type: "text", text: `Counsel to confirm${GENERIC_Q.test(counsel) ? "." : `: ${counsel}`}` }] : undefined,
        source: isStr(f.source) ? strRuns(f.source) : undefined,
        // The value's own pointer; a big or listed value points from its inner blocks instead.
        ...("value" in f && !big && !listy && valuePointer(v, at(q, "value")) ? { pointer: valuePointer(v, at(q, "value")) } : {}),
      }
    }),
  }
}

function stateGrid(arr: Obj[], g: { row: string; col: string }, p: string, ctx: Ctx): Block {
  const closest = ctx.siblings && Array.isArray(ctx.siblings.closest_families) ? ctx.siblings.closest_families : []
  const rows: { id: string; label: string }[] = [], cols: { id: string; label: string; starred?: boolean }[] = []
  const cells: Record<string, Record<string, { state: string; detail?: Block[]; pointer?: string }>> = {}
  arr.forEach((x, i) => {
    const r = x[g.row] as string, c = x[g.col] as string
    if (!rows.some((y) => y.id === r)) rows.push({ id: r, label: r })
    if (!cols.some((y) => y.id === c)) cols.push({ id: c, label: c })
    const rest = Object.fromEntries(Object.entries(x).filter(([k]) => k !== g.row && k !== g.col && k !== "state"))
    const detail = Object.keys(rest).length ? objectBlocks(rest, at(p, i), ctx, 2).filter((b) => !(b.type === "paragraph" && b.text[0]?.type === "text" && b.text[0].text === "None")) : undefined
    ;(cells[r] ??= {})[c] = { state: x.state as string, detail: detail?.length ? detail : undefined, pointer: at(at(p, i), "state") }
  })
  for (const c of cols) if (closest.includes(c.id)) c.starred = true
  return { type: "state_grid", rows, cols, cells, legend: true, row_flag: g.col === "family" ? "No family shows this" : undefined }
}

// ---- record lists: a table when every field fits a cell, else cards ----------------------

/** An object whose values are all lists of entries is a cell map (matrix cells, profile cells). */
const cellMapOf = (v: unknown): Obj | undefined =>
  isObj(v) && Object.keys(v).length > 0 && Object.values(v).every((x) => Array.isArray(x) && x.every((e) => sourcedOf(e) || unknownOf(e) || isCiteObj(e) || isScalar(e))) ? v : undefined

const cellable = (x: unknown) =>
  x === undefined || compact(x) || (isStr(x) && x.length <= 320) || cellMapOf(x) !== undefined ||
  (Array.isArray(x) && x.length <= 12 && x.every((e) => compact(e) && !(isObj(e) && Object.keys(e).length > 4 && !sourcedOf(e))))

function records(arr: Obj[], p: string, ctx: Ctx, depth: number): Block[] {
  const keys = [...new Set(arr.flatMap((r) => Object.keys(r)))]
  const nameKey = NAME_KEYS.find((k) => keys.includes(k)) ?? keys.find((k) => k.endsWith("_id") && arr.every((r) => isStr(r[k])))
  const tabular = keys.every((k) => arr.every((r) => cellable(r[k])))
  // Column order: the content's own `columns` list when it names these keys, else names first.
  const cellMaps = keys.filter((k) => arr.some((r) => cellMapOf(r[k])))
  const sub = (k: string) => [...new Set(arr.flatMap((r) => Object.keys(cellMapOf(r[k]) ?? {})))]
  const flat: { id: string; label: string; get: (r: Obj, q: string) => [unknown, string] }[] = []
  const idKey = ["code", "candidate", "element", "person_id", "field"].find((k) => keys.includes(k) && arr.every((r) => isStr(r[k]) && (r[k] as string).length <= 24))
  const firstKeys = [...new Set([idKey, nameKey].filter(isStr))]
  const orderedKeys = [...firstKeys, ...keys.filter((k) => !firstKeys.includes(k))]
  for (const k of orderedKeys) {
    if (cellMaps.includes(k)) for (const s of sub(k)) flat.push({ id: `${k}.${s}`, label: humanize(s), get: (r, q) => [(r[k] as Obj | undefined)?.[s], at(at(q, k), s)] })
    else flat.push({ id: k, label: humanize(k), get: (r, q) => [r[k], at(q, k)] })
  }
  // A slug `key` beside a name is the row's link, not a column.
  const href = (r: Obj): string | undefined => {
    const k = r.key
    if (!isStr(k)) return undefined
    const found = JSON.stringify(r).match(new RegExp(`"([a-z_]+\\.[a-z_]+/${k.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}@v\\d+)"`))
    return found?.[1]
  }
  const rank = (id: string) => { const i = ctx.columns?.indexOf(id.split(".").pop()!) ?? -1; return i < 0 ? 1000 : i }
  if (ctx.columns) flat.sort((a, b) => (firstKeys.includes(a.id) ? -1 : firstKeys.includes(b.id) ? 1 : rank(a.id) - rank(b.id)))
  // `file` and `quote` on every row are its source: a chip on the first column, not two columns.
  const sourced = arr.every((r) => isStr(r.file) && isStr(r.quote))
  const hidden = new Set(["record_id", ...(sourced ? ["file", "quote"] : [])])
  // A column the content declares but no row fills still shows, empty.
  if (p === "/rows") for (const name of ctx.columns ?? []) if (!flat.some((c) => c.id === name || c.id.endsWith(`.${name}`))) flat.push({ id: `declared.${name}`, label: humanize(name), get: () => [undefined, p] })
  const cols = flat.filter((c) => !(c.id === "key" && nameKey && nameKey !== "key") && !hidden.has(c.id))
  if (tabular && cols.length <= 12) {
    const table: TableBlock = {
      type: "table", narrow: "cards",
      columns: cols.map((c, i) => ({ id: c.id, label: c.label, sticky: i === 0 })),
      rows: arr.map((r, i) => {
        const cells = Object.fromEntries(cols.map((c) => { const [v, q] = c.get(r, at(p, i)); return [c.id, cellRuns(v, q, ctx)] }))
        const pointers = Object.fromEntries(cols.flatMap((c) => { const [v, q] = c.get(r, at(p, i)); const ptr = v === undefined ? undefined : valuePointer(v, q); return ptr ? [[c.id, ptr]] : [] }))
        if (sourced && cols[0]) cells[cols[0].id] = [...cells[cols[0].id], citeOf({ file: r.file, quote: r.quote, ...(isStr(r.record_id) ? { record_id: r.record_id } : {}) }, at(p, i), ctx)]
        // A slug key without a link to its output still shows, small, under the name.
        if (cols[0] && isStr(r.key) && nameKey && nameKey !== "key" && !href(r)) cells[cols[0].id] = [...cells[cols[0].id], { type: "text", text: r.key, mono: true, muted: true }]
        return { cells, href: href(r), ...(Object.keys(pointers).length ? { pointers } : {}) }
      }),
    }
    return [table]
  }
  return [{
    type: "cards", layout: arr.length > 1 ? "gallery" : "list",
    items: arr.map((r, i) => {
      const q = at(p, i)
      const title = nameKey ? inl(r[nameKey], at(q, nameKey), ctx) : [{ type: "text", text: `Item ${i + 1}` } as Inline]
      const rest = Object.fromEntries(Object.entries(r).filter(([k]) => k !== nameKey && !(k === "key" && nameKey)))
      const meta: Inline[] | undefined = nameKey && nameKey !== "key" && isStr(r.key) ? [{ type: "text", text: r.key, mono: true }] : undefined
      return { title, meta, body: objectBlocks(rest, q, ctx, Math.max(depth, 1) + 1), href: href(r), ...(nameKey && valuePointer(r[nameKey], at(q, nameKey)) ? { pointer: valuePointer(r[nameKey], at(q, nameKey)) } : {}) }
    }),
  }]
}

/** A table cell: a list of entries stacks one per line. */
function cellRuns(v: unknown, p: string, ctx: Ctx): Inline[] {
  if (v === undefined) return []
  if (isStr(v) && clauses(v)) return clauses(v)!.flatMap((x, i) => [...(i ? [{ type: "text", text: "", newline: true } as Inline] : []), ...strRuns(x)])
  if (Array.isArray(v) && v.length && !v.every((x) => isStr(x) && x.length <= 48)) {
    return v.flatMap((x, i) => [...(i ? [{ type: "text", text: "", newline: true } as Inline] : []), ...inl(x, at(p, i), ctx)])
  }
  return inl(v, p, ctx)
}
