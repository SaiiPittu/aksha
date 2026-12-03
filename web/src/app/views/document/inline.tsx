// Inline runs: the pieces inside a property value, a table cell or a list item. Text stays
// plain text (React escapes it); nothing here parses Markdown or HTML, or turns a URL in a
// quote into a link.

import { createContext, useContext, type ReactNode } from "react"
import { FileText, Link2, PencilLine, Quote } from "lucide-react"
import { HoverCard, HoverCardContent, HoverCardTrigger } from "@/components/ui/hover-card"
import { cn } from "@/lib/utils"
import { enumLabel } from "./labels"
import type { Cite, Inline, Tone } from "./types"

/** What a click inside a document can open. The panel provides it; tests stub it. */
export interface DocActions {
  openCite?: (c: Cite) => void
  openRef?: (ref: string) => void
  openFile?: (path: string) => void
  openRaw?: (pointer: string) => void
  /** "Propose a correction" to the content value at `pointer`, named `label`. Absent: the
   *  document offers none (a viewer, an older version, a test). */
  proposeCorrection?: (pointer: string, label: string) => void
}
export const DocContext = createContext<DocActions>({})
export const useDoc = () => useContext(DocContext)

export const toneClass: Record<Tone, string> = {
  success: "bg-status-ok-soft text-status-ok",
  warn: "bg-status-wait-soft text-status-wait",
  danger: "bg-status-bad-soft text-status-bad",
  info: "bg-status-run-soft text-status-run",
  muted: "bg-muted text-muted-foreground",
}
export const toneText: Record<Tone, string> = {
  success: "text-status-ok", warn: "text-status-wait", danger: "text-status-bad", info: "text-status-run", muted: "text-muted-foreground",
}
export const toneBorder: Record<Tone, string> = {
  success: "border-status-ok/30", warn: "border-status-wait/35", danger: "border-status-bad/30", info: "border-status-run/30", muted: "border-border",
}

export function Pill({ text, tone = "muted", icon, className }: { text: string; tone?: Tone; icon?: string; className?: string }) {
  // A short state stays on one line; a long one (an unknown's question) wraps, never cut off.
  const long = text.length > 32
  return (
    <span className={cn("inline-flex max-w-full shrink-0 items-center gap-1 rounded-full px-2 align-middle text-[11.5px] font-medium",
      long ? "rounded-xl py-0.5 leading-4 [overflow-wrap:anywhere]" : "h-5 leading-none whitespace-nowrap", toneClass[tone], className)}>
      {icon && <span aria-hidden className="text-[10px]">{icon}</span>}
      <span className={long ? undefined : "truncate"}>{text}</span>
    </span>
  )
}

/** The quote with the cited value marked, all as text. */
export function QuoteText({ quote, highlight }: { quote: string; highlight?: string }) {
  const h = highlight?.trim()
  const at = h && h.length < quote.length ? quote.toLowerCase().indexOf(h.toLowerCase()) : -1
  if (!h || at < 0) return <>{quote}</>
  return <>{quote.slice(0, at)}<mark className="rounded-sm bg-status-wait-soft px-0.5 text-foreground">{quote.slice(at, at + h.length)}</mark>{quote.slice(at + h.length)}</>
}

const base = (p: string) => p.split("/").filter(Boolean).at(-1) ?? p
const recordLabel = (r?: string) => (r ? r.replace(/^record:/, "").replace(/^input\//, "").replace(/@sha256:.*$/, "") : undefined)

function citeWhere(c: Cite): string {
  if (c.form === "statement") return `Your answer${c.target ? ` (${c.target})` : ""}`
  if (c.form === "artifact") return `From ${c.artifact ?? "another output"}${c.path ? ` at ${c.path}` : ""}`
  if (c.form === "file") return `From ${c.file ? base(c.file) : "an input file"}`
  return recordLabel(c.recordId) ? `From ${recordLabel(c.recordId)}${c.target ? ` · ${c.target}` : ""}` : c.target ? `Span ${c.target}` : "Quoted source"
}

/** A source chip: "[n]". Hover shows the quote with the value marked; click opens the source. */
export function CiteChip({ cite }: { cite: Cite }) {
  const { openCite } = useDoc()
  const where = citeWhere(cite)
  const label = cite.form === "statement" ? "Your answer" : cite.n ? `Source ${cite.n}` : cite.form === "artifact" ? "Source output" : "Source"
  const snippet = cite.quote ? `: ${cite.quote.slice(0, 80)}` : `: ${where}`
  const chip = (
    <button
      type="button"
      data-opens-view=""
      aria-label={`${label}${snippet}`}
      onClick={(e) => { e.stopPropagation(); openCite?.(cite) }}
      className={cn(
        "mx-0.5 inline-flex h-[18px] shrink-0 items-center gap-0.5 rounded border px-1 align-[1px] font-mono text-[10.5px] leading-none text-muted-foreground transition-colors hover:border-foreground/30 hover:text-foreground",
        cite.form === "statement" && "font-sans",
      )}
    >
      {cite.form === "statement" ? "your answer" : cite.n ? cite.n : cite.form === "artifact" ? <Link2 className="size-2.5" aria-hidden /> : <Quote className="size-2.5" aria-hidden />}
    </button>
  )
  return (
    <HoverCard openDelay={120} closeDelay={80}>
      <HoverCardTrigger asChild>{chip}</HoverCardTrigger>
      <HoverCardContent side="top" className="w-80 max-w-[90vw] text-[12.5px]">
        <div className="mb-1 text-[11px] text-muted-foreground">{where}</div>
        {(cite.label || cite.passage || cite.page || cite.date) && (
          <div className="mb-1 flex flex-wrap items-center gap-1.5 text-[11px] text-muted-foreground">
            {cite.label && <span className="font-medium text-foreground/80">{enumLabel(cite.label).text}</span>}
            {cite.passage && <span>{cite.passage} passage</span>}
            {cite.page && <span>{cite.page.replace(/^https?:\/\//, "").replace(/^web\//, "")}</span>}
            {cite.date && <span>{formatDate(cite.date)}</span>}
          </div>
        )}
        {cite.quote
          ? <blockquote data-testid="cite-quote" className="border-l-2 border-status-wait pl-2 leading-5 break-words whitespace-pre-wrap"><QuoteText quote={cite.quote} highlight={cite.highlight} /></blockquote>
          : <div className="text-muted-foreground">{cite.form === "artifact" ? "Opens that output at the cited version." : "No quote is stored with this cite."}</div>}
      </HoverCardContent>
    </HoverCard>
  )
}

export function RefLink({ refText, label }: { refText: string; label?: string }) {
  const { openRef } = useDoc()
  return (
    <button type="button" data-opens-view="" onClick={(e) => { e.stopPropagation(); openRef?.(refText) }}
      className={cn("inline max-w-full text-left text-status-run underline decoration-status-run/30 underline-offset-2 hover:decoration-status-run", label ? "text-[12.5px] break-words" : "font-mono text-[12px] break-all")}>
      {label ?? refText}
      {label && <span className="sr-only"> ({refText})</span>}
    </button>
  )
}

export function FileLink({ path }: { path: string }) {
  const { openFile } = useDoc()
  return (
    <button type="button" data-opens-view="" title={path} onClick={(e) => { e.stopPropagation(); openFile?.(path) }}
      className="inline-flex max-w-full items-center gap-1 align-middle text-[12.5px] text-status-run hover:underline">
      <FileText className="size-3 shrink-0" aria-hidden /><span className="truncate">{base(path)}</span>
    </button>
  )
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

/** "2026-03-10" → "10 Mar 2026"; a timestamp keeps its time in UTC. Not a date: as written. */
export function formatDate(iso: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2}))?/.exec(iso)
  if (!m) return iso
  const d = `${Number(m[3])} ${MONTHS[Number(m[2]) - 1] ?? m[2]} ${m[1]}`
  return m[4] ? `${d}, ${m[4]}:${m[5]} UTC` : d
}

const unesc = (k: string) => k.replace(/~1/g, "/").replace(/~0/g, "~")

/** A pointer as a person reads it: "/needs/0/phrase" → "needs › 1 › phrase". */
export function pointerLabel(pointer: string): string {
  return pointer.split("/").slice(1).map((k) => (/^\d+$/.test(k) ? String(Number(k) + 1) : unesc(k).replace(/_/g, " "))).join(" › ") || "the whole content"
}

/** The "Propose a correction" affordance for one rendered value. It shows on hover of the
 *  nearest `group/field` and on keyboard focus (always, on a device without hover). */
export function ProposeButton({ pointer, label, className }: { pointer?: string; label?: string; className?: string }) {
  const { proposeCorrection } = useDoc()
  if (!proposeCorrection || !pointer) return null
  const name = label?.trim() || pointerLabel(pointer)
  return (
    <button type="button" data-propose-correction={pointer} aria-label={`Propose a correction to ${name}`} title="Propose a correction"
      onClick={(e) => { e.stopPropagation(); proposeCorrection(pointer, name) }}
      className={cn("mx-0.5 inline-grid size-5 shrink-0 place-items-center rounded align-middle text-muted-foreground opacity-0 transition-opacity",
        "group-hover/field:opacity-100 focus-visible:opacity-100 hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
        "[@media(hover:none)]:opacity-70", className)}>
      <PencilLine className="size-3" aria-hidden />
    </button>
  )
}

export function InlineRun({ run }: { run: Inline }) {
  switch (run.type) {
    case "text":
      if (run.newline) return <span className="block h-1.5" aria-hidden />
      return <span className={cn("break-words", run.strong && "font-medium text-foreground", run.muted && "text-muted-foreground", run.mono && "font-mono text-[12px]")}>{run.text}</span>
    case "pill": return <Pill text={run.text} tone={run.tone} icon={run.icon} />
    case "cite": return <CiteChip cite={run} />
    case "ref": return <RefLink refText={run.ref} label={run.label} />
    case "file": return <FileLink path={run.path} />
    case "date": return <time dateTime={run.iso} className="whitespace-nowrap tabular-nums">{formatDate(run.iso)}</time>
  }
}

/** A list of runs, spaced like a sentence. */
export function Inlines({ runs, className }: { runs: Inline[]; className?: string }): ReactNode {
  if (!runs.length) return <span className={cn("text-muted-foreground", className)}>None</span>
  return (
    <span className={cn("leading-6", className)}>
      {runs.map((r, i) => <span key={i}>{i > 0 && r.type !== "cite" && " "}<InlineRun run={r} /></span>)}
    </span>
  )
}
