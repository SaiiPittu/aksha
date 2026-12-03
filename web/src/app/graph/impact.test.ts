import { describe, expect, it } from "vitest"
import { Impact } from "@/api/schemas"
import { impactFixture } from "@/test/fixtures/impact"
import { countItems, highlightOf, impactStory, keptText, reasonText, SECTION_ORDER, statusText, statusTone, whyText } from "./impact"

const raw = impactFixture("impact-source-change") as Record<string, unknown>
const impact = Impact.parse(raw)

describe("impactStory", () => {
  const s = impactStory(impact)

  it("tells the story in order: changed, stale with why, kept with why, plan, status", () => {
    expect(SECTION_ORDER).toEqual(["changed", "stale", "kept", "plan", "status"])
    expect(s.changed.map((r) => r.id)).toEqual(["input/disclosures/consultant-email.eml.txt", "input/disclosures/history.csv"])
    expect(s.stale).toHaveLength(10)
    expect(s.kept).toHaveLength(13)
    // mid-rebuild: the handoff's rebuild run (R-0003) has not started yet
    expect(s.plan.map((p) => [p.run, p.for_runs, p.state])).toEqual([["R-0002", ["R-0001"], "ended"]])
  })

  it("lists direct causes before what was built from them, whatever order the read sends", () => {
    const s = impactStory({ ...impact, stale: [...impact.stale].reverse(), kept: [...impact.kept].reverse() })
    const firstDownstream = s.stale.findIndex((x) => x.why.every((w) => w.via === "downstream"))
    expect(firstDownstream).toBe(4)
    expect(s.stale.slice(0, 4).every((x) => x.freshness === "invalidated")).toBe(true)
    expect(s.stale.slice(4).every((x) => x.freshness === "dirty")).toBe(true)
  })

  it("orders kept by reason: rechecked equal, weak reads, no cite, not tracked, not downstream", () => {
    const s = impactStory({ ...impact, kept: [...impact.kept].reverse() })
    expect(s.kept.map((k) => k.why)).toEqual([...Array(7).fill("early_cutoff_equal"), ...Array(6).fill("not_downstream")])
    const mixed = impactStory({ ...impact, kept: ["not_downstream", "not_tracked", "no_cite_to_change", "weak_read_noticed", "early_cutoff_equal"].map((why, n) => ({ ref: `x${n}@v1`, why })) })
    expect(mixed.kept.map((k) => k.why)).toEqual(["early_cutoff_equal", "weak_read_noticed", "no_cite_to_change", "not_tracked", "not_downstream"])
  })

  it("puts what waits on a person first in the live status", () => {
    expect(s.status).toEqual([{ ref: "patent.packet/C1", status: "waiting_review" }, { ref: "patent.handoff/C1", status: "pending" }])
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
  it("shows stale, then the CLI demo's numbers in its order, and marks what waits", () => {
    expect(countItems(impact).map((c) => [c.label, c.value, c.tone])).toEqual([
      ["Stale", 10, undefined], ["Rebuilt", 8, undefined], ["Kept", 13, undefined], ["If keyed on every read", 10, undefined],
      ["Reviews open", 1, "wait"], ["Approvals waiting", 0, undefined],
    ])
    expect(countItems(impact)[0].detail?.map((d) => [d.key, d.value])).toEqual([["invalidated", 4], ["downstream", 6]])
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
    // the searches whose hits the re-run changed are marked as changed too
    expect(h.changed.has('query:patent.search_inputs?{"kinds":["prior_art_publication"],"limit":1,"terms":["sensor"]}')).toBe(true)
  })
})

describe("the served shapes' additions (query reads, statuses, kept not_tracked, counts)", () => {
  it("names the search for a read through a recorded query, and an artifact read that moved", () => {
    expect(whyText({ via: "read", query: "patent.search_inputs?{\"limit\":1,\"terms\":[\"sensor\"]}", reason: "read-keyed" }))
      .toBe("Read the hits of the search “terms: sensor · limit: 1”, which changed when it re-ran")
    expect(whyText({ via: "read", through: "research.needs@v1", now: "research.needs@v2", reason: "moved" }))
      .toBe("Read research.needs@v1, which moved to research.needs@v2")
    expect(whyText({ via: "downstream", query: "q", through: "patent.prior_art/C1@v1" }))
      .toBe("Built from patent.prior_art/C1@v1, which the search “q” made stale")
    expect(reasonText("cites nothing, so read-keyed")).toBe("cites nothing, so keyed on what it read")
    expect(reasonText(null)).toBeUndefined()
  })

  it("says the new statuses and the not_tracked reason in plain words", () => {
    expect(statusText("settled")).toBe("settled, no rebuild needed")
    expect(statusTone("settled")).toBe("ok")
    expect(statusText("pending")).toBe("waiting to rebuild")
    expect(statusTone("pending")).toBe("idle")
    expect(keptText("not_tracked")).toBe("Not rebuilt on input changes: its agent does not rebuild outputs when inputs change")
  })

  it("keeps settled out of the live status and lists pending after what waits on a person", () => {
    const i = Impact.parse({ change: { kind: "source_change" }, stale: [
      { ref: "a@v1", why: [], status: "pending" }, { ref: "b@v1", why: [], status: "settled" },
      { ref: "c@v1", why: [], status: "waiting_review" }, { ref: "d@v1", why: [], status: "rebuilding" },
    ] })
    expect(impactStory(i).status).toEqual([{ ref: "c", status: "waiting_review" }, { ref: "a", status: "pending" }, { ref: "d", status: "rebuilding" }])
  })

  it("leads the stat strip with stale, split into direct and downstream", () => {
    const i = Impact.parse({ change: { kind: "source_change" }, counts: { rebuilt: 3, kept: 2, reviews_open: 0, approvals_waiting: 0, stale: 4, invalidated: 1, downstream: 3 } })
    const [stale] = countItems(i)
    expect(stale).toMatchObject({ key: "stale", value: 4, detail: [{ key: "invalidated", value: 1 }, { key: "downstream", value: 3 }] })
  })

  it("marks the searches whose hits changed, and an artifact correction's slot, as changed", () => {
    const i = Impact.parse({ change: { kind: "correction", records: [{ id: "research.needs", kind: "artifact", from: 1, to: 2 }], queries: { rerun: 3, changed: ["q1"] } } })
    const h = highlightOf(i)
    expect(h.changed.has("query:q1")).toBe(true)
    expect(h.changed.has("research.needs")).toBe(true)
  })
})
