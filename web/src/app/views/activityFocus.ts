// Which Task the run activity panel should show: a step group's Activity button asks for its
// Task. The panel tab is keyed by run alone (so `?view=` stays one link per run), so the ask
// travels beside it: the panel takes a pending ask when it mounts and listens while open.

type Ask = { run: string; task: string }
let pending: Ask | undefined
const target = new EventTarget()

export function focusActivity(run: string, task: string) {
  pending = { run, task }
  target.dispatchEvent(new Event("focus"))
}

/** The pending ask for `run`, if any (read during render: it does not consume it). */
export function peekFocus(run: string): string | undefined {
  return pending?.run === run ? pending.task : undefined
}

/** The ask was taken: a later mount of the panel does not jump to it again. */
export function clearFocus(run: string) {
  if (pending?.run === run) pending = undefined
}

export function onFocusAsk(fn: () => void): () => void {
  target.addEventListener("focus", fn)
  return () => target.removeEventListener("focus", fn)
}
