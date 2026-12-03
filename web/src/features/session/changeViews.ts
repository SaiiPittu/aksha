// View refs for the artifact graph and the Change impact panel (contract: change-impact
// 01-shapes). Their ids round-trip through `?view=`, so a reload or a shared link reopens them.

import type { ViewRef } from "./types"
import { artifactView, kindForMedia } from "./reducer"

/** The artifact graph of a session (or a run) as a panel view. */
export function graphView(q: { session?: string; run?: string }): ViewRef {
  const of = q.run ? `run:${q.run}` : `session:${q.session ?? ""}`
  return { id: `graph:${of}`, kind: "graph", title: q.run ? `Graph · ${q.run}` : "Artifact graph", source: "run", graph: { ...q } }
}

/**
 * The Change impact panel for one change: an input change set (`sinceSeq`, the seq of the
 * source.changed event the "Inputs changed" notice carries) or an applied correction
 * (`correction: "K-0001"`). `session` scopes the graph drawn above the story.
 *
 * This is the open-impact action: `openView(impactView({ correction: "K-0001" }))`.
 */
export function impactView(q: { sinceSeq?: number; correction?: string; session?: string }): ViewRef {
  const what = q.correction ? q.correction : `seq-${q.sinceSeq ?? 0}`
  return {
    id: `impact:${what}${q.session ? `:${q.session}` : ""}`, kind: "impact", source: "run",
    title: q.correction ? `Impact · ${q.correction}` : "Change impact", impact: { ...q },
  }
}

/** A run's activity panel: its milestone checklist and step timeline, folded from the session stream. */
export function activityView(run: string): ViewRef {
  return { id: `activity:run:${run}`, kind: "activity", title: `Activity · ${run}`, source: "run", activity: { run } }
}

/** The view a graph, impact or activity view id names, or undefined for any other id. */
export function changeViewFromId(id: string): ViewRef | undefined {
  const a = /^activity:run:(.+)$/.exec(id)
  if (a) return activityView(a[1])
  const g = /^graph:(session|run):(.+)$/.exec(id)
  if (g) return graphView(g[1] === "run" ? { run: g[2] } : { session: g[2] })
  const i = /^impact:(?:seq-(\d+)|(K-[\w-]+?))(?::(.+))?$/.exec(id)
  if (i) return impactView({ sinceSeq: i[1] ? Number(i[1]) : undefined, correction: i[2], session: i[3] })
  return undefined
}

/** What a graph node opens in the panel: an artifact version, or an input record's document. A query node opens nothing. */
export function graphNodeView(n: { id: string; type: string; label?: string | null; version?: number | null; doc_key?: string | null }): ViewRef | undefined {
  if (n.type === "artifact") return n.id.includes("@") ? artifactView(n.id) : undefined
  if (n.type !== "record") return undefined
  const path = (n.label ?? n.id.split("@")[0]).replace(/^input\//, "")
  const version = n.version ?? (Number(n.id.split("@v")[1]) || 1)
  if (!n.doc_key) return undefined
  return {
    id: `input:${path}@v${version}`, kind: kindForMedia(undefined, path), title: path, source: "input",
    version: `v${version}`, versions: Array.from({ length: version }, (_, i) => `v${i + 1}`), docKey: n.doc_key,
  }
}
