import { render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { ArtifactDetail } from "@/api/schemas"
import type { ViewRef } from "@/features/session/types"
import { fixture } from "@/test/fixtures/artifacts"
import { json, mockFetch } from "@/test/utils"
import { contentView, artifactMeta } from "../load"
import { ViewRenderer } from "../ViewRenderer"

const wrap = (ui: React.ReactNode) =>
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>)

const artifact = (content: unknown, extra: Partial<ViewRef> = {}): ViewRef =>
  contentView({ id: "artifact:research.profile/x@v1", kind: "document", title: "research.profile/x", source: "artifact", ref: "research.profile/x@v1", version: "v1", ...extra }, content)

const fromFixture = (name: string): ViewRef => {
  const d = ArtifactDetail.parse(fixture(name).detail)
  return contentView({ id: `artifact:${d.ref}`, kind: "document", title: d.ref.split("@")[0], source: "artifact", ref: d.ref, version: `v${d.version}`, artifact: artifactMeta(d) }, d.content)
}

beforeEach(() => { try { localStorage.clear() } catch { /* none */ } })
afterEach(() => vi.unstubAllGlobals())

describe("an artifact opens as a document", () => {
  it("structured artifact content is a document that keeps its JSON", () => {
    const v = artifact({ rows: [{ a: 1 }] })
    expect(v.kind).toBe("document")
    expect(v.json).toEqual({ rows: [{ a: 1 }] })
    expect(v.table).toBeUndefined()
  })

  it("quotes render literally: no links, scripts, Markdown or headings from content", async () => {
    const hostile = 'Click <a href="x">here</a> <script>alert(1)</script> **x** # h https://evil.example/steal'
    const v = artifact({
      name: "Noctra",
      cells: { privacy: [{ value: "**x**", label: "fact", cite: { quote: hostile, span: "EX-0001" } }] },
      flags: [{ kind: "instruction_like", handling: "kept as data: nothing changed", text: { value: hostile, label: "fact", cite: { quote: hostile, span: "EX-0002" } } }],
      note: "# h",
    })
    const { container } = wrap(<ViewRenderer view={v} />)
    expect(screen.getByText("**x**")).toBeInTheDocument()
    expect(screen.getByText("# h")).toBeInTheDocument()
    expect(container.querySelector("a, script, strong, iframe")).toBeNull()
    expect(container.querySelectorAll("h1")).toHaveLength(1)
    await userEvent.click(screen.getByRole("button", { name: "Show quoted text" }))
    expect(screen.getByText(hostile)).toBeInTheDocument()
    expect(container.querySelector("a, script")).toBeNull()
    // The hover card shows the quote as text too, with the cited value marked.
    await userEvent.hover(screen.getAllByRole("button", { name: /^Source/ }).at(-1)!)
    const quote = await screen.findByTestId("cite-quote")
    expect(quote).toHaveTextContent(hostile)
    expect(quote.querySelector("a, script")).toBeNull()
    expect(within(quote).getByText("**x**").tagName).toBe("MARK")
  })

  it("Rendered by default; Raw JSON shows the tree; the choice is remembered for the next artifact", async () => {
    const v = fromFixture("fake-patent/patent.packet_C1@v2")
    const first = wrap(<ViewRenderer view={v} />)
    expect(screen.getByRole("button", { name: "Rendered" })).toHaveAttribute("aria-pressed", "true")
    expect(screen.getByRole("note", { name: /^Needs counsel confirmation/ })).toBeInTheDocument()
    await userEvent.click(screen.getByRole("button", { name: "Raw JSON" }))
    expect(screen.getByRole("button", { name: "Raw JSON" })).toHaveAttribute("aria-pressed", "true")
    expect(screen.getByRole("button", { name: /sections/ })).toBeInTheDocument()
    expect(screen.queryByRole("note", { name: /^Needs counsel confirmation/ })).toBeNull()
    first.unmount()
    wrap(<ViewRenderer view={fromFixture("fake-research/research.matrix@v1")} />)
    expect(screen.getByRole("button", { name: "Raw JSON" })).toHaveAttribute("aria-pressed", "true")
    await userEvent.click(screen.getByRole("button", { name: "Rendered" }))
    expect(screen.getByRole("heading", { level: 1, name: "Competitor matrix" })).toBeInTheDocument()
  })

  it("a Raw JSON hint opens Raw JSON at its pointer, opened and marked", async () => {
    const v = artifact({ a: 1, deep: { list: [{ x: "first" }, { x: "the one" }] } }, { document: [{ type: "raw_hint", pointer: "/deep/list/1/x" }] })
    wrap(<ViewRenderer view={v} />)
    await userEvent.click(screen.getByRole("button", { name: "Open in Raw JSON at /deep/list/1/x" }))
    expect(screen.getByRole("button", { name: "Raw JSON" })).toHaveAttribute("aria-pressed", "true")
    const focused = document.querySelector("[data-focus]")
    expect(focused).toHaveTextContent('x: "the one"')
    expect(focused?.className).toContain("bg-status-wait-soft")
  })

  it("works when storage is blocked", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => { throw new Error("blocked") })
    wrap(<ViewRenderer view={artifact({ a: "b" })} />)
    expect(screen.getByRole("button", { name: "Rendered" })).toHaveAttribute("aria-pressed", "true")
    vi.restoreAllMocks()
  })
})

describe("cite chips open their source in the panel", () => {
  it("an artifact cite opens that artifact at that version", async () => {
    const onOpen = vi.fn()
    wrap(<ViewRenderer view={fromFixture("live-research/research.matrix@v1")} onOpen={onOpen} />)
    // Pointer-only matrix cells link to the profile entry they come from.
    await userEvent.click(screen.getAllByRole("button", { name: /^see / })[0])
    const v = onOpen.mock.calls[0][0] as ViewRef
    expect(v.source).toBe("artifact")
    expect(v.ref).toMatch(/^research\.profile\/[a-z-]+@v1$/)
    expect(v.id).toBe(`artifact:${v.ref}`)
    expect(v.kind).toBe("document")
  })

  it("a span cite from an input file opens that uploaded document", async () => {
    mockFetch({ "GET /api/v1/documents": json({ documents: [{ doc_key: "D-0005", path: "notes/C1-self-calibration.md", version: 1, media_type: "text/markdown" }] }) })
    const onOpen = vi.fn()
    wrap(<ViewRenderer view={fromFixture("fake-notes-triage/notes_triage.triage@v1")} onOpen={onOpen} />)
    await userEvent.click(screen.getAllByRole("button", { name: /^Source 1:/ })[0])
    await waitFor(() => expect(onOpen).toHaveBeenCalled())
    expect(onOpen.mock.calls[0][0]).toMatchObject({ source: "input", docKey: "D-0005", title: "notes/C1-self-calibration.md", kind: "markdown" })
  })

  it("a span cite from a web page opens its locator, as the Citations tab and span chips do", async () => {
    const onOpen = vi.fn()
    wrap(<ViewRenderer view={fromFixture("fake-research/research.competitors@v1")} onOpen={onOpen} />)
    await userEvent.click(screen.getAllByRole("button", { name: /^Source 1:/ })[0])
    await waitFor(() => expect(onOpen).toHaveBeenCalled())
    const v = onOpen.mock.calls[0][0] as ViewRef
    expect(v).toMatchObject({ source: "citation", kind: "text" })
    expect(v.id).toMatch(/^span:EX-/)
    expect(v.text?.body).toMatch(/World-web page kelvra\.example\/product/)
    expect(v.text?.body).toContain("Kelvra Systems")  // the quote the artifact stored with the cite
  })

  it("a span cite bound with offsets opens the uploaded file at them, as the Citations tab does", async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    qc.setQueryData(["documents"], [{ doc_key: "D-0005", path: "notes/C1-self-calibration.md", version: 1, versions: [1], media_type: "text/markdown" }])
    const v = fromFixture("fake-notes-triage/notes_triage.triage@v1")
    const at = { source: "inputs", version: "sha256:c1", start: 2, end: 30 }
    const view = { ...v, artifact: { ...v.artifact!, citations: v.artifact!.citations!.map((c) => ({ ...c, ...at })) } }
    const onOpen = vi.fn()
    render(<QueryClientProvider client={qc}><ViewRenderer view={view} onOpen={onOpen} /></QueryClientProvider>)
    await userEvent.click(screen.getAllByRole("button", { name: /^Source 1:/ })[0])
    await waitFor(() => expect(onOpen).toHaveBeenCalled())
    expect(onOpen.mock.calls[0][0]).toMatchObject({ source: "input", docKey: "D-0005", span: { start: 2, end: 30, version: "sha256:c1" } })
  })

  it("an output ref opens that output", async () => {
    const onOpen = vi.fn()
    wrap(<ViewRenderer view={fromFixture("fake-patent/patent.handoff_C1@v2")} onOpen={onOpen} />)
    await userEvent.click(screen.getByRole("button", { name: "patent.packet/C1@v2" }))
    expect(onOpen.mock.calls[0][0]).toMatchObject({ id: "artifact:patent.packet/C1@v2", ref: "patent.packet/C1@v2", source: "artifact" })
  })
})
