import { describe, expect, it, vi } from "vitest"
import { render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { TooltipProvider } from "@/components/ui/tooltip"
import { keys } from "@/api"
import { foldMessages, initialStore } from "@/features/session/reducer"
import { isWorldWebUrl, webRecordId } from "@/features/session/worldWeb"
import type { SpanRef, ViewRef } from "@/features/session/types"
import { MarkdownView, linkKind, parseMarkdown } from "@/app/views/MarkdownView"
import { MODEL_TEXT, modelTextStream } from "@/test/fixtures/modelText"
import { TextPart } from "./Parts"

const folded = () => foldMessages(initialStore("S-md-0001"), modelTextStream).state

function renderText(text: string, opts: { spans?: Record<string, SpanRef>; streaming?: boolean; qc?: QueryClient } = {}) {
  const onOpenView = vi.fn<(v: ViewRef) => void>()
  const qc = opts.qc ?? new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const r = render(
    <QueryClientProvider client={qc}><TooltipProvider>
      <TextPart text={text} spans={opts.spans} streaming={opts.streaming} onOpenView={onOpenView} />
    </TooltipProvider></QueryClientProvider>,
  )
  return { ...r, onOpenView }
}

const bodyOf = (v: ViewRef) => v.text?.body ?? ""

describe("the session stream's span index", () => {
  it("indexes every minted span by its ID, with its record, offsets, version and quote", () => {
    const s = folded()
    expect(Object.keys(s.spans ?? {}).sort()).toEqual(["EX-0168", "EX-0239", "EX-0242"])
    expect(s.spans!["EX-0239"]).toMatchObject({ recordId: "web/corvane.example/product", source: "web", start: 120, end: 236, version: "sha256:0b1c" })
    expect(s.spans!["EX-0239"].quote).toContain("USD 199 per unit")
    const text = s.messages.flatMap((m) => m.parts).find((p) => p.type === "text")
    expect(text).toMatchObject({ type: "text", text: MODEL_TEXT })
  })

  it("ignores a minted event with no spans (the shown-only case)", () => {
    const s = foldMessages(initialStore("S"), [{ kind: "event", seq: 1, type: "excerpts.minted", payload: { shown: ["EX-1"], spans: [] } }]).state
    expect(s.spans).toBeUndefined()
  })
})

describe("model text renders as Markdown", () => {
  it("renders the GFM table, heading, bold, italic, list, inline code and keeps line breaks", () => {
    const { container } = renderText(MODEL_TEXT, { spans: folded().spans })
    expect(screen.getByRole("heading", { level: 2, name: "Listed prices" })).toBeInTheDocument()
    const table = screen.getByRole("table")
    expect(within(table).getAllByRole("columnheader").map((c) => c.textContent)).toEqual(["Item", "Listed price", "Source"])
    expect(within(table).getAllByRole("row")).toHaveLength(3)
    expect(within(table).getByText("USD 199 per unit")).toBeInTheDocument()
    expect(container.querySelector("strong")).toHaveTextContent("per-unit")
    expect(container.querySelector("em")).toHaveTextContent("launch offer")
    expect(screen.getAllByRole("listitem")).toHaveLength(2)
    expect([...container.querySelectorAll("code")].map((c) => c.textContent)).toEqual(["price_usd", "199"])
    // Two source lines of one paragraph stay two lines.
    const p = screen.getByText(/Checked on/).closest("p")!
    expect(p.querySelectorAll("br")).toHaveLength(1)
    expect(p).toHaveTextContent("An unminted id stays text")
    // No pipe soup.
    expect(container.textContent).not.toContain("|---|")
  })

  it("renders a fenced code block as code", () => {
    const { container } = renderText("Run it:\n\n```bash\nmake check\n```")
    expect(container.querySelector("pre code")).toHaveTextContent("make check")
  })

  it("never stalls on a line no block claims (a stray pipe)", () => {
    expect(parseMarkdown("| a lone pipe line\nnext line")).toEqual([{ t: "p", lines: ["| a lone pipe line", "next line"] }])
  })
})

describe("span IDs become citation chips", () => {
  it("one chip per known ID, also inside a table cell and a grouped [EX-a, EX-b]; an unknown ID stays text", () => {
    renderText(MODEL_TEXT, { spans: folded().spans })
    expect(screen.getAllByRole("button", { name: "Open source EX-0239" })).toHaveLength(2)
    expect(screen.getByRole("button", { name: "Open source EX-0242" })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Open source EX-0168" })).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /EX-9999/ })).toBeNull()
    expect(screen.getByText(/\[EX-9999\]/)).toBeInTheDocument()
  })

  it("without a span index every ID stays plain text", () => {
    renderText(MODEL_TEXT)
    expect(screen.queryByRole("button", { name: /Open source/ })).toBeNull()
    expect(screen.getAllByText(/\[EX-0239\]/).length).toBeGreaterThan(0)
  })

  it("a world-web span opens its quote at that span in the panel, as a document cite does", async () => {
    const { onOpenView } = renderText(MODEL_TEXT, { spans: folded().spans })
    await userEvent.click(screen.getAllByRole("button", { name: "Open source EX-0239" })[0])
    const v = onOpenView.mock.calls[0][0]
    expect(v).toMatchObject({ id: "citation:web/corvane.example/product", kind: "text", title: "Quote EX-0239", source: "citation" })
    expect(bodyOf(v)).toContain("USD 199 per unit")
    expect(bodyOf(v)).toContain("From corvane.example/product, span EX-0239.")
  })

  it("an input span opens the uploaded file, carrying the quote as its highlight", async () => {
    const qc = new QueryClient()
    qc.setQueryData(keys.documents, [{ doc_key: "d-1", path: "notes/pricing.md", version: 2, versions: [1, 2], media_type: "text/markdown" }])
    const { onOpenView } = renderText(MODEL_TEXT, { spans: folded().spans, qc })
    await userEvent.click(screen.getByRole("button", { name: "Open source EX-0168" }))
    await vi.waitFor(() => expect(onOpenView).toHaveBeenCalled())
    expect(onOpenView.mock.calls[0][0]).toMatchObject({ id: "input:notes/pricing.md@v2", source: "input", docKey: "d-1", highlight: "Insights fee confirmed at USD 7 per sensor-month." })
  })

  it("the chip's hover card shows the quoted text as plain text", async () => {
    const spans = { "EX-0001": { id: "EX-0001", recordId: "web/a.example/p", source: "web", quote: "<b>bold?</b> <img src=x onerror=alert(1)>" } }
    renderText("See [EX-0001].", { spans })
    await userEvent.hover(screen.getByRole("button", { name: "Open source EX-0001" }))
    const quote = await screen.findByText("<b>bold?</b> <img src=x onerror=alert(1)>")
    expect(quote.querySelector("b, img")).toBeNull()
    expect(document.querySelector("img")).toBeNull()
  })
})

describe("links", () => {
  it("a world-web link opens the page offline in the panel and is never an anchor", async () => {
    const spans = folded().spans
    const { container, onOpenView } = renderText(MODEL_TEXT, { spans })
    expect(container.querySelector("a[href]")).toBeNull()
    const link = container.querySelector<HTMLButtonElement>("[data-world-link]")!
    expect(link).toHaveTextContent("the product page")
    await userEvent.click(link)
    const v = onOpenView.mock.calls[0][0]
    expect(v).toMatchObject({ id: "web:web/corvane.example/product", kind: "text", title: "corvane.example/product" })
    expect(v.url).toBeUndefined()
    expect(bodyOf(v)).toContain("does not load it from the internet")
    expect(bodyOf(v)).toContain("EX-0239")
    expect(bodyOf(v)).toContain("billed annually")
  })

  it("knows a world-web host only by its .example name, and records pages as the runtime does", () => {
    expect(isWorldWebUrl("https://corvane.example/product")).toBe(true)
    expect(isWorldWebUrl("http://buildingwords.example/glossary/occupancy-sensor")).toBe(true)
    expect(isWorldWebUrl("https://corvane.example.evil.test/x")).toBe(false)
    expect(isWorldWebUrl("https://example.com/")).toBe(false)
    expect(isWorldWebUrl("javascript://corvane.example/%0aalert(1)")).toBe(false)
    expect(isWorldWebUrl("data:text/html,corvane.example")).toBe(false)
    expect(webRecordId("https://Corvane.example/")).toBe("web/corvane.example/index")
    expect(webRecordId("https://a.example/p/?q=1")).toBe("web/a.example/p?q=1")
    expect(linkKind("javascript:alert(1)")).toBe("unsafe")
    expect(linkKind("/relative")).toBe("unsafe")
    expect(linkKind("https://x.test")).toBe("http")
  })
})

// Model text can echo a fetched page or an injected instruction: everything must stay inert.
const HOSTILE = [
  "<script>alert(1)</script>",
  "<img src=x onerror=alert(2)>",
  "[click me](javascript:alert(3))",
  "[data link](data:text/html;base64,PHNjcmlwdD5hbGVydCg0KTwvc2NyaXB0Pg==)",
  "[mail](mailto:someone@corvane.example)",
  "![tracking pixel](https://evil.test/pixel.png)",
  "![inline](data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=)",
  "<table><tr><td onclick=alert(5)>cell</td></tr></table>",
  "<iframe src=https://evil.test></iframe>",
  "[outside page](https://evil.test/a) and <https://evil.test/b>",
  "**<a href=https://evil.test>bold anchor</a>**",
].join("\n\n")

function expectInert(root: HTMLElement) {
  expect(root.querySelector("script, img, iframe, object, embed, svg:not(.lucide), table, a[href]")).toBeNull()
  for (const el of root.querySelectorAll("*")) {
    for (const a of el.attributes) expect(a.name.startsWith("on"), `${el.tagName} has ${a.name}`).toBe(false)
  }
  expect(root.querySelector("[data-world-link]")).toBeNull()
  expect(root.textContent).toContain("<script>alert(1)</script>")
  expect(root.textContent).toContain("<img src=x onerror=alert(2)>")
  expect(root.textContent).toContain("<table><tr><td onclick=alert(5)>cell</td></tr></table>")
  expect(root.textContent).toContain("[image: tracking pixel]")
  expect(root.textContent).toContain("[image: inline]")
  expect(root.textContent).toContain("click me (javascript:alert(3)")
  expect(root.textContent).toContain("outside page (https://evil.test/a)")
  expect(root.textContent).toContain("(https://evil.test/b)")
  expect(root.textContent).toContain("(mailto:someone@corvane.example)")
  expect(root.textContent).not.toContain("evil.test/pixel.png)") // the image URL is not shown or fetched
}

describe("hostile model text renders inert", () => {
  it("in the chat thread", () => {
    const { container } = renderText(HOSTILE, { spans: folded().spans })
    expectInert(container)
    // No hostile link became a button: the only one is the fold toggle.
    expect(screen.queryAllByRole("button").map((b) => b.textContent)).toEqual(["Show more"])
  })

  it("in the panel's Markdown view, which has no hooks at all", () => {
    const { container } = render(<MarkdownView markdown={HOSTILE} />)
    expectInert(container)
  })
})

describe("long text folds", () => {
  const LONG = `${MODEL_TEXT}\n\n${Array.from({ length: 10 }, (_, i) => `Line ${i + 1} of the long tail.`).join("\n")}`

  it("folds past about 8 lines, and Show more / Show less toggle it from the keyboard", async () => {
    const { container } = renderText(LONG, { spans: folded().spans })
    const more = screen.getByRole("button", { name: "Show more" })
    const body = container.querySelector(`#${CSS.escape(more.getAttribute("aria-controls")!)}`)!
    expect(more).toHaveAttribute("aria-expanded", "false")
    expect(body).toHaveAttribute("data-folded")
    more.focus()
    await userEvent.keyboard("{Enter}")
    const less = screen.getByRole("button", { name: "Show less" })
    expect(less).toHaveAttribute("aria-expanded", "true")
    expect(body).not.toHaveAttribute("data-folded")
    await userEvent.keyboard(" ")
    expect(screen.getByRole("button", { name: "Show more" })).toHaveAttribute("aria-expanded", "false")
  })

  it("leaves a short text, and a text still streaming, unfolded", () => {
    renderText("Two lines.\nThat is all.")
    expect(screen.queryByRole("button", { name: "Show more" })).toBeNull()
    renderText(LONG, { streaming: true })
    expect(screen.queryByRole("button", { name: "Show more" })).toBeNull()
  })
})
