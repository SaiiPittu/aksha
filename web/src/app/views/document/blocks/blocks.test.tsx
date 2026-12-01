// Every block: props in, accessible output out.
import { render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { describe, expect, it, vi } from "vitest"
import { BlockList } from "../BlockView"
import { DocContext, type DocActions } from "../inline"
import type { Block, Cite } from "../types"

const show = (blocks: Block[], actions: DocActions = {}) =>
  render(<DocContext.Provider value={actions}><BlockList blocks={blocks} /></DocContext.Provider>)
const cite = (extra: Partial<Cite> = {}): Cite => ({ type: "cite", form: "span", n: 3, quote: "EUR 249 per unit", target: "EX-0064", ...extra })

describe("blocks", () => {
  it("doc_header: a level-1 title, the kind, version and writer", () => {
    show([{ type: "doc_header", title: "Competitor matrix", kind: "research.matrix", version: "v2", versions: 3, freshness: "current", writer: { agent: "research", task_path: "matrix" }, saved_at: "2026-11-28T10:05:00Z", run: "R-0001" }])
    expect(screen.getByRole("heading", { level: 1, name: "Competitor matrix" })).toBeInTheDocument()
    expect(screen.getByText("research.matrix")).toBeInTheDocument()
    expect(screen.getByText(/v2 of 3 · by research · matrix · saved 28 Nov 2026, 10:05 UTC · run R-0001/)).toBeInTheDocument()
  })
  it("heading: its level and a muted count", () => {
    show([{ type: "heading", text: "Pricing", level: 2, count: 4 }])
    expect(screen.getByRole("heading", { level: 2 })).toHaveTextContent("Pricing4")
  })
  it("paragraph: text runs", () => {
    show([{ type: "paragraph", text: [{ type: "text", text: "Prices as listed" }], tone: "muted" }])
    expect(screen.getByText("Prices as listed")).toBeInTheDocument()
  })
  it("pull_quote: the verdict and its pill", () => {
    show([{ type: "pull_quote", text: "Collect more evidence", pill: { type: "pill", text: "Rule R4", tone: "info" } }])
    expect(screen.getByText("Collect more evidence").closest("blockquote")).toBeInTheDocument()
    expect(screen.getByText("Rule R4")).toBeInTheDocument()
  })
  it("properties: a term and its definition", () => {
    show([{ type: "properties", rows: [{ label: "Segment", value: [{ type: "text", text: "offices" }], provenance: [cite({ form: "statement", quote: undefined })] }] }])
    expect(screen.getByRole("term")).toHaveTextContent("Segment")
    expect(screen.getByRole("definition")).toHaveTextContent("offices")
    expect(screen.getByRole("button", { name: /^Your answer/ })).toBeInTheDocument()
  })
  it("stat_strip: a labelled list of numbers", () => {
    show([{ type: "stat_strip", items: [{ label: "companies", value: "5" }, { label: "pages", value: "6" }] }])
    const list = screen.getByRole("list", { name: "Summary" })
    expect(within(list).getAllByRole("listitem").map((l) => l.textContent)).toEqual(["5companies", "6pages"])
  })
  it("progress: counts in words, not colour alone", () => {
    show([{ type: "progress", segments: [{ label: "complete", count: 10, tone: "success" }, { label: "missing", count: 0, tone: "danger" }, { label: "for counsel", count: 4, tone: "warn" }] }])
    expect(screen.getByRole("group", { name: "Progress: 10 complete · 0 missing · 4 for counsel" })).toBeInTheDocument()
  })
  it("callout: a named note with its body", () => {
    show([{ type: "callout", tone: "warn", title: "Price conflict, left open", body: [{ type: "paragraph", text: [{ type: "text", text: "USD 229 per unit" }] }] }])
    const note = screen.getByRole("note", { name: "Price conflict, left open" })
    expect(note).toHaveTextContent("USD 229 per unit")
  })
  it("list: an ordered read-only checklist", () => {
    show([{ type: "list", ordered: true, checklist: true, items: [[{ type: "text", text: "Who are the inventors?" }]] }])
    expect(screen.getByRole("listitem")).toHaveTextContent("1.Who are the inventors?")
    expect(screen.getByRole("img", { name: "Open item" })).toBeInTheDocument()
  })
  it("field_list: status pills and a filter", async () => {
    show([{ type: "field_list", fields: [
      { label: "Applicant", value: [], status: "needs_counsel_confirmation", required: true, note: [{ type: "text", text: "Counsel to confirm." }] },
      { label: "Title", value: [{ type: "text", text: "Self-calibrating baseline" }], status: "complete" },
      { label: "Representative", value: [], status: "missing" },
    ] }])
    expect(screen.getAllByRole("listitem")).toHaveLength(3)
    expect(screen.getAllByRole("listitem")[0]).toHaveTextContent("ApplicantRequired◆Needs counsel")
    await userEvent.click(screen.getByRole("button", { name: /^Missing/ }))
    expect(screen.getAllByRole("listitem")).toHaveLength(1)
    expect(screen.getByRole("listitem")).toHaveTextContent("Representative")
  })
  it("table: a table with headers, and cards for a narrow container", async () => {
    const openRef = vi.fn()
    show([{ type: "table", narrow: "cards", columns: [{ id: "company", label: "Company" }, { id: "price", label: "Price" }],
      rows: [{ cells: { company: [{ type: "text", text: "Noctra" }], price: [{ type: "text", text: "EUR 249" }] }, href: "research.profile/noctra@v1" }] }], { openRef })
    expect(screen.getByRole("columnheader", { name: "Company" })).toBeInTheDocument()
    expect(screen.getByRole("cell", { name: "EUR 249" })).toBeInTheDocument()
    await userEvent.click(screen.getAllByRole("button", { name: "Open research.profile/noctra@v1" })[0])
    expect(openRef).toHaveBeenCalledWith("research.profile/noctra@v1")
  })
  it("table: a wide table scrolls in its own focusable frame and says so", () => {
    const sw = vi.spyOn(HTMLElement.prototype, "scrollWidth", "get").mockReturnValue(1370)
    const cw = vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(505)
    show([{ type: "table", narrow: "cards", columns: ["company", "power", "privacy", "battery"].map((id) => ({ id, label: id })),
      rows: [{ cells: { company: [{ type: "text", text: "Noctra" }], power: [{ type: "text", text: "Battery powered" }] } }] }])
    const frame = screen.getByRole("region", { name: "Table of company, scrolls sideways" })
    expect(frame).toHaveAttribute("tabindex", "0")
    expect(frame.className).toContain("overflow-x-auto")
    expect(screen.getByText("Scroll sideways to see all 4 columns →")).toBeInTheDocument()
    sw.mockRestore(); cw.mockRestore()
  })
  it("cards: a titled item per record", () => {
    show([{ type: "cards", layout: "gallery", items: [{ title: [{ type: "text", text: "Kelvra Systems" }], body: [{ type: "paragraph", text: [{ type: "text", text: "PoE" }] }] }] }])
    expect(screen.getByRole("heading", { level: 3, name: "Kelvra Systems" })).toBeInTheDocument()
  })
  it("quote_list: the first quotes, then all", async () => {
    show([{ type: "quote_list", show: 1, quotes: [{ text: "Battery died" }, { text: "Too many cables" }] }])
    expect(screen.queryByText("Too many cables")).toBeNull()
    await userEvent.click(screen.getByRole("button", { name: "Show all 2" }))
    expect(screen.getByText("Too many cables")).toBeInTheDocument()
  })
  it("claim: the label, the statement and its evidence", async () => {
    show([{ type: "claim", label: "inference", text: "Prices run from 6 to 9.", evidence: [cite(), cite({ n: 4, quote: "EUR 9" })] }])
    expect(screen.getByText("Inference")).toBeInTheDocument()
    expect(screen.getAllByRole("button", { name: /^Source \d/ })).toHaveLength(2)
    await userEvent.click(screen.getByRole("button", { name: "Show 2 quotes" }))
    expect(screen.getByText("EUR 9")).toBeInTheDocument()
  })
  it("entry_line: a sourced value with its label, page and date", () => {
    show([{ type: "entry_line", value: "5 year battery life", label: "vendor_claim", page: "https://noctra.example/product", date: "2026-07-08", cite: cite() }])
    expect(screen.getByText("Vendor claim")).toBeInTheDocument()
    expect(screen.getByText("noctra.example · 8 Jul 2026")).toBeInTheDocument()
  })
  it("unknown: the question and why, never blank", () => {
    show([{ type: "unknown", question: "What does Noctra charge?", reason: "not_found" }])
    expect(screen.getByText("What does Noctra charge?")).toBeInTheDocument()
    expect(screen.getByText("· Not found")).toBeInTheDocument()
  })
  it("absence: the statement, scope and the patent caveat", () => {
    show([{ type: "absence", statement: "No family shows F3.", scope: "SYN-PRI-2021-0412", not_new: true }])
    expect(screen.getByText(/not a finding that the element is new/)).toBeInTheDocument()
  })
  it("timeline: dated events in order", () => {
    show([{ type: "timeline", events: [{ date: "2021-04-12", label: "Priority" }, { date: "2022-10-13", label: "Publication" }] }])
    expect(screen.getAllByRole("listitem").map((l) => l.textContent)).toEqual(["12 Apr 2021Priority", "13 Oct 2022Publication"])
  })
  it("state_grid: states as words with a row flag and a legend", () => {
    show([{ type: "state_grid", rows: [{ id: "F1", label: "F1" }, { id: "F3", label: "F3" }], cols: [{ id: "A", label: "Family A", starred: true }, { id: "B", label: "Family B" }],
      cells: { F1: { A: { state: "disclosed" }, B: { state: "partial" } }, F3: { A: { state: "not_found" }, B: { state: "not_found" } } }, row_flag: "No family shows this" }])
    const row = screen.getAllByRole("row").find((r) => r.textContent?.startsWith("F3"))!
    expect(row).toHaveTextContent("No family shows this")
    expect(screen.getAllByText("Shown").length).toBeGreaterThan(0)
    expect(screen.getByLabelText("Legend")).toHaveTextContent(/Shown.*Partly.*Not seen.*closest/)
  })
  it("diff_summary: the truncation banner and changes", () => {
    show([{ type: "diff_summary", reasons: [], ref_bumps: 3, truncated: { shown: 40, total: 57 }, groups: [{ title: "Recommendation", changes: [{ label: "Next action", old: [{ type: "text", text: "Take to counsel now" }], new: [{ type: "text", text: "Collect more evidence" }] }] }] }])
    expect(screen.getByRole("note")).toHaveTextContent("Showing 40 of 57 changes")
    expect(screen.getByText("3 references updated")).toBeInTheDocument()
  })
  it("section: collapsible, with its children", async () => {
    show([{ type: "section", title: "Show quoted text", collapsed: true, children: [{ type: "paragraph", text: [{ type: "text", text: "inner" }] }] }])
    const btn = screen.getByRole("button", { name: "Show quoted text" })
    expect(btn).toHaveAttribute("aria-expanded", "false")
    await userEvent.click(btn)
    expect(screen.getByText("inner")).toBeInTheDocument()
  })
  it("raw_hint: opens Raw JSON", async () => {
    const openRaw = vi.fn()
    show([{ type: "raw_hint", pointer: "" }], { openRaw })
    await userEvent.click(screen.getByRole("button", { name: "Open in Raw JSON" }))
    expect(openRaw).toHaveBeenCalled()
  })
  it("an unknown block type renders nothing", () => {
    const { container } = show([{ type: "nope" } as unknown as Block])
    expect(container.querySelector("[data-testid=block]")).toBeEmptyDOMElement()
  })
})
