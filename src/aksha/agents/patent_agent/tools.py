"""The patent agent's tools in agent style (ADR-P32 stage 14).

Every tool the workflow Patent agent uses is here, declared under this agent's name: the
harness's shared input, web, plan and form tools over the same reading
(``patent.tools.READING``, ``patent.tools.FORMS``), ``commit_round`` bound to this
agent's portfolio spec, and ``send_packet``, the one external effect, with the same
approval rule and outbox key. Two read tools are this agent's own:

1. ``read_artifact(kind, key?)``: the current version of what was saved under one kind
   (one key when given). A workflow Task is shown the artifacts it declares it reads, and
   the runtime records those reads; ``main`` declares none, so it reads them here, and
   each version shown is a recorded read (``Ok.reads``): a later save may cite it, as the
   recommendation cites the research outputs it read by exact version. It reads this
   agent's kinds by local name and the research agent's outputs the recommendation reads
   (``patent.rules.RESEARCH_KINDS``) by full name.
2. ``read_board()``: the work board over the candidates, the projection the workflow
   supervisor is recited (``aksha.extensions.portfolio``): counts, the bounds
   ``commit_round`` enforces, the audit, the goal with who clears it, and one row per
   candidate. It is computed from saved artifacts only. Two columns of the workflow board
   read the Task tree (each tier's instance status and the turns spent per item); here the
   triage and deep statuses are whether the extraction and the recommendation are saved,
   and the spend columns are left out, because ``main`` has no instances below it (child
   logs are stage 9).

Both are declared here, not in the runtime: the general artifact tools are stage 6 of
ADR-P32, not built yet.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import replace
from types import MappingProxyType
from typing import Any

from aksha.agents.patent import rules
from aksha.agents.patent.portfolio import SPEC as WORKFLOW_SPEC
from aksha.agents.patent.tools import FORMS, READING, SEND
from aksha.extensions.portfolio import (
    DIRECTIVE,
    ROUND,
    PortfolioSpec,
    audit,
    commit_tool,
    deep_keys,
    directives,
    goal,
    items,
    supervised,
)
from aksha.runtime.api import (
    ArtifactSnapshot,
    Err,
    Ok,
    ToolContext,
    ToolDecl,
    ToolOutcome,
    ToolSpec,
    fetch_url_tool,
    form_tools,
    input_tools,
    todo_tool,
    web_search_tool,
)

NAME = "patent_agent"

SPEC: PortfolioSpec = replace(WORKFLOW_SPEC, agent=NAME, supervisor="main")
"""The workflow agent's portfolio spec in this agent's namespace: the same card, score,
worth, caps, audit sample and seed, so ``commit_round`` enforces the same bounds here."""

KINDS = (
    "portfolio",
    "extraction",
    "prior_art",
    "comparison",
    "recommendation",
    "table",
    "selection",
    "form",
    "packet",
    "handoff",
    DIRECTIVE,
    ROUND,
)
"""The kinds the agent saves, by local name."""
OTHERS = rules.RESEARCH_KINDS
"""Another agent's outputs the recommendation reads, by full name (business importance)."""


def _full(agent: str, kind: str) -> str:
    return kind if kind in OTHERS else f"{agent}.{kind}"


def read_artifact_spec(agent: str) -> ToolSpec:
    """``read_artifact(kind, key?)``: the current version of each slot of one kind."""
    schema = {
        "type": "object",
        "properties": {
            "kind": {"enum": [*KINDS, *OTHERS]},
            "key": {"type": "string", "minLength": 1, "maxLength": 200},
        },
        "required": ["kind"],
        "additionalProperties": False,
    }
    reads = frozenset({*(f"{agent}.{k}" for k in KINDS), *OTHERS})
    return ToolSpec(
        "read_artifact", agent, "read",
        "Read the current version of what was saved under one kind (every key's, or one by "
        "key): its ref and content. This agent's kinds go by local name; the research "
        "outputs by full name. Cite a version you read by "
        '{"artifact": "<ref>", "path": "<JSON pointer>"}.',
        schema, reads_kinds=reads,
    )  # fmt: skip


def read_artifact(ctx: ToolContext, args: Mapping[str, Any]) -> ToolOutcome:
    """The current versions of ``kind`` (one key when given), each a recorded read."""
    if ctx.artifacts is None:
        return ToolOutcome(Err("no_artifacts", "this tool was given no artifact reader"))
    kind = _full(ctx.agent, str(args["kind"]))
    key = args.get("key")
    found = [s for s in ctx.artifacts.latest(kind) if key is None or s.ref.key == key]
    if not found:
        where = kind if key is None else f"{kind}/{key}"
        return ToolOutcome(Err("not_saved", f"nothing is saved under {where} yet", item=where))
    versions = [{"ref": str(s.ref), "content": s.content} for s in found]
    data: dict[str, Any] = {"kind": kind, "versions": versions}
    return ToolOutcome(Ok(data, reads=tuple(s.ref.as_input() for s in found)))


class SavedView:
    """The saved artifacts as the portfolio kit's board functions read them.

    The kit's pure functions take a view with ``latest(kind, key)``, ``all_latest(kind)``
    and ``key``; this one answers them from a read tool's ``ToolContext.artifacts``.
    """

    def __init__(self, ctx: ToolContext, key: str | None = None) -> None:
        """Read ``ctx``'s artifacts, at ``key`` for the per-item filters."""
        self._ctx = ctx
        self.key = key

    def _slots(self, kind: str) -> tuple[ArtifactSnapshot, ...]:
        assert self._ctx.artifacts is not None
        return self._ctx.artifacts.latest(_full(self._ctx.agent, kind))

    def latest(self, kind: str, key: str | None = None) -> ArtifactSnapshot | None:
        """The current version of slot ``(kind, key)``, or None while it is empty."""
        return next((s for s in self._slots(kind) if s.ref.key == key), None)

    def all_latest(self, kind: str) -> Mapping[str | None, ArtifactSnapshot]:
        """The current version of every key of ``kind``."""
        return MappingProxyType({s.ref.key: s for s in self._slots(kind)})


def _with_state(found: Mapping[str, Mapping[str, Any]], state: str) -> list[str]:
    return sorted(k for k, d in found.items() if d.get("state") == state)


def _rate(misses: int, results: int) -> str | None:
    return f"{misses} of {results}" if results else None


def board_lines(view: Any, spec: PortfolioSpec) -> tuple[str, ...]:
    """The board as lines in the kit's recitation format (``portfolio.render``), from saves."""
    keys = items(view, spec) or ()
    found = directives(view)
    deep = deep_keys(view, spec)
    on = supervised(view, spec)
    a = audit(view, spec)
    rows: list[dict[str, Any]] = []
    for key in keys:
        d = found.get(key)
        card = dict(spec.card(view, key))
        title = card.pop(spec.title, None) if spec.title else None
        basis = view.latest(spec.basis, key)
        rows.append({
            "key": key, "title": title,
            "triage": "done" if basis is not None else "new",
            "deep": ("done" if view.latest("recommendation", key) else "new") if key in deep
            else "-",
            "state": (d.get("state") if d else "undecided") if on else "auto",
            "tier": spec.deep.id if key in deep else "triage", **card,
            "basis_changed": d is not None and d.get("basis") != (
                None if basis is None else str(basis.ref)),
            "audit": key in a.sampled,
            "worth": spec.worth(view, key) if key in deep else None,
            "reason": (d.get("reason") or "") if d else "",
        })  # fmt: skip

    def order(row: Mapping[str, Any]) -> tuple[float, str]:
        score = row.get(spec.score)
        number = float(score) if isinstance(score, int | float) else float("-inf")
        return -number, str(row["key"])

    rows.sort(key=order)
    counts = {
        "items": len(rows),
        "triaged": sum(1 for r in rows if r["triage"] == "done"),
        "admitted": len(_with_state(found, "admitted")),
        "dropped": len(_with_state(found, "dropped")),
        "deferred": len(_with_state(found, "deferred")),
        "undecided": sum(1 for r in rows if r["state"] == "undecided"),
        "basis_changed": sum(1 for r in rows if r["basis_changed"]),
        "deep_done": sum(1 for r in rows if r["deep"] == "done"),
    }
    audit_line = {
        "sampled": list(a.sampled), "seed": spec.audit_seed, "deep_results": len(a.results),
        "misses": list(a.misses), "open_misses": list(a.open_misses),
        "miss_rate": _rate(len(a.misses), len(a.results)),
    }  # fmt: skip
    admitted = _with_state(found, "admitted")
    limits = {
        "deep_cap": spec.deep.cap, "deep_effort": spec.deep.effort,
        "deep_budget_turns": spec.budget_turns,
        "committed_turns": len(set(admitted) | set(a.sampled)) * spec.deep.effort,
        "audit_sample": spec.audit_sample, "batch_cap": spec.batch_cap,
    }  # fmt: skip
    result = goal(spec)(view)
    lines = [
        "WORK BOARD " + json.dumps(counts, sort_keys=True),
        "BOUNDS " + json.dumps(limits, sort_keys=True),
        "AUDIT " + json.dumps(audit_line, sort_keys=True),
        "GOAL " + ("met" if result.ok else f"[{result.clears}] {result.message}"),
        f"ROWS by {spec.score}, highest first:",
    ]
    lines += [json.dumps(r, sort_keys=True) for r in rows]
    return tuple(lines)


def read_board_spec(agent: str) -> ToolSpec:
    """``read_board()``: the work board over the candidates, from what is saved."""
    reads = frozenset(f"{agent}.{k}" for k in ("portfolio", "extraction", "recommendation",
                                               DIRECTIVE, ROUND))  # fmt: skip
    return ToolSpec(
        "read_board", agent, "read",
        "Read the work board over the candidates: counts, the bounds commit_round enforces, "
        "the audit of the drops, the goal (who clears it), and one row per candidate with "
        "its triage card, its decision and its tier.",
        {"type": "object", "properties": {}, "additionalProperties": False},
        reads_kinds=reads,
    )  # fmt: skip


def read_board(ctx: ToolContext, args: Mapping[str, Any]) -> ToolOutcome:
    """The board (module doc, item 2); it records no read, as the recitation records none."""
    if ctx.artifacts is None:
        return ToolOutcome(Err("no_artifacts", "this tool was given no artifact reader"))
    spec = replace(SPEC, agent=ctx.agent)
    return ToolOutcome(Ok({"board": "\n".join(board_lines(SavedView(ctx), spec))}))


def build_tools(agent: str = NAME) -> tuple[ToolDecl, ...]:
    """The workflow agent's tools under ``agent``, ``commit_round``, and the two read tools."""
    send = ToolDecl(replace(SEND.spec, owner=agent), SEND.body)
    return (
        web_search_tool(agent),
        fetch_url_tool(agent, READING),
        *input_tools(agent, READING),
        todo_tool(agent),
        *form_tools(agent, READING, FORMS),
        send,
        commit_tool(replace(SPEC, agent=agent)),
        ToolDecl(read_artifact_spec(agent), read_artifact),
        ToolDecl(read_board_spec(agent), read_board),
    )
