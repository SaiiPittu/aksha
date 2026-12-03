import { createContext } from "react"
import type { SessionState } from "./types"

/**
 * A string that changes whenever the session's runs, reviews, approvals or saved artifacts
 * move. The Change impact panel refetches /impact when it changes (the contract's live
 * progress: the client refetches on the session stream's run, review and approval events).
 */
export function sessionPulse(s: SessionState): string {
  const runs = s.runs.map((r) => `${r.id}:${r.status}:${r.label}`)
  const waits = Object.values(s.interrupts).filter((i) => i.kind === "review" || i.kind === "approval").map((i) => `${i.id}:${i.state}`)
  return [...runs, ...waits, `a${s.artifacts.length}`].join("|")
}

export const SessionPulse = createContext("")

/** The session the panel sits beside, for views folded from its stream (the run activity panel). */
export const SessionView = createContext<SessionState | null>(null)
