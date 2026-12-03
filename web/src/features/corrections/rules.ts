// Corrections (ADR-P05 C1) as the web app proposes and decides them: pure rules, no I/O.
//
// A correction names one target: a source record (its full new text) or an artifact value at
// a JSON pointer. It carries at least one piece of evidence and, optionally, what supports it.
// The domain owner decides it under their role: `person` (anyone who may command) by default,
// or a role the server configures, which only an Admin or the Owner may act as (the HTTP
// server's rule for `DecideCorrection.by`).

import type { ProposeCorrectionArgs, Role } from "@/api"
import type { Status } from "@/features/session/types"

/** What a proposal corrects: an artifact value (exact version and pointer) or a whole record. */
export type CorrectionTargetRef =
  | { kind: "artifact"; ref: string; pointer: string; label?: string }
  | { kind: "record"; id: string; label?: string }

/** The target as `ProposeCorrection.target` takes it: `kind/key@vN#/pointer`, or the record ID. */
export function targetText(t: CorrectionTargetRef): string {
  return t.kind === "artifact" ? `${t.ref}#${t.pointer}` : t.id
}

/** An uploaded input's record ID: its path under the inputs collection. */
export const recordId = (path: string) => (path.startsWith("input/") ? path : `input/${path.replace(/^\/+/, "")}`)

export type ValueMode = "text" | "json"

export interface ProposalForm {
  mode: ValueMode
  value: string
  evidence: string[]
  cite: string
}

export interface ProposalErrors { value?: string; evidence?: string; cite?: string }

/** The form's starting state for a value the target holds now. */
export function initialForm(t: CorrectionTargetRef, current: unknown): ProposalForm {
  const text = t.kind === "record" || typeof current === "string"
  return {
    mode: text ? "text" : "json",
    value: typeof current === "string" ? current : current === undefined ? "" : JSON.stringify(current, null, 2),
    evidence: [""],
    cite: "",
  }
}

/** The new value the form holds, or why it holds none. A record takes text only. */
export function parseValue(t: CorrectionTargetRef, f: Pick<ProposalForm, "mode" | "value">): { ok: true; value: unknown } | { ok: false; error: string } {
  if (t.kind === "record" || f.mode === "text") return { ok: true, value: f.value }
  if (!f.value.trim()) return { ok: false, error: "Enter a JSON value (a string goes in quotes)." }
  try { return { ok: true, value: JSON.parse(f.value) } } catch (e) { return { ok: false, error: `Not valid JSON: ${(e as Error).message}` } }
}

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b)

/** What stops the form from being sent; empty when it can be. */
export function validate(t: CorrectionTargetRef, f: ProposalForm, current: unknown): ProposalErrors {
  const errors: ProposalErrors = {}
  const v = parseValue(t, f)
  if (!v.ok) errors.value = v.error
  // A record correction replaces the whole file, so empty text would propose wiping it (easy to
  // do by accident when the current text could not be loaded and the form opened blank).
  else if (t.kind === "record" && typeof v.value === "string" && !v.value.trim())
    errors.value = "A record correction replaces the whole file: give its full new text."
  else if (current !== undefined && same(v.value, current)) errors.value = "This is the value it holds now. Change it to propose a correction."
  if (!f.evidence.some((e) => e.trim())) errors.evidence = "Say why the value is wrong: at least one piece of evidence."
  if (/\s/.test(f.cite.trim())) errors.cite = "A citation is one record ID or output ref, without spaces."
  return errors
}

export const isValid = (e: ProposalErrors) => !e.value && !e.evidence && !e.cite

/** `ProposeCorrection`'s args for a valid form (call `validate` first). */
export function proposalArgs(t: CorrectionTargetRef, f: ProposalForm): ProposeCorrectionArgs {
  const v = parseValue(t, f)
  if (!v.ok) throw new Error(v.error)
  const cite = f.cite.trim()
  return {
    target: targetText(t),
    value: v.value,
    evidence: f.evidence.map((e) => e.trim()).filter(Boolean),
    ...(cite ? { cites: [cite] } : {}),
  }
}

// ---- who decides ----------------------------------------------------------------------------

const RANK: Record<Role, number> = { viewer: 0, member: 1, admin: 2, owner: 3 }
/** A `by` that names someone, never a role (the server refuses it as a decider). */
const IDENTITY = /^(user:|agent:|g-|u-)/

/** Whether a principal with `role` may decide a correction whose domain owner is `ownerRole`. */
export function mayDecideAs(role: Role, ownerRole: string): boolean {
  if (!ownerRole || ownerRole === "local" || IDENTITY.test(ownerRole)) return false
  if (ownerRole === "person") return RANK[role] >= RANK.member
  return RANK[role] >= RANK.admin
}

/** The owner role as a person reads it. */
export const ownerName = (role: string) => (role === "person" ? "Any member (person)" : `${role} (an Admin or the Owner acts as it)`)

/** What a correction changes, in one line: a record's new text by its size, a value as old → new. */
export function changeLine(c: { target: { kind: string }; old_value?: unknown; new_value?: unknown }): { old?: string; new: string } {
  if (c.target.kind === "record") {
    const lines = typeof c.new_value === "string" ? c.new_value.split("\n").filter((l, i, a) => l || i < a.length - 1).length : 0
    return { new: `New text, ${lines} line${lines === 1 ? "" : "s"}` }
  }
  return { old: valueText(c.old_value, 40), new: valueText(c.new_value, 80) }
}

// ---- how a state reads -----------------------------------------------------------------------

export const STATE: Record<string, { label: string; status: Status }> = {
  proposed: { label: "Waiting for the owner", status: "wait" },
  approved: { label: "Approved, applying", status: "run" },
  applied: { label: "Applied", status: "ok" },
  rejected: { label: "Rejected", status: "idle" },
  failed: { label: "Failed to apply", status: "bad" },
}
export const stateOf = (s: string) => STATE[s] ?? { label: s, status: "idle" as Status }

/** A value as short text for a list or a card: a string as is, anything else as compact JSON. */
export function valueText(v: unknown, max = 160): string {
  const s = v === undefined ? "" : typeof v === "string" ? v : JSON.stringify(v)
  return s.length > max ? `${s.slice(0, max - 1)}…` : s
}

/** The target as a person reads it: `research.needs@v1 › needs › 1 › phrase`, or the record. */
export function targetLabel(t: { kind: string; id: string; pointer?: string | null }): string {
  if (!t.pointer) return t.id
  const parts = t.pointer.split("/").slice(1).map((k) => (/^\d+$/.test(k) ? String(Number(k) + 1) : k.replace(/~1/g, "/").replace(/~0/g, "~")))
  return `${t.id} › ${parts.join(" › ")}`
}

/** The value at a JSON pointer in `root`, or undefined when nothing is there. */
export function valueAt(root: unknown, pointer: string): unknown {
  let here = root
  for (const raw of pointer.split("/").slice(1)) {
    const k = raw.replace(/~1/g, "/").replace(/~0/g, "~")
    if (Array.isArray(here)) here = here[Number(k)]
    else if (here && typeof here === "object" && Object.prototype.hasOwnProperty.call(here, k)) here = (here as Record<string, unknown>)[k]
    else return undefined
  }
  return here
}
