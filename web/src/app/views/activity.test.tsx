// The run activity panel in the real chat screen: the milestone checklist and the step
// timeline, rendered from a recorded stream folded to a moment of the run.
import { afterEach, describe, expect, it, vi } from "vitest"
import { act, fireEvent, render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { MemoryRouter } from "react-router"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { TooltipProvider } from "@/components/ui/tooltip"
import { SidebarProvider } from "@/components/ui/sidebar"
import { foldMessages, initialStore, type SessionStore } from "@/features/session/reducer"
import { activityView, changeViewFromId } from "@/features/session/changeViews"
import { findView } from "@/features/session/selectors"
import { stream } from "@/features/session/__fixtures__/load"
import type { PanelState, SessionCommands } from "@/features/session/types"
import type { StreamMessage, WireEvent } from "@/features/session/wire"
import { ChatScreenView } from "@/app/chat/ChatScreenView"
import { CHILD_ROWS, LANE_ROWS, LANES_SHOWN } from "./ActivityView"

const live = stream("conversation.live.jsonl")
const isEvent = (m: StreamMessage): m is WireEvent => m.kind === "event"
const upTo = (seq: number, from?: SessionStore) => foldMessages(from ?? initialStore("S-ui-0001"), live.filter((m) => !isEvent(m) || m.seq <= seq))
const recorded = live.filter(isEvent)
const ev = (seq: number, type: string, payload: Record<string, unknown>, extra: Partial<WireEvent> = {}): WireEvent =>
  ({ kind: "event", seq, type, run: "R-0001", instance: "scope", step: null, session: null, at: "2026-11-27T18:11:05.749Z", payload, ...extra })

const commands = new Proxy({}, { get: () => () => Promise.resolve() }) as SessionCommands
const view = activityView("R-0001")
const opened: PanelState = { mode: "pinned", tabs: [view], active: view.id }

function ui(s: SessionStore, panel: PanelState = opened, onPanelChange: (p: PanelState) => void = () => {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return (
    <QueryClientProvider client={qc}><MemoryRouter><TooltipProvider><SidebarProvider>
      <ChatScreenView session={{ state: s.state, commands }} panel={panel} onPanelChange={onPanelChange} />
    </SidebarProvider></TooltipProvider></MemoryRouter></QueryClientProvider>
  )
}
const screenAt = (s: SessionStore, panel?: PanelState, onChange?: (p: PanelState) => void) => render(ui(s, panel, onChange))

const panelEl = () => screen.getByRole("complementary", { name: "View panel" })
const milestonesEl = () => within(panelEl()).getByRole("region", { name: "Milestones" })
const timelineEl = () => within(panelEl()).getByRole("region", { name: "Timeline" })
const row = (instance: string) => document.querySelector(`[data-milestone="${CSS.escape(instance)}"]`) as HTMLElement | null
const lane = (instance: string) => document.querySelector(`[data-lane="${CSS.escape(instance)}"]`) as HTMLElement
const clockAt = (iso: string, ms: number) => { vi.useFakeTimers({ toFake: ["Date"] }); vi.setSystemTime(Date.parse(iso) + ms) }
afterEach(() => { vi.useRealTimers() })

describe("the milestone checklist", () => {
  it("shows the recorded run's Tasks with counts and states: done, active, not started", () => {
    screenAt(upTo(99))
    const m = milestonesEl()
    expect(m).toHaveTextContent("1 of 7 Tasks done")
    expect(row("scope")).toHaveAttribute("data-state", "done")
    expect(row("candidate")).toHaveAttribute("data-state", "active")
    expect(row("candidate")).toHaveTextContent(/^●Candidate· 0 of 5/)
    expect(row("candidate[C1]/extract")).toHaveAttribute("data-state", "active")
    expect(row("candidate[C1]/extract")).toHaveAttribute("aria-current", "step")
    expect(row("candidate[C1]/extract")).toHaveTextContent("C1 · extract· thinking")
    for (const k of ["C2", "C3", "C4"]) expect(row(`candidate[${k}]/extract`)).toHaveAttribute("data-state", "pending")
    expect(row("candidate[C1]/deep")).toHaveAttribute("data-state", "pending")
    expect(within(m).getByRole("progressbar")).toHaveAttribute("aria-valuenow", "1")
  })

  it("reads all done at the end of the run, with the fan-out folded to its count", () => {
    screenAt(upTo(Infinity))
    expect(milestonesEl()).toHaveTextContent("27 of 27 Tasks done")
    expect(row("candidate")).toHaveAttribute("aria-expanded", "false")
    expect(row("candidate")).toHaveTextContent("Candidate· 8 of 8")
    expect(row("candidate[C1]/extract")).toBeNull()
    fireEvent.click(row("candidate")!)
    expect(row("candidate[C1]/extract")).toHaveAttribute("data-state", "done")
  })

  it("says blocked when a pop failed the Task", () => {
    screenAt(foldMessages(upTo(78), [ev(78.5, "stop.decided", { pops: [["scope", "fail"]] })]))
    expect(row("scope")).toHaveAttribute("data-state", "blocked")
    expect(row("scope")).toHaveTextContent("· blocked")
    expect(row("scope")).toHaveAccessibleName(/^Scope: blocked/)
  })

  it("ticks Tasks off live as the pops arrive", () => {
    let s = upTo(167)
    const { rerender } = screenAt(s)
    expect(row("candidate[C1]/extract")).toHaveAttribute("data-state", "active")
    expect(row("candidate")).toHaveTextContent("· 0 of 5")
    s = upTo(168, s) // stop.decided pops C1 extract done
    rerender(ui(s))
    expect(row("candidate[C1]/extract")).toHaveAttribute("data-state", "done")
    expect(row("candidate")).toHaveTextContent("· 1 of 5")
    expect(milestonesEl()).toHaveTextContent("2 of 7 Tasks done")
    s = upTo(343, s)
    rerender(ui(s))
    expect(row("candidate")).toHaveTextContent("· 3 of 5")
  })
})

describe("the step timeline", () => {
  it("draws one bar per step on a shared axis, in order, with the recorded durations", () => {
    screenAt(upTo(Infinity))
    // A long run lists its latest Tasks' lanes; the earlier ones are one click away.
    expect(timelineEl().querySelectorAll("[data-lane]")).toHaveLength(LANES_SHOWN)
    expect(lane("scope")).toBeNull()
    fireEvent.click(within(timelineEl()).getByRole("button", { name: "Show 14 earlier Tasks" }))
    expect(timelineEl().querySelectorAll("[data-lane]")).toHaveLength(22)
    fireEvent.click(within(timelineEl()).getByRole("button", { name: /^Scope/ }))
    const scope = lane("scope")
    expect(scope).toHaveAttribute("data-open")
    const steps = recorded.filter((e) => e.type === "step.completed" && e.instance === "scope" && e.step)
    const bars = [...scope.querySelectorAll<HTMLElement>("[data-bar]")]
    expect(bars.map((b) => b.dataset.bar)).toEqual(steps.map((e) => e.step))
    const lefts = bars.map((b) => parseFloat(b.style.left))
    expect(lefts).toEqual([...lefts].sort((a, b) => a - b))
    expect(lefts.every((x) => x >= 0 && x <= 100)).toBe(true)
    // Each step row says its recorded duration.
    const rows = [...scope.querySelectorAll<HTMLElement>("[data-step]")]
    expect(rows.map((r) => r.dataset.step)).toEqual(steps.map((e) => e.step))
    rows.forEach((r, i) => {
      const d = (steps[i].payload as { duration_ms: number }).duration_ms
      expect(r.lastElementChild).toHaveTextContent(`${d} ms`)
    })
    expect(rows[0]).toHaveTextContent("Planned 1 call")
    expect(scope.querySelector("[data-step][data-kind=tool]")).toHaveTextContent("Listed inputs")
  })

  it("opens the lane of the Task the run is in, and a checklist row opens its lane", () => {
    screenAt(upTo(99))
    expect(lane("candidate[C1]/extract")).toHaveAttribute("data-open")
    expect(lane("scope")).not.toHaveAttribute("data-open")
    fireEvent.click(row("scope")!)
    expect(lane("scope")).toHaveAttribute("data-open")
    expect(lane("candidate[C1]/extract")).not.toHaveAttribute("data-open")
  })

  it("grows the open step's bar with the client clock", () => {
    const s = upTo(34) // list_inputs running
    const step = "R-0001/scope/t01/c01"
    const started = recorded.find((e) => e.type === "step.started" && e.step === step)!.at!
    const width = () => parseFloat((document.querySelector(`[data-bar="${step}"]`) as HTMLElement).style.width.replace(/^max\(2px, /, ""))
    clockAt(started, 1_200)
    const a = screenAt(s)
    expect(document.querySelector(`[data-step="${step}"]`)).toHaveAttribute("data-state", "running")
    expect(document.querySelector(`[data-step="${step}"]`)).toHaveTextContent(/Listing inputs · kinds: .*1 s$/)
    expect(document.querySelector(`[data-bar="${step}"]`)).toHaveAttribute("data-tone", "running")
    const w1 = width()
    a.unmount()
    clockAt(started, 6_500)
    screenAt(s)
    expect(document.querySelector(`[data-step="${step}"]`)).toHaveTextContent(/6 s$/)
    expect(width()).toBeGreaterThan(w1)
  })

  it("marks a refusal on its bar and its row, with the code and the reason", () => {
    const gate = ev(34, "step.completed", {
      outcome: "refused", tool: "list_inputs", code: "not_allowed", layer: 2,
      message: "list_inputs is not in this agent's tool list or this run's ceiling", counted: true, detail: [],
    }, { step: "R-0001/scope/t01/c01", at: "2026-11-27T18:11:05.571000Z" })
    screenAt(foldMessages(upTo(33), [gate]))
    expect(lane("scope").querySelector("[data-bar='R-0001/scope/t01/c01']")).toHaveAttribute("data-tone", "refused")
    const r = lane("scope").querySelector("[data-step='R-0001/scope/t01/c01']") as HTMLElement
    expect(r).toHaveAttribute("data-state", "refused")
    expect(r).toHaveTextContent(/List inputs · .* refused/)
    expect(r.querySelector("[data-step-reason]")).toHaveTextContent("not_allowed · list_inputs is not in this agent's tool list or this run's ceiling. Nothing was sent.")
    expect(within(timelineEl()).getByRole("button", { name: /^Scope/ })).toHaveTextContent("· 1 refused")
    expect(row("scope")).toHaveTextContent("1 refused")
  })

  it("shows the tool line and the duration on hover, and on keyboard focus of the step", async () => {
    screenAt(upTo(78))
    const step = recorded.find((e) => e.type === "step.completed" && e.instance === "scope" && (e.payload as { kind?: string }).kind === "tool")!
    await userEvent.hover(lane("scope").querySelector(`[data-bar="${step.step}"]`)!)
    const tip = screen.getByRole("tooltip")
    expect(tip).toHaveTextContent(`Listed inputs · kinds: invention_disclosure, meeting_notes, other`)
    expect(tip).toHaveTextContent(`list_inputs · done · ${(step.payload as { duration_ms: number }).duration_ms} ms`)
    await userEvent.unhover(lane("scope").querySelector(`[data-bar="${step.step}"]`)!)
    expect(screen.queryByRole("tooltip")).toBeNull()
    act(() => (lane("scope").querySelector(`[data-step="${step.step}"]`) as HTMLElement).focus())
    expect(screen.getByRole("tooltip")).toHaveTextContent("Listed inputs")
  })

  it("caps a wide fan-out in the checklist at the first rows and offers the rest", () => {
    // A Task fanned out to 30 keyed instances, as a wide run records them.
    const extra: WireEvent[] = [ev(33.1, "task.entered", {}, { instance: "fan" })]
    for (let i = 1; i <= 30; i++) extra.push(ev(33.1 + i / 1000, "task.entered", {}, { instance: `fan[K${String(i).padStart(2, "0")}]` }))
    screenAt(foldMessages(upTo(33), extra))
    const kids = () => milestonesEl().querySelectorAll('[data-milestone^="fan["]')
    expect(kids()).toHaveLength(CHILD_ROWS)
    fireEvent.click(within(milestonesEl()).getByRole("button", { name: `Show ${30 - CHILD_ROWS} more` }))
    expect(kids()).toHaveLength(30)
  })

  it("stays one screen for a long Task: an open lane lists the latest steps and offers the rest", () => {
    // A Task with 150 tool steps, as a long run records them.
    const extra: WireEvent[] = []
    for (let i = 1; i <= 150; i++) {
      const step = `R-0001/scope/t01/c${String(i).padStart(2, "0")}`
      const at = new Date(Date.parse("2026-11-27T18:11:05.570Z") + i * 10).toISOString()
      extra.push(ev(33 + i / 1000, "step.started", { kind: "tool", tool: "list_inputs" }, { step, at }))
      extra.push(ev(33 + i / 1000 + 0.0001, "step.completed", { kind: "tool", tool: "list_inputs", outcome: "ok", duration_ms: 4 }, { step, at }))
    }
    screenAt(foldMessages(upTo(33), extra))
    const scope = lane("scope")
    expect(scope.querySelectorAll("[data-bar]")).toHaveLength(151)
    expect(scope.querySelectorAll("[data-step]")).toHaveLength(LANE_ROWS)
    fireEvent.click(within(scope).getByRole("button", { name: /^Show all 151 steps/ }))
    expect(scope.querySelectorAll("[data-step]")).toHaveLength(151)
  })
})

describe("plain text only", () => {
  it("renders Task names and tool text from events as text, never as markup", () => {
    const evil = "<img src=x onerror=alert(1)>"
    const s = foldMessages(upTo(33), [
      ev(33.1, "task.entered", { task: "x" }, { instance: `scope[${evil}]` }),
      ev(33.2, "step.started", { kind: "model", name: "generate" }, { instance: `scope[${evil}]`, step: "R-0001/evil/t01" }),
      ev(33.3, "step.completed", { kind: "model", outcome: "ok", duration_ms: 3, value: { result: { tool_calls: [{ name: "web_search", arguments: { query: `<script>alert(1)</script>${evil}` } }] } } },
        { instance: `scope[${evil}]`, step: "R-0001/evil/t01" }),
      ev(33.4, "step.started", { kind: "tool", tool: "web_search" }, { instance: `scope[${evil}]`, step: "R-0001/evil/t01/c01" }),
      ev(33.5, "step.completed", { kind: "tool", tool: "web_search", outcome: "refused", code: `<b>bad</b>`, message: `<a href="javascript:alert(1)">x</a>`, duration_ms: 0 },
        { instance: `scope[${evil}]`, step: "R-0001/evil/t01/c01" }),
    ])
    screenAt(s)
    const p = panelEl()
    expect(p.querySelector("[data-activity-view] img, [data-activity-view] script, [data-activity-view] a, [data-activity-view] b")).toBeNull()
    expect(p).toHaveTextContent(evil)
    expect(p).toHaveTextContent("<script>alert(1)</script>")
    expect(p).toHaveTextContent(`<b>bad</b> · <a href="javascript:alert(1)">x</a>`)
  })
})

describe("opening the panel", () => {
  it("opens from the chat header's Activity button, beside the run's status", () => {
    const onChange = vi.fn()
    screenAt(upTo(99), { mode: "closed", tabs: [] }, onChange)
    fireEvent.click(screen.getByRole("button", { name: "Activity" }))
    expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ active: "activity:run:R-0001", tabs: [expect.objectContaining({ kind: "activity" })] }))
  })

  it("opens from a step group, on that group's Task", () => {
    const onChange = vi.fn()
    const s = upTo(99)
    const { rerender } = screenAt(s, { mode: "closed", tabs: [] }, onChange)
    fireEvent.click(within(document.querySelector("[data-step-group=Scope]") as HTMLElement).getByRole("button", { name: "Open in run activity" }))
    expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ active: "activity:run:R-0001" }))
    rerender(ui(s, onChange.mock.lastCall![0]))
    expect(lane("scope")).toHaveAttribute("data-open")
  })

  it("deep links: ?view=activity:run:R-0001 resolves to the run's activity view", () => {
    expect(changeViewFromId(view.id)).toEqual(view)
    expect(findView(upTo(99).state, view.id)).toEqual(view)
    expect(view).toMatchObject({ kind: "activity", title: "Activity · R-0001", activity: { run: "R-0001" } })
  })

  it("titles the panel with the run, its status and its counts", () => {
    screenAt(upTo(Infinity))
    const p = panelEl()
    expect(within(p).getByRole("heading", { name: "Run activity" })).toBeInTheDocument()
    expect(p).toHaveTextContent(/Run activityR-0001.?Complete/)
    expect(p).toHaveTextContent(/turns/)
  })
})
