// The artifact graph's pure model: from the /graph read to the nodes and edges the canvas
// draws, then a layered layout. No React here, so every rule is unit-tested.
//
// Readability at about 80 nodes comes from these folds, both reversible in the UI:
//  - versions: a slot's older versions fold into its latest node (the revision edge between
//    them disappears, the node lists its versions);
//  - groups: past `groupAbove` (60) nodes, three or more untouched, current siblings (artifacts of one
//    kind, or inputs in one folder) fold into one group node that expands on click.
// Query nodes (a recorded search whose hits a re-run changed) are drawn as their own kind:
// not openable, never grouped, placed beside the inputs.
// Nothing that a change touched (a changed input, a stale or kept artifact) is ever grouped,
// and the impact panel can draw only what the change touched (`onlyTouched`).

import dagre from "@dagrejs/dagre"
import type { Graph, GraphEdge, GraphNode } from "@/api"

export type Tone = "changed" | "stale" | "kept"

/** What the impact panel marks on the graph, by slot (`kind[/key]`) or record id, without versions. */
export interface Highlight { changed: Set<string>; stale: Set<string>; kept: Set<string> }

export interface ModelNode {
  id: string
  type: "record" | "artifact" | "query" | "group"
  label: string
  /** The second line: the kind and version, the folder, or how many a group holds. */
  sub: string
  freshness?: string
  changed: boolean
  tone?: Tone
  /** Versions folded into this node, oldest first. */
  versions: number[]
  /** A group's member node ids. */
  members?: string[]
  /** The node as the read sent it (for opening it in the panel). */
  source?: GraphNode
}

export type EdgeType = "cite" | "read" | "primary_input" | "revision_of" | "supersedes"
export interface ModelEdge { id: string; from: string; to: string; type: EdgeType; weak: boolean; hot: boolean }
export interface GraphModel { nodes: ModelNode[]; edges: ModelEdge[]; hidden: number }

export interface ModelOptions {
  /** Show every version as its own node (default: fold older versions into the latest). */
  allVersions?: boolean
  /** Group ids the person expanded. */
  expanded?: ReadonlySet<string>
  /** Fold untouched siblings once the graph has more nodes than this (default 60). */
  groupAbove?: number
  /** Draw only what the highlight marks (changed, stale, kept). */
  onlyTouched?: boolean
  highlight?: Highlight
}

/** `kind/key@v2` → `kind/key`; `input/a.csv@v2` → `input/a.csv`. */
export const slotOf = (id: string) => id.replace(/@v?\d+$/, "")
const versionOf = (n: GraphNode) => n.version ?? (Number(/@v?(\d+)$/.exec(n.id)?.[1]) || 1)

// When two edges join the same pair after folding, the strongest type stays.
const rank: Record<string, number> = { cite: 5, primary_input: 4, read: 3, supersedes: 2, revision_of: 1 }
const edgeType = (t: string): EdgeType => (t in rank ? (t as EdgeType) : "read")

export function toneOf(id: string, h?: Highlight): Tone | undefined {
  if (!h) return undefined
  const slot = slotOf(id)
  if (h.changed.has(slot) || h.changed.has(id)) return "changed"
  if (h.stale.has(slot) || h.stale.has(id)) return "stale"
  if (h.kept.has(slot) || h.kept.has(id)) return "kept"
  return undefined
}

/** A query node's text: `query:<text>@v1` → `<text>`. */
export const queryText = (n: Pick<GraphNode, "id" | "query">) => n.query ?? slotOf(n.id).replace(/^query:/, "")

// The arguments a person tells two searches apart by come first.
const telling = ["terms", "query", "q", "text", "kinds", "kind"]
/**
 * A recorded query for a node card: the name it calls, then its arguments compactly, the
 * telling ones first. `patent.search_inputs?{"limit":1,"terms":["sensor"]}` →
 * `{ name: "patent.search_inputs", args: "terms: sensor · limit: 1" }`.
 */
export function queryParts(text: string): { name: string; args: string } {
  const i = text.indexOf("?")
  if (i < 0) return { name: text, args: "" }
  const name = text.slice(0, i), raw = text.slice(i + 1)
  let parsed: unknown
  try { parsed = JSON.parse(raw) } catch { return { name, args: raw } }
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return { name, args: raw }
  const rank = (k: string) => (telling.includes(k) ? telling.indexOf(k) : telling.length)
  const args = Object.entries(parsed as Record<string, unknown>)
    .sort(([a], [b]) => rank(a) - rank(b))
    .map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(", ") : typeof v === "object" && v !== null ? JSON.stringify(v) : String(v)}`)
    .join(" · ")
  return { name, args }
}

function asNode(n: GraphNode, h?: Highlight): ModelNode {
  const record = n.type === "record"
  const query = n.type === "query"
  const v = versionOf(n)
  const q = query ? queryParts(queryText(n)) : undefined
  const label = record ? (n.label ?? n.record ?? slotOf(n.id)).replace(/^input\//, "") : q ? (q.args || q.name) : n.label ?? slotOf(n.id)
  const sub = record ? `input · v${v}` : q ? `${q.args ? `${q.name} · ` : ""}v${v}` : `${slotOf(n.id)} · v${v}`
  return {
    id: n.id, type: record ? "record" : query ? "query" : "artifact", label, sub, freshness: n.freshness ?? undefined,
    changed: !!n.changed, tone: toneOf(n.id, h) ?? (n.changed ? "changed" : undefined), versions: [v], source: n,
  }
}

/** The /graph read → the nodes and edges to draw, folded per `opts`. */
export function buildGraphModel(graph: Graph, opts: ModelOptions = {}): GraphModel {
  const h = opts.highlight
  const alias = new Map<string, string>() // any node id → the node it is drawn as
  let nodes: ModelNode[] = []

  if (opts.allVersions) {
    nodes = graph.nodes.map((n) => asNode(n, h))
    for (const n of nodes) alias.set(n.id, n.id)
  } else {
    // Fold each slot's versions into its latest node (the one marked latest, else the highest).
    const bySlot = new Map<string, GraphNode[]>()
    for (const n of graph.nodes) {
      const s = slotOf(n.id)
      bySlot.set(s, [...(bySlot.get(s) ?? []), n])
    }
    for (const group of bySlot.values()) {
      const sorted = [...group].sort((a, b) => versionOf(a) - versionOf(b))
      const head = sorted.find((n) => n.latest) ?? sorted.at(-1)!
      const node = asNode(head, h)
      node.versions = sorted.map(versionOf)
      if (sorted.length > 1) node.sub = `${node.sub.replace(/ · v\d+$/, "")} · v${node.versions.join(", v")}`
      node.changed = sorted.some((n) => n.changed)
      if (!node.tone && node.changed) node.tone = "changed"
      nodes.push(node)
      for (const n of sorted) alias.set(n.id, head.id)
    }
  }

  let hidden = 0
  if (opts.onlyTouched && h) {
    const before = nodes.length
    nodes = nodes.filter((n) => n.tone)
    hidden += before - nodes.length
  }

  // Group untouched, current siblings once the graph is large.
  if (nodes.length > (opts.groupAbove ?? 60)) {
    const families = new Map<string, ModelNode[]>()
    for (const n of nodes) {
      if (n.tone || n.changed || (n.freshness && !n.freshness.startsWith("current"))) continue
      const fam = familyOf(n)
      if (fam) families.set(fam, [...(families.get(fam) ?? []), n])
    }
    for (const [fam, members] of families) {
      const id = `group:${fam}`
      if (members.length < 3 || opts.expanded?.has(id)) continue
      const ids = new Set(members.map((m) => m.id))
      const fresh = new Set(members.map((m) => m.freshness ?? ""))
      nodes = nodes.filter((n) => !ids.has(n.id))
      nodes.push({
        id, type: "group", label: fam.replace(/^input:/, "").replace(/\/$/, ""),
        sub: `${members.length} ${members[0].type === "record" ? "inputs" : "artifacts"} · open to expand`,
        freshness: fresh.size === 1 ? members[0].freshness : undefined, changed: false, versions: [], members: [...ids],
      })
      for (const [from, to] of alias) if (ids.has(to)) alias.set(from, id)
      hidden += members.length - 1
    }
  }

  const shown = new Set(nodes.map((n) => n.id))
  const edges = new Map<string, ModelEdge>()
  const byId = new Map(nodes.map((n) => [n.id, n]))
  // Without a highlight (the graph page), stale means the read's own freshness.
  const staleish = (n?: ModelNode) => !!n && (n.tone === "stale" || (!h && (n.freshness === "invalidated" || n.freshness === "dirty")))
  for (const e of graph.edges as GraphEdge[]) {
    const from = alias.get(e.from) ?? e.from, to = alias.get(e.to) ?? e.to
    if (from === to || !shown.has(from) || !shown.has(to)) continue
    const type = edgeType(e.type)
    const key = `${from}→${to}`
    const prev = edges.get(key)
    const weak = e.detail?.strength === "weak"
    // A change travels along this edge: from a changed input or a stale artifact into a stale one.
    const a = byId.get(from), b = byId.get(to)
    const hot = (a?.tone === "changed" || staleish(a)) && staleish(b)
    if (!prev || rank[type] > rank[prev.type]) edges.set(key, { id: key, from, to, type, weak: prev ? prev.weak && weak : weak, hot })
  }
  return { nodes, edges: [...edges.values()], hidden }
}

/** Siblings that may fold together: artifacts of one kind, inputs in one folder. */
function familyOf(n: ModelNode): string | undefined {
  if (n.type === "artifact") {
    const s = n.source
    return s?.key ? `${s.kind ?? slotOf(n.id).split("/")[0]}` : undefined
  }
  if (n.type === "record") {
    const i = n.label.lastIndexOf("/")
    return i > 0 ? `input:${n.label.slice(0, i + 1)}` : undefined
  }
  return undefined
}

export const NODE_W = 216
export const NODE_H = 56

export interface Placed { id: string; x: number; y: number }

/** A layered left-to-right layout: inputs on the left, what is built from them to the right. */
export function layoutModel(model: GraphModel): Map<string, Placed> {
  const g = new dagre.graphlib.Graph()
  g.setGraph({ rankdir: "LR", nodesep: 14, ranksep: 64, marginx: 16, marginy: 16 })
  g.setDefaultEdgeLabel(() => ({}))
  for (const n of model.nodes) g.setNode(n.id, { width: NODE_W, height: NODE_H })
  for (const e of model.edges) g.setEdge(e.from, e.to)
  // Every input in the first column: a hidden root pulls them all to one rank, heavily
  // weighted, so a record read only deep in the graph does not drift right.
  const root = "\u0000root"
  g.setNode(root, { width: 1, height: 1 })
  // Anything else that reads nothing drawn here starts beside them, not further left.
  const read = new Set(model.edges.map((e) => e.to))
  for (const n of model.nodes) {
    const input = n.type === "record" || n.type === "query" || n.id.startsWith("group:input:")
    if (input || !read.has(n.id)) g.setEdge(root, n.id, { weight: input ? 1000 : 1, minlen: 1 })
  }
  dagre.layout(g)
  const out = new Map<string, Placed>()
  g.removeNode(root)
  for (const n of model.nodes) {
    const p = g.node(n.id)
    out.set(n.id, { id: n.id, x: p.x - NODE_W / 2, y: p.y - NODE_H / 2 })
  }
  return out
}

/** Below this zoom the node text stops being readable. */
export const READABLE = 0.7

/** Room kept clear between the graph and each edge of what is visible. */
export const FIT_PAD = 24
/** Width kept clear on the right for the zoom controls that sit over the canvas. */
export const CONTROLS_W = 48

/** Pixels on each side of the canvas the graph must stay clear of. */
export interface Inset { top: number; right: number; bottom: number; left: number }

/**
 * The visible area's inset: padding on every side, the zoom controls on the right, plus
 * whatever covers the canvas (a peek panel overlaying its right side).
 */
export function visibleInset(cover: Partial<Inset> = {}): Inset {
  return {
    top: FIT_PAD + (cover.top ?? 0),
    right: FIT_PAD + CONTROLS_W + (cover.right ?? 0),
    bottom: FIT_PAD + (cover.bottom ?? 0),
    left: FIT_PAD + (cover.left ?? 0),
  }
}

/** The same inset as React Flow's fitView padding (the zoom controls' fit button). */
export function fitPadding(inset: Inset) {
  return { top: `${inset.top}px`, right: `${inset.right}px`, bottom: `${inset.bottom}px`, left: `${inset.left}px` } as const
}

/**
 * The opening viewport, from the layout (not the measured DOM) and the canvas size: the whole
 * graph when it fits at a readable zoom, else a readable zoom that starts at the inputs (top
 * left). Either way it lands inside the inset, never under a panel or a canvas control.
 */
export function openingViewport(placed: Iterable<{ x: number; y: number }>, w: number, h: number, inset: Inset = visibleInset()) {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity
  for (const p of placed) { x0 = Math.min(x0, p.x); y0 = Math.min(y0, p.y); x1 = Math.max(x1, p.x + NODE_W); y1 = Math.max(y1, p.y + NODE_H) }
  const vw = w - inset.left - inset.right, vh = h - inset.top - inset.bottom
  if (!Number.isFinite(x0) || vw <= 0 || vh <= 0) return { x: inset.left, y: inset.top, zoom: 1 }
  const zoom = Math.max(Math.min(vw / (x1 - x0), vh / (y1 - y0), 1), READABLE)
  const gw = (x1 - x0) * zoom, gh = (y1 - y0) * zoom
  // Centred on an axis where it fits, else pinned to the visible area's start on that axis.
  const x = inset.left + (gw <= vw ? (vw - gw) / 2 : 0) - x0 * zoom
  const y = inset.top + (gh <= vh ? (vh - gh) / 2 : 0) - y0 * zoom
  return { x, y, zoom }
}

/** The freshness vocabulary the legend and the node chips share (the runtime's terms). */
export const FRESHNESS: { key: string; label: string; tone: "ok" | "wait" | "bad" | "run" }[] = [
  { key: "current", label: "current", tone: "ok" },
  { key: "current_by_cutoff", label: "current (cutoff)", tone: "ok" },
  { key: "invalidated", label: "stale", tone: "bad" },
  { key: "dirty", label: "stale upstream", tone: "wait" },
  { key: "rebuilding", label: "rebuilding", tone: "run" },
  { key: "pending_revision", label: "review open", tone: "wait" },
]
export const freshnessMeta = (f?: string) => FRESHNESS.find((x) => x.key === f)
