// The server's document (a kind's view spec, ADR-P33) in the shell: preferred over the
// generic expander, with the keys the spec left unbound under "Other fields".

import { render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { beforeEach, describe, expect, it } from "vitest"
import { ArtifactDetail } from "@/api/schemas"
import { artifactView } from "@/features/session/reducer"
import { fixture } from "@/test/fixtures/artifacts"
import liveMatrix from "@/test/fixtures/views/research.matrix.live-research.json"
import fakeMatrix from "@/test/fixtures/views/research.matrix.fake-research.json"
import { artifactMeta, fromArtifact } from "../load"
import { ViewRenderer } from "../ViewRenderer"
import { documentOf } from "./DocumentView"
import { expandGeneric } from "./generic"
import { fromServer } from "./server"
import type { Block, ServerBlock } from "./types"

const wrap = (ui: React.ReactNode) =>
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>)

/** A fixture's read response as the server now sends it, with its expanded document. */
const withDocument = (name: string, document: unknown[], extra: Record<string, unknown> = {}) => {
  const raw = fixture(name).detail as Record<string, unknown>
  return ArtifactDetail.parse({ ...raw, ...extra, document, document_title: "Competitor matrix" })
}

beforeEach(() => { try { localStorage.clear() } catch { /* none */ } })

describe("the server's document", () => {
  it("is preferred over the generic expander, with the shell's header and the spec's title", () => {
    const d = withDocument("live-research/research.matrix@v1", liveMatrix)
    const v = fromArtifact(artifactView(d.ref), d)
    expect(v.kind).toBe("document")
    expect(v.json).toEqual(d.content)
    const blocks = documentOf(v)
    expect(blocks).toBe(v.document)
    expect(blocks.map((b) => b.type)).toEqual(["doc_header", "paragraph", "stat_strip", "table", "raw_hint"])
    expect(blocks[0]).toMatchObject({ type: "doc_header", title: "Competitor matrix", kind: "research.matrix", ref: d.ref })
    expect(blocks.slice(1, 4)).toEqual(liveMatrix)
  })

  it("without a document the generic expander reads the content, as before", () => {
    const d = ArtifactDetail.parse(fixture("live-research/research.matrix@v1").detail)
    const v = fromArtifact(artifactView(d.ref), d)
    expect(v.document).toBeUndefined()
    expect(documentOf(v)).toEqual(expandGeneric(d.content, artifactMeta(d)))
  })

  it("renders the matrix with every pointer cell resolved, marked from profile", () => {
    const d = withDocument("live-research/research.matrix@v1", liveMatrix)
    wrap(<ViewRenderer view={fromArtifact(artifactView(d.ref), d)} />)
    expect(screen.getByRole("heading", { level: 1, name: "Competitor matrix" })).toBeInTheDocument()
    const table = screen.getAllByRole("table")[0]
    expect(within(table).getAllByRole("columnheader").map((h) => h.textContent)).toEqual(
      expect.arrayContaining(["Company", "Prices", "Privacy", "Counting accuracy", "Installation effort", "Battery life"]))
    expect(within(table).getAllByText("from profile").length).toBe(21)
    expect(within(table).queryByText(/^see research\./)).toBeNull()
  })

  it("renders the keys the spec left unbound with the generic expander, under Other fields", async () => {
    const extra = { invented_by_model: { verdict: "zq-unbound-verdict", note_list: ["zq-first", "zq-second"] } }
    const content = { ...(fixture("fake-research/research.matrix@v1").detail as { content: object }).content, ...extra }
    const d = withDocument("fake-research/research.matrix@v1", [...fakeMatrix, { type: "other_fields", pointers: ["/invented_by_model"] }], { content })
    const v = fromArtifact(artifactView(d.ref), d)
    const section = v.document!.find((b) => b.type === "section") as Extract<Block, { type: "section" }>
    expect(section).toMatchObject({ title: "Other fields", collapsed: true, count: 1 })
    expect(v.document!.some((b) => (b as { type: string }).type === "other_fields")).toBe(false)
    wrap(<ViewRenderer view={v} />)
    expect(screen.queryByText("zq-unbound-verdict")).toBeNull()  // collapsed
    await userEvent.click(screen.getByRole("button", { name: /Other fields/ }))
    expect(screen.getByText("zq-unbound-verdict")).toBeInTheDocument()
    expect(screen.getByText(/zq-first/)).toBeInTheDocument()
    expect(screen.getByRole("button", { name: /Open in Raw JSON at \/invented_by_model/ })).toBeInTheDocument()
  })

  it("an other_fields block naming nothing the content holds adds nothing", () => {
    const doc: ServerBlock[] = [{ type: "paragraph", text: [{ type: "text", text: "x" }] }, { type: "other_fields", pointers: ["/gone"] }]
    expect(fromServer(doc, { a: 1 }, { kind: "research.matrix" }).map((b) => b.type)).toEqual(["doc_header", "paragraph", "raw_hint"])
  })
})
