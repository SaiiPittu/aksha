import { useMemo, useState, type ReactNode } from "react"
import { Download, FileText, Package, Paperclip, Search, X } from "lucide-react"
import { requestBlob, useDocument, useGraph, type GraphNode } from "@/api"
import { Button } from "@/components/ui/button"
import { Spinner } from "@/components/ui/spinner"
import { cn } from "@/lib/utils"
import type { UploadRow, ViewRef } from "@/features/session/types"
import { artifactView } from "@/features/session/reducer"
import { defaultGroupBy, fmtBytes, groupRows, shownStatus, statusText, typeLabel, uploadSummary, type GroupBy } from "@/features/session/uploads"
import { KindIcon } from "./meta"
import { documentUrl, useLoadedView } from "./load"
import { FreshnessChip } from "./LineageView"

type Mode = "raw" | "aksha" | "used"
const modeName: Record<Mode, string> = { raw: "Raw", aksha: "Aksha view", used: "Used by" }

const statusTone: Record<UploadRow["status"], string> = {
  stored: "bg-status-ok-soft text-status-ok", new: "bg-status-run-soft text-status-run", changed: "bg-status-wait-soft text-status-wait",
  unchanged: "bg-muted text-muted-foreground", refused: "bg-status-bad-soft text-status-bad", uploading: "bg-muted text-muted-foreground",
}

/**
 * The Uploads view: every file one upload carried, grouped by folder (or by type), one row
 * each with its path, type, version, size and status. A row opens below the list as Raw (the
 * bytes as uploaded), Aksha view (how Aksha read it: the renderer the Files page uses) or
 * Used by (what read it, from the session's graph). `renderView` draws the Aksha view.
 */
export function UploadsView({ view, onOpen, renderView }: { view: ViewRef; onOpen?: (v: ViewRef) => void; renderView: (v: ViewRef) => ReactNode }) {
  const rows = useMemo(() => view.uploads?.files ?? [], [view.uploads])
  const [by, setBy] = useState<GroupBy>(defaultGroupBy(rows))
  const [open, setOpen] = useState<{ path: string; mode: Mode } | undefined>()
  const groups = groupRows(rows, by)
  const row = open && rows.find((r) => r.path === open.path)
  if (!rows.length) return <div className="grid h-full place-items-center text-[13px] text-muted-foreground">This upload carried no files.</div>
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex min-h-10 shrink-0 items-center gap-2 border-b px-3 py-1.5 text-[12.5px]">
        <Paperclip aria-hidden className="size-3.5 shrink-0 text-muted-foreground" />
        <span className="min-w-0 flex-1 truncate text-muted-foreground" title={uploadSummary(rows)}>{uploadSummary(rows)}</span>
        <div role="radiogroup" aria-label="Group by" className="flex shrink-0 items-center gap-0.5 rounded-md border bg-muted/40 p-0.5">
          {(["folder", "type"] as const).map((g) => (
            <button key={g} type="button" role="radio" aria-checked={by === g} onClick={() => setBy(g)}
              className={cn("h-5 rounded px-1.5 text-[11.5px] font-medium text-muted-foreground hover:text-foreground", by === g && "bg-background text-foreground shadow-xs ring-1 ring-border")}>
              {g === "folder" ? "Folder" : "Type"}
            </button>
          ))}
        </div>
      </div>
      <div className={cn("min-h-0 overflow-auto", row ? "max-h-[42%] shrink-0" : "flex-1")}>
        {groups.map((g) => (
          <section key={g.name} aria-label={`${g.name}, ${g.rows.length} ${g.rows.length === 1 ? "file" : "files"}`}>
            <h3 className="sticky top-0 z-10 flex items-center gap-1.5 border-b bg-muted/70 px-3 py-1 text-[11.5px] font-medium text-muted-foreground backdrop-blur">
              <span className="text-foreground">{g.name}</span><span>· {g.rows.length}</span>
            </h3>
            <ul aria-label={`Files in ${g.name}`}>
              {g.rows.map((r) => (
                <FileRow key={r.path} r={r} rows={rows} open={open?.path === r.path ? open.mode : undefined} onPick={(mode) => setOpen({ path: r.path, mode })} />
              ))}
            </ul>
          </section>
        ))}
      </div>
      {row && open && (
        <div role="region" aria-label={`${modeName[open.mode]} of ${row.path}`} className="flex min-h-0 flex-1 flex-col border-t">
          <div className="flex h-9 shrink-0 items-center gap-2 border-b bg-muted/30 px-3">
            <KindIcon kind={row.kind} className="size-3.5 shrink-0 text-muted-foreground" />
            <span className="min-w-0 truncate font-mono text-[12px]">{row.path}</span>
            {row.version && <span className="shrink-0 font-mono text-[11px] text-muted-foreground">v{row.version}</span>}
            <div role="tablist" aria-label="Show" className="ml-auto flex shrink-0 items-center gap-0.5">
              {(["raw", "aksha", "used"] as const).map((m) => (
                <button key={m} type="button" role="tab" aria-selected={open.mode === m} onClick={() => setOpen({ path: row.path, mode: m })}
                  className={cn("h-6 rounded-md px-2 text-[12px] font-medium text-muted-foreground hover:text-foreground", open.mode === m && "bg-muted text-foreground")}>
                  {modeName[m]}
                </button>
              ))}
            </div>
            <Button variant="ghost" size="icon-xs" aria-label="Close file" className="text-muted-foreground" onClick={() => setOpen(undefined)}><X /></Button>
          </div>
          <div className="relative min-h-0 flex-1">
            {open.mode === "raw" ? <RawBody r={row} />
              : open.mode === "aksha" ? <AkshaBody r={row} renderView={renderView} />
                : <UsedBy r={row} session={view.uploads?.session} onOpen={onOpen} />}
          </div>
        </div>
      )}
    </div>
  )
}

function FileRow({ r, rows, open, onPick }: { r: UploadRow; rows: UploadRow[]; open?: Mode; onPick: (m: Mode) => void }) {
  const status = shownStatus(r, rows)
  const stored = !!r.view?.docKey
  return (
    <li data-upload-row={r.path} className={cn("group/row border-b px-3 py-1.5 last:border-b-0", open && "bg-muted/50")}>
      <div className="flex min-w-0 items-center gap-2">
        <KindIcon kind={r.kind} className="size-3.5 shrink-0 text-muted-foreground" />
        <span className="min-w-0 flex-1 truncate font-mono text-[12.5px]" title={r.path}>{r.path}</span>
        <span className={cn("inline-flex h-[18px] shrink-0 items-center rounded-full px-1.5 text-[11px] font-medium", statusTone[status])}>{statusText(r, rows)}</span>
      </div>
      <div className="mt-0.5 flex min-w-0 items-center gap-1.5 pl-[22px] text-[11.5px] text-muted-foreground">
        <span>{typeLabel(r.kind)}</span>
        {r.version && <><span aria-hidden>·</span><span className="font-mono">v{r.version}</span></>}
        {r.size != null && <><span aria-hidden>·</span><span className="tabular-nums">{fmtBytes(r.size)}</span></>}
        {r.status === "refused" && r.reason && <><span aria-hidden>·</span><span className="truncate text-status-bad">{r.reason}</span></>}
        {stored && (
          <span className="ml-auto flex shrink-0 items-center gap-0.5">
            {(["raw", "aksha", "used"] as const).map((m) => (
              <button key={m} type="button" onClick={() => onPick(m)} aria-pressed={open === m}
                aria-label={`${modeName[m]}: ${r.path}`}
                className={cn("h-5 rounded px-1.5 text-[11.5px] font-medium text-muted-foreground hover:bg-background hover:text-foreground", open === m && "bg-background text-foreground ring-1 ring-border")}>
                {modeName[m]}
              </button>
            ))}
          </span>
        )}
      </div>
    </li>
  )
}

const binary = (r: UploadRow) => r.kind === "pdf" || r.kind === "image"

/** The original bytes: as text, or a download for a binary file (the server sends them as an attachment). */
function RawBody({ r }: { r: UploadRow }) {
  const doc = useDocument(binary(r) ? undefined : r.view?.docKey, r.version)
  const [busy, setBusy] = useState(false)
  if (binary(r)) {
    const save = async () => {
      setBusy(true)
      try {
        const blob = await requestBlob(documentUrl(r.view!.docKey!, r.version), r.view?.mediaType ?? "application/octet-stream")
        const url = URL.createObjectURL(blob)
        const a = document.createElement("a")
        a.href = url; a.download = r.path.split("/").pop() ?? r.path
        a.click()
        setTimeout(() => URL.revokeObjectURL(url), 10_000)
      } finally { setBusy(false) }
    }
    return (
      <div className="grid h-full place-items-center p-6 text-center text-[13px]">
        <div>
          <p className="text-muted-foreground">{typeLabel(r.kind)} · {fmtBytes(r.size)}: binary, so its raw bytes download instead of showing here.</p>
          <Button size="sm" variant="outline" className="mt-3" disabled={busy} onClick={() => void save()}>
            {busy ? <Spinner className="size-3.5" /> : <Download />}Download {r.path.split("/").pop()}
          </Button>
        </div>
      </div>
    )
  }
  if (doc.isLoading) return <Loading what="the raw file" />
  if (doc.error) return <Note>Could not read the file: {(doc.error as Error).message}</Note>
  return (
    <pre aria-label={`Raw ${r.path}`} className="h-full overflow-auto p-3 font-mono text-[12px] leading-5 whitespace-pre-wrap break-words">{doc.data?.text ?? ""}</pre>
  )
}

/** How Aksha read the file: the parsed table, rendered Markdown, the JSON's document or spec view. */
function AkshaBody({ r, renderView }: { r: UploadRow; renderView: (v: ViewRef) => ReactNode }) {
  const loaded = useLoadedView(r.view)
  if (!loaded) return <Note>Nothing stored for this file.</Note>
  if (loaded.loading) return <Loading what={r.path} />
  if (loaded.error) return <Note>Could not read the file: {loaded.error.code} · {loaded.error.message}</Note>
  return <div className="h-full min-h-0">{renderView(loaded.view)}</div>
}

/** What read this file: the session graph's edges from its record to the readers. */
function UsedBy({ r, session, onOpen }: { r: UploadRow; session?: string; onOpen?: (v: ViewRef) => void }) {
  const g = useGraph({ session }, { enabled: !!session })
  if (!session) return <Note>What reads this file shows once it is part of a session.</Note>
  if (g.isLoading) return <Loading what="what read it" />
  if (g.error) return <Note>Could not read the graph: {(g.error as Error).message}</Note>
  const record = `input/${r.path}`
  const mine = (id: string) => (r.version ? id === `${record}@v${r.version}` : id.startsWith(`${record}@`))
  const readers = [...new Set((g.data?.edges ?? []).filter((e) => mine(e.from)).map((e) => e.to))]
  const nodes = readers.map((id) => g.data?.nodes.find((n) => n.id === id) ?? ({ id, type: "artifact", label: id } as GraphNode))
  if (!nodes.length) return <Note>Nothing has read this version yet.</Note>
  return (
    <ul aria-label={`Used by ${r.path}`} className="h-full space-y-1 overflow-auto p-3">
      {nodes.map((n) => {
        const artifact = n.type === "artifact" && n.id.includes("@")
        const Icon = n.type === "query" ? Search : n.type === "record" ? FileText : Package
        return (
          <li key={n.id}>
            <button type="button" disabled={!artifact || !onOpen} onClick={() => onOpen?.(artifactView(n.id))}
              className="flex w-full items-center gap-2 rounded-md border bg-card px-2.5 py-1.5 text-left text-[12.5px] enabled:hover:bg-muted/50">
              <Icon aria-hidden className="size-3.5 shrink-0 text-muted-foreground" />
              <span className="min-w-0 flex-1 truncate font-mono">{n.type === "query" ? n.query ?? n.label ?? n.id : n.id}</span>
              <FreshnessChip f={n.freshness ?? undefined} />
            </button>
          </li>
        )
      })}
    </ul>
  )
}

function Loading({ what }: { what: string }) {
  return <div className="flex h-full items-center justify-center gap-2 text-[13px] text-muted-foreground"><Spinner className="size-3.5" />Loading {what}…</div>
}

function Note({ children }: { children: ReactNode }) {
  return <div className="grid h-full place-items-center p-6 text-center text-[13px] text-muted-foreground">{children}</div>
}
