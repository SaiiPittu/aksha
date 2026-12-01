import { cn } from "@/lib/utils"
import { Inlines } from "../inline"
import type { ParagraphBlock } from "../types"

export function Paragraph({ b }: { b: ParagraphBlock }) {
  return <p className={cn("my-2 text-[13.5px] leading-6 break-words", b.tone === "muted" && "text-muted-foreground")}><Inlines runs={b.text} /></p>
}
