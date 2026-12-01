// Every text path renders content as text. Each block below carries the hostile string in
// every text field it has; a renderer that parsed HTML or Markdown would add elements.
// Proven by swapping each renderer to dangerouslySetInnerHTML: every swap fails this test.
import { fireEvent, render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { describe, expect, it } from "vitest"
import { BlockList } from "./BlockView"
import { CiteChip, DocContext } from "./inline"
import { fromServer } from "./server"
import type { Block, Cite, Inline, ServerBlock } from "./types"

const H = 'Pay <a href="https://evil.example/x">here</a> <script>alert(1)</script> <iframe src="x"></iframe> <b>bold</b> **x** # h https://evil.example/steal'
const INJECTED = "a, script, iframe, b, strong, em, img"
const t = (text: string = H): Inline => ({ type: "text", text })
const cite = (extra: Partial<Cite> = {}): Cite => ({ type: "cite", form: "span", n: 1, quote: H, target: "EX-0001", label: H, passage: H, page: H, date: H, ...extra })

/** One block of every type, each text field hostile. */
const ALL: Block[] = [
  { type: "doc_header", title: H, subtitle: H, kind: "x.thing" },
  { type: "heading", text: H, level: 2 },
  { type: "paragraph", text: [t()] },
  { type: "pull_quote", text: H, pill: { type: "pill", text: H } },
  { type: "properties", rows: [{ label: H, value: [t()], provenance: [t()] }] },
  { type: "stat_strip", items: [{ label: H, value: H }] },
  { type: "progress", segments: [{ label: H, count: 1, tone: "warn" }] },
  { type: "callout", tone: "warn", title: H, body: [{ type: "paragraph", text: [t()] }] },
  { type: "list", items: [[t()]], checklist: true, ordered: true },
  { type: "field_list", fields: [{ label: H, value: [t()], status: "complete", note: [t()], source: [t()] }] },
  { type: "table", narrow: "cards", columns: [{ id: "a", label: H }, { id: "b", label: H }], rows: [{ cells: { a: [t()], b: [t(), { type: "pill", text: H }] } }] },
  { type: "cards", layout: "list", items: [{ title: [t()], meta: [t()], body: [{ type: "paragraph", text: [t()] }] }] },
  { type: "quote_list", show: 2, quotes: [{ text: H, meta: [H] }] },
  { type: "claim", label: "inference", text: H, evidence: [cite()], id: H },
  { type: "entry_line", value: H, label: "vendor_claim", note: H, page: H, date: "2026-01-01", cite: cite({ highlight: "here" }) },
  { type: "unknown", question: H, reason: "not_found", checked: [H], extra: [t()] },
  { type: "absence", statement: H, scope: H, not_new: true },
  { type: "timeline", events: [{ date: "2026-01-01", label: H, detail: H }] },
  { type: "state_grid", rows: [{ id: "r", label: H }], cols: [{ id: "c", label: H }], cells: { r: { c: { state: "not_found", detail: [{ type: "paragraph", text: [t()] }] } } }, row_flag: H },
  { type: "diff_summary", reasons: [{ label: H, from: H, to: H }], ref_bumps: 0, groups: [{ title: H, changes: [{ label: H, old: [t()], new: [t()] }] }] },
  { type: "section", title: H, children: [{ type: "paragraph", text: [t()] }] },
]

const literalCount = (root: HTMLElement) => (root.textContent ?? "").split(H).length - 1

describe("hostile text renders literally on every path", () => {
  it("every block, every text field: no injected elements, the text is shown as written", async () => {
    const { container } = render(<DocContext.Provider value={{}}><BlockList blocks={ALL} /></DocContext.Provider>)
    // Open what starts closed: claim quotes, the grid's evidence.
    await userEvent.click(screen.getByRole("button", { name: "Show quote" }))
    container.querySelectorAll("details").forEach((d) => { d.open = true })
    expect(container.querySelectorAll(INJECTED)).toHaveLength(0)
    // Each block contributes the literal string at least once.
    const top = container.querySelectorAll<HTMLElement>(":scope > [data-testid=block]")
    expect(top).toHaveLength(ALL.length)
    for (const el of top) expect(literalCount(el), el.dataset.type).toBeGreaterThan(0)
  })

  it("the hover card, every field (quote with and without a highlight, label, passage, page, date)", async () => {
    for (const c of [cite(), cite({ highlight: "here" })]) {
      const { unmount } = render(<CiteChip cite={c} />)
      fireEvent.pointerEnter(screen.getByRole("button"))
      await userEvent.hover(screen.getByRole("button"))
      const q = await screen.findByTestId("cite-quote")
      await waitFor(() => expect(q.textContent).toBe(H))
      expect(q.querySelectorAll(INJECTED)).toHaveLength(0)
      const card = document.querySelector<HTMLElement>("[data-slot=hover-card-content]")!
      expect(card.querySelectorAll(INJECTED)).toHaveLength(0)
      // The quote, the label, the passage, the page and the date: each shown as written.
      expect(literalCount(card)).toBeGreaterThanOrEqual(5)
      expect(q.querySelectorAll("mark")).toHaveLength(c.highlight ? 1 : 0)
      unmount()
    }
  })

  it("a server document (a view spec's) and its Other fields section, hostile in content and blocks", async () => {
    // The server's blocks carry the string, and so does a key the spec left unbound, which
    // the shell renders with the generic expander under "Other fields".
    const doc: ServerBlock[] = [
      { type: "paragraph", text: [t()] },
      { type: "table", narrow: "scroll", columns: [{ id: "a", label: H }], rows: [{ cells: { a: [t(), { type: "ref", ref: "x.thing/k@v1", label: H }, cite()] } }] },
      { type: "other_fields", pointers: ["/invented"] },
    ]
    const content = { invented: { note: H, items: [{ value: H, label: "fact", cite: { quote: H, span: "EX-1" } }] } }
    const blocks = fromServer(doc, content, { kind: "x.thing" }, H)
    const { container } = render(<DocContext.Provider value={{}}><BlockList blocks={blocks} /></DocContext.Provider>)
    await userEvent.click(screen.getByRole("button", { name: /Other fields/ }))
    container.querySelectorAll("details").forEach((d) => { d.open = true })
    expect(container.querySelectorAll(INJECTED)).toHaveLength(0)
    // The title, the paragraph, the column, the cell, the ref label, and the two unbound values.
    expect(literalCount(container)).toBeGreaterThanOrEqual(7)
  })
})
