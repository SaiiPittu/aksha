// One upload as one line and one panel: the rows an upload carried, the line that sums them
// up ("22 files · 22 stored · publications 10 · notes 4 · …"), and the Uploads view the line
// opens. Pure: the thread, the composer and the panel all read these.

import type { UploadRow, ViewKind, ViewRef } from "./types"

const typeNames: Record<string, string> = {
  table: "Table", markdown: "Markdown", json: "JSON", text: "Text", pdf: "PDF", image: "Image", html: "HTML",
}

/** The type a row shows: Table, Markdown, JSON, Text, PDF… */
export const typeLabel = (k: ViewKind) => typeNames[k] ?? (k.startsWith("plugin:") ? k.slice(7) : k[0].toUpperCase() + k.slice(1))

const vNum = (v?: string) => {
  const n = Number((v ?? "").replace(/^v/, ""))
  return Number.isFinite(n) && n > 0 ? n : undefined
}

/** A stored file's row, from the view an upload or a document.stored fact made for it. */
export function rowOfView(v: ViewRef): UploadRow {
  const version = vNum(v.version)
  const change = v.change ?? (version && version > 1 ? "changed" : "new")
  return {
    path: v.title, kind: v.kind, status: change, version, size: v.size, view: v,
    from: change === "changed" && version ? vNum(v.versions?.[v.versions.length - 2]) ?? version - 1 : undefined,
  }
}

/**
 * True when the upload changed a file that was there before (a re-upload). Files sent again
 * with the same bytes ("unchanged") don't make one: attaching the same folder twice still reads
 * "22 files · 22 stored", which a recorded walkthrough waits for.
 */
const isReupload = (rows: UploadRow[]) => rows.some((r) => r.status === "changed")

/**
 * What a row's status reads as. A fresh upload's files are all "stored"; on a re-upload a
 * file that was not there before is "new", so the two read apart.
 */
export function shownStatus(r: UploadRow, rows: UploadRow[]): UploadRow["status"] {
  return (r.status === "new" || r.status === "unchanged") && !isReupload(rows) ? "stored" : r.status
}

/** The status as words: "stored", "changed (v1 → v2)", "new", "refused · too_large". */
export function statusText(r: UploadRow, rows: UploadRow[]): string {
  switch (shownStatus(r, rows)) {
    case "uploading": return `uploading ${r.progress ?? 0}%`
    case "changed": return `changed (v${r.from ?? (r.version ?? 2) - 1} → v${r.version ?? 2})`
    case "unchanged": return "unchanged"
    case "refused": return `refused${r.code ? ` · ${r.code}` : ""}`
    case "new": return "new"
    default: return "stored"
  }
}

export type GroupBy = "folder" | "type"

/** The top folder of a path ("publications/a.json" → "publications"); a top-level file has none. */
export const topFolder = (path: string) => (path.includes("/") ? path.slice(0, path.indexOf("/")) : undefined)

/** Folders when any file sits in one, else types. */
export const defaultGroupBy = (rows: UploadRow[]): GroupBy => (rows.some((r) => topFolder(r.path)) ? "folder" : "type")

/** Rows in groups, the largest first (then by name); each group keeps the rows' order by path. */
export function groupRows(rows: UploadRow[], by: GroupBy = defaultGroupBy(rows)): { name: string; rows: UploadRow[] }[] {
  const groups = new Map<string, UploadRow[]>()
  for (const r of rows) {
    const name = by === "folder" ? topFolder(r.path) ?? "top level" : typeLabel(r.kind)
    groups.set(name, [...(groups.get(name) ?? []), r])
  }
  return [...groups].map(([name, rs]) => ({ name, rows: [...rs].sort((a, b) => a.path.localeCompare(b.path)) }))
    .sort((a, b) => b.rows.length - a.rows.length || a.name.localeCompare(b.name))
}

const SHOW_GROUPS = 4

/**
 * The one line an upload reads as. A fresh upload: "22 files · 22 stored · publications 10 ·
 * notes 4 · …". A re-upload: "3 files · 2 changed (v1 → v2) · 1 new". Refused and uploading
 * files are counted too. The counts by top folder (else by type) follow for more than one file.
 */
export function uploadSummary(rows: UploadRow[]): string {
  const n = rows.length
  const count = (s: UploadRow["status"]) => rows.filter((r) => r.status === s).length
  const parts = [`${n} ${n === 1 ? "file" : "files"}`]
  const uploading = rows.filter((r) => r.status === "uploading")
  if (isReupload(rows)) {
    const changed = rows.filter((r) => r.status === "changed")
    if (changed.length) {
      const moves = new Set(changed.map((r) => statusText(r, rows)))
      parts.push(moves.size === 1 ? `${changed.length} ${[...moves][0]}` : `${changed.length} changed`)
    }
    if (count("new")) parts.push(`${count("new")} new`)
    if (count("unchanged")) parts.push(`${count("unchanged")} unchanged`)
  } else {
    parts.push(`${count("new") + count("stored") + count("unchanged")} stored`)
  }
  if (uploading.length) {
    const pct = Math.round(uploading.reduce((a, r) => a + (r.progress ?? 0), 0) / uploading.length)
    parts.push(`${uploading.length} uploading ${pct}%`)
  }
  if (count("refused")) parts.push(`${count("refused")} refused`)
  if (n > 1) {
    const groups = groupRows(rows)
    parts.push(...groups.slice(0, SHOW_GROUPS).map((g) => `${g.name} ${g.rows.length}`))
    if (groups.length > SHOW_GROUPS) parts.push("…")
  }
  return parts.join(" · ")
}

/** The Uploads view's ID for one upload (its message), stable across reloads of that thread. */
export const uploadsViewId = (key: string) => `uploads:${key}`

/** The Uploads view the line opens: every file of one upload, grouped, with its actions. */
export function uploadsView(key: string, rows: UploadRow[], session?: string): ViewRef {
  const n = rows.length
  return { id: uploadsViewId(key), kind: "uploads", title: `Uploads · ${n} ${n === 1 ? "file" : "files"}`, source: "input", uploads: { session, files: rows } }
}

/** "1.4 KB". */
export function fmtBytes(n?: number): string {
  if (n == null) return ""
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / 1024 / 1024).toFixed(1)} MB`
}
