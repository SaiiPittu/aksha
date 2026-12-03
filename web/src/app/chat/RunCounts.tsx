import { Fragment, useEffect, useState } from "react"
import type { Run } from "@/features/session/types"
import { fmtCount, fmtElapsed } from "@/features/session/reducer"

const open = (r: Run) => r.status === "run" || r.status === "wait"

/**
 * The header's run counts, for any run type: model turns (step.completed with kind model),
 * tokens (from their usage) and the time since run.started, up to now while the run is open
 * or to run.ended. A count that is not known yet (no model turn, no usage reported, no start
 * time) is left out rather than shown as a zero.
 */
export function runCounts(r: Run, now: number): string[] {
  const out: string[] = []
  const turns = r.turnCount ?? Number(r.turns)
  if (Number.isFinite(turns) && turns > 0) out.push(`${turns} ${turns === 1 ? "turn" : "turns"}`)
  const tokens = r.tokenCount
  if (tokens != null ? tokens > 0 : !!r.tokens && r.tokens !== "0") out.push(`${tokens != null ? fmtCount(tokens) : r.tokens} tok`)
  const start = r.startedAt ? Date.parse(r.startedAt) : NaN
  const end = r.endedAt ? Date.parse(r.endedAt) : open(r) ? now : NaN
  if (Number.isFinite(start) && Number.isFinite(end)) out.push(fmtElapsed(Math.max(0, end - start)))
  return out
}

/** The counts in the chat header; the elapsed time ticks each second while the run is open. */
export function RunCounts({ run }: { run: Run }) {
  const live = open(run) && !run.endedAt
  const [now, setNow] = useState(() => Date.now())
  // Restart the clock for each run: the previous run's last tick is not this one's "now".
  useEffect(() => {
    if (!live) return
    const tick = () => setNow(Date.now())
    tick()
    const t = setInterval(tick, 1000)
    return () => clearInterval(t)
  }, [live, run.id])
  const parts = runCounts(run, now)
  if (!parts.length) return null
  return (
    <span aria-label="Run counts" className="hidden items-center gap-1.5 font-mono text-[11.5px] text-muted-foreground tabular-nums lg:inline-flex">
      {parts.map((p, i) => <Fragment key={i}>{i > 0 && <span className="text-border">·</span>}<span>{p}</span></Fragment>)}
    </span>
  )
}
