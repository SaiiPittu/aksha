import { Inlines, RefLink } from "../inline"
import type { DiffSummaryBlock } from "../types"

/** The rendered review diff (filled by a later change; minimal for now). */
export function DiffSummary({ b }: { b: DiffSummaryBlock }) {
  return (
    <div className="my-3 space-y-3 text-[13px]">
      {b.truncated && (
        <p role="note" className="rounded-md bg-status-wait-soft px-3 py-1.5 text-status-wait">Showing {b.truncated.shown} of {b.truncated.total} changes</p>
      )}
      {b.reasons.length > 0 && (
        <div>
          <p className="text-[12px] font-medium text-muted-foreground">Why this changed</p>
          <ul className="mt-1 space-y-0.5">
            {b.reasons.map((r, i) => <li key={i}>{r.label}: {r.from} → {r.href ? <RefLink refText={r.href} label={r.to} /> : r.to}</li>)}
          </ul>
        </div>
      )}
      {b.ref_bumps > 0 && <p className="text-muted-foreground">{b.ref_bumps} references updated</p>}
      {b.groups.map((g, i) => (
        <div key={i}>
          <p className="font-medium">{g.title}</p>
          <ul className="mt-1 space-y-1">
            {g.changes.map((c, j) => (
              <li key={j} className="grid gap-0.5">
                <span className="text-[12px] text-muted-foreground">{c.label}</span>
                <span className="text-muted-foreground line-through"><Inlines runs={c.old} /></span>
                <span className="rounded-sm bg-status-ok-soft px-1"><Inlines runs={c.new} /></span>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  )
}
