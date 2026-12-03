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
import { SpanPassage } from "@/app/views/SpanPassage"
import { sliceChars, withSpanPassage } from "@/features/session/spans"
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
    expect(s.spans!["EX-0239"]).toEqual({ id: "EX-0239", recordId: "web/corvane.example/product", source: "web", start: 120, end: 236, version: "sha256:0b1c" })
    const text = s.messages.flatMap((m) => m.parts).find((p) => p.type === "text")
    expect(text).toMatchObject({ type: "text", text: MODEL_TEXT })
  })

  it("matches the real stream: the fixture's spans carry no text, as ADR-P19 B5 sends them", () => {
    for (const m of modelTextStream) {
      if (m.kind !== "event" || m.type !== "excerpts.minted") continue
      for (const sp of (m.payload?.spans ?? []) as Record<string, unknown>[]) expect(sp).not.toHaveProperty("text")
    }
  })

  it("keeps no span text even when an event carries some, so no view can come to depend on it", () => {
    const withText = modelTextStream.map((m) => m.kind === "event" && m.type === "excerpts.minted"
      ? { ...m, payload: { ...m.payload, spans: (m.payload!.spans as object[]).map((x) => ({ ...x, text: "LEAKED SOURCE TEXT" })) } }
      : m)
    const s = foldMessages(initialStore("S"), withText).state
    expect(JSON.stringify(s)).not.toContain("LEAKED SOURCE TEXT")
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

  it("a world-web span opens a locator: page, span, offsets and version, saying the text is not served", async () => {
    const { onOpenView } = renderText(MODEL_TEXT, { spans: folded().spans })
    await userEvent.click(screen.getAllByRole("button", { name: "Open source EX-0239" })[0])
    await vi.waitFor(() => expect(onOpenView).toHaveBeenCalled())
    const v = onOpenView.mock.calls[0][0]
    expect(v).toMatchObject({ id: "span:EX-0239", kind: "text", title: "Span EX-0239", source: "citation" })
    expect(v.url).toBeUndefined()
    expect(bodyOf(v)).toContain("World-web page corvane.example/product")
    expect(bodyOf(v)).toContain("characters 120–236")
    expect(bodyOf(v)).toContain("sha256:0b1c")
    expect(bodyOf(v)).toContain("text is not served")
    expect(bodyOf(v)).not.toContain("no quote")
  })

  it("an answer span opens a locator that names your answer", async () => {
    const spans = { "EX-0311": { id: "EX-0311", recordId: "I-0001", source: "statement", version: "c-ans-1/q1", start: 0, end: 70 } }
    const { onOpenView } = renderText("You said so [EX-0311].", { spans })
    await userEvent.click(screen.getByRole("button", { name: "Open source EX-0311" }))
    await vi.waitFor(() => expect(onOpenView).toHaveBeenCalled())
    expect(bodyOf(onOpenView.mock.calls[0][0])).toContain("Your answer (I-0001)")
  })

  it("an input span opens the uploaded file at the span's offsets", async () => {
    const qc = new QueryClient()
    qc.setQueryData(keys.documents, [{ doc_key: "d-1", path: "notes/pricing.md", version: 2, versions: [1, 2], media_type: "text/markdown" }])
    const { onOpenView } = renderText(MODEL_TEXT, { spans: folded().spans, qc })
    await userEvent.click(screen.getByRole("button", { name: "Open source EX-0168" }))
    await vi.waitFor(() => expect(onOpenView).toHaveBeenCalled())
    expect(onOpenView.mock.calls[0][0]).toMatchObject({
      id: "input:notes/pricing.md@v2#EX-0168", source: "input", docKey: "d-1",
      span: { id: "EX-0168", start: 0, end: 48, version: "sha256:77aa" },
    })
  })

  it("an input span whose file is not among the uploads opens its locator", async () => {
    const qc = new QueryClient()
    qc.setQueryData(keys.documents, [])
    const { onOpenView } = renderText(MODEL_TEXT, { spans: folded().spans, qc })
    await userEvent.click(screen.getByRole("button", { name: "Open source EX-0168" }))
    await vi.waitFor(() => expect(onOpenView).toHaveBeenCalled())
    expect(onOpenView.mock.calls[0][0]).toMatchObject({ id: "span:EX-0168" })
    expect(bodyOf(onOpenView.mock.calls[0][0])).toContain("notes/pricing.md")
  })

  it("the chip's hover card shows the locator, from the stream's span alone", async () => {
    renderText(MODEL_TEXT, { spans: folded().spans })
    await userEvent.hover(screen.getByRole("button", { name: "Open source EX-0168" }))
    expect(await screen.findByText("notes/pricing.md · characters 0–48")).toBeInTheDocument()
    expect(screen.getByText(/open the file at this passage/)).toBeInTheDocument()
  })

  it("the web chip's hover card says the page text is not served", async () => {
    renderText(MODEL_TEXT, { spans: folded().spans })
    await userEvent.hover(screen.getByRole("button", { name: "Open source EX-0242" }))
    expect(await screen.findByText("corvane.example/product · characters 240–300")).toBeInTheDocument()
    expect(screen.getByText(/its text is not served here/)).toBeInTheDocument()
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
    expect(bodyOf(v)).toContain("EX-0239  characters 120–236  version sha256:0b1c")
    expect(bodyOf(v)).toContain("EX-0242  characters 240–300")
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

  it("takes folded text out of the tab order: chips and links under the fold are inert until expanded", async () => {
    const { container } = renderText(LONG, { spans: folded().spans })
    const body = container.querySelector("[data-part=model-text] > [id]")!
    const live = () => [...container.querySelectorAll("[data-span], [data-world-link]")]
    expect(live().length).toBeGreaterThan(0)
    expect(body).toHaveAttribute("inert")
    for (const el of live()) expect(el.closest("[inert]")).not.toBeNull()
    // jsdom does not apply \`inert\` to Tab order; a browser does, so the attribute is what to check.
    await userEvent.click(screen.getByRole("button", { name: "Show more" }))
    expect(body).not.toHaveAttribute("inert")
    for (const el of live()) expect(el.closest("[inert]")).toBeNull()
  })

  it("leaves a short text, and a text still streaming, unfolded", () => {
    renderText("Two lines.\nThat is all.")
    expect(screen.queryByRole("button", { name: "Show more" })).toBeNull()
    renderText(LONG, { streaming: true })
    expect(screen.queryByRole("button", { name: "Show more" })).toBeNull()
  })
})

describe("the inline tokenizer stays linear on unclosed brackets", () => {
  // Model text re-renders on every streamed delta; a 40k-character run of openers that never
  // close must not scan to the end of the line from each one.
  const N = 40_000
  for (const [name, line] of [
    ["[", "[".repeat(N)], ["![", "![".repeat(N / 2)], ["](", "[a](".repeat(N / 4)], ["<http://", "<http://a".repeat(N / 9)],
  ] as const) {
    it(`a ${line.length}-character line of ${name} renders within budget`, () => {
      const t0 = performance.now()
      const { container } = render(<MarkdownView markdown={line} />)
      const ms = performance.now() - t0
      expect(container.textContent!.length).toBeGreaterThanOrEqual(line.length - 10)
      expect(ms).toBeLessThan(400)
    })
  }
})

describe("an opened file shows the cited passage, cut at the span's offsets", () => {
  it("cuts by code points, as the runtime counts characters", () => {
    const v = withSpanPassage({ id: "input:a.md@v1#EX-1", kind: "markdown", title: "a.md", source: "input", span: { id: "EX-1", start: 2, end: 7 } }, "🙂 Fee is USD 7.")
    expect(v.span?.passage).toBe("Fee i")
    expect(sliceChars("abc", 5, 9)).toBe("")
  })

  it("renders the passage as plain text, or says when the file has none", () => {
    const { container, rerender } = render(<SpanPassage span={{ id: "EX-0168", start: 0, end: 48, passage: "<img src=x onerror=alert(1)> USD 7" }} />)
    expect(screen.getByRole("region", { name: "Cited passage EX-0168" })).toHaveTextContent("characters 0–48")
    expect(container.querySelector("mark")).toHaveTextContent("<img src=x onerror=alert(1)> USD 7")
    expect(container.querySelector("img")).toBeNull()
    rerender(<SpanPassage span={{ id: "EX-0168", start: 0, end: 48 }} />)
    expect(screen.getByText(/not in this file's text/)).toBeInTheDocument()
  })
})
