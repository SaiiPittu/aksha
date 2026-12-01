import type { AbsenceBlock } from "../types"

/** A stated absence. With `not_new` (a novelty search) it adds that not found is not new. */
export function Absence({ b }: { b: AbsenceBlock }) {
  return (
    <div className="my-2 rounded-md border border-dashed px-3 py-2 text-[13px] leading-5">
      <p><span aria-hidden className="mr-1.5 text-muted-foreground">○</span>{b.statement}</p>
      {b.scope && <p className="mt-0.5 text-[11.5px] text-muted-foreground">Searched: {b.scope}</p>}
      {b.not_new && <p className="mt-0.5 text-[11.5px] text-muted-foreground">Not found means this search showed no reference; it is not a finding that the element is new.</p>}
    </div>
  )
}
