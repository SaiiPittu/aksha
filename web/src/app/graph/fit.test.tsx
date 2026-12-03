import { render, screen } from "@testing-library/react"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { Graph } from "@/api/schemas"
import { impactFixture } from "@/test/fixtures/impact"
import { ArtifactGraph } from "./ArtifactGraph"
import { buildGraphModel, fitPadding, layoutModel, visibleInset } from "./model"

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
