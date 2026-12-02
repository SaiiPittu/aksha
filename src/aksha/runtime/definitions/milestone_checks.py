"""The loader's checks of a definition's controller and milestones (ADR-P32 D15, D16).

A workflow definition walks its Task tree and declares no milestones: they are derived
from its Tasks (``contract.milestones_of``). An agent definition declares no Tasks and at
least one milestone, and each milestone's check decides from saved outputs: it names the
kinds it checks in ``writes``, and every one is a kind the agent declares or a named
extension contributes. A milestone that names no saved output would check a step, which
the agent controller never walks (ADR-P32 D15: a milestone checks a saved output, never
a step). One refusal per broken field, in a fixed order: the controller, then the shape
(Tasks, milestones), then each milestone in declaration order, then ``after`` across them.
"""

from __future__ import annotations

from aksha.runtime.definitions.errors import LoadRefusal, Refusals
from aksha.runtime.definitions.names import is_local_name, resolve_kind
from aksha.runtime.definitions.tree_checks import _reaches, is_function
from aksha.runtime.definitions.types import CONTROLLERS, Agent, Milestone
from aksha.runtime.interrupts.types import DeclaredInterrupt
from aksha.runtime.tasks.types import KeySource

ITEM_BLOCKED = ("block", "partial")


def controller_refusals(
    agent: Agent,
    *,
    module: str,
    own_kinds: frozenset[str],
    readable_kinds: frozenset[str],
    extension_names: frozenset[str],
) -> list[LoadRefusal]:
    """Every refusal of ``agent``'s controller and milestones. Empty means they load."""
    out = Refusals(module)
    if agent.controller not in CONTROLLERS:
        known = ", ".join(CONTROLLERS)
        message = f"controller {agent.controller!r} is not one of {known}"
        out.add("controller", "controller_unknown", message)
        return out.items
    if agent.controller == "workflow":
        if agent.milestones:
            message = "a workflow definition's milestones are derived from its Tasks; declare none"
            out.add("milestones", "milestones_derived", message)
        return out.items
    if agent.tasks:
        message = "an agent-controller definition declares milestones, not Tasks"
        out.add("tasks", "agent_tasks_declared", message)
    if not agent.milestones:
        message = "an agent-controller definition declares at least one milestone"
        out.add("milestones", "milestones_missing", message)
        return out.items
    owners: dict[str, str] = {}
    names: list[str] = []
    for entry in agent.milestones:
        value: object = entry  # an agent module is not type-checked
        if not isinstance(value, Milestone):
            out.add("milestones", "milestone_invalid", f"{value!r} is not a Milestone")
            continue
        _milestone(value, agent.name, out, readable_kinds, own_kinds, extension_names, owners)
        names.append(value.name)
    _names(names, out)
    _after(agent, frozenset(names), out)
    return out.items


def _milestone(
    m: Milestone,
    namespace: str,
    out: Refusals,
    readable: frozenset[str],
    own: frozenset[str],
    extensions: frozenset[str],
    owners: dict[str, str],
) -> None:
    """One milestone's own fields: its outputs, check, key source, person point, blocking."""
    if not m.writes:
        message = (
            "a milestone checks a saved output, never a step: name the kinds its check "
            "reads in writes"
        )
        _add(out, m.name, "writes", "milestone_without_output", message)
    for kind in m.writes:
        full = resolve_kind(kind, namespace)
        contributed = full.split(".", 1)[0] in extensions and full in readable
        if full not in own and not contributed:
            _add(out, m.name, "writes", "write_kind_unknown", f"{kind!r} is not declared here")
            continue
        owner = owners.setdefault(full, m.name)
        if owner != m.name:
            message = f"{kind!r} is already saved by milestone {owner!r}; one owner per kind"
            _add(out, m.name, "writes", "kind_written_twice", message)
    if not is_function(m.check):
        _add(out, m.name, "check", "check_not_callable", "a milestone's check must be a function")
    for_each: object = m.for_each
    if for_each is not None and not isinstance(for_each, KeySource):
        message = "expected source_keys(...) or artifact_keys(...)"
        _add(out, m.name, "for_each", "per_not_key_source", message)
    elif isinstance(for_each, KeySource) and not _key_source_ok(for_each, namespace, readable):
        message = f"{for_each.name!r} is not a known kind with a path"
        _add(out, m.name, "for_each", "per_kind_unknown", message)
    _asks(m, namespace, out)
    if m.on_item_blocked not in ITEM_BLOCKED:
        message = f"on_item_blocked {m.on_item_blocked!r} is not block or partial"
        _add(out, m.name, "on_item_blocked", "on_item_blocked_unknown", message)


def _key_source_ok(source: KeySource, namespace: str, readable: frozenset[str]) -> bool:
    """As for ``Task.per``: an artifact origin names a readable kind and a path."""
    if source.origin != "artifact":
        return True
    return resolve_kind(source.name, namespace) in readable and bool(source.path)


def _asks(m: Milestone, namespace: str, out: Refusals) -> None:
    """A person point is a declared interrupt; a choice that saves saves a kind it writes."""
    asks: object = m.asks
    if asks is None:
        return
    if not isinstance(asks, DeclaredInterrupt):
        _add(out, m.name, "asks", "asks_invalid", f"{asks!r} is not a DeclaredInterrupt")
        return
    if asks.saves is None:
        return
    writes = {resolve_kind(w, namespace) for w in m.writes}
    if resolve_kind(asks.saves.kind, namespace) not in writes:
        message = f"the choice saves {asks.saves.kind!r}, which this milestone does not write"
        _add(out, m.name, "asks", "answer_save_not_written", message)


def _add(out: Refusals, name: str | None, field: str, code: str, message: str) -> None:
    """One refusal of a milestone's ``field``, named in the message (a milestone is no Task)."""
    out.add(f"milestones.{field}", code, f"milestone {name!r}: {message}" if name else message)


def _names(names: list[str], out: Refusals) -> None:
    """Each milestone has a local name (it is a slot owner), and no two share one."""
    seen: set[str] = set()
    for name in names:
        if not isinstance(name, str) or not is_local_name(name):
            message = f"{name!r} must be a lower-case name with no dot"
            _add(out, None, "name", "name_invalid", message)
        elif name in seen:
            _add(out, name, "name", "duplicate_milestone", f"two milestones are named {name!r}")
        seen.add(name)


def _after(agent: Agent, names: frozenset[str], out: Refusals) -> None:
    """``after`` names declared milestones and has no cycle (an order must be satisfiable)."""
    graph: dict[str, tuple[str, ...]] = {}
    declared = [m for m in agent.milestones if isinstance(m, Milestone)]  # not type-checked
    for m in declared:
        graph[m.name] = tuple(a for a in m.after if a in names)
        for name in m.after:
            if name not in names:
                _add(out, m.name, "after", "after_unknown", f"{name!r} is not a milestone")
    for m in declared:
        if _reaches(graph, m.name, m.name):
            _add(out, m.name, "after", "after_cycle", f"{m.name!r} comes after itself")
            break  # one refusal in all, as for Task.needs
