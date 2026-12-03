import { cn } from "@/lib/utils"
import { FRESHNESS } from "./model"

const swatch: Record<string, string> = {
  ok: "bg-status-ok-soft border-status-ok/60", wait: "bg-status-wait-soft border-status-wait/70",
  bad: "bg-status-bad-soft border-status-bad/70", run: "bg-status-run-soft border-status-run/70", idle: "bg-card border-border",
}

const IMPACT = [
  { key: "changed", label: "Changed input", tone: "wait" },
  { key: "stale", label: "Stale (reopened)", tone: "bad" },
  { key: "kept", label: "Kept", tone: "ok" },
  { key: "untouched", label: "Not touched", tone: "idle" },
] as const

/** A node kind that is not an artifact or an input: a recorded search, which does not open. */
const KINDS = [{ key: "query", label: "search (not openable)" }] as const

const EDGES = [
  { key: "cite", label: "cites", dash: undefined },
  { key: "read", label: "read", dash: "6 4" },
  { key: "revision", label: "next version", dash: "1 4" },
] as const

/** What the node colours and the edge strokes mean. Text beside every swatch, never colour alone. */
export function Legend({ mode }: { mode: "freshness" | "impact" }) {
  const items = mode === "impact" ? IMPACT : FRESHNESS
  return (
    <div role="list" aria-label="Legend" className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-1 border-t bg-muted/30 px-3 py-1.5 text-[11px] text-muted-foreground">
      {items.map((i) => (
        <span role="listitem" key={i.key} data-legend={i.key} className="inline-flex items-center gap-1.5">
          <span aria-hidden className={cn("size-2.5 rounded-[3px] border", swatch[i.tone])} />{i.label}
        </span>
      ))}
      <span aria-hidden className="h-3 w-px bg-border" />
      {KINDS.map((k) => (
        <span role="listitem" key={k.key} data-legend={k.key} className="inline-flex items-center gap-1.5">
          <span aria-hidden className="h-2.5 w-4 rounded-full border border-dotted border-muted-foreground/70 bg-muted/40" />{k.label}
        </span>
      ))}
      <span aria-hidden className="h-3 w-px bg-border" />
      {EDGES.map((e) => (
        <span role="listitem" key={e.key} data-legend={`edge-${e.key}`} className="inline-flex items-center gap-1.5">
          <svg aria-hidden width="18" height="6" className="text-muted-foreground"><line x1="0" y1="3" x2="18" y2="3" stroke="currentColor" strokeWidth="1.4" strokeDasharray={e.dash} /></svg>{e.label}
        </span>
      ))}
    </div>
  )
}
