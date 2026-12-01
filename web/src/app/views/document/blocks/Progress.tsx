import { cn } from "@/lib/utils"
import { toneGlyph } from "../labels"
import type { ProgressBlock, Tone } from "../types"

const bar: Record<Tone, string> = {
  success: "bg-status-ok", warn: "bg-status-wait", danger: "bg-status-bad", info: "bg-status-run", muted: "bg-muted-foreground/40",
}
const text: Record<Tone, string> = {
  success: "text-status-ok", warn: "text-status-wait", danger: "text-status-bad", info: "text-status-run", muted: "text-muted-foreground",
}

/** A completion bar; each segment also has a glyph and a word, never colour alone. */
export function Progress({ b }: { b: ProgressBlock }) {
  const total = b.segments.reduce((n, s) => n + s.count, 0)
  const summary = b.segments.map((s) => `${s.count} ${s.label.toLowerCase()}`).join(" · ")
  return (
    <div className="my-3" role="group" aria-label={`Progress: ${summary}`}>
      <div className="flex h-2 w-full gap-0.5 overflow-hidden rounded-full bg-muted" aria-hidden>
        {total > 0 && b.segments.filter((s) => s.count > 0).map((s, i) => (
          <span key={i} className={cn("h-full first:rounded-l-full last:rounded-r-full", bar[s.tone])} style={{ width: `${(s.count / total) * 100}%` }} />
        ))}
      </div>
      <p className="mt-1.5 flex flex-wrap gap-x-3 gap-y-0.5 text-[12px]">
        {b.segments.map((s, i) => (
          <span key={i} className="inline-flex items-center gap-1">
            <span aria-hidden className={cn("text-[10px]", text[s.tone])}>{toneGlyph(s.tone)}</span>
            <span className="font-medium tabular-nums">{s.count}</span>
            <span className="text-muted-foreground">{s.label.toLowerCase()}</span>
          </span>
        ))}
      </p>
    </div>
  )
}
