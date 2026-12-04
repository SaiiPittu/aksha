// The session view model: what the chat screen renders. Agent-neutral.
//
// The live session store (SSE client + reducer over runtime events) produces a
// `SessionState`; the screens only read it. Nothing here knows about the wire: the
// reducer maps runtime events into these shapes.

import type { ArtifactMeta, Block } from "@/app/views/document/types"

export type Status = "wait" | "run" | "ok" | "bad" | "idle"

export type ViewKind =
  | "markdown" | "pdf" | "text" | "json" | "table" | "diff" | "image"
  | "web" | "embed" | "html" | "ui-spec" | "trace" | "document" | "graph" | "impact" | "uploads" | "activity" | `plugin:${string}`

/** Anything the view panel can open: an input file, an artifact, a URL, a citation, a tool result, a run. */
export interface ViewRef {
  /** Stable key for tabs and for the `?view=` URL param, e.g. "artifact:summary@v2". */
  id: string
  kind: ViewKind
  title: string
  source: "input" | "artifact" | "url" | "citation" | "tool" | "run"
  version?: string
  versions?: string[]
  /** An artifact's version ref (`kind[/key]@vN`), the key for GET /artifacts/{ref}. */
  ref?: string
  /** An uploaded document's key, for GET /documents/{doc_key}. */
  docKey?: string
  mediaType?: string
  freshness?: Freshness
  /** Citations bound to this artifact version (citation.bound). */
  citations?: ArtifactCitation[]
  // Payloads per kind (only the one matching `kind` is set). The store may leave them
  // empty and fill them on open; renderers show a "nothing to show" state meanwhile.
  markdown?: string
  text?: { language: string; body: string }
  /** Parsed JSON content (an artifact or a .json input). */
  json?: unknown
  /** An artifact's read response beside its content (header, cite chips). */
  artifact?: ArtifactMeta
  /** A block document the server expanded; without it the shell's generic expander builds one. */
  document?: Block[]
  table?: { columns: string[]; rows: (string | number)[][]; provenance?: Record<string, string> }
  diff?: { mode: "text" | "table"; before: string; after: string; label: string }
  url?: string
  html?: string
  spec?: UiSpecNode
  pages?: string[][]
  highlight?: string
  /** A cited span inside this document: shown as the passage at these character offsets. */
  span?: { id: string; start?: number; end?: number; version?: string; passage?: string; /** The CSV row (0-based, after the header) the span lies in. */ row?: number }
  /** A JSON pointer inside an artifact to open at (an artifact cite's `path`). */
  focus?: string
  embedProvider?: string
  spans?: TraceSpan[]
  /** kind "graph": the session or run whose artifact graph to draw. */
  graph?: { session?: string; run?: string }
  /** kind "impact": one change, by its source.changed seq or an applied correction's id. */
  impact?: { sinceSeq?: number; correction?: string; session?: string }
  /** An uploaded file: its size in bytes, and what the upload did to its path. */
  size?: number
  change?: "new" | "changed" | "unchanged"
  /** kind "activity": the run whose milestones and step timeline to show. */
  activity?: { run: string }
  /** kind "uploads": the files one upload carried (one row each), and the session whose graph says what read them. */
  uploads?: { session?: string; files: UploadRow[] }
}

/** One row of an Uploads view: a stored file (its view), or one the server refused. */
export interface UploadRow {
  path: string
  kind: ViewKind
  status: "uploading" | "stored" | "new" | "changed" | "unchanged" | "refused"
  version?: number
  from?: number
  size?: number
  /** Upload progress, 0 to 100, while uploading. */
  progress?: number
  /** A refusal's code and reason. */
  code?: string
  reason?: string
  view?: ViewRef
}

export type Freshness = "current" | "invalidated" | "dirty" | "current_by_cutoff"

/** A citation bound to an artifact version (the read's `citations[]`). A span or statement cite
 *  names where its passage is (record, version, offsets), never its text (ADR-P19 B5); an
 *  artifact cite names its target version and the pointer inside it (`path`). */
export interface ArtifactCitation {
  pointer?: string; target?: string; quote?: string; form?: string; recordId?: string
  path?: string; source?: string; version?: string; start?: number; end?: number
}

export interface UiSpecNode {
  type: "card" | "stack" | "text" | "metric" | "table" | "button" | "badge" | "chart-bar"
  props?: Record<string, unknown>
  children?: UiSpecNode[]
}

export type TraceSpanType = "turn" | "model" | "tool" | "interrupt"
export interface TraceSpan {
  id: string
  parent?: string
  type: TraceSpanType
  name: string
  /** Milliseconds from the run's start. */
  start: number
  dur: number
  status?: "ok" | "bad" | "wait"
  attrs: [string, string][]
}

export interface Citation { n: number; label: string; view: ViewRef }

/**
 * One minted span as the stream carries it: a locator (record, version, character offsets).
 * The quoted text itself never goes on the stream (ADR-P19 B5), so nothing here holds it.
 */
export interface SpanRef {
  /** "EX-0239". */
  id: string
  /** An input path (`input/notes/a.md`), a world-web page (`web/host/path`) or a statement's interrupt. */
  recordId: string
  /** "inputs", "web" or "statement". */
  source?: string
  version?: string
  start?: number
  end?: number
}

/** A tool call as a verb and its target ("Read" "noctra.example/product"), plus a short note ("4 results"). */
export interface ToolLine { verb: string; target?: string; note?: string }

export type ToolPart = {
  type: "tool"; name: string; summary: string; state: "running" | "done" | "refused" | "error"
  durationMs?: number; input?: string; output?: string; refusal?: string; view?: ViewRef
  /** "model": a finished model step that planned tool calls ("Planned 2 calls"); else a tool call. */
  kind?: "model"
  /** The readable line from the tool's formatter; without it the row shows the name and `summary`. */
  line?: ToolLine
  /** A refusal's or failure's code and its message, shown inline under the row. */
  code?: string
  reason?: string
}

/** The open model step of a Task: the "now" line, replaced when the step completes. */
export interface NowLine {
  step: string
  /** The model turn of this Task (the step's tNN). */
  turn?: number
  /** How much context the model was given, in characters. */
  contextChars?: number
  alias?: string
  adapter?: string
  /** When the step started (recorded); a timer counts from it on the client clock. */
  since: string
}

/** What the run is doing now, for the chat header. */
export interface RunActivity {
  kind: "model" | "tool"
  /** The Task label. */
  task: string
  /** "thinking", or a tool line's text ("Reading noctra.example/product"). */
  text: string
  since: string
}

export type StepGroupPart = {
  type: "step-group"; label: string; steps: ToolPart[]; saved?: ViewRef[]; done?: boolean
  /** The run and the Task instance the group shows, so it can open the run's activity. */
  run?: string
  instance?: string
  /** The run is still in this Task: the group stays open between tools. */
  active?: boolean
  /** The Task ended blocked (stop.decided popped it with "fail"). */
  blocked?: boolean
  /** The first and the last recorded time of the group's steps, for its duration. */
  startedAt?: string
  endedAt?: string
  /** The open model step, while one is open. */
  now?: NowLine
}

export type Part =
  | { type: "text"; text: string; citations?: Citation[]; streaming?: boolean }
  | ToolPart
  /** One Task's steps; `saved` lists the artifacts the Task saved, shown even when collapsed. */
  | StepGroupPart
  | { type: "artifact"; view: ViewRef; note: string }
  | { type: "files"; files: ViewRef[] }
  /** Interrupts live in `SessionState.interrupts`; a message part only points at one. */
  | { type: "interrupt"; interruptId: string }
  | { type: "ui-spec"; spec: UiSpecNode }
  /** `impact`: the source.changed seq, so the notice can open the Change impact panel. */
  | { type: "notice"; tone: Status; text: string; impact?: number }

/** A Task in the run activity checklist: not started (a child its parent waits on), active, done, blocked, or ended with a run that did not complete. */
export type MilestoneState = "pending" | "active" | "done" | "blocked" | "stopped"

export interface ActivityTask {
  instance: string
  state: MilestoneState
  /** task.entered, and the pop (or run end) that closed it. */
  enteredAt?: string
  endedAt?: string
}

/** One model or tool step on the run's timeline, as step.started and step.completed recorded it. */
export interface ActivityStep {
  /** The step ID ("R-0001/scope/t01/c02"). */
  id: string
  instance: string
  kind: "model" | "tool"
  name: string
  state: "running" | "done" | "refused" | "error"
  startedAt?: string
  endedAt?: string
  durationMs?: number
  /** The tool's readable line (toolLines.ts), or the model step's plan ("Planned 2 calls"). */
  line?: ToolLine
  /** A refusal's or failure's code and message. */
  code?: string
  reason?: string
}

/** A run's activity: its Tasks (in the order they became known) and its steps (in order). */
export interface RunTimeline {
  run: string
  tasks: ActivityTask[]
  steps: ActivityStep[]
  /** The Task the run is in now (the thread's active group). */
  current?: string
  startedAt?: string
  endedAt?: string
}

export interface Message {
  id: string
  role: "user" | "agent" | "system"
  /** The user's name, or the agent label (from route.decided). */
  author: string
  /** ISO timestamp. */
  at: string
  parts: Part[]
  /** A message sent into an open run: its lane, and whether the run has read it yet. */
  lane?: Lane
  laneState?: "queued" | "consumed"
  /** Optimistic: shown before the stream confirms it (keyed by command ID). */
  pending?: boolean
}

export type InterruptKind = "input" | "choice" | "approval" | "budget" | "review" | "route"
export type InterruptState =
  | "open" | "submitting" | "resolved" | "resolved-elsewhere" | "voided" | "expired"
  | "granted" | "rejected" | "refused"

export interface Interrupt {
  /** "I-0002"; approvals "A-0003". */
  id: string
  runId?: string
  kind: InterruptKind
  state: InterruptState
  title: string
  detail?: string
  questions?: {
    id: string; text: string; options?: { key: string; label: string; hint?: string }[]
    selected?: string; freeText?: boolean
  }[]
  answer?: string
  decidedBy?: string
  refusal?: { code: string; message: string }
  action?: {
    tool: string; leavesSystem: boolean; facts: [string, string][]; payloadPreview?: string
    payloadView?: ViewRef; signature: string; expiresIn?: string
    /** The exact artifact versions the action acts on. */
    targets?: string[]
    /** Set once the action left the system (outbox completed). */
    delivered?: string
  }
  budget?: { used: string; limit: string; options: ("grant" | "finalize" | "stop")[]; dimension?: string; allowed?: number }
  /** `changes` is how many the card lists; `total` every change (ADR-P05 B3), `refBumps` the ref version bumps it counts instead of listing. */
  review?: { artifact: string; from: string; to: string; changes: number; total: number; truncated: boolean; refBumps: number; view?: ViewRef; cardHash?: string; old?: string; revision?: string }
}

export interface Run {
  id: string
  agent: string
  status: Status
  /** The chip text, e.g. "Running", "Waiting on you", "Stop requested". */
  label: string
  turns: string
  tokens: string
  elapsed: string
  /** The counts behind the strings: model turns (step.completed, kind model) and tokens from their usage. */
  turnCount?: number
  tokenCount?: number
  /** run.started and run.ended times (ISO), for a live elapsed clock. */
  startedAt?: string
  endedAt?: string
  plan?: { name: string; status: Status; note?: string }[]
  /** For a rebuild run: the runs it reworks. */
  forRuns?: string[]
  outcome?: string
  /** What the run is doing now (the last step still open), while it runs. */
  activity?: RunActivity
}

export type PanelMode = "closed" | "peek" | "pinned" | "fullscreen"
export interface PanelState { mode: PanelMode; tabs: ViewRef[]; active?: string; followAgent?: boolean }

/** M6: the stream connection, as the banner shows it. */
export type StreamState = "connecting" | "live" | "replaying" | "reconnecting" | "refetching"

export type Lane = "steer" | "follow_up" | "amend"

/** Everything the chat screen needs about one session. */
export interface SessionState {
  sessionId: string | null
  /** "idle" before any data; "ready" once the first synchronized marker landed. */
  phase: "idle" | "loading" | "ready" | "not_found" | "error"
  title: string
  /** The agent named for this session, if any (else the header says Auto-route). */
  agent?: string
  messages: Message[]
  /** All runs of the session, oldest first. The header shows the last open one. */
  runs: Run[]
  /** Open and closed interrupts by ID, so a card can update in place. */
  interrupts: Record<string, Interrupt>
  /** Inputs and artifacts the session knows, by view ID. */
  artifacts: ViewRef[]
  /** Minted excerpt spans by span ID (excerpts.minted), for the `[EX-0012]` chips in model text. */
  spans?: Record<string, SpanRef>
  /** Each run's milestone checklist and step timeline, by run ID (the Activity panel). */
  activity?: Record<string, RunTimeline>
  /** A view the agent suggested last; the panel opens it only under Follow agent. */
  suggestedView?: string
  stream: StreamState
  /** The last applied event seq (the SSE cursor). */
  cursor: number | null
  /** When the stream fails for good: the server's error code. */
  error?: { code: string; message: string }
}

// ---- commands the chat screen issues ------------------------------------------

export interface SendInput { text: string; lane?: Lane; agent?: string; files?: ViewRef[] }

export type InterruptAction =
  | { kind: "answer"; text?: string; answers?: Record<string, string>; agent?: string }
  | { kind: "skip" }
  | { kind: "approve"; signature: string }
  | { kind: "reject"; note?: string }
  | { kind: "grant" }
  | { kind: "finalize" }
  | { kind: "stop" }
  | { kind: "accept-review" }
  | { kind: "reject-review" }

/**
 * Commands the screen calls. Each returns when the server's receipt is accepted and
 * rejects with an `ApiError` (code shown inline) when refused. The effect arrives on the
 * stream, never from the promise.
 */
export interface SessionCommands {
  send(input: SendInput): Promise<void>
  act(interruptId: string, action: InterruptAction): Promise<void>
  stop(runId: string): Promise<void>
  /** Uploads files (attach or drop); reports per-file progress; resolves with what was stored. */
  upload?(files: File[], onProgress?: (p: UploadProgress[]) => void): Promise<UploadedFile[]>
}

export interface UploadProgress { path: string; loaded: number; total: number }

/** One file an upload stored, as the composer chip shows it. */
export interface UploadedFile {
  path: string
  view: ViewRef
  /** "changed" when the path existed with other bytes, "unchanged" for the same bytes. */
  change: "new" | "changed" | "unchanged"
  from?: number
  to: number
}

export interface SessionHandle {
  state: SessionState
  commands: SessionCommands
}

/** One row of the left rail and the sessions page. */
export interface SessionSummary {
  id: string
  title: string
  agent: string
  status: Status
  statusLabel: string
  age: string
  owner?: string
  /** The pending item, when the session waits on a person. */
  waiting?: { kind: string; id: string }
  archived?: boolean
  run?: string
  lastAt?: string
}
