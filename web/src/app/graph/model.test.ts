import { describe, expect, it } from "vitest"
import { Graph, Impact } from "@/api/schemas"
import { impactFixture } from "@/test/fixtures/impact"
import { buildGraphModel, CONTROLS_W, FIT_PAD, fitPadding, layoutModel, NODE_H, NODE_W, openingViewport, queryParts, READABLE, slotOf, visibleInset } from "./model"
import { highlightOf } from "./impact"

const graph = Graph.parse(impactFixture("graph"))
const impact = Impact.parse(impactFixture("impact-source-change"))

describe("buildGraphModel: the layout input", () => {
  it("draws every node and edge as sent when every version is shown and nothing folds", () => {
    const m = buildGraphModel(graph, { allVersions: true, groupAbove: Infinity })
    expect(m.nodes).toHaveLength(graph.nodes.length)
    expect(m.edges.length).toBeGreaterThan(0)
    expect(m.nodes.find((n) => n.id === "input/disclosures/history.csv@v2")).toMatchObject({ type: "record", label: "disclosures/history.csv", changed: true, tone: "changed" })
    expect(m.nodes.filter((n) => n.type === "query")).toHaveLength(4)
    // a revision edge joins two versions of one slot
    expect(m.edges.some((e) => e.type === "revision_of" && e.from === "patent.extraction/C1@v1" && e.to === "patent.extraction/C1@v2")).toBe(true)
  })

  it("folds a slot's versions into its latest node, with no edge from a node to itself", () => {
    const m = buildGraphModel(graph, { groupAbove: Infinity })
    const slots = new Set(graph.nodes.map((n) => slotOf(n.id)))
    expect(m.nodes).toHaveLength(slots.size)
    const ext = m.nodes.find((n) => slotOf(n.id) === "patent.extraction/C1")!
    expect(ext.id).toBe("patent.extraction/C1@v2")
    expect(ext.versions).toEqual([1, 2])
    expect(ext.sub).toBe("patent.extraction/C1 · v1, v2")
    // the packet's open review: v1 is still the latest, its pending revision not yet in the graph
    expect(m.nodes.find((n) => slotOf(n.id) === "patent.packet/C1")).toMatchObject({ id: "patent.packet/C1@v1", freshness: "pending_revision", versions: [1] })
    // a search's two runs fold like versions, the re-run's changed hits kept
    expect(m.nodes.filter((n) => n.type === "query")).toHaveLength(2)
    expect(m.nodes.filter((n) => n.type === "query").every((n) => n.changed && n.versions.join() === "1,2")).toBe(true)
    expect(m.edges.every((e) => e.from !== e.to)).toBe(true)
    expect(m.edges.some((e) => e.type === "revision_of")).toBe(false)
    expect(new Set(m.edges.map((e) => e.id)).size).toBe(m.edges.length)
  })

  it("keeps the strongest edge type when folding joins two edges", () => {
    const g = Graph.parse({ nodes: [{ id: "input/a.csv@v1", type: "record" }, { id: "x@v1" }, { id: "x@v2", latest: true }],
      edges: [{ from: "input/a.csv@v1", to: "x@v1", type: "read" }, { from: "input/a.csv@v1", to: "x@v2", type: "cite" }] })
    expect(buildGraphModel(g).edges).toEqual([expect.objectContaining({ from: "input/a.csv@v1", to: "x@v2", type: "cite" })])
  })

  it("past groupAbove nodes, folds untouched siblings into groups and never folds a changed input", () => {
    expect(buildGraphModel(graph, { allVersions: true }).nodes.some((n) => n.type === "group")).toBe(false) // 60 nodes: not above the default 60
    const m = buildGraphModel(graph, { groupAbove: 20 })
    const groups = m.nodes.filter((n) => n.type === "group")
    expect(groups.map((g) => g.label).sort()).toEqual(expect.arrayContaining(["notes", "publications"]))
    expect(m.nodes.length).toBeLessThanOrEqual(30)
    const pubs = groups.find((g) => g.label === "publications")!
    const disclosures = groups.find((g) => g.label === "disclosures")
    expect(disclosures?.members ?? []).not.toContain("input/disclosures/history.csv@v2")
    expect(m.nodes.some((n) => n.id === "input/disclosures/history.csv@v2")).toBe(true)
    // edges into a group are redrawn from the group, deduplicated
    expect(m.edges.some((e) => e.from === pubs.id)).toBe(true)
    expect(m.hidden).toBeGreaterThan(0)
  })

  it("expands a group the person opened", () => {
    const m = buildGraphModel(graph, { groupAbove: 20, expanded: new Set(["group:input:publications/"]) })
    expect(m.nodes.some((n) => n.id === "group:input:publications/")).toBe(false)
    expect(m.nodes.some((n) => n.id === "input/publications/SYN-PUB-0001.json@v1")).toBe(true)
  })

  it("marks changed, stale and kept from the impact and keeps them out of groups", () => {
    const m = buildGraphModel(graph, { highlight: highlightOf(impact) })
    const tone = (slot: string) => m.nodes.find((n) => slotOf(n.id) === slot)?.tone
    expect(tone("input/disclosures/history.csv")).toBe("changed")
    expect(tone("patent.extraction/C1")).toBe("stale")
    expect(tone("patent.extraction/C2")).toBe("kept")
    expect(tone("input/notes/C2-sensor-placement.md")).toBeUndefined()
    // a change travels from the changed record into the stale extraction, and from a search into the prior art
    expect(m.edges.find((e) => e.from === "input/disclosures/history.csv@v2" && e.to === "patent.extraction/C1@v2")?.hot).toBe(true)
    const search = m.nodes.find((n) => n.type === "query" && n.label.startsWith("terms: sensor"))!
    expect(search.tone).toBe("changed")
    expect(m.edges.find((e) => e.from === search.id && e.to === "patent.prior_art/C1@v2")?.hot).toBe(true)
    expect(m.edges.find((e) => e.to === "patent.extraction/C2@v1")?.hot).toBe(false)
  })

  it("draws only what the change touched when asked", () => {
    const m = buildGraphModel(graph, { highlight: highlightOf(impact), onlyTouched: true })
    // 2 changed records + 2 searches with new hits + 10 stale + 13 kept, of the 48 slots
    expect(m.nodes).toHaveLength(2 + 2 + 10 + 13)
    expect(m.nodes.every((n) => n.tone)).toBe(true)
    expect(m.hidden).toBe(48 - 27)
  })

  it("never groups an artifact that is not current", () => {
    const m = buildGraphModel(graph, { groupAbove: 0 })
    const grouped = new Set(m.nodes.flatMap((n) => n.members ?? []))
    expect(grouped.has("patent.packet/C1@v1")).toBe(false)
    expect(m.nodes.some((n) => n.id === "patent.packet/C1@v1")).toBe(true)
  })
})

describe("layoutModel", () => {
  it("lays out left to right: everything sits right of what it read, inputs in the first column", () => {
    const m = buildGraphModel(graph, { groupAbove: 20 })
    const at = layoutModel(m)
    expect(at.size).toBe(m.nodes.length)
    for (const e of m.edges) expect(at.get(e.to)!.x).toBeGreaterThan(at.get(e.from)!.x + NODE_W / 2)
    const minX = Math.min(...[...at.values()].map((p) => p.x))
    expect(at.get("input/disclosures/history.csv@v2")!.x).toBe(minX)
  })
})

describe("openingViewport", () => {
  const at = [...layoutModel(buildGraphModel(graph)).values()]
  /** Where the laid-out graph lands on screen under a viewport. */
  const onScreen = (v: { x: number; y: number; zoom: number }, ps: { x: number; y: number }[]) => ({
    left: v.x + Math.min(...ps.map((p) => p.x)) * v.zoom, top: v.y + Math.min(...ps.map((p) => p.y)) * v.zoom,
    right: v.x + Math.max(...ps.map((p) => p.x + NODE_W)) * v.zoom, bottom: v.y + Math.max(...ps.map((p) => p.y + NODE_H)) * v.zoom,
  })

  it("keeps padding on every side and the zoom controls clear", () => {
    expect(visibleInset()).toEqual({ top: FIT_PAD, right: FIT_PAD + CONTROLS_W, bottom: FIT_PAD, left: FIT_PAD })
    expect(visibleInset({ right: 500 })).toEqual({ top: FIT_PAD, right: FIT_PAD + CONTROLS_W + 500, bottom: FIT_PAD, left: FIT_PAD })
    expect(fitPadding(visibleInset({ right: 500 }))).toEqual({ top: "24px", right: "572px", bottom: "24px", left: "24px" })
  })
  it("shows the whole graph centred in the visible area when it fits at a readable zoom", () => {
    const ps = [{ x: 0, y: 0 }, { x: 300, y: 100 }]
    const v = openingViewport(ps, 1200, 800)
    expect(v.zoom).toBe(1)
    const s = onScreen(v, ps), i = visibleInset()
    expect(s.left - i.left).toBeCloseTo(1200 - i.right - s.right)
    expect(s.top - i.top).toBeCloseTo(800 - i.bottom - s.bottom)
  })
  it("never opens below a readable zoom: a wide graph starts at its inputs, inside the padding", () => {
    const v = openingViewport(at, 520, 380)
    expect(v.zoom).toBe(READABLE)
    const s = onScreen(v, at)
    expect(s.left).toBeCloseTo(FIT_PAD)
    expect(s.top).toBeCloseTo(FIT_PAD)
  })
  it("fits inside what a panel leaves visible, never under it", () => {
    const ps = [{ x: 0, y: 0 }, { x: 500, y: 200 }]
    const v = openingViewport(ps, 1400, 800, visibleInset({ right: 600 }))
    const s = onScreen(v, ps)
    expect(s.left).toBeGreaterThanOrEqual(FIT_PAD)
    expect(s.right).toBeLessThanOrEqual(1400 - 600 - FIT_PAD - CONTROLS_W + 1e-6)
    // Too little room left beside the panel: a readable zoom from the left edge, still not at x=0.
    const tight = openingViewport(at, 900, 600, visibleInset({ right: 600 }))
    expect(tight.zoom).toBe(READABLE)
    expect(onScreen(tight, at).left).toBeCloseTo(FIT_PAD)
  })
  it("never starts a node at the canvas edge, whatever the size", () => {
    for (const [w, h] of [[1440, 900], [1280, 800], [700, 500], [320, 240]]) {
      const s = onScreen(openingViewport(at, w, h), at)
      expect(s.left).toBeGreaterThanOrEqual(FIT_PAD - 1e-6)
      expect(s.top).toBeGreaterThanOrEqual(FIT_PAD - 1e-6)
    }
  })
})

describe("layoutModel with only what the change touched", () => {
  it("still puts the changed inputs in the first column", () => {
    const m = buildGraphModel(graph, { highlight: highlightOf(impact), onlyTouched: true })
    const at = layoutModel(m)
    const minX = Math.min(...[...at.values()].map((p) => p.x))
    for (const n of m.nodes.filter((x) => x.type === "record")) expect(at.get(n.id)!.x).toBe(minX)
    for (const n of m.nodes.filter((x) => x.type === "query")) expect(at.get(n.id)!.x).toBe(minX)
  })
})

describe("query nodes", () => {
  it("reads a recorded query as its name and its arguments, the telling ones first", () => {
    expect(queryParts('patent.search_inputs?{"kinds":["prior_art_publication"],"limit":1,"terms":["sensor"]}'))
      .toEqual({ name: "patent.search_inputs", args: "terms: sensor · kinds: prior_art_publication · limit: 1" })
    expect(queryParts("list_files")).toEqual({ name: "list_files", args: "" })
  })

  const g = Graph.parse({
    nodes: [
      { id: "input/a.csv@v1", type: "record", label: "a.csv", record: "input/a.csv", version: 1, changed: false, latest: true, doc_key: "D-1" },
      { id: "query:find?{x}@v1", type: "query", label: "find?{x}", query: "find?{x}", version: 1, changed: false, latest: true, freshness: null },
      { id: "art/K@v1", type: "artifact", kind: "art", key: "K", version: 1, label: "Art", freshness: "invalidated", latest: true },
    ],
    edges: [
      { from: "query:find?{x}@v1", to: "art/K@v1", type: "read", detail: { span: null, pointer: null, strength: "strong" } },
      { from: "input/a.csv@v1", to: "art/K@v1", type: "read", detail: { span: null, pointer: null, strength: "weak" } },
    ],
  })

  it("draws a query as its own kind, labelled by its arguments, beside the inputs", () => {
    const m = buildGraphModel(g)
    expect(m.nodes.find((n) => n.id === "query:find?{x}@v1")).toMatchObject({ type: "query", label: "{x}", sub: "find · v1" })
    const at = layoutModel(m)
    expect(at.get("query:find?{x}@v1")!.x).toBe(at.get("input/a.csv@v1")!.x)
  })

  it("is marked changed when the change re-ran it with different hits, and the change travels from it", () => {
    const m = buildGraphModel(g, { highlight: { changed: new Set(["query:find?{x}"]), stale: new Set(["art/K"]), kept: new Set() } })
    expect(m.nodes.find((n) => n.type === "query")?.tone).toBe("changed")
    expect(m.edges.find((e) => e.from === "query:find?{x}@v1")?.hot).toBe(true)
  })

  it("is never folded into a group", () => {
    const m = buildGraphModel(g, { groupAbove: 0 })
    expect(m.nodes.some((n) => n.type === "query")).toBe(true)
  })
})
