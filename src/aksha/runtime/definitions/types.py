"""Declared values: ``Agent``, ``Milestone``, ``Extension`` and ``Projection`` (ADR-P20, ADR-P32).

An agent definition is one frozen ``Agent`` value; an extension is one frozen
``Extension`` value. Both are data the loader inspects. Neither can register a hook: the
only callables they carry are pure checks, reducers and tool bodies, which the runtime
calls through the interface that kind of thing already has (D3).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from aksha.runtime.artifacts.types import ArtifactKind, RelationKind
from aksha.runtime.budgets.types import Budget, Limits
from aksha.runtime.context.types import ContextPolicy
from aksha.runtime.egress.types import EgressPolicy
from aksha.runtime.events.catalogue import EventTypeSpec
from aksha.runtime.interrupts.types import DeclaredInterrupt
from aksha.runtime.invalidation.keying import DEFAULT_KEYS, InvalidationKeys
from aksha.runtime.invalidation.modes import DEFAULT_MODE, InvalidationMode
from aksha.runtime.invalidation.types import VersionedSourceSpec
from aksha.runtime.models.types import ModelAdapterSpec, ModelAlias
from aksha.runtime.outbox.types import SystemOfRecordSpec
from aksha.runtime.projections.ports import Reducer
from aksha.runtime.sandbox.types import EnvironmentSpec, SandboxBackendSpec
from aksha.runtime.stop_policy.types import StopPolicyOptIn
from aksha.runtime.tasks.types import Check, KeySource, Task
from aksha.runtime.tools.types import ToolDecl, ToolUse


@dataclass(frozen=True)
class Projection:
    """A read view an extension contributes, built by a reducer over the event store.

    ``name`` is local; the loader namespaces it (``ext.name``). ``reducer`` is an ADR-P01
    ``Reducer``, so it declares the event types it reads and is pure.
    """

    name: str
    reducer: Reducer[Any]

    @property
    def event_types(self) -> frozenset[str]:
        """The only event types the reducer is given."""
        return self.reducer.reads


@dataclass(frozen=True)
class Extension:
    """A package's declared contributions. ``version`` is informative; the hash uses file hashes.

    ``event_types`` are the extension's own event types (ADR-P01 D4). Each is named
    ``<extension>.<past participle>`` and names the extension as its writer; the loader
    registers them in the catalogue, and no core reducer reads them.
    """

    name: str
    version: str
    requires_api: str
    tools: tuple[ToolDecl, ...] = ()
    artifacts: tuple[ArtifactKind, ...] = ()
    relations: tuple[RelationKind, ...] = ()
    projections: tuple[Projection, ...] = ()
    tasks: tuple[Task, ...] = ()
    sandbox_backends: tuple[SandboxBackendSpec, ...] = ()
    model_adapters: tuple[ModelAdapterSpec, ...] = ()
    sources: tuple[VersionedSourceSpec, ...] = ()
    systems: tuple[SystemOfRecordSpec, ...] = ()
    environments: tuple[EnvironmentSpec, ...] = ()
    egress: tuple[EgressPolicy, ...] = ()
    event_types: tuple[EventTypeSpec, ...] = ()


ControllerKind = Literal["workflow", "agent"]
"""What decides a log's next step (ADR-P32 D2): the Task tree's scheduler, or the model."""

CONTROLLERS: tuple[ControllerKind, ...] = ("workflow", "agent")
"""Every controller a definition may name; ``workflow`` is the permanent default (D16)."""

DEFAULT_CONTROLLER: ControllerKind = "workflow"


@dataclass(frozen=True)
class Milestone:
    """A named output with a code check: the contract part of a Task (ADR-P32 D15).

    ``name`` is local and also the slot owner of the kinds it ``writes`` under the agent
    controller. ``check`` is a completion check, the same function a Task's ``done=``
    names; it decides from saved outputs, never from a step. ``for_each`` runs one check
    per key, as ``Task.per`` does. ``after`` is an order: the workflow controller's
    scheduler enforces it (as ``Task.needs``), and the agent controller refuses a save of
    the milestone's kinds until it is met (``requires_unmet``, ADR-P32 D18). ``asks`` is a
    person point named after the milestone. ``on_item_blocked``, ``finalizer`` and
    ``required`` mean what ``Task.on_child_blocked`` and ``Task.finalizer`` mean, and whether
    ``finish`` runs the check. Under the workflow controller milestones are derived from
    the Tasks (``definitions.contract.milestones_of``); under the agent controller they are
    declared, and the loader checks them (``definitions.milestone_checks``).
    """

    name: str
    writes: tuple[str, ...]
    check: Check
    for_each: KeySource | None = None
    after: tuple[str, ...] = ()
    asks: DeclaredInterrupt | None = None
    on_item_blocked: Literal["block", "partial"] = "block"
    finalizer: bool = False
    required: bool = True


@dataclass(frozen=True)
class Agent:
    """One agent definition: purpose, instructions, Task tree, tools, kinds and opt-ins.

    Names of kinds, relations, aliases and own tools are local; the loader prefixes
    ``name``. ``instructions`` and every ``Task.brief`` are paths of prompt files inside the
    agent folder, read and hashed by the loader. ``tools`` lists the agent's own tools as
    ``ToolDecl`` and names other tools (loader-added, ``ext.tool``) as ``ToolUse``.
    ``concurrency`` is how many Task instances the scheduler runs at once; v1 accepts only
    1 (ADR-P15 D5, ``concurrency_unsupported``). ``invalidation`` is how much of
    invalidation the agent's runs get (decision 38, ``invalidation.modes``): ``off`` (the
    default), ``edit_guard``, ``notify`` or ``rebuild``; the loader refuses any other
    value (``invalidation_unknown``) and hashes the mode into the definition.
    ``invalidation_keys`` is what the agent's saved versions are keyed on (ADR-P05 M2,
    ``invalidation.keying``): ``reads`` (the default: every read is a dependency) or
    ``citations`` (the cited spans, scoped claims and definitions a version rests on are
    strong dependencies, every other read weak); the loader refuses any other value
    (``invalidation_keys_unknown``) and hashes it into the definition.
    ``reuse`` is whether a later run may reuse an earlier run's versions by writer key
    when their recorded inputs still hold (ADR-P04 R1, ``tasks.reuse``); ``off`` makes
    every run recompute (``reuse_unknown`` for any other value).
    ``controller`` names what decides the agent's next step (ADR-P32 D16): ``workflow``,
    the permanent default, walks ``tasks``; ``agent`` lets the model decide, against the
    declared ``milestones``, and declares no Tasks. The loader refuses any other value
    (``controller_unknown``) and hashes the controller only when it is not ``workflow``, so
    a definition that does not set it keeps its hash. A workflow definition declares no
    ``milestones``: its milestones are derived from its Tasks.
    """

    name: str
    purpose: str
    instructions: str
    reads: tuple[str, ...]
    artifacts: tuple[ArtifactKind, ...]
    relations: tuple[RelationKind, ...] = ()
    tasks: tuple[Task, ...] = ()
    tools: tuple[ToolUse | ToolDecl, ...] = ()
    stop_policies: tuple[StopPolicyOptIn, ...] = ()
    completion: tuple[Check, ...] = ()
    model_aliases: tuple[ModelAlias, ...] = ()
    budget: Budget | None = None
    limits: Limits | None = None
    context_policy: ContextPolicy | None = None
    sources: tuple[VersionedSourceSpec, ...] = ()
    fakes: str = "fakes"
    phrases: str | None = "phrases.json"
    extensions: tuple[str, ...] = ()
    requires_api: str = ">=3.0,<4"
    concurrency: int = 1
    invalidation: InvalidationMode = DEFAULT_MODE
    invalidation_keys: InvalidationKeys = DEFAULT_KEYS
    reuse: Literal["on", "off"] = "on"
    controller: ControllerKind = DEFAULT_CONTROLLER
    milestones: tuple[Milestone, ...] = ()
