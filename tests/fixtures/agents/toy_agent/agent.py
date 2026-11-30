"""The agent-style conformance agent's definition: milestones instead of a Task tree."""

from __future__ import annotations

from aksha.runtime.api import Agent, ArtifactKind, Budget, Milestone, ToolUse, source_keys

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

AGENT = Agent(
    name="toy_agent",
    controller="agent",
    purpose="Summarise a few short notes, one line each, then one overall line.",
    instructions="prompts/instructions.md",
    reads=("record:notes",),
    artifacts=(ArtifactKind("line", LINE, keyed=True), ArtifactKind("summary", SUMMARY)),
    tools=(ToolUse("save_artifact"),),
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
    ),
    completion=(checks.summary_saved,),
    budget=Budget(model_turns=10, tool_calls=20),
)
