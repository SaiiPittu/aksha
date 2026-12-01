import { cn } from "@/lib/utils"
import type { HeadingBlock } from "../types"

export function Heading({ b }: { b: HeadingBlock }) {
  const H = b.level === 2 ? "h2" : "h3"
  return (
    <H className={cn("flex items-baseline gap-2 font-semibold tracking-tight", b.level === 2 ? "mt-6 mb-2 text-[15px]" : "mt-4 mb-1.5 text-[13.5px]")}>
      <span>{b.text}</span>
      {b.count != null && <span className="text-[12px] font-normal text-muted-foreground tabular-nums">{b.count}</span>}
    </H>
  )
}
