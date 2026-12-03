import { ChevronRight, Paperclip } from "lucide-react"
import { cn } from "@/lib/utils"
import type { UploadRow } from "@/features/session/types"
import { uploadSummary } from "@/features/session/uploads"
import { opensView } from "./bits"

/**
 * An upload in the thread as one line: the paperclip, the counts ("22 files · 22 stored ·
 * publications 10 · …", or on a re-upload "3 files · 2 changed (v1 → v2) · 1 new") and
 * "Show files", which opens the Uploads panel. The line itself opens it too.
 */
export function UploadsLine({ rows, onOpen, align }: { rows: UploadRow[]; onOpen: () => void; align?: "end" }) {
  const summary = uploadSummary(rows)
  const refused = rows.some((r) => r.status === "refused")
  return (
    <div data-uploads-line="" className={cn("flex max-w-full min-w-0 items-center gap-1 rounded-lg border bg-card pr-1 text-[12.5px]", align === "end" && "self-end")}>
      <button {...opensView} type="button" onClick={onOpen} title={summary}
        className="flex min-w-0 items-center gap-2 rounded-l-lg py-1.5 pl-2.5 text-left text-muted-foreground transition-colors hover:text-foreground">
        <Paperclip aria-hidden className="size-3.5 shrink-0" />
        <span className={cn("min-w-0 truncate", refused && "text-status-bad")}>{summary}</span>
      </button>
      <button {...opensView} type="button" onClick={onOpen}
        className="inline-flex h-6 shrink-0 items-center gap-0.5 rounded-md px-1.5 text-[12px] font-medium text-foreground transition-colors hover:bg-muted">
        Show files<ChevronRight aria-hidden className="size-3" />
      </button>
    </div>
  )
}
