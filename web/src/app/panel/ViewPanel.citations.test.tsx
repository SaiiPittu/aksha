// The artifact's Citations tab: every row whose source can be found opens it in the panel,
// the same way a document's cite chips and the model text's span chips do (useOpenCite).
// An input span opens the uploaded file at the span's offsets with the passage marked; a
// world-web span or an answer opens its locator, since that text never reaches the app
// (ADR-P19 B5); an artifact cite opens that version at the pointer it cites.

import { useState } from "react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { TooltipProvider } from "@/components/ui/tooltip"
import { keys } from "@/api"
import { createMemoryRouter, RouterProvider } from "react-router"
import { artifactView, initialStore } from "@/features/session/reducer"
import { usePanelUrl } from "@/features/session/usePanelUrl"
import { sliceChars } from "@/features/session/spans"
import type { PanelState, SpanRef, ViewRef } from "@/features/session/types"
import { json, mockFetch } from "@/test/utils"
import { ViewPanel } from "./ViewPanel"

const REF = "research.needs@v1"
const PROFILE = "research.profile/corvane-group@v1"

const REVIEWS = JSON.stringify({
  synthetic: true,
  reviews: [
    { review_id: "R-001", product: "Kelvra TS-32", rating: 4, text: "Accurate, but every sensor needed a new PoE cable." },
    { review_id: "R-002", product: "Veyra V2", rating: 2, text: "Setup took a week and the app logs us out daily." },
  ],
}, null, 2)
const PRICING = "# Pricing\n\nCorvane lists its Team plan at USD 7 per seat.\n"
const PRICES = "company,price\nKelvra,7\nVeyra,9\nNoctra,12\n"
const LEADS = JSON.stringify([
  { company: "Kelvra", region: "EU", seats: 40 },
  { company: "Veyra", region: "US", seats: 120 },
], null, 2)
const NOTES = "Call notes, 3 Nov.\nThey said the rollout slipped to March.\nNo budget until Q2.\n"

/** Code-point offsets of `part` inside `text`, as the runtime counts them. */
const at = (text: string, part: string) => {
  const i = Array.from(text.slice(0, text.indexOf(part))).length
  return { start: i, end: i + Array.from(part).length }
}
const R2 = at(REVIEWS, '"review_id": "R-002"')
const USD = at(PRICING, "USD 7 per seat")
const VEYRA = at(PRICES, "Veyra,9")
const ACROSS = at(PRICES, "price\nKelvra")
const SLIPPED = at(NOTES, "the rollout slipped to March")
const VEYRA_LEAD = at(LEADS, '"company": "Veyra"')

const cite = (n: number, form: string, target: string, extra: Record<string, unknown> = {}) =>
  ({ n, pointer: `/needs/${n}/cite`, form, target, quote: `quote ${n}`, ...extra })
const input = (n: number, target: string, path: string, o: { start: number; end: number }) =>
  cite(n, "span", target, { record_id: `input/${path}`, source: "inputs", version: `sha256:${n}${n}aa`, ...o })

const CITATIONS = [
  input(1, "EX-0001", "reviews/reviews.json", R2),
  input(2, "EX-0002", "notes/pricing.md", USD),
  input(3, "EX-0003", "data/prices.csv", VEYRA),
  input(4, "EX-0004", "data/prices.csv", ACROSS),
  input(5, "EX-0005", "notes/call.txt", SLIPPED),
  cite(6, "span", "EX-0116", { record_id: "web/brightfield.example/product", source: "web", version: "sha256:5a9a66920123456789", start: 120, end: 236 }),
  cite(7, "statement", "EX-0311", { record_id: "I-0001", source: "statement", version: "c-ans-1/q1", start: 0, end: 70 }),
  cite(8, "artifact", PROFILE, { path: "/prices/0", quote: null }),
  cite(9, "span", "EX-9999", { quote: "a span nobody minted" }),
  input(10, "EX-0010", "data/leads.json", VEYRA_LEAD),
]

/** The session's span index: a second span on the same page, listed beside the cited one. */
const SPANS: Record<string, SpanRef> = {
  "EX-0116": { id: "EX-0116", recordId: "web/brightfield.example/product", source: "web", version: "sha256:5a9a66920123456789", start: 120, end: 236 },
  "EX-0117": { id: "EX-0117", recordId: "web/brightfield.example/product", source: "web", version: "sha256:5a9a66920123456789", start: 300, end: 340 },
  "EX-0200": { id: "EX-0200", recordId: "web/other.example/index", source: "web", version: "sha256:0b1c", start: 1, end: 2 },
}

const DOCS = [
  { doc_key: "d-json", path: "reviews/reviews.json", version: 1, versions: [1], media_type: "application/json", text: REVIEWS },
  { doc_key: "d-md", path: "notes/pricing.md", version: 2, versions: [1, 2], media_type: "text/markdown", text: PRICING },
  { doc_key: "d-csv", path: "data/prices.csv", version: 1, versions: [1], media_type: "text/csv", text: PRICES },
  { doc_key: "d-leads", path: "data/leads.json", version: 1, versions: [1], media_type: "application/json", text: LEADS },
  { doc_key: "d-txt", path: "notes/call.txt", version: 1, versions: [1], media_type: "text/plain", text: NOTES },
]

function renderPanel() {
  const detail = (ref: string, kind: string, content: unknown, citations: unknown[] = []) =>
    json({ ref, kind, version: 1, versions: [1], media_type: "application/json", content, citations })
  mockFetch({
    [`GET /api/v1/artifacts/${encodeURIComponent(REF)}`]: detail(REF, "research.needs", { needs: [] }, CITATIONS),
    [`GET /api/v1/artifacts/${encodeURIComponent(PROFILE)}`]: detail(PROFILE, "research.profile", { name: "Corvane", prices: [{ value: "USD 7 per seat" }, { value: "USD 70 per site" }] }),
  })
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  qc.setQueryData(keys.documents, DOCS.map(({ text: _, ...d }) => d))
  for (const d of DOCS) qc.setQueryData(keys.document(d.doc_key, d.version), { text: d.text, mediaType: d.media_type })
  const base = artifactView(REF)
  const panel: PanelState = { mode: "pinned", tabs: [base], active: base.id }
  const onChange = vi.fn<(p: PanelState) => void>()
  // The panel's owner keeps its state, as the chat screen does.
  function Owner() {
    const [p, setP] = useState(panel)
    return <ViewPanel panel={p} onChange={(next) => { onChange(next); setP(next) }} spans={SPANS} />
  }
  const r = render(
    <QueryClientProvider client={qc}><TooltipProvider><Owner /></TooltipProvider></QueryClientProvider>,
  )
  return { ...r, onChange }
}

async function openCitations() {
  const user = userEvent.setup()
  await user.click(await screen.findByRole("tab", { name: `Citations ${CITATIONS.length}` }))
  return user
}

/** The view the panel opened last, from the state it reported. */
function opened(onChange: ReturnType<typeof vi.fn<(p: PanelState) => void>>): ViewRef | undefined {
  const last = onChange.mock.calls.at(-1)?.[0]
  return last?.tabs.find((t) => t.id === last.active)
}

const row = (target: string) => screen.getByRole("button", { name: new RegExp(`^Open citation \\d+: .*${target.replace(/[./]/g, "\\$&")}`) })
/** The passage marked inside the file's own view (not the band above it). */
const markedInView = () => document.querySelector("[data-cited-passage]")

async function clickRow(target: string) {
  const r = renderPanel()
  const user = await openCitations()
  await user.click(row(target))
  return { ...r, user }
}

afterEach(() => vi.unstubAllGlobals())

describe("the Citations tab opens an input span in the uploaded file, at its offsets", () => {
  it("JSON (reviews.json): the file opens as text with the cited passage marked in place", async () => {
    const { onChange } = await clickRow("EX-0001")
    await vi.waitFor(() => expect(opened(onChange)?.id).toBe("input:reviews/reviews.json@v1#EX-0001"))
    expect(opened(onChange)).toMatchObject({ docKey: "d-json", span: { id: "EX-0001", ...R2 } })
    await vi.waitFor(() => expect(markedInView()?.textContent).toBe(sliceChars(REVIEWS, R2.start, R2.end)))
    expect(screen.getByRole("region", { name: "Cited passage EX-0001" })).toBeTruthy()
  })

  it("JSON of records (shown as a table): the file opens as text with the cited passage marked in place", async () => {
    const { onChange } = await clickRow("EX-0010")
    await vi.waitFor(() => expect(opened(onChange)?.id).toBe("input:data/leads.json@v1#EX-0010"))
    expect(opened(onChange)).toMatchObject({ docKey: "d-leads", span: { id: "EX-0010", ...VEYRA_LEAD } })
    await vi.waitFor(() => expect(markedInView()?.textContent).toBe(sliceChars(LEADS, VEYRA_LEAD.start, VEYRA_LEAD.end)))
  })

  it("Markdown: the file opens with the cited passage shown and marked", async () => {
    const { onChange } = await clickRow("EX-0002")
    await vi.waitFor(() => expect(opened(onChange)?.id).toBe("input:notes/pricing.md@v2#EX-0002"))
    const band = await screen.findByRole("region", { name: "Cited passage EX-0002" })
    expect(within(band).getByText(/characters \d+–\d+/)).toBeTruthy()
    await vi.waitFor(() => expect(band.querySelector("mark")?.textContent).toBe("USD 7 per seat"))
  })

  it("CSV: the table opens with the cited row marked", async () => {
    const { onChange } = await clickRow("EX-0003")
    await vi.waitFor(() => expect(opened(onChange)?.id).toBe("input:data/prices.csv@v1#EX-0003"))
    await vi.waitFor(() => expect(document.querySelector("tr[data-cited-row]")).toBeTruthy())
    const cited = document.querySelector("tr[data-cited-row]") as HTMLElement
    expect(within(cited).getByText("Veyra")).toBeTruthy()
    expect(document.querySelectorAll("tr[data-cited-row]")).toHaveLength(1)
  })

  it("CSV: a span that is not one row opens the file's text with the passage marked", async () => {
    await clickRow("EX-0004")
    await vi.waitFor(() => expect(markedInView()?.textContent).toBe("price\nKelvra"))
    expect(document.querySelector("tr[data-cited-row]")).toBeNull()
  })

  it("plain text: the file opens with the cited passage marked in place", async () => {
    const { onChange } = await clickRow("EX-0005")
    await vi.waitFor(() => expect(opened(onChange)?.id).toBe("input:notes/call.txt@v1#EX-0005"))
    await vi.waitFor(() => expect(markedInView()?.textContent).toBe("the rollout slipped to March"))
  })
})

describe("the Citations tab opens every other kind of cite", () => {
  it("a world-web span opens its locator: host and path, span, offsets, version and the page's other spans", async () => {
    const { onChange } = await clickRow("EX-0116")
    await vi.waitFor(() => expect(opened(onChange)?.id).toBe("span:EX-0116"))
    const v = opened(onChange)!
    expect(v.url).toBeUndefined()
    const body = v.text?.body ?? ""
    expect(body).toContain("World-web page brightfield.example/product")
    expect(body).toContain("characters 120–236")
    expect(body).toContain("sha256:5a9a66920123456789")
    expect(body).toContain("EX-0117")
    expect(body).not.toContain("EX-0200")
    expect(body).toContain("text is not served")
  })

  it("the row's source label opens the same view as the row", async () => {
    const { onChange } = renderPanel()
    const user = await openCitations()
    await user.click(screen.getByText("EX-0116 · web/brightfield.example/product"))
    await vi.waitFor(() => expect(opened(onChange)?.id).toBe("span:EX-0116"))
  })

  it("a statement cite opens the person's answer as a locator", async () => {
    const { onChange } = await clickRow("EX-0311")
    await vi.waitFor(() => expect(opened(onChange)?.id).toBe("span:EX-0311"))
    expect(opened(onChange)?.text?.body).toContain("Your answer (I-0001)")
    expect(opened(onChange)?.text?.body).toContain("characters 0–70")
  })

  it("an artifact cite opens that artifact version at the pointer it cites", async () => {
    const { onChange } = await clickRow(PROFILE)
    await vi.waitFor(() => expect(opened(onChange)?.ref).toBe(PROFILE))
    expect(opened(onChange)).toMatchObject({ source: "artifact", focus: "/prices/0" })
    await vi.waitFor(() => expect(document.querySelector("[data-focus]")).toHaveTextContent("USD 7 per seat"))
    expect(screen.getByRole("button", { name: "Raw JSON" })).toHaveAttribute("aria-pressed", "true")
  })

  it("a row whose span is unknown stays inert and nothing throws", async () => {
    const { onChange } = renderPanel()
    const user = await openCitations()
    expect(screen.queryByRole("button", { name: /EX-9999/ })).toBeNull()
    const before = onChange.mock.calls.length
    await user.click(screen.getByText("a span nobody minted"))
    expect(onChange.mock.calls.length).toBe(before)
  })

  it("a row opens from the keyboard with Enter or Space", async () => {
    const { onChange } = renderPanel()
    const user = await openCitations()
    row("EX-0116").focus()
    await user.keyboard("{Enter}")
    await vi.waitFor(() => expect(opened(onChange)?.id).toBe("span:EX-0116"))
    await user.click(screen.getByRole("tab", { name: /research\.needs/ }))
    await user.click(await screen.findByRole("tab", { name: `Citations ${CITATIONS.length}` }))
    row("EX-0311").focus()
    await user.keyboard(" ")
    await vi.waitFor(() => expect(opened(onChange)?.id).toBe("span:EX-0311"))
  })
})

describe("an artifact cite as a real research run binds it, in the chat's URL-owned panel", () => {
  // research.findings@v1's citations[] from a fake research run (GET /artifacts), verbatim:
  // the read numbers from 0 and sends every absent field as null.
  const FINDINGS = "research.findings@v1"
  const COMPETITORS = "research.competitors@v1"
  const REAL = [
    { n: 0, pointer: "/findings/0/evidence/0/cite", quote: "Sales would not give a price until a call. Took three weeks.", target: "EX-0213", form: "span", path: null,
      record_id: "input/reviews/reviews.json", source: "inputs", version: "sha256:cc78a9b3", start: 4067, end: 4382 },
    { n: 3, pointer: "/unknowns/0/cite", quote: null, target: COMPETITORS, form: "artifact", path: "/manual_alternatives",
      record_id: null, source: null, version: null, start: null, end: null },
  ]

  function renderRoute(view: string) {
    const detail = (ref: string, kind: string, content: unknown, citations: unknown[] = []) =>
      json({ ref, kind, version: 1, versions: [1], media_type: "application/json", content, citations })
    mockFetch({
      [`GET /api/v1/artifacts/${encodeURIComponent(FINDINGS)}`]: detail(FINDINGS, "research.findings", { findings: [], unknowns: [] }, REAL),
      [`GET /api/v1/artifacts/${encodeURIComponent(COMPETITORS)}`]: detail(COMPETITORS, "research.competitors", { companies: [], manual_alternatives: ["spreadsheets and a field visit"] }),
    })
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const state = initialStore("S-0000000000aa").state
    function Route() {
      const [panel, setPanel] = usePanelUrl(state)
      return <ViewPanel panel={panel} onChange={setPanel} />
    }
    const router = createMemoryRouter([{ path: "/s/:session", element: <Route /> }],
      { initialEntries: [`/s/S-0000000000aa?view=${encodeURIComponent(view)}`] })
    render(<QueryClientProvider client={qc}><TooltipProvider><RouterProvider router={router} /></TooltipProvider></QueryClientProvider>)
    return router
  }

  it("the URL alone reopens it at the pointer: a reload, a shared link, or the URL landing before the tab", async () => {
    renderRoute(`artifact:${COMPETITORS}#/manual_alternatives`)
    expect(await screen.findByRole("tab", { name: /^research\.competitors \/manual_alternatives/ })).toHaveAttribute("aria-selected", "true")
    await vi.waitFor(() => expect(document.querySelector("[data-focus]")).toHaveTextContent("spreadsheets and a field visit"))
    expect(screen.getByRole("button", { name: "Raw JSON" })).toHaveAttribute("aria-pressed", "true")
  })

  it("opens that version in Raw JSON at the cited pointer, and the URL names it", async () => {
    const detail = (ref: string, kind: string, content: unknown, citations: unknown[] = []) =>
      json({ ref, kind, version: 1, versions: [1], media_type: "application/json", content, citations })
    mockFetch({
      [`GET /api/v1/artifacts/${encodeURIComponent(FINDINGS)}`]: detail(FINDINGS, "research.findings", { findings: [], unknowns: [] }, REAL),
      [`GET /api/v1/artifacts/${encodeURIComponent(COMPETITORS)}`]: detail(COMPETITORS, "research.competitors", { companies: [], manual_alternatives: ["spreadsheets and a field visit"] }),
    })
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const state = initialStore("S-0000000000aa").state
    function Route() {
      const [panel, setPanel] = usePanelUrl(state)
      return <ViewPanel panel={panel} onChange={setPanel} />
    }
    const router = createMemoryRouter([{ path: "/s/:session", element: <Route /> }],
      { initialEntries: [`/s/S-0000000000aa?view=${encodeURIComponent(`artifact:${FINDINGS}`)}`] })
    render(<QueryClientProvider client={qc}><TooltipProvider><RouterProvider router={router} /></TooltipProvider></QueryClientProvider>)
    const user = userEvent.setup()
    await user.click(await screen.findByRole("tab", { name: "Citations 2" }))
    await user.click(screen.getByRole("button", { name: `Open citation 2: ${COMPETITORS}` }))
    await vi.waitFor(() => expect(screen.getByRole("tab", { name: /^research\.competitors \/manual_alternatives/ })).toHaveAttribute("aria-selected", "true"))
    expect(router.state.location.search).toBe(`?view=${encodeURIComponent(`artifact:${COMPETITORS}#/manual_alternatives`)}`)
    await vi.waitFor(() => expect(document.querySelector("[data-focus]")).toHaveTextContent("spreadsheets and a field visit"))
    expect(screen.getByRole("button", { name: "Raw JSON" })).toHaveAttribute("aria-pressed", "true")
  })
})
