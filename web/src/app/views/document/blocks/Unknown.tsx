import { CiteChip, Inlines } from "../inline"
import { enumLabel } from "../labels"
import type { UnknownBlock } from "../types"

/** What is still unknown, never a blank: a dashed grey row with the question and why. */
export function Unknown({ b }: { b: UnknownBlock }) {
  return (
    <div className="my-1 flex items-start gap-2 rounded-md border border-dashed border-muted-foreground/40 px-2.5 py-1.5 text-[12.5px] leading-5 text-muted-foreground">
      <span aria-hidden className="mt-px font-semibold">?</span>
      <span className="min-w-0">
        <span className="text-foreground/80">{b.question}</span>
        {b.reason && <span className="ml-1.5 whitespace-nowrap">· {enumLabel(b.reason).text}</span>}
        {b.cite && <CiteChip cite={b.cite} />}
        {b.checked?.length ? <span className="block text-[11.5px]">Checked: {b.checked.join(", ")}</span> : null}
        {b.extra?.length ? <span className="block text-[11.5px]"><Inlines runs={b.extra} /></span> : null}
      </span>
    </div>
  )
}
