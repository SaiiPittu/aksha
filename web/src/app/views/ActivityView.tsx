// Panel kind "activity": one run's milestone checklist and step timeline. Everything shown is
// folded from the session stream (features/session/activity.ts); the client clock only
// stretches the open step's bar and the running durations. All text renders as text nodes:
// Task names and tool lines come from events and never become markup.

import { Fragment, useContext, useEffect, useMemo, useRef, useState } from "react"
import { Activity, ChevronRight } from "lucide-react"
import { cn } from "@/lib/utils"
import { Spinner } from "@/components/ui/spinner"
import { StatusChip } from "@/app/shell/Status"
import { Glyph, fmtMs } from "@/app/chat/bits"
import { fmtSpan, useNow } from "@/app/chat/LiveActivity"
import { runCounts } from "@/app/chat/RunCounts"
import { SessionView } from "@/features/session/pulse"
import { axis, lanes as lanesOf, milestones, progress, stepSpan, totals, type Lane, type Milestone } from "@/features/session/activity"
import { lineText } from "@/features/session/toolLines"
import type { ActivityStep, MilestoneState, Run, RunTimeline, Status, ViewRef } from "@/features/session/types"
import { clearFocus, onFocusAsk, peekFocus } from "./activityFocus"

/** Steps an open lane lists before "Show all": a long Task stays one screen. */
export const LANE_ROWS = 40
/** Task lanes the timeline lists before "Show earlier Tasks" (the open lane always shows). */
export const LANES_SHOWN = 8
/** Children a checklist row lists before "Show more". */
export const CHILD_ROWS = 24

const stateStatus: Record<MilestoneState, Status> = { pending: "idle", active: "run", done: "ok", blocked: "bad", stopped: "idle" }

const isLive = (r?: Run) => !!r && (r.status === "run" || r.status === "wait") && !r.endedAt

/** "38 s", "1m 41s", or "312 ms" under a second. */
const dur = (ms: number) => (ms < 1000 ? fmtMs(Math.round(ms)) : fmtSpan(ms))

const clockAt = (t: number) => new Date(t).toLocaleTimeString([], { hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit" })

function useRunActivity(view: ViewRef): { run?: Run; timeline?: RunTimeline; known: boolean } {
  const s = useContext(SessionView)
  const id = view.activity?.run
  if (!s || !id) return { known: false }
  return { run: s.runs.find((r) => r.id === id), timeline: s.activity?.[id], known: true }
}

/** The panel's title row for an activity view: "Run activity R-0002 ● Running · 4m 12s · 31 turns". */
export function ActivityTitle({ view }: { view: ViewRef }) {
  const { run } = useRunActivity(view)
  const now = useNow(isLive(run))
  const counts = run ? runCounts(run, now).filter((c) => !c.endsWith(" tok")) : []
  return (
    <div className="flex min-w-0 flex-1 items-center gap-2">
      <h2 className="truncate text-[13.5px] font-semibold">Run activity</h2>
      <span className="shrink-0 rounded-md bg-muted px-1.5 py-px font-mono text-[11.5px] text-muted-foreground">{view.activity?.run}</span>
      {run && <StatusChip status={run.status}>{run.label}</StatusChip>}
      {counts.length > 0 && <span className="ml-auto shrink-0 truncate font-mono text-[11.5px] text-muted-foreground tabular-nums">{[...counts].reverse().join(" · ")}</span>}
    </div>
  )
}

export function ActivityView({ view }: { view: ViewRef }) {
  const { run, timeline, known } = useRunActivity(view)
  const live = isLive(run)
  const now = useNow(live)
  const ms = useMemo(() => milestones(timeline), [timeline])
  const ls = useMemo(() => lanesOf(timeline), [timeline])
  const runId = view.activity?.run ?? ""

  // The Task whose lane is open in the timeline: what the person picked, else where the run is.
  const [picked, setPicked] = useState<string | undefined>(() => peekFocus(runId))
  const body = useRef<HTMLDivElement>(null)
  useEffect(() => {
    clearFocus(runId)
    return onFocusAsk(() => {
      const t = peekFocus(runId)
      clearFocus(runId)
      if (t) setPicked(t)
    })
  }, [runId])
  const focus = picked ?? timeline?.current ?? ls.at(-1)?.instance
  useEffect(() => {
    if (!picked) return
    const el = body.current?.querySelector(`[data-lane="${CSS.escape(picked)}"]`)
    el?.scrollIntoView?.({ block: "nearest" })
  }, [picked])

  if (!known || !timeline || (!timeline.tasks.length && !timeline.steps.length)) {
    return (
      <div className="grid h-full place-items-center px-6 text-center text-[13px] text-muted-foreground">
        <div>
          <Activity className="mx-auto mb-2 size-5" />
          {known ? `Nothing recorded for ${runId} yet: its Tasks and steps appear here as the run works.` : `Open ${runId}'s chat to see its activity.`}
        </div>
      </div>
    )
  }
  return (
    <div ref={body} data-activity-view={runId} className="h-full overflow-y-auto px-4 py-3">
      <Milestones ms={ms} timeline={timeline} run={run} now={now} live={live} focus={focus} onPick={setPicked} />
      <Timeline timeline={timeline} lanes={ls} ms={ms} now={now} live={live} focus={focus} onPick={setPicked} />
    </div>
  )
}

// ---- the checklist ------------------------------------------------------------

function Section({ title, right, children, label }: { title: string; right?: string; children: React.ReactNode; label: string }) {
  return (
    <section aria-label={label} className="mb-4">
      <div className="mb-2 flex items-center gap-2 text-[11.5px] font-medium text-muted-foreground">
        <h3>{title}</h3>
        {right && <span className="ml-auto font-mono text-[11px] tabular-nums">{right}</span>}
      </div>
      {children}
    </section>
  )
}

function Milestones({ ms, timeline, run, now, live, focus, onPick }: {
  ms: Milestone[]; timeline: RunTimeline; run?: Run; now: number; live: boolean; focus?: string; onPick: (t: string) => void
}) {
  const { done, total } = progress(timeline)
  const [open, setOpen] = useState<Record<string, boolean>>({})
  const [more, setMore] = useState<Record<string, boolean>>({})
  const withSteps = useMemo(() => new Set(timeline.steps.map((s) => s.instance)), [timeline.steps])
  const doing = run?.activity ? (run.activity.kind === "model" ? "thinking" : run.activity.text) : undefined

  const row = (m: Milestone): React.ReactNode => {
    const expandable = m.children.length > 0
    const expanded = expandable && (open[m.instance] ?? (m.holdsCurrent || m.state === "active" || m.state === "blocked"))
    const start = m.enteredAt ? Date.parse(m.enteredAt) : NaN
    const end = m.endedAt ? Date.parse(m.endedAt) : m.state === "active" && live ? now : NaN
    const span = Number.isFinite(start) && Number.isFinite(end) ? Math.max(0, end - start) : undefined
    const kids = expanded ? (more[m.instance] ? m.children : m.children.slice(0, CHILD_ROWS)) : []
    const notes = ([
      m.total > 0 && { text: `${m.done} of ${m.total}` },
      m.state === "blocked" ? { text: "blocked", bad: true } : m.state === "stopped" && { text: "ended with the run" },
      m.refused > 0 && { text: `${m.refused} refused`, bad: true },
      m.failed > 0 && { text: `${m.failed} failed`, bad: true },
      m.current && doing && { text: doing },
    ].filter(Boolean) as { text: string; bad?: boolean }[])
    return (
      <Fragment key={m.instance}>
        <li>
          <button
            type="button" data-milestone={m.instance} data-state={m.state} data-current={m.current || undefined}
            aria-expanded={expandable ? expanded : undefined} aria-current={m.current ? "step" : undefined}
            aria-label={`${m.label}: ${stateWord[m.state]}${notes.length ? `, ${notes.map((n) => n.text).join(", ")}` : ""}`}
            onClick={() => {
              if (expandable) setOpen((o) => ({ ...o, [m.instance]: !expanded }))
              if (withSteps.has(m.instance)) onPick(m.instance)
            }}
            style={{ paddingLeft: 6 + m.depth * 22 }}
            className={cn(
              "flex w-full min-w-0 items-center gap-2 rounded-md pr-1.5 text-left outline-none hover:bg-muted/60 focus-visible:ring-2 focus-visible:ring-ring/50",
              m.depth ? "h-6 text-[12.5px]" : "h-[26px] text-[13px]",
              (m.current || (focus === m.instance && withSteps.has(m.instance))) && "bg-status-run-soft hover:bg-status-run-soft",
            )}>
            {m.state === "active" && m.current && live ? <Spinner aria-hidden className="size-3 shrink-0 text-status-run" /> : <Glyph status={stateStatus[m.state]} />}
            <span className={cn("min-w-0 shrink truncate", m.keyed && "font-mono", m.state === "pending" && "text-muted-foreground")}>{m.label}</span>
            {notes.length > 0 && (
              <span className="min-w-0 shrink-[3] truncate text-[12px] text-muted-foreground">
                {notes.map((n, i) => <span key={i} className={cn(n.bad && "text-status-bad")}>{i ? " · " : "· "}{n.text}</span>)}
              </span>
            )}
            {expandable && <ChevronRight aria-hidden className={cn("size-3 shrink-0 text-muted-foreground/70 transition-transform", expanded && "rotate-90")} />}
            {span != null && <span className={cn("ml-auto shrink-0 pl-2 font-mono text-[11.5px] tabular-nums", m.state === "active" && live ? "text-status-run" : "text-muted-foreground")}>{dur(span)}</span>}
          </button>
        </li>
        {kids.map(row)}
        {expanded && m.children.length > CHILD_ROWS && (
          <li>
            <button type="button" onClick={() => setMore((x) => ({ ...x, [m.instance]: !x[m.instance] }))} style={{ paddingLeft: 28 + m.depth * 22 }}
              className="h-6 rounded-md pr-2 text-[12px] text-muted-foreground hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50 outline-none">
              {more[m.instance] ? "Show fewer" : `Show ${m.children.length - CHILD_ROWS} more`}
            </button>
          </li>
        )}
      </Fragment>
    )
  }

  return (
    <Section title="Milestones" label="Milestones" right={`${done} of ${total} ${total === 1 ? "Task" : "Tasks"} done`}>
      <div role="progressbar" aria-label="Tasks done" aria-valuemin={0} aria-valuemax={total} aria-valuenow={done} className="mb-2 h-1 overflow-hidden rounded-full bg-muted">
        <span className={cn("block h-full rounded-full transition-[width] duration-500", done === total ? "bg-status-ok" : "bg-status-run")} style={{ width: `${total ? (done / total) * 100 : 0}%` }} />
      </div>
      <ul className="flex flex-col gap-px">{ms.map(row)}</ul>
    </Section>
  )
}

const stateWord: Record<MilestoneState, string> = { pending: "not started", active: "active", done: "done", blocked: "blocked", stopped: "ended" }

// ---- the timeline -------------------------------------------------------------

type Tone = "model" | "tool" | "refused" | "failed" | "running"
const toneOf = (s: ActivityStep): Tone =>
  s.state === "running" ? "running" : s.state === "refused" ? "refused" : s.state === "error" ? "failed" : s.kind === "model" ? "model" : "tool"
const barTone: Record<Tone, string> = {
  model: "bg-muted-foreground/30", tool: "bg-status-run/75", refused: "bg-status-bad", failed: "bg-status-wait", running: "bg-status-run/40 animate-pulse",
}
const legend: [Tone, string][] = [["model", "model"], ["tool", "tool"], ["refused", "refused"], ["failed", "failed"], ["running", "running"]]

const stepWord = (s: ActivityStep) => (s.state === "running" ? "running" : s.state === "refused" ? "refused" : s.state === "error" ? "failed" : "done")

/** What a step did, as one plain line: the tool's readable line, else its name. */
export function stepText(s: ActivityStep): string {
  return s.line ? [lineText(s.line), s.line.note].filter(Boolean).join(" · ") : s.name
}

function stepDuration(s: ActivityStep, now: number, live: boolean): number | undefined {
  if (s.state === "running") {
    const sp = stepSpan(s, now, live)
    return sp ? sp.end - sp.start : undefined
  }
  return s.durationMs
}

function Timeline({ timeline, lanes, ms, now, live, focus, onPick }: {
  timeline: RunTimeline; lanes: Lane[]; ms: Milestone[]; now: number; live: boolean; focus?: string; onPick: (t: string | undefined) => void
}) {
  const ax = axis(timeline, now, live)
  const { modelMs, toolMs } = totals(timeline)
  const [hover, setHover] = useState<{ id: string; lane: string } | undefined>()
  const [allLanes, setAllLanes] = useState(false)
  const stateOf = useMemo(() => {
    const m = new Map<string, MilestoneState>()
    const walk = (xs: Milestone[]) => xs.forEach((x) => { m.set(x.instance, x.state); walk(x.children) })
    walk(ms)
    return m
  }, [ms])
  const tones = new Set(timeline.steps.map(toneOf))
  if (!ax || !lanes.length) {
    return <Section title="Timeline" label="Timeline"><p className="text-[12.5px] text-muted-foreground">No steps recorded yet.</p></Section>
  }
  const pos = (s: ActivityStep) => {
    const sp = stepSpan(s, now, live)
    if (!sp) return undefined
    const w = ax.end - ax.start
    return { left: ((sp.start - ax.start) / w) * 100, width: ((sp.end - sp.start) / w) * 100 }
  }
  return (
    <Section title="Timeline" label="Timeline" right={`model ${dur(modelMs)} · tools ${dur(toolMs)}`}>
      <div className="mb-1 flex gap-2 pr-1 font-mono text-[10.5px] text-muted-foreground tabular-nums" aria-hidden>
        <span className="w-[44%] shrink-0" />
        <span className="flex min-w-0 flex-1 justify-between"><span>{clockAt(ax.start)}</span><span>{live ? "now" : clockAt(ax.end)}</span></span>
        <span className="w-14 shrink-0" />
      </div>
      <div className="mb-2 flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-muted-foreground" aria-label="Legend">
        {legend.filter(([t]) => t === "model" || t === "tool" || tones.has(t)).map(([t, label]) => (
          <span key={t} className="inline-flex items-center gap-1"><i aria-hidden className={cn("inline-block size-2 rounded-[2px]", barTone[t].replace(" animate-pulse", ""))} />{label}</span>
        ))}
      </div>
      {!allLanes && lanes.length > LANES_SHOWN && (
        <button type="button" onClick={() => setAllLanes(true)}
          className="mb-1 h-6 rounded-md px-1 text-[12px] text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50">
          Show {lanes.length - LANES_SHOWN} earlier {lanes.length - LANES_SHOWN === 1 ? "Task" : "Tasks"}
        </button>
      )}
      <ul className="flex flex-col gap-px">
        {lanes.filter((l, i) => allLanes || i >= lanes.length - LANES_SHOWN || l.instance === focus).map((l) => {
          const open = l.instance === focus
          const state = stateOf.get(l.instance) ?? "active"
          return (
            <li key={l.instance} data-lane={l.instance} data-open={open || undefined}>
              <div className={cn("flex h-[26px] min-w-0 items-center gap-2 rounded-md pr-1", open && "bg-muted/50")}>
                <button type="button" aria-expanded={open} onClick={() => onPick(open ? "" : l.instance)}
                  className="flex h-full w-[44%] min-w-0 shrink-0 items-center gap-1.5 rounded-md pl-1 text-left text-[12.5px] outline-none hover:bg-muted/60 focus-visible:ring-2 focus-visible:ring-ring/50">
                  <ChevronRight aria-hidden className={cn("size-3 shrink-0 text-muted-foreground transition-transform", open && "rotate-90")} />
                  <Glyph status={stateStatus[state]} />
                  <span className="min-w-0 truncate">
                    <span className={cn(open && "font-medium")}>{l.label}</span>
                    <span className="text-muted-foreground"> · {l.steps.length} {l.steps.length === 1 ? "step" : "steps"}</span>
                    {l.refused > 0 && <span className="text-status-bad"> · {l.refused} refused</span>}
                    {l.failed > 0 && <span className="text-status-bad"> · {l.failed} failed</span>}
                  </span>
                </button>
                <div className="relative h-2.5 min-w-0 flex-1" onMouseLeave={() => setHover(undefined)}>
                  <div aria-hidden className="absolute inset-0 rounded-[3px] bg-muted/70">
                  {l.steps.map((s) => {
                    const p = pos(s)
                    if (!p) return null
                    const on = hover?.id === s.id
                    return (
                      <span key={s.id} data-bar={s.id} data-tone={toneOf(s)}
                        onMouseEnter={() => setHover({ id: s.id, lane: l.instance })}
                        style={{ left: `${p.left}%`, width: `max(2px, ${p.width}%)` }}
                        className={cn("absolute inset-y-0 rounded-[2px]", barTone[toneOf(s)], on && "z-10 ring-2 ring-foreground/70")} />
                    )
                  })}
                  </div>
                  {hover?.lane === l.instance && (() => {
                    const s = l.steps.find((x) => x.id === hover.id)
                    const p = s && pos(s)
                    if (!s || !p) return null
                    const d = stepDuration(s, now, live)
                    return (
                      <span role="tooltip" data-bar-tip="" style={{ left: `${Math.min(Math.max(p.left, 0), 40)}%` }}
                        className="pointer-events-none absolute top-4 z-20 max-w-[min(420px,95vw)] rounded-md border bg-popover px-2 py-1 text-[11.5px] whitespace-nowrap text-popover-foreground shadow-md">
                        <span className="block truncate">{stepText(s)}</span>
                        <span className="font-mono text-[10.5px] text-muted-foreground">
                          {s.kind === "model" ? "model" : s.name} · {stepWord(s)}{d != null ? ` · ${dur(d)}` : ""}
                        </span>
                      </span>
                    )
                  })()}
                </div>
                <span className="w-14 shrink-0 text-right font-mono text-[11px] text-muted-foreground tabular-nums">{dur(l.modelMs + l.toolMs)}</span>
              </div>
              {open && <LaneSteps lane={l} now={now} live={live} hover={hover?.id} onHover={(id) => setHover(id ? { id, lane: l.instance } : undefined)} />}
            </li>
          )
        })}
      </ul>
    </Section>
  )
}

function LaneSteps({ lane, now, live, hover, onHover }: { lane: Lane; now: number; live: boolean; hover?: string; onHover: (id?: string) => void }) {
  const [all, setAll] = useState(false)
  const hidden = all ? 0 : Math.max(0, lane.steps.length - LANE_ROWS)
  const shown = hidden ? lane.steps.slice(hidden) : lane.steps
  return (
    <div className="mt-1 mb-2 ml-1" aria-label={`Steps of ${lane.label}`} role="list">
      {hidden > 0 && (
        <button type="button" onClick={() => setAll(true)} className="mb-1 ml-[66px] h-6 rounded-md text-[12px] text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50">
          Show all {lane.steps.length} steps ({hidden} earlier)
        </button>
      )}
      {shown.map((s) => {
        const d = stepDuration(s, now, live)
        const bad = s.state === "refused" || s.state === "error"
        const t = s.startedAt ?? s.endedAt
        const text = stepText(s)
        return (
          <div key={s.id} role="listitem" tabIndex={0} data-step={s.id} data-state={s.state} data-kind={s.kind}
            aria-label={`${text}, ${stepWord(s)}${d != null ? `, ${dur(d)}` : ""}`}
            onMouseEnter={() => onHover(s.id)} onMouseLeave={() => onHover(undefined)} onFocus={() => onHover(s.id)} onBlur={() => onHover(undefined)}
            className={cn("grid grid-cols-[58px_14px_minmax(0,1fr)_56px] items-start gap-2 rounded-md px-1 py-[3px] text-[12.5px] outline-none focus-visible:ring-2 focus-visible:ring-ring/50",
              hover === s.id && "bg-muted/60", s.state === "running" && "bg-status-run-soft")}>
            <span className="pt-px font-mono text-[11px] text-muted-foreground tabular-nums">{t ? clockAt(Date.parse(t)) : ""}</span>
            <span className="grid place-items-center pt-[3px]">
              {s.state === "running" ? <Spinner aria-hidden className="size-3 text-status-run" />
                : s.kind === "model" && !bad ? <span aria-hidden className="text-[11px] leading-none text-muted-foreground">◇</span>
                  : <Glyph status={bad ? "bad" : "ok"} />}
            </span>
            <span className="min-w-0">
              <span className="block truncate">
                {s.line ? <>
                  <span className="font-medium">{s.line.verb}</span>
                  {s.line.target && <> <span className="font-mono text-[12px] text-muted-foreground">{s.line.target}</span></>}
                  {s.line.note && <span className="text-muted-foreground"> · {s.line.note}</span>}
                </> : <span className="font-mono">{s.name}</span>}
                {s.state === "refused" && <span className="text-status-bad"> refused</span>}
                {s.state === "error" && <span className="text-status-bad"> failed</span>}
              </span>
              {bad && (s.code || s.reason) && (
                <span data-step-reason="" className="mt-0.5 block border-l-2 border-status-bad pl-2 text-[12px] leading-[18px]">
                  {s.code && <span className="font-mono">{s.code}</span>}{s.code && s.reason && " · "}{s.reason && (/[.!?]$/.test(s.reason) ? s.reason : `${s.reason}.`)}
                  {s.state === "refused" && <span className="text-muted-foreground"> Nothing was sent.</span>}
                </span>
              )}
            </span>
            <span className={cn("pt-px text-right font-mono text-[11px] tabular-nums", s.state === "running" ? "text-status-run" : "text-muted-foreground")}>{d != null ? dur(d) : ""}</span>
          </div>
        )
      })}
    </div>
  )
}
