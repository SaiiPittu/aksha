"""One contract per definition, whatever its controller (ADR-P32 D7, D15, D19).

``milestones_of`` is a definition's milestones: declared under the agent controller,
derived from the Task tree under the workflow controller (one per Task with a completion
check, ``finalizer`` and the person point carried over). ``contract_table`` prints them as
a markdown table, so the description and the code cannot drift, as ``tasks.tree.state_table``
does for the Task tree; ``state_table`` is unchanged and still prints the workflow's own
view. ``LIFECYCLE_TABLE`` is the one lifecycle every log shares.

Pure: it reads the definition value and the loaded tool declarations, nothing else.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from typing import TYPE_CHECKING

from aksha.runtime.definitions.names import resolve_kind
from aksha.runtime.definitions.types import Agent, Milestone
from aksha.runtime.tasks.checks import check_name
from aksha.runtime.tasks.types import KeySource, Task
from aksha.runtime.tools.checks import declarer_of
from aksha.runtime.tools.types import ToolDecl

if TYPE_CHECKING:
    from aksha.runtime.definitions.loader import LoadedDefinition

LIFECYCLE_TABLE = (
    "| State | Means |\n"
    "|---|---|\n"
    "| working | an actor is taking turns |\n"
    "| waiting | for a person's answer, choice or approval |\n"
    "| open | paused until the next message or change (agent controller) |\n"
    "| complete | every required milestone's check passed |\n"
    "| partial | ended with explicit unknowns |\n"
    "| blocked | a check or a person point cannot be met |\n"
    "| failed | a fault ended the run |\n"
)
"""The lifecycle every log shares, whatever its controller (D19)."""


def milestones_of(agent: Agent) -> tuple[Milestone, ...]:
    """The definition's milestones: declared (agent controller) or derived from its Tasks."""
    if agent.controller != "workflow":
        return agent.milestones
    return tuple(m for m, _ in _derived(agent.tasks))


def _derived(
    tasks: Sequence[Task], prefix: str = "", keyed: KeySource | None = None
) -> Iterator[tuple[Milestone, tuple[str, ...]]]:
    """Each Task with a check as a milestone, with the tools that Task lists, in walk order.

    A Task's key source is its own ``per`` or the nearest keyed ancestor's, since a child
    of a keyed Task runs once per key too. ``after`` is the Task's ``needs`` as sibling paths.
    """
    for task in tasks:
        path = f"{prefix}/{task.id}" if prefix else task.id
        key = task.per or keyed
        if task.done is not None:
            after = tuple(f"{prefix}/{n}" if prefix else n for n in task.needs)
            milestone = Milestone(
                name=path,
                writes=task.writes,
                check=task.done,
                for_each=key,
                after=after,
                asks=task.interrupt,
                on_item_blocked=task.on_child_blocked,
                finalizer=task.finalizer,
            )
            yield milestone, task.tools
        yield from _derived(task.children, path, key)


def contract_table(loaded: LoadedDefinition) -> str:
    """The definition's milestones as a markdown table, one row each, in declaration order.

    Columns: Milestone, Writes, After, For each, Check (its name and its docstring's first
    line), Person point (the milestone's ``asks``, then every tool with an approval rule
    the milestone can reach) and Enforced (``scheduler`` under the workflow controller;
    under the agent controller, which never picks the next step, ``order`` for a milestone
    with an ``after``, whose saves wait for it (ADR-P32 D18), else ``free``).
    """
    agent = loaded.agent
    rows = [
        "| Milestone | Writes | After | For each | Check | Person point | Enforced |",
        "|---|---|---|---|---|---|---|",
    ]
    if agent.controller == "workflow":
        pairs = [(m, _approvals_listed(tools, loaded.tools)) for m, tools in _derived(agent.tasks)]
        enforced = "scheduler"
    else:
        pairs = [(m, _approvals_over(m, agent.name, loaded.tools)) for m in agent.milestones]
        enforced = ""
    for m, approvals in pairs:
        how = enforced or ("order" if m.after else "free")
        cells = (
            f"`{m.name}`" + (" (finalizer)" if m.finalizer else ""),
            ", ".join(m.writes),
            ", ".join(m.after),
            _key_text(m.for_each),
            _check_text(m),
            _person_text(m, approvals),
            how if m.required else f"{how}, optional",
        )
        rows.append("| " + " | ".join(cells) + " |")
    return "\n".join(rows) + "\n"


def _key_text(source: KeySource | None) -> str:
    if source is None:
        return ""
    if source.origin == "source":
        return f"per record of {source.name}"
    return f"per {source.path} of {source.name}"


def _check_text(m: Milestone) -> str:
    doc = (getattr(m.check, "__doc__", None) or "").strip()
    first = doc.splitlines()[0] if doc else ""
    return f"`{check_name(m.check)}`" + (f": {first}" if first else "")


def _person_text(m: Milestone, approvals: tuple[str, ...]) -> str:
    parts = [f"{m.asks.kind}: {m.asks.label}"] if m.asks is not None else []
    parts += [f"approval on `{name}`" for name in approvals]
    return "; ".join(parts)


def _approvals_listed(tools: Sequence[str], decls: Mapping[str, ToolDecl]) -> tuple[str, ...]:
    """The tools a Task lists that need a person's approval."""
    return tuple(t for t in tools if t in decls and decls[t].spec.approval is not None)


def _approvals_over(m: Milestone, namespace: str, decls: Mapping[str, ToolDecl]) -> tuple[str, ...]:
    """The agent's tools that need approval and read or write a kind the milestone saves.

    A tool names its kinds as its declarer does (an own tool by local name), so they are
    resolved against the declarer before they are compared, as the registry checks do.
    """
    kinds = {resolve_kind(k, namespace) for k in m.writes}
    return tuple(
        name
        for name, decl in decls.items()
        if decl.spec.approval is not None and kinds & _tool_kinds(name, decl, namespace)
    )


def _tool_kinds(name: str, decl: ToolDecl, namespace: str) -> set[str]:
    """Every kind ``decl`` reads or writes, resolved against whoever declared the tool."""
    declarer = declarer_of(name, namespace)
    return {resolve_kind(k, declarer) for k in (*decl.spec.reads_kinds, *decl.spec.writes_kinds)}
