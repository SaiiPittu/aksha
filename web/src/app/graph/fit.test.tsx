import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { Graph } from "@/api/schemas"
import { impactFixture } from "@/test/fixtures/impact"
import { json, mockFetch, renderRoutes } from "@/test/utils"
import { ArtifactGraph } from "./ArtifactGraph"
import { GraphPage } from "./GraphPage"
import { buildGraphModel, fitPadding, layoutModel, NODE_W, visibleInset } from "./model"

// The zoom controls' props, to read the fit button's options.
const controls = vi.hoisted(() => [] as { fitViewOptions?: { padding?: unknown } }[])
vi.mock("@xyflow/react", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@xyflow/react")>()
  return { ...actual, Controls: (p: { fitViewOptions?: { padding?: unknown } }) => { controls.push(p); return null } }
})

// jsdom lays nothing out: give the canvas a 1200x800 size so the graph opens.
const W = 1200, H = 800
beforeAll(() => {
  Object.defineProperty(HTMLElement.prototype, "clientWidth", { configurable: true, get: () => W })
  Object.defineProperty(HTMLElement.prototype, "clientHeight", { configurable: true, get: () => H })
})
// The real getters live on Element.prototype; dropping the overrides restores them.
afterAll(() => { for (const k of ["clientWidth", "clientHeight"]) Reflect.deleteProperty(HTMLElement.prototype, k) })

const graph = Graph.parse(impactFixture("graph"))

/** The viewport React Flow applied, read from its transform. */
function viewport(container: HTMLElement) {
  const t = (container.querySelector(".react-flow__viewport") as HTMLElement).style.transform
  const m = /translate\((-?[\d.]+)px,\s*(-?[\d.]+)px\)\s*scale\(([\d.]+)\)/.exec(t)
  if (!m) throw new Error(`no viewport transform: ${t}`)
  return { x: +m[1], y: +m[2], zoom: +m[3] }
}

describe("ArtifactGraph fit", () => {
  it("puts the toolbar above the canvas, never over a node", () => {
    const { container } = render(<div style={{ width: W, height: H }}><ArtifactGraph graph={graph} /></div>)
    const bar = screen.getByRole("toolbar", { name: "Graph options" })
    expect(bar).toHaveTextContent(/\d+ nodes · \d+ edges/)
    expect(bar).toContainElement(screen.getByRole("button", { name: "Every version" }))
    const canvas = container.querySelector(".react-flow")!
    expect(canvas.contains(bar)).toBe(false)
    expect(bar.compareDocumentPosition(canvas) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it("opens with the first column inside the padding, not at x=0", async () => {
    const { container } = render(<div style={{ width: W, height: H }}><ArtifactGraph graph={graph} /></div>)
    await vi.waitFor(() => expect(viewport(container).zoom).toBeGreaterThan(0))
    await vi.waitFor(() => expect(viewport(container).x).not.toBe(0))
    const v = viewport(container)
    const at = [...layoutModel(buildGraphModel(graph)).values()]
    const i = visibleInset()
    expect(v.x + Math.min(...at.map((p) => p.x)) * v.zoom).toBeGreaterThanOrEqual(i.left - 0.5)
    expect(v.y + Math.min(...at.map((p) => p.y)) * v.zoom).toBeGreaterThanOrEqual(i.top - 0.5)
  })

  it("the fit button pads by the visible-area inset, the covering panel included", () => {
    controls.length = 0
    render(<div style={{ width: W, height: H }}><ArtifactGraph graph={graph} cover={{ right: 480 }} /></div>)
    expect(controls.at(-1)?.fitViewOptions?.padding).toEqual(fitPadding(visibleInset({ right: 480 })))
    expect(controls.at(-1)?.fitViewOptions?.padding).toEqual({ top: "24px", right: "552px", bottom: "24px", left: "24px" })
  })
})

/** Two nodes, one edge: small enough to fit, so the fit centres it in what is visible. */
function smallGraph() {
  const raw = impactFixture("graph") as { as_of_seq: number; nodes: { id: string }[]; edges: { from: string; to: string }[] }
  const edge = raw.edges[0]
  return { ...raw, nodes: raw.nodes.filter((n) => n.id === edge.from || n.id === edge.to), edges: [edge] }
}
/** The graph's right edge on screen under the applied viewport. */
function rightEdge(container: HTMLElement, g: ReturnType<typeof smallGraph>) {
  const v = viewport(container)
  const at = [...layoutModel(buildGraphModel(Graph.parse(g))).values()]
  return v.x + Math.max(...at.map((p) => p.x + NODE_W)) * v.zoom
}

describe("the opening fit keeps clear of a covering panel", () => {
  it("centres a graph that fits in what the panel leaves visible, not under it", async () => {
    const g = smallGraph()
    const { container } = render(<div style={{ width: W, height: H }}><ArtifactGraph graph={Graph.parse(g)} cover={{ right: 400 }} /></div>)
    await vi.waitFor(() => expect(viewport(container).x).not.toBe(0))
    const edge = W - visibleInset({ right: 400 }).right
    await vi.waitFor(() => expect(rightEdge(container, g)).toBeLessThanOrEqual(edge + 0.5))
  })

  it("GraphPage measures a peek panel and the graph refits clear of it", async () => {
    const g = smallGraph()
    mockFetch({ "GET /api/v1/graph": json(g) })
    // jsdom has no layout: a ResizeObserver that reports a panel at once (and nothing else), and a peek panel 400px wide.
    const ro = globalThis.ResizeObserver
    globalThis.ResizeObserver = class {
      cb: ResizeObserverCallback
      constructor(cb: ResizeObserverCallback) { this.cb = cb }
      observe(el: Element) { if (el.matches("aside")) this.cb([], this as unknown as ResizeObserver) }
      unobserve() {}
      disconnect() {}
    } as unknown as typeof ResizeObserver
    const offset = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "offsetWidth")
    Object.defineProperty(HTMLElement.prototype, "offsetWidth", {
      configurable: true, get() { return (this as HTMLElement).matches("aside[data-mode=peek]") ? 400 : 0 },
    })
    try {
      const user = userEvent.setup()
      const { container } = renderRoutes([{ path: "/s/:session/graph", element: <GraphPage /> }], "/s/S-1/graph")
      await user.click((await screen.findAllByRole("button", { name: /^Open / }))[0])
      await user.click(await screen.findByRole("button", { name: "Unpin panel" }))
      await waitFor(() => expect(container.querySelector("aside[data-mode=peek]")).not.toBeNull())
      const edge = W - visibleInset({ right: 400 }).right
      await waitFor(() => expect(rightEdge(container, g)).toBeLessThanOrEqual(edge + 0.5))
    } finally {
      globalThis.ResizeObserver = ro
      if (offset) Object.defineProperty(HTMLElement.prototype, "offsetWidth", offset)
      else Reflect.deleteProperty(HTMLElement.prototype, "offsetWidth")
    }
  })
})
