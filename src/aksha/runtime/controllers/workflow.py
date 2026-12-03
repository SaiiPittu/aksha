"""The workflow controller (ADR-P32 D2): the current Task tree and scheduler, behind the seam.

Code decides the next step: the scheduler picks runnable Task instances in declared order,
the Run and Task policies enter, re-enter and finish them, and each instance's ``done``
check decides completion. Nothing here is new logic. Each method answers with the function
the kernel called by name before the seam existed, so a run under this controller writes
the same events, byte for byte, as it did then.

| Method | What it answers with |
|---|---|
| ``levels`` | ``RunPolicy`` for the run; ``task_group`` for the actor; ``run_state`` for entry |
| ``task`` | The actor's declared ``Task`` |
| ``writer`` | ``WriterId(agent, task_path, key)`` |
| ``check_view`` | ``TaskView`` over the tree |
| ``answer_kinds`` | ``tasks.choices.answer_kinds(tree)`` |
| ``finalizers`` | The finalizer Tasks' paths |
| ``ending`` | Blocked instances and ``unknowns_at_end`` from ``run_state`` |
| ``turns_used`` | Turns charged to the instance within its run |
| ``frame`` | The head (read block, notices, request, brief), resumed session, entry's turns |
| ``full_kind`` | ``tree.kind`` |
| ``key_source`` | ``tree.key_source`` of the actor's Task path |
| ``listed_key_refusal`` | ``tasks.keys.listed_key_refusal`` over the tree |
| ``declared_reads`` | ``context.reads.declared_versions`` over the tree |
| ``approval_view`` | ``TaskView`` over the tree, as the approval request built it |
| ``order_refusal`` | None: the scheduler enters a Task only once its ``needs`` are met |
| ``offer_bound`` | Sixteen, plus four per instance of the run |
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, ClassVar, Literal

from aksha.runtime.artifacts.ports import BlobStore
from aksha.runtime.artifacts.types import ArtifactKind, ArtifactVersion, WriterId
from aksha.runtime.budgets import limits
from aksha.runtime.context.assembly import Frame, workflow_frame
from aksha.runtime.context.reads import declared_versions
from aksha.runtime.context.types import AssemblyInputs, ContextPolicy
from aksha.runtime.controllers.types import ENTERED_FROM, Ending, Levels
from aksha.runtime.definitions.subagents import Subagent
from aksha.runtime.finalization.reserve import finalizer_paths
from aksha.runtime.finalization.unknowns import unknowns_at_end
from aksha.runtime.interrupts.types import DeclaredInterrupt
from aksha.runtime.projections.view import LogView
from aksha.runtime.stop_policy.core import RunPolicy
from aksha.runtime.stop_policy.stack import task_group
from aksha.runtime.stop_policy.types import StopView
from aksha.runtime.tasks.choices import answer_kinds
from aksha.runtime.tasks.keys import listed_key_refusal
from aksha.runtime.tasks.status import all_instances, run_state
from aksha.runtime.tasks.tree import CompiledTree
from aksha.runtime.tasks.types import InstanceRef, KeySource, Task
from aksha.runtime.tasks.view import TaskView


@dataclass(frozen=True)
class WorkflowController:
    """The current Task tree and scheduler as a controller (module doc).

    ``agent`` names the slot owner of a save; None takes the tree's agent.
    """

    tree: CompiledTree
    agent: str | None = None
    kind: ClassVar[Literal["workflow"]] = "workflow"

    def levels(
        self, view: StopView, run: str, actor: InstanceRef | None, *, pushed: bool = False
    ) -> Levels:
        """``RunPolicy`` for ``run``, ``task_group`` for ``actor``, entry from ``run_state``."""
        group = () if actor is None else task_group(view, actor)
        entering: bool | None = None
        if pushed and actor is not None:
            entering = run_state(view.log, view.tree, run).status(actor) in ENTERED_FROM
        return Levels(RunPolicy(run), group, entering)

    def task(self, actor: InstanceRef, log: LogView | None = None) -> Task:
        """The declared Task of ``actor``; the tree names every actor, so ``log`` is unread."""
        return self.tree.node(actor.task_path).task

    def writer(self, actor: InstanceRef, kind: str) -> WriterId:
        """The Task instance owns every slot it saves, whatever the kind."""
        return WriterId(self.agent or self.tree.agent, actor.task_path, actor.key)

    def check_view(self, log: LogView, actor: InstanceRef) -> TaskView:
        """A ``TaskView`` of ``actor`` over the tree."""
        return TaskView(log, self.tree, actor)

    def answer_kinds(self) -> frozenset[str]:
        """The kinds the tree's declared choices save."""
        return answer_kinds(self.tree)

    def finalizers(self) -> tuple[str, ...]:
        """The paths of the tree's finalizer Tasks, in declared order."""
        return finalizer_paths(self.tree)

    def ending(self, view: StopView, run: str) -> Ending:
        """The blocked instances of ``run`` and its explicit unknowns at the end."""
        state = run_state(view.log, view.tree, run)
        blocked = tuple(r.instance for r in all_instances(state) if state.status(r) == "blocked")
        return Ending(blocked, unknowns_at_end(state))

    def turns_used(self, log: LogView, run: str, instance: str) -> int:
        """Turns charged to ``instance`` within ``run``: an instance lives inside one run."""
        return limits.turns_used(log, run, instance)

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
        """The workflow window: the head, the resumed session and the entry's own turns."""
        return workflow_frame(
            log, self.tree, actor, turn, inputs=inputs, policy=policy, kinds=kinds, blobs=blobs
        )

    def full_kind(self, name: str) -> str:
        """The kind's full name in the tree's agent namespace."""
        return self.tree.kind(name)

    def key_source(self, actor: InstanceRef) -> KeySource | None:
        """The key source of the keyed Task at or above ``actor``'s Task."""
        return self.tree.key_source(actor.task_path)

    def listed_key_refusal(self, kind: str, content: Mapping[str, Any]) -> tuple[str, str] | None:
        """The listed-keys refusal over the tree's keyed Tasks."""
        return listed_key_refusal(self.tree, kind, content)

    def declared_reads(
        self, log: LogView, actor: InstanceRef, *, blobs: BlobStore | None = None
    ) -> tuple[ArtifactVersion, ...]:
        """The current versions ``actor``'s Task's declared reads name."""
        return declared_versions(log, self.tree, actor, blobs=blobs)

    def approval_view(self, log: LogView, actor: InstanceRef) -> TaskView:
        """A ``TaskView`` of ``actor`` over the tree."""
        return TaskView(log, self.tree, actor)

    def declared_choice(
        self, actor: InstanceRef, point: str | None, log: LogView | None = None
    ) -> DeclaredInterrupt | None:
        """The Task's one interrupt; a Task has no named points, so ``point`` must be absent."""
        return self.task(actor, log).interrupt if point is None else None

    def order_refusal(
        self, log: LogView, actor: InstanceRef, kind: str, key: str | None
    ) -> tuple[str, str, str] | None:
        """None: the scheduler enters a Task only once its ``needs`` are met (ADR-P15)."""
        return None

    def subagent(self, name: str) -> Subagent | None:
        """None: a workflow definition declares no subagents."""
        return None

    def offer_bound(self, view: StopView, run: str) -> int:
        """Sixteen offers, plus four per instance the run has."""
        state = run_state(view.log, view.tree, run)
        return 16 + 4 * sum(1 for _ in all_instances(state))
