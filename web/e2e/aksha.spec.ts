// The web app end to end against a real `aksha serve` (global-setup.ts): local mode, the
// whole patent conversation through the UI, the re-upload rebuild, then accounts and roles.
// Serial: each test builds on the server state the one before left.
import type { Locator } from "@playwright/test"
import path from "node:path"
import { changeSet, expect, mailbox, shot, test, worlds } from "./fixtures.ts"

test.describe.configure({ mode: "serial" })

const PROMPT = "Assess the four invention candidates and prepare the chosen one for counsel."
const GAP = "0.5 m from the vent edge, so its air flow stays outside the footprint."
let sessionUrl = ""

test("local mode: the app opens without signing in and says so", async ({ page }) => {
  await page.goto("/")
  await expect(page.getByText("Local mode: no accounts yet")).toBeVisible()
  await expect(page.getByRole("button", { name: "Claim this workspace" })).toBeVisible()
  await expect(page.getByRole("textbox", { name: "Message" })).toBeVisible()
  await shot(page, "01-local-banner")
})

test("the patent conversation, through the UI only, ends complete and delivers the packet", async ({ page }) => {
  await page.goto("/")
  await page.getByRole("combobox", { name: "Agent" }).click()
  await page.getByRole("option", { name: /^patent(?!_)/ }).click()
  await page.getByTestId("attach-folder-input").setInputFiles(path.join(worlds, "stillroom", "sources"))
  // The composer holds the 22 files as one line; "Show files" lists them with their versions.
  await expect(page.getByText("22 files · 22 stored")).toBeVisible()
  await page.getByRole("button", { name: "Show files" }).click()
  const chips = page.getByRole("list", { name: "Attachments" }).getByRole("listitem")
  await expect(chips).toHaveCount(22)
  await expect(chips.filter({ hasText: "notes/C1-self-calibration.md" })).toContainText("v1")
  await page.getByRole("button", { name: "Hide files" }).click()
  await expect(chips).toHaveCount(0)
  await page.getByRole("textbox", { name: "Message" }).fill(PROMPT)
  await shot(page, "02-new-chat-attachments")
  await page.getByRole("button", { name: "Send" }).click()

  await expect(page).toHaveURL(/\/s\/S-[0-9a-f]{12}/)
  sessionUrl = new URL(page.url()).pathname
  await expect(page.getByText(PROMPT).first()).toBeVisible()
  await expect(page.locator("header").getByText("R-0001")).toBeVisible()
  await shot(page, "03-run-streaming")

  // In the thread the upload is one line; Show files opens the Uploads panel, a row per file,
  // and a file opens as its raw bytes and as Aksha read it.
  const line = page.locator("[data-uploads-line]").filter({ hasText: "22 files · 22 stored" })
  await expect(line).toBeVisible()
  await expect(line).not.toContainText("📎")
  await shot(page, "03b-uploads-line")
  await line.getByRole("button", { name: "Show files" }).click()
  const uploads = page.getByRole("complementary", { name: "View panel" })
  await expect(uploads.getByRole("tab", { name: /Uploads · 22 files/ })).toBeVisible()
  await expect(uploads.locator("[data-upload-row]")).toHaveCount(22)
  await expect(uploads.getByRole("region", { name: /^publications, 10 files/ })).toBeVisible()
  const history = uploads.locator('[data-upload-row="disclosures/history.csv"]')
  await expect(history).toContainText("Table")
  await expect(history).toContainText("stored")
  await history.getByRole("button", { name: "Raw: disclosures/history.csv" }).click()
  await expect(uploads.getByRole("region", { name: "Raw of disclosures/history.csv" })).toContainText("DISC-05,2026-01-05,")
  await history.getByRole("button", { name: "Aksha view: disclosures/history.csv" }).click()
  await expect(uploads.getByRole("region", { name: "Aksha view of disclosures/history.csv" }).getByRole("table")).toBeVisible()
  await shot(page, "03c-uploads-panel")
  await page.getByRole("button", { name: "Close panel" }).click()

  // The gap question, answered in its card.
  const question = page.locator("[data-interrupt-kind=input]").filter({ hasText: "Waiting on you" })
  await expect(question).toBeVisible({ timeout: 120_000 })
  await expect(question).toContainText("vent")
  await page.getByRole("status", { name: "Waiting on you" }).getByRole("button", { name: "Jump to it" }).click()
  await expect(question).toBeInViewport()
  await shot(page, "04-question-card")
  await question.getByRole("textbox").fill(GAP)
  await question.getByRole("button", { name: "Submit" }).click()

  // The choice: C1.
  const choice = page.locator("[data-interrupt-kind=choice]").filter({ hasText: "Waiting on you" })
  await expect(choice).toBeVisible({ timeout: 120_000 })
  await expect(choice.getByRole("radio")).toHaveCount(4)
  await choice.scrollIntoViewIfNeeded()
  await shot(page, "05-choice-card")
  await choice.getByRole("radio", { name: /C1/ }).click()
  await choice.getByRole("button", { name: "Submit" }).click()

  // The approval: the exact tool, the recipient and the full signature.
  const approval = page.locator("[data-interrupt-kind=approval]").filter({ hasText: "Needs your approval" })
  await expect(approval).toBeVisible({ timeout: 120_000 })
  await expect(approval.locator("code").first()).toHaveText("send_packet")
  await expect(approval).toContainText("counsel-primary")
  await approval.scrollIntoViewIfNeeded()
  const signature = (await approval.getByLabel("Signature").innerText()).trim()
  expect(signature.length).toBeGreaterThan(40)
  await shot(page, "06-approval-card")
  // The inbox, in another tab, lists the same approval.
  const inbox = await page.context().newPage()
  await inbox.goto("/inbox")
  await expect(inbox.getByRole("row").filter({ hasText: "A-0001" })).toBeVisible()
  await shot(inbox, "06b-inbox")
  await inbox.close()
  const before = mailbox().length
  await approval.getByRole("button", { name: "Approve and send" }).click()

  await expect(page.locator("header").getByText(/complete|Done/i)).toBeVisible({ timeout: 120_000 })
  await expect.poll(() => mailbox().length, { timeout: 30_000 }).toBeGreaterThan(before)
  expect(mailbox().at(-1)?.request).toEqual({ packet: "patent.packet/C1@v1", recipient: "counsel-primary" })

  // An artifact from its chip into the right panel, its versions, then Lineage.
  const chip = page.locator("[data-opens-view]").filter({ hasText: "patent.packet" }).first()
  await chip.click()
  const panel = page.getByRole("complementary", { name: "View panel" })
  await expect(panel).toBeVisible()
  await expect(panel.getByRole("heading", { name: /patent\.packet\/C1/ })).toBeVisible()
  await expect(panel.getByText(/counsel/i).first()).toBeVisible()
  // The packet opens as a document, its counsel questions first; Raw JSON is one click away.
  await expect(panel.getByRole("button", { name: "Rendered", exact: true })).toHaveAttribute("aria-pressed", "true")
  await expect(panel.getByRole("note", { name: /^Needs counsel confirmation \(\d+\)$/ })).toBeVisible()
  await panel.getByRole("button", { name: "Pin panel" }).click()
  await expect(panel).toHaveAttribute("data-mode", "pinned")
  await shot(page, "07-artifact-panel")
  await panel.getByRole("button", { name: "Raw JSON", exact: true }).click()
  await expect(panel.getByRole("button", { name: /^sections/ })).toBeVisible()
  await expect(panel.getByRole("note", { name: /^Needs counsel confirmation/ })).toHaveCount(0)
  await shot(page, "07b-artifact-raw-json")
  await panel.getByRole("button", { name: "Rendered", exact: true }).click()
  await expect(panel.getByRole("note", { name: /^Needs counsel confirmation/ })).toBeVisible()
  await panel.getByRole("tab", { name: "Lineage" }).click()
  await expect(panel.getByText("patent.extraction/C1@v1").first()).toBeVisible()
  await shot(page, "08-lineage")

  // A wide table scrolls inside its own frame, first column sticky, and clips no cell text.
  await page.locator("[data-opens-view]").filter({ hasText: "patent.prior_art/C1" }).first().click()
  const frame = panel.locator("[data-slot=table-frame]").first()
  await expect(frame).toBeVisible()
  await expect(panel.getByText(/^Scroll sideways to see all \d+ columns/).first()).toBeVisible()
  // Typed by shape: the e2e project has no DOM library.
  type Box = { left: number; right: number }
  type Node = { scrollWidth: number; clientWidth: number; scrollLeft: number; textContent: string | null; getBoundingClientRect(): Box
    querySelector(s: string): Node | null; querySelectorAll(s: string): ArrayLike<Node>
    ownerDocument: { documentElement: { scrollWidth: number }; defaultView: { innerWidth: number; getComputedStyle(n: Node): { overflowX: string } } } }
  const fit = await frame.evaluate((raw) => {
    const el = raw as unknown as Node, win = el.ownerDocument.defaultView
    const cells = Array.from(el.querySelectorAll("[data-slot=cell]"))
    const clipped = cells.filter((c) => c.scrollWidth > c.clientWidth + 1).map((c) => c.textContent)
    const scrollable = el.scrollWidth > el.clientWidth && win.getComputedStyle(el).overflowX === "auto"
    el.scrollLeft = el.scrollWidth
    const last = el.querySelector("thead th:last-child")!.getBoundingClientRect(), box = el.getBoundingClientRect()
    const firstStays = el.querySelector("tbody td")!.getBoundingClientRect().left - box.left
    return { clipped, scrollable, lastInside: last.right <= box.right + 1, firstStays, pageFits: el.ownerDocument.documentElement.scrollWidth <= win.innerWidth }
  })
  expect(fit).toEqual({ clipped: [], scrollable: true, lastInside: true, firstStays: expect.any(Number), pageFits: true })
  expect(fit.firstStays).toBeLessThan(4)
  await shot(page, "08b-wide-table")
})

/**
 * Replays the session's own recorded stream up to the model step `step` opens, as if the run
 * were there now, and holds the stream open (heartbeats and the synchronized marker still
 * pass). `inject` goes in just before that step: recorded event shapes only.
 */
async function cutStreamAt(page: import("@playwright/test").Page, step: string, inject: Record<string, unknown>[]) {
  await page.addInitScript(({ step, inject }) => {
    // Runs in the page; typed through globalThis because the e2e project has no DOM lib.
    const w = globalThis as unknown as { fetch: typeof fetch; __cutAt?: string }
    const real = w.fetch.bind(w)
    w.fetch = async (...[input, init]: Parameters<typeof fetch>) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url
      const res = await real(input, init)
      if (!/\/sessions\/[^/]+\/events/.test(url) || !res.body) return res
      const reader = res.body.getReader()
      const dec = new TextDecoder()
      const enc = new TextEncoder()
      let buf = ""
      let cut = false
      const body = new ReadableStream<Uint8Array>({
        async pull(ctl) {
          for (;;) {
            const { value, done } = await reader.read()
            if (done) { ctl.close(); return }
            buf += dec.decode(value, { stream: true })
            let out = ""
            for (let i = buf.indexOf("\n\n"); i >= 0; i = buf.indexOf("\n\n")) {
              const block = buf.slice(0, i + 2)
              buf = buf.slice(i + 2)
              const line = block.split("\n").find((l) => l.startsWith("data: "))
              const d = line ? JSON.parse(line.slice(6)) as { kind?: string; type?: string; step?: string; seq: number; at?: string } : undefined
              if (d?.kind === "event" && cut) continue
              if (d?.kind === "event" && d.type === "step.started" && d.step === step) {
                inject.forEach((e, n) => {
                  // An injected event without its own time takes the cut's: it happened just before.
                  const ev = { at: d.at, ...e, kind: "event", seq: d.seq - 1 + (n + 1) / (inject.length + 1) }
                  out += `event: ${String(e.type)}\ndata: ${JSON.stringify(ev)}\n\n`
                })
                w.__cutAt = d.at
                cut = true
              }
              out += block
            }
            if (out) { ctl.enqueue(enc.encode(out)); return }
          }
        },
        cancel() { void reader.cancel() },
      })
      return new Response(body, { status: res.status, headers: res.headers })
    }
  }, { step, inject })
}

test("mid-run, the thread says what the run does now: the now line, readable steps, inline refusals", async ({ page }) => {
  expect(sessionUrl).not.toBe("")
  const task = "R-0001/prepare[C1]"
  // A policy-gate refusal exactly as ADR-P11 records it: no kind, no step.started before it.
  const gate = {
    type: "step.completed", run: "R-0001", instance: "prepare[C1]", step: `${task}/t04/c03`, session: null,
    at: "2026-11-27T18:11:12.300000Z",
    payload: { outcome: "refused", tool: "fetch_url", code: "not_allowed", layer: 2, message: "fetch_url is not in this agent's tool list or this run's ceiling", counted: true, detail: [] },
  }
  await cutStreamAt(page, `${task}/t05`, [gate])
  await page.goto(sessionUrl)

  const now = page.locator("[data-now-line]")
  await expect(now).toBeVisible()
  await expect(now).toContainText("Thinking")
  await expect(now).toContainText("turn 5 of this Task")
  await expect(now).toContainText("chars of context")
  const at = await page.evaluate(() => (globalThis as unknown as { __cutAt?: string }).__cutAt)
  expect(at).toBeTruthy()
  await page.clock.setFixedTime(Date.parse(at!) + 14_200)
  await expect(now).toContainText("14 s")
  await expect(page.locator("header [data-run-activity]")).toHaveText("Prepare C1 · thinking 14 s")

  // The active Task's group is open between tools; finished ones folded, with their time.
  const group = page.locator("[data-step-group='Prepare C1'][data-active]")
  await expect(group).toContainText("· running")
  await expect(group.locator("[data-plan-row]").first()).toContainText(/Planned \d+ calls?· [\d.]+k? chars of context/)
  await expect(group.locator("[data-tool=read_form]").first()).toContainText("Read formtemplates/")
  await expect(group.locator("[data-tool=read_document]").first()).toContainText("Readcontributors/records.csv")
  const refused = group.locator("[data-tool=fetch_url][data-state=refused]")
  await expect(refused).toContainText("Refused · not_allowed")
  await expect(refused.locator("[data-refusal-reason]")).toContainText("fetch_url is not in this agent's tool list or this run's ceiling")
  const scope = page.locator("[data-step-group=Scope]")
  await expect(scope).toContainText(/· done· [\d.]+ m?s/)
  await expect(scope.locator("[data-tool]")).toHaveCount(0)
  await now.scrollIntoViewIfNeeded()
  await shot(page, "09-live-now-line")
  // Finished Tasks above it read as one line each, with their time.
  await page.locator("[data-step-group=Select]").first().evaluate((el) => el.scrollIntoView({ block: "center" }))
  await shot(page, "09b-live-folded-groups")
})

test("mid-run, the Activity panel shows the milestones done and active, and the step timeline", async ({ page }) => {
  expect(sessionUrl).not.toBe("")
  const task = "R-0001/prepare[C1]"
  const gate = {
    type: "step.completed", run: "R-0001", instance: "prepare[C1]", step: `${task}/t04/c03`, session: null,
    payload: { outcome: "refused", tool: "fetch_url", code: "not_allowed", layer: 2, message: "fetch_url is not in this agent's tool list or this run's ceiling", counted: true, detail: [] },
  }
  await cutStreamAt(page, `${task}/t05`, [gate])
  await page.goto(sessionUrl)
  await expect(page.locator("[data-now-line]")).toBeVisible()
  const at = await page.evaluate(() => (globalThis as unknown as { __cutAt?: string }).__cutAt)
  await page.clock.setFixedTime(Date.parse(at!) + 14_200)

  await page.locator("header").getByRole("button", { name: "Activity", exact: true }).click()
  await expect(page).toHaveURL(/[?&]view=activity%3Arun%3AR-0001/)
  const panel = page.getByRole("complementary", { name: "View panel" })
  await expect(panel.getByRole("heading", { name: "Run activity" })).toBeVisible()
  await panel.getByRole("button", { name: "Pin panel" }).click()

  // The checklist: finished Tasks ticked, the one the run is in active, the fan-out folded to its count.
  const milestones = panel.getByRole("region", { name: "Milestones" })
  await expect(milestones).toContainText(/\d+ of \d+ Tasks done/)
  await expect(milestones.locator("[data-milestone=scope][data-state=done]")).toBeVisible()
  await expect(milestones.locator("[data-milestone=candidate][data-state=done]")).toContainText("8 of 8")
  const now = milestones.locator("[data-milestone='prepare[C1]'][data-state=active]")
  await expect(now).toHaveAttribute("aria-current", "step")
  await expect(now).toContainText("thinking")

  // The timeline: the run's Task open, its steps as bars, the refusal marked, the open step growing.
  const timeline = panel.getByRole("region", { name: "Timeline" })
  const lane = timeline.locator("[data-lane='prepare[C1]'][data-open]")
  await expect(lane).toBeVisible()
  expect(await lane.locator("[data-bar]").count()).toBeGreaterThan(5)
  await expect(lane.locator("[data-bar][data-tone=refused]")).toHaveCount(1)
  await expect(lane.locator("[data-step][data-state=refused] [data-step-reason]")).toContainText("not_allowed · fetch_url is not in this agent's tool list")
  await expect(lane.locator("[data-step][data-state=running]")).toContainText("Thinking")
  await expect(lane.locator("[data-step][data-state=running]")).toContainText("14 s")
  await shot(page, "10-activity-panel")

  // A step says what it did on its bar's tooltip, from the keyboard too (bars of a fast run overlap, so the row is the way in).
  const step = lane.locator("[data-step][data-state=refused]")
  await step.focus()
  await expect(panel.getByRole("tooltip")).toContainText("fetch_url · refused")
  await shot(page, "10b-activity-timeline")

  // The dark theme reads the same tokens.
  await step.blur()
  await panel.locator("[data-activity-view]").evaluate((el) => { el.scrollTop = 0 })
  await page.emulateMedia({ colorScheme: "dark" })
  await page.mouse.move(0, 0)
  await shot(page, "10c-activity-dark")
  await page.emulateMedia({ colorScheme: "light" })
})

test("re-uploading the change set rebuilds live in the same thread, through a review and a fresh approval", async ({ page }) => {
  expect(sessionUrl).not.toBe("")
  await page.goto(sessionUrl)
  await expect(page.locator("[data-interrupt-kind=approval]").first()).toBeVisible()
  await page.getByTestId("attach-folder-input").setInputFiles(changeSet())
  const summary = page.getByRole("status", { name: "Attachments summary" })
  await expect(summary).toHaveText(/^3 files · 2 changed \(v1 → v2\) · 1 new/)
  await summary.locator("..").getByRole("button", { name: "Show files" }).click()
  const chips = page.getByRole("list", { name: "Attachments" }).getByRole("listitem")
  await expect(chips).toHaveCount(3)
  await expect(chips.filter({ hasText: "disclosures/history.csv" })).toContainText("changed (v1 → v2)")
  await expect(chips.filter({ hasText: "publications/SYN-PUB-0011.json" })).toContainText("v1")

  // The change notice and the rebuild run, live in this thread.
  await expect(page.getByText(/Inputs changed: .*disclosures\/history\.csv/).first()).toBeVisible()
  // The re-upload in the thread: one line, and its panel says which files changed.
  const reupload = page.locator("[data-uploads-line]").filter({ hasText: "3 files · 2 changed (v1 → v2) · 1 new" })
  await expect(reupload).toBeVisible()
  await reupload.scrollIntoViewIfNeeded()
  await shot(page, "09a-uploads-reupload")
  await reupload.getByRole("button", { name: "Show files" }).click()
  const reuploads = page.getByRole("complementary", { name: "View panel" })
  await expect(reuploads.locator("[data-upload-row]")).toHaveCount(3)
  await expect(reuploads.locator('[data-upload-row="disclosures/history.csv"]')).toContainText("changed (v1 → v2)")
  await expect(reuploads.locator('[data-upload-row="publications/SYN-PUB-0011.json"]')).toContainText("new")
  await page.getByRole("button", { name: "Close panel" }).click()
  await expect(page.getByText(/Rebuilding after an input change/).first()).toBeVisible({ timeout: 120_000 })
  await shot(page, "09-reupload-rebuild")

  // The rebuild asks for a review of each rebuilt version a person must confirm: the
  // re-saved selection (the person's choice) and the packet's diff. Accept each one as it
  // comes, until the fresh approval appears.
  const waiting = page.locator("[data-interrupt-kind=review]").filter({ hasText: "Waiting on you" })
  const approval = page.locator("[data-interrupt-kind=approval]").filter({ hasText: "Needs your approval" })
  await expect(waiting.first()).toBeVisible({ timeout: 180_000 })
  await waiting.first().scrollIntoViewIfNeeded()
  await shot(page, "10-review-card")
  const reviewed: string[] = []
  for (let i = 0; i < 4 && !(await approval.isVisible()); i++) {
    const card = waiting.first()
    if (!(await card.isVisible())) {
      await expect(waiting.first().or(approval)).toBeVisible({ timeout: 180_000 })
      continue
    }
    reviewed.push((await card.textContent()) ?? "")
    const resolvedBefore = await page.locator("[data-interrupt-kind=review][data-interrupt-state=resolved]").count()
    await card.getByRole("button", { name: /^Accept/ }).click()
    await expect
      .poll(() => page.locator("[data-interrupt-kind=review][data-interrupt-state=resolved]").count())
      .toBeGreaterThan(resolvedBefore)
  }
  expect(reviewed.some((text) => text.includes("patent.packet/C1"))).toBe(true)

  await expect(approval).toBeVisible({ timeout: 180_000 })
  await expect(approval).toContainText("patent.packet/C1@v2")
  const before = mailbox().length
  await approval.getByRole("button", { name: "Approve and send" }).click()
  await expect.poll(() => mailbox().length, { timeout: 60_000 }).toBeGreaterThan(before)
  expect(mailbox().at(-1)?.request).toEqual({ packet: "patent.packet/C1@v2", recipient: "counsel-primary" })

  // The packet now has two versions: switch between them in the panel.
  await page.locator("[data-opens-view]").filter({ hasText: "patent.packet/C1" }).last().click()
  const panel = page.getByRole("complementary", { name: "View panel" })
  await expect(panel).toBeVisible()
  await panel.getByRole("button", { name: /^v2/ }).click()
  await page.getByRole("menuitemradio", { name: /^v1/ }).click()
  await expect(panel.getByRole("button", { name: /^v1/ })).toBeVisible()
  await shot(page, "11-versions")

  // Dark mode follows the system preference.
  await page.getByRole("button", { name: "Close panel" }).click()
  await page.emulateMedia({ colorScheme: "dark" })
  await expect(page.locator("html")).toHaveClass(/dark/)
  await shot(page, "17-chat-dark")
  await page.emulateMedia({ colorScheme: "light" })
})

test("the Inputs changed notice opens the Change impact panel: what went stale and why, and what was kept", async ({ page }) => {
  // The panel reads GET /impact (and /graph), served by the change-impact reads (PR #150).
  // Verified unskipped against that branch's server; unskip once it merges.
  // The test before re-uploaded the stillroom-v2 change set in this session; its notice carries the source.changed seq.
  expect(sessionUrl).not.toBe("")
  await page.goto(sessionUrl)
  const notice = page.getByText(/Inputs changed: .*disclosures\/history\.csv/).first()
  await expect(notice).toBeVisible()
  await notice.locator("..").getByRole("button", { name: "See the impact" }).click()
  const panel = page.getByRole("complementary", { name: "View panel" })
  await expect(panel.getByRole("tab", { name: /Change impact/ })).toBeVisible()
  await expect(page).toHaveURL(/view=impact%3Aseq-\d+/)
  await expect(panel.getByRole("list", { name: "Legend" })).toBeVisible()
  // The counts this change set gives (two moved dates and one new publication, not the
  // CLI demo's larger change set): 10 stale (4 direct, 6 downstream), all 10 rebuilt, 13 kept.
  const counts = panel.locator("dl[aria-label='Impact counts']")
  await expect(counts.locator("[data-count=stale] dd").first()).toHaveText("10")
  await expect(counts.locator("[data-count=invalidated]")).toContainText("4 direct")
  await expect(counts.locator("[data-count=downstream]")).toContainText("6 downstream")
  await expect(counts.locator("[data-count=rebuilt] dd")).toHaveText("10")
  await expect(counts.locator("[data-count=kept] dd")).toHaveText("13")

  // Stale, each with a why; the extraction's names the changed history.csv.
  const stale = panel.getByRole("region", { name: /Stale, and why/ })
  await expect(stale.locator("[data-ref^='patent.extraction/C1@']")).toBeVisible()
  await expect(stale.locator("[data-ref^='patent.extraction/C1@'] [data-why]").filter({ hasText: "disclosures/history.csv" })).toHaveCount(1)
  // The prior art went stale through the searches whose hits changed, which the graph draws as search nodes.
  await expect(stale.locator("[data-ref^='patent.prior_art/C1@'] [data-why]").first()).toContainText("Read the hits of the search")
  await expect(panel.locator("[data-node-type=query]").first()).toBeVisible()
  // Kept, each with why: the other candidates' work did not read the change.
  const kept = panel.getByRole("region", { name: /Kept, and why/ })
  await expect(kept.locator("[data-ref]").first()).toBeVisible()
  await expect(kept).toContainText(/patent\.(extraction|prior_art|comparison)\/C[234]@/)
  await expect(kept.locator("[data-why]").first()).not.toBeEmpty()
  await shot(page, "18-impact-panel")
})

test("the graph page opens inside its canvas: nothing at x=0, under the toolbar or under the panel", async ({ page }) => {
  expect(sessionUrl).not.toBe("")
  type Box = { x: number; y: number; width: number; height: number }
  const box = async (l: Locator): Promise<Box> => (await l.boundingBox())!
  /** Every node the canvas shows starts inside it: right of its left edge, below the toolbar, left of the panel. */
  const inside = async () => {
    const title = await box(page.getByRole("heading", { name: "Artifact graph", level: 1 }))
    const canvas = await box(page.locator(".aksha-graph .react-flow").first())
    const bar = await box(page.getByRole("toolbar", { name: "Graph options" }))
    const nodes = await page.locator(".aksha-graph [data-node-id]").evaluateAll((els) => els.map((e) => {
      const r = e.getBoundingClientRect()
      return { x: r.x, y: r.y, width: r.width, height: r.height }
    }))
    const panel = page.getByRole("complementary", { name: "View panel" })
    const edge = (await panel.count()) ? (await box(panel)).x : Infinity
    const left = Math.min(...nodes.map((n) => n.x)), top = Math.min(...nodes.map((n) => n.y))
    return {
      title: title.x >= 0,
      firstColumn: left >= canvas.x + 8,
      top: top >= canvas.y + 8,
      toolbarClear: bar.y + bar.height <= canvas.y + 0.5 && nodes.every((n) => n.y >= bar.y + bar.height),
      panelClear: left + 8 < edge && canvas.x + canvas.width <= edge + 0.5,
    }
  }
  const all = { title: true, firstColumn: true, top: true, toolbarClear: true, panelClear: true }
  for (const size of [{ width: 1440, height: 900 }, { width: 1280, height: 800 }]) {
    await page.setViewportSize(size)
    await page.goto(`${sessionUrl}/graph`)
    await expect(page.locator(".aksha-graph [data-node-id]").first()).toBeVisible()
    await expect.poll(inside).toEqual(all)
    // A click pins the panel beside the canvas; the graph refits into what is left.
    await page.locator(".aksha-graph button[data-node-type=artifact]").first().click()
    await expect(page.getByRole("complementary", { name: "View panel" })).toHaveAttribute("data-mode", "pinned")
    await expect.poll(inside).toEqual(all)
  }
  await shot(page, "19-graph-page-panel")
  await page.setViewportSize({ width: 1440, height: 900 })
})

// In-page scripts as strings: the e2e TypeScript has no DOM library.
/** Samples every frame for 800ms: the main area's sideways overflow, its scrollLeft after forcing 40, frames with the peek panel sliding. */
const SAMPLE_SLIDE = `(() => {
  const inset = document.querySelector("[data-slot=sidebar-inset]")
  const s = window.__slide = { over: 0, left: 0, sliding: 0, done: false }
  const end = performance.now() + 800
  const tick = () => {
    const aside = document.querySelector("aside[data-mode=peek]")
    if (aside && aside.getAnimations().some((a) => a.playState === "running")) s.sliding++
    s.over = Math.max(s.over, inset.scrollWidth - inset.clientWidth)
    inset.scrollLeft = 40
    s.left = Math.max(s.left, inset.scrollLeft)
    if (performance.now() < end) requestAnimationFrame(tick)
    else s.done = true
  }
  requestAnimationFrame(tick)
})()`
/** What in the sidebar rail draws past its right edge (unclipped, visible), by text. */
const SPILLS_FROM_RAIL = `(() => {
  const rail = document.querySelector("[data-slot=sidebar-container]")
  const edge = rail.getBoundingClientRect().right
  return [...rail.querySelectorAll("*")].filter((e) => {
    const r = e.getBoundingClientRect()
    if (!(r.width > 0 && r.height > 0 && getComputedStyle(e).visibility !== "hidden" && r.right > edge + 0.5)) return false
    for (let a = e.parentElement; a && a !== rail; a = a.parentElement) if (getComputedStyle(a).overflowX !== "visible") return false
    return true
  }).map((e) => (e.textContent || "").trim().slice(0, 30) || e.tagName)
})()`

test("the graph page never scrolls sideways while a peek panel slides in, sidebar open or collapsed", async ({ page }) => {
  // The main area hides its overflow, which a script, a focus or scrollIntoView can still
  // scroll: a panel sliding in must leave it nothing to scroll, or the page title shifts left.
  expect(sessionUrl).not.toBe("")
  await page.setViewportSize({ width: 1642, height: 908 })
  for (const collapsed of [false, true]) {
    await page.goto(`${sessionUrl}/graph`)
    await expect(page.locator(".aksha-graph [data-node-id]").first()).toBeVisible()
    if (collapsed) await page.keyboard.press("Control+b")
    await expect(page.locator("[data-slot=sidebar][data-state]")).toHaveAttribute("data-state", collapsed ? "collapsed" : "expanded")
    await page.locator(".aksha-graph button[data-node-type=artifact]").first().click()
    const panel = page.getByRole("complementary", { name: "View panel" })
    await expect(panel).toHaveAttribute("data-mode", "pinned")
    // Sample every frame through the slide-in: the overflow, and a forced scrollLeft of 40.
    await page.evaluate(SAMPLE_SLIDE)
    await panel.getByRole("button", { name: "Unpin panel" }).click()
    await page.waitForFunction("window.__slide.done")
    const s = await page.evaluate<{ over: number; left: number; sliding: number }>("window.__slide")
    expect(s.sliding, "sampled during the slide-in").toBeGreaterThan(0)
    expect(s.over, `sideways overflow, sidebar ${collapsed ? "collapsed" : "open"}`).toBe(0)
    expect(s.left, `scrollLeft after forcing 40, sidebar ${collapsed ? "collapsed" : "open"}`).toBe(0)
    const title = await page.getByRole("heading", { name: "Artifact graph", level: 1 }).boundingBox()
    const inset = await page.locator("[data-slot=sidebar-inset]").boundingBox()
    expect(title!.x).toBeGreaterThan(inset!.x)
  }
  await page.setViewportSize({ width: 1440, height: 900 })
})

test("the collapsed sidebar keeps its labels inside the icon rail", async ({ page }) => {
  await page.setViewportSize({ width: 1642, height: 908 })
  await page.goto(`${sessionUrl}/graph`)
  await expect(page.locator(".aksha-graph [data-node-id]").first()).toBeVisible()
  const container = page.locator("[data-slot=sidebar-container]")
  await expect(container.getByText("Aksha", { exact: true })).toBeVisible()
  await page.keyboard.press("Control+b")
  await expect(page.locator("[data-slot=sidebar][data-state]")).toHaveAttribute("data-state", "collapsed")
  await expect(container.getByText("Aksha", { exact: true })).toBeHidden()
  await expect(container.getByText("This machine")).toBeHidden()
  await expect(container.locator("[data-slot=kbd]")).toBeHidden()
  // Nothing in the rail draws past its right edge, over the page title or the toolbar.
  await expect.poll(() => page.evaluate<string[]>(SPILLS_FROM_RAIL)).toEqual([])
  await page.setViewportSize({ width: 1440, height: 900 })
})

test("an uploaded PDF opens in the view panel from a blob: URL, and nothing is downloaded", async ({ page }) => {
  // The server sends every document as a sandboxed attachment: the panel must fetch the
  // bytes and frame an object URL, never the document URL (which would download it).
  const downloads: string[] = []
  page.on("download", (d) => downloads.push(d.suggestedFilename()))
  await page.goto("/")
  await page.getByTestId("attach-files-input").setInputFiles(path.join(import.meta.dirname, "files", "tiny.pdf"))
  await expect(page.getByRole("status", { name: "Attachments summary" })).toHaveText(/^1 file · 1 stored/)
  await page.getByRole("button", { name: "Show files" }).click()
  const chip = page.getByRole("list", { name: "Attachments" }).getByRole("listitem").filter({ hasText: "tiny.pdf" })
  await expect(chip).toContainText("v1")
  await page.goto("/files")
  await page.getByRole("tab", { name: /Inputs/ }).click()
  await page.getByRole("row").filter({ hasText: "tiny.pdf" }).click()
  const panel = page.getByRole("complementary", { name: "View panel" })
  const frame = panel.locator('iframe[title="tiny.pdf"]')
  await expect(frame).toHaveAttribute("src", /^blob:/)
  expect(await panel.locator("iframe[src*='/documents/']").count()).toBe(0)
  await page.waitForTimeout(1500) // a framed attachment would have started its download by now
  await shot(page, "12-pdf-panel")
  expect(downloads).toEqual([])
})

test("a correction on a rendered field: proposed, approved by its owner, applied, and listed", async ({ page }) => {
  // The server lists corrections (GET /corrections) once the change-impact reads land (PR A
  // of the change-impact work); until then this flow has nothing to list or decide from.
  await page.goto("/files")
  await page.getByRole("row").filter({ hasText: "patent.extraction/C1" }).first().click()
  const panel = page.getByRole("complementary", { name: "View panel" })
  await expect(panel.getByRole("button", { name: "Rendered", exact: true })).toHaveAttribute("aria-pressed", "true")
  // The action shows on hover of its value, and takes the keyboard.
  const action = panel.locator('[data-propose-correction="/contributors/0/role"]').first()
  await action.locator("xpath=..").hover()
  await expect(action).toBeVisible()
  await action.focus()
  await page.keyboard.press("Enter")
  const dialog = page.getByRole("dialog", { name: "Propose a correction" })
  await expect(dialog.getByTestId("correction-target")).toContainText("#/contributors/0/role")
  await dialog.getByRole("textbox", { name: "New value" }).fill("firmware lead and project owner")
  await dialog.getByRole("textbox", { name: "Evidence 1" }).fill("The org chart names P-01 as the project owner since January.")
  await shot(page, "18-propose-correction")
  await dialog.getByRole("button", { name: "Send for approval" }).click()
  // Sent: the dialog now reads "Correction proposed".
  await expect(page.getByRole("dialog", { name: "Correction proposed" })).toBeVisible()
  await page.getByRole("dialog").getByRole("button", { name: "Done" }).click()

  // The owner (local mode: this user, the default role) decides it in Waiting on you.
  await page.goto("/inbox")
  const row = page.getByRole("row").filter({ hasText: "contributors" }).filter({ hasText: /K-\d{4}/ })
  await expect(row).toBeVisible()
  await shot(page, "19-correction-inbox")
  const id = (await row.getByRole("link", { name: /^K-\d{4}$/ }).innerText()).trim()
  await row.getByRole("button", { name: `Approve ${id}` }).click()
  await expect(row).toHaveCount(0)

  // Applied, and listed so.
  await page.goto("/corrections")
  await expect.poll(async () => {
    await page.reload()
    return page.locator(`[data-correction-id="${id}"]`).getAttribute("data-correction-state")
  }, { timeout: 60_000 }).toBe("applied")
  await shot(page, "20-corrections-list")
  await page.getByRole("link", { name: id, exact: true }).click()
  await expect(page.getByRole("heading", { name: `Correction ${id}` })).toBeVisible()
  await expect(page.getByText("firmware lead and project owner").first()).toBeVisible()
  await shot(page, "21-correction-detail")
})

const RESEARCH = "Who sells soil-moisture probes for smallholder farmers in India? What do farmers say about: price (price*, expensive, cost*, cheap*, paid)?"

// This fake run cites uploaded files and artifacts, not web pages; the web locator is covered by
// the panel's unit tests (ViewPanel.citations.test.tsx).
test("a research artifact's Citations tab opens each cited source: the uploaded file at the passage, an artifact at its pointer", async ({ page }) => {
  await page.goto("/")
  await page.getByRole("combobox", { name: "Agent" }).click()
  await page.getByRole("option", { name: /^research(?!_)/ }).click()
  await page.getByTestId("attach-folder-input").setInputFiles(path.join(worlds, "tilldew", "sources"))
  await expect(page.getByText(/\d+ files · \d+ stored/)).toBeVisible()
  await page.getByRole("textbox", { name: "Message" }).fill(RESEARCH)
  await page.getByRole("button", { name: "Send" }).click()
  await expect(page).toHaveURL(/\/s\/S-[0-9a-f]{12}/)
  await expect(page.locator("header").getByText(/complete|Done/i)).toBeVisible({ timeout: 120_000 })

  const panel = page.getByRole("complementary", { name: "View panel" })
  const openCitations = async (kind: string) => {
    await page.locator("[data-opens-view]").filter({ hasText: kind }).first().click()
    await expect(panel.getByRole("heading", { name: kind }).first()).toBeVisible()
    await panel.getByRole("tab", { name: /^Citations \d+$/ }).click()
  }
  await openCitations("research.needs")
  if (await panel.getByRole("button", { name: "Pin panel" }).isVisible()) await panel.getByRole("button", { name: "Pin panel" }).click()
  // An uploaded file's span: the file opens with the cited passage marked.
  const input = panel.getByRole("button", { name: /^Open citation \d+: EX-\d+ · input\// }).first()
  await expect(input).toBeVisible()
  const file = ((await input.getAttribute("aria-label")) ?? "").replace(/^.* · input\//, "")
  await input.click()
  await expect(panel.getByRole("tab", { name: file })).toHaveAttribute("aria-selected", "true")
  await expect(panel.getByRole("region", { name: /^Cited passage EX-\d+$/ })).toBeVisible()
  await expect(panel.locator("[data-cited-passage], tr[data-cited-row]").first()).toBeVisible()
  await shot(page, "22-citation-opens-input")

  // An artifact cite: that version opens in Raw JSON at the pointer it cites.
  await openCitations("research.findings")
  await shot(page, "23-citations-tab")
  const cited = panel.getByRole("button", { name: /^Open citation \d+: research\.competitors@v\d+$/ }).first()
  await expect(cited).toBeVisible()
  await cited.click()
  await expect(panel.getByRole("tab", { name: /^research\.competitors \// })).toHaveAttribute("aria-selected", "true")
  await expect(panel.getByRole("button", { name: "Raw JSON", exact: true })).toHaveAttribute("aria-pressed", "true")
  await expect(panel.locator("[data-focus]").first()).toBeVisible()
  await shot(page, "24-citation-opens-artifact-at-pointer")
})

const OWNER = { name: "Olive Owner", email: "owner@example.test", password: "e2e-only-Pass-2026!", org: "Example Lab" }
const VIEWER = { name: "Vic Viewer", email: "viewer@example.test", password: "e2e-only-View-2026!" }

test("claim the workspace, invite a viewer, and the viewer is read only", async ({ page, browser, baseURL }) => {
  await page.goto("/")
  await page.getByRole("button", { name: "Claim this workspace" }).click()
  const claim = page.getByRole("form", { name: "Claim workspace" })
  await claim.getByLabel("Name", { exact: true }).fill(OWNER.name)
  await claim.getByLabel("Email").fill(OWNER.email)
  await claim.getByRole("textbox", { name: "Password" }).fill(OWNER.password)
  await claim.getByLabel("Organisation name").fill(OWNER.org)
  await claim.getByRole("button", { name: "Claim workspace" }).click()
  await expect(page.getByText("Local mode: no accounts yet")).toHaveCount(0)
  await expect(page.getByText(OWNER.org).first()).toBeVisible()

  // Everything done in local mode is kept: the session is still listed.
  await page.goto("/sessions")
  await expect(page.getByText(/Assess the four invention candidates/).first()).toBeVisible()
  await shot(page, "12-sessions")

  await page.goto("/settings/invites")
  const form = page.getByRole("form", { name: "Invite people" })
  await form.getByLabel("Add emails").fill(VIEWER.email)
  await form.getByLabel("Add emails").press("Enter")
  await form.getByRole("combobox", { name: "Role for new invites" }).click()
  await page.getByRole("option", { name: "Viewer" }).click()
  await form.getByRole("button", { name: /^Create invite/ }).click()
  const link = await form.getByRole("textbox", { name: `invite link for ${VIEWER.email}` }).inputValue()
  expect(link).toContain("/invite/")
  await shot(page, "14-invites")

  // The viewer accepts in a second browser context (their own cookie). Signed out, the
  // app now asks for sign in: local mode ended with the claim.
  const ctx = await browser.newContext({ baseURL, viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1.5 })
  const viewer = await ctx.newPage()
  await viewer.goto("/")
  await expect(viewer).toHaveURL(/\/sign-in/)
  await expect(viewer.getByRole("form", { name: "Sign in" })).toBeVisible()
  await shot(viewer, "13-sign-in")
  await viewer.goto(link)
  const accept = viewer.getByRole("form", { name: "Accept invite" })
  await accept.getByLabel("Name", { exact: true }).fill(VIEWER.name)
  await accept.getByRole("textbox", { name: "Password" }).fill(VIEWER.password)
  await accept.getByRole("button", { name: /^Join/ }).click()
  await expect(viewer.getByText(/read-only access \(Viewer\)/)).toBeVisible()
  await expect(viewer.getByRole("textbox", { name: "Message" })).toHaveCount(0)
  await expect(viewer.getByRole("link", { name: /New chat/ })).toHaveCount(0)
  await shot(viewer, "15-viewer-read-only")
  // A command the UI hides is refused by the server too.
  const refused = await viewer.evaluate(async () => {
    const me = await (await fetch("/api/v1/auth/me")).json() as { csrf: string }
    const res = await fetch("/api/v1/sessions/S-000000000000/messages", {
      method: "POST", headers: { "Content-Type": "application/json", "X-CSRF-Token": me.csrf },
      body: JSON.stringify({ text: "hello", command_id: "c-viewer-try" }),
    })
    return { status: res.status, body: await res.json() as { error?: { code?: string } } }
  })
  expect(refused.status).toBe(403)
  expect(refused.body.error?.code).toBe("forbidden_role")
  await ctx.close()

  // The owner sees the viewer as a member with the Viewer role.
  await page.goto("/settings/members")
  await expect(page.getByRole("row").filter({ hasText: VIEWER.email })).toContainText("Viewer")
  await shot(page, "16-members")
})
