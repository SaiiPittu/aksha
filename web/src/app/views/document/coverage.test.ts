// The guarantee: the generic expander never drops a field. Each leaf of the content is checked
// at its own field: the leaf alone is changed to a unique sentinel of the same type and shape
// (a number to an unused number, a string to one carrying a unique token, a date to an unused
// date, a ref to one keyed by the token, a boolean flipped), the content is expanded again, and
// the sentinel must appear in that document (a flipped boolean must change it). A value that
// happens to match some other field ("2" in "v2", "no" in "not") can no longer pass.
//
// What counts as appearing: every string the document's blocks carry, except a block's content
// pointer (pointers.test.ts), which is never shown. Each renderer puts those
// strings in the DOM as text: on the page, in a hover card (a cite's quote, label, passage,
// page and date), or in an accessible name (a file chip shows the basename and names the file;
// a labelled ref link carries its ref as screen-reader text; a row's open button names its
// ref). A value only in an attribute nobody sees (a title) would not count, and no block
// keeps one there. The renderers are checked to put those strings in as text by
// hostile.test.tsx. A leaf may instead be covered by a Raw JSON hint whose pointer covers it.
//
// The sentinels follow the transforms the document applies, listed in sentinel(): an enum
// value is humanized (its token survives), a date shows as written, a ref by its key, a file
// by its basename, a long hash by its first characters, a record by its host and path with
// the hash shortened.

import { describe, expect, it } from "vitest"
import { ArtifactDetail } from "@/api/schemas"
import { fixture, fixtures } from "@/test/fixtures/artifacts"
import { artifactMeta } from "../load"
import { expandGeneric, REF_RE } from "./generic"
import { fromServer } from "./server"
import type { ArtifactMeta, Block, ServerBlock } from "./types"
import liveMatrix from "@/test/fixtures/views/research.matrix.live-research.json"
import fakeMatrix from "@/test/fixtures/views/research.matrix.fake-research.json"

type Value = string | number | boolean
type Leaf = { pointer: string; value: Value }

const esc = (k: string) => k.replace(/~/g, "~0").replace(/\//g, "~1")
const unesc = (k: string) => k.replace(/~1/g, "/").replace(/~0/g, "~")

export function leaves(v: unknown, p = ""): Leaf[] {
  if (Array.isArray(v)) return v.flatMap((x, i) => leaves(x, `${p}/${i}`))
  if (v && typeof v === "object") return Object.entries(v).flatMap(([k, x]) => leaves(x, `${p}/${esc(k)}`))
  if (typeof v === "string" || typeof v === "number" || typeof v === "boolean") return [{ pointer: p, value: v }]
  return [] // null renders as "Not filled"; it carries no value to lose
}

function setAt(root: unknown, pointer: string, value: Value): unknown {
  const copy = structuredClone(root)
  const parts = pointer.split("/").slice(1).map(unesc)
  let o = copy as Record<string, unknown>
  for (const k of parts.slice(0, -1)) o = o[k] as Record<string, unknown>
  o[parts.at(-1)!] = value
  return copy
}

/** Every string the blocks carry, lower-cased; a boolean a block carries is kept as key=value. */
function docText(blocks: Block[]): string {
  const out: string[] = []
  const walk = (x: unknown) => {
    if (typeof x === "string") out.push(x)
    else if (typeof x === "number") out.push(String(x))
    else if (Array.isArray(x)) x.forEach(walk)
    else if (x && typeof x === "object") Object.entries(x).forEach(([k, v]) => {
      // A block's content pointer is never shown as text (a raw hint's is its link): it counts for nothing.
      if (k === "pointers" || (k === "pointer" && (x as { type?: unknown }).type !== "raw_hint")) return
      if (typeof v === "boolean") out.push(`${k}=${v}`)
      else walk(v)
    })
  }
  walk(blocks)
  return out.join("\n").toLowerCase()
}

const hints = (blocks: Block[]): string[] => {
  const out: string[] = []
  const walk = (x: unknown) => {
    if (Array.isArray(x)) x.forEach(walk)
    else if (x && typeof x === "object") {
      const o = x as Record<string, unknown>
      if (o.type === "raw_hint" && typeof o.pointer === "string" && o.pointer) out.push(o.pointer)
      Object.values(o).forEach(walk)
    }
  }
  walk(blocks)
  return out
}

/** A unique lower-case token per leaf: "xq" plus letters. */
const token = (i: number) => {
  let s = "", n = i + 26 * 26
  while (n > 0) { s = String.fromCharCode(97 + (n % 26)) + s; n = Math.floor(n / 26) }
  return `xq${s}`
}
const DATE = /^\d{4}-\d{2}-\d{2}(T[\d:.]+Z?)?$/
const FILE = /^input\/[^\s]+\.[A-Za-z0-9]{1,5}$/
const ENUM = /^[a-z]+(?:_[a-z]+)+$/
const SHA = /^sha256:[0-9a-f]{16,}$/

/** The leaf changed to a sentinel of the same shape, and the text that must then appear. */
export function sentinel(v: Value, i: number): { value: Value; expect: string } | { flip: true; value: boolean } {
  if (typeof v === "boolean") return { flip: true, value: !v }
  if (typeof v === "number") { const n = 8_100_000 + i; return { value: n, expect: String(n) } }
  const t = token(i)
  if (REF_RE.test(v)) { const [slot, ver] = v.split("@"); const kind = slot.split("/")[0]; return { value: `${kind}/${t}@${ver}`, expect: t } }
  if (FILE.test(v)) return { value: v.replace(/(\.[A-Za-z0-9]{1,5})$/, `.${t}$1`), expect: t }
  if (DATE.test(v)) {
    const d = new Date(Date.UTC(1200, 0, 1) + i * 86_400_000).toISOString().slice(0, 10)
    return { value: d, expect: d }
  }
  // A record with a content hash shows the hash shortened to 8 characters: the token goes in the path.
  if (/@sha256:[0-9a-f]+$/.test(v)) return { value: v.replace("@sha256:", `.${t}@sha256:`), expect: t }
  if (SHA.test(v)) { const hex = i.toString(16).padStart(12, "0"); return { value: `sha256:${hex}${"0".repeat(52)}`, expect: `sha256:${hex}` } }
  if (ENUM.test(v)) return { value: `zq_${t}`, expect: t }
  return { value: `${v} ${t}`, expect: t }
}

export function coverage(content: unknown, meta: ArtifactMeta, expand: (c: unknown) => Block[] = (c) => expandGeneric(c, meta), under?: string[]) {
  const base = docText(expand(content))
  const all = leaves(content).filter((l) => !under || under.some((p) => l.pointer === p || l.pointer.startsWith(`${p}/`)))
  const result = { total: all.length, rendered: 0, hinted: 0, missing: [] as string[] }
  all.forEach((l, i) => {
    const s = sentinel(l.value, i)
    const blocks = expand(setAt(content, l.pointer, s.value))
    const text = docText(blocks)
    const shown = "flip" in s ? text !== base : text.includes(s.expect.toLowerCase())
    if (shown) result.rendered++
    else if (hints(blocks).some((h) => l.pointer === h || l.pointer.startsWith(`${h}/`))) result.hinted++
    else result.missing.push(`${l.pointer} = ${JSON.stringify(l.value).slice(0, 80)}`)
  })
  return result
}

/** Shapes the fixtures do not hold but the agents may write. */
const EDGE: [string, unknown][] = [
  ["patent.thing", { total: 57, summary: "the one number must still show" }],
  ["patent.recommendation", { next_action: "collect_more_evidence", rule: { id: "R-ZETA", text: "serves a top priority" } }],
  ["research.profile", { name: "Zed", prices: [{ unknown: { question: "What does Zed charge?", reason: "not_found", checked: ["record:web/zed.example/pricing@sha256:0123456789abcdef0123"] } }] }],
  ["patent.extraction", { disclosure: { status: "needs_counsel_confirmation", question: "Was it public?", public: "unclear", event_type: "conference poster", date: "2026-02-02" } }],
]

describe("the generic expander never drops a field, each leaf checked at its own field", () => {
  const totals = { total: 0, rendered: 0, hinted: 0 }
  for (const f of fixtures) {
    it(`every leaf of ${f.name} is rendered or hinted`, () => {
      const d = ArtifactDetail.parse(f.detail)
      const c = coverage(d.content, artifactMeta(d))
      totals.total += c.total; totals.rendered += c.rendered; totals.hinted += c.hinted
      expect(c.missing).toEqual([])
    })
  }
  for (const [kind, content] of EDGE) {
    it(`every leaf of an edge case (${kind}) is rendered or hinted`, () => {
      expect(coverage(content, { kind }).missing).toEqual([])
    })
  }
  it("a value matched elsewhere does not pass: a dropped field is found", () => {
    // "2" also appears in "v2" and "2026"; only the sentinel check tells the rank was dropped.
    const content = { rank: 2, note_ref: "patent.thing/C2@v2", date: "2026-02-02" }
    const c = coverage(content, { kind: "patent.thing" })
    expect(c.missing).toEqual([])
    const leaf = leaves(content).find((l) => l.pointer === "/rank")!
    expect(sentinel(leaf.value, 0)).toEqual({ value: 8_100_000, expect: "8100000" })
  })
  it("reports the totals", () => {
    console.info(`leaf coverage: ${totals.total} leaves, ${totals.rendered} rendered, ${totals.hinted} hinted`)
    expect(totals.total).toBe(4980)
    expect(totals.rendered + totals.hinted).toBe(totals.total)
  })
})

// A kind with a view spec is expanded on the server; the spec's own blocks are fixed by its
// goldens (pytest). Every top-level key the spec leaves unbound reaches the shell only as a
// pointer in `other_fields`, and the shell renders it with the generic expander: those values
// are held to the same guarantee, each leaf changed alone with the server's blocks unchanged.
describe("a value reachable only through other_fields is never dropped", () => {
  const unbound = (doc: ServerBlock[]) => doc.flatMap((b) => (b.type === "other_fields" ? b.pointers : []))
  const viaServer = (doc: ServerBlock[], meta: ArtifactMeta) => (c: unknown) => fromServer(doc, c, meta)

  for (const f of fixtures) {
    it(`every leaf of ${f.name} is rendered or hinted when a spec binds none of it`, () => {
      const d = ArtifactDetail.parse(f.detail)
      const content = d.content as Record<string, unknown>
      const doc: ServerBlock[] = [{ type: "other_fields", pointers: Object.keys(content).map((k) => `/${k.replace(/~/g, "~0").replace(/\//g, "~1")}`) }]
      const meta = artifactMeta(d)
      const c = coverage(content, meta, viaServer(doc, meta), unbound(doc))
      expect(c.total).toBe(leaves(content).length)
      expect(c.missing).toEqual([])
    })
  }

  for (const [group, golden] of [["fake-research", fakeMatrix], ["live-research", liveMatrix]] as const) {
    it(`a key a model invents beside the ${group} matrix spec still shows`, () => {
      const d = ArtifactDetail.parse(fixture(`${group}/research.matrix@v1`).detail)
      const content = { ...(d.content as object), invented: { verdict: "kept", counts: [3, 4], flag: true, nested: { at: "2026-01-02" } } }
      const doc: ServerBlock[] = [...(golden as ServerBlock[]), { type: "other_fields", pointers: ["/invented"] }]
      const meta = artifactMeta(d)
      const c = coverage(content, meta, viaServer(doc, meta), unbound(doc))
      expect(c.total).toBe(5)
      expect(c.missing).toEqual([])
    })
  }

  it("the guard bites: a document that drops other_fields loses those values", () => {
    const d = ArtifactDetail.parse(fixture("live-research/research.matrix@v1").detail)
    const content = { ...(d.content as object), invented: { verdict: "kept" } }
    const meta = artifactMeta(d)
    const c = coverage(content, meta, viaServer(liveMatrix as ServerBlock[], meta), ["/invented"])
    expect(c.missing).toEqual(['/invented/verdict = "kept"'])
  })
})
