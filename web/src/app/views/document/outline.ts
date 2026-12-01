// A block document as indented plain text: for snapshots, and for anything that wants the
// document as text (copy, "Ask about this").

import { enumLabel } from "./labels"
import type { Block, Inline } from "./types"

export function inlineText(runs: Inline[]): string {
  return runs.map((r) => {
    switch (r.type) {
      case "text": return r.newline ? " /" : r.text
      case "pill": return `(${r.text})`
      case "cite": return r.form === "statement" ? "[your answer]" : r.form === "artifact" ? `[→ ${r.artifact}${r.path ?? ""}]` : `[${r.n ?? "^"}]`
      case "ref": return `<${r.label ?? r.ref}>`
      case "file": return `<file ${r.path}>`
      case "date": return r.iso
    }
  }).join(" ").replace(/ +\/ +/g, " / ").trim()
}

export function blocksToText(blocks: Block[], indent = ""): string {
  const out: string[] = []
  const line = (s: string) => out.push(indent + s)
  for (const b of blocks) {
    switch (b.type) {
      case "doc_header": line(`# ${b.title}${b.subtitle ? ` — ${b.subtitle}` : ""}  [${b.kind}${b.version ? ` ${b.version}` : ""}${b.freshness ? `, ${b.freshness}` : ""}]`); break
      case "heading": line(`${"#".repeat(b.level)} ${b.text}${b.count != null ? ` (${b.count})` : ""}`); break
      case "paragraph": line(`${b.tone === "muted" ? "~ " : ""}${inlineText(b.text)}`); break
      case "pull_quote": line(`> ${b.text}${b.pill ? ` ${inlineText([b.pill])}` : ""}`); break
      case "properties": for (const r of b.rows) line(`- ${r.label}: ${inlineText(r.value)}`); break
      case "stat_strip": line(`[stats] ${b.items.map((i) => `${i.value} ${i.label}`).join(" · ")}`); break
      case "progress": line(`[progress] ${b.segments.map((s) => `${s.count} ${s.label.toLowerCase()}`).join(" · ")}`); break
      case "callout": line(`! ${b.tone.toUpperCase()}: ${b.title}`); if (b.body) out.push(blocksToText(b.body, indent + "  ")); break
      case "list": b.items.forEach((it, i) => line(`${b.checklist ? "[ ] " : ""}${b.ordered ? `${i + 1}.` : "*"} ${inlineText(it)}`)); break
      case "field_list": for (const f of b.fields) {
        line(`- ${f.label}${f.status ? ` (${enumLabel(f.status).text})` : ""}${f.required === true ? " required" : f.required === false ? " optional" : ""}: ${inlineText(f.value)}${f.note ? ` — ${inlineText(f.note)}` : ""}`)
        if (f.blocks) out.push(blocksToText(f.blocks, indent + "    "))
      } break
      case "table": line(`| ${b.columns.map((c) => c.label).join(" | ")} |`); for (const r of b.rows) line(`| ${b.columns.map((c) => inlineText(r.cells[c.id] ?? [])).join(" | ")} |${r.href ? ` → ${r.href}` : ""}`); break
      case "cards": for (const c of b.items) { line(`▢ ${inlineText(c.title)}${c.href ? ` → ${c.href}` : ""}`); out.push(blocksToText(c.body, indent + "  ")) } break
      case "quote_list": b.quotes.forEach((q, i) => line(`${i < b.show ? "“" : "(more) “"}${q.text}”`)); break
      case "claim": line(`(${enumLabel(b.label).text}) ${b.text} ${b.evidence.map((e) => inlineText([e])).join("")}${b.id ? ` #${b.id}` : ""}`); if (b.details) out.push(blocksToText(b.details, indent + "    ")); break
      case "entry_line": line(`• ${b.value}${b.label && b.label !== "fact" ? ` (${enumLabel(b.label).text})` : ""}${b.date ? ` ${b.date}` : ""}${b.cite ? ` ${inlineText([b.cite])}` : ""}`); break
      case "unknown": line(`? ${b.question}${b.reason ? ` · ${enumLabel(b.reason).text}` : ""}${b.checked ? ` (checked ${b.checked.join(", ")})` : ""}${b.extra ? ` ${inlineText(b.extra)}` : ""}`); break
      case "absence": line(`○ ${b.statement}${b.scope ? ` (searched: ${b.scope})` : ""}`); break
      case "timeline": for (const e of b.events) line(`@ ${e.date} ${e.label}`); break
      case "state_grid": line(`[grid] ${b.cols.map((c) => `${c.starred ? "*" : ""}${c.label}`).join(" | ")}`); for (const r of b.rows) line(`[grid] ${r.label}: ${b.cols.map((c) => b.cells[r.id]?.[c.id]?.state ?? "-").join(" | ")}`); break
      case "diff_summary": line(`[diff] ${b.groups.reduce((n, g) => n + g.changes.length, 0)} changes`); break
      case "section": line(`§ ${b.title}${b.collapsed ? " (collapsed)" : ""}`); out.push(blocksToText(b.children, indent + "  ")); break
      case "raw_hint": line(`[raw ${b.pointer}]`); break
    }
  }
  return out.filter((s) => s.trim()).join("\n")
}
