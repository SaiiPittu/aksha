import { FreshnessChip } from "@/app/views/LineageView"
import { formatDate } from "../inline"
import type { DocHeaderBlock } from "../types"

/** The top of every document: a plain title, what it is, and who saved it when. */
export function DocHeader({ b }: { b: DocHeaderBlock }) {
  const facts = [
    b.version && (b.versions && b.versions > 1 ? `${b.version} of ${b.versions}` : b.version),
    b.writer?.agent && `by ${b.writer.agent}${b.writer.task_path ? ` · ${b.writer.task_path}` : ""}`,
    b.saved_at && `saved ${formatDate(b.saved_at)}`,
    b.run && `run ${b.run}`,
  ].filter(Boolean) as string[]
  return (
    <header className="mb-5 border-b pb-4" data-block="doc_header">
      <p className="mb-1 flex items-center gap-2 font-mono text-[11px] text-muted-foreground">
        <span className="truncate">{b.kind}</span>
        {b.freshness && b.freshness !== "current" && <FreshnessChip f={b.freshness} />}
      </p>
      <h1 className="text-[19px] leading-tight font-semibold tracking-tight text-balance">{b.title}</h1>
      {b.subtitle && <p className="mt-1 text-[13px] text-muted-foreground">{b.subtitle}</p>}
      {facts.length > 0 && <p className="mt-2 text-[11.5px] text-muted-foreground">{facts.join(" · ")}</p>}
    </header>
  )
}
