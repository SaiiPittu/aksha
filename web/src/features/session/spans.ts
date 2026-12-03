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

/** The panel view for a span whose source text this app does not serve: a web page or an answer. */
export function spanLocatorView(s: SpanRef): ViewRef {
  const what = s.source === "statement" ? `Your answer (${s.recordId})` : s.recordId.startsWith("web/") ? `World-web page ${spanWhere(s)}` : spanWhere(s)
  const body = [
    `Span ${s.id}`,
    "",
    `Source:   ${what}`,
    `Where:    ${spanChars(s)}`,
    `Version:  ${s.version ?? "not recorded"}`,
    "",
    s.source === "statement"
      ? "Your answer's text is not served to this view. This locates the passage the model cited."
      : "This page's text is not served to this view. This locates the passage the model cited.",
  ].join("\n")
  return { id: `span:${s.id}`, kind: "text", title: `Span ${s.id}`, source: "citation", text: { language: "text", body } }
}

/** A string's characters from `start` to `end`, counted as the runtime counts them (code points). */
export function sliceChars(text: string, start: number, end: number): string {
  return Array.from(text).slice(start, end).join("")
}

/** The view with its cited passage cut from the loaded text, when it carries a span. */
export function withSpanPassage(view: ViewRef, text: string): ViewRef {
  const sp = view.span
  if (!sp || sp.start == null || sp.end == null) return view
  return { ...view, span: { ...sp, passage: sliceChars(text, sp.start, sp.end) } }
}
