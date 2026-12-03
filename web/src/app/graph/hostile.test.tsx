import { render, screen } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { MemoryRouter } from "react-router"
import { describe, expect, it } from "vitest"
import { Graph } from "@/api/schemas"
import { json, mockFetch } from "@/test/utils"
import { TooltipProvider } from "@/components/ui/tooltip"
import { impactView } from "@/features/session"
import { ArtifactGraph } from "./ArtifactGraph"
import { ImpactPanelView } from "./views"

const X = `<img src=x onerror="window.__pwned=1"><b>bold</b>`
const noMarkup = (root: ParentNode) => {
  expect(root.querySelector("img[src='x']")).toBeNull()
  expect(root.querySelector("b")).toBeNull()
  expect((window as { __pwned?: number }).__pwned).toBeUndefined()
}
function wrap(ui: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return <QueryClientProvider client={qc}><MemoryRouter><TooltipProvider>{ui}</TooltipProvider></MemoryRouter></QueryClientProvider>
}

describe("hostile content renders as plain text", () => {
  it("in graph nodes and tooltips", async () => {
    const g = Graph.parse({
      nodes: [
        { id: `input/${X}@v2`, type: "record", label: X, record: `input/${X}`, version: 2, doc_key: "D-1", changed: true, latest: true },
        { id: `query:${X}@v1`, type: "query", label: X, query: X, version: 1, changed: true, latest: true },
        { id: `art/K@v1`, type: "artifact", kind: "art", key: "K", version: 1, label: X, freshness: "invalidated", latest: true, run: X },
      ],
      edges: [
        { from: `input/${X}@v2`, to: "art/K@v1", type: "read", detail: { span: X, pointer: X, strength: "strong" } },
        { from: `query:${X}@v1`, to: "art/K@v1", type: "read", detail: { span: null, pointer: null, strength: "strong" } },
      ],
    })
    const { container } = render(wrap(<div style={{ width: 1200, height: 800 }}><ArtifactGraph graph={g} /></div>))
    await screen.findAllByText(X, { exact: false })
    noMarkup(container)
  })

  it("in the impact panel", async () => {
    mockFetch({ "GET /api/v1/impact": json({
      as_of_seq: 1,
      change: { kind: "correction", seq: 1, id: X, records: [{ id: X, kind: "artifact", from: 1, to: 2, spans: null }], queries: { rerun: 1, changed: [X] } },
      stale: [{ ref: X, freshness: "invalidated", status: X, rebuilt_as: X, why: [
        { via: "cite", reason: X, record: X, query: null, span: X, quote_before: X, quote_after: X, through: null, now: null },
        { via: X, reason: X, record: null, query: X, span: null, quote_before: null, quote_after: null, through: X, now: X },
      ] }],
      kept: [{ ref: X, why: X, detail: X }],
      plan: [{ run: X, agent: X, for_runs: [X], reworks: [X], state: X }],
      counts: { rebuilt: 0, kept: 0, reviews_open: 0, approvals_waiting: 0 },
    }) })
    const { container } = render(wrap(<ImpactPanelView view={impactView({ correction: "K-1" })} />))
    await screen.findByRole("heading", { name: /Stale, and why/ })
    expect(container.textContent).toContain(X)
    noMarkup(container)
  })
})
