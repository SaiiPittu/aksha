import { createContext, Fragment, useContext } from "react"
import type { ReactNode } from "react"
import { cn } from "@/lib/utils"

// A small, dependency-free Markdown renderer: headings, paragraphs (line breaks kept on
// request), lists, quotes, GFM tables, bold, italic, inline code, code blocks, links and
// citation anchors like [2]. Styled with theme tokens only.
//
// It is inert by construction. Every piece of text becomes a React text node, so raw HTML
// shows as literal text; nothing is ever passed as HTML. Images are never loaded: their alt
// text shows instead. A link is live only when the host app says it is safe (see
// `MarkdownHooks.link`); by default every link renders as its text with the URL beside it.

type Block =
  | { t: "h"; level: number; text: string; id: string }
  | { t: "p"; lines: string[] }
  | { t: "quote"; lines: string[] }
  | { t: "ul" | "ol"; items: string[] }
  | { t: "table"; head: string[]; rows: string[][] }
  | { t: "code"; text: string; lang?: string }
  | { t: "hr" }

const slug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "")
const cells = (line: string) => line.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim())
const LIST = /^\s*([-*+]|\d+[.)])\s+/
const FENCE = /^\s*(```|~~~)/
const TABLE_SEP = /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/
/** A line that starts another block, so a paragraph stops before it. */
const STARTS_BLOCK = (l: string, next?: string) =>
  /^#{1,6}\s/.test(l) || FENCE.test(l) || LIST.test(l) || /^\s*>/.test(l) || /^\s*(-{3,}|\*{3,}|_{3,})\s*$/.test(l)
  || (l.includes("|") && !!next && TABLE_SEP.test(next) && next.includes("-"))

export function parseMarkdown(src: string): Block[] {
  const lines = src.replace(/\r\n?/g, "\n").split("\n"), out: Block[] = []
  for (let i = 0; i < lines.length; ) {
    const l = lines[i]
    if (!l.trim()) { i++; continue }
    const h = l.match(/^(#{1,6})\s+(.*?)\s*#*\s*$/)
    if (h) { out.push({ t: "h", level: h[1].length, text: h[2], id: slug(h[2]) }); i++; continue }
    if (/^\s*(-{3,}|\*{3,}|_{3,})\s*$/.test(l)) { out.push({ t: "hr" }); i++; continue }
    const fence = l.match(FENCE)
    if (fence) {
      const lang = l.trim().slice(3).trim() || undefined
      const body: string[] = []; i++
      while (i < lines.length && !lines[i].trim().startsWith(fence[1])) body.push(lines[i++])
      i++; out.push({ t: "code", text: body.join("\n"), lang }); continue
    }
    if (l.includes("|") && lines[i + 1] !== undefined && TABLE_SEP.test(lines[i + 1]) && lines[i + 1].includes("-")) {
      const head = cells(l), rows: string[][] = []; i += 2
      while (i < lines.length && lines[i].trim() && lines[i].includes("|")) rows.push(cells(lines[i++]))
      out.push({ t: "table", head, rows }); continue
    }
    if (/^\s*>/.test(l)) {
      const q: string[] = []
      while (i < lines.length && /^\s*>/.test(lines[i])) q.push(lines[i++].replace(/^\s*>\s?/, ""))
      out.push({ t: "quote", lines: q }); continue
    }
    const li = l.match(LIST)
    if (li) {
      const ordered = /\d/.test(li[1]), items: string[] = []
      while (i < lines.length && lines[i].trim()) {
        if (LIST.test(lines[i])) items.push(lines[i++].replace(LIST, ""))
        else if (/^\s{2,}\S/.test(lines[i]) && items.length) items[items.length - 1] += `\n${lines[i++].trim()}`
        else break
      }
      out.push({ t: ordered ? "ol" : "ul", items }); continue
    }
    // A paragraph always takes its first line, so a line no block claims can never stall the loop.
    const para: string[] = [lines[i++]]
    while (i < lines.length && lines[i].trim() && !STARTS_BLOCK(lines[i], lines[i + 1])) para.push(lines[i++])
    out.push({ t: "p", lines: para })
  }
  return out
}

// ---- what the host app adds ---------------------------------------------------------

/** A link's destination, judged before anything is made clickable. */
export type LinkKind = "http" | "unsafe"

/**
 * Hooks a host can give the renderer. Without them a link is plain text with its URL and a
 * span ID is plain text. `link` returns the element for an http(s) link, or `undefined` to
 * keep it as plain text; `span` returns a chip for a known span ID, or `undefined`.
 * The hooks only ever see http(s) URLs: any other scheme never reaches them.
 */
export interface MarkdownHooks {
  link?: (href: string, label: ReactNode) => ReactNode | undefined
  span?: (id: string) => ReactNode | undefined
  /** A numbered citation `[2]`: a chip, or `undefined` to show the text as written. */
  cite?: (n: number) => ReactNode | undefined
}
const HooksContext = createContext<MarkdownHooks>({})
export const MarkdownHooksProvider = HooksContext.Provider

/** "http" for an absolute http(s) URL; anything else (javascript:, data:, relative, mailto:) is "unsafe". */
export function linkKind(href: string): LinkKind {
  try {
    const u = new URL(href.trim())
    return u.protocol === "http:" || u.protocol === "https:" ? "http" : "unsafe"
  } catch { return "unsafe" }
}

// ---- inline ---------------------------------------------------------------------------

// Every scan that a later opener does not end is bounded (a label to 500 characters, a URL
// to 2,000), so a long run of unclosed `[`, `![`, `](` or `<http://` stays linear: model
// text re-renders on every streamed delta, and page text can steer it into such runs.
const TOKEN = new RegExp([
  /`[^`\n]+`/.source,                                             // inline code
  /!\[[^\]\n]{0,500}\]\([^)\n]{0,2000}\)/.source,                  // image
  /\[(?:EX-\d+)(?:\s*,\s*EX-\d+)*\]/.source,                      // span IDs
  /\[[^\]\n]{1,500}\]\([^)\s]{0,2000}(?:\s+"[^"\n]{0,500}")?\)/.source, // link
  /<https?:\/\/[^>\s]{1,2000}>/.source,                           // autolink
  /\[\d+\]/.source,                                               // numbered citation
  /\*\*[^*\n]+?\*\*|__[^_\n]+?__/.source,                         // bold
  /\*[^*\s][^*\n]*?\*|(?<![\w])_[^_\s][^_\n]*?_(?![\w])/.source,  // italic
].join("|"), "g")

function splitInline(text: string): string[] {
  const out: string[] = []
  let last = 0
  for (const m of text.matchAll(TOKEN)) {
    if (m.index! > last) out.push(text.slice(last, m.index))
    out.push(m[0]); last = m.index! + m[0].length
  }
  if (last < text.length) out.push(text.slice(last))
  return out
}

function LinkText({ href, label }: { href: string; label: ReactNode }) {
  return <span data-md-link="inert">{label}<span className="text-muted-foreground"> ({href})</span></span>
}

export function Inline({ text }: { text: string }) {
  const hooks = useContext(HooksContext)
  return (
    <>
      {splitInline(text).map((p, i) => {
        if (/^`[^`]+`$/.test(p)) return <code key={i} className="rounded bg-muted px-1 py-0.5 font-mono text-[0.9em]">{p.slice(1, -1)}</code>
        const img = p.match(/^!\[([^\]]*)\]\(([^)]*)\)$/)
        if (img) return <span key={i} data-md-image="" title="Image not loaded" className="text-muted-foreground italic">[image: {img[1] || "no description"}]</span>
        if (/^\[EX-\d+(\s*,\s*EX-\d+)*\]$/.test(p)) {
          const ids = p.slice(1, -1).split(",").map((s) => s.trim())
          const chips = ids.map((id) => hooks.span?.(id))
          if (chips.every((c) => c === undefined)) return <Fragment key={i}>{p}</Fragment>
          return <Fragment key={i}>{ids.map((id, j) => <Fragment key={id}>{chips[j] ?? `[${id}]`}</Fragment>)}</Fragment>
        }
        const link = p.match(/^\[([^\]]+)\]\(([^)\s]*)(?:\s+"[^"]*")?\)$/) ?? p.match(/^<()(https?:\/\/[^>]+)>$/)
        if (link) {
          const href = link[2], label = link[1] ? <Inline text={link[1]} /> : href
          const live = linkKind(href) === "http" ? hooks.link?.(href, label) : undefined
          return <Fragment key={i}>{live ?? <LinkText href={href} label={label} />}</Fragment>
        }
        if (/^\[\d+\]$/.test(p) && hooks.cite) return <Fragment key={i}>{hooks.cite(Number(p.slice(1, -1))) ?? p}</Fragment>
        if (/^\[\d+\]$/.test(p)) return (
          <sup key={i}><a href="#" onClick={(e) => e.preventDefault()}
            className="ml-0.5 rounded bg-muted px-1 font-mono text-[10.5px] text-muted-foreground no-underline hover:bg-accent hover:text-foreground">{p.slice(1, -1)}</a></sup>
        )
        if (/^(\*\*.+\*\*|__.+__)$/.test(p)) return <strong key={i} className="font-semibold text-foreground"><Inline text={p.slice(2, -2)} /></strong>
        if (/^(\*.+\*|_.+_)$/.test(p)) return <em key={i}><Inline text={p.slice(1, -1)} /></em>
        return <Fragment key={i}>{p}</Fragment>
      })}
    </>
  )
}

/** Lines of one paragraph: joined by a space, or by a line break when `breaks` is set. */
function Lines({ lines, breaks }: { lines: string[]; breaks?: boolean }) {
  if (!breaks) return <Inline text={lines.join(" ")} />
  return <>{lines.map((l, i) => <Fragment key={i}>{i > 0 && <br />}<Inline text={l} /></Fragment>)}</>
}

const hClass: Record<number, string> = {
  1: "mt-0 mb-4 text-[22px] font-semibold tracking-tight",
  2: "mt-8 mb-3 border-b pb-1.5 text-[16px] font-semibold",
  3: "mt-6 mb-2 text-[14.5px] font-semibold",
  4: "mt-4 mb-2 text-[13.5px] font-semibold text-muted-foreground",
  5: "mt-3 mb-1.5 text-[13px] font-semibold",
  6: "mt-3 mb-1.5 text-[12.5px] font-semibold text-muted-foreground",
}
/** Headings sized for a chat message rather than a page. */
const hCompact: Record<number, string> = {
  1: "mt-4 mb-2 text-[16px] font-semibold", 2: "mt-4 mb-2 text-[15px] font-semibold", 3: "mt-3 mb-1.5 text-[14px] font-semibold",
  4: "mt-3 mb-1.5 text-[14px] font-semibold", 5: "mt-3 mb-1 text-[13.5px] font-semibold", 6: "mt-3 mb-1 text-[13.5px] font-semibold text-muted-foreground",
}

/** The rendered blocks with no page furniture: for a chat message or any inline use. */
export function MarkdownBody({ markdown, breaks, compact, className }: { markdown: string; breaks?: boolean; compact?: boolean; className?: string }) {
  const blocks = parseMarkdown(markdown)
  return <div className={className}>{blocks.map((b, i) => <MdBlock key={i} b={b} breaks={breaks} compact={compact} />)}</div>
}

/** Roughly how many lines the text takes when rendered (a long line wraps at about `width` characters). */
export function renderedLines(markdown: string, width = 90): number {
  const wrap = (s: string) => Math.max(1, Math.ceil(s.length / width))
  let n = 0
  for (const b of parseMarkdown(markdown)) {
    switch (b.t) {
      case "p": case "quote": n += b.lines.reduce((a, l) => a + wrap(l), 0); break
      case "ul": case "ol": n += b.items.reduce((a, l) => a + wrap(l), 0); break
      case "table": n += b.rows.length + 1; break
      case "code": n += b.text.split("\n").length + 1; break
      default: n += 1
    }
  }
  return n
}

export function MarkdownView({ markdown, outline }: { markdown: string; outline?: boolean }) {
  const blocks = parseMarkdown(markdown)
  const heads = blocks.filter((b): b is Extract<Block, { t: "h" }> => b.t === "h" && b.level <= 3)
  return (
    <div className="@container h-full overflow-auto">
      <div className="mx-auto flex max-w-[1040px] gap-10 px-8 py-8">
        <article className="min-w-0 max-w-[720px] flex-1 text-[14px] leading-[1.65] text-foreground/90">
          {blocks.map((b, i) => <MdBlock key={i} b={b} />)}
        </article>
        {outline && heads.length > 1 && (
          <nav className="sticky top-0 hidden w-48 shrink-0 self-start text-[12.5px] @3xl:block">
            <div className="mb-2 text-[11px] font-medium tracking-wide text-muted-foreground uppercase">On this page</div>
            <ul className="space-y-1.5 border-l">
              {heads.map((h, i) => (
                <li key={h.id} className={cn("-ml-px border-l pl-3", i === 0 ? "border-foreground text-foreground" : "border-transparent text-muted-foreground", h.level === 3 && "pl-6")}>
                  <a href={`#${h.id}`} onClick={(e) => e.preventDefault()} className="hover:text-foreground">{h.text}</a>
                </li>
              ))}
            </ul>
          </nav>
        )}
      </div>
    </div>
  )
}

function MdBlock({ b, breaks, compact }: { b: Block; breaks?: boolean; compact?: boolean }): ReactNode {
  const gap = compact ? "my-2" : "my-3"
  switch (b.t) {
    case "h": {
      const H = `h${b.level}` as "h1"
      return <H id={compact ? undefined : b.id} className={(compact ? hCompact : hClass)[b.level]}><Inline text={b.text} /></H>
    }
    case "p": return <p className={gap}><Lines lines={b.lines} breaks={breaks} /></p>
    case "quote": return <blockquote className={cn(gap, "border-l-2 pl-3 text-muted-foreground")}><Lines lines={b.lines} breaks={breaks} /></blockquote>
    case "ul": return <ul className={cn(gap, "list-disc space-y-1 pl-5 marker:text-muted-foreground")}>{b.items.map((t, i) => <li key={i}><Lines lines={t.split("\n")} breaks={breaks} /></li>)}</ul>
    case "ol": return <ol className={cn(gap, "list-decimal space-y-1 pl-5 marker:text-muted-foreground")}>{b.items.map((t, i) => <li key={i}><Lines lines={t.split("\n")} breaks={breaks} /></li>)}</ol>
    case "hr": return <hr className={compact ? "my-3" : "my-6"} />
    case "code": return <pre data-lang={b.lang} className={cn(compact ? "my-2" : "my-4", "overflow-auto rounded-md border bg-muted/50 p-3 font-mono text-[12.5px]")}><code>{b.text}</code></pre>
    case "table": return (
      <div className={cn(compact ? "my-2" : "my-4", "overflow-x-auto rounded-lg border")}>
        <table className="w-full border-collapse text-[13px]">
          <thead className="bg-muted/60"><tr>{b.head.map((c, i) => <th key={i} className="border-b px-3 py-2 text-left font-medium"><Inline text={c} /></th>)}</tr></thead>
          <tbody>{b.rows.map((r, i) => (
            <tr key={i} className="border-b last:border-0">{r.map((c, j) => <td key={j} className="px-3 py-2 tabular-nums"><Inline text={c} /></td>)}</tr>
          ))}</tbody>
        </table>
      </div>
    )
  }
}
