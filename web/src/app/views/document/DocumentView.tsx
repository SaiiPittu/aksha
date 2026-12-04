// An artifact as a readable document, with Raw JSON one click away. The blocks come from the
// server when it sends `document`, else from the shell's generic expander over the content.

import { useMemo, useState } from "react"
import { artifactView } from "@/features/session/reducer"
import { useOpenCite, type CiteLike } from "./openCite"
import type { ViewRef } from "@/features/session/types"
import { cn } from "@/lib/utils"
import { JsonView } from "../JsonView"
import { ProposeCorrectionDialog, type ProposeTarget } from "@/app/corrections/ProposeCorrection"
import { canCommand, useViewerOrNull } from "@/features/auth/principal"
import { valueAt } from "@/features/corrections/rules"
import { BlockList } from "./BlockView"
import { expandGeneric } from "./generic"
import { DocContext, type DocActions } from "./inline"
import type { ArtifactMeta, Block, Cite } from "./types"

export type ContentMode = "rendered" | "raw"
const MODE_KEY = "aksha.artifact-content-mode"

/** The viewer's last choice, for every artifact (not per artifact). */
export function readMode(): ContentMode {
  try { return localStorage.getItem(MODE_KEY) === "raw" ? "raw" : "rendered" } catch { return "rendered" }
}
function writeMode(m: ContentMode) {
  try { localStorage.setItem(MODE_KEY, m) } catch { /* storage blocked: the choice lasts this view only */ }
}

/** The blocks for a view: the server's document, else the generic expander's. */
export function documentOf(view: ViewRef): Block[] {
  if (view.document?.length) return view.document
  const [slot, v] = (view.ref ?? view.title).split("@")
  const [kind, key] = slot.split("/")
  const meta: ArtifactMeta = view.artifact ?? { kind, key, ref: view.ref, version: Number(v?.replace(/^v/, "")) || undefined, freshness: view.freshness }
  return expandGeneric(view.json, meta)
}

/** Rendered by default; a segmented control at the top switches to Raw JSON (the existing tree). */
export function DocumentPane({ view, onOpen }: { view: ViewRef; onOpen?: (v: ViewRef) => void }) {
  // An artifact cite's view opens Raw JSON at the pointer it cites.
  const [mode, setModeRaw] = useState<ContentMode>(() => (view.focus ? "raw" : readMode()))
  const [focus, setFocus] = useState<string | undefined>(view.focus)
  const setMode = (m: ContentMode) => { setModeRaw(m); writeMode(m); if (m === "rendered") setFocus(undefined) }
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex h-9 shrink-0 items-center border-b px-3">
        <div role="group" aria-label="Content view" className="inline-flex rounded-md bg-muted p-0.5 text-[12px]">
          {(["rendered", "raw"] as const).map((m) => (
            <button key={m} type="button" aria-pressed={mode === m} onClick={() => setMode(m)}
              className={cn("h-6 rounded-[5px] px-2.5 font-medium whitespace-nowrap text-muted-foreground transition-colors hover:text-foreground", mode === m && "bg-background text-foreground shadow-sm")}>
              {m === "rendered" ? "Rendered" : "Raw JSON"}
            </button>
          ))}
        </div>
      </div>
      <div className="min-h-0 flex-1">
        {mode === "raw"
          ? <JsonView key={focus ?? ""} value={view.json} focus={focus} />
          : <DocumentView view={view} onOpen={onOpen} onRaw={(pointer) => { setMode("raw"); setFocus(pointer || undefined) }} />}
      </div>
    </div>
  )
}

/** The exact version a document shows, when a correction may be proposed to it: an artifact's
 *  latest version, to a viewer who may command. Older versions and inputs offer none. */
export function correctableRef(view: ViewRef): string | undefined {
  if (view.source !== "artifact" || !view.ref || view.json === undefined) return undefined
  const slot = view.ref.split("@")[0]
  const shown = view.artifact?.version ? `v${view.artifact.version}` : view.version ?? view.ref.split("@")[1]
  const latest = view.versions?.at(-1)
  if (!shown || (latest && latest !== shown)) return undefined
  return `${slot}@${shown}`
}

export function DocumentView({ view, onOpen, onRaw }: { view: ViewRef; onOpen?: (v: ViewRef) => void; onRaw?: (pointer: string) => void }) {
  const blocks = useMemo(() => documentOf(view), [view])
  const viewer = useViewerOrNull()
  const [proposing, setProposing] = useState<ProposeTarget | null>(null)
  const ref = viewer && canCommand(viewer.role) ? correctableRef(view) : undefined

  const { openCite, openFile } = useOpenCite(onOpen)
  const actions = useMemo<DocActions>(() => {
    const proposeCorrection = ref
      ? (pointer: string, label: string) => setProposing({ target: { kind: "artifact", ref, pointer, label }, current: valueAt(view.json, pointer) })
      : undefined
    // A numbered chip opens with what the read bound to that number (record, version, offsets),
    // so it lands where the same row of the Citations tab does.
    const bound = (c: Cite): Cite & CiteLike => {
      const b = c.n != null ? view.artifact?.citations?.find((x) => x.n === c.n) : undefined
      return b ? { ...c, recordId: c.recordId ?? b.recordId, source: b.source, version: b.version, start: b.start, end: b.end } : c
    }
    return { openCite: (c) => openCite(bound(c)), openRef: (r) => onOpen?.(artifactView(r)), openFile: (p) => void openFile(p), openRaw: (pointer) => onRaw?.(pointer), proposeCorrection }
  }, [onOpen, onRaw, openCite, openFile, ref, view.json, view.artifact])

  return (
    <DocContext.Provider value={actions}>
      <article aria-label="Document" className="h-full overflow-y-auto overflow-x-hidden">
        <div className="mx-auto max-w-[780px] px-5 pt-5 pb-12 text-[13.5px] leading-6 @max-[520px]:px-4">
          <BlockList blocks={blocks} />
        </div>
      </article>
      <ProposeCorrectionDialog open={proposing} onClose={() => setProposing(null)} />
    </DocContext.Provider>
  )
}
