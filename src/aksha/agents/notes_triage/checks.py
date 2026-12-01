"""Pure milestone checks for the notes-triage agent; each reads the log it is given.

A milestone checks a saved output, never a step (ADR-P32 D15). The cites inside each
output are verified by the runtime when it is saved (ADR-P13): a statement cite proves
only that the person was asked and answered. Two checks also read the facts those saves
claim from the log, so the model cannot write past them:

- ``priority`` holds the one triaged candidate code the cited answer names, and that
  answer is to this run's ``priority candidate`` question;
- ``handoff`` names the counsel note version the outbox delivered: an ``outbox.completed``
  for a ``send_counsel_note`` entry of this run whose request names that version.

Synthetic.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from typing import Any

from aksha.runtime.api import CheckResult

ASKED = "priority candidate"
"""The label of the one person point, the question the priority is cited to."""
SEND = "send_counsel_note"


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


def _events(view: Any, kind: str) -> Iterator[Any]:
    return (e for e in view.log.events if e.type == kind)


def _statement(view: Any, span_id: str) -> Mapping[str, Any] | None:
    """The statement span ``span_id`` as it was minted, or None."""
    for e in _events(view, "excerpts.minted"):
        for span in e.payload.get("spans") or ():
            if span.get("span_id") == span_id and span.get("source") == "statement":
                return dict(span)
    return None


def _asked_by_label(view: Any, interrupt: str) -> bool:
    """Whether ``interrupt`` is this run's ``priority candidate`` question."""
    return any(
        e.payload.get("interrupt") == interrupt
        and e.payload.get("label") == ASKED
        and e.run == view.instance.run
        for e in _events(view, "interrupt.raised")
    )


def _named(text: str, code: str) -> bool:
    """Whether ``code`` appears in ``text`` as a whole word, ignoring case."""
    words = {w.upper() for w in re.findall(r"[A-Za-z0-9-]+", text)}
    return code.upper() in words


def _delivered(view: Any) -> set[str]:
    """The counsel note refs this run's outbox delivered through ``send_counsel_note``."""
    done = {e.payload.get("key") for e in _events(view, "outbox.completed")}
    return {
        str((e.payload.get("request") or {}).get("note", ""))
        for e in _events(view, "outbox.enqueued")
        if e.payload.get("tool") == SEND and e.payload.get("key") in done
        and e.run == view.instance.run
    }  # fmt: skip


def priority_from_person(view: Any) -> CheckResult:
    """The priority is the candidate the person named, cited to their answer to it."""
    found = view.latest("priority")
    if found is None:
        return CheckResult(False, "ask the person which candidate matters most, then save it")
    node = found.content.get("candidate")
    cite = node.get("cite") if isinstance(node, Mapping) else None
    if not isinstance(cite, Mapping) or "statement" not in cite:
        return CheckResult(False, "cite the priority to the person's answer as a statement")
    code = _value(node)
    if code not in _codes(view):
        return CheckResult(False, f"the priority {code!r} is not a triaged candidate")
    span = _statement(view, str(cite["statement"]))
    if span is None or not _asked_by_label(view, str(span.get("record_id", ""))):
        return CheckResult(False, f"cite the person's answer to the {ASKED} question")
    named = [c for c in _codes(view) if _named(str(span.get("text", "")), c)]
    if named != [code]:
        return CheckResult(False, f"the person's answer names {named!r}, not only {code!r}")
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
    """The handoff names the current counsel note, and the outbox delivered that version."""
    handoff, note = view.latest("handoff"), view.latest("counsel_note")
    if handoff is None:
        return CheckResult(False, "send the counsel note, then save the handoff")
    if note is None or str(handoff.content.get("note", "")) != str(note.ref):
        return CheckResult(False, "the handoff must name the current counsel note")
    if handoff.content.get("status") != "sent" or str(note.ref) not in _delivered(view):
        return CheckResult(False, "the counsel note is not sent yet")
    return CheckResult(True)
