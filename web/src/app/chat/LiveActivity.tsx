import { useEffect, useState } from "react"
import { Spinner } from "@/components/ui/spinner"
import { Shimmer } from "@/components/ai-elements/shimmer"
import { fmtCount } from "@/features/session/reducer"
import type { NowLine, Run } from "@/features/session/types"

/**
 * The client clock, ticking each second while `live`. For display only: every time shown is
 * counted from a recorded time, and nothing the clock says is recorded.
 */
export function useNow(live: boolean): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!live) return
    const tick = () => setNow(Date.now())
    tick()
    const t = setInterval(tick, 1000)
    return () => clearInterval(t)
  }, [live])
  return now
}

/** "14 s", "1m 41s": a duration to the second. */
export function fmtSpan(ms: number): string {
  const s = Math.max(0, Math.floor(ms / 1000))
  return s < 60 ? `${s} s` : `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, "0")}s`
}

/** Milliseconds from a recorded ISO time to `to`, or undefined when the time does not parse. */
export function since(iso: string | undefined, to: number): number | undefined {
  const t = iso ? Date.parse(iso) : NaN
  return Number.isFinite(t) ? Math.max(0, to - t) : undefined
}

/** "turn 5 of this Task · 16.4k chars of context". */
export function nowDetail(n: NowLine): string {
  return [n.turn != null ? `turn ${n.turn} of this Task` : undefined, n.contextChars != null ? `${fmtCount(n.contextChars)} chars of context` : undefined]
    .filter(Boolean).join(" · ")
}

/** The open model step: "Thinking · turn 5 of this Task · 16.4k chars of context · 14 s". */
export function NowRow({ now }: { now: NowLine }) {
  const clock = useNow(true)
  const elapsed = since(now.since, clock)
  const detail = nowDetail(now)
  return (
    <div data-now-line="" title={[now.alias && `model ${now.alias}`, now.adapter].filter(Boolean).join(" · ") || undefined}
      className="flex h-7 items-center gap-2 rounded-md bg-status-run-soft pr-[84px] pl-1.5 text-[13px]">
      <Spinner aria-label="Model step open" className="size-3.5 shrink-0 text-status-run" />
      <Shimmer as="span" duration={2.2} className="shrink-0 font-medium">Thinking</Shimmer>
      {detail && <span className="min-w-0 truncate text-muted-foreground">· {detail}</span>}
      {elapsed != null && <span className="ml-auto shrink-0 pl-2 font-mono text-[11.5px] text-status-run tabular-nums">{fmtSpan(elapsed)}</span>}
    </div>
  )
}

/** What the open run does now (a run waiting on a person may still work), for the chat header: "Evidence noctra · thinking 14 s", "Reading noctra.example/product…". */
export function RunActivityLine({ run }: { run: Run }) {
  const a = run.status === "run" || run.status === "wait" ? run.activity : undefined
  const clock = useNow(a?.kind === "model")
  if (!a) return null
  const elapsed = since(a.since, clock)
  const text = a.kind === "model" ? `${a.task} · thinking${elapsed != null ? ` ${fmtSpan(elapsed)}` : ""}` : `${a.text}…`
  return (
    <span data-run-activity="" className="hidden max-w-[44ch] shrink-0 truncate text-[12.5px] text-muted-foreground md:inline">{text}</span>
  )
}
