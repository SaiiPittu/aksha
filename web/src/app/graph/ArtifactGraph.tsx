import { memo, useEffect, useMemo, useRef, useState } from "react"
import {
  Background, BackgroundVariant, Controls, Handle, MarkerType, Position, ReactFlow, ReactFlowProvider, useReactFlow,
  type Edge, type Node, type NodeProps,
} from "@xyflow/react"
import "@xyflow/react/dist/style.css"
import "./graph.css"
import { FileText, Layers, Package, Search } from "lucide-react"
import type { Graph } from "@/api"
import { cn } from "@/lib/utils"
import { buildGraphModel, freshnessMeta, queryText, layoutModel, NODE_H, NODE_W, fitPadding, openingViewport, visibleInset, type Highlight, type Inset, type ModelEdge, type ModelNode } from "./model"
import { Legend } from "./Legend"

type Data = { node: ModelNode; dim: boolean; onActivate: (n: ModelNode) => void }
type FlowNode = Node<Data, "aksha">

const toneClass: Record<string, string> = {
  changed: "border-status-wait bg-status-wait-soft ring-2 ring-status-wait/25",
  stale: "border-status-bad/70 bg-status-bad-soft/60",
  kept: "border-status-ok/60 bg-status-ok-soft/50",
}
const chipTone: Record<string, string> = {
  ok: "bg-status-ok-soft text-status-ok", wait: "bg-status-wait-soft text-status-wait",
  bad: "bg-status-bad-soft text-status-bad", run: "bg-status-run-soft text-status-run",
}

function NodeCard({ data }: NodeProps<FlowNode>) {
  const { node: n, dim, onActivate } = data
  const f = freshnessMeta(n.freshness)
  const Icon = n.type === "record" ? FileText : n.type === "group" ? Layers : n.type === "query" ? Search : Package
  // A query node (a recorded search) is the path a change took, not a thing to open.
  const query = n.type === "query"
  const what = n.type === "group" ? `Expand ${n.label}` : `Open ${n.label}`
  const hits = query && n.tone === "changed"
  const full = query && n.source ? queryText(n.source) : n.label
  const className = cn(
    "nopan nodrag flex flex-col justify-center gap-0.5 rounded-lg border bg-card px-2.5 text-left shadow-xs transition-[opacity,box-shadow] outline-none",
    !query && "hover:shadow-md focus-visible:ring-[3px] focus-visible:ring-ring/60",
    n.type === "group" && "border-dashed bg-muted/50",
    query && "rounded-full border-dotted bg-muted/40 px-3.5 shadow-none",
    n.tone && toneClass[n.tone],
    dim && "opacity-45 hover:opacity-100 focus-visible:opacity-100",
  )
  const body = <>
    <span className="flex min-w-0 items-center gap-1.5">
      <Icon aria-hidden className="size-3.5 shrink-0 text-muted-foreground" />
      <span className={cn("min-w-0 flex-1 truncate text-[12px] font-medium text-foreground", query && "font-mono text-[11px] font-normal")}>{n.label}</span>
      {n.changed && !query && <span className="shrink-0 rounded-full bg-status-wait px-1.5 text-[10px] leading-4 font-medium text-background">changed</span>}
      {hits && <span className="shrink-0 rounded-full bg-status-wait px-1.5 text-[10px] leading-4 font-medium text-background">new hits</span>}
    </span>
    <span className="flex min-w-0 items-center gap-1.5">
      <span className="min-w-0 flex-1 truncate font-mono text-[10.5px] text-muted-foreground">{n.sub}</span>
      {f && <span className={cn("shrink-0 rounded-full px-1.5 text-[10px] leading-4 font-medium", chipTone[f.tone])}>{f.label}</span>}
    </span>
  </>
  return (
    <>
      <Handle type="target" position={Position.Left} isConnectable={false} className="aksha-handle" />
      {query ? (
        <div role="img" data-node-id={n.id} data-node-type="query" data-tone={n.tone ?? "none"} title={full}
          aria-label={`Search ${full}${hits ? ", its hits changed" : ""} (not openable)`}
          style={{ width: NODE_W, height: NODE_H }} className={className}>
          {body}
        </div>
      ) : (
        <button type="button" onClick={() => onActivate(n)} data-node-id={n.id} data-node-type={n.type} data-tone={n.tone ?? "none"}
          aria-label={`${what}${n.changed ? ", changed" : ""}${f ? `, ${f.label}` : ""}`}
          style={{ width: NODE_W, height: NODE_H }} className={className}>
          {body}
        </button>
      )}
      <Handle type="source" position={Position.Right} isConnectable={false} className="aksha-handle" />
    </>
  )
}

const nodeTypes = { aksha: memo(NodeCard) }

const noop = () => {}

const quiet = "color-mix(in oklab, var(--muted-foreground) 45%, transparent)"
function edgeStyle(e: ModelEdge, dimmed: boolean): Pick<Edge, "style" | "markerEnd"> {
  const color = e.hot ? "var(--status-bad)" : quiet
  const dash = e.type === "read" ? (e.weak ? "2 4" : "6 4") : e.type === "revision_of" || e.type === "supersedes" ? "1 4" : undefined
  return {
    style: { stroke: color, strokeWidth: e.hot ? 1.75 : e.type === "primary_input" ? 1.6 : 1.15, strokeDasharray: dash, opacity: dimmed && !e.hot ? 0.45 : 1 },
    markerEnd: { type: MarkerType.ArrowClosed, color, width: 14, height: 14 },
  }
}

export interface ArtifactGraphProps {
  graph: Graph
  /** Marks changed inputs, stale and kept artifacts (the impact panel); the rest dims. */
  highlight?: Highlight
  /** A click (or Enter) on an artifact or input node. */
  onOpen?: (node: ModelNode) => void
  className?: string
  /** Fold untouched siblings past this many nodes (default 40). */
  groupAbove?: number
  /** Canvas pixels something overlays (a peek panel on the right): the fit keeps clear of them. */
  cover?: Partial<Inset>
}

/**
 * The artifact graph: inputs on the left, each artifact version to the right of what it
 * read. Zoom, pan and fit; a legend; a click opens the node in the panel; a group node
 * expands in place. Colours are theme tokens only.
 */
export function ArtifactGraph(props: ArtifactGraphProps) {
  return <ReactFlowProvider><Canvas {...props} /></ReactFlowProvider>
}

function Canvas({ graph, highlight, onOpen, className, groupAbove, cover }: ArtifactGraphProps) {
  const [allVersions, setAllVersions] = useState(false)
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(new Set())
  // The impact panel starts on what the change touched; the rest is one click away.
  const [everything, setEverything] = useState(false)
  const onlyTouched = !!highlight && !everything
  const model = useMemo(() => buildGraphModel(graph, { allVersions, expanded, highlight, groupAbove, onlyTouched }),
    [graph, allVersions, expanded, highlight, groupAbove, onlyTouched])
  const placed = useMemo(() => layoutModel(model), [model])
  const flow = useReactFlow()

  const activate = (n: ModelNode) => {
    if (n.type === "query") return
    if (n.type === "group") setExpanded((s) => new Set([...s, n.id]))
    else onOpen?.(n)
  }
  const nodes: FlowNode[] = model.nodes.map((n) => {
    const p = placed.get(n.id)!
    return {
      id: n.id, type: "aksha", position: { x: p.x, y: p.y }, width: NODE_W, height: NODE_H,
      data: { node: n, dim: !!highlight && !n.tone, onActivate: activate },
      draggable: false, connectable: false, selectable: false, focusable: false,
    }
  })
  const edges: Edge[] = model.edges.map((e) => ({
    id: e.id, source: e.from, target: e.to, type: "default", focusable: false, selectable: false, ...edgeStyle(e, !!highlight),
  }))

  // Refit when the shape changes (a group expands, versions show), not on every render.
  const shape = `${model.nodes.length}|${model.edges.length}`
  const box = useRef<HTMLDivElement>(null)
  const [size, setSize] = useState({ w: 0, h: 0 })
  useEffect(() => {
    const el = box.current
    if (!el) return
    const measure = () => setSize((s) => (s.w === el.clientWidth && s.h === el.clientHeight ? s : { w: el.clientWidth, h: el.clientHeight }))
    measure()
    const ro = new ResizeObserver(measure)
    ro.observe(el)
    return () => ro.disconnect()
  }, [])
  // The visible part of the canvas: padding, the zoom controls, and anything overlaying it.
  const { top = 0, right = 0, bottom = 0, left = 0 } = cover ?? {}
  const inset = useMemo(() => visibleInset({ top, right, bottom, left }), [top, right, bottom, left])
  // Re-open the view when the shape, the canvas size (fullscreen, pin) or the covered part
  // (a peek panel) changes, not on every render.
  useEffect(() => {
    if (!size.w || !size.h) return
    void flow.setViewport(openingViewport(placed.values(), size.w, size.h, inset))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shape, size.w, size.h, inset, flow])

  const grouped = expanded.size > 0 || model.nodes.some((n) => n.type === "group")
  return (
    <div role="group" aria-label="Artifact graph" className={cn("aksha-graph flex h-full min-h-0 w-full flex-col", className)}>
      {/* Above the canvas, not over it: the toolbar can never cover a node. */}
      <div role="toolbar" aria-label="Graph options" data-graph-toolbar className="flex shrink-0 flex-wrap items-center gap-1.5 border-b bg-muted/30 px-3 py-1.5">
        <span className="rounded-md border bg-card px-2 py-1 font-mono text-[11px] text-muted-foreground tabular-nums shadow-xs">
          {model.nodes.length} nodes · {model.edges.length} edges
        </span>
        <button type="button" aria-pressed={allVersions} onClick={() => setAllVersions((v) => !v)}
          className={cn("rounded-md border bg-card px-2 py-1 text-[11.5px] font-medium text-muted-foreground shadow-xs hover:text-foreground focus-visible:ring-[3px] focus-visible:ring-ring/60 outline-none",
            allVersions && "bg-secondary text-foreground")}>
          Every version
        </button>
        {highlight && (
          <button type="button" aria-pressed={!everything} onClick={() => setEverything((v) => !v)}
            className={cn("rounded-md border bg-card px-2 py-1 text-[11.5px] font-medium text-muted-foreground shadow-xs hover:text-foreground focus-visible:ring-[3px] focus-visible:ring-ring/60 outline-none",
              !everything && "bg-secondary text-foreground")}>
            Only what it touched
          </button>
        )}
        {grouped && (
          <button type="button" onClick={() => setExpanded((s) => (s.size ? new Set() : new Set(model.nodes.filter((n) => n.type === "group").map((n) => n.id))))}
            className="rounded-md border bg-card px-2 py-1 text-[11.5px] font-medium text-muted-foreground shadow-xs hover:text-foreground focus-visible:ring-[3px] focus-visible:ring-ring/60 outline-none">
            {expanded.size ? "Fold groups" : "Expand groups"}
          </button>
        )}
      </div>
      <div ref={box} className="relative min-h-0 flex-1">
      <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes}
        minZoom={0.15} maxZoom={2} nodesDraggable={false} nodesConnectable={false} elementsSelectable={false}
        // The node's own button opens it; a click handler here only keeps nodes clickable (pointer events on).
        onNodeClick={noop}
        proOptions={{ hideAttribution: true }}>
        <Background variant={BackgroundVariant.Dots} gap={18} size={1} />
        {/* Beside an overlaying panel, not under it. */}
        <Controls showInteractive={false} position="bottom-right" aria-label="Zoom and fit" fitViewOptions={{ padding: fitPadding(inset) }}
          style={right ? { marginRight: 15 + right } : undefined} />
      </ReactFlow>
      </div>
      <Legend mode={highlight ? "impact" : "freshness"} />
    </div>
  )
}
