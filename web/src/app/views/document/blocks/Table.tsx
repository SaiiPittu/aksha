import { ArrowUpRight } from "lucide-react"
import { cn } from "@/lib/utils"
import { Inlines, ProposeButton, useDoc } from "../inline"
import { ScrollFrame } from "../ScrollFrame"
import type { TableBlock } from "../types"

/** Cells take inline runs. At 520 px of container width or more it is a table that scrolls
 *  in its own frame with the first column sticky; below that, `narrow: "cards"` shows one
 *  card per row. */
/** A row as a person names it: its first cell's text ("P-01"), else its number. */
const rowName = (b: TableBlock, i: number) => {
  const first = b.columns[0] && b.rows[i].cells[b.columns[0].id]
  const text = first?.map((r) => ("text" in r && typeof r.text === "string" ? r.text : "ref" in r ? r.ref : "")).join(" ").trim()
  return text && text.length <= 40 ? text : `row ${i + 1}`
}
const cellName = (b: TableBlock, i: number, label: string, j: number) => (j === 0 ? `${label}, row ${i + 1}` : `${label} of ${rowName(b, i)}`)

export function Table({ b }: { b: TableBlock }) {
  const { openRef } = useDoc()
  const [first, ...rest] = b.columns
  const open = (href?: string) => href && (
    <button type="button" data-opens-view="" aria-label={`Open ${href}`} onClick={() => openRef?.(href)}
      className="inline-grid size-5 place-items-center rounded text-muted-foreground hover:bg-muted hover:text-foreground">
      <ArrowUpRight className="size-3.5" />
    </button>
  )
  return (
    <div className="my-3">
      <ScrollFrame columns={b.columns.length} label={b.caption ?? `Table of ${first?.label ?? "rows"}`} className={cn(b.narrow === "cards" && "@max-[520px]:hidden")}>
        <table className="w-full border-collapse text-left text-[12.5px]">
          {b.caption && <caption className="sr-only">{b.caption}</caption>}
          <thead>
            <tr className="border-b bg-muted/40">
              {b.columns.map((c, i) => (
                <th key={c.id} scope="col" style={c.width ? { width: c.width } : undefined}
                  className={cn("px-2.5 py-1.5 align-bottom text-[11.5px] font-medium whitespace-nowrap text-muted-foreground", i === 0 && "sticky left-0 z-[1] bg-muted")}>
                  {c.label}
                </th>
              ))}
              {b.rows.some((r) => r.href) && <th className="w-7"><span className="sr-only">Open</span></th>}
            </tr>
          </thead>
          <tbody>
            {b.rows.map((r, i) => (
              <tr key={i} className="border-b align-top last:border-b-0">
                {b.columns.map((c, j) => (
                  <td key={c.id} className={cn("group/field px-2.5 py-2", j === 0 && "sticky left-0 z-[1] bg-background font-medium")}>
                    <div data-slot="cell" className={cn("min-w-[6rem] leading-5 [overflow-wrap:anywhere]", j === 0 ? "max-w-[11rem]" : "max-w-[17rem]")}>
                      {r.cells[c.id]?.length ? <Inlines runs={r.cells[c.id]} className="leading-5" /> : <span className="text-muted-foreground">–</span>}
                      <ProposeButton pointer={r.pointers?.[c.id]} label={cellName(b, i, c.label, j)} />
                    </div>
                  </td>
                ))}
                {b.rows.some((x) => x.href) && <td className="px-1 py-1.5">{open(r.href)}</td>}
              </tr>
            ))}
          </tbody>
        </table>
      </ScrollFrame>
      {b.narrow === "cards" && first && (
        <ul className="hidden space-y-2 @max-[520px]:block" aria-label={b.caption ?? "Rows"}>
          {b.rows.map((r, i) => (
            <li key={i} className="rounded-lg border px-3 py-2 text-[13px]">
              <div className="flex items-start gap-2 font-medium">
                <span className="group/field min-w-0 flex-1">{r.cells[first.id]?.length ? <Inlines runs={r.cells[first.id]} /> : "–"}<ProposeButton pointer={r.pointers?.[first.id]} label={cellName(b, i, first.label, 0)} /></span>{open(r.href)}
              </div>
              <dl className="mt-1 space-y-1">
                {rest.filter((c) => r.cells[c.id]?.length).map((c) => (
                  <div key={c.id} className="group/field">
                    <dt className="text-[11px] font-medium text-muted-foreground">{c.label}</dt>
                    <dd className="min-w-0 break-words"><Inlines runs={r.cells[c.id]} /><ProposeButton pointer={r.pointers?.[c.id]} label={cellName(b, i, c.label, 1)} /></dd>
                  </div>
                ))}
              </dl>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
