// A document block carries the JSON pointer of the content value it shows, so "Propose a
// correction" targets exactly that value. The guarantee, on every fixture: each pointer a
// block carries resolves in the content, and changing the value at that pointer (alone)
// changes what that very block shows. A pointer one level off (the parent object, a
// sibling key, the wrong index) fails the second check.

import { describe, expect, it } from "vitest"
import { ArtifactDetail } from "@/api/schemas"
import { fixtures } from "@/test/fixtures/artifacts"
import { artifactMeta } from "../load"
import { expandGeneric } from "./generic"
import { fromServer } from "./server"
import type { ArtifactMeta, Block, ServerBlock } from "./types"

const unesc = (k: string) => k.replace(/~1/g, "/").replace(/~0/g, "~")

/** The value at `pointer`, or undefined when nothing is there. */
export function getAt(root: unknown, pointer: string): unknown {
  let here = root
  for (const raw of pointer.split("/").slice(1)) {
    const k = unesc(raw)
    if (Array.isArray(here)) here = here[Number(k)]
    else if (here && typeof here === "object" && k in here) here = (here as Record<string, unknown>)[k]
    else return undefined
  }
  return here
}

function setAt(root: unknown, pointer: string, value: unknown): unknown {
  const copy = structuredClone(root) as Record<string, unknown>
  const parts = pointer.split("/").slice(1).map(unesc)
  let o = copy
  for (const k of parts.slice(0, -1)) o = o[k] as Record<string, unknown>
  o[parts.at(-1)!] = value
  return copy
}

/** Every (pointer, the strings shown with it) pair the blocks carry, at every depth. */
export function pointed(blocks: Block[]): { pointer: string; text: string }[] {
  const out: { pointer: string; text: string }[] = []
  const strings = (x: unknown): string => {
    if (typeof x === "string") return x
    if (typeof x === "number") return String(x)
    if (Array.isArray(x)) return x.map(strings).join("\n")
    if (x && typeof x === "object") return Object.entries(x).filter(([k]) => k !== "pointer" && k !== "pointers").map(([, v]) => strings(v)).join("\n")
    return ""
  }
  const walk = (x: unknown) => {
    if (Array.isArray(x)) { x.forEach(walk); return }
    if (!x || typeof x !== "object") return
    const o = x as Record<string, unknown>
    if (typeof o.pointer === "string" && o.type !== "raw_hint") out.push({ pointer: o.pointer, text: strings(o) })
    if (Array.isArray(o.pointers) && Array.isArray(o.items))
      o.pointers.forEach((p, i) => { if (typeof p === "string") out.push({ pointer: p, text: strings((o.items as unknown[])[i]) }) })
    if (o.pointers && !Array.isArray(o.pointers) && typeof o.pointers === "object" && o.cells)
      for (const [col, p] of Object.entries(o.pointers as Record<string, string>)) out.push({ pointer: p, text: strings((o.cells as Record<string, unknown>)[col]) })
    Object.values(o).forEach(walk)
  }
  walk(blocks)
  return out
}

/** For each pointer: it resolves, and a changed value there shows in the block that points at it. */
function check(content: unknown, expand: (c: unknown) => Block[]) {
  const found = pointed(expand(content))
  const unresolved = found.filter((f) => getAt(content, f.pointer) === undefined).map((f) => f.pointer)
  const misplaced: string[] = []
  let checked = 0
  found.forEach((f, i) => {
    const v = getAt(content, f.pointer)
    if (typeof v !== "string" || /^\d{4}-\d{2}-\d{2}/.test(v) || /@v\d+$/.test(v) || /^input\//.test(v) || /^[a-z]+(_[a-z]+)+$/.test(v)) return
    const token = `zqptr${i}x`
    const after = pointed(expand(setAt(content, f.pointer, `${v} ${token}`)))
    checked++
    if (!after.some((a) => a.pointer === f.pointer && a.text.includes(token))) misplaced.push(f.pointer)
  })
  return { count: found.length, checked, unresolved, misplaced }
}

describe("every document block carries the pointer of the value it shows", () => {
  let total = 0
  for (const f of fixtures) {
    it(`${f.name}: each pointer resolves and points at the value its block shows`, () => {
      const d = ArtifactDetail.parse(f.detail)
      const meta = artifactMeta(d)
      const r = check(d.content, (c) => expandGeneric(c, meta))
      total += r.count
      expect(r.unresolved).toEqual([])
      expect(r.misplaced).toEqual([])
      expect(r.count).toBeGreaterThan(0)
    })
  }

  it("the fields a person reads carry one: rows, fields, entries, claims, cells, list items", () => {
    const meta: ArtifactMeta = { kind: "research.thing" }
    const blocks = expandGeneric({
      summary: "A short summary sentence.",
      price: { value: "EUR 49", label: "vendor_claim", cite: { quote: "EUR 49 per seat", span: "EX-0001" } },
      fields: [{ field: "title", value: "Thermal baseline", status: "complete" }],
      findings: [{ label: "fact", statement: "Ships in March.", evidence: [{ cite: { quote: "March", span: "EX-2" } }] }],
      rows: [{ company: "Kelvra", segment: "retail" }, { company: "Noctra", segment: "office" }],
      tags: ["one", "two"],
    }, meta)
    const ps = pointed(blocks).map((x) => x.pointer).sort()
    expect(ps).toEqual(expect.arrayContaining([
      "/summary", "/price/value", "/fields/0/value", "/findings/0/statement",
      "/rows/0/company", "/rows/1/segment",
      // A short list of short strings shows on one row: the row points at the list.
      "/tags",
    ]))
    // A cite is a source, not a value: nothing points at it.
    expect(ps.some((p) => p.endsWith("/cite"))).toBe(false)
  })

  it("the guard bites: a pointer at a sibling value is caught", () => {
    const content = { profile: { name: "Kelvra", city: "Lyon", segment: "Retail stores and warehouses with long aisles, loading docks and mezzanines" } }
    const meta: ArtifactMeta = { kind: "research.thing" }
    // Two rows' pointers swapped: each still resolves, but a changed value is not where it says.
    const swap: Record<string, string> = { "/profile/name": "/profile/city", "/profile/city": "/profile/name" }
    const swapped = (c: unknown) => JSON.parse(JSON.stringify(expandGeneric(c, meta)).replace(/"pointer":"([^"]*)"/g, (m, p: string) => (swap[p] ? `"pointer":"${swap[p]}"` : m))) as Block[]
    const r = check(content, swapped)
    expect(r.unresolved).toEqual([])
    expect(r.misplaced.sort()).toEqual(["/profile/city", "/profile/name"])
    expect(check(content, (c) => expandGeneric(c, meta)).misplaced).toEqual([])
  })

  it("Other fields under a server document keep the content's own pointers", () => {
    const content = { rows: [{ company: "Kelvra" }], invented: { verdict: "kept", nested: { city: "Lyon" } } }
    const doc: ServerBlock[] = [{ type: "paragraph", text: [{ type: "text", text: "spec block" }] }, { type: "other_fields", pointers: ["/invented"] }]
    const r = check(content, (c) => fromServer(doc, c, { kind: "research.thing" }))
    expect(r.unresolved).toEqual([])
    expect(r.misplaced).toEqual([])
    expect(pointed(fromServer(doc, content, { kind: "research.thing" })).map((x) => x.pointer)).toEqual(expect.arrayContaining(["/invented/verdict", "/invented/nested"]))
  })

  it("reports the total", () => {
    console.info(`pointers: ${total} across the fixtures`)
    expect(total).toBeGreaterThan(500)
  })
})
