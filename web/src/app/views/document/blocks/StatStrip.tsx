import { cn } from "@/lib/utils"
import { toneText } from "../inline"
import type { StatStripBlock } from "../types"

/** "5 companies · 6 pages · 9 set aside": wraps on a narrow panel. */
export function StatStrip({ b }: { b: StatStripBlock }) {
  return (
    <ul className="my-3 flex flex-wrap gap-2" aria-label="Summary">
      {b.items.map((s, i) => (
        <li key={i} className="flex min-w-[6.5rem] flex-col rounded-lg border bg-card px-3 py-2">
          <span className={cn("text-[18px] leading-tight font-semibold tabular-nums", s.tone && toneText[s.tone])}>{s.value}</span>
          <span className="text-[11.5px] text-muted-foreground">{s.label}</span>
        </li>
      ))}
    </ul>
  )
}
