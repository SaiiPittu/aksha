import { InlineRun, Inlines, ProposeButton } from "../inline"
import type { PullQuoteBlock } from "../types"

/** Large question or verdict text. */
export function PullQuote({ b }: { b: PullQuoteBlock }) {
  return (
    <figure className="group/field my-3 border-l-[3px] border-foreground/15 py-0.5 pl-4">
      <blockquote className="text-[16px] leading-snug font-medium text-balance break-words">{b.text}<ProposeButton pointer={b.pointer} /></blockquote>
      {(b.pill || b.cite?.length) && (
        <figcaption className="mt-1.5 flex flex-wrap items-center gap-1.5 text-[12px] text-muted-foreground">
          {b.pill && <InlineRun run={b.pill} />}
          {b.cite?.length ? <Inlines runs={b.cite} /> : null}
        </figcaption>
      )}
    </figure>
  )
}
