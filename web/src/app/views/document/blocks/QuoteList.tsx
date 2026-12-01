import { useState } from "react"
import { CiteChip } from "../inline"
import type { QuoteListBlock } from "../types"

/** Quotes as content: the first `show`, then "Show all N". */
export function QuoteList({ b }: { b: QuoteListBlock }) {
  const [all, setAll] = useState(false)
  const shown = all ? b.quotes : b.quotes.slice(0, b.show)
  return (
    <div className="my-2">
      <ul className="space-y-1.5">
        {shown.map((q, i) => (
          <li key={i} className="border-l-2 border-border pl-3 text-[13px] leading-5">
            <span className="break-words whitespace-pre-wrap">{q.text}</span>
            {q.cite && <CiteChip cite={q.cite} />}
            {q.meta?.length ? <span className="block text-[11.5px] text-muted-foreground">{q.meta.join(" · ")}</span> : null}
          </li>
        ))}
      </ul>
      {b.quotes.length > b.show && (
        <button type="button" onClick={() => setAll(!all)} className="mt-1.5 text-[12px] text-muted-foreground hover:text-foreground">
          {all ? "Show fewer" : `Show all ${b.quotes.length}`}
        </button>
      )}
    </div>
  )
}
