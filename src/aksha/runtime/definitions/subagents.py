"""The subagents an agent-controller definition may spawn (ADR-P32 stage 9), and their checks.

A definition opts in by exporting ``SUBAGENTS`` from its ``agent.py``: a tuple of plain
mappings, one per subagent. It is not a field of ``Agent`` and uses no name of
:mod:`aksha.runtime.api`, so declaring it moves no ``API_VERSION`` and no other
definition's hash; the folder's file hashes cover it, and the reserved ``spawn_subagent``
the loader then adds to that agent's registry moves only its tools hash
(``tools.loader_added.loader_added_decls``). An ``Agent.subagents`` field waits for the
re-record of stage 16 (ADR-P32 stage 9 amendment, decision 8).

One subagent is::

    {"name": "summariser", "brief": "prompts/summariser.md", "tools": ("save_artifact",),
     "writes": ("summary",), "gate": "summaries", "takes_input": True}

``name`` is a local name; ``brief`` a prompt file in the agent folder; ``tools`` a subset
of the agent's listed tools; ``writes`` kinds a milestone writes, which the child's saves
go to under that milestone's slot (``AgentController.writer``); ``gate`` the milestone
whose check the child's finish runs (none: an ungated finish); ``recite`` a function that
builds data the child is recited every turn; ``takes_input`` whether the spawn call
carries a model-written task (False: the runtime builds the first message).

What a child may never hold, each refused here by its own code before anything runs:
an external-effect tool (``subagent_effect_tool``), a tool behind an approval
(``subagent_approval_tool``), ``ask`` (``subagent_asks``; only ``main`` asks, T7.2),
``spawn_subagent`` (``subagent_spawn``; depth is fixed at 1), and a kind a person's
answer saves (``subagent_answer_kind``; only the runtime saves it). Pure but for
:func:`read_briefs`, which the composition root calls to hand the agent controller each
subagent's brief text.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any

from aksha.runtime.definitions.errors import LoadRefusal, Refusals
from aksha.runtime.definitions.names import is_local_name, resolve_kind
from aksha.runtime.definitions.types import Agent
from aksha.runtime.tools.loader_added import SPAWN_TOOL
from aksha.runtime.tools.types import ToolSpec

SUBAGENTS = "SUBAGENTS"
"""The name an ``agent.py`` exports its subagents under."""

FIELD = "SUBAGENTS"
"""The field every refusal of a subagent names."""

MAIN = "main"
"""The parent actor's name, which no subagent may take."""

_KEYS = frozenset({"name", "brief", "tools", "writes", "gate", "recite", "takes_input"})
_REQUIRED = ("name", "brief")


@dataclass(frozen=True)
class Subagent:
    """One subagent a definition declares, as the loader read and checked it (module doc)."""

    name: str
    brief: str
    tools: tuple[str, ...] = ()
    writes: tuple[str, ...] = ()
    gate: str | None = None
    recite: Callable[[Any], Any] | None = None
    takes_input: bool = True


def read_subagents(
    value: object,
    agent: Agent,
    *,
    module: str,
    folder: Path,
    specs: Mapping[str, ToolSpec],
) -> tuple[tuple[Subagent, ...], list[LoadRefusal]]:
    """The subagents ``value`` (an ``agent.py``'s ``SUBAGENTS``) declares, and the refusals.

    ``specs`` holds the spec of every tool the agent lists, by the name a Task uses. A
    missing ``SUBAGENTS`` (None) is no subagents. Any refusal means none are returned.
    """
    out = Refusals(module)
    if value is None:
        return (), []
    if agent.controller != "agent":
        message = "only an agent-controller definition declares subagents"
        out.add(FIELD, "subagents_need_agent_controller", message)
        return (), out.items
    if not isinstance(value, tuple) or not value:  # a tuple, as the module doc says
        out.add(FIELD, "subagents_invalid", "SUBAGENTS is a non-empty tuple of mappings")
        return (), out.items
    found: list[Subagent] = []
    for n, entry in enumerate(value):
        one = _read_one(n, entry, out)
        if one is None:
            continue
        if one.name in {s.name for s in found}:
            out.add(FIELD, "subagent_duplicate", f"subagent {one.name!r} is declared twice")
            continue
        _check(one, agent, folder, specs, out)
        found.append(one)
    return (tuple(found), out.items) if not out.items else ((), out.items)


def _strings(value: object) -> tuple[str, ...] | None:
    if not isinstance(value, tuple | list) or not all(isinstance(v, str) for v in value):
        return None
    return tuple(value)


def _read_one(n: int, entry: object, out: Refusals) -> Subagent | None:
    """One declaration as a ``Subagent``, or None with a ``subagents_invalid`` refusal."""
    where = f"SUBAGENTS[{n}]"
    if not isinstance(entry, Mapping):
        out.add(FIELD, "subagents_invalid", f"{where} is a mapping, not {type(entry).__name__}")
        return None
    unknown = sorted(str(k) for k in entry if k not in _KEYS)
    missing = [k for k in _REQUIRED if k not in entry]
    tools, writes = _strings(entry.get("tools", ())), _strings(entry.get("writes", ()))
    gate, recite = entry.get("gate"), entry.get("recite")
    takes_input = entry.get("takes_input", True)
    problems = [f"unknown keys {unknown}"] if unknown else []
    problems += [f"{k} is required" for k in missing]
    if not isinstance(entry.get("name", ""), str) or not isinstance(entry.get("brief", ""), str):
        problems.append("name and brief are strings")
    if tools is None or writes is None:
        problems.append("tools and writes are tuples of names")
    if gate is not None and not isinstance(gate, str):
        problems.append("gate names a milestone")
    if recite is not None and not callable(recite):
        problems.append("recite is a function")
    if not isinstance(takes_input, bool):
        problems.append("takes_input is True or False")
    if problems:
        out.add(FIELD, "subagents_invalid", f"{where}: {'; '.join(problems)}")
        return None
    name = str(entry["name"])
    if not is_local_name(name) or name == MAIN:
        out.add(FIELD, "subagent_name_invalid", f"{name!r} needs a local name other than main")
        return None
    return Subagent(name, str(entry["brief"]), tools or (), writes or (), gate, recite, takes_input)


def _check(
    sub: Subagent, agent: Agent, folder: Path, specs: Mapping[str, ToolSpec], out: Refusals
) -> None:
    """Every refusal of one read subagent against the definition (module doc)."""
    who = f"subagent {sub.name!r}"
    brief = (folder / sub.brief).resolve()
    if not brief.is_relative_to(folder.resolve()) or not brief.is_file():
        message = f"{sub.brief!r} is not a file in the agent folder"
        out.add("brief", "prompt_missing", message, sub.name)
    for tool in sub.tools:
        out.items += _tool_refusals(who, tool, specs, out.module)
    owners = {resolve_kind(k, agent.name): m.name for m in agent.milestones for k in m.writes}
    answers = _answer_kinds(agent)
    for kind in sub.writes:
        full = resolve_kind(kind, agent.name)
        if full in answers:
            message = f"{who} writes {kind!r}, which a person's answer saves; only the runtime does"
            out.add(FIELD, "subagent_answer_kind", message)
        elif full not in owners:
            message = f"{who} writes {kind!r}, which no milestone writes"
            out.add(FIELD, "subagent_kind_unowned", message)
    if sub.gate is not None and sub.gate not in {m.name for m in agent.milestones}:
        out.add(FIELD, "subagent_gate_unknown", f"{who}: gate {sub.gate!r} is no milestone")


def _tool_refusals(
    who: str, tool: str, specs: Mapping[str, ToolSpec], module: str
) -> list[LoadRefusal]:
    out = Refusals(module)
    if tool == SPAWN_TOOL:
        out.add(FIELD, "subagent_spawn", f"{who} lists {SPAWN_TOOL}; a child never spawns")
        return out.items
    if tool == "ask":
        out.add(FIELD, "subagent_asks", f"{who} lists ask; only main asks the person")
        return out.items
    spec = specs.get(tool)
    if spec is None:
        message = f"{who} lists {tool!r}, which the agent does not list"
        out.add(FIELD, "subagent_tool_unknown", message)
    elif spec.approval is not None:
        message = f"{who} lists {tool!r}, which waits for a person's approval"
        out.add(FIELD, "subagent_approval_tool", message)
    elif spec.effect == "external":
        message = f"{who} lists {tool!r}, which has an external effect"
        out.add(FIELD, "subagent_effect_tool", message)
    return out.items


def _answer_kinds(agent: Agent) -> frozenset[str]:
    return frozenset(
        resolve_kind(m.asks.saves.kind, agent.name)
        for m in agent.milestones
        if m.asks is not None and m.asks.saves is not None
    )


def read_briefs(folder: Path, subagents: tuple[Subagent, ...]) -> Mapping[str, str]:
    """Each subagent's brief text by subagent name, read from the agent ``folder``."""
    return MappingProxyType(
        {s.name: (folder / s.brief).read_text(encoding="utf-8") for s in subagents}
    )
