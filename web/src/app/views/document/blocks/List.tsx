import { cn } from "@/lib/utils"
import { Inlines, ProposeButton } from "../inline"
import type { ListBlock } from "../types"

/** Bullets, numbers, or read-only checkboxes. */
export function List({ b }: { b: ListBlock }) {
  const L = b.ordered ? "ol" : "ul"
  return (
    <L className={cn("my-2 space-y-1 text-[13.5px]", b.checklist ? "list-none" : b.ordered ? "list-decimal pl-5" : "list-disc pl-5", "marker:text-muted-foreground")}>
      {b.items.map((it, i) => (
        <li key={i} className={cn("group/field break-words", b.checklist && "flex items-start gap-2")}>
          {b.checklist && <span role="img" aria-label="Open item" className="mt-[5px] size-3.5 shrink-0 rounded-[4px] border border-foreground/30 bg-background" />}
          <span className="min-w-0">
            {b.checklist && b.ordered && <span className="mr-1 text-muted-foreground tabular-nums">{i + 1}.</span>}
            <Inlines runs={it} />
            <ProposeButton pointer={b.pointers?.[i]} />
          </span>
        </li>
      ))}
    </L>
  )
}
