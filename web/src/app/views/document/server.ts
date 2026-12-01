// A document the server expanded from the kind's view spec (ADR-P33), made ready to render.
// The server sends the blocks the spec binds; it does not send the header, which the shell
// builds from the read's metadata like any other document's, with the spec's title. Its
// closing `other_fields` block names the top-level keys the spec left unbound: they are
// rendered here by the generic expander, under a collapsed "Other fields" section, so a key a
// model invents still shows and the shape testers live in one place.

import { docHeader, expandGeneric } from "./generic"
import type { ArtifactMeta, Block, ServerBlock } from "./types"

const unesc = (k: string) => k.replace(/~1/g, "/").replace(/~0/g, "~")
const topKey = (pointer: string) => unesc(pointer.split("/")[1] ?? "")

/** The content's keys at `pointers` (top-level only), as one object. */
function pick(content: unknown, pointers: string[]): Record<string, unknown> {
  const c = content && typeof content === "object" && !Array.isArray(content) ? (content as Record<string, unknown>) : {}
  return Object.fromEntries(pointers.map(topKey).filter((k) => k in c).map((k) => [k, c[k]]))
}

/** The keys a spec left unbound, through the generic expander, with a Raw JSON hint each. */
export function otherFields(content: unknown, pointers: string[], meta: ArtifactMeta): Block[] {
  const sub = pick(content, pointers)
  if (!Object.keys(sub).length) return []
  const body = expandGeneric(sub, meta).slice(1).filter((b) => !(b.type === "raw_hint" && b.pointer === ""))
  return [{
    type: "section", title: "Other fields", collapsed: true, count: Object.keys(sub).length,
    children: [...body, ...pointers.map((pointer): Block => ({ type: "raw_hint", pointer }))],
  }]
}

/** The server's document as blocks: the header, the spec's blocks, then "Other fields". */
export function fromServer(document: ServerBlock[], content: unknown, meta: ArtifactMeta, title?: string): Block[] {
  const body = document.flatMap((b): Block[] => (b.type === "other_fields" ? otherFields(content, b.pointers, meta) : [b]))
  return [docHeader(content, meta, title), ...body, { type: "raw_hint", pointer: "" }]
}
