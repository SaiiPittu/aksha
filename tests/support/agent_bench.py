"""A bench for agent-controller runs (ADR-P32 stage 7): the agent-style toy on a SQLite store.

The toy_agent fixture is copied into a temporary folder and loaded as the loader loads any
agent; its run goes through the real kernel (``loop.drive``) with an ``AgentController``,
an outbox worker over a ledgered ``toy.board`` and a fake clock. The model is the toy's
own deterministic fake (``fakes.py``) unless a test passes another.

``AgentBench.restart`` closes the store and opens it again with a fresh executor and
outbox worker, as a new process after a kill would; the ledger is the outside system and
survives the restart.
"""

from __future__ import annotations

import importlib.util
import shutil
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

from aksha.adapters.clock.fake import FakeClock
from aksha.adapters.storage.sqlite import open_store
from aksha.runtime.artifacts.store import ArtifactStore
from aksha.runtime.controllers.agent import AgentController
from aksha.runtime.definitions.loader import LoadedDefinition, load_agents
from aksha.runtime.definitions.subagents import read_briefs
from aksha.runtime.events.envelope import Event, NewEvent
from aksha.runtime.execution.executor import StepExecutor
from aksha.runtime.execution.recovery import resume_owner
from aksha.runtime.interrupts.approvals import ApprovalTool, approval_authority, approvals
from aksha.runtime.interrupts.commands import answer, approve
from aksha.runtime.loop.drive import LoopDriver, drive
from aksha.runtime.loop.types import DriveResult, LoopSetup
from aksha.runtime.models.routing import bind_aliases
from aksha.runtime.outbox.worker import OutboxWorker
from aksha.runtime.projections.view import LogView, load_view
from aksha.runtime.storage.ports import EventStore
from aksha.runtime.tasks.keys import keys_listed_fact
from aksha.runtime.tasks.types import InstanceRef
from tests.support.agents import FIXTURES
from tests.support.events import START
from tests.support.systems import Ledger

OWNER = "o"
RUN = "R-0001"
AGENT = "toy_agent"
NOTES = ("n1", "n2")
REQUEST = "Summarise the notes: n1, n2."
MAIN_T = f"{RUN}/main/t"


def copy_toy_agent(tmp: Path) -> Path:
    """Copy the toy_agent fixture into ``tmp/agents/toy_agent`` and return the folder."""
    folder = tmp / "agents" / AGENT
    shutil.copytree(FIXTURES / "agents" / AGENT, folder,
                    ignore=shutil.ignore_patterns("__pycache__"))  # fmt: skip
    return folder


def toy_fake(folder: Path) -> Any:
    """A fresh instance of the toy_agent's own fake model, loaded from its ``fakes.py``."""
    spec = importlib.util.spec_from_file_location(f"{AGENT}_fakes_{id(folder)}",
                                                  folder / "fakes.py")  # fmt: skip
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.ToyAgentPolicy()


def step(turn: int, call: int | None = None) -> str:
    """``R-0001/main/tNN`` or ``R-0001/main/tNN/cMM``."""
    base = f"{MAIN_T}{turn:02d}"
    return base if call is None else f"{base}/c{call:02d}"


class AgentBench:
    """One owner's SQLite store, the loaded toy_agent and the loop's setup over them.

    ``folder`` may hold another agent-style toy with a ``publish`` tool (``toy_children``):
    the run is started under the loaded agent's own name.
    """

    def __init__(self, path: Path, folder: Path, model: Any | None = None) -> None:
        self.path = path
        self.folder = folder
        self.clock = FakeClock(START)
        (self.loaded,) = load_agents([folder], [])
        self.controller = AgentController(
            self.loaded.agent,
            subagents=self.loaded.subagents,
            briefs=read_briefs(folder, self.loaded.subagents),
        )
        self.model = model if model is not None else toy_fake(folder)
        self.board = Ledger("toy.board")
        self.store: EventStore = open_store(path, self.clock, writer=True)
        self.setup = self._setup(self.store)
        self.executor = self._executor(self.store)

    @property
    def agent(self) -> Any:
        return self.loaded.agent

    def _setup(self, store: EventStore) -> LoopSetup:
        loaded: LoadedDefinition = self.loaded
        table = bind_aliases(loaded.model_aliases.values(), "fake", {"generate": self.model})
        return LoopSetup(
            store=store,
            owner=OWNER,
            agent=loaded.agent,
            tree=self.controller.tree,
            registry=loaded.registry,
            table=table,
            instructions=(self.folder / loaded.agent.instructions).read_text(encoding="utf-8"),
            request=REQUEST,
            artifacts=ArtifactStore(loaded.kinds),
            kinds=loaded.kinds,
            definition_hash=loaded.definition_hash,
            controller=self.controller,
        )

    def _executor(self, store: EventStore) -> StepExecutor:
        spec = self.loaded.registry.get("publish").spec
        # The delivery re-check rebuilds the body through the controller's approval view,
        # as the loop's request does and as the session's outbox worker does.
        main = InstanceRef(RUN, "main")
        tool = ApprovalTool(spec, view_of=lambda log: self.controller.approval_view(log, main))
        authority = approval_authority({"publish": tool}, lambda entry: self.loaded.definition_hash)
        self.worker = OutboxWorker(store, OWNER, self.clock, {"toy.board": self.board},
                                   authority=authority)  # fmt: skip
        return StepExecutor(store, OWNER, self.clock, outbox=self.worker)

    def start(self, *, budget: Mapping[str, int] | None = None) -> None:
        """``run.started`` for the toy_agent, then the notes' keys as the source lists them."""
        payload: dict[str, Any] = {
            "agent": self.agent.name, "cause": "request",
            "definition_hash": self.loaded.definition_hash,
            "budget": dict(budget) if budget is not None else self.agent.budget.as_payload(),
        }  # fmt: skip
        self.store.append(OWNER, "U1", (NewEvent("run.started", payload, run=RUN),))
        self.store.append(OWNER, "U8", (keys_listed_fact("notes", NOTES),))

    def drive(self) -> DriveResult:
        return drive(self.setup, self.executor, RUN)

    def restart(self, **changes: Any) -> None:
        """A new process: the store opened again, a fresh executor and outbox worker."""
        self.store.close()
        self.store = open_store(self.path, self.clock, writer=True)
        self.setup = replace(self._setup(self.store), **changes)
        self.executor = self._executor(self.store)

    def resume(self) -> tuple[str, ...]:
        """Recovery's resume of the owner's in-flight runs, through the loop's driver."""
        return resume_owner(
            self.store, OWNER, LoopDriver(self.setup), clock=self.clock,
            loaded={self.agent.name: self.loaded.definition_hash or ""}, outbox=self.worker,
        )  # fmt: skip

    def answer_tone(self, tone: str = "plain") -> None:
        """The person answers the open choice of tone."""
        (raised,) = [e for e in self.events("interrupt.raised") if e.payload["kind"] == "choice"]
        answer(self.store, OWNER, str(raised.payload["interrupt"]), by="person", text=tone)

    def approve_open(self) -> str:
        """The person approves the one requested approval; returns its ID."""
        (open_,) = [a for a in approvals(self.view()).values() if a.state == "requested"]
        approve(self.store, OWNER, open_.approval_id, open_.signature, by="reviewer")
        return open_.approval_id

    def view(self) -> LogView:
        return load_view(self.store, OWNER)

    def events(self, type_: str | None = None) -> list[Event]:
        return [e for e in self.view().events if type_ is None or e.type == type_]

    def completed(self, step_id: str) -> Mapping[str, Any]:
        found = self.store.by_dedup_key(OWNER, f"sdone:{step_id}")
        assert found is not None, f"{step_id} has no step.completed"
        return found.payload

    def ended(self) -> Mapping[str, Any]:
        (end,) = self.events("run.ended")
        return end.payload

    def saved(self) -> dict[tuple[str, str | None], Any]:
        """The current content of every slot, by ``(kind, key)``."""
        out: dict[tuple[str, str | None], Any] = {}
        for e in self.events("artifact.saved"):
            out[(str(e.payload["kind"]), e.payload.get("key"))] = e.payload.get("version")
        return out

    def close(self) -> None:
        self.store.close()
