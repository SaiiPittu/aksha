// Corrections in the web app: the list (`/corrections`), one correction (`/corrections/:id`),
// the domain owner's Approve and Reject, and the proposals in Waiting on you. The web form of
// `aksha corrections`, read from GET /corrections and GET /corrections/{id}.

import { useState, type ReactNode } from "react"
import { Link, useParams } from "react-router"
import { ArrowUpRight, PencilLine, Radar } from "lucide-react"
import { useQueryClient } from "@tanstack/react-query"
import { endpoints, isApiError, keys, useCorrection, useCorrections, type CorrectionDetail, type CorrectionRow } from "@/api"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Spinner } from "@/components/ui/spinner"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { ErrorNote } from "@/app/shell/ErrorNote"
import { StatusChip } from "@/app/shell/Status"
import { ViewPanel } from "@/app/panel/ViewPanel"
import { rendersKind } from "@/app/views/ViewRenderer"
import { DeciderNames, useNameOf } from "@/app/chat/deciders"
import { canCommand, useViewer } from "@/features/auth/principal"
import { impactView } from "@/features/corrections/impact"
import { changeLine, mayDecideAs, ownerName, stateOf, targetLabel, valueText } from "@/features/corrections/rules"
import { artifactView } from "@/features/session/reducer"
import type { PanelState, ViewRef } from "@/features/session/types"
import { cn } from "@/lib/utils"
import { FilterTabs, PageBody, PageEmpty, PageHeader, fmtWhen, td, th, tr } from "@/app/pages/common"

const link = (id: string) => `/corrections/${encodeURIComponent(id)}`

/** A server without the corrections reads answers 404: say so instead of an error. */
const notServed = (e: unknown) => isApiError(e) && e.status === 404

export function CorrectionState({ state }: { state: string }) {
  const s = stateOf(state)
  return <StatusChip status={s.status}>{s.label}</StatusChip>
}

// ---- deciding ------------------------------------------------------------------------------

/** Approve and Reject for the domain owner; `by` is the owner's role the correction names. */
export function DecideActions({ c, compact }: { c: CorrectionRow; compact?: boolean }) {
  const qc = useQueryClient()
  const [pending, setPending] = useState<"approve" | "reject">()
  const [error, setError] = useState<unknown>()
  const [rejecting, setRejecting] = useState(false)
  const [note, setNote] = useState("")
  const decide = async (approve: boolean) => {
    if (pending) return
    setPending(approve ? "approve" : "reject"); setError(undefined)
    try {
      await endpoints.commands.decideCorrection(c.id, approve, c.owner_role, approve ? undefined : note.trim() || undefined).send()
      setRejecting(false)
      await qc.invalidateQueries({ queryKey: keys.corrections })
    } catch (e) { setError(e) } finally { setPending(undefined) }
  }
  return (
    <div className={cn("flex flex-col gap-2", compact ? "items-end" : "items-start")}>
      <div className={cn("flex items-center gap-2", compact ? "flex-nowrap" : "flex-wrap")}>
        {rejecting ? <>
          <Input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Why (optional)" aria-label={`Rejection note for ${c.id}`}
            className="h-8 w-56 text-[13px]" autoFocus />
          <Button size="sm" variant="ghost" onClick={() => setRejecting(false)}>Cancel</Button>
          <Button size="sm" variant="outline" className="text-status-bad" disabled={!!pending} onClick={() => decide(false)}>
            {pending === "reject" && <Spinner className="size-3.5" />}Reject
          </Button>
        </> : <>
          <Button size="sm" variant="ghost" disabled={!!pending} onClick={() => setRejecting(true)} aria-label={`Reject ${c.id}`}>Reject</Button>
          <Button size="sm" disabled={!!pending} onClick={() => decide(true)} aria-label={`Approve ${c.id}`}>
            {pending === "approve" && <Spinner className="size-3.5" />}Approve
          </Button>
        </>}
      </div>
      {error ? <ErrorNote error={error} className="max-w-md text-left" /> : null}
    </div>
  )
}

/** "See the impact": opens the impact panel for an applied correction, when this build has it. */
function ImpactButton({ c, onOpen }: { c: CorrectionRow; onOpen: (v: ViewRef) => void }) {
  if (c.state !== "applied") return null
  const ready = rendersKind("impact")
  const button = (
    <Button size="sm" variant="outline" disabled={!ready} onClick={() => onOpen(impactView({ correction: c.id }))} aria-label={`See the impact of ${c.id}`}>
      <Radar className="size-3.5" />See the impact
    </Button>
  )
  if (ready) return button
  return (
    <Tooltip>
      {/* A disabled button gets no pointer events: the span carries the tooltip and the focus. */}
      <TooltipTrigger asChild><span tabIndex={0} className="inline-flex rounded-md focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none">{button}</span></TooltipTrigger>
      <TooltipContent side="bottom">The impact view is not in this version of the app yet.</TooltipContent>
    </Tooltip>
  )
}

// ---- Waiting on you --------------------------------------------------------------------------

/** The proposals this viewer decides, as rows of the inbox table (nothing when there are none). */
export function useCorrectionsWaiting(): CorrectionRow[] {
  const viewer = useViewer()
  const q = useCorrections(canCommand(viewer.role))
  return (q.data ?? []).filter((c) => c.state === "proposed" && mayDecideAs(viewer.role, c.owner_role))
}

export function InboxCorrectionRows({ items }: { items: CorrectionRow[] }) {
  return <>{items.map((c) => (
    <tr key={c.id} className={tr} data-correction-id={c.id}>
      <td className={td}><StatusChip status="wait">Correction</StatusChip></td>
      <td className={`${td} max-w-0 w-full`}>
        <div className="truncate font-medium" title={`${targetLabel(c.target)}: ${valueText(c.new_value, 400)}`}>
          {c.target.kind === "record" ? `Replace the text of ${c.target.id} (${changeLine(c).new.toLowerCase()})` : `Correct ${targetLabel(c.target)} to “${valueText(c.new_value, 80)}”`}
        </div>
        <div className="truncate text-[12px] text-muted-foreground">{c.evidence.join(" · ")}</div>
      </td>
      <td className={`${td} font-mono text-[12px] whitespace-nowrap text-muted-foreground`}><Link to={link(c.id)} className="hover:underline">{c.id}</Link></td>
      <td className={`${td} text-right whitespace-nowrap`}><DecideActions c={c} compact /></td>
    </tr>
  ))}</>
}

// ---- the list --------------------------------------------------------------------------------

type Filter = "all" | "proposed" | "applied" | "rejected" | "failed"

function Layout({ title, sub, actions, children, panel, setPanel }: {
  title: string; sub?: ReactNode; actions?: ReactNode; children: ReactNode; panel: PanelState; setPanel: (f: (p: PanelState) => PanelState) => void
}) {
  return <DeciderNames>
    <PageHeader title={title} sub={sub}>{actions}</PageHeader>
    <div className="relative flex min-h-0 flex-1">
      <PageBody className="min-w-0">{children}</PageBody>
      <ViewPanel panel={panel} onClose={() => setPanel((p) => ({ ...p, mode: "closed" }))} />
    </div>
  </DeciderNames>
}

const usePanel = () => {
  const [panel, setPanel] = useState<PanelState>({ mode: "closed", tabs: [] })
  const open = (v: ViewRef) => setPanel((p) => ({ mode: p.mode === "closed" ? "pinned" : p.mode, tabs: p.tabs.some((t) => t.id === v.id) ? p.tabs : [...p.tabs, v], active: v.id }))
  return { panel, setPanel, open }
}

export function CorrectionsPage() {
  const q = useCorrections()
  const [filter, setFilter] = useState<Filter>("all")
  const { panel, setPanel, open } = usePanel()
  const all = q.data ?? []
  const count = (s: string) => all.filter((c) => c.state === s).length
  const shown = filter === "all" ? all : all.filter((c) => c.state === filter)
  return (
    <Layout title="Corrections" sub="Values people proposed to correct, who decides them, and what each changed" panel={panel} setPanel={setPanel}>
      {notServed(q.error)
        ? <PageEmpty icon={PencilLine} title="This server does not list corrections" body="Corrections are proposed and decided from the terminal with `aksha correct` and `aksha corrections` until the server adds these reads." />
        : <>
          <div className="mb-4 flex flex-wrap items-center gap-3">
            <FilterTabs<Filter> value={filter} onChange={setFilter} items={[
              { key: "all", label: "All", count: all.length },
              { key: "proposed", label: "Waiting", count: count("proposed"), tone: "text-status-wait" },
              { key: "applied", label: "Applied", count: count("applied") },
              { key: "rejected", label: "Rejected", count: count("rejected") },
              ...(count("failed") ? [{ key: "failed" as const, label: "Failed", count: count("failed"), tone: "text-status-bad" }] : []),
            ]} />
          </div>
          {q.error ? <ErrorNote error={q.error} /> : null}
          {q.isLoading ? <Spinner className="size-4 text-muted-foreground" /> : shown.length === 0
            ? <PageEmpty icon={PencilLine} title={filter === "all" ? "No corrections yet" : "None here"}
              body="Hover a value in a rendered output (or focus it with Tab) and choose Propose a correction. Input files take one from the Files page." />
            : (
              <div className="overflow-hidden rounded-lg border">
                <table className="w-full">
                  <thead className="border-b bg-muted/40"><tr>
                    <th className={th}>ID</th><th className={th}>State</th><th className={th}>What changes</th><th className={th}>Decides</th><th className={th}>Proposed</th><th className={th} />
                  </tr></thead>
                  <tbody>{shown.map((c) => <ListRow key={c.id} c={c} onOpen={open} />)}</tbody>
                </table>
              </div>
            )}
        </>}
    </Layout>
  )
}

function ListRow({ c, onOpen }: { c: CorrectionRow; onOpen: (v: ViewRef) => void }) {
  return (
    <tr className={tr} data-correction-id={c.id} data-correction-state={c.state}>
      <td className={`${td} font-mono text-[12.5px] whitespace-nowrap`}><Link to={link(c.id)} className="font-medium hover:underline">{c.id}</Link></td>
      <td className={td}><CorrectionState state={c.state} /></td>
      <td className={`${td} max-w-0 w-full`}>
        <div className="truncate font-mono text-[12px] text-muted-foreground" title={targetLabel(c.target)}>{targetLabel(c.target)}</div>
        <div className="truncate" title={valueText(c.new_value, 400)}>
          {changeLine(c).old !== undefined && <>
            <span className="text-muted-foreground line-through decoration-muted-foreground/50">{changeLine(c).old}</span>
            <span className="mx-1.5 text-muted-foreground" aria-label="becomes">→</span>
          </>}{changeLine(c).new}
        </div>
      </td>
      <td className={`${td} whitespace-nowrap text-muted-foreground`}>{c.owner_role}</td>
      <td className={`${td} whitespace-nowrap text-muted-foreground`}>{fmtWhen(c.proposed_at ?? undefined)}</td>
      <td className={`${td} text-right whitespace-nowrap`}>
        <span className="inline-flex items-center gap-1.5">
          <ImpactButton c={c} onOpen={onOpen} />
          <Button size="sm" variant="ghost" asChild><Link to={link(c.id)} aria-label={`Open ${c.id}`}>Open<ArrowUpRight className="size-3" /></Link></Button>
        </span>
      </td>
    </tr>
  )
}

// ---- one correction --------------------------------------------------------------------------

export function CorrectionDetailPage() {
  const { id = "" } = useParams()
  const q = useCorrection(id)
  const { panel, setPanel, open } = usePanel()
  const c = q.data
  return (
    <Layout title={`Correction ${id}`} sub={c ? targetLabel(c.target) : undefined} panel={panel} setPanel={setPanel}
      actions={<Button size="sm" variant="ghost" asChild><Link to="/corrections">All corrections</Link></Button>}>
      {q.isLoading ? <Spinner className="size-4 text-muted-foreground" />
        : notServed(q.error) && !c ? <PageEmpty icon={PencilLine} title={`No correction ${id}`} body="It is not among your corrections, or this server does not list corrections yet." />
          : q.error ? <ErrorNote error={q.error} />
            : c ? <Detail c={c} onOpen={open} /> : null}
    </Layout>
  )
}

const Section = ({ title, children }: { title: string; children: ReactNode }) => (
  <section className="mt-6">
    <h2 className="mb-2 text-[12px] font-medium tracking-wide text-muted-foreground uppercase">{title}</h2>
    {children}
  </section>
)

function ValueBox({ label, value, struck }: { label: string; value: unknown; struck?: boolean }) {
  return (
    <div className="min-w-0 rounded-lg border bg-card px-3 py-2">
      <div className="mb-1 text-[11.5px] font-medium text-muted-foreground">{label}</div>
      <div className={cn("font-mono text-[12.5px] break-words whitespace-pre-wrap", struck && "text-muted-foreground line-through decoration-muted-foreground/50")}>
        {value === undefined ? <span className="font-sans text-muted-foreground no-underline">Not given</span> : typeof value === "string" ? value : JSON.stringify(value, null, 2)}
      </div>
    </div>
  )
}

function RefButton({ refText, onOpen }: { refText: string; onOpen: (v: ViewRef) => void }) {
  return (
    <button type="button" data-opens-view="" onClick={() => onOpen(artifactView(refText))}
      className="font-mono text-[12px] break-all text-status-run underline decoration-status-run/30 underline-offset-2 hover:decoration-status-run">{refText}</button>
  )
}

function Detail({ c, onOpen }: { c: CorrectionDetail; onOpen: (v: ViewRef) => void }) {
  const viewer = useViewer()
  const nameOf = useNameOf()
  const decides = c.state === "proposed" && mayDecideAs(viewer.role, c.owner_role)
  const facts: [string, ReactNode][] = [
    ["Target", <span className="font-mono text-[12.5px] break-all">{c.target.id}{c.target.pointer ? <span className="text-muted-foreground">#{c.target.pointer}</span> : null}</span>],
    ["Kind", c.target.kind === "record" ? "A source record (its full text)" : "An output value"],
    ...(c.target.source ? [["Source system", c.target.source] as [string, ReactNode]] : []),
    ...(c.route ? [["Applies as", ROUTE[c.route] ?? c.route] as [string, ReactNode]] : []),
    ["Proposed by", <>{nameOf(c.proposed_by ?? undefined) ?? "someone"}{c.proposed_at && <span className="text-muted-foreground"> · {fmtWhen(c.proposed_at)}</span>}</>],
    ["Decides", ownerName(c.owner_role)],
    ...(c.decided_by ? [["Decided by", <>{nameOf(c.decided_by) ?? c.decided_by}{c.decided_at && <span className="text-muted-foreground"> · {fmtWhen(c.decided_at)}</span>}</>] as [string, ReactNode]] : []),
    ...(c.note ? [["Note", c.note] as [string, ReactNode]] : []),
    ...(c.cites.length ? [[c.cites.length === 1 ? "Citation" : "Citations", <span className="font-mono text-[12.5px] break-all">{c.cites.join(", ")}</span>] as [string, ReactNode]] : []),
  ]
  return <>
    <div className="flex flex-wrap items-center gap-3">
      <CorrectionState state={c.state} />
      <span className="ml-auto flex flex-wrap items-center gap-2">
        <ImpactButton c={c} onOpen={onOpen} />
        {decides && <DecideActions c={c} />}
      </span>
    </div>
    {c.state === "proposed" && !decides && (
      <p className="mt-3 rounded-md bg-status-wait-soft px-3 py-2 text-[13px] text-status-wait">
        Waiting for {c.owner_role}. Only that role decides this correction{c.owner_role === "person" ? "" : ", which an Admin or the Owner acts as"}.
      </p>
    )}

    {c.state === "failed" && (
      <p className="mt-3 rounded-md bg-status-bad-soft px-3 py-2 text-[13px] text-status-bad">
        Approved, but the write{c.target.source ? ` to ${c.target.source}` : ""} was abandoned, so the value did not change. Propose it again to retry.
      </p>
    )}

    <Section title="What changes">
      <div className="grid gap-2 md:grid-cols-2">
        <ValueBox label="Before" value={c.old_value} struck />
        <ValueBox label="After" value={c.new_value} />
      </div>
    </Section>

    <Section title="Why">
      <ul className="space-y-1.5">
        {c.evidence.map((e, i) => (
          <li key={i} className="rounded-md border px-3 py-1.5 text-[13px] break-words">
            {e}
          </li>
        ))}
      </ul>
      {c.reason && <p className="mt-2 text-[13px] text-muted-foreground">{c.reason}</p>}
    </Section>

    <Section title="Details">
      <dl className="grid grid-cols-1 gap-x-4 gap-y-1.5 text-[13px] sm:grid-cols-[9rem_1fr]">
        {facts.map(([k, v]) => <div key={k} className="contents"><dt className="text-muted-foreground">{k}</dt><dd className="min-w-0 break-words">{v}</dd></div>)}
      </dl>
    </Section>

    {c.state === "applied" && (
      <Section title="What it reopened">
        {c.reopened.length === 0 && c.replacements.length === 0
          ? <p className="text-[13px] text-muted-foreground">No output was built on the old value.</p>
          : (
            <ul className="divide-y rounded-lg border">
              {c.reopened.filter((r) => !c.replacements.some((x) => x.old === r)).map((r) => (
                <li key={r} className="px-3 py-2 text-[13px]"><RefButton refText={r} onOpen={onOpen} /><span className="ml-2 text-muted-foreground">stale, not yet rebuilt</span></li>
              ))}
              {c.replacements.map((x) => {
                const how = replacementText(x)
                return (
                  <li key={x.old} className="px-3 py-2 text-[13px]" data-replacement-state={x.state ?? undefined}>
                    <span className="inline-flex flex-wrap items-center gap-1.5"><RefButton refText={x.old} onOpen={onOpen} />
                      <span className="text-muted-foreground">{how}</span>
                      {x.new && x.state !== "current" && <RefButton refText={x.new} onOpen={onOpen} />}</span>
                    <Lineage refs={x.lineage} onOpen={onOpen} />
                  </li>
                )
              })}
            </ul>
          )}
      </Section>
    )}
  </>
}

const ROUTE: Record<string, string> = {
  upload: "A new version of the uploaded file",
  outbox: "A write to the source system",
  artifact: "A new version of the output",
}

/** What happened to one reopened output, after the server's `state` (the CLI's words). */
function replacementText(x: { new?: string | null; state?: string | null }): string {
  switch (x.state) {
    case "replaced": return "replaced by"
    case "waiting": return "has a revision waiting for review:"
    case "current": return "still holds (its rebuilt content was equal)"
    case "pending": return x.new ? "is stale, not yet rebuilt; newest later version" : "is stale, not yet rebuilt"
    default: return x.new ? "replaced by" : "is stale, not yet rebuilt"
  }
}

function Lineage({ refs, onOpen }: { refs: string[]; onOpen: (v: ViewRef) => void }) {
  if (!refs.length) return null
  return (
    <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 pl-3 text-[12px] text-muted-foreground">
      <span>read</span>{refs.map((r, i) => <span key={r} className="inline-flex items-center gap-2">{i > 0 && <span aria-hidden>·</span>}<RefButton refText={r} onOpen={onOpen} /></span>)}
    </div>
  )
}
