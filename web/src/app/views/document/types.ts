// The block document: a small, closed vocabulary the shell renders for any artifact.
// Content becomes blocks through the generic expander (generic.ts), or through a per-kind
// view spec the server expands (ADR-P33), which sends the same blocks. Every text field is
// plain text: no block renders Markdown or HTML from content, and nothing is auto-linked.

import type { ArtifactCitation } from "@/features/session/types"

export type Tone = "info" | "warn" | "danger" | "success" | "muted"

/** The source behind a value, as the content states it. */
export interface Cite {
  type: "cite"
  /** The Citations tab number when the cite is bound to this version. */
  n?: number
  form: "span" | "artifact" | "file" | "statement"
  quote?: string
  /** The span id (`EX-0012`) or the statement id. */
  target?: string
  /** The record the span came from: an input path (`input/notes/a.md`) or a web page (`web/host/path`). */
  recordId?: string
  artifact?: string
  path?: string
  file?: string
  /** The cited value, marked inside the quote on hover. */
  highlight?: string
  /** What the content says about the source: its label (fact, vendor claim), the passage, page and date. */
  label?: string
  passage?: string
  page?: string
  date?: string
}

export type Inline =
  | { type: "text"; text: string; strong?: boolean; muted?: boolean; mono?: boolean; /** Starts a new line (stacked entries in a cell). */ newline?: boolean }
  | { type: "pill"; text: string; tone?: Tone; icon?: string }
  | Cite
  | { type: "ref"; ref: string; label?: string }
  | { type: "file"; path: string }
  | { type: "date"; iso: string; relative?: boolean }

export type Status = "complete" | "missing" | "needs_counsel_confirmation" | "not_checked"

export interface DocHeaderBlock {
  type: "doc_header"; title: string; subtitle?: string; kind: string; ref?: string; version?: string; versions?: number
  freshness?: string; writer?: { agent?: string; task_path?: string }; saved_at?: string; run?: string
}
/** A block's (or a row's) `pointer` is the JSON pointer of the content value it shows, so a
 *  person can propose a correction to exactly that value. Absent where a block shows no one
 *  value (a summary, a count, a cite). Never rendered as text. */
export type Pointer = string

export interface HeadingBlock { type: "heading"; text: string; level: 2 | 3; count?: number }
export interface ParagraphBlock { type: "paragraph"; text: Inline[]; tone?: "normal" | "muted"; pointer?: Pointer }
export interface PullQuoteBlock { type: "pull_quote"; text: string; cite?: Inline[]; pill?: Inline; pointer?: Pointer }
export interface PropertiesBlock { type: "properties"; rows: { label: string; value: Inline[]; provenance?: Inline[]; pointer?: Pointer }[] }
export interface StatStripBlock { type: "stat_strip"; items: { label: string; value: string; tone?: Tone }[] }
export interface ProgressBlock { type: "progress"; segments: { label: string; count: number; tone: Tone }[] }
export interface CalloutBlock { type: "callout"; tone: Tone; title: string; body?: Block[]; icon?: string }
export interface ListBlock { type: "list"; items: Inline[][]; ordered?: boolean; checklist?: boolean; /** One per item (undefined: no one value). */ pointers?: (Pointer | undefined)[] }
export interface FieldListBlock {
  type: "field_list"
  fields: { label: string; value: Inline[]; blocks?: Block[]; status?: string; required?: boolean; note?: Inline[]; source?: Inline[]; pointer?: Pointer }[]
}
export interface TableBlock {
  type: "table"
  columns: { id: string; label: string; sticky?: boolean; width?: string }[]
  rows: { cells: Record<string, Inline[]>; href?: string; /** Column id → the pointer of that cell's value. */ pointers?: Record<string, Pointer> }[]
  caption?: string
  narrow: "cards" | "scroll"
}
export interface CardsBlock { type: "cards"; items: { title: Inline[]; meta?: Inline[]; body: Block[]; href?: string; /** The title's value. */ pointer?: Pointer }[]; layout: "gallery" | "list" }
export interface QuoteListBlock { type: "quote_list"; quotes: { text: string; meta?: string[]; cite?: Cite }[]; show: number }
export interface ClaimBlock {
  type: "claim"; text: string; label: "fact" | "inference" | string; evidence: Cite[]
  /** The finding's id, when it has one; anything else it carries (a test's threshold, priority). */
  id?: string; details?: Block[]; pointer?: Pointer
}
export interface EntryLineBlock {
  type: "entry_line"; value: string; label?: string; date?: string; page?: string; cite?: Cite; from_artifact?: string
  /** A short muted line under the value (a price's item and terms). */
  note?: string; pointer?: Pointer
}
export interface UnknownBlock {
  type: "unknown"; question: string; reason?: string; cite?: Cite
  /** The records looked in before saying "not found", shown by host and path. */
  checked?: string[]
  /** Any other fields the unknown carries. */
  extra?: Inline[]; pointer?: Pointer
}
export interface AbsenceBlock { type: "absence"; statement: string; scope?: string; /** Adds that not found is not new (a novelty search). */ not_new?: boolean }
export interface TimelineBlock { type: "timeline"; events: { date: string; label: string; tone?: Tone; detail?: string; pointer?: Pointer }[] }
export interface StateGridBlock {
  type: "state_grid"
  rows: { id: string; label: string }[]
  cols: { id: string; label: string; starred?: boolean }[]
  cells: Record<string, Record<string, { state: string; detail?: Block[]; pointer?: Pointer }>>
  legend?: boolean
  row_flag?: string
}
export interface DiffSummaryBlock {
  type: "diff_summary"
  reasons: { label: string; from: string; to: string; href?: string }[]
  ref_bumps: number
  groups: { title: string; changes: { label: string; old: Inline[]; new: Inline[] }[] }[]
  truncated?: { shown: number; total: number }
}
export interface SectionBlock { type: "section"; title: string; collapsed?: boolean; count?: number; children: Block[] }
export interface RawHintBlock { type: "raw_hint"; pointer: string }

export type Block =
  | DocHeaderBlock | HeadingBlock | ParagraphBlock | PullQuoteBlock | PropertiesBlock | StatStripBlock | ProgressBlock
  | CalloutBlock | ListBlock | FieldListBlock | TableBlock | CardsBlock | QuoteListBlock | ClaimBlock | EntryLineBlock
  | UnknownBlock | AbsenceBlock | TimelineBlock | StateGridBlock | DiffSummaryBlock | SectionBlock | RawHintBlock

export type BlockType = Block["type"]

/** Sent by the server only, never rendered as is: the top-level keys of the content the view
 *  spec left unbound, which the shell renders with the generic expander (server.ts). */
export interface OtherFieldsBlock { type: "other_fields"; pointers: string[] }

/** A block of the server's `document`: the vocabulary above, or `other_fields`. */
export type ServerBlock = Block | OtherFieldsBlock

/** What the expander knows about the artifact beside its content (the read response). */
export interface ArtifactMeta {
  kind: string
  key?: string
  ref?: string
  version?: number
  versions?: number
  freshness?: string
  writer?: { agent?: string; task_path?: string }
  savedAt?: string
  run?: string
  /** Bound citations: content pointer → number and source record. */
  citations?: (ArtifactCitation & { n: number })[]
}
