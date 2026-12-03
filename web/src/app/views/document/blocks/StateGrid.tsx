import { Star } from "lucide-react"
import { cn } from "@/lib/utils"
import { BlockList } from "../BlockView"
import { Pill, ProposeButton } from "../inline"
import { ScrollFrame } from "../ScrollFrame"
import { GRID_STATE, enumLabel } from "../labels"
import type { StateGridBlock } from "../types"

const stateOf = (s: string) => GRID_STATE[s] ?? enumLabel(s)

/** Elements against families. A table from 520 px of container width; below it, one card per
 *  element with its family states as a list. States carry a glyph and a word. */
export function StateGrid({ b }: { b: StateGridBlock }) {
  const flagged = (row: string) => {
    const states = b.cols.map((c) => b.cells[row]?.[c.id]?.state).filter(Boolean)
    return !!b.row_flag && states.length > 0 && states.every((s) => s === "not_found")
  }
  const used = [...new Set(Object.values(b.cells).flatMap((r) => Object.values(r).map((c) => c.state)))]
  const details = b.rows.flatMap((r) => b.cols.flatMap((c) => {
    const cell = b.cells[r.id]?.[c.id]
    return cell?.detail?.length ? [{ r, c, detail: cell.detail }] : []
  }))
  return (
    <div className="my-3">
      <ScrollFrame columns={b.cols.length + 1} label="Elements against families" className="@max-[520px]:hidden">
        <table className="w-full border-collapse text-[12.5px]">
          <thead>
            <tr className="border-b bg-muted/40">
              <th scope="col" className="sticky left-0 bg-muted px-2.5 py-1.5 text-left text-[11.5px] font-medium text-muted-foreground">Element</th>
              {b.cols.map((c) => (
                <th key={c.id} scope="col" className="px-2.5 py-1.5 text-left text-[11.5px] font-medium whitespace-nowrap text-muted-foreground">
                  {c.starred && <Star className="mr-1 inline size-3 fill-current align-[-1px] text-status-wait" aria-label="Closest" />}{c.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {b.rows.map((r) => (
              <tr key={r.id} className="border-b align-top last:border-b-0">
                <th scope="row" className="sticky left-0 bg-background px-2.5 py-2 text-left font-medium">
                  <span className="break-words">{r.label}</span>
                  {flagged(r.id) && <span className="mt-1 block"><Pill text={b.row_flag!} tone="warn" icon="◆" /></span>}
                </th>
                {b.cols.map((c) => {
                  const cell = b.cells[r.id]?.[c.id]
                  const s = cell ? stateOf(cell.state) : undefined
                  return <td key={c.id} className="group/field px-2.5 py-2">{s ? <Pill text={s.text} tone={s.tone} icon={s.icon} /> : <span className="text-muted-foreground">–</span>}<ProposeButton pointer={cell?.pointer} label={`${r.label} · ${c.label}`} /></td>
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </ScrollFrame>
      <ul className="hidden space-y-2 @max-[520px]:block">
        {b.rows.map((r) => (
          <li key={r.id} className="rounded-lg border px-3 py-2 text-[13px]">
            <p className="font-medium">{r.label}</p>
            {flagged(r.id) && <Pill text={b.row_flag!} tone="warn" icon="◆" className="mt-1" />}
            <ul className="mt-1 space-y-1">
              {b.cols.map((c) => {
                const cell = b.cells[r.id]?.[c.id]
                const s = cell ? stateOf(cell.state) : undefined
                return (
                  <li key={c.id} className="group/field flex items-center justify-between gap-2">
                    <span className="truncate text-[12px] text-muted-foreground">{c.starred && "★ "}{c.label}</span>
                    <span className="inline-flex items-center">{s ? <Pill text={s.text} tone={s.tone} icon={s.icon} /> : <span className="text-muted-foreground">–</span>}<ProposeButton pointer={cell?.pointer} label={`${r.label} · ${c.label}`} /></span>
                  </li>
                )
              })}
            </ul>
          </li>
        ))}
      </ul>
      {b.legend !== false && used.length > 0 && (
        <p className="mt-1.5 flex flex-wrap gap-x-3 gap-y-1 text-[11.5px] text-muted-foreground" aria-label="Legend">
          {used.map((s) => { const l = stateOf(s); return <span key={s} className="inline-flex items-center gap-1"><span aria-hidden>{l.icon}</span>{l.text}</span> })}
          {b.cols.some((c) => c.starred) && <span className="inline-flex items-center gap-1"><span aria-hidden>★</span>closest</span>}
        </p>
      )}
      {details.length > 0 && (
        <details className="mt-2 text-[13px]">
          <summary className={cn("cursor-pointer text-[12.5px] text-muted-foreground hover:text-foreground")}>Evidence for each cell ({details.length})</summary>
          <div className="mt-1 space-y-2">
            {details.map(({ r, c, detail }) => (
              <div key={`${r.id}|${c.id}`}>
                <p className="text-[12px] font-medium">{r.label} · {c.label}</p>
                <BlockList blocks={detail} />
              </div>
            ))}
          </div>
        </details>
      )}
    </div>
  )
}
