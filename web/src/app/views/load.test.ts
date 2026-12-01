import { describe, expect, it } from "vitest"
import { ArtifactDetail } from "@/api/schemas"
import { artifactView } from "@/features/session/reducer"
import { fixtures } from "@/test/fixtures/artifacts"
import { artifactMeta, contentView, recordsTable } from "./load"

describe("contentView on every artifact fixture", () => {
  for (const f of fixtures) {
    it(`${f.name} opens as a document with its JSON kept`, () => {
      const d = ArtifactDetail.parse(f.detail)
      const v = contentView(artifactView(d.ref), d.content, d.media_type ?? undefined)
      expect(v.kind).toBe("document")
      expect(v.json).toEqual(d.content)
      expect(v.table).toBeUndefined()
      // Every artifact content is a top-level object, never a bare list of records.
      expect(recordsTable(d.content)).toBeUndefined()
      const m = artifactMeta(d)
      expect(m.kind).toBe(d.kind)
      expect(m.citations?.map((c) => c.n)).toEqual(d.citations.map((_, i) => i + 1))
    })
  }

  it("an uploaded JSON file still opens as a tree or a table", () => {
    const base = { id: "input:a.json@v1", kind: "json" as const, title: "a.json", source: "input" as const }
    expect(contentView(base, '{"a": 1}', "application/json").kind).toBe("json")
    expect(contentView(base, '[{"a": 1}, {"a": 2}]', "application/json").kind).toBe("table")
  })

  it("an artifact chip is labelled Document before its content loads", () => {
    expect(artifactView("patent.packet/C1@v2").kind).toBe("document")
  })
})
