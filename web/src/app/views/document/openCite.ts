// Opening a cited source in the view panel: shared by a document's cite chips and the
// chat thread's span chips, so a citation opens the same way wherever it is shown.

import { useMemo } from "react"
import { useQueryClient } from "@tanstack/react-query"
import { endpoints, keys, type DocumentRow } from "@/api"
import { artifactView, kindForMedia } from "@/features/session/reducer"
import type { SpanRef, ViewRef } from "@/features/session/types"
import { spanLocatorView } from "@/features/session/spans"
import type { Cite } from "./types"

export const docView = (d: DocumentRow, highlight?: string): ViewRef => ({
  id: `input:${d.path}@v${d.version}`, kind: kindForMedia(d.media_type ?? undefined, d.path), title: d.path, source: "input",
  version: `v${d.version}`, versions: (d.versions.length ? d.versions : [d.version]).map((x) => `v${x}`), docKey: d.doc_key, mediaType: d.media_type ?? undefined,
  ...(highlight ? { highlight } : {}),
})

/** A quote with no openable source: shown as text in its own tab. */
export const quoteView = (label: string, body: string, id: string): ViewRef => ({ id: `citation:${id}`, kind: "text", title: label, source: "citation", text: { language: "text", body } })

export function useOpenCite(onOpen?: (v: ViewRef) => void) {
  const qc = useQueryClient()
  return useMemo(() => {
    const openFile = async (raw: string, quote?: string) => {
      const path = raw.replace(/^record:/, "").replace(/^input\//, "").replace(/@sha256:.*$/, "")
      let docs: DocumentRow[] = []
      try { docs = await qc.fetchQuery({ queryKey: keys.documents, queryFn: endpoints.reads.documents, staleTime: 30_000 }) } catch { /* shown as a quote below */ }
      const d = docs.find((x) => x.path === path || x.path.endsWith(`/${path}`))
      onOpen?.(d ? docView(d, quote) : quoteView(path, `${quote ?? ""}\n\nFrom ${path} (not among your uploaded files).`.trim(), path))
    }
    const openCite = (c: Cite) => {
      if (c.form === "artifact" && c.artifact) return onOpen?.(artifactView(c.artifact))
      const file = c.file ?? (c.recordId?.startsWith("input/") ? c.recordId : undefined)
      if (file) return void openFile(file, c.quote)
      const where = c.recordId ? c.recordId.replace(/^web\//, "") : c.form === "statement" ? "your answer in this conversation" : "the cited source"
      onOpen?.(quoteView(c.form === "statement" ? `Your answer ${c.target ?? ""}`.trim() : `Quote ${c.target ?? ""}`.trim(),
        `${c.quote ?? "(no quote stored with this cite)"}\n\nFrom ${where}${c.target ? `, span ${c.target}` : ""}.`, c.recordId ?? c.target ?? "quote"))
    }
    /** A minted span: an uploaded file opens at the span's offsets; anything else opens its locator. */
    const openSpan = async (s: SpanRef) => {
      if (!s.recordId.startsWith("input/")) return onOpen?.(spanLocatorView(s))
      const path = s.recordId.replace(/^input\//, "")
      let docs: DocumentRow[] = []
      try { docs = await qc.fetchQuery({ queryKey: keys.documents, queryFn: endpoints.reads.documents, staleTime: 30_000 }) } catch { /* the locator below */ }
      const d = docs.find((x) => x.path === path || x.path.endsWith(`/${path}`))
      if (!d) return onOpen?.(spanLocatorView(s))
      const base = docView(d)
      onOpen?.({ ...base, id: `${base.id}#${s.id}`, span: { id: s.id, start: s.start, end: s.end, version: s.version } })
    }
    return { openFile, openCite, openSpan }
  }, [qc, onOpen])
}
