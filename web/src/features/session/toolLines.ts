// Readable tool lines: a per-tool formatter keyed on the tool name turns a call's recorded
// arguments (and, once it finished, its result) into a verb and a target, e.g.
// "Read noctra.example/product" or "Searched “occupancy sensor price” · 4 results".
//
// Pure. Each formatter picks the few fields that say what the call did (a host and path, a
// query, an artifact key) and nothing else: no query strings or credentials from a URL, no
// content being saved, no long text. A tool without a formatter gets no line; the row then
// shows the tool name and the generic argument summary.

import type { ToolLine, ToolPart } from "./types"

type State = ToolPart["state"]

/** The three forms of a verb: what was tried (refused, failed), what runs, what was done. */
type Verbs = readonly [base: string, doing: string, done: string]

interface Shape { verbs: Verbs; target?: string; note?: string }

const str = (v: unknown): string | undefined => (typeof v === "string" && v.trim() ? v : undefined)
const num = (v: unknown): number | undefined => (typeof v === "number" && Number.isFinite(v) ? v : undefined)
const obj = (v: unknown): Record<string, unknown> => (v && typeof v === "object" && !Array.isArray(v) ? v as Record<string, unknown> : {})
const arr = (v: unknown): unknown[] => (Array.isArray(v) ? v : [])

/** Cuts a text to `n` characters on one line. */
export function clip(s: string, n = 60): string {
  const one = s.replace(/\s+/g, " ").trim()
  return one.length > n ? `${one.slice(0, n - 1)}…` : one
}

const quoted = (s: string, n = 60) => `“${clip(s, n)}”`
const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`

/** "https://user:pw@noctra.example/product/?q=1#top" → "noctra.example/product": host and path only. */
export function hostPath(url: string): string {
  try {
    const u = new URL(url)
    const path = u.pathname.replace(/\/+$/, "")
    return clip(`${u.hostname}${path}`, 80)
  } catch {
    // Not a URL: drop anything after ? or #, and any user:password@ before the host.
    return clip(url.replace(/^[a-z][a-z0-9+.-]*:\/\//i, "").replace(/^[^/@]*@/, "").split(/[?#]/)[0].replace(/\/+$/, ""), 80)
  }
}

/** A ref or path with no query, fragment or user:password@ (a web/ ref can carry all three). */
const bare = (ref: string) => ref.split(/[?#]/)[0].replace(/^(web\/|[a-z][a-z0-9+.-]*:\/\/)[^/@]*@/i, "$1")

/** An input ref without its "input/" prefix; other refs (web/…, artifacts) bare. */
const refName = (ref: string) => clip(bare(ref).replace(/^input\//, ""), 80)

/** "lines 1–30" from offset and limit, or "section 2". */
function lineWindow(a: Record<string, unknown>): string | undefined {
  const offset = num(a.offset)
  const limit = num(a.limit)
  if (offset != null && limit != null) return `lines ${offset}–${offset + limit - 1}`
  if (offset != null) return `from line ${offset}`
  if (limit != null) return `lines 1–${limit}`
  const section = num(a.section)
  return section != null ? `section ${section}` : undefined
}

/** The `data` of a tool's JSON result, when it parses (a truncated result does not). */
function data(result?: string): Record<string, unknown> | undefined {
  if (!result) return undefined
  try { return obj(obj(JSON.parse(result)).data) } catch { return undefined }
}

/** "4 results" from a list in the result, when the result is whole. */
function counted(result: string | undefined, key: string, one: string): string | undefined {
  const d = data(result)
  return d && Array.isArray(d[key]) ? plural(d[key].length, one) : undefined
}

/** A search's terms: a query string, or the words of an all_of / any_of list. */
function terms(a: Record<string, unknown>): string | undefined {
  const q = str(a.query) ?? str(a.q) ?? str(a.text)
  if (q) return q
  const words = [...arr(a.terms), ...arr(a.all_of), ...arr(a.any_of)].flat(2).filter((w): w is string => typeof w === "string")
  return words.length ? words.join(" ") : undefined
}

type Formatter = (a: Record<string, unknown>, result?: string) => Shape | undefined

const READ: Verbs = ["Read", "Reading", "Read"]
const SEARCH: Verbs = ["Search", "Searching", "Searched"]
const LIST: Verbs = ["List", "Listing", "Listed"]

/** The formatters, keyed on the tool name. */
export const FORMATTERS: Record<string, Formatter> = {
  fetch_url: (a) => {
    const url = str(a.url)
    return url ? { verbs: ["Fetch", "Reading", "Read"], target: hostPath(url), note: lineWindow(a) } : undefined
  },
  web_search: (a, r) => {
    const q = terms(a)
    return q ? { verbs: SEARCH, target: quoted(q), note: counted(r, "results", "result") } : undefined
  },
  read_document: (a) => {
    const ref = str(a.ref)
    return ref ? { verbs: READ, target: refName(ref), note: lineWindow(a) } : undefined
  },
  search_inputs: (a, r) => {
    const q = terms(a)
    return q ? { verbs: ["Search inputs for", "Searching inputs for", "Searched inputs for"], target: quoted(q), note: counted(r, "hits", "hit") } : undefined
  },
  list_inputs: (a) => {
    const kinds = arr(a.kinds).filter((k): k is string => typeof k === "string")
    return { verbs: LIST, target: "inputs", note: kinds.length ? clip(`kinds: ${kinds.join(", ")}`, 70) : undefined }
  },
  save_artifact: (a) => {
    const kind = str(a.kind)
    if (!kind) return undefined
    const key = str(a.key)
    return { verbs: ["Save", "Saving", "Saved"], target: clip(key ? `${kind}/${key}` : kind, 80) }
  },
  read_artifact: (a) => {
    const ref = str(a.ref) ?? str(a.kind)
    return ref ? { verbs: READ, target: refName(ref) } : undefined
  },
  list_sources: (a) => ({ verbs: LIST, target: "sources", note: str(a.folder) ? `in ${clip(str(a.folder)!, 40)}` : undefined }),
  read_source: (a) => {
    const path = str(a.path)
    return path ? { verbs: READ, target: refName(path) } : undefined
  },
  search_publications: (a, r) => {
    const q = terms(a)
    return q ? { verbs: ["Search publications for", "Searching publications for", "Searched publications for"], target: quoted(q), note: counted(r, "hits", "hit") } : undefined
  },
  fetch_publication: (a) => {
    const id = str(a.id)
    return id ? { verbs: ["Fetch publication", "Reading publication", "Read publication"], target: clip(id, 40) } : undefined
  },
  list_templates: () => ({ verbs: LIST, target: "templates" }),
  read_template: (a) => {
    const t = str(a.template)
    return t ? { verbs: ["Read template", "Reading template", "Read template"], target: clip(t, 60) } : undefined
  },
  read_form: (a) => {
    const t = str(a.template)
    return t ? { verbs: ["Read form", "Reading form", "Read form"], target: refName(t) } : undefined
  },
  fill_form: (a, r) => {
    const saved = str(data(r)?.saved)
    const t = str(a.template)
    const key = str(a.key) ?? str(a.candidate)
    const fields = arr(a.fields).length
    const note = [key ? `for ${clip(key, 30)}` : undefined, fields ? plural(fields, "field") : undefined].filter(Boolean).join(" · ")
    return { verbs: ["Fill a form", "Filling a form", "Filled a form"], target: saved ? clip(bare(saved), 60) : t ? refName(t) : undefined, note: note || undefined }
  },
  send_packet: (a) => {
    const packet = str(a.packet)
    const to = str(a.recipient)
    return packet ? { verbs: ["Send", "Asking to send", "Asked to send"], target: clip(packet, 60), note: to ? `to ${clip(to, 40)}` : undefined } : undefined
  },
  ask: (a) => {
    const q = str(a.question) ?? str(obj(arr(a.questions)[0]).text)
    return { verbs: ["Ask", "Asking", "Asked"], target: q ? quoted(q, 70) : undefined }
  },
  finish: (a) => {
    const s = str(a.summary)
    return { verbs: ["Finish", "Finishing", "Finished"], target: s ? quoted(s, 60) : undefined }
  },
}

/**
 * The readable line for a call of `name` in `state`, or undefined when the tool has no
 * formatter or its arguments are not the shape the formatter reads.
 */
export function toolLine(name: string, args: unknown, state: State, result?: string): ToolLine | undefined {
  const f = FORMATTERS[name]
  if (!f) return undefined
  const shape = f(obj(args), state === "done" ? result : undefined)
  if (!shape) return undefined
  const [base, doing, done] = shape.verbs
  const verb = state === "running" ? doing : state === "done" ? done : base
  return { verb, target: shape.target, note: shape.note }
}

/** One line of text for a tool line: "Reading noctra.example/product". */
export const lineText = (l: ToolLine) => [l.verb, l.target].filter(Boolean).join(" ")

/**
 * Tools whose target is the model's own free text (a question, a summary, a search query): the
 * header names what they do without quoting it, so no model-written words reach the header.
 */
const NEUTRAL: Record<string, string> = {
  ask: "Asking you a question", finish: "Finishing up", web_search: "Searching the web",
  search_inputs: "Searching inputs", search_publications: "Searching publications",
}

/** What a running call does, for the chat header: "Reading noctra.example/product". */
export function toolActivity(name: string, args: unknown): string {
  if (NEUTRAL[name]) return NEUTRAL[name]
  const line = toolLine(name, args, "running")
  return line ? lineText(line) : `Running ${name}`
}
