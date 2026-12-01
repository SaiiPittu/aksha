import { cn } from "@/lib/utils"
import { BlockList } from "../BlockView"
import { toneBorder, toneText } from "../inline"
import { toneGlyph } from "../labels"
import type { CalloutBlock, Tone } from "../types"

const bg: Record<Tone, string> = {
  success: "bg-status-ok-soft/60", warn: "bg-status-wait-soft/60", danger: "bg-status-bad-soft/60", info: "bg-status-run-soft/60", muted: "bg-muted/50",
}

/** Conflicts, flags, counsel questions and empty states. */
export function Callout({ b }: { b: CalloutBlock }) {
  const role = b.tone === "danger" || b.tone === "warn" ? "note" : undefined
  return (
    <section role={role} aria-label={b.title} className={cn("my-3 rounded-lg border px-3.5 py-2.5", bg[b.tone], toneBorder[b.tone])}>
      <p className={cn("flex items-start gap-2 text-[13px] font-semibold", toneText[b.tone])}>
        <span aria-hidden className="mt-px text-[11px]">{b.icon ?? toneGlyph(b.tone)}</span>
        <span className="text-foreground">{b.title}</span>
      </p>
      {b.body?.length ? <div className="mt-1 pl-5 text-[13px] @max-[520px]:pl-0 [&>*:first-child]:mt-1 [&>*:last-child]:mb-0.5"><BlockList blocks={b.body} /></div> : null}
    </section>
  )
}
