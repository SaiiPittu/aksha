"""Child logs for subagents (ADR-P32 stage 9): the ``child.*`` facts and their readers. Pure.

A child is linked to its parent by three facts (T6), whatever controller runs it:

1. ``child.spawned`` commits with the parent's spawn step (U2), under ``spawn:{run}/{name}``,
   so a crash between the model's call and the spawn's commit re-runs the step and finds
   the spawn recorded, and never spawns twice.
2. ``child.started`` commits with the stop decision that first pushes the child (U3).
3. ``child.returned`` commits with the stop decision that pops the child (U3), or, for a
   child still open when its wake ends, with the ``run.ended`` of that end, ``abandoned``
   (T2). A child returns once (``creturn:{run}/{name}``), and a returned child is sealed
   (T3): nothing more is recorded against it.

In this stage a child runs inside its parent's wake as a second actor of the wake's run,
``InstanceRef(run, "sub_t03_c01")``: turns, replay step keys, read generations, holds, the
budget meter and recovery are already per run and instance, so a child gets its own window
and the wake's budget, and resumes with the wake, with no new kernel state. Stages 4 and 8
give children logs of their own; the payload carries the parent, the run, the turn and the
call, so a later log key derives from what is recorded now (ADR-P32 stage 9 amendment).

This module builds the facts and reads them back; it never appends. The spawn step
(``loop.calls``) commits ``child.spawned``; the agent controller's log level commits
``child.started`` and ``child.returned``; every evaluated end of a wake
(``stop_policy.evaluation``, ``cancellation.ending``) commits the ``abandoned`` returns.
Recovery's own ends of a wake (a changed definition, the restart limit) are the next pull
request of stage 9.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from typing import Any, Literal

from aksha.runtime.artifacts.blobs import inflate
from aksha.runtime.artifacts.ports import BlobStore
from aksha.runtime.canonical import sha256_hex
from aksha.runtime.events.envelope import NewEvent
from aksha.runtime.execution.types import StepId
from aksha.runtime.projections.view import LogView
from aksha.runtime.tasks.types import InstanceRef

CHILD_SPAWNED = "child.spawned"
CHILD_STARTED = "child.started"
CHILD_RETURNED = "child.returned"

ChildOutcome = Literal["done", "failed", "needs_input", "abandoned"]
"""How a child returned. There is no ``open``: a child never outlives its wake (T2)."""

Origin = Literal["model", "code"]
"""Who wrote a child's first message: the parent model's call, or code (T7, provenance)."""

SPAWN_PREFIX = "sub"
"""The name prefix of a model-spawned subagent: ``sub_t03_c01``."""

ABANDONED_SUMMARY = "The wake ended before this child returned."
"""The summary of every ``abandoned`` return; the ending's code is its ``reason``."""


CODE_TASK = "Do the work your brief describes, then call finish with a one-line summary."
"""The first message of a subagent that takes no input: written by code, never the model."""

FIRST_MESSAGE = "first_message"
"""The field of the spawn step's recorded value that holds the child's first message."""


def spawn_name(turn: int, call: int) -> str:
    """A model spawn's name from the parent's recorded call position: ``sub_t03_c01``.

    The name is a function of ``turn`` and ``call`` alone, so a re-run of the spawn step
    names the same child and its ``spawn:{run}/{name}`` key finds the first commit. In this
    stage ``turn`` is the parent's turn number within the run; from stage 8 it is the
    turn number within the log (ADR-P32 stage 9 amendment, the forward rule).
    """
    if turn < 1 or call < 1:
        raise ValueError(f"turn {turn} and call {call} are counted from 1")
    return f"{SPAWN_PREFIX}_t{turn:02d}_c{call:02d}"


def input_hash(text: str) -> str:
    """The ``input_hash`` of a child's first message: the hash of its text."""
    return "sha256:" + sha256_hex(text)


@dataclass(frozen=True)
class ChildReturn:
    """What a child returned with: ``child.returned``, as recorded at ``seq``."""

    outcome: ChildOutcome
    refs: tuple[str, ...]
    summary: str
    reason: str | None
    question: str | None
    seq: int


@dataclass(frozen=True)
class Child:
    """One child of a run: its spawn and, once recorded, its start and its return."""

    ref: InstanceRef
    parent: str
    subagent: str
    controller: str
    turn: int
    call: int
    input_hash: str
    origin: Origin
    spawned_seq: int
    started_seq: int | None = None
    returned: ChildReturn | None = None

    @property
    def name(self) -> str:
        """The child's name, its instance ID in the run: ``sub_t03_c01``."""
        return self.ref.instance

    @property
    def sealed(self) -> bool:
        """True once the child returned (T3): nothing more is recorded against it."""
        return self.returned is not None


@dataclass(frozen=True)
class ChildResult:
    """The one result a parent sees of a returned child (design section 5)."""

    name: str
    subagent: str
    outcome: ChildOutcome
    refs: tuple[str, ...]
    summary: str
    reason: str | None = None
    question: str | None = None

    def as_json(self) -> dict[str, Any]:
        """The result as the parent's message carries it; absent fields are left out."""
        out: dict[str, Any] = {
            "child": self.name,
            "subagent": self.subagent,
            "outcome": self.outcome,
            "refs": list(self.refs),
            "summary": self.summary,
        }
        if self.reason is not None:
            out["reason"] = self.reason
        if self.question is not None:
            out["question"] = self.question
        return out


# --- readers --------------------------------------------------------------------------------


def _fold(view: LogView, run: str) -> Mapping[str, Child]:
    found: dict[str, Child] = {}
    for e in view.events:
        if e.run != run or e.type not in (CHILD_SPAWNED, CHILD_STARTED, CHILD_RETURNED):
            continue
        p = e.payload
        name = str(p["name"])
        if e.type == CHILD_SPAWNED:
            found[name] = Child(
                ref=InstanceRef(run, name),
                parent=str(p["parent"]),
                subagent=str(p["subagent"]),
                controller=str(p["controller"]),
                turn=int(p["turn"]),
                call=int(p["call"]),
                input_hash=str(p["input_hash"]),
                origin=p["origin"],
                spawned_seq=e.seq,
            )
            continue
        held = found.get(name)
        if held is None:
            continue
        if e.type == CHILD_STARTED:
            found[name] = replace(held, started_seq=e.seq)
        else:
            returned = ChildReturn(
                outcome=p["outcome"],
                refs=tuple(str(r) for r in p["refs"]),
                summary=str(p["summary"]),
                reason=None if p.get("reason") is None else str(p["reason"]),
                question=None if p.get("question") is None else str(p["question"]),
                seq=e.seq,
            )
            found[name] = replace(held, returned=returned)
    return found


def children(view: LogView, run: str) -> tuple[Child, ...]:
    """Every child spawned in ``run``, in call order (the parent's turn, then call). A reducer."""
    folded = view.derive(f"children:{run}", lambda: _fold(view, run))
    return tuple(sorted(folded.values(), key=lambda c: (c.turn, c.call, c.spawned_seq)))


def child(view: LogView, ref: InstanceRef) -> Child | None:
    """The child ``ref`` names, or None when no ``child.spawned`` records it."""
    return next((c for c in children(view, ref.run) if c.name == ref.instance), None)


def is_child(view: LogView, ref: InstanceRef) -> bool:
    """True when a recorded ``child.spawned`` names ``ref``'s instance in its run."""
    return child(view, ref) is not None


def open_children(view: LogView, run: str, parent: str) -> tuple[Child, ...]:
    """The children ``parent`` spawned in ``run`` that have not returned, in call order."""
    return tuple(c for c in children(view, run) if c.parent == parent and not c.sealed)


def is_sealed(view: LogView, ref: InstanceRef) -> bool:
    """True when ``ref`` is a child that returned (T3); False for any other instance."""
    found = child(view, ref)
    return found is not None and found.sealed


def child_result(view: LogView, ref: InstanceRef) -> ChildResult | None:
    """The one result the parent sees of child ``ref``, or None while it has not returned.

    Every field comes from the recorded ``child.spawned`` and ``child.returned``, never
    from live state, so a replayed or resumed parent turn rebuilds the same result.
    """
    found = child(view, ref)
    if found is None or found.returned is None:
        return None
    r = found.returned
    return ChildResult(
        found.name, found.subagent, r.outcome, r.refs, r.summary, r.reason, r.question
    )


def spawn_step(found: Child) -> StepId:
    """The parent's call position that spawned ``found``: ``R-0001/main/t03/c01``."""
    return StepId(found.ref.run, found.parent, turn=found.turn, call=found.call)


def first_message(view: LogView, found: Child, *, blobs: BlobStore | None = None) -> str:
    """The child's first message, as the spawn step recorded it (empty when it did not).

    Read from the recorded ``step.completed`` of the spawn, never rebuilt, so a resumed or
    replayed child turn sends the same bytes; its hash is ``child.spawned``'s ``input_hash``.
    """
    step = str(spawn_step(found))
    for e in view.events:
        if e.type == "step.completed" and e.step == step:
            value = inflate(e.payload, blobs).get("value") or {}
            return str(value.get(FIRST_MESSAGE) or "")
    return ""


def saved_refs(view: LogView, ref: InstanceRef) -> tuple[str, ...]:
    """The versions instance ``ref`` saved in its run, in the order it saved them."""
    return tuple(
        dict.fromkeys(
            str(e.payload["ref"])
            for e in view.events
            if e.type == "artifact.saved" and e.run == ref.run and e.instance == ref.instance
        )
    )


# --- facts ----------------------------------------------------------------------------------


def spawned_fact(
    parent: InstanceRef,
    name: str,
    *,
    subagent: str,
    turn: int,
    call: int,
    first_message: str,
    origin: Origin,
    step: str | None = None,
) -> NewEvent:
    """``child.spawned``, for the parent's spawn step to commit with its ``step.completed``."""
    payload = {
        "name": name,
        "parent": parent.instance,
        "run": parent.run,
        "subagent": subagent,
        "controller": "agent",
        "turn": turn,
        "call": call,
        "input_hash": input_hash(first_message),
        "origin": origin,
    }
    return NewEvent(CHILD_SPAWNED, payload, run=parent.run, instance=parent.instance, step=step)


def started_fact(ref: InstanceRef) -> NewEvent:
    """``child.started``, for the stop decision that first pushes child ``ref``."""
    return NewEvent(CHILD_STARTED, {"name": ref.instance}, run=ref.run, instance=ref.instance)


def returned_fact(
    ref: InstanceRef,
    outcome: ChildOutcome,
    *,
    refs: Iterable[str] = (),
    summary: str = "",
    reason: str | None = None,
    question: str | None = None,
) -> NewEvent:
    """``child.returned``, for the stop decision that pops child ``ref`` or ends its wake."""
    payload: dict[str, Any] = {
        "name": ref.instance,
        "outcome": outcome,
        "refs": list(dict.fromkeys(refs)),
        "summary": summary,
    }
    if reason is not None:
        payload["reason"] = reason
    if question is not None:
        payload["question"] = question
    return NewEvent(CHILD_RETURNED, payload, run=ref.run, instance=ref.instance)


def abandoned_facts(view: LogView, run: str, reason: str) -> tuple[NewEvent, ...]:
    """``child.returned{abandoned}`` for every child of ``run`` still open, in call order.

    Every writer of a ``run.ended`` commits these with it (T2), so no child outlives its
    wake and each child returns exactly once.
    """
    return tuple(
        returned_fact(c.ref, "abandoned", summary=ABANDONED_SUMMARY, reason=reason)
        for c in children(view, run)
        if not c.sealed
    )
