"""The agent controller (ADR-P32 D2, stage 7): the model chooses the next step, turn by turn.

The model decides; the runtime still holds every guarantee. Each turn the model calls a
tool, asks the person at the declared person point, saves an artifact or calls ``finish``,
and every one of those runs through the same kernel as a workflow: the policy gate, the
approval bound to the exact action, the outbox, the save path with its recorded reads and
citations, the budget and its reserve, the recorded stop decision and crash-safe resume.
This module only answers the kernel's questions (``controllers.ports.Controller``); it reads
the log and the definition, writes nothing, and reads no clock, randomness, store or model
(``tests/architecture/test_controller_purity.py``).

| Question | The agent controller's answer |
|---|---|
| ``levels`` | ``AgentRunPolicy`` for the run; ``LogPolicy`` (and an open interrupt) for ``main`` |
| ``task`` | One synthesised ``Task``, ``main``: every listed tool, every milestone's kinds |
| ``writer`` | The milestone that writes the kind: ``WriterId(agent, milestone, key)`` |
| ``check_view`` | ``MilestoneView``: a ``TaskView`` with no Task-tree questions |
| ``answer_kinds`` | The kinds the milestones' person points save: only the runtime saves them |
| ``finalizers`` | The milestones marked ``finalizer``: the budget reserve is held for them |
| ``ending`` | ``main`` when it ended blocked; each unmet required milestone as an unknown |
| ``frame`` | The request, the milestone contract, and ``main``'s turns in this run |

The stop gate: a ``finish`` runs every required milestone's check (once per key of a
``for_each`` milestone) and the agent's completion checks on what is saved now. All pass:
``main`` is DONE and the wake ends ``complete``. Any fails: a veto, whose message names
what is missing, and ``main`` takes another turn; the ``max_finish_vetoes``-th veto ends
``main`` FAIL and the wake ``blocked``, with the unmet milestones as explicit unknowns. The
root runs the gate again before it ends a wake ``complete``, so no wake ends complete
while a milestone check fails, whatever a level above ``main`` proposed.

Limits of this cut, each a later stage of ADR-P32:

1. One wake, one log: ``main`` is the only actor. A wake is one run; its turns count
   within the run. Wakes across runs (``run.started{log}``, ``turns_in_log``, rolling
   summaries, the pinned block, the ``open`` outcome for a text-only reply) are stage 8;
   here a text-only reply is a ``finish``, as under the workflow controller.
2. No child logs: no ``spawn_subagent`` or ``run_workflow`` (stages 9 and 18).
3. No invalidation for agent logs (stage 10): an agent definition that opts into
   invalidation (``Agent.invalidation`` other than ``off``) is refused here, and the
   freshness of a milestone's output is not checked by the gate.
4. Named person points (T10): every milestone that ``asks`` is a person point named after
   it. With one, ``main``'s ``Task.interrupt`` is that point and ``ask`` is unchanged. With
   more than one, ``ask`` takes a ``point`` argument naming the milestone, required and
   checked against the declared names (the registry's schema, then
   :meth:`AgentController.declared_choice`), ``interrupt.raised`` records it, and
   ``main``'s ``Task.interrupt`` is the point whose choice the runtime saves (or the first
   point), so the answer save and the choice check read it as before. At most one point
   may save a choice (``points_unbuilt`` otherwise). The runtime saves a person's choice
   from the answer, through the same path as under the workflow controller; an empty
   choice is recorded only once ``main`` asked at the point and was told there was nothing
   to choose (:meth:`MilestoneView.empty_choice_due`), never at a turn that did not ask.
   ``chosen_by_person`` compares the saved version's writer to the milestone that owns
   the kind (:meth:`MilestoneView.owner`).
5. The session binds an agent-controller definition (``aksha.app.session_agent``): the
   approval request, edits, handoffs and the outbox worker's delivery re-check build
   their view through :meth:`AgentController.approval_view`. A person's ``Finalize`` of
   an agent run's budget interrupt is refused ``controller_unbuilt`` (it reads the Task
   tree). Agent-wide stop-policy opt-ins (``Agent.stop_policies``) are refused
   (``stop_policies_unbuilt``). A ``for_each`` key source's ``unless`` is applied as the
   workflow scheduler applies it (a key whose ``unless`` check passes on its view is left
   out); a milestone's ``on_item_blocked="partial"`` is not (every remaining key is
   checked, and a key whose check fails fails the gate).

``NO_TREE`` stands in for the workflow Task tree in an agent's setup and stop view: every
attribute read raises ``TreeTouched``, so a kernel path that still reads the tree fails
loudly instead of computing over an empty tree. The controller keeps a private one-node
scope tree holding ``main``'s synthesised ``Task``; only its check views read it, because
the completion checks and the choice functions take a ``TaskView`` today.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, ClassVar, Literal, cast

from aksha.runtime.artifacts.ports import BlobStore
from aksha.runtime.artifacts.types import ArtifactKind, ArtifactVersion, WriterId
from aksha.runtime.budgets.limits import turns_used
from aksha.runtime.context.assembly import Frame, agent_frame
from aksha.runtime.context.types import AssemblyInputs, ContextPolicy
from aksha.runtime.controllers.types import Ending, Levels
from aksha.runtime.definitions.names import resolve_kind
from aksha.runtime.definitions.types import Agent, Milestone
from aksha.runtime.events.envelope import NewEvent
from aksha.runtime.finalization.types import UnknownEntry
from aksha.runtime.interrupts.types import DeclaredInterrupt
from aksha.runtime.projections.view import LogView
from aksha.runtime.stop_policy import hold as holds
from aksha.runtime.stop_policy.core import (
    FAULT_REASON,
    InterruptPolicy,
    RunPolicy,
    finish_veto_limit,
    leaf_verdict,
    run_ref,
    task_ref,
)
from aksha.runtime.stop_policy.ports import StopPolicy
from aksha.runtime.stop_policy.types import Prep, StopCandidate, StopView, Verdict
from aksha.runtime.tasks.checks import check_name, run_check
from aksha.runtime.tasks.choices import NOTHING_TO_CHOOSE
from aksha.runtime.tasks.completion import evaluated_fact
from aksha.runtime.tasks.keys import fanout_key_refusal, keys_of
from aksha.runtime.tasks.status import STOP_DECIDED
from aksha.runtime.tasks.tree import CompiledTree, compile_tree
from aksha.runtime.tasks.types import (
    Check,
    CheckResult,
    Evaluation,
    InstanceRef,
    KeySource,
    Task,
)
from aksha.runtime.tasks.view import TaskView
from aksha.runtime.tools.types import ToolDecl

MAIN = "main"
"""The one actor of an agent log in this cut: the model taking the log's turns."""

INTERRUPT_OPEN = "interrupt_open"
STOP_GATE = "stop_gate"
"""The ``check`` name the stop gate's ``completion_check.evaluated`` fact records."""

FIRST_FAILING = 5
"""How many failing milestone items a veto message names (the rest are counted)."""


class ControllerRefused(ValueError):
    """An agent definition this cut cannot run: ``code`` names what is not built."""

    def __init__(self, code: str, message: str) -> None:
        """A refusal with a stable ``code`` and a message for the author."""
        super().__init__(f"{code}: {message}")
        self.code = code


class TreeTouched(RuntimeError):
    """A kernel path read the workflow Task tree under the agent controller."""


class _NoTree:
    """The sentinel tree (module doc): every attribute read raises :class:`TreeTouched`."""

    def __getattribute__(self, name: str) -> Any:
        if name.startswith("__") and name.endswith("__"):
            return object.__getattribute__(self, name)
        raise TreeTouched(f"the agent controller has no Task tree; something read tree.{name}")

    def __repr__(self) -> str:
        return "NO_TREE"


NO_TREE = cast(CompiledTree, _NoTree())
"""What an agent's ``LoopSetup.tree`` and ``StopView.tree`` hold (module doc)."""


@dataclass(frozen=True)
class MilestoneView(TaskView):
    """What a milestone check reads: a ``TaskView`` of ``main`` at one key, no tree questions.

    ``latest`` and ``all_latest`` read the owner's current slots, as under the workflow
    controller, so a check and an approval agree on which version is current. A
    ``for_each`` milestone's check gets one view per key (``key``). ``child_status`` and
    ``spent`` ask about a Task tree an agent log does not have, and raise. ``owners``
    maps each full kind to the milestone that writes it, so :meth:`owner` names the slot
    owner a saved version's writer carries.
    """

    owners: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))

    def owner(self, kind: str) -> str:
        """The milestone that writes ``kind`` (a version's ``writer.task_path``)."""
        return self.owners.get(self.tree.kind(kind), self.instance.task_path)

    def empty_choice_due(self) -> bool:
        """Whether ``main`` asked and was told there was nothing to choose, in this run.

        An agent actor is not entered at its person point the way a workflow Task is
        entered at its own: ``main`` takes every turn, from the first, so options that are
        empty at a turn may only mean the work they are built from is not done yet. An
        empty choice is recorded once ``main`` called ``ask`` and the runtime answered
        ``nothing_to_choose``, never at a turn that did not ask.
        """
        return any(
            e.type == "step.completed"
            and e.run == self.instance.run
            and e.instance == self.instance.instance
            and e.payload.get("tool") == "ask"
            and e.payload.get("code") == NOTHING_TO_CHOOSE
            for e in self.log.events
        )

    def child_status(self, task_id: str) -> Mapping[str | None, Any]:
        """Not on an agent log: there are no child Tasks."""
        raise AttributeError("a milestone view has no child Tasks (child_status)")

    def spent(self, key: str | None = None) -> Mapping[str, int]:
        """Not on an agent log: there is nothing below ``main`` to count."""
        raise AttributeError("a milestone view counts no spend below main (spent)")


@dataclass(frozen=True)
class GateItem:
    """One check the stop gate ran: a milestone (at a key) or a completion check."""

    item: str
    ok: bool
    message: str
    raised: bool = False
    milestone: bool = True


@dataclass(frozen=True)
class GateResult:
    """The stop gate over what is saved now: every item, and whether all passed."""

    items: tuple[GateItem, ...]

    @property
    def ok(self) -> bool:
        """Every required milestone and completion check passed."""
        return all(i.ok for i in self.items)

    @property
    def failing(self) -> tuple[GateItem, ...]:
        """The items that failed, in declared order."""
        return tuple(i for i in self.items if not i.ok)

    @property
    def raised(self) -> bool:
        """Whether a check raised: another turn cannot clear it."""
        return any(i.raised for i in self.items)

    def message(self) -> str:
        """What the model reads on a veto: each failing item and its check's message."""
        failing = self.failing
        shown = [f"{i.item}: {i.message}" if i.message else i.item for i in failing]
        text = "; ".join(shown[:FIRST_FAILING])
        more = len(shown) - FIRST_FAILING
        return f"{text}; and {more} more" if more > 0 else text


def _first_line(check: Check) -> str:
    doc = (getattr(check, "__doc__", None) or "").strip()
    return doc.splitlines()[0].strip() if doc else check_name(check)


def _actor_end(log: LogView, run: str, instance: str) -> Literal["done", "fail"] | None:
    """How ``instance`` last ended in ``run``: the latest ``pops`` a decision recorded."""
    found: Literal["done", "fail"] | None = None
    for e in log.events:
        if e.run != run or e.type != STOP_DECIDED:
            continue
        for popped in e.payload.get("pops") or ():
            if len(popped) == 2 and popped[0] == instance and popped[1] in ("done", "fail"):
                found = popped[1]
    return found


def _entered(log: LogView, run: str, instance: str) -> bool:
    """Whether a recorded decision of ``run`` already decided for ``instance``."""
    return any(
        e.run == run and e.type == STOP_DECIDED and e.instance == instance for e in log.events
    )


@dataclass(frozen=True)
class AgentController:
    """The agent controller over one agent definition (module doc)."""

    agent: Agent
    kind: ClassVar[Literal["agent"]] = "agent"
    _main: Task = field(init=False, repr=False, compare=False)
    _scope: CompiledTree = field(init=False, repr=False, compare=False)
    _owners: Mapping[str, str] = field(init=False, repr=False, compare=False)
    _points: Mapping[str, DeclaredInterrupt] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        """Refuse what this cut cannot run, then synthesise ``main``'s Task and scope tree."""
        a = self.agent
        if a.controller != "agent":
            raise ControllerRefused("controller_mismatch", f"{a.name} names {a.controller!r}")
        if a.tasks:
            raise ControllerRefused("agent_tasks_declared", f"{a.name} declares Tasks")
        if not a.milestones:
            raise ControllerRefused("milestones_missing", f"{a.name} declares no milestone")
        if a.stop_policies:
            message = "agent-wide stop policies are not built for agent logs"
            raise ControllerRefused("stop_policies_unbuilt", message)
        if a.invalidation != "off":
            message = "invalidation for agent logs is stage 10"
            raise ControllerRefused("invalidation_unbuilt", message)
        points = [m for m in a.milestones if m.asks is not None]
        saving = [m for m in points if m.asks is not None and m.asks.saves is not None]
        if len(saving) > 1:
            names = ", ".join(m.name for m in saving)
            message = f"{names} each save a choice; one actor saves at most one (T10)"
            raise ControllerRefused("points_unbuilt", message)
        primary = (saving or points)[0] if (saving or points) else None
        named = {m.name: m.asks for m in points if m.asks is not None} if len(points) > 1 else {}
        owners: dict[str, str] = {}
        writes: list[str] = []
        for m in a.milestones:
            for kind in m.writes:
                owners[resolve_kind(kind, a.name)] = m.name
                if kind not in writes:
                    writes.append(kind)
        tools = tuple(t.spec.name if isinstance(t, ToolDecl) else t.tool for t in a.tools)
        main = Task(
            MAIN,
            tools=tools,
            writes=tuple(writes),
            done=self._gate_check,
            interrupt=None if primary is None else primary.asks,
        )
        object.__setattr__(self, "_main", main)
        object.__setattr__(self, "_points", MappingProxyType(named))
        object.__setattr__(self, "_scope", compile_tree(a.name, (main,)))
        object.__setattr__(self, "_owners", MappingProxyType(owners))

    # --- the protocol ------------------------------------------------------------------

    @property
    def tree(self) -> CompiledTree:
        """The sentinel: an agent log has no Task tree (module doc)."""
        return NO_TREE

    def levels(
        self, view: StopView, run: str, actor: InstanceRef | None, *, pushed: bool = False
    ) -> Levels:
        """``AgentRunPolicy`` for ``run``; ``LogPolicy`` and any open interrupt for ``actor``."""
        root = AgentRunPolicy(run, self)
        if actor is None:
            return Levels(root)
        group: list[StopPolicy] = [LogPolicy(actor, self)]
        held = holds.hold_reason(view.log, actor)
        if held is not None and held.reason == INTERRUPT_OPEN:
            found = holds.open_interrupt(view.log, actor.run, actor.instance)
            if found is not None:
                group.append(InterruptPolicy(found[0], actor.run, actor.instance))
        entering = None if not pushed else not _entered(view.log, run, actor.instance)
        return Levels(root, tuple(group), entering)

    def task(self, actor: InstanceRef) -> Task:
        """``main``'s synthesised Task; there is no other actor in this cut."""
        if actor.task_path != MAIN or actor.key is not None:
            raise ControllerRefused("actor_unknown", f"{actor} is not an actor of an agent log")
        return self._main

    def writer(self, actor: InstanceRef, kind: str) -> WriterId:
        """The milestone that writes ``kind`` owns its slot; any other kind, the actor."""
        owner = self._owners.get(kind, actor.task_path)
        return WriterId(self.agent.name, owner, actor.key)

    def check_view(self, log: LogView, actor: InstanceRef) -> MilestoneView:
        """A ``MilestoneView`` of ``actor``, its kinds owned by their milestones."""
        return MilestoneView(log, self._scope, actor, owners=self._owners)

    def declared_choice(self, actor: InstanceRef, point: str | None) -> DeclaredInterrupt | None:
        """The person point ``ask`` raises at: by name when ``main`` has several (module doc).

        With one point (or none), ``point`` must be absent and the answer is ``main``'s
        ``Task.interrupt``. With several, ``point`` names the milestone; None when it is
        absent or names no milestone that asks.
        """
        task = self.task(actor)
        if not self._points:
            return task.interrupt if point is None else None
        return None if point is None else self._points.get(point)

    def points(self) -> tuple[str, ...]:
        """The named person points ``ask`` chooses between; empty with one point or none."""
        return tuple(self._points)

    def answer_kinds(self) -> frozenset[str]:
        """The full kinds the milestones' person points save."""
        return frozenset(
            resolve_kind(m.asks.saves.kind, self.agent.name)
            for m in self.agent.milestones
            if m.asks is not None and m.asks.saves is not None
        )

    def finalizers(self) -> tuple[str, ...]:
        """The finalizer milestones, in declared order."""
        return tuple(m.name for m in self.agent.milestones if m.finalizer)

    def ending(self, view: StopView, run: str) -> Ending:
        """``main`` when it ended blocked, and every unmet required milestone as an unknown."""
        ended = _actor_end(view.log, run, MAIN)
        blockers = (MAIN,) if ended == "fail" or InstanceRef(run, MAIN) in view.failed else ()
        gate = self.stop_gate(view.log, run)
        unknowns = tuple(
            UnknownEntry(i.item, "unverified", MAIN) for i in gate.failing if i.milestone
        )
        return Ending(blockers, unknowns)

    def turns_used(self, log: LogView, run: str, instance: str) -> int:
        """Turns charged to ``instance`` within ``run``: one wake is one run in this cut."""
        return turns_used(log, run, instance)

    def frame(
        self,
        log: LogView,
        actor: InstanceRef,
        turn: int,
        *,
        inputs: AssemblyInputs,
        policy: ContextPolicy,
        kinds: Mapping[str, ArtifactKind],
        blobs: BlobStore | None,
    ) -> Frame:
        """The request, the milestone contract, and the actor's turns in this run."""
        return agent_frame(log, actor, turn, inputs=inputs, contract=self.contract(),
                           blobs=blobs)  # fmt: skip

    def full_kind(self, name: str) -> str:
        """The kind's full name in the agent's namespace."""
        return resolve_kind(name, self.agent.name)

    def key_source(self, actor: InstanceRef) -> KeySource | None:
        """None: ``main`` works on no one key."""
        return None

    def listed_key_refusal(self, kind: str, content: Mapping[str, Any]) -> tuple[str, str] | None:
        """The listed-keys refusal over the milestones' ``for_each`` sources."""
        fans = (
            (m.name, m.for_each, self.full_kind(m.for_each.name))
            for m in self.agent.milestones
            if m.for_each is not None
        )
        return fanout_key_refusal(fans, kind, content)

    def declared_reads(
        self, log: LogView, actor: InstanceRef, *, blobs: BlobStore | None = None
    ) -> tuple[ArtifactVersion, ...]:
        """None: ``main`` declares no reads, so a choice is drawn from nothing declared."""
        return ()

    def approval_view(self, log: LogView, actor: InstanceRef) -> MilestoneView:
        """The same ``MilestoneView`` the actor's checks read."""
        return self.check_view(log, actor)

    def offer_bound(self, view: StopView, run: str) -> int:
        """Sixteen offers, plus four for ``main``."""
        return 16 + 4

    # --- the stop gate -----------------------------------------------------------------

    def contract(self) -> str:
        """The milestones the stop gate checks, as the model reads them in its frame."""
        lines = ["Milestones, checked in code when you call finish:"]
        for m in self.agent.milestones:
            where = ""
            if m.for_each is not None:
                where = f", one per key of {m.for_each.name}"
            optional = "" if m.required else " (optional)"
            kinds = ", ".join(m.writes)
            line = f"- {m.name}{optional}: saves {kinds}{where}. {_first_line(m.check)}"
            if m.name in self._points:  # named points only: one point needs no name
                line += f" Ask the person here with ask(point={m.name!r})."
            lines.append(line)
        return "\n".join(lines)

    def _milestone_items(self, log: LogView, run: str, m: Milestone) -> Iterator[GateItem]:
        if m.for_each is None:
            yield self._run(m.name, m.check, self.check_view(log, InstanceRef(run, MAIN)))
            return
        source = m.for_each
        kind = None if source.origin == "source" else self.full_kind(source.name)
        keys = keys_of(log, source, kind=kind)
        if keys is None:
            message = f"{source.name} has no record yet, so {m.name} has no keys to check"
            yield GateItem(m.name, False, message)
            return
        for key in keys:
            ref = InstanceRef(run, MAIN, key)
            view = self.check_view(log, ref)
            if source.unless is not None:  # as the scheduler filters keys (status.instance_keys)
                left_out, _ = run_check(source.unless, view)
                if left_out.ok:  # a raise is a FAIL, so the key stays
                    continue
            yield self._run(f"{m.name}[{key}]", m.check, view)

    def _run(
        self, item: str, check: Check, view: MilestoneView, *, milestone: bool = True
    ) -> GateItem:
        result, raised = run_check(check, view)
        return GateItem(item, result.ok, result.message, raised, milestone)

    def _gate_check(self, view: Any) -> CheckResult:
        """``main``'s completion check is the stop gate over its run."""
        gate = self.stop_gate(view.log, view.instance.run)
        return CheckResult(gate.ok, gate.message(), count=len(gate.failing))

    def stop_gate(self, log: LogView, run: str) -> GateResult:
        """Every required milestone, then the agent's completion checks, on ``log`` now."""
        items: list[GateItem] = []
        for m in self.agent.milestones:
            if m.required:
                items.extend(self._milestone_items(log, run, m))
        view = self.check_view(log, InstanceRef(run, MAIN))
        for check in self.agent.completion:
            items.append(self._run(check_name(check), check, view, milestone=False))
        return GateResult(tuple(items))


def _gate_fact(ref: InstanceRef, gate: GateResult) -> NewEvent:
    """The gate's ``completion_check.evaluated`` fact, recorded with the decision."""
    failing = gate.failing
    code: Any = "" if gate.ok else ("check_raised" if gate.raised else "check_failed")
    evaluation = Evaluation(
        ref.instance, gate.ok, gate.message(), len(failing),
        tuple(i.item for i in failing), code=code, check=STOP_GATE,
    )  # fmt: skip
    return evaluated_fact(ref, evaluation, on="finish")


@dataclass(frozen=True)
class AgentRunPolicy:
    """The root of an agent log's stack: push ``main``, hold for a person, or end the wake.

    It ends the wake ``complete`` only when ``main`` ended DONE and the stop gate still
    passes on the log as it is now; ``main`` FAIL ends it ``blocked``. Its limit is the
    Run policy's: a spent budget dimension raises the budget interrupt, a spent reserve
    while finalizing ends the wake ``partial``, and the restart limit ends it ``failed``.
    """

    run: str
    controller: AgentController

    @property
    def ref(self) -> str:
        """``run:R-0001``."""
        return run_ref(self.run)

    def prepare(self, view: StopView) -> Prep:
        """The run adds nothing to a request."""
        return Prep()

    def judge(self, view: StopView, c: StopCandidate) -> Verdict:
        """Push ``main``, hold while a person holds it, or end the wake (class doc)."""
        if c.kind == "fault" and c.instance is None:
            return Verdict("stop", c.reason or FAULT_REASON, outcome="failed", code="fault")
        main = InstanceRef(self.run, MAIN)
        ended = _actor_end(view.log, self.run, MAIN)
        if main in view.failed:
            ended = "fail"
        if ended == "done":
            gate = self.controller.stop_gate(view.log, self.run)
            if gate.ok:
                return Verdict("stop", "completion_checks_passed", outcome="complete")
            return Verdict("stop", f"blocked: {gate.message()}", outcome="blocked")
        if ended == "fail":
            gate = self.controller.stop_gate(view.log, self.run)
            unmet = ", ".join(i.item for i in gate.failing) or "none"
            return Verdict("stop", f"blocked: {MAIN}; unmet: {unmet}", outcome="blocked")
        held = holds.hold_reason(view.log, main)
        if held is not None:
            return Verdict("hold", f"waiting on a person: {held.reason}", code=INTERRUPT_OPEN)
        return Verdict("push", child=main)

    def limit(self, view: StopView, c: StopCandidate, proposed: Verdict) -> Verdict | None:
        """The Run policy's limits: the budget, the reserve, the restarts."""
        return RunPolicy(self.run).limit(view, c, proposed)


@dataclass(frozen=True)
class LogPolicy:
    """``main``'s level: the generic turn rules, and the stop gate on ``finish``.

    ``actor`` marks the level a DONE or FAIL pops back to (ADR-P32 D11, site 3).
    """

    instance: InstanceRef
    controller: AgentController
    actor: ClassVar[bool] = True

    @property
    def ref(self) -> str:
        """``task:main``."""
        return task_ref(self.instance)

    def prepare(self, view: StopView) -> Prep:
        """Nothing: the frame carries the request and the contract."""
        return Prep()

    def judge(self, view: StopView, c: StopCandidate) -> Verdict:
        """The generic turn rules (``leaf_verdict``), with the stop gate as the finish rule."""
        ref = self.instance

        def finish() -> Verdict:
            gate = self.controller.stop_gate(view.log, ref.run)
            fact = (_gate_fact(ref, gate),)
            if gate.ok:
                return Verdict("done", facts=fact)
            if gate.raised:
                return Verdict("fail", gate.message(), facts=fact, code="check_raised")
            return Verdict("continue", gate.message(), facts=fact)

        return leaf_verdict(view, c, ref, finish)

    def limit(self, view: StopView, c: StopCandidate, proposed: Verdict) -> Verdict | None:
        """The stop-veto limit (``finish_veto_limit``): the ``max_finish_vetoes``-th is FAIL."""
        if proposed.resumes_turn:
            return None
        ref = self.instance
        allowed = self.controller.task(ref).max_finish_vetoes
        return finish_veto_limit(view, c, ref, proposed, allowed)
