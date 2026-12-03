import { describe, expect, it } from "vitest"
import { Impact } from "@/api/schemas"
import { impactFixture } from "@/test/fixtures/impact"
import { countItems, highlightOf, impactStory, keptText, SECTION_ORDER, whyText } from "./impact"

const raw = impactFixture("impact-source-change") as Record<string, unknown>
const impact = Impact.parse(raw)

describe("impactStory", () => {
  const s = impactStory(impact)

  it("tells the story in order: changed, stale with why, kept with why, plan, status", () => {
    expect(SECTION_ORDER).toEqual(["changed", "stale", "kept", "plan", "status"])
    expect(s.changed.map((r) => r.id)).toContain("input/disclosures/history.csv")
    expect(s.stale).toHaveLength(17)
    expect(s.kept).toHaveLength(17)
    expect(s.plan.map((p) => p.run)).toEqual(["R-0003", "R-0004", "R-0005"])
  })

  it("lists direct causes before what was built from them, whatever order the read sends", () => {
    const s = impactStory({ ...impact, stale: [...impact.stale].reverse(), kept: [...impact.kept].reverse() })
    const firstDownstream = s.stale.findIndex((x) => x.why.every((w) => w.via === "downstream"))
    expect(firstDownstream).toBe(5)
    expect(s.stale.slice(0, 5).every((x) => x.freshness === "invalidated")).toBe(true)
    expect(s.stale.slice(5).every((x) => x.freshness === "dirty")).toBe(true)
  })

  it("orders kept by reason: rechecked equal, weak reads, no cite, not downstream", () => {
    const s = impactStory({ ...impact, kept: [...impact.kept].reverse() })
    expect(s.kept.map((k) => k.why)).toEqual([
      ...Array(3).fill("early_cutoff_equal"), "weak_read_noticed", ...Array(3).fill("no_cite_to_change"), ...Array(10).fill("not_downstream"),
    ])
  })

  it("puts what waits on a person first in the live status", () => {
    expect(s.status).toEqual([{ ref: "patent.packet/C1", status: "waiting_review" }, { ref: "patent.handoff/C1", status: "rebuilding" }])
  })
})

describe("why lines", () => {
  it("name the changed record for a cite, a read and a downstream artifact", () => {
    expect(whyText({ via: "cite", record: "input/disclosures/history.csv", span: "EX-0112" })).toBe("Cites EX-0112 in disclosures/history.csv, which changed")
    expect(whyText({ via: "read", record: "input/disclosures/history.csv#where:candidate=C1" })).toBe("Read disclosures/history.csv, which changed")
    expect(whyText({ via: "downstream", record: "input/disclosures/history.csv", through: "patent.extraction/C1@v1" }))
      .toBe("Built from patent.extraction/C1@v1, which disclosures/history.csv made stale")
    expect(keptText("early_cutoff_equal")).toBe("Rechecked and came out equal")
    expect(keptText("something_new")).toBe("something new")
  })
})

describe("counts strip", () => {
  it("shows the CLI demo's numbers in its order, and marks what waits", () => {
    expect(countItems(impact).map((c) => [c.label, c.value, c.tone])).toEqual([
      ["Rebuilt", 17, undefined], ["Kept", 17, undefined], ["If keyed on every read", 27, undefined],
      ["Reviews open", 1, "wait"], ["Approvals waiting", 0, undefined],
    ])
  })
  it("leaves out the keyed-on-every-read count when the read has none", () => {
    const i = Impact.parse({ ...raw, counts: { rebuilt: 1, kept: 2, reviews_open: 0, approvals_waiting: 0 } })
    expect(countItems(i).map((c) => c.key)).toEqual(["rebuilt", "kept", "reviews", "approvals"])
  })
})

describe("highlightOf", () => {
  it("marks records by path and artifacts by slot, without versions", () => {
    const h = highlightOf(impact)
    expect(h.changed.has("input/disclosures/history.csv")).toBe(true)
    expect(h.stale.has("patent.packet/C1")).toBe(true)
    expect(h.kept.has("patent.portfolio")).toBe(true)
  })
})
