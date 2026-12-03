// An artifact as a readable document, with Raw JSON one click away. The blocks come from the
// server when it sends `document`, else from the shell's generic expander over the content.

import { useMemo, useState } from "react"
import { useQueryClient } from "@tanstack/react-query"
import { endpoints, keys, type DocumentRow } from "@/api"
import { artifactView, kindForMedia } from "@/features/session/reducer"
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

const docView = (d: DocumentRow): ViewRef => ({
  id: `input:${d.path}@v${d.version}`, kind: kindForMedia(d.media_type ?? undefined, d.path), title: d.path, source: "input",
  version: `v${d.version}`, versions: (d.versions.length ? d.versions : [d.version]).map((x) => `v${x}`), docKey: d.doc_key, mediaType: d.media_type ?? undefined,
})

/** A quote with no openable source: shown as text in its own tab. */
const quoteView = (label: string, body: string, id: string): ViewRef => ({ id: `citation:${id}`, kind: "text", title: label, source: "citation", text: { language: "text", body } })

/** Rendered by default; a segmented control at the top switches to Raw JSON (the existing tree). */
export function DocumentPane({ view, onOpen }: { view: ViewRef; onOpen?: (v: ViewRef) => void }) {
  const [mode, setModeRaw] = useState<ContentMode>(readMode)
  const [focus, setFocus] = useState<string>()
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
  const qc = useQueryClient()
  const viewer = useViewerOrNull()
  const [proposing, setProposing] = useState<ProposeTarget | null>(null)
  const ref = viewer && canCommand(viewer.role) ? correctableRef(view) : undefined

  const actions = useMemo<DocActions>(() => {
    const openFile = async (raw: string, quote?: string) => {
      const path = raw.replace(/^record:/, "").replace(/^input\//, "").replace(/@sha256:.*$/, "")
      let docs: DocumentRow[] = []
      try { docs = await qc.fetchQuery({ queryKey: keys.documents, queryFn: endpoints.reads.documents, staleTime: 30_000 }) } catch { /* shown as a quote below */ }
      const d = docs.find((x) => x.path === path || x.path.endsWith(`/${path}`))
      onOpen?.(d ? docView(d) : quoteView(path, `${quote ?? ""}\n\nFrom ${path} (not among your uploaded files).`.trim(), path))
    }
    const openCite = (c: Cite) => {
      if (c.form === "artifact" && c.artifact) return onOpen?.(artifactView(c.artifact))
      const file = c.file ?? (c.recordId?.startsWith("input/") ? c.recordId : undefined)
      if (file) return void openFile(file, c.quote)
      const where = c.recordId ? c.recordId.replace(/^web\//, "") : c.form === "statement" ? "your answer in this conversation" : "the cited source"
      onOpen?.(quoteView(c.form === "statement" ? `Your answer ${c.target ?? ""}`.trim() : `Quote ${c.target ?? ""}`.trim(),
        `${c.quote ?? "(no quote stored with this cite)"}\n\nFrom ${where}${c.target ? `, span ${c.target}` : ""}.`, c.recordId ?? c.target ?? "quote"))
    }
    const proposeCorrection = ref
      ? (pointer: string, label: string) => setProposing({ target: { kind: "artifact", ref, pointer, label }, current: valueAt(view.json, pointer) })
      : undefined
    return { openCite, openRef: (r) => onOpen?.(artifactView(r)), openFile: (p) => void openFile(p), openRaw: (pointer) => onRaw?.(pointer), proposeCorrection }
  }, [onOpen, onRaw, qc, ref, view.json])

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
