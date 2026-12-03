import { render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { createMemoryRouter, Outlet, RouterProvider } from "react-router"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { Role } from "@/api"
import { ArtifactDetail } from "@/api/schemas"
import { TooltipProvider } from "@/components/ui/tooltip"
import { ViewerProvider, type Viewer } from "@/features/auth/principal"
import type { ViewRef } from "@/features/session/types"
import { fixture } from "@/test/fixtures/artifacts"
import { correctionDetail, correctionsList } from "@/test/fixtures/corrections"
import { apiError, json, mockFetch, type Call } from "@/test/utils"
import { artifactMeta, contentView } from "@/app/views/load"
import { ViewRenderer } from "@/app/views/ViewRenderer"
import { FilesPage, InboxPage } from "@/app/pages/Pages"
import { CorrectionDetailPage, CorrectionsPage } from "./CorrectionsPages"

const rendersKind = vi.hoisted(() => ({ impact: false }))
vi.mock("@/app/views/ViewRenderer", async (orig) => {
  const real = await orig<typeof import("@/app/views/ViewRenderer")>()
  return { ...real, rendersKind: (k: string) => (k === "impact" ? rendersKind.impact : real.rendersKind(k)) }
})

const viewer = (role: Role): Viewer => ({ userId: "u-1", name: "Ada", email: "ada@example.test", initials: "A", role, org: "Example Lab", mode: "account" })

function renderAt(path: string, element: React.ReactNode, role: Role = "owner", pattern = path) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  const router = createMemoryRouter([
    { element: <ViewerProvider value={viewer(role)}><Outlet /></ViewerProvider>, children: [
      { path: pattern, element },
      { path: "/corrections", element: <p>corrections list</p> },
    ] },
  ], { initialEntries: [path] })
  return { ...render(<QueryClientProvider client={qc}><TooltipProvider><RouterProvider router={router} /></TooltipProvider></QueryClientProvider>), router, qc }
}

const needs = (version = 1, versions = [1]): ViewRef => {
  const d = ArtifactDetail.parse({ ...fixture("fake-research/research.needs@v1").detail, version, versions, ref: `research.needs@v${version}` })
  return contentView({ id: `artifact:${d.ref}`, kind: "document", title: "research.needs", source: "artifact", ref: d.ref, version: `v${version}`,
    versions: versions.map((v) => `v${v}`), artifact: artifactMeta(d) }, d.content)
}

const commands = (calls: Call[]) => calls.filter((c) => c.method === "POST" && c.path === "/api/v1/commands")
const accepted = (n: number) => json({ receipt: { command_id: `c-${n}`, seq: 100 + n, status: "accepted", replayed: false } })

beforeEach(() => { try { localStorage.clear() } catch { /* none */ } rendersKind.impact = false })
afterEach(() => vi.unstubAllGlobals())

describe("propose a correction on a rendered field", () => {
  const PHRASE = "/needs/0/phrase"
  const button = (c: HTMLElement) => c.querySelector<HTMLButtonElement>(`[data-propose-correction="${PHRASE}"]`)

  it("the field's own pointer and value reach the form; the command carries a fresh ID each send", async () => {
    const { calls } = mockFetch({
      "POST /api/v1/commands": (_c, n) => (n === 1 ? apiError(409, "target_moved", "research.needs@v1 is not current; the current version is research.needs@v2") : accepted(n)),
    })
    const { container } = renderAt("/", <ViewRenderer view={needs()} />)
    const b = button(container)!
    expect(b).not.toBeNull()
    expect(b).toHaveAccessibleName(/^Propose a correction to Phrase/)
    await userEvent.click(b)
    const dialog = await screen.findByRole("dialog", { name: "Propose a correction" })
    expect(within(dialog).getByTestId("correction-target")).toHaveTextContent("research.needs@v1#/needs/0/phrase")
    expect(within(dialog).getByTestId("correction-current")).toHaveTextContent("7 of 40 reviews in this sample")
    const value = within(dialog).getByRole("textbox", { name: "New value" })
    expect(value).toHaveValue("7 of 40 reviews in this sample")
    await userEvent.clear(value)
    await userEvent.type(value, "8 of 40 reviews in this sample")
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Evidence 1" }), "Review R-031 also names the battery.")
    await userEvent.type(within(dialog).getByRole("textbox", { name: /Citation/ }), "input/reviews/reviews.json")
    await userEvent.click(within(dialog).getByRole("button", { name: "Send for approval" }))

    // Refused: shown with its code, the form kept.
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("target_moved")
    expect(within(dialog).getByRole("alert")).toHaveTextContent("the current version is research.needs@v2")
    await userEvent.click(within(dialog).getByRole("button", { name: "Send for approval" }))
    expect(await screen.findByText("Correction proposed")).toBeInTheDocument()

    const sent = commands(calls)
    expect(sent).toHaveLength(2)
    expect(sent[0].body).toEqual({
      command: "ProposeCorrection",
      args: { target: "research.needs@v1#/needs/0/phrase", value: "8 of 40 reviews in this sample", evidence: ["Review R-031 also names the battery."], cites: ["input/reviews/reviews.json"] },
      command_id: expect.stringMatching(/^c-/),
    })
    expect((sent[1].body as { args: unknown }).args).toEqual((sent[0].body as { args: unknown }).args)
    expect((sent[1].body as { command_id: string }).command_id).not.toBe((sent[0].body as { command_id: string }).command_id)
  })

  it("a JSON value is sent parsed", async () => {
    const { calls } = mockFetch({ "POST /api/v1/commands": accepted(1) })
    const { container } = renderAt("/", <ViewRenderer view={needs()} />)
    await userEvent.click(container.querySelector<HTMLButtonElement>('[data-propose-correction="/needs/0/count"]')!)
    const dialog = await screen.findByRole("dialog")
    expect(within(dialog).getByRole("button", { name: "JSON" })).toHaveAttribute("aria-pressed", "true")
    const value = within(dialog).getByRole("textbox", { name: "New value" })
    await userEvent.clear(value)
    await userEvent.type(value, "8")
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Evidence 1" }), "Recount.")
    await userEvent.click(within(dialog).getByRole("button", { name: "Send for approval" }))
    await screen.findByText("Correction proposed")
    expect(commands(calls)[0].body).toMatchObject({ args: { target: "research.needs@v1#/needs/0/count", value: 8, evidence: ["Recount."] } })
  })

  it("nothing is sent without evidence, or with JSON that does not parse", async () => {
    const { calls } = mockFetch({})
    const { container } = renderAt("/", <ViewRenderer view={needs()} />)
    await userEvent.click(button(container)!)
    const dialog = await screen.findByRole("dialog")
    await userEvent.type(within(dialog).getByRole("textbox", { name: "New value" }), " (revised)")
    await userEvent.click(within(dialog).getByRole("button", { name: "Send for approval" }))
    expect(within(dialog).getByRole("alert")).toHaveTextContent("at least one piece of evidence")
    await userEvent.click(within(dialog).getByRole("button", { name: "JSON" }))
    expect(within(dialog).getAllByRole("alert")[0]).toHaveTextContent(/^Not valid JSON/)
    expect(commands(calls)).toHaveLength(0)
  })

  it("is reachable from the keyboard: Tab to the field's action, Enter opens the form", async () => {
    mockFetch({})
    const { container } = renderAt("/", <ViewRenderer view={needs()} />)
    const b = button(container)!
    b.focus()
    expect(b).toHaveFocus()
    await userEvent.keyboard("{Enter}")
    expect(await screen.findByRole("dialog", { name: "Propose a correction" })).toBeInTheDocument()
    await userEvent.keyboard("{Escape}")
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull())
  })

  it("is not offered to a viewer, nor on an older version, nor outside the app", () => {
    mockFetch({})
    const viewerSees = renderAt("/", <ViewRenderer view={needs()} />, "viewer")
    expect(viewerSees.container.querySelector("[data-propose-correction]")).toBeNull()
    viewerSees.unmount()
    const older = renderAt("/", <ViewRenderer view={needs(1, [1, 2])} />)
    expect(older.container.querySelector("[data-propose-correction]")).toBeNull()
    older.unmount()
    const bare = render(<QueryClientProvider client={new QueryClient()}><ViewRenderer view={needs()} /></QueryClientProvider>)
    expect(bare.container.querySelector("[data-propose-correction]")).toBeNull()
  })
})

describe("propose a correction to an input record (Files)", () => {
  it("starts from the file's text and sends the full new text against its record ID", async () => {
    const { calls } = mockFetch({
      "GET /api/v1/documents": json({ documents: [{ doc_key: "D-0004", path: "disclosures/history.csv", version: 1, versions: [1], media_type: "text/csv" }] }),
      "GET /api/v1/artifacts": json({ artifacts: [] }),
      "POST /api/v1/commands": accepted(1),
    })
    // The document's bytes are text, not JSON.
    const routed = globalThis.fetch
    vi.stubGlobal("fetch", (input: RequestInfo | URL, init?: RequestInit) => (String(input).endsWith("/documents/D-0004")
      ? Promise.resolve(new Response("id,date\nDISC-05,2026-01-05\n", { headers: { "Content-Type": "text/csv" } })) : routed(input, init)))
    renderAt("/files", <FilesPage />)
    await userEvent.click(await screen.findByRole("tab", { name: /Inputs/ }))
    await userEvent.click(await screen.findByRole("button", { name: "Propose a correction to disclosures/history.csv" }))
    const dialog = await screen.findByRole("dialog")
    const text = within(dialog).getByRole("textbox", { name: "New text" })
    expect(within(dialog).queryByRole("group", { name: "Value as" })).toBeNull()
    expect(text).toHaveValue("id,date\nDISC-05,2026-01-05\n")
    await userEvent.clear(text)
    await userEvent.type(text, "id,date{enter}DISC-05,2025-11-21{enter}")
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Evidence 1" }), "The email header shows 21 Nov 2025.")
    await userEvent.click(within(dialog).getByRole("button", { name: "Send for approval" }))
    await screen.findByText("Correction proposed")
    expect(commands(calls)[0].body).toMatchObject({
      command: "ProposeCorrection",
      args: { target: "input/disclosures/history.csv", value: "id,date\nDISC-05,2025-11-21\n", evidence: ["The email header shows 21 Nov 2025."] },
    })
  })
})

describe("proposals in Waiting on you", () => {
  const routes = (over: Record<string, unknown> = {}) => ({
    "GET /api/v1/sessions": json({ sessions: [] }),
    "GET /api/v1/corrections": json(correctionsList),
    ...over,
  })

  it("a member sees the ones any member decides, with Approve and Reject; a named owner role's are not theirs", async () => {
    mockFetch(routes())
    renderAt("/inbox", <InboxPage />, "member")
    const row = await screen.findByRole("row", { name: /K-0002/ })
    expect(row).toHaveTextContent("Replace the text of input/disclosures/history.csv (new text, 2 lines)")
    expect(within(row).getByRole("button", { name: "Approve K-0002" })).toBeInTheDocument()
    expect(within(row).getByRole("button", { name: "Reject K-0002" })).toBeInTheDocument()
    expect(screen.queryByRole("row", { name: /K-0003/ })).toBeNull()
    // Applied and rejected corrections wait on nobody.
    expect(screen.queryByRole("row", { name: /K-0001|K-0004/ })).toBeNull()
  })

  it("Approve sends DecideCorrection under the owner role the correction names", async () => {
    const { calls } = mockFetch(routes({ "POST /api/v1/commands": accepted(1) }))
    renderAt("/inbox", <InboxPage />, "admin")
    await userEvent.click(await screen.findByRole("button", { name: "Approve K-0003" }))
    await waitFor(() => expect(commands(calls)).toHaveLength(1))
    expect(commands(calls)[0].body).toEqual({ command: "DecideCorrection", args: { correction_id: "K-0003", approve: true }, by: "counsel", command_id: expect.stringMatching(/^c-/) })
  })

  it("Reject sends the note; a refusal shows with its code", async () => {
    const { calls } = mockFetch(routes({ "POST /api/v1/commands": apiError(409, "not_domain_owner", "K-0002 is decided by person") }))
    renderAt("/inbox", <InboxPage />, "owner")
    await userEvent.click(await screen.findByRole("button", { name: "Reject K-0002" }))
    await userEvent.type(screen.getByRole("textbox", { name: "Rejection note for K-0002" }), "The email is forwarded; its date is the forward's.")
    await userEvent.click(screen.getByRole("button", { name: "Reject" }))
    expect(await screen.findByRole("alert")).toHaveTextContent("not_domain_owner")
    expect(commands(calls)[0].body).toMatchObject({ command: "DecideCorrection", args: { correction_id: "K-0002", approve: false, note: "The email is forwarded; its date is the forward's." }, by: "person" })
  })

  it("a viewer is shown none, and a server without the reads leaves the inbox as it was", async () => {
    mockFetch(routes())
    const v = renderAt("/inbox", <InboxPage />, "viewer")
    expect(await screen.findByText("Nothing is waiting on you")).toBeInTheDocument()
    v.unmount()
    mockFetch(routes({ "GET /api/v1/corrections": apiError(404, "not_found", "no route") }))
    renderAt("/inbox", <InboxPage />, "owner")
    expect(await screen.findByText("Nothing is waiting on you")).toBeInTheDocument()
  })
})

describe("the corrections pages", () => {
  it("lists every correction with its state, what changes and who decides", async () => {
    mockFetch({ "GET /api/v1/corrections": json(correctionsList) })
    renderAt("/corrections", <CorrectionsPage />, "owner", "/corrections")
    const applied = await screen.findByRole("row", { name: /K-0001/ })
    expect(applied).toHaveAttribute("data-correction-state", "applied")
    expect(applied).toHaveTextContent("Applied")
    expect(applied).toHaveTextContent("research.needs@v1 › needs › 1 › phrase")
    expect(applied).toHaveTextContent("8 of 40 reviews in this sample")
    expect(screen.getByRole("row", { name: /K-0003/ })).toHaveTextContent("counsel")
    // An outbox write that was abandoned reads as failed, with its own tab.
    expect(screen.getByRole("row", { name: /K-0005/ })).toHaveAttribute("data-correction-state", "failed")
    expect(screen.getByRole("row", { name: /K-0005/ })).toHaveTextContent("Failed to apply")
    await userEvent.click(screen.getByRole("tab", { name: /Failed/ }))
    expect(screen.getAllByRole("row")).toHaveLength(2)
    await userEvent.click(screen.getByRole("tab", { name: /Waiting/ }))
    expect(screen.getAllByRole("row")).toHaveLength(3)
  })

  it("a failed correction says the write was abandoned, and names its source system", async () => {
    const k5 = correctionsList.corrections.find((c) => c.id === "K-0005")!
    mockFetch({ "GET /api/v1/corrections/K-0005": json({ ...k5, reopened: [], replacements: [] }) })
    renderAt("/corrections/K-0005", <CorrectionDetailPage />, "owner", "/corrections/:id")
    expect(await screen.findByText(/the write to crm was abandoned/)).toBeInTheDocument()
    expect(screen.getByText("A write to the source system")).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /See the impact/ })).toBeNull()
  })

  it("says so when the server does not serve the reads yet", async () => {
    mockFetch({ "GET /api/v1/corrections": apiError(404, "not_found", "no route") })
    renderAt("/corrections", <CorrectionsPage />, "owner", "/corrections")
    expect(await screen.findByText("This server does not list corrections")).toBeInTheDocument()
  })

  it("an applied correction: what it reopened and replaced; See the impact waits for the impact view", async () => {
    mockFetch({ "GET /api/v1/corrections/K-0001": json(correctionDetail["K-0001"]) })
    renderAt("/corrections/K-0001", <CorrectionDetailPage />, "owner", "/corrections/:id")
    expect(await screen.findByText("Review R-031 also names the battery; the count missed it.")).toBeInTheDocument()
    // Replaced, and read by the next output's replacement.
    expect(screen.getAllByText("research.findings@v2")).toHaveLength(2)
    expect(screen.getByText("still holds (its rebuilt content was equal)")).toBeInTheDocument()
    const impact = screen.getByRole("button", { name: "See the impact of K-0001" })
    expect(impact).toBeDisabled()
    await userEvent.hover(impact.parentElement!)
    expect((await screen.findAllByText("The impact view is not in this version of the app yet.")).length).toBeGreaterThan(0)
    expect(screen.queryByRole("button", { name: /Approve/ })).toBeNull()
  })

  it("See the impact opens the impact view for that correction when the app has it", async () => {
    rendersKind.impact = true
    mockFetch({ "GET /api/v1/corrections/K-0001": json(correctionDetail["K-0001"]) })
    renderAt("/corrections/K-0001", <CorrectionDetailPage />, "owner", "/corrections/:id")
    await userEvent.click(await screen.findByRole("button", { name: "See the impact of K-0001" }))
    const panel = await screen.findByRole("complementary", { name: "View panel" })
    expect(within(panel).getByRole("tab", { name: /Impact · K-0001/ })).toBeInTheDocument()
  })

  it("a proposal another role decides: no actions, and who it waits for", async () => {
    const k3 = correctionsList.corrections.find((c) => c.id === "K-0003")!
    mockFetch({ "GET /api/v1/corrections/K-0003": json({ ...k3, reopened: [], replacements: [] }) })
    renderAt("/corrections/K-0003", <CorrectionDetailPage />, "member", "/corrections/:id")
    expect(await screen.findByText(/Waiting for counsel/)).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /Approve/ })).toBeNull()
  })
})
