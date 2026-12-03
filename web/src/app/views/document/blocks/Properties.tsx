import { Inlines, ProposeButton } from "../inline"
import type { PropertiesBlock } from "../types"

/** Key and value rows; below 520 px of container width the label stacks over the value. */
export function Properties({ b }: { b: PropertiesBlock }) {
  return (
    <dl className="my-3 grid grid-cols-1 gap-x-4 gap-y-1.5 text-[13px] @[520px]:grid-cols-[minmax(7rem,11rem)_1fr]">
      {b.rows.map((r, i) => (
        <div key={i} className="contents">
          <dt className="pt-0.5 text-[12.5px] text-muted-foreground @max-[520px]:pt-1.5 @max-[520px]:text-[11.5px] @max-[520px]:font-medium">{r.label}</dt>
          <dd className="group/field min-w-0 break-words">
            <Inlines runs={r.value} />
            <ProposeButton pointer={r.pointer} label={r.label} />
            {r.provenance?.length ? <span className="ml-1.5 text-[11.5px] text-muted-foreground"><Inlines runs={r.provenance} /></span> : null}
          </dd>
        </div>
      ))}
    </dl>
  )
}
