// "See the impact" of an applied correction: the right-panel view kind `impact` (the Change
// impact panel, which reads `GET /impact?correction=K-…`). The panel and its `impactView` come
// from the artifact-graph change, exported by the session feature; this adapter uses that
// export when the build has it and otherwise builds the same view ref, so the call site reads
// `openView(impactView({ correction }))` either way. Whether the panel can render it is
// `rendersKind("impact")`; until it can, the button is disabled with a tooltip.

import * as session from "@/features/session"
import type { ViewRef } from "@/features/session/types"

type ImpactQuery = { sinceSeq?: number; correction?: string; session?: string }
type ImpactViewFn = (q: ImpactQuery) => ViewRef

/** The session feature's `impactView`, when this build exports one. */
const exported = (session as unknown as { impactView?: ImpactViewFn }).impactView

/** The view the impact panel opens for one change (here, one correction). */
export function impactView(q: ImpactQuery): ViewRef {
  if (exported) return exported(q)
  const what = q.correction ? q.correction : `seq-${q.sinceSeq ?? 0}`
  const v = {
    id: `impact:${what}${q.session ? `:${q.session}` : ""}`, kind: "impact", source: "run",
    title: q.correction ? `Impact · ${q.correction}` : "Change impact", impact: { ...q },
  }
  return v as unknown as ViewRef
}
