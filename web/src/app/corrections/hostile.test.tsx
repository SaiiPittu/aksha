import { render, screen } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { createMemoryRouter, Outlet, RouterProvider } from "react-router"
import { describe, expect, it } from "vitest"
import { TooltipProvider } from "@/components/ui/tooltip"
import { ViewerProvider } from "@/features/auth/principal"
import { correctionsList } from "@/test/fixtures/corrections"
import { json, mockFetch } from "@/test/utils"
import { CorrectionDetailPage, CorrectionsPage } from "./CorrectionsPages"
import { InboxPage } from "@/app/pages/Pages"

const H = `<img src=x onerror="window.__pwned=1"><script>window.__pwned=1</script>`
const base = correctionsList.corrections.find((c) => c.id === "K-0002")!
const evil = { ...base, id: "K-0002", state: "proposed", owner_role: "person", old_value: H, new_value: H, evidence: [H], cites: [H], reason: H, note: H,
  target: { ...base.target, kind: "artifact", id: H, pointer: "/" + H, source: H } }
function at(path: string, pattern: string, el: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const r = createMemoryRouter([{ element: <ViewerProvider value={{ userId: "u", name: "A", email: "a@example.test", initials: "A", role: "owner", org: "O", mode: "account" }}><Outlet /></ViewerProvider>, children: [{ path: pattern, element: el }] }], { initialEntries: [path] })
  return render(<QueryClientProvider client={qc}><TooltipProvider><RouterProvider router={r} /></TooltipProvider></QueryClientProvider>)
}
describe("hostile correction strings render as text", () => {
  it("detail", async () => {
    mockFetch({ "GET /api/v1/corrections/K-0002": json({ ...evil, reopened: [], replacements: [] }) })
    const { container } = at("/corrections/K-0002", "/corrections/:id", <CorrectionDetailPage />)
    await screen.findAllByText(/onerror/)
    expect(container.querySelector("img,script")).toBeNull()
    expect((window as unknown as { __pwned?: number }).__pwned).toBeUndefined()
  })
  it("list and inbox", async () => {
    mockFetch({ "GET /api/v1/corrections": json({ corrections: [evil] }), "GET /api/v1/sessions": json({ sessions: [] }) })
    const a = at("/corrections", "/corrections", <CorrectionsPage />)
    await screen.findAllByText(/onerror/)
    expect(a.container.querySelector("img,script")).toBeNull()
    a.unmount()
    const b = at("/inbox", "/inbox", <InboxPage />)
    await screen.findAllByText(/onerror/)
    expect(b.container.querySelector("img,script")).toBeNull()
  })
})
