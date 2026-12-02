"""The agent-style toy with a subagent: ``toy_agent`` plus ``look`` and ``SUBAGENTS``.

Synthetic. ``main`` works as in ``toy_agent``. ``liner`` is the one subagent: it may read
a note with ``look`` and save that note's ``line``, which the ``lines`` milestone owns, and
its finish runs the ``lines`` check. It is never offered ``publish`` (an approved external
effect), ``ask`` or ``spawn_subagent``, and never writes ``tone``, which only the runtime
saves from a person's answer. ``SUBAGENTS`` is plain data, so no API name is added.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from aksha.runtime.api import (
    Agent,
    AnswerSave,
    ApprovalRule,
    ArtifactKind,
    Budget,
    DeclaredInterrupt,
    EffectSpec,
    InputRef,
    Milestone,
    Ok,
    ToolContext,
    ToolDecl,
    ToolOutcome,
    ToolSpec,
    ToolUse,
    source_keys,
)

from . import checks

LINE = {
    "type": "object",
    "properties": {"line": {"type": "string", "minLength": 1}},
    "required": ["line"],
}
SUMMARY = {
    "type": "object",
    "properties": {"text": {"type": "string"}},
    "required": ["text"],
}
TONE = {
    "type": "object",
    "properties": {"tone": {"type": "array", "items": {"type": "string"}}},
    "required": ["tone"],
}
POST = {
    "type": "object",
    "properties": {"text": {"type": "string", "minLength": 1}},
    "required": ["text"],
    "additionalProperties": False,
}
NOTE = {
    "type": "object",
    "properties": {"id": {"type": "string", "minLength": 1}},
    "required": ["id"],
    "additionalProperties": False,
}


def _tones(view: Any) -> Sequence[tuple[str, str]]:
    """The tones a person may choose: built by code, never listed by the model."""
    return (("plain", "Plain"), ("warm", "Warm"))


def _tone_content(view: Any, chosen: tuple[str, ...]) -> Mapping[str, Any]:
    return {"tone": list(chosen)}


def _facts(view: Any, args: Mapping[str, object]) -> Mapping[str, str]:
    """What the reviewer sees: the text to publish."""
    return {"text": str(args["text"])}


def _never(ctx: ToolContext, args: Mapping[str, Any]) -> ToolOutcome:
    """An external tool's effect runs through the outbox, never through this body."""
    return ToolOutcome(Ok({"posted": False}))


def _look(ctx: ToolContext, args: Mapping[str, Any]) -> ToolOutcome:
    """Read one synthetic note: its text, and the read as lineage."""
    rid = str(args["id"])
    return ToolOutcome(
        Ok({"text": f"note {rid}"}, reads=(InputRef("record", f"notes/{rid}", "v1"),))
    )


PUBLISH = ToolSpec(
    "publish",
    "toy_children",
    "external",
    "Publish the summary to the board.",
    POST,
    external=EffectSpec("toy.board", ("/text",), "reconcile"),
    approval=ApprovalRule(facts=_facts),
)
LOOK = ToolSpec("look", "toy_children", "read", "Read one note.", NOTE)

AGENT = Agent(
    name="toy_children",
    controller="agent",
    purpose="Summarise a few short notes, one line each, then one overall line.",
    instructions="prompts/instructions.md",
    reads=("record:notes",),
    artifacts=(
        ArtifactKind("line", LINE, keyed=True),
        ArtifactKind("summary", SUMMARY),
        ArtifactKind("tone", TONE),
    ),
    tools=(ToolDecl(PUBLISH, _never), ToolDecl(LOOK, _look), ToolUse("save_artifact")),
    milestones=(
        Milestone(
            "lines", writes=("line",), check=checks.line_saved, for_each=source_keys("notes")
        ),
        Milestone(
            "summary",
            writes=("summary",),
            check=checks.every_line_in_summary,
            after=("lines",),
            finalizer=True,
        ),
        Milestone(
            "tone",
            writes=("tone",),
            check=checks.tone_chosen,
            asks=DeclaredInterrupt(
                "choice", "tone", options=_tones, saves=AnswerSave("tone", "tone", _tone_content)
            ),
        ),
    ),
    completion=(checks.summary_saved,),
    budget=Budget(model_turns=10, tool_calls=20),
)

SUBAGENTS = (
    {
        "name": "liner",
        "brief": "prompts/liner.md",
        "tools": ("look", "save_artifact"),
        "writes": ("line",),
        "gate": "lines",
    },
)
