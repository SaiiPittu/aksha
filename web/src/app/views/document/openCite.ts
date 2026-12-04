// Opening a cited source in the view panel: shared by an artifact's Citations tab, a document's
// cite chips and the chat thread's span chips, so a citation opens the same way wherever it is.

import { useMemo } from "react"
import { useQueryClient } from "@tanstack/react-query"
import { endpoints, keys, type DocumentRow } from "@/api"
import { artifactAt, kindForMedia } from "@/features/session/reducer"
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

/** Anything that cites a source: a Citations-tab row (the read's `citations[]`) or a cite chip. */
export interface CiteLike {
  form?: string; target?: string; recordId?: string; quote?: string
  artifact?: string; path?: string; file?: string
  source?: string; version?: string; start?: number; end?: number
}

/** The minted span a span or statement cite names, from the cite's own locator fields or the
 *  session's span index; undefined when neither knows its record. */
export function spanOfCite(c: CiteLike, spans?: Record<string, SpanRef>): SpanRef | undefined {
  if (c.form !== "span" && c.form !== "statement") return undefined
  if (!c.target) return undefined
  const known = spans?.[c.target]
  const recordId = c.recordId ?? known?.recordId
  if (!recordId) return undefined
  return {
    id: c.target, recordId,
    source: c.source ?? known?.source ?? (c.form === "statement" ? "statement" : undefined),
    version: c.version ?? known?.version, start: c.start ?? known?.start, end: c.end ?? known?.end,
  }
}

/** The artifact version an artifact cite names (a chip's `artifact`, a row's `target`). */
const artifactOf = (c: CiteLike) => (c.form === "artifact" ? c.artifact ?? c.target : undefined)

/** Whether a cite names a source the panel can open. */
export const citeOpens = (c: CiteLike, spans?: Record<string, SpanRef>) =>
  !!artifactOf(c)?.includes("@") || !!c.file || !!spanOfCite(c, spans)

/** Opens cited sources in the view panel. One implementation for the Citations tab, a document's
 *  cite chips and the model text's span chips, so a citation opens the same way wherever it is. */
export function useOpenCite(onOpen?: (v: ViewRef) => void, spans?: Record<string, SpanRef>) {
  const qc = useQueryClient()
  return useMemo(() => {
    const documents = async () => {
      try { return await qc.fetchQuery({ queryKey: keys.documents, queryFn: endpoints.reads.documents, staleTime: 30_000 }) } catch { return [] as DocumentRow[] }
    }
    const find = (docs: DocumentRow[], path: string) => docs.find((x) => x.path === path || x.path.endsWith(`/${path}`))
    const openFile = async (raw: string, quote?: string) => {
      const path = raw.replace(/^record:/, "").replace(/^input\//, "").replace(/@sha256:.*$/, "")
      const d = find(await documents(), path)
      onOpen?.(d ? docView(d, quote) : quoteView(path, `${quote ?? ""}\n\nFrom ${path} (not among your uploaded files).`.trim(), path))
    }
    /** A minted span: an uploaded file opens at the span's offsets; anything else opens its locator. */
    const openSpan = async (s: SpanRef, quote?: string) => {
      const locator = () => onOpen?.(spanLocatorView(s, { quote, spans }))
      if (!s.recordId.startsWith("input/")) return locator()
      const d = find(await documents(), s.recordId.replace(/^input\//, ""))
      if (!d) return locator()
      if (s.start == null || s.end == null) return onOpen?.(docView(d, quote))  // no offsets: find the quote
      const base = docView(d)
      onOpen?.({ ...base, id: `${base.id}#${s.id}`, span: { id: s.id, start: s.start, end: s.end, version: s.version } })
    }
    /** Opens what `c` cites; false (and nothing opened) when it names no source this app can find. */
    const openCitation = (c: CiteLike): boolean => {
      const ref = artifactOf(c)
      if (ref?.includes("@")) { onOpen?.(artifactAt(ref, c.path)); return true }
      const span = spanOfCite(c, spans)
      if (span) { void openSpan(span, c.quote); return true }
      const file = c.file ?? (c.recordId?.startsWith("input/") ? c.recordId : undefined)
      if (file) { void openFile(file, c.quote); return true }
      return false
    }
    /** A chip opens its source, or else the quote it carries as text. */
    const openCite = (c: Cite & CiteLike) => {
      if (openCitation(c)) return
      const where = c.recordId ? c.recordId.replace(/^web\//, "") : c.form === "statement" ? "your answer in this conversation" : "the cited source"
      onOpen?.(quoteView(c.form === "statement" ? `Your answer ${c.target ?? ""}`.trim() : `Quote ${c.target ?? ""}`.trim(),
        `${c.quote ?? "(no quote stored with this cite)"}\n\nFrom ${where}${c.target ? `, span ${c.target}` : ""}.`, c.recordId ?? c.target ?? "quote"))
    }
    return { openFile, openCite, openSpan, openCitation }
  }, [qc, onOpen, spans])
}
