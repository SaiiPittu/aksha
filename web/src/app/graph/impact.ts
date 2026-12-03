// The Change impact story, pure: from the /impact read to the ordered sections the panel
// shows (changed inputs, then stale with why, then kept with why, then the plan, then live
// status), the counts strip and what to mark on the graph.

import type { Impact } from "@/api"
import { slotOf, type Highlight } from "./model"

export type SectionKey = "changed" | "stale" | "kept" | "plan" | "status"
export const SECTION_ORDER: SectionKey[] = ["changed", "stale", "kept", "plan", "status"]

type Why = Impact["stale"][number]["why"][number]

/** A record id without its version or scope: `input/a.csv#where:x=1` → `input/a.csv`. */
export const recordPath = (id: string) => slotOf(id.split("#")[0])
/** How a person reads a record id: the path inside the inputs. */
export const recordName = (id: string) => recordPath(id).replace(/^input\//, "")

/** One line saying why an artifact went stale; it always names the changed record. */
export function whyText(w: Why): string {
  const rec = w.record ? recordName(w.record) : "a changed input"
  if (w.via === "cite") return `Cites ${w.span ? `${w.span} in ` : ""}${rec}, which changed`
  if (w.via === "read") return `Read ${rec}, which changed`
  if (w.via === "downstream") return `Built from ${w.through ?? "an upstream version"}, which ${rec} made stale`
  return `${w.via}: ${rec}`
}

const keptLabel: Record<string, string> = {
  no_cite_to_change: "Cites nothing that changed",
  early_cutoff_equal: "Rechecked and came out equal",
  weak_read_noticed: "Only a weak read: noticed, not rebuilt",
  not_downstream: "Not downstream of the change",
}
export const keptText = (why: string) => keptLabel[why] ?? why.replace(/_/g, " ")

const statusLabel: Record<string, string> = {
  rebuilt: "rebuilt", rebuilding: "rebuilding", waiting_review: "waits on your review",
  waiting_approval: "waits on your approval", blocked: "blocked",
}
export const statusText = (s?: string | null) => (s ? statusLabel[s] ?? s.replace(/_/g, " ") : "")
export const statusTone = (s?: string | null): "ok" | "run" | "wait" | "bad" | "idle" =>
  s === "rebuilt" ? "ok" : s === "rebuilding" ? "run" : s === "waiting_review" || s === "waiting_approval" ? "wait" : s === "blocked" ? "bad" : "idle"

// Direct causes first (an artifact that cites or read the change), then what was built from them.
const viaRank = (s: Impact["stale"][number]) => (s.why.some((w) => w.via !== "downstream") ? 0 : 1)
const keptRank: Record<string, number> = { early_cutoff_equal: 0, weak_read_noticed: 1, no_cite_to_change: 2, not_downstream: 3 }

export interface Story {
  changed: Impact["change"]["records"]
  stale: Impact["stale"]
  kept: Impact["kept"]
  plan: Impact["plan"]
  /** What is still moving or waits on someone, in the order a person acts on it. */
  status: { ref: string; status: string }[]
}

export function impactStory(i: Impact): Story {
  const stale = [...i.stale].sort((a, b) => viaRank(a) - viaRank(b))
  const kept = [...i.kept].sort((a, b) => (keptRank[a.why] ?? 9) - (keptRank[b.why] ?? 9))
  const order: Record<string, number> = { waiting_review: 0, waiting_approval: 1, blocked: 2, rebuilding: 3 }
  const status = stale.filter((s) => s.status && s.status !== "rebuilt")
    .map((s) => ({ ref: slotOf(s.ref), status: s.status! }))
    .sort((a, b) => (order[a.status] ?? 9) - (order[b.status] ?? 9))
  return { changed: i.change.records, stale, kept, plan: i.plan, status }
}

/** The stat strip, in the order the CLI demo prints them. */
export function countItems(i: Impact): { key: string; label: string; value: number; tone?: "wait" }[] {
  const c = i.counts
  const out: { key: string; label: string; value: number; tone?: "wait" }[] = [
    { key: "rebuilt", label: "Rebuilt", value: c.rebuilt },
    { key: "kept", label: "Kept", value: c.kept },
  ]
  if (c.if_keyed_on_every_read != null) out.push({ key: "if_keyed", label: "If keyed on every read", value: c.if_keyed_on_every_read })
  out.push({ key: "reviews", label: "Reviews open", value: c.reviews_open, tone: c.reviews_open ? "wait" : undefined })
  out.push({ key: "approvals", label: "Approvals waiting", value: c.approvals_waiting, tone: c.approvals_waiting ? "wait" : undefined })
  return out
}

/** What the graph marks: changed records, stale and kept artifact slots. */
export function highlightOf(i: Impact): Highlight {
  return {
    changed: new Set(i.change.records.map((r) => recordPath(r.id))),
    stale: new Set(i.stale.map((s) => slotOf(s.ref))),
    kept: new Set(i.kept.map((k) => slotOf(k.ref))),
  }
}
