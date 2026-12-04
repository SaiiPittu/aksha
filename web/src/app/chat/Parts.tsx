import { useId, useMemo, useState } from "react"
import { Activity, ChevronRight, Globe, ListTree, ArrowUpRight, Radar } from "lucide-react"
import { cn } from "@/lib/utils"
import { CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import { HoverCardTrigger } from "@/components/ui/hover-card"
import { Spinner } from "@/components/ui/spinner"
import { Button } from "@/components/ui/button"
import { Tool, ToolContent } from "@/components/ai-elements/tool"
import { Task, TaskTrigger } from "@/components/ai-elements/task"
import { InlineCitation, InlineCitationCard, InlineCitationCardBody } from "@/components/ai-elements/inline-citation"
import { UiSpec } from "@/app/views/UiSpec"
import { MarkdownBody, MarkdownHooksProvider, renderedLines, type MarkdownHooks } from "@/app/views/MarkdownView"
import { useOpenCite } from "@/app/views/document/openCite"
import { isInputSpan, shortVersion, spanLocator } from "@/features/session/spans"
import { isWorldWebUrl, worldPageView } from "@/features/session/worldWeb"
import { activityView } from "@/features/session/changeViews"
import { focusActivity } from "@/app/views/activityFocus"
import type { Citation, SpanRef, Status, StepGroupPart, ToolPart, ViewRef } from "@/features/session/types"
import { Glyph, ViewIcon, fmtMs, kindLabel, opensView, type OpenView } from "./bits"
import { NowRow, fmtSpan, since, useNow } from "./LiveActivity"

// ---- model text: Markdown, [n] and [EX-0012] chips, a streaming caret ----------
// The model's text can echo fetched pages and injected instructions, so it renders inert:
// text nodes only (raw HTML shows as written), images as their alt text, and the only live
// links are world-web pages, which open offline in the panel. Other http(s) links show their
// URL as text; any other scheme never becomes a link.

/** About this many rendered lines show before a long text folds behind "Show more". */
export const FOLD_LINES = 8

export function TextPart({ text, citations, spans, streaming, onOpenView }: {
  text: string; citations?: Citation[]; spans?: Record<string, SpanRef>; streaming?: boolean; onOpenView: OpenView
}) {
  const { openSpan } = useOpenCite(onOpenView, spans)
  const hooks = useMemo<MarkdownHooks>(() => ({
    cite: (n) => { const c = citations?.find((x) => x.n === n); return c ? <CitationChip c={c} onOpenView={onOpenView} /> : undefined },
    span: (id) => { const sp = spans?.[id]; return sp ? <SpanChip s={sp} onOpen={() => void openSpan(sp)} /> : undefined },
    link: (href, label) => isWorldWebUrl(href) ? <WorldLink href={href} label={label} onOpen={() => onOpenView(worldPageView(href, spans))} /> : undefined,
  }), [citations, spans, onOpenView, openSpan])
  const foldable = !streaming && renderedLines(text) > FOLD_LINES
  const [expanded, setExpanded] = useState(false)
  const bodyId = useId()
  const folded = foldable && !expanded
  return (
    <div className="min-w-0 text-[14px] leading-6 text-foreground" data-part="model-text">
      {/* Folded text is inert: a keyboard user never tabs into links or chips clipped from view. */}
      <div id={bodyId} data-folded={folded || undefined} inert={folded || undefined}
        className={cn("relative", folded && "max-h-[12rem] overflow-hidden [mask-image:linear-gradient(to_bottom,black_70%,transparent)]")}>
        <MarkdownHooksProvider value={hooks}>
          <MarkdownBody markdown={text} breaks compact className="[&>*:first-child]:mt-0 [&>*:last-child]:mb-0" />
        </MarkdownHooksProvider>
        {streaming && <span aria-label="streaming" className="ml-0.5 inline-block h-[1.05em] w-[7px] translate-y-[3px] animate-pulse rounded-[1px] bg-status-run" />}
      </div>
      {foldable && (
        <button type="button" aria-expanded={expanded} aria-controls={bodyId} onClick={() => setExpanded((x) => !x)}
          className="mt-1 inline-flex items-center gap-1 rounded-sm text-[12.5px] font-medium text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring">
          <ChevronRight className={cn("size-3.5 transition-transform", expanded ? "-rotate-90" : "rotate-90")} />
          {expanded ? "Show less" : "Show more"}
        </button>
      )}
    </div>
  )
}

function SpanChip({ s, onOpen }: { s: SpanRef; onOpen: () => void }) {
  return (
    <InlineCitation className="mx-px">
      <InlineCitationCard openDelay={150}>
        <HoverCardTrigger asChild>
          <button type="button" {...opensView} onClick={onOpen} aria-label={`Open source ${s.id}`} data-span={s.id}
            className="relative -top-px inline-flex h-[18px] items-center justify-center rounded-[5px] border bg-muted px-1 align-middle font-mono text-[10.5px] font-medium text-muted-foreground transition-colors hover:border-foreground/30 hover:bg-accent hover:text-foreground">
            {s.id}
          </button>
        </HoverCardTrigger>
        <InlineCitationCardBody className="w-80 p-3">
          <div data-span-locator="" className="font-mono text-[12px] font-medium break-words">{spanLocator(s)}</div>
          <div className="mt-0.5 text-xs text-muted-foreground">
            Span {s.id} · version <span className="font-mono">{shortVersion(s.version)}</span>
          </div>
          <div className="mt-1.5 text-xs text-muted-foreground">
            {isInputSpan(s) ? "Click to open the file at this passage." : "Click to open where this passage is; its text is not served here."}
          </div>
        </InlineCitationCardBody>
      </InlineCitationCard>
    </InlineCitation>
  )
}

/** A link to a world-web page: a button, never an anchor, that opens the page offline in the panel. */
function WorldLink({ href, label, onOpen }: { href: string; label: React.ReactNode; onOpen: () => void }) {
  return (
    <button type="button" {...opensView} onClick={onOpen} title={`${href} · opens offline in the panel`} data-world-link={href}
      className="inline text-left text-foreground underline decoration-muted-foreground/50 underline-offset-2 hover:decoration-foreground">
      {label}<Globe aria-hidden className="ml-0.5 inline size-3 -translate-y-px text-muted-foreground" />
    </button>
  )
}

function CitationChip({ c, onOpenView }: { c: Citation; onOpenView: OpenView }) {
  return (
    <InlineCitation className="mx-px">
      <InlineCitationCard openDelay={150}>
        <HoverCardTrigger asChild>
          <button {...opensView} onClick={() => onOpenView(c.view)}
            className="relative -top-px inline-flex h-[18px] min-w-[18px] items-center justify-center rounded-[5px] border bg-muted px-1 align-middle font-mono text-[10.5px] font-medium text-muted-foreground transition-colors hover:border-foreground/30 hover:bg-accent hover:text-foreground">
            {c.n}
          </button>
        </HoverCardTrigger>
        <InlineCitationCardBody className="w-72 p-3">
          <div className="flex items-start gap-2.5">
            <span className="grid size-7 shrink-0 place-items-center rounded-md bg-muted text-muted-foreground"><ViewIcon kind={c.view.kind} className="size-3.5" /></span>
            <div className="min-w-0">
              <div className="truncate text-[13px] font-medium">{c.label}</div>
              <div className="text-xs text-muted-foreground">{kindLabel(c.view.kind)} · click to open in the panel</div>
            </div>
          </div>
          {c.view.highlight && <blockquote className="mt-2.5 line-clamp-3 border-l-2 border-status-wait pl-2.5 text-xs leading-5 text-muted-foreground">{c.view.highlight}</blockquote>}
        </InlineCitationCardBody>
      </InlineCitationCard>
    </InlineCitation>
  )
}

// ---- one tool call as a one-line, expandable row -------------------------
// The row reads as a verb and its target from the tool's formatter ("Read noctra.example/product"),
// falling back to the tool name and its argument summary. A refusal or failure says why inline.
export function ToolRow({ t, onOpenView }: { t: ToolPart; onOpenView: OpenView }) {
  if (t.kind === "model") return <PlanRow t={t} />
  const bad = t.state === "refused" || t.state === "error"
  const line = t.line
  return (
    <Tool className="mb-0 rounded-md border-0" data-tool={t.name} data-state={t.state}>
      <div className="group/row flex h-7 items-center gap-1 rounded-md pr-1 hover:bg-muted/60">
        <CollapsibleTrigger className="flex h-full min-w-0 flex-1 items-center gap-2 pl-1.5 text-left text-[13px] outline-none">
          {t.state === "running" ? <Spinner className="size-3.5 shrink-0 text-status-run" /> : <Glyph status={bad ? "bad" : "ok"} />}
          {line ? <>
            <span className="shrink-0 text-foreground">{line.verb}</span>
            {line.target && <span className={cn("min-w-[4ch] truncate font-mono text-[12.5px] text-muted-foreground", bad && "max-w-[40%]", line.target.length <= 32 ? "shrink-0" : "shrink")}>{line.target}</span>}
            {line.note && <span className="min-w-0 shrink-[4] truncate whitespace-nowrap text-muted-foreground">· {line.note}</span>}
          </> : <>
            <span className="shrink-0 font-mono text-[12.5px] text-foreground">{t.name}</span>
            <span className={cn("min-w-0 truncate text-muted-foreground", bad && "shrink-0 max-w-[40%]")}>{t.summary}</span>
          </>}
          {t.state === "refused" && <span className="min-w-0 truncate text-status-bad"><span className="font-medium">Refused</span> · {t.code ?? t.refusal}</span>}
          {t.state === "error" && <span className="min-w-0 truncate text-status-bad"><span className="font-medium">Failed</span> · {t.code ?? t.refusal ?? "error"}</span>}
          {line && <span className="ml-auto shrink-0 pl-2.5 font-mono text-[11px] text-muted-foreground/75">{t.name}</span>}
          <span className={cn("shrink-0 font-mono text-[11.5px] text-muted-foreground tabular-nums", line ? "pl-1.5" : "ml-auto pl-2")}>{t.state === "running" ? "running" : fmtMs(t.durationMs)}</span>
          <ChevronRight className="size-3.5 shrink-0 text-muted-foreground transition-transform group-data-[state=open]:rotate-90" />
        </CollapsibleTrigger>
        <span className="flex w-[54px] shrink-0 justify-end">
          {t.view && (
            <Button {...opensView} variant="ghost" size="xs" onClick={() => onOpenView(t.view!)}
              className="h-6 px-1.5 text-muted-foreground opacity-0 group-hover/row:opacity-100 focus-visible:opacity-100">
              Open<ArrowUpRight className="size-3" />
            </Button>
          )}
        </span>
      </div>
      {bad && t.reason && (
        <div data-refusal-reason="" className="mt-0.5 mb-1 ml-7 mr-[84px] border-l-2 border-status-bad py-0.5 pl-2.5 text-[12px] leading-[18px] text-foreground">
          <span className="text-muted-foreground">Why · </span>{/[.!?]$/.test(t.reason) ? t.reason : `${t.reason}.`}
          {t.state === "refused" && <span className="text-muted-foreground"> Nothing was sent; the model was told.</span>}
        </div>
      )}
      <ToolContent className="space-y-2 px-0 pt-1 pb-2 pl-7">
        <dl className="grid grid-cols-[64px_1fr] gap-x-3 gap-y-1 text-xs">
          <dt className="text-muted-foreground">Tool</dt>
          <dd className="font-mono text-foreground">{t.name}</dd>
          <dt className="text-muted-foreground">Input</dt>
          <dd className="font-mono break-all text-foreground">{t.input ?? t.summary}</dd>
          {t.output && <><dt className="text-muted-foreground">Result</dt><dd className="font-mono whitespace-pre-wrap">{t.output}</dd></>}
          {t.refusal && <><dt className="text-muted-foreground">Refusal</dt><dd className="text-status-bad">{t.refusal} · nothing was sent</dd></>}
          {t.view && !t.output && <><dt className="text-muted-foreground">Result</dt>
            <dd><button {...opensView} onClick={() => onOpenView(t.view!)} className="inline-flex items-center gap-1 text-foreground underline-offset-2 hover:underline">
              <ViewIcon kind={t.view.kind} className="size-3.5" />{t.view.title}</button></dd></>}
        </dl>
      </ToolContent>
    </Tool>
  )
}

/** A finished model step that planned calls: "Planned 2 calls · 15.1k chars of context". */
function PlanRow({ t }: { t: ToolPart }) {
  return (
    <div data-plan-row="" className="flex h-7 items-center gap-2 pr-[84px] pl-1.5 text-[13px] text-muted-foreground">
      <span aria-hidden className="inline-grid w-3.5 shrink-0 place-items-center text-[11px] leading-none">◇</span>
      <span className="shrink-0">{t.line?.verb ?? "Planned"}</span>
      {t.line?.note && <span className="min-w-0 truncate">· {t.line.note}</span>}
      <span className="ml-auto shrink-0 pl-2 font-mono text-[11.5px] tabular-nums">{fmtMs(t.durationMs)}</span>
    </div>
  )
}

// ---- a collapsible group of steps ----------------------------------------
export function StepGroup({ g, onOpenView }: { g: StepGroupPart; onOpenView: OpenView }) {
  const { label, steps, saved } = g
  const refused = steps.filter((s) => s.state === "refused" || s.state === "error").length
  const running = steps.some((s) => s.state === "running") || !!g.now
  // The group is open while the run is in its Task, between tools too; it folds to one
  // calm line when the Task finishes, unless the person toggled it. Its saves stay visible.
  const live = !!g.active || running
  const [toggled, setToggled] = useState<boolean | undefined>()
  const clock = useNow(live)
  const end = live ? clock : g.endedAt ? Date.parse(g.endedAt) : NaN
  const ms = g.startedAt && Number.isFinite(end) ? since(g.startedAt, end) : undefined
  return (
    <div data-step-group={label} data-active={live || undefined}>
    <Task open={toggled ?? live} onOpenChange={setToggled} className="group/sg relative">
      {g.run && (
        <button {...opensView} aria-label="Open in run activity" title={`Open ${g.run}'s activity at this Task`}
          onClick={() => { onOpenView(activityView(g.run!)); if (g.instance) focusActivity(g.run!, g.instance) }}
          className="absolute top-0 right-0 grid size-6 place-items-center rounded-md text-muted-foreground opacity-0 transition-opacity group-hover/sg:opacity-100 hover:bg-muted hover:text-foreground focus-visible:opacity-100">
          <Activity className="size-3.5" />
        </button>
      )}
      <TaskTrigger title={label}>
        <button className={cn("group flex w-full items-center gap-2 rounded-md py-0.5 text-left text-[13px] text-muted-foreground hover:text-foreground", g.run && "pr-7")}>
          <ChevronRight className="size-3.5 transition-transform group-data-[state=open]:rotate-90" />
          <ListTree className="size-3.5" />
          <span className="font-medium text-foreground">{label}</span>
          <span>· {steps.length} {steps.length === 1 ? "step" : "steps"}</span>
          {live ? <span className="text-status-run">· running</span>
            : g.blocked ? <span className="text-status-bad">· blocked</span>
            : refused > 0 ? <span className="text-status-bad">· {refused} refused</span> : <span className="text-status-ok">· done</span>}
          {ms != null && <span className="tabular-nums">· {ms < 1000 ? fmtMs(ms) : fmtSpan(ms)}</span>}
        </button>
      </TaskTrigger>
      <CollapsibleContent>
        <div className="mt-1 ml-[6px] space-y-px border-l pl-2.5">
          {steps.map((s, i) => <ToolRow key={i} t={s} onOpenView={onOpenView} />)}
          {g.now && <NowRow now={g.now} />}
        </div>
      </CollapsibleContent>
    </Task>
    {saved && saved.length > 0 && (
      <div className="mt-1 ml-[22px] flex flex-wrap gap-1.5">
        {saved.map((v) => (
          <button key={v.id} {...opensView} onClick={() => onOpenView(v)} aria-label={`Open ${v.title}`}
            className="inline-flex h-6 max-w-full items-center gap-1.5 rounded-md border bg-card px-2 text-[12px] transition-colors hover:border-foreground/20 hover:bg-muted/50">
            <ViewIcon kind={v.kind} className="size-3.5 text-muted-foreground" />
            <span className="truncate font-mono">{v.title}</span>
            {v.version && <span className="font-mono text-muted-foreground">@{v.version}</span>}
            {v.citations?.length ? <span className="text-muted-foreground">· {v.citations.length} cited</span> : null}
          </button>
        ))}
      </div>
    )}
    </div>
  )
}

// ---- an artifact the agent saved -----------------------------------------
export function ArtifactChip({ view, note, onOpenView }: { view: ViewRef; note: string; onOpenView: OpenView }) {
  return (
    <button {...opensView} onClick={() => onOpenView(view)}
      className="group flex w-full items-center gap-3 rounded-lg border bg-card px-3 py-2 text-left transition-colors hover:border-foreground/20 hover:bg-muted/40">
      <span className="grid size-8 shrink-0 place-items-center rounded-md bg-muted text-muted-foreground"><ViewIcon kind={view.kind} /></span>
      <span className="min-w-0 flex-1">
        <span className="flex items-baseline gap-1.5">
          <span className="truncate font-mono text-[13px] font-medium">{view.title}</span>
          {view.version && <span className="font-mono text-xs text-muted-foreground">@{view.version}</span>}
          <span className="text-[11px] text-muted-foreground">· {kindLabel(view.kind)}</span>
        </span>
        <span className="block truncate text-xs text-muted-foreground">{note}</span>
      </span>
      <span className="inline-flex h-7 shrink-0 items-center gap-1 rounded-md border bg-background px-2 text-xs font-medium group-hover:bg-muted">
        Open<ArrowUpRight className="size-3" />
      </span>
    </button>
  )
}

// ---- a system line -------------------------------------------------------
export function Notice({ tone, text, action }: { tone: Status; text: string; action?: { label: string; onClick: () => void } }) {
  return (
    <div className={cn("flex items-start gap-2 rounded-md border px-3 py-2 text-[13px]",
      tone === "wait" ? "border-status-wait/30 bg-status-wait-soft/60" : tone === "bad" ? "border-status-bad/30 bg-status-bad-soft/60"
        : tone === "ok" ? "border-status-ok/25 bg-status-ok-soft/50" : "bg-muted/40")}>
      <Glyph status={tone} className="mt-[5px]" />
      <span className="min-w-0 flex-1 text-foreground">{text}</span>
      {action && (
        <Button {...opensView} size="xs" variant="outline" className="-my-0.5 shrink-0 bg-background" onClick={action.onClick}>
          <Radar />{action.label}
        </Button>
      )}
    </div>
  )
}

// ---- generative UI, rendered with the app's own components ---------------
export function UiSpecPart({ spec }: { spec: Parameters<typeof UiSpec>[0]["spec"] }) {
  return <div className="min-w-0"><UiSpec spec={spec} /></div>
}
