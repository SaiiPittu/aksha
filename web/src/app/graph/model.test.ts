import { describe, expect, it } from "vitest"
import { Graph, Impact } from "@/api/schemas"
import { impactFixture } from "@/test/fixtures/impact"
import { buildGraphModel, layoutModel, openingViewport, READABLE, slotOf, NODE_W } from "./model"
import { highlightOf } from "./impact"

const graph = Graph.parse(impactFixture("graph"))
const impact = Impact.parse(impactFixture("impact-source-change"))

describe("buildGraphModel: the layout input", () => {
  it("draws every node and edge as sent when every version is shown and nothing folds", () => {
    const m = buildGraphModel(graph, { allVersions: true, groupAbove: Infinity })
    expect(m.nodes).toHaveLength(graph.nodes.length)
    expect(m.edges.length).toBeGreaterThan(0)
    expect(m.nodes.find((n) => n.id === "input/disclosures/history.csv@v2")).toMatchObject({ type: "record", label: "disclosures/history.csv", changed: true, tone: "changed" })
    // a revision edge joins two versions of one slot
    expect(m.edges.some((e) => e.type === "revision_of" && e.from === "patent.packet/C1@v1" && e.to === "patent.packet/C1@v2")).toBe(true)
  })

  it("folds a slot's versions into its latest node, with no edge from a node to itself", () => {
    const m = buildGraphModel(graph, { groupAbove: Infinity })
    const slots = new Set(graph.nodes.map((n) => slotOf(n.id)))
    expect(m.nodes).toHaveLength(slots.size)
    const ext = m.nodes.find((n) => slotOf(n.id) === "patent.extraction/C1")!
    expect(ext.id).toBe("patent.extraction/C1@v2")
    expect(ext.versions).toEqual([1, 2])
    expect(ext.sub).toBe("patent.extraction/C1 · v1, v2")
    // the packet's open review: v1 is still the latest, the pending v2 folds into it
    expect(m.nodes.find((n) => slotOf(n.id) === "patent.packet/C1")).toMatchObject({ id: "patent.packet/C1@v1", freshness: "pending_revision", versions: [1, 2] })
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
    expect(buildGraphModel(graph).nodes.some((n) => n.type === "group")).toBe(false) // 57 nodes: under the default 60
    const m = buildGraphModel(graph, { groupAbove: 40 })
    const groups = m.nodes.filter((n) => n.type === "group")
    expect(groups.map((g) => g.label).sort()).toEqual(expect.arrayContaining(["notes", "publications", "research.profile"]))
    expect(m.nodes.length).toBeLessThanOrEqual(45)
    const pubs = groups.find((g) => g.label === "publications")!
    expect(pubs.members).not.toContain("input/publications/SYN-PUB-0011.json@v1")
    expect(m.nodes.some((n) => n.id === "input/publications/SYN-PUB-0011.json@v1")).toBe(true)
    // edges into a group are redrawn from the group, deduplicated
    expect(m.edges.some((e) => e.from === pubs.id)).toBe(true)
    expect(m.hidden).toBeGreaterThan(0)
  })

  it("expands a group the person opened", () => {
    const m = buildGraphModel(graph, { groupAbove: 40, expanded: new Set(["group:input:publications/"]) })
    expect(m.nodes.some((n) => n.id === "group:input:publications/")).toBe(false)
    expect(m.nodes.some((n) => n.id === "input/publications/SYN-PUB-0001.json@v1")).toBe(true)
  })

  it("marks changed, stale and kept from the impact and keeps them out of groups", () => {
    const m = buildGraphModel(graph, { highlight: highlightOf(impact) })
    const tone = (slot: string) => m.nodes.find((n) => slotOf(n.id) === slot)?.tone
    expect(tone("input/disclosures/history.csv")).toBe("changed")
    expect(tone("patent.extraction/C1")).toBe("stale")
    expect(tone("research.profile/c01-kelvra-systems")).toBe("kept")
    expect(tone("input/notes/C2-sensor-placement.md")).toBeUndefined()
    // a change travels from the changed record into the stale extraction
    expect(m.edges.find((e) => e.from === "input/disclosures/history.csv@v2" && e.to === "patent.extraction/C1@v2")?.hot).toBe(true)
    expect(m.edges.find((e) => e.to === "research.profile/c01-kelvra-systems@v1")?.hot).toBe(false)
  })

  it("draws only what the change touched when asked", () => {
    const m = buildGraphModel(graph, { highlight: highlightOf(impact), onlyTouched: true })
    expect(m.nodes).toHaveLength(4 + 17 + 17)
    expect(m.nodes.every((n) => n.tone)).toBe(true)
    expect(m.hidden).toBe(57 - 38)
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
    const m = buildGraphModel(graph, { groupAbove: 40 })
    const at = layoutModel(m)
    expect(at.size).toBe(m.nodes.length)
    for (const e of m.edges) expect(at.get(e.to)!.x).toBeGreaterThan(at.get(e.from)!.x + NODE_W / 2)
    const minX = Math.min(...[...at.values()].map((p) => p.x))
    expect(at.get("input/disclosures/history.csv@v2")!.x).toBe(minX)
  })
})

describe("openingViewport", () => {
  const at = [...layoutModel(buildGraphModel(graph)).values()]
  it("shows the whole graph when it fits at a readable zoom", () => {
    const v = openingViewport([{ x: 0, y: 0 }, { x: 300, y: 100 }], 1200, 800)
    expect(v.zoom).toBe(1)
    expect(v.x).toBeCloseTo((1200 - 516) / 2)
  })
  it("never opens below a readable zoom: a wide graph starts at its inputs, on the left", () => {
    const v = openingViewport(at, 520, 380)
    expect(v.zoom).toBe(READABLE)
    const minX = Math.min(...at.map((p) => p.x))
    expect(v.x + minX * v.zoom).toBeCloseTo(16)
  })
})

describe("layoutModel with only what the change touched", () => {
  it("still puts the changed inputs in the first column", () => {
    const m = buildGraphModel(graph, { highlight: highlightOf(impact), onlyTouched: true })
    const at = layoutModel(m)
    const minX = Math.min(...[...at.values()].map((p) => p.x))
    for (const n of m.nodes.filter((x) => x.type === "record")) expect(at.get(n.id)!.x).toBe(minX)
    expect(at.get("research.scope@v1")!.x).toBeGreaterThanOrEqual(minX)
  })
})
