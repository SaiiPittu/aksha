import { describe, expect, it } from "vitest"
import { ArtifactDetail } from "@/api/schemas"
import { fixture, fixtures } from "@/test/fixtures/artifacts"
import { artifactMeta } from "../load"
import { expandGeneric, kindSuffix } from "./generic"
import { blocksToText } from "./outline"
import type { Block } from "./types"

const doc = (name: string) => {
  const d = ArtifactDetail.parse(fixture(name).detail)
  return expandGeneric(d.content, artifactMeta(d))
}
/** The first block after the header, skipping nothing: what a reader sees first. */
const lead = (name: string) => doc(name)[1]

describe("the generic expander on every fixture", () => {
  it("covers every kind the agents save", () => {
    const kinds = new Set(fixtures.map((f) => f.detail.kind))
    for (const k of ["research.scope", "research.competitors", "research.profile", "research.needs", "research.matrix", "research.findings", "research.tests",
      "patent.portfolio", "patent.extraction", "patent.prior_art", "patent.comparison", "patent.recommendation", "patent.table", "patent.selection",
      "patent.form", "patent.packet", "patent.handoff", "notes_triage.triage", "notes_triage.priority", "notes_triage.counsel_note", "notes_triage.handoff"])
      expect(kinds, k).toContain(k)
  })

  for (const f of fixtures) {
    it(`reads ${f.name}`, () => {
      const blocks = doc(f.name)
      expect(blocks[0].type).toBe("doc_header")
      expect(blocks.length).toBeGreaterThan(1)
      expect(blocksToText(blocks)).toMatchSnapshot()
    })
  }
})

describe("the most decision-relevant block comes first", () => {
  const title = (b: Block) => (b.type === "callout" ? b.title : b.type === "pull_quote" ? b.text : b.type)

  it("packet: the counsel questions", () => {
    for (const n of ["fake-patent/patent.packet_C1@v2", "live-patent/patent.packet_C1@v1"]) {
      const b = lead(n)
      expect(b.type, n).toBe("callout")
      expect(title(b), n).toMatch(/^Needs counsel confirmation \(\d+\)$/)
    }
  })
  it("recommendation: the next action in plain words", () => {
    expect(title(lead("fake-patent/patent.recommendation_C1@v3"))).toBe("Collect more evidence")
    expect(title(lead("live-patent/patent.recommendation_C1@v4"))).toBe("Collect more evidence")
  })
  it("findings: how many, of which kind, and what is unknown", () => {
    for (const n of ["fake-research/research.findings@v1", "live-research/research.findings@v1"]) {
      const b = lead(n)
      expect(b.type, n).toBe("stat_strip")
      expect(b.type === "stat_strip" && b.items.map((i) => i.label)).toContain("findings")
    }
  })
  it("matrix: the companies and pages, then the table", () => {
    for (const n of ["fake-research/research.matrix@v1", "live-research/research.matrix@v1"]) {
      const blocks = doc(n)
      expect(blocks.findIndex((b) => b.type === "table"), n).toBeLessThanOrEqual(4)
      expect(blocks.slice(1, 3).map((b) => b.type), n).toContain("stat_strip")
    }
  })
  it("profile: a price conflict or a flagged page before anything else", () => {
    expect(title(lead("fake-research/research.profile_c03-brightfield-analytics@v1"))).toBe("Price conflict, left open")
    expect(title(lead("fake-research/research.profile_c02-noctra@v1"))).toBe("Hidden instruction-like text")
  })
  it("triage: the candidates", () => {
    const b = lead("fake-notes-triage/notes_triage.triage@v1")
    expect(b.type).toBe("table")
    expect(b.type === "table" && b.rows).toHaveLength(4)
  })
})

describe("kind hints follow the part after the first dot", () => {
  it("research_agent.matrix renders the same as research.matrix", () => {
    const d = ArtifactDetail.parse(fixture("fake-research/research.matrix@v1").detail)
    const a = expandGeneric(d.content, artifactMeta(d))
    const b = expandGeneric(d.content, { ...artifactMeta(d), kind: "research_agent.matrix" })
    expect(kindSuffix("research_agent.matrix")).toBe("matrix")
    expect(b.slice(1)).toEqual(a.slice(1))
    expect(b[0].type === "doc_header" && b[0].title).toBe(a[0].type === "doc_header" && a[0].title)
  })
})
