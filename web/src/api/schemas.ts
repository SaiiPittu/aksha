// Wire shapes of the responses the app consumes, as Zod schemas. Each schema accepts the
// documented fields and tolerates extra ones; list endpoints accept either a bare array or
// an object holding the array, and normalise to the array.

import { z } from "zod"

export const Role = z.enum(["owner", "admin", "member", "viewer"])
export type Role = z.infer<typeof Role>

const named = z.union([z.string(), z.object({ name: z.string().nullish(), email: z.string().nullish() }).loose()])
  .transform((v) => (typeof v === "string" ? v : v.name ?? v.email ?? ""))

function listOf<T extends z.ZodType>(key: string, item: T) {
  return z.union([z.array(item), z.object({ [key]: z.array(item) }).loose()])
    .transform((v) => (Array.isArray(v) ? v : (v as Record<string, z.output<T>[]>)[key]))
}

// ---- auth ------------------------------------------------------------------------

export const AuthStatus = z.object({
  /** "trusted": a test or legacy server that trusts a user header; it behaves like accounts. */
  mode: z.enum(["local", "accounts", "trusted"]),
  guests: z.boolean().default(false),
  signup_open: z.boolean().default(false),
}).loose()
export type AuthStatus = z.infer<typeof AuthStatus>

export const User = z.object({
  id: z.string(),
  email: z.string().nullish(),
  name: z.string().nullish(),
}).loose()

export const Org = z.object({ id: z.string(), name: z.string() }).loose()

export const Me = z.object({
  user: User.nullish(),
  org: Org.nullish(),
  role: Role,
  csrf: z.string().nullish(),
  tenant: z.string(),
  is_guest: z.boolean().default(false),
  guest_expires_at: z.string().nullish(),
}).loose()
export type Me = z.infer<typeof Me>

/** Sign-in style responses: we only need the CSRF token; /auth/me is refetched after. */
export const SignedIn = z.object({ csrf: z.string().nullish() }).loose()

export const InviteState = z.enum(["valid", "expired", "revoked", "used"])
export type InviteState = z.infer<typeof InviteState>

export const InvitePreview = z.object({
  org: named.nullish().transform((v) => v ?? ""),
  inviter: named.nullish(),
  role: Role,
  email: z.string(),
  state: InviteState,
  expires_at: z.string().nullish(),
}).loose()
export type InvitePreview = z.infer<typeof InvitePreview>

// ---- org -------------------------------------------------------------------------

export const Member = z.object({
  id: z.string().optional(),
  user_id: z.string().optional(),
  email: z.string(),
  name: z.string().nullish(),
  role: Role,
  active: z.boolean().default(true),
  last_seen_at: z.string().nullish(),
  created_at: z.string().nullish(),
}).loose().transform((m) => ({ ...m, id: m.user_id ?? m.id ?? m.email }))
export type Member = z.output<typeof Member>
export const Members = listOf("members", Member)

export const Invite = z.object({
  id: z.string(),
  email: z.string(),
  role: Role,
  state: InviteState.or(z.string()).default("valid"),
  expires_at: z.string().nullish(),
  created_at: z.string().nullish(),
  invited_by: named.nullish(),
  token: z.string().nullish(),
  link: z.string().nullish(),
  url: z.string().nullish(),
}).loose()
export type Invite = z.output<typeof Invite>
export const Invites = listOf("invites", Invite)
/** POST /org/invites returns the created invites; resend returns one (bare or wrapped). */
export const OneInvite = z.union([Invite, z.object({ invite: Invite }).loose().transform((v) => v.invite)])

export const AuditEntry = z.object({
  id: z.union([z.string(), z.number()]).optional(),
  at: z.string(),
  /** The actor's user ID (names come from the members list). */
  actor: z.string().nullish(),
  action: z.string(),
  target: z.string().nullish(),
  detail: z.unknown().optional(),
  ip: z.string().nullish(),
}).loose()
export type AuditEntry = z.output<typeof AuditEntry>
export const AuditPage = z.union([
  z.array(AuditEntry).transform((entries) => ({ entries, next: undefined as string | undefined })),
  z.object({
    records: z.array(AuditEntry).optional(),
    entries: z.array(AuditEntry).optional(),
    next: z.union([z.string(), z.number()]).nullish(),
    before: z.union([z.string(), z.number()]).nullish(),
  }).loose().transform((v) => ({
    entries: v.records ?? v.entries ?? [],
    next: (v.next ?? undefined) === undefined ? undefined : String(v.next),
  })),
])

// ---- tokens ----------------------------------------------------------------------

export const ApiToken = z.object({
  id: z.string(),
  name: z.string(),
  created_at: z.string().nullish(),
  last_used_at: z.string().nullish(),
}).loose()
export type ApiToken = z.infer<typeof ApiToken>
export const ApiTokens = listOf("tokens", ApiToken)

/** POST /tokens: the secret appears once, as `token` (a string) or `secret`. */
export const CreatedToken = z.object({
  id: z.string().optional(),
  name: z.string().optional(),
  token: z.union([z.string(), ApiToken]).optional(),
  secret: z.string().optional(),
}).loose().transform((v) => ({
  id: v.id ?? (typeof v.token === "object" ? v.token.id : undefined),
  name: v.name ?? (typeof v.token === "object" ? v.token.name : undefined),
  secret: typeof v.token === "string" ? v.token : v.secret ?? "",
}))

// ---- runtime ---------------------------------------------------------------------

export const Receipt = z.object({
  command_id: z.string(),
  seq: z.number(),
  status: z.enum(["accepted", "refused"]),
  code: z.string().nullish(),
  replayed: z.boolean().default(false),
}).loose()
export type Receipt = z.infer<typeof Receipt>
export const ReceiptBody = z.object({ receipt: Receipt }).transform((v) => v.receipt)

export const Capabilities = z.record(z.string(), z.unknown())

// ---- session reads (the reads API) -------------------------------------------------

export const Freshness = z.enum(["current", "invalidated", "dirty", "current_by_cutoff"]).or(z.string())

export const SessionRow = z.object({
  session: z.string(),
  title: z.string().nullish(),
  agent: z.string().nullish(),
  started_at: z.string().nullish(),
  last_at: z.string().nullish(),
  status: z.string().default("idle"),
  waiting: z.object({ kind: z.string(), id: z.string() }).loose().nullish(),
  run: z.string().nullish(),
  runs: z.number().nullish(),
  archived: z.boolean().default(false),
}).loose()
export type SessionRow = z.output<typeof SessionRow>
export const Sessions = listOf("sessions", SessionRow)
export const OneSession = z.union([z.object({ session: SessionRow }).loose().transform((v) => v.session), SessionRow])

/** A pending item as GET /sessions/{s} reports it (`waiting_on[]`). */
export const Waiting = z.object({
  interrupt_id: z.string().nullish(),
  kind: z.string(),
  label: z.string().nullish(),
  questions: z.array(z.union([z.tuple([z.string(), z.string()]), z.object({ id: z.string(), text: z.string() }).loose()])).nullish(),
  options: z.array(z.string()).nullish(),
  approval_id: z.string().nullish(),
  signature: z.string().nullish(),
  tool: z.string().nullish(),
  facts: z.union([z.array(z.tuple([z.string(), z.unknown()])), z.record(z.string(), z.unknown())]).nullish(),
}).loose()
export type Waiting = z.output<typeof Waiting>

const RunStatus = z.object({ run: z.string(), agent: z.string().nullish(), state: z.string(), outcome: z.string().nullish() }).loose()

export const SessionStatus = z.object({
  session: z.string(),
  run: RunStatus.nullish(),
  waiting_on: z.array(Waiting).default([]),
  seq: z.number().nullish(),
}).loose()
export type SessionStatus = z.output<typeof SessionStatus>

export const ArtifactRow = z.object({
  ref: z.string(),
  kind: z.string(),
  key: z.string().nullish(),
  version: z.number(),
  versions: z.array(z.number()).default([]),
  current: z.boolean().nullish(),
  freshness: Freshness.nullish(),
  run: z.string().nullish(),
  session: z.string().nullish(),
  saved_at: z.string().nullish(),
  media_type: z.string().nullish(),
  size: z.number().nullish(),
}).loose()
export type ArtifactRow = z.output<typeof ArtifactRow>
export const Artifacts = listOf("artifacts", ArtifactRow)

export const ArtifactDetail = ArtifactRow.extend({
  content: z.unknown(),
  writer: z.object({ agent: z.string().nullish(), task_path: z.string().nullish() }).loose().nullish(),
  reads: z.array(z.object({ id: z.string(), kind: z.string().nullish(), version: z.string().nullish() }).loose()).default([]),
  primary_inputs: z.array(z.string()).default([]),
  citations: z.array(z.object({
    n: z.number().nullish(), pointer: z.string().nullish(), quote: z.string().nullish(), target: z.string().nullish(),
    record_id: z.string().nullish(), form: z.string().nullish(), path: z.string().nullish(),
    source: z.string().nullish(), version: z.string().nullish(), start: z.number().nullish(), end: z.number().nullish(),
  }).loose()).default([]),
  /** The kind's view spec expanded on the server (ADR-P33): blocks of the shell's vocabulary
   *  (app/views/document/types.ts) plus `other_fields`. Absent for a kind with no spec, and
   *  from an older server; the shell's generic expander then reads the content. */
  document: z.array(z.object({ type: z.string() }).loose()).nullish(),
  document_title: z.string().nullish(),
}).loose()
export type ArtifactDetail = z.output<typeof ArtifactDetail>

export const ArtifactDiff = z.object({
  before: z.unknown(),
  after: z.unknown(),
  changes: z.array(z.object({ pointer: z.string().nullish(), op: z.string(), before: z.unknown(), after: z.unknown() }).loose()).default([]),
}).loose()
export type ArtifactDiff = z.output<typeof ArtifactDiff>

export const Lineage = z.object({
  nodes: z.array(z.object({ id: z.string(), type: z.string().default("artifact"), label: z.string().nullish(), freshness: Freshness.nullish() }).loose()).default([]),
  edges: z.array(z.object({ from: z.string(), to: z.string() }).loose()).default([]),
}).loose()
export type Lineage = z.output<typeof Lineage>

export const DocumentRow = z.object({
  doc_key: z.string(),
  path: z.string(),
  name: z.string().nullish(),
  version: z.number().default(1),
  versions: z.array(z.number()).default([]),
  media_type: z.string().nullish(),
  size: z.number().nullish(),
  stored_at: z.string().nullish(),
  origin: z.string().nullish(),
  /** In an upload's response: new, changed or unchanged. */
  change: z.string().nullish(),
  status: z.string().nullish(),
  freshness: Freshness.nullish(),
}).loose()
export type DocumentRow = z.output<typeof DocumentRow>
export const Documents = listOf("documents", DocumentRow)

/** POST /inputs/upload: the receipt plus what this upload stored. */
export const UploadResponse = z.object({ receipt: Receipt, documents: z.array(DocumentRow).default([]) }).loose()
export type UploadResponse = z.output<typeof UploadResponse>

// ---- the artifact graph and change impact (contract: design/change-impact 01-shapes) --------

/**
 * GET /graph: input records, artifact versions and recorded queries, edges from the thing read
 * to the reader. A `query` node (id `query:<text>@vN`) is a search or listing whose hits a
 * re-run changed: the path a change took to a reader that cites nothing. It is not openable.
 */
export const GraphNode = z.object({
  id: z.string(),
  type: z.string().default("artifact"),
  /** A record node's record id (`input/a.csv`), without its version. */
  record: z.string().nullish(),
  /** A query node's query text. */
  query: z.string().nullish(),
  label: z.string().nullish(),
  version: z.number().nullish(),
  kind: z.string().nullish(),
  key: z.string().nullish(),
  doc_key: z.string().nullish(),
  run: z.string().nullish(),
  changed: z.boolean().nullish(),
  freshness: Freshness.nullish(),
  latest: z.boolean().nullish(),
  pending_revision: z.string().nullish(),
}).loose()
export type GraphNode = z.output<typeof GraphNode>

export const GraphEdge = z.object({
  from: z.string(),
  to: z.string(),
  type: z.string().default("read"),
  detail: z.object({ span: z.string().nullish(), pointer: z.string().nullish(), strength: z.string().nullish() }).loose().nullish(),
}).loose()
export type GraphEdge = z.output<typeof GraphEdge>

export const Graph = z.object({
  as_of_seq: z.number().nullish(),
  nodes: z.array(GraphNode).default([]),
  edges: z.array(GraphEdge).default([]),
}).loose()
export type Graph = z.output<typeof Graph>

const ImpactWhy = z.object({
  via: z.string(),
  /** A short phrase: `cited span`, `cites nothing, so read-keyed`, `moved`, `gone`, … */
  reason: z.string().nullish(),
  record: z.string().nullish(),
  query: z.string().nullish(),
  span: z.string().nullish(),
  quote_before: z.string().nullish(),
  quote_after: z.string().nullish(),
  through: z.string().nullish(),
  /** For a read of an artifact version: the version it moved to. */
  now: z.string().nullish(),
}).loose()

/** GET /impact: one change (an input change set or an applied correction) and what it did. */
export const Impact = z.object({
  as_of_seq: z.number().nullish(),
  change: z.object({
    kind: z.string(),
    seq: z.number().nullish(),
    end_seq: z.number().nullish(),
    id: z.string().nullish(),
    at: z.string().nullish(),
    records: z.array(z.object({
      id: z.string(),
      /** `record` (an input) or `artifact` (an artifact correction: `id` is the slot). */
      kind: z.string().default("record"),
      from: z.number().nullish(),
      to: z.number().nullish(),
      doc_key: z.string().nullish(),
      gone: z.boolean().default(false),
      spans: z.object({ kept: z.number().default(0), changed: z.number().default(0), gone: z.number().default(0) }).loose().nullish(),
    }).loose()).default([]),
    /** The recorded searches the change re-ran, and those whose hits changed. */
    queries: z.object({ rerun: z.number().default(0), changed: z.array(z.string()).default([]) }).loose().nullish(),
  }).loose(),
  stale: z.array(z.object({
    ref: z.string(),
    freshness: Freshness.nullish(),
    why: z.array(ImpactWhy).default([]),
    rebuilt_as: z.string().nullish(),
    status: z.string().nullish(),
  }).loose()).default([]),
  kept: z.array(z.object({ ref: z.string(), why: z.string(), detail: z.string().nullish() }).loose()).default([]),
  plan: z.array(z.object({
    run: z.string(), agent: z.string().nullish(), for_runs: z.array(z.string()).default([]), reworks: z.array(z.string()).default([]), state: z.string().nullish(),
  }).loose()).default([]),
  counts: z.object({
    rebuilt: z.number().default(0),
    kept: z.number().default(0),
    if_keyed_on_every_read: z.number().nullish(),
    reviews_open: z.number().default(0),
    approvals_waiting: z.number().default(0),
    /** Stale = invalidated (read or cited the change) + downstream (built from those). */
    stale: z.number().nullish(),
    invalidated: z.number().nullish(),
    downstream: z.number().nullish(),
  }).loose().default({ rebuilt: 0, kept: 0, reviews_open: 0, approvals_waiting: 0 }),
}).loose()
export type Impact = z.output<typeof Impact>

// ---- corrections (GET /corrections, GET /corrections/{id}) ------------------------------
// The shapes of the change-impact contract (01-shapes, with PR A's additions of 3 Dec 2026).

export const CorrectionState = z.enum(["proposed", "approved", "rejected", "applied", "failed"]).or(z.string())

export const CorrectionTarget = z.object({
  kind: z.enum(["record", "artifact"]).or(z.string()),
  /** A record ID (`input/notes/a.md`) or the artifact version proposed against (`research.needs@v1`). */
  id: z.string(),
  pointer: z.string().nullish(),
  /** The source system of a record that lives outside Aksha (an outbox correction); else null. */
  source: z.string().nullish(),
}).loose()
export type CorrectionTarget = z.output<typeof CorrectionTarget>

export const CorrectionRow = z.object({
  id: z.string(),
  state: CorrectionState,
  target: CorrectionTarget,
  /** How it applies: an uploaded file's new version, an outbox write, or a new artifact version. */
  route: z.enum(["upload", "outbox", "artifact"]).or(z.string()).nullish(),
  old_value: z.unknown().optional(),
  new_value: z.unknown().optional(),
  /** The statements that say why. */
  evidence: z.array(z.string()).default([]),
  /** What supports it (`ProposeCorrection.cites`); `cite` is the first. */
  cite: z.string().nullish(),
  cites: z.array(z.string()).default([]),
  reason: z.string().nullish(),
  proposed_by: z.string().nullish(),
  /** The domain owner's role: `person`, or a role the server names (`DecideCorrection.by`). */
  owner_role: z.string().default("person"),
  decided_by: z.string().nullish(),
  /** The decider's note (a rejection's reason). */
  note: z.string().nullish(),
  proposed_at: z.string().nullish(),
  decided_at: z.string().nullish(),
  /** Once applied: the change's seq (`GET /impact?correction=` names the correction instead). */
  impact_seq: z.number().nullish(),
}).loose()
export type CorrectionRow = z.output<typeof CorrectionRow>
export const Corrections = listOf("corrections", CorrectionRow)

export const Replacement = z.object({
  old: z.string(),
  new: z.string().nullish(),
  state: z.enum(["replaced", "waiting", "pending", "current"]).or(z.string()).nullish(),
  /** The replacement's reads that name the corrected input or another reopened output. */
  lineage: z.array(z.string()).default([]),
}).loose()

export const CorrectionDetail = CorrectionRow.extend({
  reopened: z.array(z.string()).default([]),
  replacements: z.array(Replacement).default([]),
}).loose()
export type CorrectionDetail = z.output<typeof CorrectionDetail>
export const OneCorrection = CorrectionDetail
