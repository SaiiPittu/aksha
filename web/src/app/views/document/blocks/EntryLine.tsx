import { CiteChip, formatDate, Pill, ProposeButton } from "../inline"
import { enumLabel } from "../labels"
import type { EntryLineBlock } from "../types"

const host = (p: string) => p.replace(/^https?:\/\//, "").replace(/^record:/, "").replace(/^web\//, "").split("/")[0]

/** One sourced value: the value, its label, page and date, and its chip. */
export function EntryLine({ b }: { b: EntryLineBlock }) {
  const l = b.label ? enumLabel(b.label) : undefined
  const meta = [b.note, b.page && host(b.page), b.date && formatDate(b.date)].filter(Boolean).join(" · ")
  return (
    <div className="group/field my-1 text-[13px] leading-5">
      <span className="break-words">{b.value}</span>
      {b.cite && <CiteChip cite={b.cite} />}
      <ProposeButton pointer={b.pointer} />
      {(l && b.label !== "fact") || meta || b.from_artifact ? (
        <span className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[11.5px] text-muted-foreground">
          {l && b.label !== "fact" && <Pill text={l.text} tone={l.tone} icon={l.icon} />}
          {meta && <span>{meta}</span>}
          {b.from_artifact && <span title={b.from_artifact}>from {b.from_artifact.split(/[./@]/)[1] ?? "another output"}</span>}
        </span>
      ) : null}
    </div>
  )
}
