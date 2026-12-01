"""The notes-triage agent's definition: milestones instead of a Task tree (ADR-P32 D15).

The example agent for the agent controller. Synthetic. The model chooses each step; the
runtime keeps every guarantee: the policy gate on every call, cites verified on every save,
the priority held to the code the person's cited answer names, the milestones checked in code
when the model calls ``finish``, and the send to counsel run once, through the outbox,
only after a person approved that exact send.

Milestones, as the stop gate checks them:

1. ``triage``: one entry per candidate, its title cited to the note (``checks.triage_listed``).
2. ``priority``: the person names the candidate that matters most (the one person point,
   an ``input`` question); the model saves it cited to that answer as a statement, and
   the check fails unless that answer names exactly the saved code
   (``checks.priority_from_person``).
3. ``counsel_note``: the note for counsel on that candidate, every point cited to the note
   it comes from (``checks.note_on_priority``); the budget keeps a reserve for it.
4. ``handoff``: the model's record of the send, naming the current counsel note; the
   check fails unless the outbox delivered that version (``checks.handoff_sent``).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from aksha.runtime.api import (
    Agent,
    ApprovalRule,
    ArtifactKind,
    Budget,
    CitePolicy,
    DeclaredInterrupt,
    EffectSpec,
    Err,
    InputReading,
    Milestone,
    ToolContext,
    ToolDecl,
    ToolOutcome,
    ToolSpec,
    ToolUse,
    VersionedSourceSpec,
    input_tools,
)

from . import checks

NAME = "notes_triage"
SOURCE = "inputs"
COLLECTION = "input"
SAVE = "save_artifact"

CITED = {"type": "object", "required": ["value", "cite"]}
"""A value with the cite that grounds it (``{"value": ..., "cite": {...}}``)."""

TRIAGE = {
    "type": "object",
    "required": ["candidates"],
    "properties": {
        "candidates": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "required": ["code", "title"],
                "properties": {"code": {"type": "string", "minLength": 1}, "title": CITED},
            },
        }
    },
}
PRIORITY = {"type": "object", "required": ["candidate"], "properties": {"candidate": CITED}}
COUNSEL_NOTE = {
    "type": "object",
    "required": ["candidate", "title", "points", "priority"],
    "properties": {
        "candidate": {"type": "string", "minLength": 1},
        "title": {"type": "string"},
        "points": {"type": "array", "minItems": 1, "items": CITED},
        "priority": CITED,
    },
}
HANDOFF = {
    "type": "object",
    "required": ["note", "recipient", "status"],
    "properties": {
        "note": {"type": "string"},
        "recipient": {"type": "string"},
        "status": {"enum": ["sent", "held"]},
        "message_id": {"type": "string"},
    },
}

KINDS = (
    ArtifactKind("triage", TRIAGE, cites=(CitePolicy("/candidates/*/title"),)),
    ArtifactKind(
        "priority", PRIORITY, cites=(CitePolicy("/candidate", forms=frozenset({"statement"})),)
    ),
    ArtifactKind(
        "counsel_note",
        COUNSEL_NOTE,
        cites=(
            CitePolicy("/points/*"),
            CitePolicy("/priority", forms=frozenset({"statement"})),
        ),
    ),
    ArtifactKind("handoff", HANDOFF),
)

READING = InputReading(SOURCE, COLLECTION)
"""The harness's shared input tools over the person's uploads, no document kinds."""

RECIPIENT = {"type": "string", "pattern": "^[A-Za-z0-9][A-Za-z0-9._@+-]{0,127}$"}
STRING = {"type": "string", "minLength": 1}


def send_counsel_note(ctx: ToolContext, args: Mapping[str, Any]) -> ToolOutcome:
    """Never called directly: the outbox sends through the counsel mail system."""
    return ToolOutcome(Err("outbox_only", "the send runs through the outbox"))


def _facts(view: Any, args: Mapping[str, object]) -> Mapping[str, str]:
    """What the reviewer sees and signs: the recipient, the note version and its candidate.

    The candidate is read from the view the controller builds for approvals, so the
    request, an edit, a handoff and the delivery re-check must all build the same view.
    """
    note = view.latest("counsel_note")
    candidate = "" if note is None else str(note.content.get("candidate", ""))
    return {"recipient": str(args["recipient"]), "note": str(args["note"]),
            "candidate": candidate}  # fmt: skip


def _targets(args: Mapping[str, object]) -> tuple[str, ...]:
    return (str(args["note"]),)


SEND = ToolDecl(
    ToolSpec(
        "send_counsel_note",
        NAME,
        "external",
        "Send one counsel note version to the recipient the person names. Needs a person's "
        "approval of this exact action, recipient included.",
        {
            "type": "object",
            "properties": {"note": STRING, "recipient": RECIPIENT},
            "required": ["note", "recipient"],
            "additionalProperties": False,
        },
        external=EffectSpec("counsel_mail", ("/note", "/recipient"), "reconcile"),
        approval=ApprovalRule(facts=_facts, targets=_targets),
    ),
    send_counsel_note,
)
"""The agent's one external effect: the counsel note, sent once after approval."""

AGENT = Agent(
    name=NAME,
    controller="agent",
    purpose=(
        "Triage a venture's invention notes for counsel: list each candidate with a cited "
        "title, ask the person which matters most, save a cited counsel note on it and send "
        "it to counsel only after a person approves."
    ),
    instructions="prompts/instructions.md",
    reads=(f"record:{COLLECTION}",),
    artifacts=KINDS,
    tools=(*input_tools(NAME, READING), SEND, ToolUse(SAVE)),
    milestones=(
        Milestone("triage", writes=("triage",), check=checks.triage_listed),
        Milestone(
            "priority",
            writes=("priority",),
            check=checks.priority_from_person,
            after=("triage",),
            asks=DeclaredInterrupt("input", "priority candidate"),
        ),
        Milestone(
            "counsel_note",
            writes=("counsel_note",),
            check=checks.note_on_priority,
            after=("priority",),
            finalizer=True,
        ),
        Milestone(
            "handoff", writes=("handoff",), check=checks.handoff_sent, after=("counsel_note",)
        ),
    ),
    budget=Budget(model_turns=16, tool_calls=40),
    sources=(VersionedSourceSpec(SOURCE, collections=(COLLECTION,)),),
)
