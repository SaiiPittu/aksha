import { cn } from "@/lib/utils"
import { Inlines, ProposeButton } from "../inline"
import type { ParagraphBlock } from "../types"

export function Paragraph({ b }: { b: ParagraphBlock }) {
  return <p className={cn("group/field my-2 text-[13.5px] leading-6 break-words", b.tone === "muted" && "text-muted-foreground")}><Inlines runs={b.text} /><ProposeButton pointer={b.pointer} /></p>
}
