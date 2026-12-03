import { afterEach, describe, expect, it, vi } from "vitest"
import { render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { TooltipProvider } from "@/components/ui/tooltip"
import { ApiError } from "@/api"
import { foldMessages, initialStore } from "@/features/session/reducer"
import { findView } from "@/features/session/selectors"
import { stream } from "@/features/session/__fixtures__/load"
import type { Run, UploadedFile, UploadRow, ViewRef } from "@/features/session/types"
import { groupRows, rowOfView, uploadSummary, uploadsView } from "@/features/session/uploads"
import { ViewRenderer } from "@/app/views/ViewRenderer"
import { Composer } from "./Composer"
import { UploadsLine } from "./Uploads"
import { RunCounts, runCounts } from "./RunCounts"

const wrap = (ui: React.ReactNode) => {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}><TooltipProvider>{ui}</TooltipProvider></QueryClientProvider>)
}

/** The bundled sample world's 22 input paths. */
const PATHS = [
  "contributors/records.csv", "disclosures/2026-03-10-trade-show-demo.md", "disclosures/consultant-email.eml.txt", "disclosures/history.csv",
  "notes/C1-self-calibration.md", "notes/C2-sensor-placement.md", "notes/C3-privacy-preserving-coordination.md", "notes/C4-battery-saving-sampling.md",
  "priorities/business-priorities.md", ...Array.from({ length: 10 }, (_, i) => `publications/SYN-PUB-${String(i + 1).padStart(4, "0")}.${i === 5 ? "pdf.txt" : "json"}`),
  "reviews/reviews.json", "templates/filing-information-worksheet.md", "templates/invention-disclosure-form.md",
]
const kindOf = (p: string): ViewRef["kind"] => (p.endsWith(".csv") ? "table" : p.endsWith(".md") ? "markdown" : p.endsWith(".json") ? "json" : "text")
const doc = (path: string, n: number, version = 1, change?: ViewRef["change"]): ViewRef => ({
  id: `input:${path}@v${version}`, kind: kindOf(path), title: path, source: "input", version: `v${version}`,
  versions: Array.from({ length: version }, (_, i) => `v${i + 1}`), docKey: `D-${String(n).padStart(4, "0")}`, size: 100 * n, change,
})
const fresh = PATHS.map((p, i) => doc(p, i + 1, 1, "new"))

describe("the upload line", () => {
  it("reads a fresh upload as its count, all stored, then the counts by top folder", () => {
    const text = uploadSummary(fresh.map(rowOfView))
    expect(text).toBe("22 files · 22 stored · publications 10 · notes 4 · disclosures 3 · templates 2 · …")
    expect(text.startsWith("22 files · 22 stored")).toBe(true)
  })

  it("reads the same folder attached again (every file unchanged) as stored, not as a re-upload", () => {
    // A recorded walkthrough attaches the same 22 files more than once and waits for this text.
    const again = PATHS.map((p, i) => doc(p, i + 1, 1, "unchanged")).map(rowOfView)
    expect(uploadSummary(again)).toBe("22 files · 22 stored · publications 10 · notes 4 · disclosures 3 · templates 2 · …")
  })

  it("is a re-upload only when something changed; unchanged files beside it read as unchanged", () => {
    const rows = [doc("disclosures/history.csv", 4, 2, "changed"), doc("notes/C1-self-calibration.md", 5, 1, "unchanged")].map(rowOfView)
    expect(uploadSummary(rows)).toMatch(/^2 files · 1 changed \(v1 → v2\) · 1 unchanged/)
  })

  it("reads a re-upload as what changed, with the version move, and what is new", () => {
    const rows = [doc("disclosures/history.csv", 4, 2), doc("disclosures/consultant-email.eml.txt", 3, 2), doc("publications/SYN-PUB-0011.json", 23, 1)].map(rowOfView)
    expect(uploadSummary(rows)).toBe("3 files · 2 changed (v1 → v2) · 1 new · disclosures 2 · publications 1")
  })

  it("reads the recorded re-upload (document.stored facts) the same way in the thread", () => {
    const after = foldMessages(foldMessages(initialStore("S-ui-0001"), stream("conversation.live.jsonl")), stream("reupload.tail.jsonl"))
    const files = after.state.messages.at(-1)!.parts.find((p) => p.type === "files")
    const rows = files?.type === "files" ? files.files.map(rowOfView) : []
    expect(uploadSummary(rows)).toMatch(/^3 files · 2 changed \(v1 → v2\) · 1 new/)
    expect(rows.find((r) => r.path === "disclosures/history.csv")).toMatchObject({ status: "changed", from: 1, version: 2 })
    expect(rows.every((r) => r.size! > 0)).toBe(true)
  })

  it("counts refused files with their code kept on the row, and groups by type without folders", () => {
    const rows: UploadRow[] = [
      { path: "a.csv", kind: "table", status: "refused", code: "too_large" },
      { path: "b.md", kind: "markdown", status: "stored", version: 1 },
    ]
    expect(uploadSummary(rows)).toBe("2 files · 1 stored · 1 refused · Markdown 1 · Table 1")
  })

  it("is one line with a paperclip icon and no emoji; the line and Show files open the panel", async () => {
    const onOpen = vi.fn()
    const { container } = wrap(<UploadsLine rows={fresh.map(rowOfView)} onOpen={onOpen} />)
    expect(screen.getByText(/^22 files · 22 stored/)).toBeInTheDocument()
    expect(container.querySelector("svg.lucide-paperclip")).not.toBeNull()
    expect(container.textContent).not.toMatch(/\p{Extended_Pictographic}/u)
    await userEvent.click(screen.getByRole("button", { name: "Show files" }))
    await userEvent.click(screen.getByText(/^22 files/))
    expect(onOpen).toHaveBeenCalledTimes(2)
  })
})

describe("the Uploads view", () => {
  afterEach(() => vi.unstubAllGlobals())

  const csv = "id,date,title\nDISC-05,2026-01-05,Trade show demo\n"
  const graph = {
    nodes: [
      { id: "input/disclosures/history.csv@v1", type: "record", record: "input/disclosures/history.csv", version: 1 },
      { id: "patent.extraction/C1@v1", type: "artifact", kind: "patent.extraction", key: "C1", version: 1, freshness: "current" },
    ],
    edges: [{ from: "input/disclosures/history.csv@v1", to: "patent.extraction/C1@v1", type: "read" }],
  }
  const serve = () => {
    const fn = vi.fn(async (input: RequestInfo | URL) => {
      const u = new URL(String(input), "http://localhost")
      if (u.pathname === "/api/v1/documents/D-0004") return new Response(csv, { headers: { "Content-Type": "text/csv" } })
      if (u.pathname === "/api/v1/graph") return new Response(JSON.stringify(graph), { headers: { "Content-Type": "application/json" } })
      return new Response(JSON.stringify({ error: { code: "not_found", message: u.pathname, details: null } }), { status: 404 })
    })
    vi.stubGlobal("fetch", fn)
    return fn
  }

  it("groups the files by folder, one row each with type, version, size and status; or by type", async () => {
    wrap(<ViewRenderer view={uploadsView("m1", fresh.map(rowOfView), "S-1")} />)
    expect(document.querySelectorAll("[data-upload-row]")).toHaveLength(22)
    const pubs = screen.getByRole("region", { name: "publications, 10 files" })
    expect(within(pubs).getAllByRole("listitem")).toHaveLength(10)
    const history = document.querySelector('[data-upload-row="disclosures/history.csv"]') as HTMLElement
    expect(history).toHaveTextContent("Table")
    expect(history).toHaveTextContent("v1")
    expect(history).toHaveTextContent("400 B")
    expect(history).toHaveTextContent("stored")
    await userEvent.click(screen.getByRole("radio", { name: "Type" }))
    expect(screen.getByRole("region", { name: "JSON, 10 files" })).toBeInTheDocument()
    expect(screen.getByRole("region", { name: "Markdown, 8 files" })).toBeInTheDocument()
  })

  it("orders groups largest first", () => {
    expect(groupRows(fresh.map(rowOfView)).map((g) => g.name)).toEqual(["publications", "notes", "disclosures", "templates", "contributors", "priorities", "reviews"])
  })

  it("shows a re-upload's changed, new and refused rows with their status", () => {
    const rows = [...[doc("disclosures/history.csv", 4, 2), doc("publications/SYN-PUB-0011.json", 23, 1)].map(rowOfView),
      { path: "big.bin", kind: "text", status: "refused", code: "too_large", reason: "over the size limit" } as UploadRow]
    wrap(<ViewRenderer view={uploadsView("m2", rows)} />)
    expect(document.querySelector('[data-upload-row="disclosures/history.csv"]')).toHaveTextContent("changed (v1 → v2)")
    expect(document.querySelector('[data-upload-row="publications/SYN-PUB-0011.json"]')).toHaveTextContent("new")
    const refused = document.querySelector('[data-upload-row="big.bin"]') as HTMLElement
    expect(refused).toHaveTextContent("refused · too_large")
    expect(refused).toHaveTextContent("over the size limit")
    expect(within(refused).queryByRole("button", { name: /^Raw/ })).toBeNull()
  })

  it("opens a file as its raw bytes, as Aksha read it (the parsed table), and what read it", async () => {
    const fn = serve()
    const onOpen = vi.fn()
    wrap(<ViewRenderer view={uploadsView("m1", fresh.map(rowOfView), "S-1")} onOpen={onOpen} />)
    await userEvent.click(screen.getByRole("button", { name: "Raw: disclosures/history.csv" }))
    const raw = await screen.findByLabelText("Raw disclosures/history.csv")
    expect(raw.textContent).toBe(csv)
    await userEvent.click(screen.getByRole("button", { name: "Aksha view: disclosures/history.csv" }))
    const aksha = screen.getByRole("region", { name: "Aksha view of disclosures/history.csv" })
    const table = await within(aksha).findByRole("table")
    expect(within(table).getByText("DISC-05")).toBeInTheDocument()
    expect(within(table).getByText("title")).toBeInTheDocument()
    await userEvent.click(screen.getByRole("button", { name: "Used by: disclosures/history.csv" }))
    const reader = await screen.findByRole("button", { name: /patent\.extraction\/C1@v1/ })
    await userEvent.click(reader)
    expect(onOpen).toHaveBeenCalledWith(expect.objectContaining({ id: "artifact:patent.extraction/C1@v1", ref: "patent.extraction/C1@v1" }))
    expect(fn.mock.calls.some(([u]) => String(u).includes("/api/v1/graph?session=S-1"))).toBe(true)
    expect(fn.mock.calls.some(([u]) => String(u).includes("/api/v1/documents/D-0004?version=1"))).toBe(true)
  })

  it("is reachable from a ?view= link: the thread's files part resolves to it", () => {
    const after = foldMessages(foldMessages(initialStore("S-ui-0001"), stream("conversation.live.jsonl")), stream("reupload.tail.jsonl"))
    const msg = after.state.messages.at(-1)!
    const v = findView(after.state, `uploads:${msg.id}`)
    expect(v).toMatchObject({ kind: "uploads", title: "Uploads · 3 files", uploads: { session: "S-ui-0001" } })
    expect(v?.uploads?.files).toHaveLength(3)
  })
})

describe("the composer's attachments", () => {
  const files = (n: number) => Array.from({ length: n }, (_, i) => new File(["a,b\n1,2"], `f${i}.${i % 3 ? "csv" : "md"}`, { type: "text/plain" }))
  const stored = (fs: File[]): UploadedFile[] => fs.map((f, i) => ({
    path: f.name, change: "new", to: 1, view: { id: `input:${f.name}@v1`, kind: f.name.endsWith(".md") ? "markdown" : "table", title: f.name, source: "input", version: "v1", versions: ["v1"], docKey: `D-${i}` },
  }))

  it("collapse to one line with the count and an expand; each file's progress stays in the list", async () => {
    let resolve!: (f: UploadedFile[]) => void
    const onUpload = vi.fn((fs: File[], onProgress?: (p: { path: string; loaded: number; total: number }[]) => void) => {
      onProgress?.(fs.map((f) => ({ path: f.name, loaded: 3, total: 6 })))
      return new Promise<UploadedFile[]>((r) => { resolve = r })
    })
    const onSend = vi.fn(() => Promise.resolve())
    const { container } = wrap(<Composer onSend={onSend} onUpload={onUpload} runOpen={false} />)
    const fs = files(22)
    await userEvent.upload(container.querySelector("input[type=file]") as HTMLInputElement, fs)
    expect(await screen.findByText(/^22 files · 0 stored · 22 uploading 50%/)).toBeInTheDocument()
    expect(screen.queryByRole("list", { name: "Attachments" })).toBeNull()
    await userEvent.click(screen.getByRole("button", { name: "Show files" }))
    const list = screen.getByRole("list", { name: "Attachments" })
    expect(within(list).getAllByRole("listitem")).toHaveLength(22)
    expect(within(list).getAllByText("50%")).toHaveLength(22)
    resolve(stored(fs))
    expect(await screen.findByText(/^22 files · 22 stored · Table 14 · Markdown 8$/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole("button", { name: "Hide files" }))
    expect(screen.queryByRole("list", { name: "Attachments" })).toBeNull()
    await userEvent.type(screen.getByLabelText("Message"), "go{Enter}")
    const sent = (onSend.mock.calls[0] as unknown as [{ files: ViewRef[] }])[0].files
    expect(sent).toHaveLength(22)
    expect(sent[0]).toMatchObject({ change: "new", size: 6 }) // the size the upload reported
  })

  it("keeps each refusal's code reachable in the expanded list", async () => {
    const onUpload = vi.fn(() => Promise.reject(new ApiError(413, "too_large", "over the limit")))
    const { container } = wrap(<Composer onSend={vi.fn()} onUpload={onUpload} runOpen={false} />)
    await userEvent.upload(container.querySelector("input[type=file]") as HTMLInputElement, files(3))
    expect(await screen.findByText(/^3 files · 0 stored · 3 refused/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole("button", { name: "Show files" }))
    expect(within(screen.getByRole("list", { name: "Attachments" })).getAllByText("too_large")).toHaveLength(3)
    await userEvent.click(screen.getByRole("button", { name: "Remove all attachments" }))
    expect(screen.queryByText(/3 files/)).toBeNull()
  })

  it("reads a re-upload as changed (v1 → v2) on the line", async () => {
    const onUpload = vi.fn((fs: File[]) => Promise.resolve(fs.map((f, i): UploadedFile => ({
      path: f.name, change: i < 2 ? "changed" : "new", from: i < 2 ? 1 : undefined, to: i < 2 ? 2 : 1,
      view: { id: `input:${f.name}`, kind: "table", title: f.name, source: "input", version: i < 2 ? "v2" : "v1" },
    }))))
    const { container } = wrap(<Composer onSend={vi.fn()} onUpload={onUpload} runOpen={false} />)
    await userEvent.upload(container.querySelector("input[type=file]") as HTMLInputElement, files(3))
    expect(await screen.findByText(/^3 files · 2 changed \(v1 → v2\) · 1 new/)).toBeInTheDocument()
  })
})

describe("the run header's counts", () => {
  const run = (r: Partial<Run>): Run => ({ id: "R-0001", agent: "patent", status: "run", label: "Running", turns: "0", tokens: "0", elapsed: "0s", ...r })
  const t0 = Date.parse("2026-11-27T18:11:05Z")

  it("never shows zeros: a count not known yet is left out", () => {
    expect(runCounts(run({ turnCount: 0, tokenCount: 0 }), t0)).toEqual([])
    expect(runCounts(run({ turnCount: 0, tokenCount: 0, startedAt: "2026-11-27T18:11:05Z" }), t0 + 4200)).toEqual(["4.2s"])
  })

  it("counts model turns and tokens, and the time from run.started to now while it runs", () => {
    expect(runCounts(run({ turnCount: 3, tokenCount: 1520, startedAt: "2026-11-27T18:11:05Z" }), t0 + 75_000)).toEqual(["3 turns", "1.5k tok", "1m 15s"])
    // Fake models report no usage: tokens stay out rather than reading 0.
    expect(runCounts(run({ turnCount: 1, tokenCount: 0, startedAt: "2026-11-27T18:11:05Z" }), t0 + 2000)).toEqual(["1 turn", "2.0s"])
  })

  it("stops the clock at run.ended", () => {
    const r = run({ status: "ok", label: "Complete", turnCount: 57, tokenCount: 0, startedAt: "2026-11-27T18:11:05Z", endedAt: "2026-11-27T18:11:35Z" })
    expect(runCounts(r, t0 + 999_000)).toEqual(["57 turns", "30s"])
  })

  it("for the recorded workflow run while it is Running, shows its real turns and a live clock", () => {
    const live = stream("conversation.live.jsonl")
    const mid = foldMessages(initialStore("S-ui-0001"), live.filter((m) => m.kind !== "event" || m.seq <= 400))
    const r = mid.state.runs[0]
    expect(r.status).not.toBe("ok")
    expect(r.turnCount).toBeGreaterThan(0)
    expect(r.startedAt).toBe("2026-11-27T18:11:05.553935Z")
    const parts = runCounts(r, Date.parse("2026-11-27T18:12:05.553935Z"))
    expect(parts[0]).toBe(`${r.turnCount} turns`)
    expect(parts.at(-1)).toBe("1m 00s")
    expect(parts.join(" ")).not.toMatch(/\b0 (turns|tok)\b/)
    wrap(<RunCounts run={r} />)
    expect(screen.getByLabelText("Run counts")).toHaveTextContent(`${r.turnCount} turns`)
    expect(screen.getByLabelText("Run counts")).not.toHaveTextContent("0 tok")
  })

  it("records run.ended's time on the run", () => {
    const done = foldMessages(initialStore("S-ui-0001"), stream("conversation.live.jsonl"))
    const r = done.state.runs[0]
    expect(r.endedAt).toBeTruthy()
    expect(Date.parse(r.endedAt!)).toBeGreaterThan(Date.parse(r.startedAt!))
  })
})

describe("a new chat's upload", () => {
  it("shows once, on the message: the replayed document.stored facts before user.message add no second line", () => {
    const view = doc("contributors/records.csv", 1, 1, "new")
    const seeded = foldMessages(initialStore("S-ui-0001"), [])
    const opt = { ...seeded, state: { ...seeded.state, messages: [{ id: "opt:c1", role: "user" as const, author: "You", at: "2026-11-27T18:11:05Z", pending: true, parts: [{ type: "text" as const, text: "go" }, { type: "files" as const, files: [view] }] }] } }
    const docs = stream("conversation.live.jsonl").filter((m) => m.kind === "event" && m.type === "document.stored")
    const s = foldMessages(opt, docs)
    expect(s.state.messages).toHaveLength(1)
    expect(s.state.artifacts.filter((v) => v.source === "input")).toHaveLength(22)
  })

  it("still shows the Inputs changed notice when the first message is pending (its See the impact)", () => {
    const seeded = foldMessages(initialStore("S-ui-0001"), [])
    const opt = { ...seeded, state: { ...seeded.state, messages: [{ id: "opt:c1", role: "user" as const, author: "You", at: "2026-11-27T18:11:05Z", pending: true, parts: [{ type: "text" as const, text: "go" }] }] } }
    const changed = stream("reupload.tail.jsonl").filter((m) => m.kind === "event" && m.type === "source.changed")
    expect(changed.length).toBeGreaterThan(0)
    const s = foldMessages(opt, changed)
    const notice = s.state.messages.flatMap((m) => m.parts).find((p) => p.type === "notice" && p.text.startsWith("Inputs changed"))
    expect(notice).toBeTruthy()
  })
})

describe("the run header's clock", () => {
  it("starts from the run's own start when a new run opens after another ended", async () => {
    vi.useFakeTimers({ toFake: ["Date", "setInterval", "clearInterval"] })
    try {
      vi.setSystemTime(Date.parse("2026-11-27T18:20:00Z"))
      const base = { agent: "patent", turns: "0", tokens: "0", elapsed: "0s", turnCount: 2, tokenCount: 0 }
      const ended: Run = { ...base, id: "R-0001", status: "ok", label: "Complete", startedAt: "2026-11-27T18:11:05Z", endedAt: "2026-11-27T18:11:35Z" }
      const { rerender } = render(<RunCounts run={ended} />)
      vi.setSystemTime(Date.parse("2026-11-27T18:30:05Z"))
      rerender(<RunCounts run={{ ...base, id: "R-0002", status: "run", label: "Rebuilding", startedAt: "2026-11-27T18:30:00Z" }} />)
      expect(screen.getByLabelText("Run counts")).toHaveTextContent("2 turns·5.0s")
    } finally { vi.useRealTimers() }
  })
})
