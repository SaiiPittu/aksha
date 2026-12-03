import { cn } from "@/lib/utils"
import { formatDate, ProposeButton, toneText } from "../inline"
import type { TimelineBlock } from "../types"

export function Timeline({ b }: { b: TimelineBlock }) {
  return (
    <ol className="my-2 border-l pl-4 text-[13px]">
      {b.events.map((e, i) => (
        <li key={i} className="group/field relative py-1">
          <span aria-hidden className={cn("absolute top-[11px] -left-[21px] size-2 rounded-full bg-border", e.tone && toneText[e.tone], e.tone && "bg-current")} />
          <time dateTime={e.date} className="mr-2 text-[12px] whitespace-nowrap text-muted-foreground tabular-nums">{formatDate(e.date)}</time>
          <span>{e.label}</span>
          <ProposeButton pointer={e.pointer} label={e.label} />
          {e.detail && <span className="block text-[12px] text-muted-foreground">{e.detail}</span>}
        </li>
      ))}
    </ol>
  )
}
