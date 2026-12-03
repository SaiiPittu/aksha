import { describe, expect, it } from "vitest"
import { changeViewFromId, graphNodeView, graphView, impactView } from "./changeViews"
import { findView } from "./selectors"
import { emptySessionState } from "./state"

describe("graph and impact views", () => {
  it("round-trip through their ids, so ?view= reopens them", () => {
    for (const v of [graphView({ session: "S-1" }), graphView({ run: "R-0002" }), impactView({ sinceSeq: 4100, session: "S-1" }), impactView({ correction: "K-0001" })]) {
      expect(changeViewFromId(v.id)).toEqual(v)
      expect(findView(emptySessionState("S-1"), v.id)).toEqual(v)
    }
    expect(impactView({ correction: "K-0001" })).toMatchObject({ kind: "impact", impact: { correction: "K-0001" }, title: "Impact · K-0001" })
    expect(changeViewFromId("artifact:x@v1")).toBeUndefined()
  })

  it("open an artifact node as its version and a record node as its document", () => {
    expect(graphNodeView({ id: "patent.packet/C1@v2", type: "artifact" })).toMatchObject({ kind: "document", ref: "patent.packet/C1@v2", source: "artifact" })
    expect(graphNodeView({ id: "input/disclosures/history.csv@v2", type: "record", label: "disclosures/history.csv", version: 2, doc_key: "D-0004" }))
      .toMatchObject({ id: "input:disclosures/history.csv@v2", kind: "table", source: "input", docKey: "D-0004", version: "v2", versions: ["v1", "v2"] })
    expect(graphNodeView({ id: "input/x.md@v1", type: "record" })).toBeUndefined()
  })
})
