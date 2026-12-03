import { act, render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { MemoryRouter } from "react-router"
import { describe, expect, it, vi } from "vitest"
import { Graph } from "@/api/schemas"
import { impactFixture } from "@/test/fixtures/impact"
import { json, mockFetch } from "@/test/utils"
import { TooltipProvider } from "@/components/ui/tooltip"
import { Notice } from "@/app/chat/Parts"
import { graphView, impactView, SessionPulse, type ViewRef } from "@/features/session"
import { ArtifactGraph } from "./ArtifactGraph"
import { Legend } from "./Legend"
import { FRESHNESS } from "./model"
import { GraphPanelView, ImpactPanelView } from "./views"

function wrap(ui: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return (
    <QueryClientProvider client={qc}><MemoryRouter><TooltipProvider>{ui}</TooltipProvider></MemoryRouter></QueryClientProvider>
  )
}

describe("Legend", () => {
  it("names every freshness the runtime reports, with text beside each swatch", () => {
    render(<Legend mode="freshness" />)
    const items = within(screen.getByRole("list", { name: "Legend" })).getAllByRole("listitem")
    expect(items.map((i) => i.textContent)).toEqual([...FRESHNESS.map((f) => f.label), "search (not openable)", "cites", "read", "next version"])
    expect(FRESHNESS.map((f) => f.key)).toEqual(["current", "current_by_cutoff", "invalidated", "dirty", "rebuilding", "pending_revision"])
  })
  it("in the impact panel, names changed, stale, kept and untouched", () => {
    render(<Legend mode="impact" />)
    expect(screen.getByRole("list", { name: "Legend" })).toHaveTextContent(/Changed input.*Stale \(reopened\).*Kept.*Not touched/)
  })
})

describe("ArtifactGraph", () => {
  const graph = Graph.parse(impactFixture("graph"))

  it("opens the node a click or a keypress names, and expands a group in place", async () => {
    const onOpen = vi.fn()
    const user = userEvent.setup()
    render(wrap(<div style={{ width: 1200, height: 800 }}><ArtifactGraph graph={graph} onOpen={onOpen} groupAbove={20} /></div>))
    await user.click(await screen.findByRole("button", { name: /^Open Packet · C1/ }))
    expect(onOpen).toHaveBeenCalledWith(expect.objectContaining({ id: "patent.packet/C1@v1", type: "artifact" }))
    const record = screen.getByRole("button", { name: /^Open disclosures\/history\.csv, changed/ })
    record.focus()
    await user.keyboard("{Enter}")
    expect(onOpen).toHaveBeenLastCalledWith(expect.objectContaining({ id: "input/disclosures/history.csv@v2", type: "record" }))
    // a group is not opened in the panel: it expands
    expect(screen.queryByRole("button", { name: /^Open publications\/SYN-PUB-0001\.json/ })).toBeNull()
    await user.click(screen.getByRole("button", { name: /^Expand publications/ }))
    expect(await screen.findByRole("button", { name: /^Open publications\/SYN-PUB-0001\.json/ })).toBeInTheDocument()
    expect(onOpen).toHaveBeenCalledTimes(2)
  })

  it("the graph panel view opens an artifact node as its version in the panel", async () => {
    mockFetch({ "GET /api/v1/graph": json(impactFixture("graph")) })
    const onOpen = vi.fn()
    const user = userEvent.setup()
    render(wrap(<div style={{ width: 1200, height: 800 }}><GraphPanelView view={graphView({ session: "S-1" })} onOpen={onOpen} /></div>))
    await user.click(await screen.findByRole("button", { name: /^Open Selection/ }))
    expect(onOpen).toHaveBeenCalledWith(expect.objectContaining<Partial<ViewRef>>({ kind: "document", source: "artifact", ref: "patent.selection@v2" }))
    // a search is drawn, but opens nothing
    expect(screen.getAllByRole("img", { name: /^Search patent\.search_inputs.*\(not openable\)$/ })).toHaveLength(2)
    await user.click(screen.getByRole("button", { name: /^Open disclosures\/history\.csv/ }))
    expect(onOpen).toHaveBeenLastCalledWith(expect.objectContaining<Partial<ViewRef>>({ source: "input", docKey: "D-0004", version: "v2" }))
  })
})

describe("ImpactPanelView", () => {
  it("reads /impact by the notice's seq and tells the story in order with its counts", async () => {
    const { calls } = mockFetch({ "GET /api/v1/impact": json(impactFixture("impact-source-change")) })
    const onOpen = vi.fn()
    render(wrap(<ImpactPanelView view={impactView({ sinceSeq: 872 })} onOpen={onOpen} />))
    await screen.findByRole("heading", { name: /Stale, and why/ })
    expect(calls[0].path).toBe("/api/v1/impact")
    const sections = [...document.querySelectorAll("[data-section]")].map((s) => s.getAttribute("data-section"))
    expect(sections).toEqual(["changed", "stale", "kept", "plan", "status"])
    const counts = document.querySelector("dl[aria-label=\"Impact counts\"]")!
    expect([...counts.querySelectorAll(":scope > [data-count]")].map((d) => d.textContent)).toEqual(
      ["Stale104 direct · 6 downstream", "Rebuilt8", "Kept13", "If keyed on every read10", "Reviews open1", "Approvals waiting0"])
    const stale = screen.getByRole("region", { name: /Stale, and why/ })
    const extraction = within(stale).getAllByRole("listitem").find((li) => li.getAttribute("data-ref") === "patent.extraction/C1@v1")!
    expect(extraction).toHaveTextContent("Read disclosures/history.csv, which changed")
    expect(extraction.querySelector("[data-reason]")).toHaveTextContent("(cites nothing, so keyed on what it read)")
    // the prior art went stale through the searches whose hits changed
    const prior = within(stale).getAllByRole("listitem").find((li) => li.getAttribute("data-ref") === "patent.prior_art/C1@v1")!
    expect(prior).toHaveTextContent("Read the hits of the search “terms: sensor · kinds: prior_art_publication · limit: 1”, which changed when it re-ran")
    expect(screen.getByRole("region", { name: /What changed/ }).querySelector("[data-queries]")).toHaveTextContent("16 recorded searches re-ran; 2 found different hits:")
    const kept = screen.getByRole("region", { name: /Kept, and why/ })
    expect(within(kept).getAllByRole("listitem")).toHaveLength(13)
    await userEvent.click(within(extraction).getByRole("button", { name: "patent.extraction/C1@v1" }))
    expect(onOpen).toHaveBeenCalledWith(expect.objectContaining({ ref: "patent.extraction/C1@v1", kind: "document" }))
    expect(screen.getByRole("region", { name: /Live status/ })).toHaveTextContent(/waits on your review.*patent\.packet\/C1.*waiting to rebuild.*patent\.handoff\/C1/)
    expect(screen.getByRole("region", { name: /The rebuild plan/ })).toHaveTextContent("for R-0001 · reworks patent.comparison/C1")
  })

  it("reads /impact by correction id for an applied correction", async () => {
    const { calls } = mockFetch({ "GET /api/v1/impact": json(impactFixture("impact-correction")) })
    render(wrap(<ImpactPanelView view={impactView({ correction: "K-0001" })} />))
    expect(await screen.findByText("Correction K-0001")).toBeInTheDocument()
    expect(calls.map((c) => c.path)).toEqual(["/api/v1/impact"])
    // the correction's rebuild is still running: settled items say so plainly, and stay out of the live status
    const stale = screen.getByRole("region", { name: /Stale, and why/ })
    expect(within(stale).getAllByText("settled, no rebuild needed")).toHaveLength(8)
    expect(screen.getByRole("region", { name: /Live status/ })).not.toHaveTextContent("settled")
    expect(screen.getByRole("region", { name: /What changed/ })).toHaveTextContent("17 recorded searches re-ran; none found different hits.")
  })

  it("refetches when the session's runs, reviews or approvals move", async () => {
    let n = 0
    mockFetch({
      "GET /api/v1/impact": () => json(impactFixture(++n === 1 ? "impact-source-change" : "impact-source-change-later")),
      "GET /api/v1/graph": json(impactFixture("graph")),
    })
    const view = impactView({ sinceSeq: 872, session: "S-1" })
    const ui = (pulse: string) => wrap(<SessionPulse.Provider value={pulse}><div style={{ width: 1200, height: 900 }}><ImpactPanelView view={view} /></div></SessionPulse.Provider>)
    const { rerender } = render(ui("R-0005:run"))
    expect(await screen.findByText("Reviews open")).toBeInTheDocument()
    expect(document.querySelector("[data-count=reviews]")).toHaveTextContent("1")
    expect(screen.getByRole("group", { name: "Artifact graph" })).toBeInTheDocument()
    rerender(ui("R-0005:run"))
    expect(n).toBe(1)
    await act(async () => { rerender(ui("R-0005:run|I-0003:resolved")) })
    await waitFor(() => expect(document.querySelector("[data-count=rebuilt]")).toHaveTextContent("10"))
    expect(document.querySelector("[data-count=reviews]")).toHaveTextContent("0")
    expect(n).toBe(2)
  })

  it("says a correction that is not applied yet has changed nothing (409 not_applied), without an error", async () => {
    mockFetch({ "GET /api/v1/impact": json(impactFixture("impact-not-applied"), 409) })
    render(wrap(<ImpactPanelView view={impactView({ correction: "K-0002" })} />))
    const note = await screen.findByText(/is not applied yet, so it has changed nothing/)
    expect(note.closest("[data-refusal]")).toHaveAttribute("data-refusal", "not_applied")
    expect(screen.queryByText(/could not be loaded/)).toBeNull()
  })

  it("says a change that is not in your log (404) plainly", async () => {
    mockFetch({ "GET /api/v1/impact": json({ error: { code: "not_found", message: "no input change at or after 9", details: null } }, 404) })
    render(wrap(<ImpactPanelView view={impactView({ sinceSeq: 9 })} />))
    expect(await screen.findByText(/This change is not in your log: no input change at or after that point, or it belongs to someone else/)).toBeInTheDocument()
  })

  it("says so when the read fails for any other reason", async () => {
    mockFetch({ "GET /api/v1/impact": json({ error: { code: "validation", message: "name one of since_seq and correction", details: null } }, 422) })
    render(wrap(<ImpactPanelView view={impactView({ sinceSeq: 9 })} />))
    expect(await screen.findByText(/The impact could not be loaded: validation · name one of since_seq and correction/)).toBeInTheDocument()
  })

  it("the graph panel says another owner's (or an unknown) session plainly", async () => {
    mockFetch({ "GET /api/v1/graph": json({ error: { code: "not_found", message: "no session S-x", details: null } }, 404) })
    render(wrap(<GraphPanelView view={graphView({ session: "S-x" })} />))
    expect(await screen.findByText(/This session is not in your log, or it belongs to someone else/)).toBeInTheDocument()
  })
})

describe("query nodes on the canvas", () => {
  const g = Graph.parse({
    nodes: [
      { id: "query:find?{x}@v1", type: "query", label: "find?{x}", query: "find?{x}", version: 1, changed: false, latest: true },
      { id: "art/K@v1", type: "artifact", kind: "art", key: "K", version: 1, label: "Art", freshness: "invalidated", latest: true },
    ],
    edges: [{ from: "query:find?{x}@v1", to: "art/K@v1", type: "read", detail: { span: null, pointer: null, strength: "strong" } }],
  })
  it("draws a search as a distinct, non-clickable node, and the legend names it", async () => {
    const onOpen = vi.fn()
    render(wrap(<div style={{ width: 1200, height: 800 }}><ArtifactGraph graph={g} onOpen={onOpen}
      highlight={{ changed: new Set(["query:find?{x}"]), stale: new Set(["art/K"]), kept: new Set() }} /></div>))
    const q = await screen.findByRole("img", { name: /^Search find\?\{x\}, its hits changed \(not openable\)/ })
    expect(q).toHaveAttribute("data-node-type", "query")
    expect(screen.queryByRole("button", { name: /^Open find/ })).toBeNull()
    await userEvent.click(q)
    expect(onOpen).not.toHaveBeenCalled()
    expect(screen.getByRole("list", { name: "Legend" }).querySelector("[data-legend=query]")).toHaveTextContent("search (not openable)")
  })
})

describe("the Inputs changed notice", () => {
  it("offers the Change impact panel", async () => {
    const onClick = vi.fn()
    render(wrap(<Notice tone="wait" text="Inputs changed: disclosures/history.csv." action={{ label: "See the impact", onClick }} />))
    await userEvent.click(screen.getByRole("button", { name: "See the impact" }))
    expect(onClick).toHaveBeenCalledOnce()
  })
})
