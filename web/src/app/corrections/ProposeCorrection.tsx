// "Propose a correction" (ADR-P05 C1): a new value for one rendered field of an artifact, or
// a record's full new text, with the evidence that says why and an optional citation. It is
// sent as `ProposeCorrection` with a fresh command ID; a refusal shows with its code. The
// proposal then waits on the domain owner (Waiting on you, and /corrections).

import { useState } from "react"
import { Link } from "react-router"
import { Plus, X } from "lucide-react"
import { useQueryClient } from "@tanstack/react-query"
import { endpoints, keys } from "@/api"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Spinner } from "@/components/ui/spinner"
import { Textarea } from "@/components/ui/textarea"
import { ErrorNote } from "@/app/shell/ErrorNote"
import { Glyph } from "@/app/chat/bits"
import { cn } from "@/lib/utils"
import {
  initialForm, isValid, proposalArgs, targetText, validate, valueText,
  type CorrectionTargetRef, type ProposalErrors, type ProposalForm, type ValueMode,
} from "@/features/corrections/rules"

export interface ProposeTarget { target: CorrectionTargetRef; current: unknown }

/** The dialog; `open` is the target being corrected (null: closed). */
export function ProposeCorrectionDialog({ open, onClose }: { open: ProposeTarget | null; onClose: () => void }) {
  return (
    <Dialog open={!!open} onOpenChange={(o) => { if (!o) onClose() }}>
      <DialogContent className="max-h-[calc(100svh-2rem)] overflow-y-auto sm:max-w-[560px]">
        {open && <ProposeForm key={targetText(open.target)} {...open} onClose={onClose} />}
      </DialogContent>
    </Dialog>
  )
}

const label = "text-[12.5px] font-medium"
const hint = "text-[12px] text-muted-foreground"

export function ProposeForm({ target, current, onClose }: ProposeTarget & { onClose: () => void }) {
  const qc = useQueryClient()
  const [form, setForm] = useState<ProposalForm>(() => initialForm(target, current))
  const [touched, setTouched] = useState<Partial<Record<keyof ProposalErrors, boolean>>>({})
  const [tried, setTried] = useState(false)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<unknown>()
  const [sent, setSent] = useState(false)
  const errors = validate(target, form, current)
  const visible: ProposalErrors = tried ? errors : { value: touched.value ? errors.value : undefined, cite: touched.cite ? errors.cite : undefined }
  const set = (p: Partial<ProposalForm>) => { setForm((f) => ({ ...f, ...p })); setError(undefined) }
  const isRecord = target.kind === "record"
  const what = target.label ?? (isRecord ? target.id : target.pointer)

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    setTried(true)
    if (!isValid(errors) || pending) return
    setPending(true); setError(undefined)
    try {
      // One command per send: its ID is fresh, and its own retries reuse it.
      await endpoints.commands.proposeCorrection(proposalArgs(target, form)).send()
      setSent(true)
      void qc.invalidateQueries({ queryKey: keys.corrections })
    } catch (err) { setError(err) } finally { setPending(false) }
  }

  if (sent) return <>
    <DialogHeader>
      <DialogTitle>Correction proposed</DialogTitle>
      <DialogDescription>It waits on the domain owner. Nothing changes until they approve it.</DialogDescription>
    </DialogHeader>
    <div className="flex items-start gap-2 rounded-md bg-status-ok-soft px-3 py-2 text-[13px] text-status-ok" role="status">
      <Glyph status="ok" className="mt-[5px]" />
      <span className="min-w-0 break-words text-foreground">{targetText(target)}</span>
    </div>
    <DialogFooter>
      <Button variant="outline" asChild><Link to="/corrections" onClick={onClose}>See corrections</Link></Button>
      <Button onClick={onClose}>Done</Button>
    </DialogFooter>
  </>

  return (
    <form onSubmit={submit} noValidate className="grid gap-4" aria-label="Propose a correction">
      <DialogHeader>
        <DialogTitle>Propose a correction</DialogTitle>
        <DialogDescription>
          {isRecord ? "The new text replaces the whole file once the domain owner approves it." : "The new value replaces this field once the domain owner approves it."}
          {" "}Work built on the old value is then rebuilt.
        </DialogDescription>
      </DialogHeader>

      <div className="grid gap-1">
        <span className={label}>{isRecord ? "File" : "Field"}</span>
        <span className="text-[13px] break-words">{what}</span>
        <code className="font-mono text-[11.5px] break-all text-muted-foreground" data-testid="correction-target">{targetText(target)}</code>
      </div>

      {!isRecord && current !== undefined && (
        <div className="grid gap-1">
          <span className={label}>Holds now</span>
          <div className="max-h-28 overflow-auto rounded-md border bg-muted/40 px-2.5 py-1.5 font-mono text-[12px] break-words whitespace-pre-wrap text-muted-foreground" data-testid="correction-current">
            {typeof current === "string" ? current : valueText(current, 2000)}
          </div>
        </div>
      )}

      <div className="grid gap-1.5">
        <div className="flex items-center gap-2">
          <label htmlFor="correction-value" className={label}>{isRecord ? "New text" : "New value"}</label>
          {!isRecord && (
            <div role="group" aria-label="Value as" className="ml-auto inline-flex rounded-md bg-muted p-0.5 text-[12px]">
              {(["text", "json"] as ValueMode[]).map((m) => (
                <button key={m} type="button" aria-pressed={form.mode === m} onClick={() => set({ mode: m })}
                  className={cn("h-6 rounded-[5px] px-2.5 font-medium text-muted-foreground hover:text-foreground", form.mode === m && "bg-background text-foreground shadow-sm")}>
                  {m === "text" ? "Text" : "JSON"}
                </button>
              ))}
            </div>
          )}
        </div>
        <Textarea id="correction-value" value={form.value} rows={isRecord ? 10 : 4} spellCheck={form.mode === "text"}
          onChange={(e) => set({ value: e.target.value })} onBlur={() => setTouched((t) => ({ ...t, value: true }))}
          aria-invalid={!!visible.value} aria-describedby="correction-value-hint"
          className={cn("min-h-20 text-[13px]", form.mode === "json" && "font-mono text-[12.5px]")} />
        {visible.value
          ? <p id="correction-value-hint" role="alert" className="text-[12px] text-status-bad">{visible.value}</p>
          : <p id="correction-value-hint" className={hint}>{isRecord ? "The file's full new text." : form.mode === "json" ? "Any JSON value: a number, a list, an object, or a string in quotes." : "Sent as a string."}</p>}
      </div>

      <fieldset className="grid gap-1.5">
        <legend className={cn(label, "mb-1.5")}>Evidence <span className="font-normal text-muted-foreground">(required)</span></legend>
        {form.evidence.map((e, i) => (
          <div key={i} className="flex items-center gap-1.5">
            <Input value={e} aria-label={`Evidence ${i + 1}`} placeholder={i === 0 ? "Why the value is wrong, e.g. the signed contract says 12 seats" : "Another reason"}
              onChange={(ev) => set({ evidence: form.evidence.map((x, j) => (j === i ? ev.target.value : x)) })}
              aria-invalid={!!visible.evidence} className="h-8 text-[13px]" />
            {form.evidence.length > 1 && (
              <Button type="button" variant="ghost" size="icon-sm" aria-label={`Remove evidence ${i + 1}`} onClick={() => set({ evidence: form.evidence.filter((_, j) => j !== i) })}><X /></Button>
            )}
          </div>
        ))}
        <div className="flex items-center gap-2">
          <Button type="button" variant="ghost" size="xs" className="text-muted-foreground" onClick={() => set({ evidence: [...form.evidence, ""] })}><Plus />Add evidence</Button>
          {visible.evidence && <p role="alert" className="text-[12px] text-status-bad">{visible.evidence}</p>}
        </div>
      </fieldset>

      <div className="grid gap-1.5">
        <label htmlFor="correction-cite" className={label}>Citation <span className="font-normal text-muted-foreground">(optional)</span></label>
        <Input id="correction-cite" value={form.cite} onChange={(e) => set({ cite: e.target.value })} onBlur={() => setTouched((t) => ({ ...t, cite: true }))} placeholder="input/contracts/kelvra.pdf or research.scope@v1"
          aria-invalid={!!visible.cite} aria-describedby="correction-cite-hint" className="h-8 font-mono text-[12.5px]" />
        {visible.cite
          ? <p id="correction-cite-hint" role="alert" className="text-[12px] text-status-bad">{visible.cite}</p>
          : <p id="correction-cite-hint" className={hint}>A record or an output that supports the new value.</p>}
      </div>

      {error ? <ErrorNote error={error} /> : null}

      <DialogFooter>
        <Button type="button" variant="ghost" onClick={onClose}>Cancel</Button>
        <Button type="submit" disabled={pending}>{pending && <Spinner className="size-3.5" />}Send for approval</Button>
      </DialogFooter>
    </form>
  )
}
