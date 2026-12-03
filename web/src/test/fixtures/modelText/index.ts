// A research run's model message as the stream carries it, over the bundled fictional world
// (`.example` hosts, invented vendors): the excerpts the fetch tool minted, then the model's
// step with a GFM table, bold, a list, inline code, a world-web link and span IDs.
import type { StreamMessage } from "@/features/session/wire"

const RUN = "R-0007"
const AT = "2026-11-30T10:00:00Z"

export const MODEL_TEXT = [
  "## Listed prices",
  "",
  "Both vendors list a **per-unit** sensor price and a monthly fee. Corvane is the renamed OccuPoint line [EX-0239].",
  "",
  "| Item | Listed price | Source |",
  "|---|---|---|",
  "| Corvane Presence P1 sensor | USD 199 per unit | [EX-0239] |",
  "| Occupancy insights | USD 7 per sensor per month | [EX-0242, EX-0168] |",
  "",
  "- The P1 price is a *launch offer*",
  "- Insights is billed annually",
  "",
  "Checked on [the product page](https://corvane.example/product); the `price_usd` field reads `199`.",
  "An unminted id stays text: [EX-9999].",
].join("\n")

const minted = (seq: number, spans: Record<string, unknown>[]): StreamMessage => ({
  kind: "event", seq, type: "excerpts.minted", run: RUN, instance: "research", step: `${RUN}/research/t01/c0${seq}`, at: AT,
  payload: { shown: spans.map((s) => s.span_id), spans, tool: "fetch_page" },
})

export const modelTextStream: StreamMessage[] = [
  { kind: "event", seq: 1, type: "run.started", run: RUN, at: AT, payload: { agent: "research" } },
  minted(2, [
    { span_id: "EX-0239", source: "web", record_id: "web/corvane.example/product", version: "sha256:0b1c", start: 120, end: 236, tool: "fetch_page",
      text: "Corvane Presence P1 is the new name for OccuPoint. Corvane Presence P1 sensor: USD 199 per unit, one-off, launch offer." },
    { span_id: "EX-0242", source: "web", record_id: "web/corvane.example/product", version: "sha256:0b1c", start: 240, end: 300, tool: "fetch_page",
      text: "Occupancy insights: USD 7 per sensor per month, billed annually." },
  ]),
  minted(3, [
    { span_id: "EX-0168", source: "inputs", record_id: "input/notes/pricing.md", version: "sha256:77aa", start: 0, end: 48, tool: "read_document",
      text: "Insights fee confirmed at USD 7 per sensor-month." },
  ]),
  { kind: "event", seq: 4, type: "step.completed", run: RUN, instance: "research", step: `${RUN}/research/t02`, at: AT,
    payload: { kind: "model", value: { result: { finish: "stop", text: MODEL_TEXT, tool_calls: [] } }, usage: { input_tokens: 900, output_tokens: 160 } } },
  { kind: "synchronized", seq: 4 },
]
