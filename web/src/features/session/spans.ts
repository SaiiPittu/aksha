// Minted spans as locators. The stream carries a span's record, version and character
// offsets but never its text (ADR-P19 B5: source text stays off the stream), so the UI
// shows where a cited passage is. An uploaded file's passage is cut from the file itself,
// which GET /documents/{doc_key} serves; a web page or an answer is named, not quoted.

import type { SpanRef, ViewRef } from "./types"

export const isInputSpan = (s: SpanRef) => s.recordId.startsWith("input/")

/** "corvane.example/product", "notes/pricing.md" or "your answer". */
export function spanWhere(s: SpanRef): string {
  if (s.source === "statement") return "your answer"
  return s.recordId.replace(/^(web|input)\//, "")
}

export const spanChars = (s: { start?: number; end?: number }) =>
  s.start != null && s.end != null ? `characters ${s.start}–${s.end}` : "offsets not recorded"

/** One line that locates a span: "notes/pricing.md · characters 0–48". */
export const spanLocator = (s: SpanRef) => `${spanWhere(s)} · ${spanChars(s)}`

/** A span's version, shortened for a line of text ("sha256:5a9a6692…"). */
export const shortVersion = (v?: string) => (v ? v.replace(/^(sha256:[0-9a-f]{8})[0-9a-f]{9,}$/, "$1…") : "not recorded")

/** The panel view for a span whose source text this app does not serve: a web page or an answer.
 *  `quote` is what the citing artifact stored beside the cite (its own content, not the source);
 *  `spans` is the session's span index, for the other passages it cited from the same record. */
export function spanLocatorView(s: SpanRef, opts: { quote?: string; spans?: Record<string, SpanRef> } = {}): ViewRef {
  const statement = s.source === "statement"
  const what = statement ? `Your answer (${s.recordId})` : s.recordId.startsWith("web/") ? `World-web page ${spanWhere(s)}` : spanWhere(s)
  const others = Object.values(opts.spans ?? {}).filter((x) => x.id !== s.id && x.recordId === s.recordId)
  const body = [
    `Span ${s.id}`,
    "",
    `Source:   ${what}`,
    `Where:    ${spanChars(s)}`,
    `Version:  ${s.version ?? "not recorded"}`,
    ...(opts.quote ? ["", `Quoted by the artifact: "${opts.quote}"`] : []),
    "",
    statement
      ? "Your answer's text is not served to this view. This locates the passage the model cited."
      : "This page's text is not served to this view. This locates the passage the model cited.",
    ...(others.length
      ? ["", `Other spans this session cited from ${statement ? "this answer" : "this page"}:`, "",
        ...others.map((x) => `${x.id}  ${spanChars(x)}  version ${shortVersion(x.version)}`)]
      : []),
  ].join("\n")
  return { id: `span:${s.id}`, kind: "text", title: `Span ${s.id}`, source: "citation", text: { language: "text", body } }
}

/** A string's characters from `start` to `end`, counted as the runtime counts them (code points). */
export function sliceChars(text: string, start: number, end: number): string {
  return Array.from(text).slice(start, end).join("")
}

/** The UTF-16 index of code point `n` in `text` (JavaScript strings index by UTF-16 unit). */
const unitAt = (text: string, n: number) => sliceChars(text, 0, n).length

/** The CSV data row (0-based, after the header) that holds the span `[start, end)`, if it lies
 *  inside one row. Records are split as `parseCsv` splits them: quoted newlines stay inside a
 *  field, and blank lines are dropped. */
export function csvRowAt(text: string, start: number, end: number): number | undefined {
  const a = unitAt(text, start), b = unitAt(text, end)
  const records: { from: number; to: number; blank: boolean }[] = []
  let from = 0, q = false, blank = true
  for (let i = 0; i <= text.length; i++) {
    const ch = text[i]
    if (i === text.length || (!q && (ch === "\n" || ch === "\r"))) {
      if (i > from || i < text.length) records.push({ from, to: i, blank })
      if (ch === "\r" && text[i + 1] === "\n") i++
      from = i + 1; blank = true
      continue
    }
    if (ch === '"') q = !q
    if (ch !== ",") blank = false
  }
  const rows = records.filter((r) => !r.blank)
  const at = rows.findIndex((r) => a >= r.from && b <= r.to + 1 && a < r.to)
  return at >= 1 ? at - 1 : undefined
}

/** The view with its cited passage cut from the loaded text, when it carries a span. The passage
 *  is marked where the file shows it: a CSV table marks the row that holds it; a JSON file, a CSV
 *  span across rows, and plain text open as text with the passage marked in place; Markdown shows
 *  it in the passage band above the rendered file. */
export function withSpanPassage(view: ViewRef, text: string): ViewRef {
  const sp = view.span
  if (!sp || sp.start == null || sp.end == null) return view
  const span = { ...sp, passage: sliceChars(text, sp.start, sp.end) }
  const asText = (language: string): ViewRef => ({ ...view, kind: "text", text: { language, body: text }, span })
  if (view.kind === "table" && view.json === undefined) {
    const row = csvRowAt(text, sp.start, sp.end)
    return row != null && view.table && row < view.table.rows.length ? { ...view, span: { ...span, row } } : asText("csv")
  }
  if (view.kind === "json" || view.kind === "table") return asText("json")
  if (view.kind === "text") return asText(view.text?.language ?? "text")
  return { ...view, span }
}
