// The panel views of the artifact graph (kind "graph") and of one change's impact (kind
// "impact"). Loaded lazily, with the graph library, so the main bundle does not grow.

import { useContext, useEffect, useMemo, useRef } from "react"
import { Link } from "react-router"
import { ArrowRight, Network, Radio } from "lucide-react"
import { ApiError, useGraph, useImpact, type Impact } from "@/api"
import { Spinner } from "@/components/ui/spinner"
import { StatusChip } from "@/app/shell/Status"
import { graphNodeView, artifactView, SessionPulse, type ViewRef } from "@/features/session"
import { cn } from "@/lib/utils"
import { ArtifactGraph } from "./ArtifactGraph"
import { countItems, highlightOf, impactStory, keptText, queryShort, reasonText, recordName, statusText, statusTone, whyText, type SectionKey } from "./impact"
import type { ModelNode } from "./model"

type OnOpen = ((v: ViewRef) => void) | undefined

const openNode = (onOpen: OnOpen) => (n: ModelNode) => {
  const v = n.source ? graphNodeView(n.source) : undefined
  if (v) onOpen?.(v)
}

function Note({ children, tone }: { children: React.ReactNode; tone?: "bad" }) {
  return <div className={cn("flex h-full items-center justify-center gap-2 p-6 text-center text-[13px] text-muted-foreground", tone === "bad" && "text-status-bad")}>{children}</div>
}
const errText = (e: unknown) => {
  const x = e as { code?: string; message?: string }
  return `${x.code ? `${x.code} · ` : ""}${x.message ?? String(e)}`
}

/** A read the server refused for a reason a person can act on: said plainly, not as an error. */
function refusal(e: unknown, what: "impact" | "graph", q: { correction?: string; run?: string }): React.ReactNode | undefined {
  if (!(e instanceof ApiError)) return undefined
  if (e.status === 409 && e.code === "not_applied")
    return <>Correction <span className="font-mono">{q.correction}</span> is not applied yet, so it has changed nothing. Its impact shows here once it is approved and applied.</>
  if (e.status === 404)
    return what === "impact"
      ? <>This change is not in your log: no {q.correction ? <>correction <span className="font-mono">{q.correction}</span></> : "input change at or after that point"}, or it belongs to someone else.</>
      : <>This {q.run ? "run" : "session"} is not in your log, or it belongs to someone else.</>
  return undefined
}

/** Panel kind "graph": the session's (or a run's) artifact graph. */
export function GraphPanelView({ view, onOpen }: { view: ViewRef; onOpen?: (v: ViewRef) => void }) {
  const q = view.graph ?? {}
  const g = useGraph(q, { live: true })
  if (g.error) {
    const plain = refusal(g.error, "graph", q)
    return plain ? <Note>{plain}</Note> : <Note tone="bad">The graph could not be loaded: {errText(g.error)}</Note>
  }
  if (!g.data) return <Note><Spinner className="size-3.5" />Loading the graph…</Note>
  if (!g.data.nodes.length) return <Note>Nothing is recorded for this {q.run ? "run" : "session"} yet: inputs and artifacts appear here once an agent reads or saves them.</Note>
  return <ArtifactGraph graph={g.data} onOpen={openNode(onOpen)} />
}

const sectionTitle: Record<SectionKey, string> = {
  changed: "What changed", stale: "Stale, and why", kept: "Kept, and why", plan: "The rebuild plan", status: "Live status",
}

/** Panel kind "impact": one change, the graph with what it touched, then the ordered story. */
export function ImpactPanelView({ view, onOpen }: { view: ViewRef; onOpen?: (v: ViewRef) => void }) {
  const q = view.impact ?? {}
  const impact = useImpact({ sinceSeq: q.sinceSeq, correction: q.correction })
  const graph = useGraph({ session: q.session }, { enabled: !!q.session })
  const pulse = useContext(SessionPulse)
  // Live progress: refetch when the session's runs, reviews or approvals move.
  const seen = useRef(pulse)
  const { refetch: refetchImpact } = impact
  const { refetch: refetchGraph } = graph
  useEffect(() => {
    if (seen.current === pulse) return
    seen.current = pulse
    void refetchImpact()
    if (q.session) void refetchGraph()
  }, [pulse, q.session, refetchImpact, refetchGraph])
  const highlight = useMemo(() => (impact.data ? highlightOf(impact.data) : undefined), [impact.data])

  if (impact.error) {
    const plain = refusal(impact.error, "impact", q)
    return plain ? <Note><span data-refusal={(impact.error as ApiError).code}>{plain}</span></Note>
      : <Note tone="bad">The impact could not be loaded: {errText(impact.error)}</Note>
  }
  if (!impact.data) return <Note><Spinner className="size-3.5" />Loading the change…</Note>
  const i = impact.data
  return (
    <div className="h-full overflow-auto @[1000px]:grid @[1000px]:grid-cols-[minmax(0,1fr)_minmax(380px,440px)] @[1000px]:overflow-hidden">
      <div className="flex min-h-0 flex-col border-b @[1000px]:border-r @[1000px]:border-b-0">
        <ChangeHeader i={i} session={q.session} />
        <Counts i={i} />
        {q.session && (
          <div className="h-[380px] shrink-0 @[1000px]:h-auto @[1000px]:min-h-0 @[1000px]:flex-1">
            {graph.data ? <ArtifactGraph graph={graph.data} highlight={highlight} onOpen={openNode(onOpen)} />
              : graph.error ? (refusal(graph.error, "graph", {}) ? <Note>{refusal(graph.error, "graph", {})}</Note>
                : <Note tone="bad">The graph could not be loaded: {errText(graph.error)}</Note>)
                : <Note><Spinner className="size-3.5" />Loading the graph…</Note>}
          </div>
        )}
      </div>
      <div className="min-h-0 @[1000px]:overflow-auto"><Story i={i} onOpen={onOpen} /></div>
    </div>
  )
}

function ChangeHeader({ i, session }: { i: Impact; session?: string }) {
  const c = i.change
  const what = c.kind === "correction" ? `Correction ${c.id ?? ""}` : "Input change"
  return (
    <div className="flex items-center gap-2 px-4 pt-3 pb-2 text-[12.5px]">
      <span className="font-medium">{what}</span>
      {c.seq != null && <span className="font-mono text-[11.5px] text-muted-foreground">seq {c.seq}{c.end_seq != null && c.end_seq !== c.seq ? `–${c.end_seq}` : ""}</span>}
      {c.at && <span className="text-muted-foreground">· {new Date(c.at).toLocaleString()}</span>}
      <span className="ml-auto inline-flex items-center gap-1 text-[11.5px] text-muted-foreground"><Radio aria-hidden className="size-3 text-status-run" />Live</span>
      {session && (
        <Link to={`/s/${encodeURIComponent(session)}/graph`} className="inline-flex items-center gap-1 text-[11.5px] font-medium text-muted-foreground underline-offset-2 hover:text-foreground hover:underline">
          <Network aria-hidden className="size-3" />Full graph
        </Link>
      )}
    </div>
  )
}

/** The stat strip: stale (direct and downstream), rebuilt, kept, what keying on every read would have reopened, and what waits. */
export function Counts({ i }: { i: Impact }) {
  const items = countItems(i)
  return (
    <dl aria-label="Impact counts" className="mx-4 mb-3 grid divide-x overflow-hidden rounded-lg border bg-card"
      style={{ gridTemplateColumns: `repeat(${items.length}, minmax(0, 1fr))` }}>
      {items.map((c) => (
        <div key={c.key} data-count={c.key} className="min-w-0 px-2.5 py-2">
          <dt className="text-[11px] leading-[14px] text-muted-foreground">{c.label}</dt>
          <dd className={cn("text-[18px] leading-6 font-semibold tabular-nums", c.tone === "wait" && "text-status-wait")}>{c.value}</dd>
          {c.detail && (
            <dd className="text-[10.5px] leading-[13px] text-muted-foreground tabular-nums">
              {c.detail.map((d, n) => <span key={d.key} data-count={d.key}>{n ? " · " : ""}{d.value} {d.label}</span>)}
            </dd>
          )}
        </div>
      ))}
    </dl>
  )
}

function Section({ k, count, children }: { k: SectionKey; count?: number; children: React.ReactNode }) {
  const id = `impact-${k}`
  return (
    <section aria-labelledby={id} data-section={k} className="border-b px-4 py-3 last:border-b-0">
      <h3 id={id} className="mb-2 text-[11.5px] font-medium tracking-wide text-muted-foreground uppercase">
        {sectionTitle[k]}{count != null && <span className="ml-1.5 tabular-nums">· {count}</span>}
      </h3>
      {children}
    </section>
  )
}

function RefButton({ refId, onOpen, className }: { refId: string; onOpen?: (v: ViewRef) => void; className?: string }) {
  return (
    <button type="button" data-opens-view="" disabled={!onOpen} onClick={() => onOpen?.(artifactView(refId))}
      className={cn("min-w-0 truncate text-left font-mono text-[12px] underline-offset-2 enabled:hover:underline focus-visible:ring-[3px] focus-visible:ring-ring/60 rounded-sm outline-none", className)}>
      {refId}
    </button>
  )
}

/** The ordered story: changed, stale with why, kept with why, the plan, then live status. */
export function Story({ i, onOpen }: { i: Impact; onOpen?: (v: ViewRef) => void }) {
  const s = impactStory(i)
  return (
    <div className="text-[12.5px]">
      <Section k="changed" count={s.changed.length}>
        <ul className="space-y-1.5">
          {s.changed.map((r) => (
            <li key={r.id} data-record={r.id} className="rounded-md border border-status-wait/40 bg-status-wait-soft/50 px-2.5 py-1.5">
              <div className="flex items-center gap-2">
                <span className="min-w-0 flex-1 truncate font-mono text-[12px]">{r.kind === "artifact" ? r.id : recordName(r.id)}</span>
                <span className="shrink-0 font-mono text-[11px] text-muted-foreground">
                  {r.gone || r.to == null ? `v${r.from} · gone` : r.from ? `v${r.from} → v${r.to}` : `new · v${r.to}`}
                </span>
              </div>
              {r.spans && (r.spans.kept + r.spans.changed + r.spans.gone > 0) && (
                <p className="mt-0.5 text-[11.5px] text-muted-foreground">Cited spans rechecked: {r.spans.kept} kept, {r.spans.changed} changed, {r.spans.gone} gone</p>
              )}
            </li>
          ))}
        </ul>
        {i.change.queries && i.change.queries.rerun > 0 && (
          <div data-queries="" className="mt-2 text-[11.5px] text-muted-foreground">
            <p>
              {i.change.queries.rerun} recorded {i.change.queries.rerun === 1 ? "search" : "searches"} re-ran;{" "}
              {i.change.queries.changed.length === 0 ? "none found different hits." : `${i.change.queries.changed.length} found different hits:`}
            </p>
            {i.change.queries.changed.length > 0 && (
              <ul className="mt-1 space-y-0.5">
                {i.change.queries.changed.map((q) => <li key={q} className="truncate font-mono text-[11px] text-foreground" title={q}>{queryShort(q)}</li>)}
              </ul>
            )}
          </div>
        )}
      </Section>

      <Section k="stale" count={s.stale.length}>
        <ul className="space-y-1.5">
          {s.stale.map((x) => (
            <li key={x.ref} data-ref={x.ref} className="rounded-md border px-2.5 py-1.5">
              <div className="flex items-center gap-2">
                <RefButton refId={x.ref} onOpen={onOpen} className="flex-1" />
                {x.status && <StatusChip status={statusTone(x.status)}>{statusText(x.status)}</StatusChip>}
              </div>
              <ul className="mt-1 space-y-1">
                {x.why.map((w, n) => (
                  <li key={n} className="text-[12px] text-muted-foreground">
                    <span data-why="" className="text-foreground">{whyText(w)}</span>
                    {reasonText(w.reason) && <span data-reason={w.reason} className="ml-1.5 text-[11px] text-muted-foreground">({reasonText(w.reason)})</span>}
                    {(w.quote_before || w.quote_after) && (
                      <div className="mt-1 space-y-0.5 font-mono text-[11px] leading-4">
                        {w.quote_before && <p className="rounded-sm bg-status-bad-soft/60 px-1.5 py-0.5 break-words"><span aria-label="before" className="select-none">− </span>{w.quote_before}</p>}
                        {w.quote_after && <p className="rounded-sm bg-status-ok-soft/60 px-1.5 py-0.5 break-words"><span aria-label="after" className="select-none">+ </span>{w.quote_after}</p>}
                      </div>
                    )}
                  </li>
                ))}
              </ul>
              {x.rebuilt_as && (
                <p className="mt-1 flex items-center gap-1 text-[11.5px] text-muted-foreground">
                  <ArrowRight aria-hidden className="size-3" />rebuilt as <RefButton refId={x.rebuilt_as} onOpen={onOpen} className="text-[11.5px]" />
                </p>
              )}
            </li>
          ))}
        </ul>
      </Section>

      <Section k="kept" count={s.kept.length}>
        <ul className="space-y-1">
          {s.kept.map((k) => (
            <li key={k.ref} data-ref={k.ref} className="rounded-md border border-status-ok/30 px-2.5 py-1.5">
              <div className="flex items-center gap-2">
                <RefButton refId={k.ref} onOpen={onOpen} className="flex-1" />
                <span data-why="" className="shrink-0 text-[11.5px] text-status-ok">{keptText(k.why)}</span>
              </div>
              {k.detail && <p className="mt-0.5 text-[11.5px] text-muted-foreground">{k.detail}</p>}
            </li>
          ))}
        </ul>
      </Section>

      <Section k="plan" count={s.plan.length}>
        {s.plan.length === 0 ? <p className="text-muted-foreground">No rebuild run was needed.</p> : (
          <ol className="space-y-1.5">
            {s.plan.map((p) => (
              <li key={p.run} className="rounded-md border px-2.5 py-1.5">
                <div className="flex items-center gap-2">
                  <span className="font-mono text-[12px] font-medium">{p.run}</span>
                  {p.agent && <span className="text-muted-foreground">{p.agent}</span>}
                  <span className="ml-auto">{p.state && <StatusChip status={p.state === "ended" ? "ok" : "run"}>{p.state}</StatusChip>}</span>
                </div>
                <p className="mt-0.5 font-mono text-[11px] leading-4 break-words text-muted-foreground">
                  {p.for_runs.length > 0 && <>for {p.for_runs.join(", ")} · </>}reworks {p.reworks.join(", ")}
                </p>
              </li>
            ))}
          </ol>
        )}
      </Section>

      <Section k="status">
        {s.status.length === 0
          ? <p className="flex items-center gap-1.5"><StatusChip status="ok">done</StatusChip>Every stale artifact is rebuilt or settled; nothing waits.</p>
          : (
            <ul className="space-y-1">
              {s.status.map((x) => (
                <li key={x.ref} className="flex items-center gap-2">
                  <StatusChip status={statusTone(x.status)}>{statusText(x.status)}</StatusChip>
                  <span className="min-w-0 truncate font-mono text-[12px]">{x.ref}</span>
                </li>
              ))}
            </ul>
          )}
        <p className="mt-2 text-[11.5px] text-muted-foreground">Updates as runs, reviews and approvals move in this session.</p>
      </Section>
    </div>
  )
}
