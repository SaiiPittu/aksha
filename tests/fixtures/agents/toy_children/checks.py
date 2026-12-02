"""Pure milestone checks for the agent-style conformance agent; each reads saved outputs.

A milestone checks a saved output, never a step (ADR-P32 D15). Synthetic.
"""

from __future__ import annotations

from typing import Any

from aksha.runtime.api import CheckResult


def line_saved(view: Any) -> CheckResult:
    """A line was saved for this key."""
    found = view.own("line")
    ok = found is not None and bool(str(found.content.get("line", "")).strip())
    return CheckResult(ok=ok, message=f"save one line for note {view.key}")


def every_line_in_summary(view: Any) -> CheckResult:
    """The summary covers every saved line."""
    summary = view.latest("summary")
    if summary is None:
        return CheckResult(ok=False, message="save the summary")
    text = str(summary.content.get("text", ""))
    missing = tuple(
        sorted(
            str(key)
            for key, line in view.all_latest("line").items()
            if str(line.content.get("line", "")) not in text
        )
    )
    message = f"the summary leaves out the lines of {list(missing)}" if missing else ""
    return CheckResult(ok=not missing, message=message, count=len(missing), keys=missing)


def tone_chosen(view: Any) -> CheckResult:
    """The person chose a tone, and the runtime saved it."""
    found = view.latest("tone")
    ok = found is not None and found.origin == "choice"
    return CheckResult(ok=ok, message="ask the person to choose a tone")


def summary_saved(view: Any) -> CheckResult:
    """The summary was saved."""
    return CheckResult(ok=view.latest("summary") is not None, message="save the summary")
