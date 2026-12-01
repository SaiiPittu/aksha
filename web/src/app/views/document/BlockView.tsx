import type { Block } from "./types"
import { Absence } from "./blocks/Absence"
import { Callout } from "./blocks/Callout"
import { Cards } from "./blocks/Cards"
import { Claim } from "./blocks/Claim"
import { DiffSummary } from "./blocks/DiffSummary"
import { DocHeader } from "./blocks/DocHeader"
import { EntryLine } from "./blocks/EntryLine"
import { FieldList } from "./blocks/FieldList"
import { Heading } from "./blocks/Heading"
import { List } from "./blocks/List"
import { Paragraph } from "./blocks/Paragraph"
import { Progress } from "./blocks/Progress"
import { Properties } from "./blocks/Properties"
import { PullQuote } from "./blocks/PullQuote"
import { QuoteList } from "./blocks/QuoteList"
import { RawHint } from "./blocks/RawHint"
import { Section } from "./blocks/Section"
import { StateGrid } from "./blocks/StateGrid"
import { StatStrip } from "./blocks/StatStrip"
import { Table } from "./blocks/Table"
import { Timeline } from "./blocks/Timeline"
import { Unknown } from "./blocks/Unknown"

/** One block. An unknown block type renders nothing, so an older shell never breaks. */
export function BlockView({ b }: { b: Block }) {
  switch (b.type) {
    case "doc_header": return <DocHeader b={b} />
    case "heading": return <Heading b={b} />
    case "paragraph": return <Paragraph b={b} />
    case "pull_quote": return <PullQuote b={b} />
    case "properties": return <Properties b={b} />
    case "stat_strip": return <StatStrip b={b} />
    case "progress": return <Progress b={b} />
    case "callout": return <Callout b={b} />
    case "list": return <List b={b} />
    case "field_list": return <FieldList b={b} />
    case "table": return <Table b={b} />
    case "cards": return <Cards b={b} />
    case "quote_list": return <QuoteList b={b} />
    case "claim": return <Claim b={b} />
    case "entry_line": return <EntryLine b={b} />
    case "unknown": return <Unknown b={b} />
    case "absence": return <Absence b={b} />
    case "timeline": return <Timeline b={b} />
    case "state_grid": return <StateGrid b={b} />
    case "diff_summary": return <DiffSummary b={b} />
    case "section": return <Section b={b} />
    case "raw_hint": return <RawHint b={b} />
    default: return null
  }
}

export function BlockList({ blocks }: { blocks: Block[] }) {
  return <>{blocks.map((b, i) => <div key={i} data-testid="block" data-type={b.type} className="contents"><BlockView b={b} /></div>)}</>
}
