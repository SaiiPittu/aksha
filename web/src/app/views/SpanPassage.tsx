import { Quote } from "lucide-react"
import type { ViewRef } from "@/features/session/types"
import { spanChars } from "@/features/session/spans"

/** The cited span of an opened file: its passage cut from the file at the span's offsets, as plain text. */
export function SpanPassage({ span, loading }: { span: NonNullable<ViewRef["span"]>; loading?: boolean }) {
  const passage = span.passage
  return (
    <section aria-label={`Cited passage ${span.id}`} data-span-passage={span.id} className="shrink-0 border-b bg-status-wait-soft/40 px-3 py-2 text-[12.5px]">
      <div className="flex items-center gap-1.5 text-muted-foreground">
        <Quote className="size-3.5" /><span className="font-medium text-foreground">Cited passage</span>
        <span className="font-mono">{span.id}</span><span>· {spanChars(span)}</span>
      </div>
      {passage
        ? <mark className="mt-1.5 block max-h-32 overflow-auto rounded-sm border-l-2 border-status-wait bg-transparent pl-2.5 leading-5 whitespace-pre-wrap text-foreground">{passage}</mark>
        : <p className="mt-1 text-muted-foreground">{loading ? "Loading the file…" : "The passage is not in this file's text (a binary file, or the file changed since)."}</p>}
    </section>
  )
}
