import { useEffect, useRef, useState, type ReactNode } from "react"
import { cn } from "@/lib/utils"

/** A wide table scrolls inside its own frame, never clipped at the panel edge: a visible
 *  scrollbar, a fade on the side that has more, and a hint naming how many columns there are.
 *  Keyboard users can focus the frame and scroll it with the arrow keys. */
export function ScrollFrame({ columns, label, className, children }: { columns: number; label: string; className?: string; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null)
  const [edge, setEdge] = useState({ overflow: false, right: false })
  useEffect(() => {
    const el = ref.current
    if (!el) return
    const measure = () => {
      const overflow = el.scrollWidth > el.clientWidth + 1
      const next = { overflow, right: overflow && el.scrollLeft + el.clientWidth < el.scrollWidth - 1 }
      setEdge((e) => (e.overflow === next.overflow && e.right === next.right ? e : next))
    }
    measure()
    const ro = new ResizeObserver(measure)
    ro.observe(el)
    if (el.firstElementChild) ro.observe(el.firstElementChild)
    el.addEventListener("scroll", measure, { passive: true })
    return () => { ro.disconnect(); el.removeEventListener("scroll", measure) }
  }, [])
  return (
    <div className={cn("relative", className)}>
      {edge.overflow && <p className="mb-1 text-right text-[11px] text-muted-foreground">Scroll sideways to see all {columns} columns →</p>}
      <div className="relative">
        <div
          ref={ref}
          data-slot="table-frame"
          tabIndex={edge.overflow ? 0 : undefined}
          role={edge.overflow ? "region" : undefined}
          aria-label={edge.overflow ? `${label}, scrolls sideways` : undefined}
          className="overflow-x-auto rounded-lg border [scrollbar-color:var(--border)_transparent] [scrollbar-width:thin] focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
        >
          {children}
        </div>
        <span aria-hidden className={cn("pointer-events-none absolute inset-y-px right-px w-8 rounded-r-lg bg-gradient-to-l from-background to-transparent transition-opacity", edge.right ? "opacity-100" : "opacity-0")} />
      </div>
    </div>
  )
}
