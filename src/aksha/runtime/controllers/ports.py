"""The controller port (ADR-P32 D6): the one Protocol both controllers implement.

A controller reads only the log and the definition and writes nothing (D3, D13): the
kernel records every decision and runs the one step it allows. The protocol is internal
in version 1; an author names a controller in the definition and never implements one.

Stages 1 and 2 built the first eleven methods; stage 7 adds the questions the agent
controller made necessary, each answered by the workflow controller with the call the kernel
made by name before: a kind's full name (``full_kind``), an actor's key source (``key_source``),
the listed-keys refusal (``listed_key_refusal``), the versions an actor's declared reads
name (``declared_reads``), the view an approval body is built from at the request
(``approval_view``) and the evaluation's offer bound (``offer_bound``). Named person
points (T10) add ``declared_choice``, the point an ``ask`` raises at; order rules (D18) add
``order_refusal``, the refusal of a save its prerequisites do not allow yet; child logs
(stage 9) add ``subagent``, the declared subagent a ``spawn_subagent`` call names;
``on_wake`` arrives with wakes (stage 8).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Literal, Protocol

if TYPE_CHECKING:
    from aksha.runtime.artifacts.ports import BlobStore
    from aksha.runtime.artifacts.types import ArtifactKind, ArtifactVersion, WriterId
    from aksha.runtime.context.assembly import Frame
    from aksha.runtime.context.types import AssemblyInputs, ContextPolicy
    from aksha.runtime.controllers.types import Ending, Levels
    from aksha.runtime.definitions.subagents import Subagent
    from aksha.runtime.interrupts.types import DeclaredInterrupt
    from aksha.runtime.projections.view import LogView
    from aksha.runtime.stop_policy.types import StopView
    from aksha.runtime.tasks.tree import CompiledTree
    from aksha.runtime.tasks.types import InstanceRef, KeySource, Task
    from aksha.runtime.tasks.view import TaskView

ControllerKind = Literal["workflow", "agent"]
"""The two controllers (ADR-P32 D2); there is no third ``hybrid`` value."""


class Controller(Protocol):
    """What decides a log's next step (module doc). Pure: no store, clock, model or chance."""

    @property
    def kind(self) -> ControllerKind:
        """Which controller this is (recorded on each wake's ``run.started`` from stage 4)."""
        ...

    @property
    def tree(self) -> CompiledTree:
        """The Task tree the readers not yet routed through the controller still read."""
        ...

    def levels(
        self, view: StopView, run: str, actor: InstanceRef | None, *, pushed: bool = False
    ) -> Levels:
        """The stop-policy levels for ``actor`` of ``run`` (kernel sites 1 and 2).

        ``pushed`` asks, for an actor a level pushed, whether it is entered or offered
        ``next``; the answer is ``Levels.entering``.
        """
        ...

    def task(self, actor: InstanceRef, log: LogView | None = None) -> Task:
        """What ``actor`` may do: the ``Task`` the gate, the registry and the limits read.

        ``log`` is read only for an actor the definition does not name, such as a
        subagent the agent controller scopes by its recorded spawn (ADR-P32 stage 9).
        """
        ...

    def writer(self, actor: InstanceRef, kind: str) -> WriterId:
        """The slot owner when ``actor`` saves full kind ``kind``."""
        ...

    def check_view(self, log: LogView, actor: InstanceRef) -> TaskView:
        """The view ``actor``'s checks and declared choices read."""
        ...

    def answer_kinds(self) -> frozenset[str]:
        """The full kind names only the runtime saves, from a person's answer (ADR-P04)."""
        ...

    def finalizers(self) -> tuple[str, ...]:
        """The finalizers the shared budget reserve is held for (kernel site 5, ADR-P24 D5)."""
        ...

    def ending(self, view: StopView, run: str) -> Ending:
        """The blockers and unknowns of a partial or blocked ``run`` (kernel site 6)."""
        ...

    def turns_used(self, log: LogView, run: str, instance: str) -> int:
        """Model turns already charged to ``instance``; a CONTINUE records one more (site 7)."""
        ...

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
        """The controller's part of ``actor``'s window for ``turn``; the runtime adds the rest."""
        ...

    def full_kind(self, name: str) -> str:
        """A kind's full name as this definition wrote it: ``line`` is ``<agent>.line``."""
        ...

    def key_source(self, actor: InstanceRef) -> KeySource | None:
        """The key source ``actor``'s key comes from, or None for an un-keyed actor."""
        ...

    def listed_key_refusal(self, kind: str, content: Mapping[str, Any]) -> tuple[str, str] | None:
        """``(pointer, message)`` when ``content`` of full kind ``kind`` lists an unusable key."""
        ...

    def declared_reads(
        self, log: LogView, actor: InstanceRef, *, blobs: BlobStore | None = None
    ) -> tuple[ArtifactVersion, ...]:
        """The current versions ``actor``'s declared reads name: what a choice is drawn from."""
        ...

    def approval_view(self, log: LogView, actor: InstanceRef) -> Any:
        """The view an approval rule's ``facts`` read when ``actor`` requests an action."""
        ...

    def offer_bound(self, view: StopView, run: str) -> int:
        """More offers than one stop evaluation of ``run`` can need: a bound on a bug."""
        ...

    def declared_choice(
        self, actor: InstanceRef, point: str | None, log: LogView | None = None
    ) -> DeclaredInterrupt | None:
        """The person point ``actor``'s ``ask`` raises at, by ``point`` name when it has several.

        None when ``point`` names no point of ``actor`` (or is missing where one is needed).
        ``log`` is read as :meth:`task` reads it, for an actor the definition does not name.
        """
        ...

    def order_refusal(
        self, log: LogView, actor: InstanceRef, kind: str, key: str | None
    ) -> tuple[str, str, str] | None:
        """``(code, pointer, message)`` when ``actor`` may not save kind ``kind`` at ``key`` yet.

        A pure function of ``log`` (D18): the save path asks it before the store saves.
        None when the order allows the save.
        """
        ...

    def subagent(self, name: str) -> Subagent | None:
        """The subagent ``name`` a ``spawn_subagent`` call names (ADR-P32 stage 9), or None.

        Only an agent-controller definition that declares ``SUBAGENTS`` has any.
        """
        ...
