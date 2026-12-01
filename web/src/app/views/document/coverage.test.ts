// The guarantee: the generic expander never drops a field. Every leaf of the content is either
// rendered in the document (as written, or through one of the transforms listed below) or
// reachable through a Raw JSON hint whose pointer covers it. The document's text is every
// string the blocks carry; the hostile-text test checks those strings render as text.

import { describe, expect, it } from "vitest"
import { ArtifactDetail } from "@/api/schemas"
import { fixtures } from "@/test/fixtures/artifacts"
import { artifactMeta } from "../load"
import { expandGeneric } from "./generic"
import { enumLabel, GRID_STATE, humanize } from "./labels"
import type { ArtifactMeta, Block } from "./types"

type Leaf = { pointer: string; key: string; value: string | number | boolean }

const esc = (k: string) => k.replace(/~/g, "~0").replace(/\//g, "~1")

export function leaves(v: unknown, p = "", key = ""): Leaf[] {
  if (Array.isArray(v)) return v.flatMap((x, i) => leaves(x, `${p}/${i}`, key))
  if (v && typeof v === "object") return Object.entries(v).flatMap(([k, x]) => leaves(x, `${p}/${esc(k)}`, k))
  if (typeof v === "string" || typeof v === "number" || typeof v === "boolean") return [{ pointer: p, key, value: v }]
  return [] // null renders as "Not filled"; it carries no value to lose
}

/** Every string the blocks carry, lower-cased: what the reader can see or open. A boolean a
 *  block carries is a flag its renderer shows in words ("Required", "Optional"): kept as key=value. */
function docText(blocks: Block[]): string {
  const out: string[] = []
  const walk = (x: unknown) => {
    if (typeof x === "string") out.push(x)
    else if (typeof x === "number") out.push(String(x))
    else if (Array.isArray(x)) x.forEach(walk)
    else if (x && typeof x === "object") Object.entries(x).forEach(([k, v]) => (typeof v === "boolean" ? out.push(`${k}=${v}`) : walk(v)))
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

/** The allowed transforms: each gives the forms a value may take in the document. */
const TRANSFORMS: { name: string; forms: (s: string) => string[] }[] = [
  { name: "as written", forms: (s) => [s] },
  { name: "humanized (enum values, field names)", forms: (s) => [humanize(s)] },
  { name: "enum label", forms: (s) => [enumLabel(s).text, GRID_STATE[s]?.text].filter(Boolean) as string[] },
  { name: "split clauses (every part shown)", forms: (s) => (s.split(/;\s+/).length >= 3 ? [s.split(/;\s+/).join("\n")] : []) },
  { name: "short hash", forms: (s) => (/^sha256:[0-9a-f]{16,}$/.test(s) ? [s.slice(0, 19)] : []) },
  { name: "page or record shown by host and path", forms: (s) => [s.replace(/^https?:\/\//, "").replace(/^record:/, "").replace(/^web\//, "").replace(/@sha256:.*$/, "")] },
]

/** Booleans that read as words rather than Yes or No. */
const FLAG_WORDS: Record<string, [string, string]> = { hidden: ["hidden on the page", "shown on the page"] }

function rendered(leaf: Leaf, text: string): boolean {
  if (typeof leaf.value === "boolean") {
    const words = FLAG_WORDS[leaf.key]
    return text.includes(`${leaf.key.toLowerCase()}=${leaf.value}`)
      || (!!words && text.includes(words[leaf.value ? 0 : 1]))
      || (text.includes(leaf.value ? "yes" : "no") && text.includes(humanize(leaf.key).toLowerCase()))
  }
  if (typeof leaf.value === "number") return new RegExp(`(^|[^0-9.])${String(leaf.value).replace(".", "\\.")}([^0-9]|$)`).test(text)
  const s = leaf.value.trim()
  if (!s) return true
  return TRANSFORMS.some((t) => t.forms(s).some((f) => {
    if (t.name.startsWith("split")) return f.split("\n").every((part) => text.includes(part.toLowerCase()))
    return f.length > 0 && text.includes(f.toLowerCase())
  }))
}

export function coverage(content: unknown, meta: ArtifactMeta) {
  const blocks = expandGeneric(content, meta)
  const text = docText(blocks), hinted = hints(blocks)
  const all = leaves(content)
  const result = { total: all.length, rendered: 0, hinted: 0, missing: [] as string[] }
  for (const l of all) {
    if (rendered(l, text)) result.rendered++
    else if (hinted.some((h) => l.pointer === h || l.pointer.startsWith(`${h}/`))) result.hinted++
    else result.missing.push(`${l.pointer} = ${JSON.stringify(l.value).slice(0, 80)}`)
  }
  return result
}

/** Shapes the fixtures do not hold but the agents may write. */
const EDGE: [string, unknown][] = [
  ["patent.thing", { total: 57, summary: "the one number must still show" }],
  ["patent.recommendation", { next_action: "collect_more_evidence", rule: { id: "R-ZETA", text: "serves a top priority" } }],
  ["research.profile", { name: "Zed", prices: [{ unknown: { question: "What does Zed charge?", reason: "not_found", checked: ["record:web/zed.example/pricing@sha256:0123456789abcdef0123"] } }] }],
  ["patent.extraction", { disclosure: { status: "needs_counsel_confirmation", question: "Was it public?", public: "unclear", event_type: "conference poster", date: "2026-02-02" } }],
]

describe("the generic expander never drops a field", () => {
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
  it("reports the totals", () => {
    console.info(`leaf coverage: ${totals.total} leaves, ${totals.rendered} rendered, ${totals.hinted} hinted`)
    expect(totals.total).toBeGreaterThan(3000)
  })
})
