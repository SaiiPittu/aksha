"""The agent-style conformance agent's definition: milestones instead of a Task tree.

Synthetic. The model chooses each step; the runtime checks the milestones on ``finish``,
saves the person's choice of tone itself, and runs ``publish`` only once a person approved
that exact text.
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


def _tones(view: Any) -> Sequence[tuple[str, str]]:
    """The tones a person may choose: built by code, never listed by the model."""
    return (("plain", "Plain"), ("warm", "Warm"))


def _tone_content(view: Any, chosen: tuple[str, ...]) -> Mapping[str, Any]:
    return {"tone": list(chosen)}


def _facts(view: Any, args: Mapping[str, object]) -> Mapping[str, str]:
    """What the reviewer sees: the text, and the summary saved when the approval was asked.

    It reads the view the controller builds for approvals, so a wrong view fails here.
    """
    summary = view.latest("summary")
    saved = "" if summary is None else str(summary.content.get("text", ""))
    return {"text": str(args["text"]), "summary": saved}


def _never(ctx: ToolContext, args: Mapping[str, Any]) -> ToolOutcome:
    """An external tool's effect runs through the outbox, never through this body."""
    return ToolOutcome(Ok({"posted": False}))


PUBLISH = ToolSpec(
    "publish",
    "toy_agent",
    "external",
    "Publish the summary to the board.",
    POST,
    external=EffectSpec("toy.board", ("/text",), "reconcile"),
    approval=ApprovalRule(facts=_facts),
)

AGENT = Agent(
    name="toy_agent",
    controller="agent",
    purpose="Summarise a few short notes, one line each, then one overall line.",
    instructions="prompts/instructions.md",
    reads=("record:notes",),
    artifacts=(
        ArtifactKind("line", LINE, keyed=True),
        ArtifactKind("summary", SUMMARY),
        ArtifactKind("tone", TONE),
    ),
    tools=(ToolDecl(PUBLISH, _never), ToolUse("save_artifact")),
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
