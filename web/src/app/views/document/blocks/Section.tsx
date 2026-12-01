import { useState } from "react"
import { ChevronRight } from "lucide-react"
import { cn } from "@/lib/utils"
import { BlockList } from "../BlockView"
import type { SectionBlock } from "../types"

/** A titled, collapsible part of the document. */
export function Section({ b }: { b: SectionBlock }) {
  const [open, setOpen] = useState(!b.collapsed)
  return (
    <section className="mt-5 mb-2" aria-label={b.title}>
      <h2 className="text-[15px] font-semibold tracking-tight">
        <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className="group -ml-1 flex w-full items-center gap-1 rounded px-1 text-left hover:bg-muted/60">
          <ChevronRight aria-hidden className={cn("size-4 shrink-0 text-muted-foreground transition-transform", open && "rotate-90")} />
          <span className="min-w-0 break-words">{b.title}</span>
          {b.count != null && <span className="ml-1 text-[12px] font-normal text-muted-foreground tabular-nums">{b.count}</span>}
        </button>
      </h2>
      {open && <div className="pl-5 @max-[520px]:pl-0"><BlockList blocks={b.children} /></div>}
    </section>
  )
}
