import { useState } from "react"
import { BlockList } from "../BlockView"
import { CiteChip, Pill, ProposeButton, QuoteText } from "../inline"
import { enumLabel } from "../labels"
import type { ClaimBlock } from "../types"

/** A finding: its label (fact or inference), the statement, and chips to the evidence. */
export function Claim({ b }: { b: ClaimBlock }) {
  const [open, setOpen] = useState(false)
  const l = enumLabel(b.label)
  const quotes = b.evidence.filter((e) => e.quote)
  return (
    <div className="my-2 rounded-lg border px-3 py-2 text-[13.5px] leading-6">
      <span title={b.label === "inference" ? "the agent's reasoning from the quotes below" : undefined}><Pill text={l.text} tone={l.tone} icon={l.icon} className="mr-1.5" /></span>
      <span className="group/field">
        <span className="break-words">{b.text}</span>
        {b.evidence.map((c, i) => <CiteChip key={i} cite={c} />)}
        <ProposeButton pointer={b.pointer} label={b.id ? `finding ${b.id}` : "this finding"} />
      </span>
      {b.id && <span className="ml-1.5 font-mono text-[10.5px] text-muted-foreground/80">{b.id}</span>}
      {b.details?.length ? <div className="mt-1 text-[12.5px]"><BlockList blocks={b.details} /></div> : null}
      {quotes.length > 0 && (
        <>
          <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className="ml-1 text-[12px] text-muted-foreground hover:text-foreground">
            {open ? "Hide quotes" : quotes.length === 1 ? "Show quote" : `Show ${quotes.length} quotes`}
          </button>
          {open && (
            <ul className="mt-1.5 space-y-1">
              {quotes.map((q, i) => (
                <li key={i} className="border-l-2 border-status-wait/50 pl-2.5 text-[12.5px] leading-5 break-words whitespace-pre-wrap text-foreground/85"><QuoteText quote={q.quote!} highlight={q.highlight} /></li>
              ))}
            </ul>
          )}
        </>
      )}
    </div>
  )
}
