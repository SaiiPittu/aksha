"""Spawn is a hold (ADR-P32 stage 9, PR 3a): a child runs inside the wake, returns once.

``toy_children`` declares one subagent, ``liner``. ``main``'s first reply calls
``spawn_subagent``; the spawn step commits ``child.spawned`` with its ``step.completed``
(U2). At the next stop decision ``main`` pushes the child instead of taking a turn (the
decision records ``child.started``), the child works in its own window until its gate
passes or a limit ends it, and the decision that pops it records its one
``child.returned`` (U3). ``main`` then continues with the child's result pinned in its
window. A wake that ends with a child open returns it ``abandoned`` with ``run.ended``.

Each proof below fails without the spawn step, the push and the returns:

(a) a kill around the spawn step leaves one ``child.spawned`` and one ``child.started``;
(b) a kill between the child's finish step and its stop decision leaves one return, and
    every recorded decision re-derives;
(c) a person's stop with two open children ends the run with two ``abandoned`` returns
    in the ``run.ended`` transaction;
(d) the child's request holds none of ``main``'s window, and ``main``'s next request
    holds the child's result;
(e) a child that trips the no-progress limit returns ``failed`` and ``main`` goes on.
"""

from __future__ import annotations

import shutil
from collections.abc import Iterator, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from aksha.runtime.cancellation.command import stop
from aksha.runtime.cancellation.ending import honour_stop
from aksha.runtime.controllers.agent import (
    CHECKLIST_HEAD,
    CHILD_RESULT_HEAD,
    AgentController,
)
from aksha.runtime.controllers.children import spawn_name
from aksha.runtime.definitions.subagents import read_briefs
from aksha.runtime.execution.types import StepId
from aksha.runtime.loop import calls
from aksha.runtime.loop.drive import drive_pass
from aksha.runtime.loop.rederive import rederive_decisions
from aksha.runtime.models.types import GenerationRequest, GenerationResult
from aksha.runtime.tasks.types import InstanceRef
from aksha.runtime.tools.loader_added import SPAWN_TOOL
from tests.support.agent_bench import OWNER, REQUEST, RUN, AgentBench, step
from tests.support.agents import FIXTURES
from tests.support.loop import Recorder, call, tools_reply
from tests.support.steps import Crash

AGENT = "toy_children"
MAIN = InstanceRef(RUN, "main")
FIRST = InstanceRef(RUN, spawn_name(1, 1))
SECOND = InstanceRef(RUN, spawn_name(1, 2))
TASK = "Write the lines of notes n1 and n2."
SUMMARY = "Saved the lines of n1 and n2."
BUDGET = {"model_turns": 40, "tool_calls": 40}


def child_step(ref: InstanceRef, turn: int, call_: int | None = None) -> str:
    """``R-0001/sub_t01_c01/tNN`` or ``.../tNN/cMM``."""
    return str(StepId(ref.run, ref.instance, turn=turn, call=call_))


def _spawn(n: int = 1, task: str = TASK) -> Any:
    return call(SPAWN_TOOL, n, subagent="liner", task=task)


def _lines() -> GenerationResult:
    saves = [call("save_artifact", n, kind="line", key=k, content={"line": f"note {k}"})
             for n, k in ((2, "n1"), (3, "n2"))]  # fmt: skip
    return tools_reply(call("look", 1, id="n1"), *saves)


def script(**changes: GenerationResult) -> dict[str, GenerationResult]:
    """``main`` spawns one liner, which saves both lines and finishes; then ``main`` works on."""
    replies = {
        step(1): tools_reply(_spawn()),
        child_step(FIRST, 1): _lines(),
        child_step(FIRST, 2): tools_reply(call("finish", 1, summary=SUMMARY)),
        step(2): tools_reply(
            call("save_artifact", 1, kind="summary", content={"text": "note n1; note n2"})
        ),
        step(3): tools_reply(call("ask", 1, question="Which tone should the summary use?")),
    }
    replies.update(changes)
    return replies


def model(replies: Mapping[str, GenerationResult]) -> Recorder:
    """A fake model that answers each step from ``replies``, keyed by step ID."""

    def rule(request: GenerationRequest) -> GenerationResult:
        if request.step_id not in replies:
            raise AssertionError(f"no scripted reply for {request.step_id}")
        return replies[request.step_id]

    return Recorder(rule=rule)


class CrashAround:
    """The bench's executor, killed once just ``before`` a step runs or just ``after`` it."""

    def __init__(self, inner: Any, *, before: str = "", after: str = "") -> None:
        self.inner, self.before, self.after = inner, before, after

    def step(self, step_id: StepId, *args: Any, **kwargs: Any) -> Any:
        sid = str(step_id)
        if sid == self.before:
            self.before = ""
            raise Crash(f"killed before {sid} committed")
        out = self.inner.step(step_id, *args, **kwargs)
        if sid == self.after:
            self.after = ""
            raise Crash(f"killed after {sid} committed")
        return out

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)


def _copy(tmp: Path) -> Path:
    folder = tmp / "agents" / AGENT
    shutil.copytree(FIXTURES / "agents" / AGENT, folder,
                    ignore=shutil.ignore_patterns("__pycache__"))  # fmt: skip
    return folder


@pytest.fixture
def make(tmp_path: Path) -> Iterator[Any]:
    benches: list[AgentBench] = []

    def build(
        replies: Mapping[str, GenerationResult] | None = None,
        budget: Mapping[str, int] = BUDGET,
    ) -> AgentBench:
        n = len(benches)
        b = AgentBench(tmp_path / f"aksha-{n}.sqlite", _copy(tmp_path / str(n)),
                       model(script() if replies is None else replies))  # fmt: skip
        b.start(budget=budget)
        benches.append(b)
        return b

    yield build
    for b in benches:
        b.close()


def _child_facts(b: AgentBench) -> list[tuple[str, str, Any]]:
    out: list[tuple[str, str, Any]] = []
    for e in b.view().events:
        if e.type.startswith("child."):
            out.append((e.type, str(e.payload["name"]), e.payload.get("outcome")))
    return out


def _requests(b: AgentBench, step_id: str) -> list[str]:
    found = [str(r.messages) for r in b.model.requests if r.step_id == step_id]
    assert found, f"{step_id} was never asked"
    return found


CLEAN = [
    ("child.spawned", FIRST.instance, None),
    ("child.started", FIRST.instance, None),
    ("child.returned", FIRST.instance, "done"),
]


def test_a_spawned_child_runs_before_main_returns_once_and_main_goes_on(make: Any) -> None:
    b = make()
    assert b.drive().state == "held"  # main asked the person, after the child returned
    assert _child_facts(b) == CLEAN
    spawned = b.completed(step(1, 1))
    assert spawned["outcome"] == "ok" and spawned["value"]["child"] == FIRST.instance
    (returned,) = b.events("child.returned")
    assert returned.payload["summary"] == SUMMARY
    assert list(returned.payload["refs"]) == [
        "toy_children.line/n1@v1",
        "toy_children.line/n2@v1",
    ]
    order = [r.step_id for r in b.model.requests]
    assert order == [step(1), child_step(FIRST, 1), child_step(FIRST, 2), step(2), step(3)]
    writers = {e.payload["writer"]["task_path"] for e in b.events("artifact.saved")}
    assert writers == {"lines", "summary"}  # the child's saves are the milestone's slot


# --- (a) a kill during the spawn -------------------------------------------------------------


@pytest.mark.parametrize("where", ["before", "after"])
def test_a_kill_during_the_spawn_leaves_one_spawn_and_one_start(make: Any, where: str) -> None:
    """After the model's reply and before the spawn commits, or just after it commits."""
    clean = make()
    clean.drive()
    b = make()
    b.executor = CrashAround(b.executor, **{where: step(1, 1)})
    with pytest.raises(Crash):
        b.drive()
    assert len(b.events("child.spawned")) == (1 if where == "after" else 0)
    b.restart()
    b.resume()
    assert _child_facts(b) == _child_facts(clean) == CLEAN
    (spawned,) = b.events("child.spawned")
    assert spawned.payload["name"] == FIRST.instance  # named by the call's position only
    assert (spawned.payload["turn"], spawned.payload["call"]) == (1, 1)
    assert [r.walk for r in rederive_decisions(b.setup, RUN) if not r.same] == []


def test_a_spawn_already_recorded_is_answered_from_the_record(make: Any) -> None:
    """A second commit of one spawn writes nothing: the recorded spawn wins."""
    b = make()
    b.drive()
    args = {"subagent": "liner", "task": TASK}
    out = calls._spawned(b.setup, MAIN, StepId(RUN, "main", turn=1, call=1), args, 4_000)
    assert out.outcome == "ok" and out.events == ()
    assert out.value is not None and out.value["child"] == FIRST.instance
    assert len(b.events("child.spawned")) == 1


# --- (b) a kill during the return ------------------------------------------------------------


def test_a_kill_between_the_childs_finish_and_its_decision_returns_once(make: Any) -> None:
    clean = make()
    clean.drive()
    b = make()
    b.executor = CrashAround(b.executor, after=child_step(FIRST, 2, 1))
    with pytest.raises(Crash):
        b.drive()
    assert b.events("child.returned") == []
    b.restart()
    b.resume()
    assert _child_facts(b) == _child_facts(clean) == CLEAN
    for bench in (b, clean):
        found = rederive_decisions(bench.setup, RUN)
        assert found and [r.walk for r in found if not r.same] == []
    popped = (FIRST.instance, "done")
    (decided,) = [e for e in b.events("stop.decided")
                  if popped in map(tuple, e.payload.get("pops") or ())]  # fmt: skip
    (returned,) = b.events("child.returned")
    assert returned.seq < decided.seq  # committed with the decision that popped the child


# --- (c) a person's stop with two children open --------------------------------------------


def test_a_stop_with_two_open_children_returns_both_abandoned_with_run_ended(make: Any) -> None:
    b = make(script(**{step(1): tools_reply(_spawn(1, "Line n1."), _spawn(2, "Line n2."))}))
    assert drive_pass(b.setup, b.executor, RUN) == "running"  # main's first turn authorised
    assert drive_pass(b.setup, b.executor, RUN) == "running"  # main spawned; the first runs
    assert [n for t, n, _ in _child_facts(b) if t == "child.spawned"] == [
        FIRST.instance,
        SECOND.instance,
    ]
    stop(b.store, OWNER, RUN, command_id="cli-1")
    assert b.drive().state == "ended"
    assert b.ended()["outcome"] == "stopped"
    (ended,) = b.events("run.ended")
    returned = b.events("child.returned")
    assert [(e.payload["name"], e.payload["outcome"], e.payload["reason"]) for e in returned] == [
        (FIRST.instance, "abandoned", "stopped"),
        (SECOND.instance, "abandoned", "stopped"),
    ]
    assert [e.seq for e in returned] == [ended.seq - 2, ended.seq - 1]  # one transaction


# --- (d) the child's window is its own --------------------------------------------------------


def test_the_childs_request_holds_none_of_mains_window_and_main_reads_its_result(
    make: Any,
) -> None:
    b = make()
    b.drive()
    instructions = (b.folder / b.agent.instructions).read_text(encoding="utf-8").strip()
    brief = (b.folder / "prompts" / "liner.md").read_text(encoding="utf-8").strip()
    for text in _requests(b, child_step(FIRST, 1)) + _requests(b, child_step(FIRST, 2)):
        assert brief in text and TASK in text
        for main_only in (REQUEST, instructions, "Milestones, checked in code",
                          CHECKLIST_HEAD, "call-spawn_subagent-1"):  # fmt: skip
            assert main_only not in text, main_only
    (child_request,) = [r for r in b.model.requests if r.step_id == child_step(FIRST, 1)]
    assert [t.name for t in child_request.tools] == ["finish", "look", "save_artifact"]
    (before,) = _requests(b, step(1))
    assert CHILD_RESULT_HEAD not in before
    (after,) = _requests(b, step(2))
    assert CHILD_RESULT_HEAD in after and SUMMARY in after and FIRST.instance in after


# --- (e) a child's limit fails the child, never the wake --------------------------------------


def test_a_child_that_trips_no_progress_returns_failed_and_main_goes_on(make: Any) -> None:
    idle = GenerationResult("Thinking about the notes.", (), "text")
    b = make(script(**{child_step(FIRST, n): idle for n in (1, 2, 3)}))
    b.controller = AgentController(b.agent, no_progress_turns=2, subagents=b.loaded.subagents,
                                   briefs=read_briefs(b.folder, b.loaded.subagents))  # fmt: skip
    b.setup = replace(b.setup, controller=b.controller)
    assert b.drive().state == "held"  # main went on and asked the person
    (returned,) = b.events("child.returned")
    assert (returned.payload["outcome"], returned.payload["reason"]) == ("failed", "no_progress")
    assert b.events("run.ended") == []
    (after,) = _requests(b, step(2))
    assert CHILD_RESULT_HEAD in after and '"outcome":"failed"' in after


# --- main never finishes past an open child ---------------------------------------------------


def test_a_reply_that_spawns_and_finishes_runs_the_child_before_any_end(make: Any) -> None:
    both = tools_reply(_spawn(), call("finish", 2, summary="done"))
    b = make(script(**{step(1): both}))
    assert b.drive().state == "held"
    assert _child_facts(b) == CLEAN
    (returned,) = b.events("child.returned")
    assert b.events("run.ended") == []
    assert all(e.seq > returned.seq for e in b.events("interrupt.raised"))


# --- a fan-out with no limit stops on the run budget ------------------------------------------


class Fan(dict[str, GenerationResult]):
    """``main`` spawns three liners a turn; each saves both lines and finishes at once."""

    def __contains__(self, key: object) -> bool:
        return True

    def __getitem__(self, key: str) -> GenerationResult:
        if "/main/" in key:
            return tools_reply(*(_spawn(n, f"Lines, part {n}.") for n in (1, 2, 3)))
        saves = [call("save_artifact", n, kind="line", key=k, content={"line": f"note {k}"})
                 for n, k in ((1, "n1"), (2, "n2"))]  # fmt: skip
        return tools_reply(*saves, call("finish", 3, summary="Saved both lines."))


def test_a_fan_out_with_no_limit_stops_on_the_run_budget(make: Any) -> None:
    """Children spend the wake's budget, nothing runs past it, and a stop abandons the rest.

    Five model turns, less the two the reserve holds for the ``summary`` finalizer: ``main``'s
    turn and two children's spend the three. The second child's calls are then refused
    ``budget_exhausted`` and the run holds on the budget interrupt with two children open.
    """
    b = make(Fan(), budget={"model_turns": 5, "tool_calls": 40})
    assert b.drive().state == "held"  # the budget interrupt: a person grants more or stops
    third = InstanceRef(RUN, spawn_name(1, 3))
    assert b.model.steps == [step(1), child_step(FIRST, 1), child_step(SECOND, 1)]
    (reached,) = b.events("budget.reached")
    payload = reached.payload
    assert (payload["limit"], payload["used"], payload["allowed"]) == ("model_turns", 3, 3)
    assert b.completed(child_step(SECOND, 1, 1))["code"] == "budget_exhausted"
    assert [e.payload["outcome"] for e in b.events("child.returned")] == ["done"]
    stop(b.store, OWNER, RUN, command_id="cli-1")
    assert honour_stop(b.store, OWNER, RUN, "next")  # as the session ends a held run it stops
    assert b.ended()["outcome"] == "stopped"
    assert len(b.model.steps) == 3  # nothing ran past the budget
    returned = [(e.payload["name"], e.payload["outcome"], e.payload.get("reason"))
                for e in b.events("child.returned")]  # fmt: skip
    assert returned == [
        (FIRST.instance, "done", None),
        (SECOND.instance, "abandoned", "stopped"),
        (third.instance, "abandoned", "stopped"),
    ]
