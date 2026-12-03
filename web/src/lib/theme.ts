// The viewer's theme: Light, Dark or System (follow the operating system). theme.css holds both
// palettes; this module only decides whether <html> carries the `dark` class.
// index.html applies the saved choice before first paint with the same rules, so there is no flash.
import { useSyncExternalStore } from "react"

export type ThemeChoice = "light" | "dark" | "system"

export const THEME_STORAGE_KEY = "aksha.theme"
const CHOICES: readonly ThemeChoice[] = ["light", "dark", "system"]

function isChoice(v: unknown): v is ThemeChoice {
  return typeof v === "string" && (CHOICES as readonly string[]).includes(v)
}

/** The saved choice, or "system" when nothing (or something unreadable) is saved. */
export function readThemeChoice(): ThemeChoice {
  try {
    const v = window.localStorage.getItem(THEME_STORAGE_KEY)
    return isChoice(v) ? v : "system"
  } catch {
    return "system" // storage blocked (private mode, sandbox): fall back quietly
  }
}

function systemPrefersDark(): boolean {
  return window.matchMedia?.("(prefers-color-scheme: dark)").matches ?? false
}

/** Whether a choice renders dark, given what the system prefers. */
export function isDark(choice: ThemeChoice, prefersDark: boolean): boolean {
  return choice === "dark" || (choice === "system" && prefersDark)
}

function applyTheme(choice: ThemeChoice): void {
  const root = document.documentElement
  const dark = isDark(choice, systemPrefersDark())
  root.classList.toggle("dark", dark)
  root.style.colorScheme = dark ? "dark" : "light" // native controls and scrollbars follow too
}

const listeners = new Set<() => void>()
let current: ThemeChoice = "system"

/** Save and apply a choice; every subscriber (each toggle on screen) re-renders. */
export function setThemeChoice(choice: ThemeChoice): void {
  current = choice
  try {
    window.localStorage.setItem(THEME_STORAGE_KEY, choice)
  } catch {
    // not remembered across visits, but still applied now
  }
  applyTheme(choice)
  listeners.forEach((fn) => fn())
}

/** Read the saved choice, apply it, and keep "system" in step with the OS. Call once at start. */
export function initTheme(): void {
  current = readThemeChoice()
  applyTheme(current)
  window.matchMedia?.("(prefers-color-scheme: dark)").addEventListener?.("change", () => {
    if (current === "system") applyTheme("system")
  })
}

function subscribe(fn: () => void): () => void {
  listeners.add(fn)
  return () => listeners.delete(fn)
}

/** The current choice and a setter, for the toggle. */
export function useThemeChoice(): [ThemeChoice, (c: ThemeChoice) => void] {
  const choice = useSyncExternalStore(subscribe, () => current, () => "system" as const)
  return [choice, setThemeChoice]
}
