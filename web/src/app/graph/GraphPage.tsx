import { useEffect, useRef, useState } from "react"
import { Link, useParams, useSearchParams } from "react-router"
import { MessageSquare } from "lucide-react"
import { useGraph } from "@/api"
import { Button } from "@/components/ui/button"
import { Spinner } from "@/components/ui/spinner"
import { ErrorNote } from "@/app/shell/ErrorNote"
import { PageHeader } from "@/app/pages/common"
import { ViewPanel } from "@/app/panel/ViewPanel"
import { graphNodeView, type PanelState, type ViewRef } from "@/features/session"
import { ArtifactGraph } from "./ArtifactGraph"
import type { ModelNode } from "./model"

/** `/s/:session/graph` (and `?run=R-…` for one run): the artifact graph, with the view panel for what a click opens. */
export function GraphPage() {
  const { session = "" } = useParams()
  const [params] = useSearchParams()
  const run = params.get("run") ?? undefined
  const g = useGraph(run ? { run } : { session }, { live: true })
  const [panel, setPanel] = useState<PanelState>({ mode: "closed", tabs: [] })
  const area = useRef<HTMLDivElement>(null)
  // A peek panel overlays the canvas's right side (a pinned one sits beside it): the graph fits clear of it.
  const [peekWidth, setPeekWidth] = useState(0)
  useEffect(() => {
    const aside = panel.mode === "peek" ? area.current?.querySelector<HTMLElement>("aside[data-mode=peek]") : null
    if (!aside) return
    const ro = new ResizeObserver(() => setPeekWidth(aside.offsetWidth))
    ro.observe(aside)
    return () => ro.disconnect()
  }, [panel.mode])
  const cover = panel.mode === "peek" ? { right: peekWidth } : undefined
  const open = (v: ViewRef) => setPanel((p) => ({ mode: p.mode === "closed" ? "pinned" : p.mode, tabs: p.tabs.some((t) => t.id === v.id) ? p.tabs : [...p.tabs, v], active: v.id }))
  const onNode = (n: ModelNode) => { const v = n.source ? graphNodeView(n.source) : undefined; if (v) open(v) }
  const nodes = g.data?.nodes ?? []
  const queries = nodes.filter((n) => n.type === "query").length
  const stale = nodes.filter((n) => n.latest !== false && n.type === "artifact" && n.freshness && !n.freshness.startsWith("current")).length
  return <>
    <PageHeader title="Artifact graph" sub={<>
      <span className="font-mono">{run ?? session}</span>
      {g.data && <> · {nodes.filter((n) => n.type === "record").length} inputs, {nodes.filter((n) => n.type === "artifact").length} artifact versions{queries ? `, ${queries} searches` : ""}{stale ? `, ${stale} not current` : ""}</>}
      {g.data?.as_of_seq != null && <> · as of seq {g.data.as_of_seq}</>}
    </>}>
      <Button asChild size="sm" variant="outline" className="h-7"><Link to={`/s/${encodeURIComponent(session)}`}><MessageSquare className="size-3.5" />Back to the chat</Link></Button>
    </PageHeader>
    {/* overflow-clip, not hidden: nothing inside (a focus, a panel sliding in) can scroll the page sideways. */}
    <div ref={area} className="relative flex min-h-0 min-w-0 flex-1 overflow-clip">
      <div className="min-w-0 flex-1">
        {g.error ? <div className="p-6"><ErrorNote error={g.error} /></div>
          : !g.data ? <div className="grid h-full place-items-center"><Spinner className="size-5 text-muted-foreground" /></div>
            : nodes.length === 0
              ? <div className="grid h-full place-items-center px-6 text-center text-[13px] text-muted-foreground">Nothing is recorded for this session yet: inputs and artifacts appear here once an agent reads or saves them.</div>
              : <ArtifactGraph graph={g.data} onOpen={onNode} cover={cover} />}
      </div>
      <ViewPanel panel={panel} onChange={setPanel} onClose={() => setPanel((p) => ({ ...p, mode: "closed" }))} />
    </div>
  </>
}
