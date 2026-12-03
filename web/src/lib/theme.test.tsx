import { act, render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { ThemeToggle } from "@/app/shell/ThemeToggle"
import indexHtml from "../../index.html?raw"
import { THEME_STORAGE_KEY, initTheme, isDark, readThemeChoice, setThemeChoice } from "./theme"

function mockSystem(dark: boolean) {
  vi.stubGlobal("matchMedia", (q: string) => ({
    matches: dark && q.includes("dark"), media: q,
    addEventListener: () => {}, removeEventListener: () => {},
  }))
}

beforeEach(() => {
  localStorage.clear()
  document.documentElement.className = ""
  mockSystem(false)
})
afterEach(() => vi.unstubAllGlobals())

describe("theme choice", () => {
  it("resolves each choice against the system preference", () => {
    expect(isDark("light", true)).toBe(false)
    expect(isDark("dark", false)).toBe(true)
    expect(isDark("system", true)).toBe(true)
    expect(isDark("system", false)).toBe(false)
  })

  it("defaults to System, and ignores an unknown saved value", () => {
    expect(readThemeChoice()).toBe("system")
    localStorage.setItem(THEME_STORAGE_KEY, "sepia")
    expect(readThemeChoice()).toBe("system")
  })

  it("falls back to System when storage is blocked, and still applies a choice", () => {
    const get = vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => { throw new Error("blocked") })
    const set = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("blocked") })
    expect(readThemeChoice()).toBe("system")
    setThemeChoice("dark")
    expect(document.documentElement.classList.contains("dark")).toBe(true)
    get.mockRestore(); set.mockRestore()
  })

  it("Light wins over a dark system, and the choice is remembered", () => {
    mockSystem(true)
    initTheme()
    expect(document.documentElement.classList.contains("dark")).toBe(true) // System → dark OS
    setThemeChoice("light")
    expect(document.documentElement.classList.contains("dark")).toBe(false)
    expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe("light")
    initTheme() // a reload
    expect(document.documentElement.classList.contains("dark")).toBe(false)
  })
})

describe("ThemeToggle", () => {
  it("marks the current choice pressed and switches on click", async () => {
    act(() => setThemeChoice("system"))
    render(<ThemeToggle />)
    expect(screen.getByRole("button", { name: "System theme" })).toHaveAttribute("aria-pressed", "true")
    await userEvent.click(screen.getByRole("button", { name: "Dark theme" }))
    expect(screen.getByRole("button", { name: "Dark theme" })).toHaveAttribute("aria-pressed", "true")
    expect(document.documentElement.classList.contains("dark")).toBe(true)
    await userEvent.click(screen.getByRole("button", { name: "Light theme" }))
    expect(document.documentElement.classList.contains("dark")).toBe(false)
  })
})

describe("the pre-paint script in index.html", () => {
  // It runs before React loads, so it repeats theme.ts's rule; this keeps the two in step.
  const html = indexHtml
  const body = /<script>\s*([\s\S]*?)<\/script>/.exec(html)?.[1] ?? ""

  for (const [saved, systemDark, expected] of [
    [null, true, true], [null, false, false], ["light", true, false], ["dark", false, true],
    ["system", true, true], ["sepia", false, false],
  ] as const) {
    it(`saved ${String(saved)}, system ${systemDark ? "dark" : "light"} → ${expected ? "dark" : "light"}`, () => {
      if (saved) localStorage.setItem(THEME_STORAGE_KEY, saved)
      mockSystem(systemDark)
      new Function(body)()
      expect(document.documentElement.classList.contains("dark")).toBe(expected)
      expect(document.documentElement.classList.contains("dark")).toBe(isDark(readThemeChoice(), systemDark))
    })
  }
})
