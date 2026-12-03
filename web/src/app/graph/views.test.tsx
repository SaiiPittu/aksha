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
    expect(items.map((i) => i.textContent)).toEqual([...FRESHNESS.map((f) => f.label), "cites", "read", "next version"])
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
    render(wrap(<div style={{ width: 1200, height: 800 }}><ArtifactGraph graph={graph} onOpen={onOpen} groupAbove={40} /></div>))
    await user.click(await screen.findByRole("button", { name: /^Open Counsel-review packet · C1/ }))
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
    await user.click(await screen.findByRole("button", { name: /^Open Chosen candidate/ }))
    expect(onOpen).toHaveBeenCalledWith(expect.objectContaining<Partial<ViewRef>>({ kind: "document", source: "artifact", ref: "patent.selection@v2" }))
    await user.click(screen.getByRole("button", { name: /^Open disclosures\/history\.csv/ }))
    expect(onOpen).toHaveBeenLastCalledWith(expect.objectContaining<Partial<ViewRef>>({ source: "input", docKey: "D-0004", version: "v2" }))
  })
})

describe("ImpactPanelView", () => {
  it("reads /impact by the notice's seq and tells the story in order with its counts", async () => {
    const { calls } = mockFetch({ "GET /api/v1/impact": json(impactFixture("impact-source-change")) })
    const onOpen = vi.fn()
    render(wrap(<ImpactPanelView view={impactView({ sinceSeq: 4100 })} onOpen={onOpen} />))
    await screen.findByRole("heading", { name: /Stale, and why/ })
    expect(calls[0].path).toBe("/api/v1/impact")
    const sections = [...document.querySelectorAll("[data-section]")].map((s) => s.getAttribute("data-section"))
    expect(sections).toEqual(["changed", "stale", "kept", "plan", "status"])
    const counts = document.querySelector("dl[aria-label=\"Impact counts\"]")!
    expect([...counts.querySelectorAll("[data-count]")].map((d) => d.textContent)).toEqual(
      ["Rebuilt17", "Kept17", "If keyed on every read27", "Reviews open1", "Approvals waiting0"])
    const stale = screen.getByRole("region", { name: /Stale, and why/ })
    const extraction = within(stale).getAllByRole("listitem").find((li) => li.getAttribute("data-ref") === "patent.extraction/C1@v1")!
    expect(extraction).toHaveTextContent("Cites EX-0112 in disclosures/history.csv, which changed")
    expect(extraction).toHaveTextContent("DISC-05,2025-11-21")
    const kept = screen.getByRole("region", { name: /Kept, and why/ })
    expect(within(kept).getAllByRole("listitem")).toHaveLength(17)
    await userEvent.click(within(extraction).getByRole("button", { name: "patent.extraction/C1@v1" }))
    expect(onOpen).toHaveBeenCalledWith(expect.objectContaining({ ref: "patent.extraction/C1@v1", kind: "document" }))
    expect(screen.getByRole("region", { name: /Live status/ })).toHaveTextContent(/waits on your review.*patent\.packet\/C1/)
  })

  it("reads /impact by correction id for an applied correction", async () => {
    const { calls } = mockFetch({ "GET /api/v1/impact": json(impactFixture("impact-correction")) })
    render(wrap(<ImpactPanelView view={impactView({ correction: "K-0001" })} />))
    expect(await screen.findByText("Correction K-0001")).toBeInTheDocument()
    expect(calls.map((c) => c.path)).toEqual(["/api/v1/impact"])
  })

  it("refetches when the session's runs, reviews or approvals move", async () => {
    let n = 0
    mockFetch({
      "GET /api/v1/impact": () => json(impactFixture(++n === 1 ? "impact-source-change" : "impact-source-change-later")),
      "GET /api/v1/graph": json(impactFixture("graph")),
    })
    const view = impactView({ sinceSeq: 4100, session: "S-1" })
    const ui = (pulse: string) => wrap(<SessionPulse.Provider value={pulse}><div style={{ width: 1200, height: 900 }}><ImpactPanelView view={view} /></div></SessionPulse.Provider>)
    const { rerender } = render(ui("R-0005:run"))
    expect(await screen.findByText("Reviews open")).toBeInTheDocument()
    expect(document.querySelector("[data-count=reviews]")).toHaveTextContent("1")
    expect(screen.getByRole("group", { name: "Artifact graph" })).toBeInTheDocument()
    rerender(ui("R-0005:run"))
    expect(n).toBe(1)
    await act(async () => { rerender(ui("R-0005:run|I-0003:resolved")) })
    await waitFor(() => expect(document.querySelector("[data-count=approvals]")).toHaveTextContent("1"))
    expect(document.querySelector("[data-count=reviews]")).toHaveTextContent("0")
    expect(n).toBe(2)
  })

  it("says so when the read fails", async () => {
    mockFetch({ "GET /api/v1/impact": json({ error: { code: "not_found", message: "no change at seq 9", details: null } }, 404) })
    render(wrap(<ImpactPanelView view={impactView({ sinceSeq: 9 })} />))
    expect(await screen.findByText(/The impact could not be loaded: not_found · no change at seq 9/)).toBeInTheDocument()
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
