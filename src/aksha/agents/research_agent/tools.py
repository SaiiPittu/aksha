"""The research agent's own read tool in agent style: ``read_artifact`` (ADR-P32 stage 13).

A workflow Task is shown the artifacts it declares it reads, and the runtime records those
reads, so a later save may cite a version by ``{"artifact": ref}``. Under the agent
controller ``main`` declares no reads: what it saved earlier is not shown to it again, and
a save that cites an artifact version is refused ``span_not_seen`` unless that version was
read here. ``read_artifact`` is that read. It returns the current version of each slot of
one of the agent's kinds (or of one key) through ``ToolContext.artifacts``, which only
sees the kinds the tool declares (ADR-P09 D3), and returns each version it shows as a
recorded read (``Ok.reads``), so the save path verifies an artifact cite against it and
lineage reaches it.

It is declared here, as this agent's own tool, and not in the runtime: the design's
general artifact tools (``read_artifact``, ``search_artifacts``, ``tool_search``) are
stage 6 of ADR-P32, not built yet.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from aksha.runtime.api import Err, Ok, ToolContext, ToolDecl, ToolOutcome, ToolSpec

KINDS = ("scope", "competitors", "profile", "needs", "matrix", "findings", "tests")
"""The kinds the agent saves, by local name: the tool reads nothing else."""


def read_artifact_spec(agent: str) -> ToolSpec:
    """``read_artifact(kind, key?)``: the current version of each slot of one kind."""
    schema = {
        "type": "object",
        "properties": {
            "kind": {"enum": list(KINDS)},
            "key": {"type": "string", "minLength": 1, "maxLength": 200},
        },
        "required": ["kind"],
        "additionalProperties": False,
    }
    return ToolSpec(
        "read_artifact", agent, "read",
        "Read the current version of what you saved under one kind (every company's "
        "profile, or one by key): its ref and content. Cite a version you read by "
        '{"artifact": "<ref>", "path": "<JSON pointer>"}.',
        schema, reads_kinds=frozenset(KINDS),
    )  # fmt: skip


def read_artifact(ctx: ToolContext, args: Mapping[str, Any]) -> ToolOutcome:
    """The current versions of ``kind`` (one key when given), each a recorded read."""
    if ctx.artifacts is None:
        return ToolOutcome(Err("no_artifacts", "this tool was given no artifact reader"))
    kind = f"{ctx.agent}.{args['kind']}"
    key = args.get("key")
    found = [s for s in ctx.artifacts.latest(kind) if key is None or s.ref.key == key]
    if not found:
        where = kind if key is None else f"{kind}/{key}"
        return ToolOutcome(Err("not_saved", f"nothing is saved under {where} yet", item=where))
    versions = [{"ref": str(s.ref), "content": s.content} for s in found]
    data: dict[str, Any] = {"kind": kind, "versions": versions}
    return ToolOutcome(Ok(data, reads=tuple(s.ref.as_input() for s in found)))


def read_artifact_tool(agent: str) -> ToolDecl:
    """The tool for ``agent``."""
    return ToolDecl(read_artifact_spec(agent), read_artifact)
