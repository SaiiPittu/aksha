// Plain words, tones and glyphs for the enum values agents write. Every state carries a text
// label and a glyph, so meaning never rests on colour alone.

import type { Tone } from "./types"

export interface EnumLabel { text: string; tone: Tone; icon: string }

const GLYPH: Record<Tone, string> = { success: "✓", danger: "✗", warn: "◆", info: "●", muted: "○" }

const KNOWN: Record<string, EnumLabel> = {
  complete: { text: "Complete", tone: "success", icon: "✓" },
  missing: { text: "Missing", tone: "danger", icon: "✗" },
  needs_counsel_confirmation: { text: "Needs counsel", tone: "warn", icon: "◆" },
  not_checked: { text: "Not checked", tone: "muted", icon: "–" },
  not_found: { text: "Not found", tone: "muted", icon: "○" },
  not_located: { text: "Not located", tone: "muted", icon: "○" },
  unverified: { text: "Unverified", tone: "muted", icon: "○" },
  unknown: { text: "Unknown", tone: "muted", icon: "?" },
  open: { text: "Open", tone: "warn", icon: "◆" },
  sent: { text: "Sent", tone: "success", icon: "✓" },
  not_sent: { text: "Not sent", tone: "muted", icon: "○" },
  held: { text: "Held", tone: "warn", icon: "◆" },
  ready: { text: "Ready to send", tone: "success", icon: "✓" },
  fact: { text: "Fact", tone: "info", icon: "●" },
  inference: { text: "Inference", tone: "muted", icon: "◇" },
  vendor_claim: { text: "Vendor claim", tone: "warn", icon: "◆" },
  prioritize_counsel_review: { text: "Take to counsel now", tone: "success", icon: "▲" },
  collect_more_evidence: { text: "Collect more evidence", tone: "warn", icon: "◆" },
  deprioritize_for_now: { text: "Park for now", tone: "muted", icon: "▽" },
  current: { text: "Current", tone: "success", icon: "✓" },
  invalidated: { text: "Out of date", tone: "warn", icon: "◆" },
  proposal: { text: "Proposal", tone: "warn", icon: "◆" },
  contradicts: { text: "Conflict", tone: "warn", icon: "◆" },
  same_entity_as: { text: "Merged", tone: "info", icon: "●" },
  instruction_like: { text: "Hidden instruction-like text", tone: "danger", icon: "✗" },
}

/** States inside a prior-art grid read differently from the same words elsewhere. */
export const GRID_STATE: Record<string, EnumLabel> = {
  disclosed: { text: "Shown", tone: "info", icon: "●" },
  partial: { text: "Partly", tone: "warn", icon: "◐" },
  not_found: { text: "Not seen", tone: "muted", icon: "○" },
  not_checked: { text: "Not checked", tone: "muted", icon: "–" },
}

/** "built_and_tested" → "Built and tested"; "C1" and mixed-case text stay as written. */
export function humanize(s: string): string {
  if (!/^[a-z0-9]+(?:[_-][a-z0-9]+)*$/.test(s)) return s
  const t = s.replace(/[_-]+/g, " ").trim()
  return t.charAt(0).toUpperCase() + t.slice(1)
}

/** An enum value as plain words with a tone and glyph. Unknown values are humanized, muted. */
export function enumLabel(value: string): EnumLabel {
  return KNOWN[value] ?? { text: humanize(value), tone: "muted", icon: GLYPH.muted }
}

export const isKnownEnum = (v: string) => v in KNOWN

export const toneGlyph = (t: Tone) => GLYPH[t]
