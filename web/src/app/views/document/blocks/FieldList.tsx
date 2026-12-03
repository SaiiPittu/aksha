import { useState } from "react"
import { cn } from "@/lib/utils"
import { BlockList } from "../BlockView"
import { Inlines, Pill, ProposeButton } from "../inline"
import { enumLabel } from "../labels"
import type { FieldListBlock } from "../types"

type Filter = "all" | "needs_counsel_confirmation" | "missing"

/** Form-like rows with a status each; a filter appears when some rows need attention. */
export function FieldList({ b }: { b: FieldListBlock }) {
  const [filter, setFilter] = useState<Filter>("all")
  const counsel = b.fields.filter((f) => f.status === "needs_counsel_confirmation").length
  const missing = b.fields.filter((f) => f.status === "missing").length
  const shown = filter === "all" ? b.fields : b.fields.filter((f) => f.status === filter)
  const opts: [Filter, string, number][] = [["all", "All", b.fields.length], ["needs_counsel_confirmation", "Needs counsel", counsel], ["missing", "Missing", missing]]
  return (
    <div className="my-3">
      {(counsel > 0 || missing > 0) && (
        <div role="group" aria-label="Show fields" className="mb-2 inline-flex rounded-md border p-0.5 text-[12px]">
          {opts.filter(([, , n], i) => i === 0 || n > 0).map(([k, label, n]) => (
            <button key={k} type="button" aria-pressed={filter === k} onClick={() => setFilter(k)}
              className={cn("rounded px-2 py-0.5 text-muted-foreground hover:text-foreground", filter === k && "bg-muted text-foreground")}>
              {label} <span className="tabular-nums opacity-70">{n}</span>
            </button>
          ))}
        </div>
      )}
      <ul className="divide-y rounded-lg border">
        {shown.map((f, i) => {
          const st = f.status ? enumLabel(f.status) : undefined
          return (
            <li key={i} className="px-3 py-2.5 text-[13px]">
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="mr-auto font-medium">{f.label}</span>
                {f.required === true && <Pill text="Required" tone="muted" />}
                {f.required === false && <Pill text="Optional" tone="muted" />}
                {st && <Pill text={st.text} tone={st.tone} icon={st.icon} />}
              </div>
              <div className="mt-1 min-w-0 break-words text-foreground/90">
                {(f.value.length > 0 || !f.blocks?.length) && <span className="group/field"><Inlines runs={f.value} /><ProposeButton pointer={f.pointer} label={f.label} /></span>}
                {f.blocks?.length ? <BlockList blocks={f.blocks} /> : null}
              </div>
              {f.note?.length ? <p className="mt-1 text-[12.5px] text-status-wait"><Inlines runs={f.note} /></p> : null}
              {f.source?.length ? <p className="mt-1 text-[11.5px] text-muted-foreground">Source: <Inlines runs={f.source} /></p> : null}
            </li>
          )
        })}
      </ul>
    </div>
  )
}
