import { describe, expect, it } from "vitest"
import { initialForm, isValid, mayDecideAs, proposalArgs, recordId, targetLabel, targetText, validate, valueAt, type CorrectionTargetRef, type ProposalForm } from "./rules"

const field: CorrectionTargetRef = { kind: "artifact", ref: "research.needs@v1", pointer: "/needs/0/phrase" }
const record: CorrectionTargetRef = { kind: "record", id: "input/disclosures/history.csv" }
const form = (p: Partial<ProposalForm> = {}): ProposalForm => ({ mode: "text", value: "8 of 40", evidence: ["R-031 names it"], cite: "", ...p })

describe("the target a proposal names", () => {
  it("an artifact value is its exact version and pointer; a record is its ID", () => {
    expect(targetText(field)).toBe("research.needs@v1#/needs/0/phrase")
    expect(targetText(record)).toBe("input/disclosures/history.csv")
  })
  it("an uploaded file's path becomes its record ID under input/", () => {
    expect(recordId("disclosures/history.csv")).toBe("input/disclosures/history.csv")
    expect(recordId("input/notes/a.md")).toBe("input/notes/a.md")
  })
  it("reads as a path a person follows", () => {
    expect(targetLabel({ kind: "artifact", id: "research.needs@v1", pointer: "/needs/0/phrase" })).toBe("research.needs@v1 › needs › 1 › phrase")
    expect(targetLabel({ kind: "record", id: "input/a.md" })).toBe("input/a.md")
  })
  it("the value at a pointer, escaped keys included", () => {
    const c = { needs: [{ phrase: "7 of 40" }], "a/b": { "c~d": 1 } }
    expect(valueAt(c, "/needs/0/phrase")).toBe("7 of 40")
    expect(valueAt(c, "/a~1b/c~0d")).toBe(1)
    expect(valueAt(c, "/needs/3/phrase")).toBeUndefined()
    expect(valueAt(c, "/toString")).toBeUndefined()
  })
})

describe("the form", () => {
  it("starts from the value held now: text for a string or a record, JSON for anything else", () => {
    expect(initialForm(field, "7 of 40")).toMatchObject({ mode: "text", value: "7 of 40", evidence: [""] })
    expect(initialForm(field, { count: 7 })).toMatchObject({ mode: "json", value: '{\n  "count": 7\n}' })
    expect(initialForm(record, "a,b\n")).toMatchObject({ mode: "text", value: "a,b\n" })
  })
  it("evidence is required: at least one non-blank item", () => {
    expect(validate(field, form({ evidence: ["", "  "] }), "7 of 40").evidence).toMatch(/at least one/)
    expect(isValid(validate(field, form(), "7 of 40"))).toBe(true)
  })
  it("JSON must parse; text never does", () => {
    expect(validate(field, form({ mode: "json", value: "{oops" }), 7).value).toMatch(/^Not valid JSON/)
    expect(validate(field, form({ mode: "json", value: " " }), 7).value).toMatch(/Enter a JSON value/)
    expect(validate(field, form({ mode: "text", value: "{oops" }), 7).value).toBeUndefined()
  })
  it("a record's new text can't be empty, even when its current text failed to load", () => {
    expect(validate(record, form({ value: "" }), undefined).value).toMatch(/full new text/)
    expect(validate(record, form({ value: "  \n" }), undefined).value).toMatch(/full new text/)
    expect(validate(record, form({ value: "a,b\n" }), undefined).value).toBeUndefined()
    expect(validate(field, form({ value: "" }), "7 of 40").value).toBeUndefined() // an empty value is fine for a field
  })
  it("the value it holds now is not a correction", () => {
    expect(validate(field, form({ value: "7 of 40" }), "7 of 40").value).toMatch(/holds now/)
    expect(validate(field, form({ mode: "json", value: "[1, 2]" }), [1, 2]).value).toMatch(/holds now/)
  })
  it("a citation is one ref, no spaces", () => {
    expect(validate(field, form({ cite: "input/a.md and more" }), "x").cite).toMatch(/one record ID/)
    expect(validate(field, form({ cite: " research.scope@v1 " }), "x").cite).toBeUndefined()
  })
})

describe("the ProposeCorrection args", () => {
  it("text, evidence trimmed and blank ones dropped, the citation as cites", () => {
    expect(proposalArgs(field, form({ evidence: [" R-031 names it ", ""], cite: " input/reviews/reviews.json " }))).toEqual({
      target: "research.needs@v1#/needs/0/phrase", value: "8 of 40", evidence: ["R-031 names it"], cites: ["input/reviews/reviews.json"],
    })
  })
  it("a JSON value is sent parsed; no citation sends no cites", () => {
    expect(proposalArgs(field, form({ mode: "json", value: '{"count": 8}' }))).toEqual({ target: "research.needs@v1#/needs/0/phrase", value: { count: 8 }, evidence: ["R-031 names it"] })
  })
  it("a record's value is its text, even when the form says JSON", () => {
    expect(proposalArgs(record, form({ mode: "json", value: "id,date\n" })).value).toBe("id,date\n")
  })
})

describe("who decides", () => {
  it("person: anyone who may command; a named role: an Admin or the Owner (the server's rule)", () => {
    expect(mayDecideAs("member", "person")).toBe(true)
    expect(mayDecideAs("viewer", "person")).toBe(false)
    expect(mayDecideAs("member", "counsel")).toBe(false)
    expect(mayDecideAs("admin", "counsel")).toBe(true)
    expect(mayDecideAs("owner", "counsel")).toBe(true)
  })
  it("an identity or the local tenant is never a deciding role", () => {
    for (const r of ["user:u-1", "agent:research", "u-1", "g-1", "local", ""]) expect(mayDecideAs("owner", r), r).toBe(false)
  })
})
