import { Braces } from "lucide-react"
import { useDoc } from "../inline"
import type { RawHintBlock } from "../types"

/** A small link to the same data in Raw JSON. */
export function RawHint({ b }: { b: RawHintBlock }) {
  const { openRaw } = useDoc()
  return (
    <p className="mt-6 text-[12px] text-muted-foreground">
      <button type="button" onClick={() => openRaw?.(b.pointer)} className="inline-flex items-center gap-1 hover:text-foreground">
        <Braces className="size-3" aria-hidden />Open in Raw JSON{b.pointer ? ` at ${b.pointer}` : ""}
      </button>
    </p>
  )
}
