"""A spawned child's Task under the agent controller (ADR-P32 stage 9, the declaration step).

``toy_children`` declares one subagent, ``liner``. These tests read a child's Task back
from a recorded ``child.spawned`` and show what it may never hold, then drive one child
turn through the real kernel: the child's call of ``spawn_subagent`` is refused by the
gate (it is not in the child's Task), records no spawn, and the child goes on working.
Each test writes ``child.spawned`` as the spawn step does (boundary U2); the spawn step
itself is proven in ``tests/integration/test_agent_children.py``.
"""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from aksha.runtime.artifacts.types import WriterId
from aksha.runtime.controllers.agent import AgentController, ControllerRefused, LogPolicy
from aksha.runtime.controllers.children import spawn_name, spawned_fact
from aksha.runtime.loop.turn import run_turn, stop_view
from aksha.runtime.policy.gate import permitted
from aksha.runtime.policy.permissions import ceiling_of
from aksha.runtime.policy.types import StopPolicyNarrowing
from aksha.runtime.tasks.types import InstanceRef
from aksha.runtime.tools.loader_added import SPAWN_TOOL
from tests.support.agent_bench import OWNER, RUN, AgentBench
from tests.support.agents import FIXTURES
from tests.support.loop import Recorder, call, tools_reply

AGENT = "toy_children"
MAIN = InstanceRef(RUN, "main")
CHILD = InstanceRef(RUN, spawn_name(1, 1))


def _copy(tmp: Path) -> Path:
    folder = tmp / "agents" / AGENT
    shutil.copytree(FIXTURES / "agents" / AGENT, folder,
                    ignore=shutil.ignore_patterns("__pycache__"))  # fmt: skip
    return folder


@pytest.fixture
def make(tmp_path: Path) -> Iterator[Any]:
    benches: list[AgentBench] = []

    def build(model: Any | None = None) -> AgentBench:
        n = len(benches)
        model = model if model is not None else Recorder()
        b = AgentBench(tmp_path / f"aksha-{n}.sqlite", _copy(tmp_path / str(n)), model)
        b.start()
        benches.append(b)
        return b

    yield build
    for b in benches:
        b.close()


def _spawn(b: AgentBench, subagent: str = "liner", turn: int = 1, call_: int = 1) -> InstanceRef:
    name = spawn_name(turn, call_)
    fact = spawned_fact(MAIN, name, subagent=subagent, turn=turn, call=call_,
                        first_message="Write the line of note n1.", origin="model")  # fmt: skip
    b.store.append(OWNER, "U2", (fact,))
    return InstanceRef(RUN, name)


# --- the synthesised Task ------------------------------------------------------------------


def test_a_spawned_child_gets_only_its_subagents_tools_and_no_interrupt(make: Any) -> None:
    b = make()
    child = _spawn(b)
    task = b.controller.task(child, b.view())
    assert task.id == child.task_path
    assert task.tools == ("look", "save_artifact")
    assert task.writes == ("line",)
    assert task.interrupt is None and task.brief == "prompts/liner.md"
    offered = [t.name for t in b.loaded.registry.offered(task)]
    assert offered == ["finish", "look", "save_artifact"]
    # main is offered every listed tool, ask and spawn_subagent; a child never spawn_subagent
    main = [t.name for t in b.loaded.registry.offered(b.controller.task(MAIN))]
    assert main == ["ask", "finish", "look", "publish", "save_artifact", SPAWN_TOOL]


def test_an_actor_no_spawn_names_is_unknown(make: Any) -> None:
    """Without a recorded spawn (or a log to read it from) there is no child to scope."""
    b = make()
    with pytest.raises(ControllerRefused) as found:
        b.controller.task(CHILD, b.view())
    assert found.value.code == "actor_unknown"
    _spawn(b)
    with pytest.raises(ControllerRefused) as found:
        b.controller.task(CHILD)
    assert found.value.code == "actor_unknown"
    other = _spawn(b, subagent="board", call_=2)  # a subagent the definition does not declare
    with pytest.raises(ControllerRefused) as found:
        b.controller.task(other, b.view())
    assert found.value.code == "actor_unknown"
    with pytest.raises(ControllerRefused):
        b.controller.task(InstanceRef(RUN, CHILD.task_path, "n1"), b.view())


def test_a_definition_without_subagents_scopes_no_child(make: Any) -> None:
    b = make()
    _spawn(b)
    bare = AgentController(b.agent)
    with pytest.raises(ControllerRefused) as found:
        bare.task(CHILD, b.view())
    assert found.value.code == "actor_unknown"


def test_a_childs_save_goes_to_the_milestones_slot_and_it_has_no_person_point(make: Any) -> None:
    b = make()
    child = _spawn(b)
    assert b.controller.writer(child, f"{AGENT}.line") == WriterId(AGENT, "lines", None)
    assert b.controller.declared_choice(child, None, b.view()) is None
    assert b.controller.declared_choice(MAIN, None) is not None
    view = b.controller.check_view(b.view(), child)
    assert view.instance == child and view.latest("line") is None


def test_only_a_recorded_spawn_makes_an_actor_a_child_with_no_person_point(make: Any) -> None:
    """``declared_choice`` refuses an actor no ``child.spawned`` names, as ``task`` does."""
    b = make()
    for before in (None, b.view()):
        with pytest.raises(ControllerRefused) as found:
            b.controller.declared_choice(CHILD, None, before)
        assert found.value.code == "actor_unknown"
    _spawn(b)
    with pytest.raises(ControllerRefused) as found:
        b.controller.declared_choice(CHILD, None)  # no log to read the spawn from
    assert found.value.code == "actor_unknown"
    assert b.controller.declared_choice(CHILD, None, b.view()) is None


def test_a_childs_levels_are_its_own_log_policy(make: Any) -> None:
    b = make()
    child = _spawn(b)
    levels = b.controller.levels(stop_view(b.setup, RUN), RUN, child)
    (policy,) = levels.group
    assert isinstance(policy, LogPolicy) and policy.instance == child


def test_a_childs_finish_runs_its_gate_milestone_only(make: Any) -> None:
    """``liner``'s gate is ``lines``: met once every note has its line, whatever else."""
    saves = [call("save_artifact", n, kind="line", key=k, content={"line": f"note {k}"})
             for n, k in ((1, "n1"), (2, "n2"))]  # fmt: skip
    b = make(Recorder([tools_reply(*saves)]))
    child = _spawn(b)
    task = b.controller.task(child, b.view())
    assert task.done is not None
    before = task.done(b.controller.check_view(b.view(), child))
    assert not before.ok and before.count == 2
    run_turn(b.setup, b.executor, child, 1)
    owners = {e.payload["writer"]["task_path"] for e in b.events("artifact.saved")}
    assert owners == {"lines"}
    after = task.done(b.controller.check_view(b.view(), child))
    assert after.ok, after.message
    assert not b.controller.stop_gate(b.view(), RUN).ok  # main's gate still wants the rest


# --- spawn_subagent: main's, never a child's ---------------------------------------------


def test_the_gate_lets_main_spawn_and_refuses_spawn_subagent_to_a_child(make: Any) -> None:
    b = make()
    child = _spawn(b)
    assert SPAWN_TOOL in b.loaded.registry.names()
    ceiling, narrowing = ceiling_of(b.agent), StopPolicyNarrowing()
    task = b.controller.task(MAIN, b.view())
    assert permitted(SPAWN_TOOL, b.agent, task, ceiling, narrowing, b.loaded.registry) is None
    task = b.controller.task(child, b.view())
    refused = permitted(SPAWN_TOOL, b.agent, task, ceiling, narrowing, b.loaded.registry)
    assert refused is not None and (refused.code, refused.layer) == ("not_in_task", 3)


def test_a_childs_spawn_call_is_refused_records_no_spawn_and_the_child_continues(
    make: Any,
) -> None:
    """The negative proof of depth 1: a child that calls ``spawn_subagent`` anyway."""
    spawn = call(SPAWN_TOOL, subagent="liner", task="Write the line of note n2.")
    save = call("save_artifact", kind="line", key="n1", content={"line": "note n1"})
    model = Recorder([tools_reply(spawn), tools_reply(save)])
    b = make(model)
    child = _spawn(b)
    first = run_turn(b.setup, b.executor, child, 1)
    assert first.kind not in ("fault", "context_limit", "context_overflow")
    refused = b.completed(f"{child}/t01/c01")
    assert refused["outcome"] == "refused" and refused["tool"] == SPAWN_TOOL
    assert (refused["code"], refused["layer"]) == ("not_in_task", 3)
    assert len(b.events("child.spawned")) == 1  # only the one the test recorded
    second = run_turn(b.setup, b.executor, child, 2)
    assert second.kind not in ("fault", "context_limit", "context_overflow")
    assert model.steps == [f"{child}/t01", f"{child}/t02"]
    shown = str(model.requests[1].messages)
    assert "not_in_task" in shown  # the child was told, and worked on
    (saved,) = b.events("artifact.saved")
    assert saved.instance == child.instance and saved.payload["key"] == "n1"
    assert len(b.events("child.spawned")) == 1
