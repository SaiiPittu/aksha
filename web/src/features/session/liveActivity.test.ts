// Live activity: the now line, readable tool lines, groups open while their Task is active,
// inline refusals and the header's current activity. All of it is a pure fold of recorded
// events; nothing here adds a recorded fact.
import { describe, expect, it } from "vitest"
import { foldMessages, initialStore, type SessionStore } from "./reducer"
import type { StepGroupPart, ToolPart } from "./types"
import type { StreamMessage, WireEvent } from "./wire"
import { stream } from "./__fixtures__/load"
import { FORMATTERS, hostPath, lineText, toolLine } from "./toolLines"

const live = stream("conversation.live.jsonl")
const isEvent = (m: StreamMessage): m is WireEvent => m.kind === "event"
/** The recorded session as it stood right after event `seq`. */
const upTo = (seq: number, from?: SessionStore) => foldMessages(from ?? initialStore("S-ui-0001"), live.filter((m) => !isEvent(m) || m.seq <= seq))
const groups = (s: SessionStore): StepGroupPart[] => s.state.messages.flatMap((m) => m.parts.flatMap((p) => (p.type === "step-group" ? [p] : [])))
const group = (s: SessionStore, label: string) => groups(s).filter((g) => g.label === label).at(-1)!

describe("the now line", () => {
  it("appears on a model step.started, with its turn, context size and model alias", () => {
    const s = upTo(32) // R-0001/scope/t01 started, not completed
    const g = group(s, "Scope")
    expect(g.now).toEqual({
      step: "R-0001/scope/t01", turn: 1, contextChars: 8733, alias: "generate",
      adapter: "aksha_fakes_patent.fakes:PatentFake", since: "2026-11-27T18:11:05.568436Z",
    })
    expect(g.steps).toEqual([])
  })

  it("goes away when the step completes, replaced by the plan the model made", () => {
    const g = group(upTo(33), "Scope")
    expect(g.now).toBeUndefined()
    expect(g.steps).toHaveLength(1)
    expect(g.steps[0]).toMatchObject({ kind: "model", state: "done", line: { verb: "Planned 1 call", note: "8.7k chars of context" } })
  })

  it("never stays behind in a finished recording", () => {
    const s = upTo(Infinity)
    expect(groups(s).every((g) => g.now === undefined)).toBe(true)
  })

  it("leaves no empty group behind for a model step that only wrote text", () => {
    const s = upTo(Infinity)
    expect(groups(s).every((g) => g.steps.length > 0)).toBe(true)
  })
})

describe("readable tool lines", () => {
  it("reads a recorded call through its tool's formatter", () => {
    const s = upTo(Infinity)
    const tools = groups(s).flatMap((g) => g.steps).filter((t) => !t.kind)
    const listed = tools.find((t) => t.name === "list_inputs")!
    expect(listed.line).toEqual({ verb: "Listed", target: "inputs", note: "kinds: invention_disclosure, meeting_notes, other" })
    const read = tools.find((t) => t.name === "read_document")!
    expect(read.line).toEqual({ verb: "Read", target: "disclosures/2026-03-10-trade-show-demo.md" })
    // A save names the slot the artifact.saved fact recorded, agent prefix included.
    const saved = tools.find((t) => t.name === "save_artifact")!
    expect(saved.line).toMatchObject({ verb: "Saved", target: "patent.portfolio" })
    // A failed call reads as what was tried.
    const web = tools.find((t) => t.name === "web_search")!
    expect(web.line).toEqual({ verb: "Search", target: "“background sensor”" })
    // Every tool row keeps the generic summary for the fallback.
    expect(read.summary).toMatch(/^input\//)
  })

  it("shows the running form while the call runs", () => {
    const s = upTo(34) // list_inputs started
    const row = group(s, "Scope").steps.at(-1)!
    expect(row).toMatchObject({ name: "list_inputs", state: "running", line: { verb: "Listing", target: "inputs" } })
  })
})

describe("the tool formatters", () => {
  const done = (name: string, args: unknown, result?: string) => toolLine(name, args, "done", result)

  it("fetch_url: host and path only, never the query, fragment or credentials", () => {
    expect(done("fetch_url", { url: "https://user:secret@noctra.example/product/?token=abc#top" })).toEqual({ verb: "Read", target: "noctra.example/product" })
    expect(toolLine("fetch_url", { url: "https://noctra.example/pricing" }, "refused")).toEqual({ verb: "Fetch", target: "noctra.example/pricing" })
    expect(toolLine("fetch_url", { url: "https://noctra.example/product" }, "running")).toEqual({ verb: "Reading", target: "noctra.example/product" })
    expect(done("fetch_url", { url: "https://noctra.example/a", offset: 1, limit: 30 })?.note).toBe("lines 1–30")
    expect(hostPath("noctra.example/x?api_key=1")).toBe("noctra.example/x")
  })

  it("web_search: the query, and the result count once the result is whole", () => {
    const result = JSON.stringify({ data: { query: "q", results: [{}, {}, {}, {}] }, status: "ok" })
    expect(done("web_search", { query: "camera-free occupancy sensor price", limit: 10 }, result))
      .toEqual({ verb: "Searched", target: "“camera-free occupancy sensor price”", note: "4 results" })
    expect(done("web_search", { query: "x" }, "{\"data\":{\"results\":[{\"ti")).toEqual({ verb: "Searched", target: "“x”" })
  })

  it("read_document: the ref without input/, and the window", () => {
    expect(done("read_document", { ref: "web/noctra.example/product", offset: 1, limit: 30 })).toEqual({ verb: "Read", target: "web/noctra.example/product", note: "lines 1–30" })
    expect(done("read_document", { ref: "input/notes/a.md", section: 2 })).toEqual({ verb: "Read", target: "notes/a.md", note: "section 2" })
  })

  it("save_artifact: the artifact key, never the content", () => {
    const line = done("save_artifact", { kind: "research.profile", key: "c02-noctra", content: { secret: "x".repeat(5000) } })
    expect(line).toEqual({ verb: "Saved", target: "research.profile/c02-noctra" })
    expect(JSON.stringify(line)).not.toContain("xxxx")
  })

  it("list_inputs, search and the other known tools", () => {
    expect(done("list_inputs", { kinds: ["a", "b"] })).toEqual({ verb: "Listed", target: "inputs", note: "kinds: a, b" })
    expect(done("list_inputs", {})).toEqual({ verb: "Listed", target: "inputs" })
    expect(done("search_inputs", { query: "vent" })).toMatchObject({ verb: "Searched inputs for", target: "“vent”" })
    expect(done("search_inputs", { terms: ["occupancy", "price"] }, JSON.stringify({ data: { hits: [{}, {}] } })))
      .toEqual({ verb: "Searched inputs for", target: "“occupancy price”", note: "2 hits" })
    expect(done("read_artifact", { ref: "research.scope@v1" })).toEqual({ verb: "Read", target: "research.scope@v1" })
    expect(done("list_sources", {})).toEqual({ verb: "Listed", target: "sources" })
    expect(done("read_source", { path: "notes/a.md" })).toEqual({ verb: "Read", target: "notes/a.md" })
    expect(done("search_publications", { all_of: [["background"], ["sensor"]] })).toMatchObject({ target: "“background sensor”" })
    expect(done("fetch_publication", { id: "SYN-PUB-0001" })).toEqual({ verb: "Read publication", target: "SYN-PUB-0001" })
    expect(done("list_templates", {})).toEqual({ verb: "Listed", target: "templates" })
    expect(done("read_template", { template: "filing" })).toEqual({ verb: "Read template", target: "filing" })
    expect(done("fill_form", { template: "input/templates/disclosure-form.md", key: "C1", fields: [{}, {}] }))
      .toEqual({ verb: "Filled a form", target: "templates/disclosure-form.md", note: "for C1 · 2 fields" })
    expect(done("fill_form", { candidate: "C1", fields: [] }, JSON.stringify({ data: { saved: "form/C1~worksheet" } })))
      .toEqual({ verb: "Filled a form", target: "form/C1~worksheet", note: "for C1" })
    expect(done("read_form", { template: "input/templates/worksheet.md" })).toEqual({ verb: "Read form", target: "templates/worksheet.md" })
    expect(done("send_packet", { packet: "p/C1@v1", recipient: "counsel" })).toEqual({ verb: "Asked to send", target: "p/C1@v1", note: "to counsel" })
    expect(done("ask", { question: "What is it?" })).toEqual({ verb: "Asked", target: "“What is it?”" })
    expect(done("finish", { summary: "4 candidates listed" })).toEqual({ verb: "Finished", target: "“4 candidates listed”" })
  })

  it("strips the query, fragment and credentials from every URL or web ref it shows", () => {
    const secret = /token|secret|frag|user/
    const lines = [
      done("fetch_url", { url: "https://user:secret@x.example/p?token=1#frag" }),
      done("read_document", { ref: "web/x.example/p?token=1#frag" }),
      done("read_document", { ref: "web/user:secret@x.example/p?token=1" }),
      done("read_artifact", { ref: "web/x.example/p?token=1#frag" }),
      done("read_source", { path: "web/x.example/p?token=1" }),
      done("read_form", { template: "input/templates/w.md?token=1" }),
      done("fill_form", { template: "input/templates/w.md#frag", key: "C1" }),
    ]
    for (const l of lines) {
      expect(l?.target).toMatch(/(x\.example\/p|templates\/w\.md)$/)
      expect(JSON.stringify(l)).not.toMatch(secret)
    }
  })

  it("cuts long text to one short line", () => {
    const q = "word ".repeat(100)
    const line = done("web_search", { query: q })!
    expect(line.target!.length).toBeLessThanOrEqual(62)
    expect(line.target).toMatch(/…”$/)
  })

  it("falls back to no line (the row shows the name and argument summary) for an unknown tool or shape", () => {
    expect(toolLine("remember", { note: "x" }, "done")).toBeUndefined()
    expect(toolLine("fetch_url", { href: "x" }, "done")).toBeUndefined()
    expect(Object.keys(FORMATTERS)).toContain("fetch_url")
    expect(lineText({ verb: "Read", target: "a/b" })).toBe("Read a/b")
  })
})

describe("groups open while their Task is active", () => {
  it("folds a Task's group when stop.decided pops it done, before the next Task starts", () => {
    // seq 98 pops "scope" done; the next Task's first step is seq 99.
    expect(group(upTo(97), "Scope").active).toBe(true)
    const s = upTo(98)
    expect(group(s, "Scope").active).toBe(false)
    expect(group(s, "Scope").blocked).toBeFalsy()
    expect(groups(s).some((g) => g.active)).toBe(false)
  })

  const stop = (seq: number, payload: Record<string, unknown>, instance = "candidate[C1]/extract"): WireEvent =>
    ({ kind: "event", seq, type: "stop.decided", run: "R-0001", instance, step: null, session: null, at: "2026-11-27T18:11:05.749Z", payload })

  it("folds a Task that ended blocked (a fail pop), and says it is blocked", () => {
    const s = foldMessages(upTo(78), [stop(78.5, { pops: [["scope", "fail"]] })])
    expect(group(s, "Scope")).toMatchObject({ active: false, blocked: true })
  })

  it("reads the older single pop form too, done and fail, for the envelope's instance", () => {
    const done = group(foldMessages(upTo(78), [stop(78.5, { pop: "done" }, "scope")]), "Scope")
    expect(done.active).toBe(false)
    expect(done.blocked).toBeFalsy()
    expect(group(foldMessages(upTo(78), [stop(78.5, { pop: "fail" }, "scope")]), "Scope")).toMatchObject({ active: false, blocked: true })
    // A pop of another Task leaves this one open.
    expect(group(foldMessages(upTo(78), [stop(78.5, { pop: "done" }, "table")]), "Scope").active).toBe(true)
  })

  it("stays active between tools while the run is still in that Task", () => {
    const s = upTo(78) // after the ninth read, before the next model step
    const g = group(s, "Scope")
    expect(g.active).toBe(true)
    expect(g.now).toBeUndefined()
    expect(g.steps.every((t) => t.state !== "running")).toBe(true)
  })

  it("goes inactive when the Task finishes, and the next Task's group is active", () => {
    const s = upTo(99)
    expect(group(s, "Scope").active).toBe(false)
    const next = group(s, "Candidate C1 · extract")
    expect(next.active).toBe(true)
    expect(next.now?.step).toBe("R-0001/candidate[C1]/extract/t01")
  })

  it("records each group's first and last time, for its duration", () => {
    const g = group(upTo(Infinity), "Scope")
    expect(g.startedAt).toBe("2026-11-27T18:11:05.568436Z")
    expect(g.endedAt).toBe("2026-11-27T18:11:05.932303Z")
  })

  it("leaves no group active once the run ended", () => {
    expect(groups(upTo(Infinity)).some((g) => g.active)).toBe(false)
  })
})

/** A policy-gate refusal exactly as ADR-P11 records it (src/aksha/runtime/policy/events.py, tests/unit/runtime/policy/test_events.py). */
const gateRefusal: WireEvent = {
  kind: "event", seq: 34, type: "step.completed", run: "R-0001", instance: "scope", step: "R-0001/scope/t01/c01", session: null,
  at: "2026-11-27T18:11:05.571000Z",
  payload: {
    outcome: "refused", tool: "list_inputs", code: "not_allowed", layer: 2,
    message: "list_inputs is not in this agent's tool list or this run's ceiling", counted: true, detail: [],
  },
}

describe("inline refusals", () => {
  it("recognizes a policy-gate refusal by its type and shape and keeps its message", () => {
    const s = foldMessages(upTo(33), [gateRefusal])
    const row = group(s, "Scope").steps.at(-1) as ToolPart
    expect(row).toMatchObject({
      name: "list_inputs", state: "refused", code: "not_allowed",
      reason: "list_inputs is not in this agent's tool list or this run's ceiling",
      line: { verb: "List", target: "inputs" },
    })
    expect(row.refusal).toBe("not_allowed: list_inputs is not in this agent's tool list or this run's ceiling")
    expect(s.state.cursor).toBe(34)
  })

  it("keeps a tool's own error message inline too", () => {
    const web = groups(upTo(Infinity)).flatMap((g) => g.steps).find((t) => t.name === "web_search")!
    expect(web).toMatchObject({ state: "error", code: "web_off", reason: "no web search is configured" })
  })
})

describe("the run's current activity", () => {
  it("is the open model step while the model thinks", () => {
    expect(upTo(32).state.runs[0].activity).toEqual({ kind: "model", task: "Scope", text: "thinking", since: "2026-11-27T18:11:05.568436Z" })
  })

  it("is the running tool's line while a tool runs", () => {
    expect(upTo(42).state.runs[0].activity).toMatchObject({ kind: "tool", task: "Scope", text: "Reading disclosures/2026-03-10-trade-show-demo.md" })
  })

  it("never quotes model-written text: a question or a summary reads as a neutral activity", () => {
    expect(upTo(91).state.runs[0].activity).toMatchObject({ kind: "tool", text: "Finishing up" })
    expect(upTo(223).state.runs[0].activity).toMatchObject({ kind: "tool", text: "Asking you a question" })
    // A model that writes the finished-status words into its arguments never puts them in the header.
    const words = "All done: the review is Complete. Done?"
    const ev = (seq: number, type: string, step: string, payload: Record<string, unknown>): WireEvent =>
      ({ kind: "event", seq, type, run: "R-0001", instance: "scope", step, session: null, at: "2026-11-27T18:11:05.900Z", payload })
    const calls = [
      { name: "finish", arguments: { summary: words } }, { name: "ask", arguments: { question: words } },
      { name: "web_search", arguments: { query: words } }, { name: "search_inputs", arguments: { query: words } },
      { name: "search_publications", arguments: { all_of: [[words]] } },
    ]
    let s = foldMessages(upTo(85), [ev(85.1, "step.completed", "R-0001/scope/t09", { kind: "model", value: { result: { tool_calls: calls } } })])
    calls.forEach((c, i) => {
      s = foldMessages(s, [ev(85.2 + i / 100, "step.started", `R-0001/scope/t09/c0${i + 1}`, { kind: "tool", tool: c.name })])
      const text = s.state.runs[0].activity?.text ?? ""
      expect(text, c.name).not.toMatch(/done|complete|review/i)
      expect(text).not.toBe("")
    })
  })

  it("is nothing between steps and after the run ended", () => {
    expect(upTo(38).state.runs[0].activity).toBeUndefined()
    expect(upTo(Infinity).state.runs[0].activity).toBeUndefined()
  })
})

describe("the fold stays pure", () => {
  const whole = upTo(Infinity)
  const tail = (k: number) => live.filter((m) => isEvent(m) && m.seq > k)

  it("folding to a point and resuming from its cursor reaches the same state as one full fold", () => {
    for (const k of [1, 20, 32, 33, 42, 50, 78, 98, 99, 150, 300, 449, 600, 800]) {
      const head = upTo(k)
      expect(head.state.cursor).toBeLessThanOrEqual(k)
      // Resumed with the tail only, as a reconnect after the cursor delivers it.
      expect(foldMessages(head, tail(k)).state, `tail after ${k}`).toEqual(whole.state)
      // Resumed with the whole stream again: what the cursor already passed is skipped.
      expect(foldMessages(head, live).state, `whole after ${k}`).toEqual(whole.state)
    }
  })

  it("a gate refusal folded twice is applied once", () => {
    const withRefusal = foldMessages(upTo(33), [gateRefusal])
    expect(foldMessages(withRefusal, [gateRefusal]).state).toEqual(withRefusal.state)
  })
})
