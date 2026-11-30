"""Pure milestone checks for the agent-style conformance agent; each reads saved outputs."""

from __future__ import annotations

from typing import Any

from aksha.runtime.api import CheckResult


def line_saved(view: Any) -> CheckResult:
    """A line was saved for this key."""
    return CheckResult(ok=bool(getattr(view, "saved", False)), message="save one line")


def every_line_in_summary(view: Any) -> CheckResult:
    """The summary covers every saved line."""
    missing = tuple(getattr(view, "missing", ()))
    return CheckResult(ok=not missing, message="cover every line", count=len(missing))


def summary_saved(view: Any) -> CheckResult:
    """The summary was saved."""
    return CheckResult(ok=bool(getattr(view, "summary", False)), message="save the summary")
