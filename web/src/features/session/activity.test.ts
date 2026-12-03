// The run activity panel's model: the milestone checklist and the step timeline, both pure
// folds of the recorded stream (the session reducer keeps them beside the thread).
import { describe, expect, it } from "vitest"
import { foldMessages, initialStore, type SessionStore } from "./reducer"
import { axis, lanes, milestoneLabel, milestones, parentOf, progress, stepSpan, taskPops, totals, type Milestone } from "./activity"
import type { ActivityStep, StepGroupPart, WireEvent } from "./index"
import type { StreamMessage } from "./wire"
import { stream } from "./__fixtures__/load"

const live = stream("conversation.live.jsonl")
const isEvent = (m: StreamMessage): m is WireEvent => m.kind === "event"
const upTo = (seq: number, from?: SessionStore) => foldMessages(from ?? initialStore("S-ui-0001"), live.filter((m) => !isEvent(m) || m.seq <= seq))
const tl = (s: SessionStore) => s.state.activity?.["R-0001"]
/** The checklist flattened: "label:state" per row, indented by depth. */
const rows = (ms: Milestone[]): string[] => ms.flatMap((m) => [`${"  ".repeat(m.depth)}${m.label}:${m.state}`, ...rows(m.children)])
const find = (ms: Milestone[], instance: string): Milestone | undefined => {
  for (const m of ms) {
    if (m.instance === instance) return m
    const c = find(m.children, instance)
    if (c) return c
  }
}
const ev = (seq: number, type: string, payload: Record<string, unknown>, extra: Partial<WireEvent> = {}): WireEvent =>
  ({ kind: "event", seq, type, run: "R-0001", instance: "scope", step: null, session: null, at: "2026-11-27T18:11:05.749Z", payload, ...extra })

describe("the milestone checklist", () => {
  it("lists every Task of the recorded run as a tree, fan-out instances under their Task, with counts", () => {
    const ms = milestones(tl(upTo(Infinity)))
    expect(rows(ms)).toEqual([
      "Scope:done",
      "Candidate:done",
      "  C1 · extract:done", "  C2 · extract:done", "  C3 · extract:done", "  C4 · extract:done",
      "  C1 · deep:done", "    prior art:done", "    compare:done", "    recommend:done",
      "  C2 · deep:done", "    prior art:done", "    compare:done", "    recommend:done",
      "  C3 · deep:done", "    prior art:done", "    compare:done", "    recommend:done",
      "  C4 · deep:done", "    prior art:done", "    compare:done", "    recommend:done",
      "Table:done", "Select:done", "Prepare C1:done", "Packet C1:done", "Send C1:done",
    ])
    const cand = find(ms, "candidate")!
    expect([cand.done, cand.total]).toEqual([8, 8])
    expect(progress(tl(upTo(Infinity)))).toEqual({ done: 27, total: 27 })
  })

  it("shows the Tasks a parent waits on as not started, before the run enters them", () => {
    const ms = milestones(tl(upTo(98)))
    expect(rows(ms)).toEqual([
      "Scope:done",
      "Candidate:active",
      "  C1 · extract:active", "  C2 · extract:pending", "  C3 · extract:pending", "  C4 · extract:pending", "  C1 · deep:pending",
    ])
    const cand = find(ms, "candidate")!
    expect([cand.done, cand.total, cand.holdsCurrent, cand.current]).toEqual([0, 5, false, false])
    expect(progress(tl(upTo(98)))).toEqual({ done: 1, total: 7 })
  })

  it("marks the Task the run is in now, the one the thread's group shows active", () => {
    const s = upTo(99) // candidate[C1]/extract's first model step opened
    const ms = milestones(tl(s))
    expect(find(ms, "candidate[C1]/extract")).toMatchObject({ current: true, state: "active" })
    expect(find(ms, "candidate")).toMatchObject({ current: false, holdsCurrent: true })
    const active = s.state.messages.flatMap((m) => m.parts).filter((p): p is StepGroupPart => p.type === "step-group" && !!p.active)
    expect(active.map((g) => g.instance)).toEqual(["candidate[C1]/extract"])
  })

  it("says blocked when a stop.decided pops a Task with fail, as the thread does", () => {
    const s = foldMessages(upTo(78), [ev(78.5, "stop.decided", { pops: [["scope", "fail"]] })])
    expect(find(milestones(tl(s)), "scope")).toMatchObject({ state: "blocked", endedAt: "2026-11-27T18:11:05.749Z" })
    // The older single pop for the envelope's instance reads the same.
    expect(find(milestones(tl(foldMessages(upTo(78), [ev(78.5, "stop.decided", { pop: "fail" })]))), "scope")?.state).toBe("blocked")
    expect(taskPops("scope", { pops: [["a", "done"], ["b", "nope"], [3, "done"]], pop: "done" })).toEqual([["a", "done"], ["scope", "done"]])
  })

  it("closes the last Task with the scheduler's final pop after run.ended (it carries its run)", () => {
    expect(find(milestones(tl(upTo(895))), "send[C1]")?.state).toBe("done") // the run completed
    expect(find(milestones(tl(upTo(896))), "send[C1]")?.endedAt).toBe(live.filter(isEvent).find((e) => e.seq === 896)!.at)
  })

  it("ends a Task no pop closed with the run: stopped when the run did not complete", () => {
    const s = foldMessages(upTo(78), [ev(78.5, "run.ended", { outcome: "stopped" }, { instance: null })])
    expect(find(milestones(tl(s)), "scope")?.state).toBe("stopped")
    expect(tl(s)?.current).toBeUndefined()
  })

  it("names fan-out rows by their key, relative to their Task, and finds parents through keys", () => {
    const known = new Set(["evidence", "candidate", "candidate[C1]/deep"])
    expect(parentOf("evidence[c02-noctra]", known)).toBe("evidence")
    expect(parentOf("candidate[C1]/extract", known)).toBe("candidate")
    expect(parentOf("candidate[C1]/deep/prior_art", known)).toBe("candidate[C1]/deep")
    expect(parentOf("scope", known)).toBeUndefined()
    expect(milestoneLabel("evidence[c02-noctra]", "evidence")).toBe("c02-noctra")
    expect(milestoneLabel("candidate[C1]/deep/prior_art")).toBe("Candidate C1 · deep · prior art")
  })
})

describe("live ticking as pops arrive", () => {
  it("ticks each Task off at the stop.decided that pops it, one event at a time", () => {
    const pops = live.filter(isEvent).filter((e) => e.type === "stop.decided" && e.run)
      .map((e) => [e.seq, taskPops(e.instance, e.payload as Record<string, unknown>).map(([inst]) => inst)] as const)
      .filter(([, insts]) => insts.length > 0)
    expect(pops.length).toBeGreaterThan(20)
    let s = upTo(pops[0][0] - 1)
    for (const [seq, insts] of pops) {
      for (const inst of insts) expect(find(milestones(tl(s)), inst)?.state, `${inst} before ${seq}`).not.toBe("done")
      s = upTo(seq, s)
      for (const inst of insts) expect(find(milestones(tl(s)), inst)?.state, `${inst} at ${seq}`).toBe("done")
    }
  })

  it("moves the fan-out count and the progress with each pop", () => {
    const at = (seq: number) => find(milestones(tl(upTo(seq))), "candidate")!
    expect([at(167).done, at(168).done]).toEqual([0, 1]) // C1 extract popped at 168
    expect([at(342).done, at(343).done]).toEqual([2, 3])
    expect(progress(tl(upTo(167))).done + 1).toBe(progress(tl(upTo(168))).done)
  })
})

describe("the step timeline", () => {
  const recorded = live.filter(isEvent).filter((e) => (e.type === "step.started" || e.type === "step.completed") && e.run && e.step)

  it("has every recorded step once, in the order it started, grouped by Task", () => {
    const t = tl(upTo(Infinity))!
    const ids = [...new Set(recorded.map((e) => e.step!))]
    expect(t.steps.map((x) => x.id)).toEqual(ids)
    const ls = lanes(t)
    expect(ls[0].label).toBe("Scope")
    expect(ls.map((l) => l.instance)).toEqual([...new Set(ids.map((id) => t.steps.find((x) => x.id === id)!.instance))])
    expect(ls.reduce((n, l) => n + l.steps.length, 0)).toBe(ids.length)
    // A lane holds only its own Task's steps, oldest first.
    for (const l of ls) {
      expect(l.steps.every((x) => x.instance === l.instance)).toBe(true)
      const starts = l.steps.map((x) => Date.parse(x.startedAt ?? x.endedAt!))
      expect(starts).toEqual([...starts].sort((a, b) => a - b))
    }
  })

  it("takes each bar's start and length from step.started and duration_ms", () => {
    const t = tl(upTo(Infinity))!
    for (const e of recorded.filter((x) => x.type === "step.completed")) {
      const st = t.steps.find((x) => x.id === e.step)!
      const started = recorded.find((x) => x.type === "step.started" && x.step === e.step)
      const p = e.payload as { duration_ms?: number }
      expect(st.startedAt).toBe(started?.at)
      expect(st.durationMs).toBe(p.duration_ms)
      const span = stepSpan(st, 0, false)!
      expect(span.start).toBe(Date.parse(started!.at!))
      expect(span.end - span.start).toBe(p.duration_ms ?? Date.parse(e.at!) - Date.parse(started!.at!))
    }
    expect(t.steps.every((x) => x.state !== "running")).toBe(true)
  })

  it("reads the tool lines and the model's plan the thread shows", () => {
    const t = tl(upTo(Infinity))!
    expect(t.steps[0]).toMatchObject({ id: "R-0001/scope/t01", kind: "model", line: { verb: "Planned 1 call" } })
    expect(t.steps.find((x) => x.name === "read_document")?.line).toEqual({ verb: "Read", target: "disclosures/2026-03-10-trade-show-demo.md" })
    expect(t.steps.find((x) => x.name === "web_search")).toMatchObject({ state: "error", code: "web_off", reason: "no web search is configured" })
    const { modelMs, toolMs } = totals(t)
    expect(modelMs + toolMs).toBe(recorded.reduce((n, e) => n + ((e.payload as { duration_ms?: number }).duration_ms ?? 0), 0))
  })

  it("grows the open step's bar with the client clock, and stops it once the step completes", () => {
    expect(tl(upTo(32))!.steps.at(-1)).toMatchObject({ kind: "model", state: "running", line: { verb: "Thinking" } })
    const s = upTo(34) // list_inputs started, not completed
    const open = tl(s)!.steps.at(-1)!
    expect(open).toMatchObject({ name: "list_inputs", state: "running", line: { verb: "Listing", target: "inputs" } })
    const start = Date.parse(open.startedAt!)
    expect(stepSpan(open, start + 1200, true)).toEqual({ start, end: start + 1200 })
    expect(stepSpan(open, start + 5000, true)).toEqual({ start, end: start + 5000 })
    // The axis runs to now while the run is live.
    expect(axis(tl(s), start + 5000, true)?.end).toBe(start + 5000)
    const completed = live.filter(isEvent).find((e) => e.type === "step.completed" && e.step === open.id)!
    expect(tl(upTo(completed.seq - 1))!.steps.find((x) => x.id === open.id)?.state).toBe("running")
    const done = tl(upTo(completed.seq))!.steps.find((x) => x.id === open.id)!
    expect(done.state).toBe("done")
    expect(stepSpan(done, start + 5000, true)?.end).toBe(start + (done.durationMs ?? 0))
  })

  it("marks a refusal with its code and reason, a gate refusal included (no step.started)", () => {
    const gate = ev(34, "step.completed", {
      outcome: "refused", tool: "list_inputs", code: "not_allowed", layer: 2,
      message: "list_inputs is not in this agent's tool list or this run's ceiling", counted: true, detail: [],
    }, { step: "R-0001/scope/t01/c01", at: "2026-11-27T18:11:05.571000Z" })
    const t = tl(foldMessages(upTo(33), [gate]))!
    const st: ActivityStep = t.steps.at(-1)!
    expect(st).toMatchObject({
      kind: "tool", state: "refused", code: "not_allowed", reason: "list_inputs is not in this agent's tool list or this run's ceiling",
      line: { verb: "List", target: "inputs" }, startedAt: undefined, endedAt: "2026-11-27T18:11:05.571000Z",
    })
    expect(stepSpan(st, 0, true)).toEqual({ start: Date.parse("2026-11-27T18:11:05.571000Z"), end: Date.parse("2026-11-27T18:11:05.571000Z") })
    expect(lanes(t)[0].refused).toBe(1)
    expect(find(milestones(t), "scope")?.refused).toBe(1)
  })
})

describe("the activity fold stays pure", () => {
  it("folding a stream cut and resumed equals one full fold", () => {
    const whole = upTo(Infinity).state.activity
    for (const k of [27, 33, 34, 95, 98, 168, 405, 449, 716, 895]) {
      const head = upTo(k)
      const before = structuredClone(head.state.activity)
      expect(foldMessages(head, live.filter((m) => isEvent(m) && m.seq > k)).state.activity, `tail after ${k}`).toEqual(whole)
      expect(foldMessages(head, live).state.activity, `whole after ${k}`).toEqual(whole)
      // The cut itself is untouched: resuming folds onto copies, never into the earlier state.
      expect(head.state.activity, `head at ${k}`).toEqual(before)
    }
  })

  it("resumes from a recorded cut (the reconnect fixture) to the same checklist and timeline", () => {
    const head = upTo(449)
    const resumed = foldMessages(head, stream("conversation.resume-after-449.jsonl"))
    expect(resumed.state.activity).toEqual(upTo(Infinity).state.activity)
  })
})
