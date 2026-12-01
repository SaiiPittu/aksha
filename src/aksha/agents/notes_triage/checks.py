"""Pure milestone checks for the notes-triage agent; each reads saved outputs only.

A milestone checks a saved output, never a step (ADR-P32 D15). The cites inside each
output are verified by the runtime when it is saved (ADR-P13), so a check only reads what
is there. Synthetic.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from aksha.runtime.api import CheckResult


def _codes(view: Any) -> tuple[str, ...]:
    triage = view.latest("triage")
    if triage is None:
        return ()
    return tuple(str(c.get("code", "")) for c in triage.content.get("candidates") or ())


def _value(node: Any) -> str:
    return str(node.get("value", "")) if isinstance(node, Mapping) else ""


def triage_listed(view: Any) -> CheckResult:
    """Every candidate the notes name is listed once, each with a cited title."""
    codes = _codes(view)
    if not codes:
        return CheckResult(False, "save the triage: one entry per candidate, its title cited")
    if len(set(codes)) != len(codes) or not all(codes):
        return CheckResult(False, "list each candidate once, by its code")
    return CheckResult(True, count=len(codes))


def priority_from_person(view: Any) -> CheckResult:
    """The priority is the candidate the person named, cited to their answer."""
    found = view.latest("priority")
    if found is None:
        return CheckResult(False, "ask the person which candidate matters most, then save it")
    node = found.content.get("candidate")
    cite = node.get("cite") if isinstance(node, Mapping) else None
    if not isinstance(cite, Mapping) or "statement" not in cite:
        return CheckResult(False, "cite the priority to the person's answer as a statement")
    if _value(node) not in _codes(view):
        return CheckResult(False, f"the priority {_value(node)!r} is not a triaged candidate")
    return CheckResult(True)


def note_on_priority(view: Any) -> CheckResult:
    """The counsel note is on the person's priority and has at least one cited point."""
    note, priority = view.latest("counsel_note"), view.latest("priority")
    if note is None:
        return CheckResult(False, "save the counsel note on the person's priority")
    chosen = "" if priority is None else _value(priority.content.get("candidate"))
    if str(note.content.get("candidate", "")) != chosen:
        return CheckResult(False, f"the counsel note must be on the priority {chosen!r}")
    if not note.content.get("points"):
        return CheckResult(False, "give counsel at least one cited point")
    return CheckResult(True)


def handoff_sent(view: Any) -> CheckResult:
    """The handoff records that the current counsel note was sent."""
    handoff, note = view.latest("handoff"), view.latest("counsel_note")
    if handoff is None:
        return CheckResult(False, "send the counsel note, then save the handoff")
    if note is None or str(handoff.content.get("note", "")) != str(note.ref):
        return CheckResult(False, "the handoff must name the current counsel note")
    if handoff.content.get("status") != "sent":
        return CheckResult(False, "the counsel note is not sent yet")
    return CheckResult(True)
