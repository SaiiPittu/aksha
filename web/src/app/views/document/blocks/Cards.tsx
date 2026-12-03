import { ArrowUpRight } from "lucide-react"
import { cn } from "@/lib/utils"
import { BlockList } from "../BlockView"
import { Inlines, ProposeButton, useDoc } from "../inline"
import type { CardsBlock } from "../types"

export function Cards({ b }: { b: CardsBlock }) {
  const { openRef } = useDoc()
  return (
    <ul className={cn("my-3 grid gap-2.5", b.layout === "gallery" && "@[640px]:grid-cols-2")}>
      {b.items.map((c, i) => (
        <li key={i} className="min-w-0 rounded-lg border bg-card px-3.5 py-2.5">
          <div className="flex items-start gap-2">
            <h3 className="group/field min-w-0 flex-1 text-[13.5px] font-semibold break-words"><Inlines runs={c.title} /><ProposeButton pointer={c.pointer} /></h3>
            {c.href && (
              <button type="button" data-opens-view="" aria-label={`Open ${c.href}`} onClick={() => openRef?.(c.href!)}
                className="inline-grid size-5 shrink-0 place-items-center rounded text-muted-foreground hover:bg-muted hover:text-foreground">
                <ArrowUpRight className="size-3.5" />
              </button>
            )}
          </div>
          {c.meta?.length ? <p className="mt-0.5 text-[12px] text-muted-foreground"><Inlines runs={c.meta} /></p> : null}
          {c.body.length > 0 && <div className="mt-1 text-[13px] [&>*:last-child]:mb-0"><BlockList blocks={c.body} /></div>}
        </li>
      ))}
    </ul>
  )
}
