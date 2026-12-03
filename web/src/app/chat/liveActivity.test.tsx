// The live run in the real chat screen: the now line, readable tool lines, groups open while
// their Task is active, inline refusals and the header's current activity, each rendered from
// a recorded stream folded to a moment mid-run.
import { afterEach, describe, expect, it, vi } from "vitest"
import { render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { MemoryRouter } from "react-router"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { TooltipProvider } from "@/components/ui/tooltip"
import { SidebarProvider } from "@/components/ui/sidebar"
import { foldMessages, initialStore, type SessionStore } from "@/features/session/reducer"
import { stream } from "@/features/session/__fixtures__/load"
import type { PanelState, SessionCommands, StepGroupPart } from "@/features/session/types"
import type { StreamMessage, WireEvent } from "@/features/session/wire"
import { ChatScreenView } from "./ChatScreenView"
import { StepGroup, ToolRow } from "./Parts"

const live = stream("conversation.live.jsonl")
const isEvent = (m: StreamMessage): m is WireEvent => m.kind === "event"
const upTo = (seq: number) => foldMessages(initialStore("S-ui-0001"), live.filter((m) => !isEvent(m) || m.seq <= seq))
const groupOf = (s: SessionStore, label: string) =>
  s.state.messages.flatMap((m) => m.parts).filter((p): p is StepGroupPart => p.type === "step-group" && p.label === label).at(-1)!

const panel: PanelState = { mode: "closed", tabs: [] }
const commands = new Proxy({}, { get: () => () => Promise.resolve() }) as SessionCommands

function screenAt(s: SessionStore) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}><MemoryRouter><TooltipProvider><SidebarProvider>
      <ChatScreenView session={{ state: s.state, commands }} panel={panel} onPanelChange={() => {}} />
    </SidebarProvider></TooltipProvider></MemoryRouter></QueryClientProvider>,
  )
}

/** The client clock at a recorded time plus `ms`; only Date is faked, so timers still run. */
const clockAt = (iso: string, ms: number) => { vi.useFakeTimers({ toFake: ["Date"] }); vi.setSystemTime(Date.parse(iso) + ms) }
afterEach(() => { vi.useRealTimers() })

describe("the now line in the chat screen", () => {
  it("appears while the model step is open, with its turn, context and a timer", () => {
    clockAt("2026-11-27T18:11:05.568436Z", 14_200)
    screenAt(upTo(32))
    const now = document.querySelector("[data-now-line]") as HTMLElement
    expect(now).not.toBeNull()
    expect(now).toHaveTextContent("Thinking")
    expect(now).toHaveTextContent("turn 1 of this Task · 8.7k chars of context")
    expect(now).toHaveTextContent("14 s")
  })

  it("is gone once the step completed, and the plan row stands in its place", () => {
    screenAt(upTo(33))
    expect(document.querySelector("[data-now-line]")).toBeNull()
    expect(document.querySelector("[data-plan-row]")).toHaveTextContent(/^◇Planned 1 call· 8\.7k chars of context\d+ ms$/)
  })
})

describe("readable tool lines in the thread", () => {
  it("shows the verb and target, the tool name and the duration", () => {
    screenAt(upTo(78))
    const rows = [...document.querySelectorAll("[data-tool=read_document]")]
    expect(rows.length).toBe(9)
    expect(rows[0]).toHaveTextContent(/^✓Readdisclosures\/2026-03-10-trade-show-demo\.mdread_document\d+ ms$/)
  })

  it("falls back to the tool name and argument summary for a tool with no formatter", () => {
    render(<TooltipProvider><ToolRow t={{ type: "tool", name: "remember", state: "done", summary: "the client prefers email", durationMs: 3 }} onOpenView={() => {}} /></TooltipProvider>)
    const row = document.querySelector("[data-tool=remember]") as HTMLElement
    expect(within(row).getByText("remember")).toHaveClass("font-mono")
    expect(row).toHaveTextContent("the client prefers email")
  })
})

describe("groups open while their Task is active", () => {
  it("keeps the active Task's group open between tools, and folds a finished one", () => {
    screenAt(upTo(99))
    const scope = document.querySelector("[data-step-group=Scope]") as HTMLElement
    expect(scope.querySelector("[data-tool]")).toBeNull() // folded
    expect(scope).toHaveTextContent(/^Scope· 17 steps· done· 364 mspatent\.portfolio@v1$/)
    const next = document.querySelector("[data-step-group='Candidate C1 · extract']") as HTMLElement
    expect(next).toHaveAttribute("data-active")
    expect(next.querySelector("[data-now-line]")).not.toBeNull()
  })

  it("stays open between tools, and folds when its Task finishes unless the person toggled it", async () => {
    const open = groupOf(upTo(78), "Scope")
    const { rerender } = render(<TooltipProvider><StepGroup g={open} onOpenView={() => {}} /></TooltipProvider>)
    expect(open.steps.every((t) => t.state !== "running") && !open.now).toBe(true)
    expect(document.querySelectorAll("[data-tool]").length).toBeGreaterThan(0)
    expect(screen.getByText("· running")).toBeInTheDocument()

    const done = groupOf(upTo(99), "Scope")
    rerender(<TooltipProvider><StepGroup g={done} onOpenView={() => {}} /></TooltipProvider>)
    expect(document.querySelectorAll("[data-tool]").length).toBe(0)
    expect(screen.getByText("· done")).toBeInTheDocument()

    // Opened by hand, it stays open.
    await userEvent.click(screen.getByRole("button", { name: /Scope/ }))
    expect(document.querySelectorAll("[data-tool]").length).toBeGreaterThan(0)
  })
})

describe("inline refusals", () => {
  const gate: WireEvent = {
    kind: "event", seq: 34, type: "step.completed", run: "R-0001", instance: "scope", step: "R-0001/scope/t01/c01", session: null,
    at: "2026-11-27T18:11:05.571000Z",
    payload: { outcome: "refused", tool: "list_inputs", code: "not_allowed", layer: 2, message: "list_inputs is not in this agent's tool list or this run's ceiling", counted: true, detail: [] },
  }

  it("shows a policy-gate refusal with its code on the row and its message under it", () => {
    screenAt(foldMessages(upTo(33), [gate]))
    const row = document.querySelector("[data-tool=list_inputs]") as HTMLElement
    expect(row).toHaveAttribute("data-state", "refused")
    expect(row).toHaveTextContent("List")
    expect(row).toHaveTextContent("Refused · not_allowed")
    const why = row.querySelector("[data-refusal-reason]")
    expect(why).toHaveTextContent("Why · list_inputs is not in this agent's tool list or this run's ceiling")
  })
})

describe("the header's current activity", () => {
  it("names the Task and how long the model has been thinking", () => {
    clockAt("2026-11-27T18:11:05.568436Z", 14_200)
    screenAt(upTo(32))
    expect(within(document.querySelector("header")!).getByText("Scope · thinking 14 s")).toBeInTheDocument()
  })

  it("says what the running tool does", () => {
    screenAt(upTo(42))
    expect(document.querySelector("header [data-run-activity]")).toHaveTextContent("Reading disclosures/2026-03-10-trade-show-demo.md…")
  })

  it("never quotes the model's own text (the question it asks, the summary it finishes with)", () => {
    screenAt(upTo(223)) // the ask tool runs: "C2: the note leaves Minimum distance from a vent undecided. What is it?"
    const header = document.querySelector("header")!
    expect(header.querySelector("[data-run-activity]")).toHaveTextContent("Asking you a question…")
    expect(header).not.toHaveTextContent(/Minimum distance|undecided/)
  })

  it("is gone when nothing runs and once the run ended", () => {
    screenAt(upTo(38))
    expect(document.querySelector("header [data-run-activity]")).toBeNull()
  })

  it("leaves the header's finished state as the only match for Complete or Done", () => {
    screenAt(upTo(Infinity))
    expect(within(document.querySelector("header")!).getAllByText(/complete|Done/i)).toHaveLength(1)
  })
})
