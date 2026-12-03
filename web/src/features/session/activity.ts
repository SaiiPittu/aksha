// The run activity panel's model: a milestone checklist from the run's Task tree and a step
// timeline from its model and tool steps. Both are pure folds of recorded events, kept by the
// session reducer beside the thread (the same fold, so a reload, a reconnect and a live
// session read the same panel). Nothing here adds a recorded fact: a Task's state comes from
// task.entered, completion_check.evaluated (children not yet entered) and the stop.decided
// pops the thread already folds; a step's bar from step.started, step.completed and its
// duration_ms. The client clock only stretches the open step's bar on screen.

import type { ActivityStep, ActivityTask, MilestoneState, RunTimeline, SessionState } from "./types"

// ---- the fold: called by the session reducer ------------------------------------

const empty = (run: string): RunTimeline => ({ run, tasks: [], steps: [] })

/** Replaces the run's timeline with `fn` of it (copy-on-write: the reducer folds on a shallow copy). */
function patch(s: SessionState, run: string, fn: (t: RunTimeline) => RunTimeline) {
  const prev = s.activity?.[run] ?? empty(run)
  const next = fn(prev)
  if (next !== prev) s.activity = { ...s.activity, [run]: next }
}

function patchTask(t: RunTimeline, instance: string, fn: (x: ActivityTask | undefined) => ActivityTask | undefined): RunTimeline {
  const i = t.tasks.findIndex((x) => x.instance === instance)
  const next = fn(i >= 0 ? t.tasks[i] : undefined)
  if (!next || next === t.tasks[i]) return t
  const tasks = [...t.tasks]
  if (i >= 0) tasks[i] = next; else tasks.push(next)
  return { ...t, tasks }
}

/** task.entered: the Task started (or re-entered: it is active again until it pops). */
export function taskEntered(s: SessionState, run: string, instance: string, at: string) {
  patch(s, run, (t) => patchTask(t, instance, (x) => (
    x && x.state === "active" ? x : { instance, state: "active", enteredAt: x?.enteredAt ?? (at || undefined) }
  )))
}

/** completion_check.evaluated, children_pending: the children it waits on, not started yet. */
export function tasksPending(s: SessionState, run: string, instances: string[]) {
  patch(s, run, (t) => instances.reduce((acc, inst) => patchTask(acc, inst, (x) => x ?? { instance: inst, state: "pending" }), t))
}

/** A stop.decided pop the thread folds too: the Task ended, done or blocked ("fail"). */
export function taskPopped(s: SessionState, run: string, instance: string, how: "done" | "fail", at: string) {
  patch(s, run, (t) => patchTask(t, instance, (x) => ({
    instance, enteredAt: x?.enteredAt, state: how === "done" ? "done" : "blocked", endedAt: at || undefined,
  })))
}

/** The run is in this Task now (the thread's active group), or in none. */
export function setCurrent(s: SessionState, run: string, instance: string | undefined) {
  patch(s, run, (t) => (t.current === instance ? t : { ...t, current: instance }))
}

/** run.ended: a Task no pop closed ended with the run, done when the run completed. */
export function runEnded(s: SessionState, run: string, outcome: string, at: string) {
  patch(s, run, (t) => ({
    ...t, current: undefined, endedAt: at || undefined,
    tasks: t.tasks.map((x) => (x.state === "active" ? { ...x, state: outcome === "complete" ? "done" : "stopped", endedAt: at || undefined } : x)),
  }))
}

/** run.started: the axis starts here. */
export function runStarted(s: SessionState, run: string, at: string) {
  patch(s, run, (t) => (t.startedAt ? t : { ...t, startedAt: at || undefined }))
}

/** A step opened or closed: merged into its row by step ID (a row is added the first time). */
export function stepSeen(s: SessionState, run: string, step: ActivityStep) {
  patch(s, run, (t) => {
    let i = -1
    for (let k = t.steps.length - 1; k >= 0; k--) if (t.steps[k].id === step.id) { i = k; break }
    const steps = [...t.steps]
    if (i >= 0) steps[i] = { ...steps[i], ...step, startedAt: steps[i].startedAt ?? step.startedAt }
    else steps.push(step)
    return { ...t, steps }
  })
}

/**
 * The Tasks a stop.decided ends: `"pops": [["scope", "done"]]` (ADR-P16 D3), or the older
 * single `"pop"` for the envelope's instance. The thread's groups fold on the same list.
 */
export function taskPops(instance: string | null | undefined, p: Record<string, unknown>): [string, "done" | "fail"][] {
  const raw: unknown[][] = (Array.isArray(p.pops) ? p.pops : []).map((x) => (Array.isArray(x) ? x : []))
  if (instance && (p.pop === "done" || p.pop === "fail")) raw.push([instance, p.pop])
  return raw.flatMap(([inst, how]) => (typeof inst === "string" && (how === "done" || how === "fail") ? [[inst, how] as [string, "done" | "fail"]] : []))
}

/** The run a run-less stop.decided pops in: the last one with that Task still open. */
export function runOfOpenTask(s: SessionState, instance: string): string | undefined {
  const runs = Object.values(s.activity ?? {})
  for (let i = runs.length - 1; i >= 0; i--) if (runs[i].tasks.some((x) => x.instance === instance && x.state === "active")) return runs[i].run
  return undefined
}

// ---- reading it: the checklist --------------------------------------------------

export interface Milestone {
  instance: string
  /** "Scope", "C1 · extract", "prior art": the Task, relative to the row above it. */
  label: string
  state: MilestoneState
  depth: number
  children: Milestone[]
  /** Done children of all children (fan-out progress, "2 of 5"). */
  done: number
  total: number
  /** Refused steps, and steps that failed, in this Task and the Tasks under it. */
  refused: number
  failed: number
  /** The row names a fan-out key ("c02-noctra", "C1 · extract"). */
  keyed: boolean
  /** The run is in this Task, or in a Task under it. */
  current: boolean
  holdsCurrent: boolean
  enteredAt?: string
  endedAt?: string
}

/** The Task an instance sits under: its path parent, or the fanned-out Task its key belongs to. */
export function parentOf(instance: string, known: ReadonlySet<string>): string | undefined {
  let rest = instance
  for (;;) {
    const keyless = rest.replace(/\[[^\]]*\]$/, "")
    if (keyless !== rest) {
      if (known.has(keyless)) return keyless
      rest = keyless
      continue
    }
    const cut = rest.lastIndexOf("/")
    if (cut < 0) return undefined
    rest = rest.slice(0, cut)
    if (known.has(rest)) return rest
  }
}

const words = (s: string) => s.replace(/_+/g, " ").trim()

/** "candidate[C1]/deep" under "candidate" → "C1 · deep"; a top-level "scope" → "Scope". */
export function milestoneLabel(instance: string, parent?: string): string {
  const rest = parent ? instance.slice(parent.length).replace(/^\//, "") : instance
  const text = rest.split("/").map((p) => words(p.replace(/\[([^\]]+)\]/g, " $1"))).filter(Boolean).join(" · ")
  return parent ? text : text.charAt(0).toUpperCase() + text.slice(1)
}

/** The checklist: every Task the run entered or waits on, as a tree, in the order they became known. */
export function milestones(t: RunTimeline | undefined): Milestone[] {
  if (!t) return []
  const known = new Set(t.tasks.map((x) => x.instance))
  const refusedIn = new Map<string, number>(), failedIn = new Map<string, number>()
  for (const st of t.steps) {
    if (st.state === "refused") refusedIn.set(st.instance, (refusedIn.get(st.instance) ?? 0) + 1)
    if (st.state === "error") failedIn.set(st.instance, (failedIn.get(st.instance) ?? 0) + 1)
  }
  const nodes = new Map<string, Milestone>()
  const parents = new Map<string, string | undefined>()
  for (const x of t.tasks) {
    const parent = parentOf(x.instance, known)
    parents.set(x.instance, parent)
    nodes.set(x.instance, {
      instance: x.instance, label: milestoneLabel(x.instance, parent), state: x.state, keyed: !!parent && x.instance.charAt(parent.length) === "[", depth: 0, children: [], done: 0, total: 0,
      refused: refusedIn.get(x.instance) ?? 0, failed: failedIn.get(x.instance) ?? 0, current: t.current === x.instance, holdsCurrent: t.current === x.instance,
      enteredAt: x.enteredAt, endedAt: x.endedAt,
    })
  }
  const roots: Milestone[] = []
  for (const x of t.tasks) {
    const n = nodes.get(x.instance)!
    const p = parents.get(x.instance)
    if (p && nodes.has(p)) nodes.get(p)!.children.push(n); else roots.push(n)
  }
  const finish = (n: Milestone, depth: number) => {
    n.depth = depth
    for (const c of n.children) {
      finish(c, depth + 1)
      n.refused += c.refused
      n.failed += c.failed
      n.holdsCurrent ||= c.holdsCurrent
    }
    n.total = n.children.length
    n.done = n.children.filter((c) => c.state === "done").length
  }
  roots.forEach((r) => finish(r, 0))
  return roots
}

/** "3 of 9 Tasks done": every Task the checklist knows. */
export function progress(t: RunTimeline | undefined): { done: number; total: number } {
  const tasks = t?.tasks ?? []
  return { done: tasks.filter((x) => x.state === "done").length, total: tasks.length }
}

// ---- reading it: the timeline ---------------------------------------------------

export interface Lane {
  instance: string
  label: string
  steps: ActivityStep[]
  modelMs: number
  toolMs: number
  refused: number
  failed: number
}

/** One lane per Task with steps, in the order its first step came, named in full ("Candidate C1 · extract"). */
export function lanes(t: RunTimeline | undefined): Lane[] {
  if (!t) return []
  const out = new Map<string, Lane>()
  for (const st of t.steps) {
    let l = out.get(st.instance)
    if (!l) {
      l = { instance: st.instance, label: milestoneLabel(st.instance), steps: [], modelMs: 0, toolMs: 0, refused: 0, failed: 0 }
      out.set(st.instance, l)
    }
    l.steps.push(st)
    if (st.kind === "model") l.modelMs += st.durationMs ?? 0; else l.toolMs += st.durationMs ?? 0
    if (st.state === "refused") l.refused += 1
    if (st.state === "error") l.failed += 1
  }
  return [...out.values()]
}

const ms = (iso?: string) => {
  const v = iso ? Date.parse(iso) : NaN
  return Number.isFinite(v) ? v : undefined
}

/** A step's recorded start and end, in epoch ms; an open step ends at `now` (display only). */
export function stepSpan(st: ActivityStep, now: number, live: boolean): { start: number; end: number } | undefined {
  const end0 = ms(st.endedAt)
  const start = ms(st.startedAt) ?? (end0 != null ? end0 - (st.durationMs ?? 0) : undefined)
  if (start == null) return undefined
  if (st.state === "running") return { start, end: live ? Math.max(start, now) : start }
  const end = st.durationMs != null ? start + st.durationMs : end0 ?? start
  return { start, end: Math.max(start, end) }
}

/** The shared axis: the run's start to its end, or to `now` while it runs. */
export function axis(t: RunTimeline | undefined, now: number, live: boolean): { start: number; end: number } | undefined {
  if (!t) return undefined
  let start = ms(t.startedAt) ?? Infinity
  let end = -Infinity
  for (const x of t.tasks) {
    const a = ms(x.enteredAt), b = ms(x.endedAt)
    if (a != null) { start = Math.min(start, a); end = Math.max(end, a) }
    if (b != null) end = Math.max(end, b)
  }
  for (const st of t.steps) {
    const sp = stepSpan(st, now, live)
    if (sp) { start = Math.min(start, sp.start); end = Math.max(end, sp.end) }
  }
  if (live) end = Math.max(end, now)
  const e = ms(t.endedAt)
  if (e != null && !live) end = Math.max(end, e)
  if (!Number.isFinite(start)) return undefined
  if (!Number.isFinite(end) || end <= start) end = start + 1
  return { start, end }
}

/** The model's and the tools' recorded time, over the whole run. */
export function totals(t: RunTimeline | undefined): { modelMs: number; toolMs: number } {
  let modelMs = 0, toolMs = 0
  for (const st of t?.steps ?? []) if (st.kind === "model") modelMs += st.durationMs ?? 0; else toolMs += st.durationMs ?? 0
  return { modelMs, toolMs }
}
