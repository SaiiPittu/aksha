"""The child readers (ADR-P32 stage 9): pure functions of the recorded ``child.*`` facts.

Each test writes a synthetic log through the real store (so every fact passes the
catalogue) and reads it back. Nothing in the runtime writes these facts yet.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from aksha.runtime.controllers.children import (
    ABANDONED_SUMMARY,
    ChildResult,
    abandoned_facts,
    child,
    child_result,
    children,
    input_hash,
    is_child,
    is_sealed,
    open_children,
    returned_fact,
    spawn_name,
    spawned_fact,
    started_fact,
)
from aksha.runtime.events.envelope import NewEvent
from aksha.runtime.execution.types import StepId, is_reserved_segment
from aksha.runtime.storage.errors import AlreadyRecorded
from aksha.runtime.tasks.types import InstanceRef
from tests.support.invalidation import OWNER, Bench

RUN = "R-0001"
MAIN = InstanceRef(RUN, "main")


@pytest.fixture
def bench(tmp_path: Path) -> Iterator[Bench]:
    b = Bench(tmp_path)
    b.start(RUN)
    yield b
    b.close()


def _spawn(b: Bench, turn: int, call: int, parent: InstanceRef = MAIN, **kw: str) -> InstanceRef:
    name = spawn_name(turn, call)
    fact = spawned_fact(
        parent, name, subagent=kw.get("subagent", "board"), turn=turn, call=call,
        first_message=kw.get("message", f"task {turn}.{call}"), origin="model",
    )  # fmt: skip
    b.store.append(OWNER, "U2", (fact,))
    return InstanceRef(parent.run, name)


def _commit(b: Bench, *events: NewEvent) -> None:
    b.store.append(OWNER, "U3", events)


def test_a_spawn_is_named_by_its_call_position_alone() -> None:
    assert spawn_name(3, 1) == "sub_t03_c01"
    assert spawn_name(12, 2) == "sub_t12_c02"
    assert spawn_name(104, 11) == "sub_t104_c11"
    # A name is one instance segment the step-ID grammar prints and parses back, and its
    # turn steps never collide with main's: the replay step key keeps the instance.
    for name in ("sub_t03_c01", "sub_t104_c11"):
        assert not is_reserved_segment(name)
        assert str(StepId(RUN, name, turn=1)) == f"{RUN}/{name}/t01"
    with pytest.raises(ValueError):
        spawn_name(0, 1)
    with pytest.raises(ValueError):
        spawn_name(1, 0)


def test_the_spawn_fact_records_where_and_what(bench: Bench) -> None:
    ref = _spawn(bench, 3, 1, message="Decide round 1.")
    (found,) = children(bench.view(), RUN)
    assert found.ref == ref == InstanceRef(RUN, "sub_t03_c01")
    assert (found.parent, found.subagent, found.controller) == ("main", "board", "agent")
    assert (found.turn, found.call, found.origin) == (3, 1, "model")
    assert found.input_hash == input_hash("Decide round 1.")
    assert found.started_seq is None and found.returned is None and not found.sealed
    (event,) = [e for e in bench.events() if e.type == "child.spawned"]
    assert (event.run, event.instance, event.payload["run"]) == (RUN, "main", RUN)


def test_open_children_drops_a_returned_child_and_keeps_call_order(bench: Bench) -> None:
    second = _spawn(bench, 3, 2)
    first = _spawn(bench, 3, 1)
    later = _spawn(bench, 5, 1)
    view = bench.view()
    assert [c.ref for c in open_children(view, RUN, "main")] == [first, second, later]
    _commit(bench, started_fact(first))
    _commit(bench, returned_fact(first, "done", refs=["board/v1"], summary="round 1"))
    view = bench.view()
    assert [c.ref for c in open_children(view, RUN, "main")] == [second, later]
    assert [c.ref for c in children(view, RUN)] == [first, second, later]
    assert open_children(view, RUN, "sub_t03_c02") == ()


def test_child_result_carries_outcome_refs_and_summary(bench: Bench) -> None:
    ref = _spawn(bench, 3, 1)
    assert child_result(bench.view(), ref) is None
    _commit(bench, started_fact(ref))
    assert child_result(bench.view(), ref) is None
    _commit(bench, returned_fact(ref, "done", refs=["directive/v2", "round/v1"],
                                 summary="Round 1: C1 and C3 go deep."))  # fmt: skip
    result = child_result(bench.view(), ref)
    assert result == ChildResult(
        "sub_t03_c01", "board", "done", ("directive/v2", "round/v1"), "Round 1: C1 and C3 go deep."
    )
    assert result is not None and result.as_json() == {
        "child": "sub_t03_c01", "subagent": "board", "outcome": "done",
        "refs": ["directive/v2", "round/v1"], "summary": "Round 1: C1 and C3 go deep.",
    }  # fmt: skip


def test_a_needs_input_result_carries_the_question_for_the_parent(bench: Bench) -> None:
    ref = _spawn(bench, 2, 1)
    _commit(bench, returned_fact(ref, "needs_input", summary="", question="Which date?"))
    result = child_result(bench.view(), ref)
    assert result is not None
    assert (result.outcome, result.question) == ("needs_input", "Which date?")
    assert result.as_json()["question"] == "Which date?"


def test_a_returned_child_is_sealed_and_other_instances_are_not(bench: Bench) -> None:
    ref = _spawn(bench, 3, 1)
    view = bench.view()
    assert is_child(view, ref) and not is_sealed(view, ref)
    assert not is_child(view, MAIN) and not is_sealed(view, MAIN)
    assert child(view, InstanceRef("R-0002", ref.instance)) is None
    _commit(bench, returned_fact(ref, "failed", summary="", reason="no_progress"))
    view = bench.view()
    assert is_sealed(view, ref)
    found = child(view, ref)
    assert found is not None and found.returned is not None
    assert (found.returned.outcome, found.returned.reason) == ("failed", "no_progress")


def test_abandoned_facts_return_every_open_child_once_with_the_run_end(bench: Bench) -> None:
    done = _spawn(bench, 3, 1)
    open_a = _spawn(bench, 3, 2)
    open_b = _spawn(bench, 4, 1)
    _commit(bench, returned_fact(done, "done", summary="ok"))
    facts = abandoned_facts(bench.view(), RUN, "stopped")
    assert [f.instance for f in facts] == [open_a.instance, open_b.instance]
    ended = NewEvent("run.ended", {"outcome": "stopped", "reason": "stopped"}, run=RUN)
    _commit(bench, *facts, ended)
    view = bench.view()
    assert open_children(view, RUN, "main") == ()
    for ref in (open_a, open_b):
        result = child_result(view, ref)
        assert result is not None
        assert (result.outcome, result.summary, result.reason) == (
            "abandoned", ABANDONED_SUMMARY, "stopped",
        )  # fmt: skip
    assert abandoned_facts(view, RUN, "stopped") == ()
    with pytest.raises(AlreadyRecorded):  # a second end path finds the first return
        _commit(bench, returned_fact(open_a, "abandoned", reason="restart_limit"))


def test_the_readers_see_only_their_run_and_the_log_as_it_stood(bench: Bench) -> None:
    ref = _spawn(bench, 3, 1)
    bench.start("R-0002")
    other = _spawn(bench, 3, 1, parent=InstanceRef("R-0002", "main"))
    assert other.instance == ref.instance
    _commit(bench, returned_fact(other, "done"))
    view = bench.view()
    assert [c.ref for c in open_children(view, RUN, "main")] == [ref]
    assert open_children(view, "R-0002", "main") == ()
    _commit(bench, returned_fact(ref, "done"))
    after = bench.view()
    before = after.upto(view.seq_read)
    assert [c.ref for c in open_children(before, RUN, "main")] == [ref]
    assert open_children(after, RUN, "main") == ()


def test_a_return_with_no_recorded_spawn_names_no_child(bench: Bench) -> None:
    stray = InstanceRef(RUN, "sub_t09_c01")
    _commit(bench, returned_fact(stray, "done"))
    view = bench.view()
    assert children(view, RUN) == () and not is_child(view, stray)
    assert child_result(view, stray) is None
