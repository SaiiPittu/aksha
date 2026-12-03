// The offline world web: the fictional pages a bundled world serves to the agent's fetch tool.
// Every one of its hosts ends in `.example` (a name reserved by RFC 2606 that resolves nowhere
// on the real internet; see the bundled worlds' README). The app never loads these pages from
// the network: a link to one opens what the session read from it, in the view panel.

import type { SpanRef, ViewRef } from "./types"

/** Whether `href` is an http(s) URL on a world-web host (`*.example`). */
export function isWorldWebUrl(href: string): boolean {
  try {
    const u = new URL(href.trim())
    return (u.protocol === "http:" || u.protocol === "https:") && /^([a-z0-9-]+\.)+example$/.test(u.hostname.toLowerCase())
  } catch { return false }
}

/** The record ID the runtime gives the page at `url`: `web/<host><path>`, root as `/index`, query kept. */
export function webRecordId(url: string): string {
  const u = new URL(url.trim())
  const path = u.pathname.replace(/\/+$/, "") || "/index"
  return `web/${u.hostname.toLowerCase()}${path}${u.search}`
}

/** The offline view of one world-web page: the excerpts this session minted from it, as text. */
export function worldPageView(url: string, spans: Record<string, SpanRef> = {}): ViewRef {
  const record = webRecordId(url)
  const where = record.replace(/^web\//, "")
  const quotes = Object.values(spans).filter((s) => s.recordId === record)
  const body = [
    `${url}`,
    "",
    "Offline world web page. The app does not load it from the internet.",
    "",
    ...(quotes.length
      ? ["Excerpts this session read from it:", "", ...quotes.flatMap((s) => [`${s.id}${s.start != null ? ` (characters ${s.start} to ${s.end})` : ""}`, s.quote ?? "(no quote stored)", ""])]
      : ["This session has no excerpts from this page."]),
  ].join("\n").trimEnd()
  return { id: `web:${record}`, kind: "text", title: where, source: "url", text: { language: "text", body } }
}
