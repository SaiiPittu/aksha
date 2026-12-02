"""The ``child.*`` event types (ADR-P32 stage 9, T6): closed shapes, one writer, dedup keys.

A child is spawned, started and returned once per run and name: a second fact under the
same key is refused ``AlreadyRecorded`` by the store's unique index, whatever its payload,
so a re-run spawn step or a second return path can never record a second child or a second
return. The schemas are closed: an ``open`` outcome (a child never outlives its wake, T2)
or a field the shape does not name is refused.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from aksha.runtime.events.catalogue import (
    CHILD_RETURNED,
    CHILD_SPAWNED,
    CHILD_STARTED,
    CORE_EVENT_TYPES,
)
from aksha.runtime.events.envelope import NewEvent
from aksha.runtime.events.errors import BoundaryNotAllowed, PayloadInvalid
from aksha.runtime.storage.errors import AlreadyRecorded
from tests.support.invalidation import OWNER, Bench

RUN = "R-0001"
HASH = "sha256:" + "0" * 64


@pytest.fixture
def bench(tmp_path: Path) -> Iterator[Bench]:
    b = Bench(tmp_path)
    b.start(RUN)
    yield b
    b.close()


def _spawned(name: str = "sub_t03_c01", run: str = RUN, **kw: Any) -> NewEvent:
    payload: dict[str, Any] = {
        "name": name, "parent": "main", "run": run, "subagent": "board",
        "controller": "agent", "turn": 3, "call": 1, "input_hash": HASH, "origin": "model",
    }  # fmt: skip
    payload.update(kw)
    return NewEvent("child.spawned", payload, run=run, instance="main")


def _started(name: str = "sub_t03_c01", run: str = RUN) -> NewEvent:
    return NewEvent("child.started", {"name": name}, run=run, instance=name)


def _returned(name: str = "sub_t03_c01", run: str = RUN, **kw: Any) -> NewEvent:
    payload: dict[str, Any] = {"name": name, "outcome": "done", "refs": [], "summary": ""}
    payload.update(kw)
    return NewEvent("child.returned", payload, run=run, instance=name)


def test_the_three_types_are_core_with_their_writer_boundary_and_key() -> None:
    by_name = {s.name: s for s in CORE_EVENT_TYPES}
    assert by_name["child.spawned"] is CHILD_SPAWNED
    assert by_name["child.started"] is CHILD_STARTED
    assert by_name["child.returned"] is CHILD_RETURNED
    assert (CHILD_SPAWNED.writer, CHILD_SPAWNED.boundaries) == ("execution", frozenset({"U2"}))
    assert (CHILD_STARTED.writer, CHILD_STARTED.boundaries) == ("stop_policy", frozenset({"U3"}))
    assert (CHILD_RETURNED.writer, CHILD_RETURNED.boundaries) == ("stop_policy", frozenset({"U3"}))
    assert CHILD_SPAWNED.dedup_key == "spawn:{run}/{name}"
    assert CHILD_STARTED.dedup_key == "cstart:{run}/{name}"
    assert CHILD_RETURNED.dedup_key == "creturn:{run}/{name}"
    for spec in (CHILD_SPAWNED, CHILD_STARTED, CHILD_RETURNED):
        assert spec.schema["additionalProperties"] is False


def test_a_second_spawn_of_the_same_name_in_the_run_is_already_recorded(bench: Bench) -> None:
    stored = bench.store.append(OWNER, "U2", (_spawned(),))
    assert stored[0].dedup_key == "spawn:R-0001/sub_t03_c01"
    with pytest.raises(AlreadyRecorded):
        bench.store.append(OWNER, "U2", (_spawned(),))
    # The key is the name in the run, not the payload: a re-run with other details is the
    # same spawn, and is refused just the same.
    with pytest.raises(AlreadyRecorded):
        bench.store.append(OWNER, "U2", (_spawned(subagent="other", origin="code"),))
    bench.store.append(OWNER, "U2", (_spawned("sub_t03_c02", call=2),))
    bench.start("R-0002")
    bench.store.append(OWNER, "U2", (_spawned(run="R-0002"),))
    assert bench.types().count("child.spawned") == 3


def test_a_child_starts_once_and_returns_once(bench: Bench) -> None:
    bench.store.append(OWNER, "U2", (_spawned(),))
    bench.store.append(OWNER, "U3", (_started(),))
    with pytest.raises(AlreadyRecorded):
        bench.store.append(OWNER, "U3", (_started(),))
    bench.store.append(OWNER, "U3", (_returned(refs=["board/v1"], summary="one round"),))
    # A second return path (the wake ending) finds the first return: one return per child.
    with pytest.raises(AlreadyRecorded):
        bench.store.append(OWNER, "U3", (_returned(outcome="abandoned", reason="stopped"),))
    assert bench.types().count("child.returned") == 1


def test_a_return_that_lands_with_run_ended_commits_both_or_neither(bench: Bench) -> None:
    bench.store.append(OWNER, "U2", (_spawned(),))
    bench.store.append(OWNER, "U3", (_returned(),))
    ended = NewEvent("run.ended", {"outcome": "stopped", "reason": "stopped"}, run=RUN)
    with pytest.raises(AlreadyRecorded):
        bench.store.append(OWNER, "U3", (_returned(outcome="abandoned"), ended))
    assert "run.ended" not in bench.types()


@pytest.mark.parametrize(
    ("event", "path"),
    [
        (_returned(outcome="open"), "$.outcome"),
        (_returned(outcome="complete"), "$.outcome"),
        (_returned(extra=1), "$"),
        (_returned(outcome="needs_input"), "$"),
        (_returned(question="which one?"), "$"),
        (_spawned(extra=1), "$"),
        (_spawned(controller="workflow"), "$.controller"),
        (_spawned(origin="person"), "$.origin"),
        (_spawned(name="sub_t03_c01/x"), "$.name"),
        (_spawned(input_hash="abc"), "$.input_hash"),
        (NewEvent("child.started", {"name": "sub_t03_c01", "extra": 1}, run=RUN), "$"),
    ],
)
def test_the_shapes_are_closed(bench: Bench, event: NewEvent, path: str) -> None:
    boundary = "U2" if event.type == "child.spawned" else "U3"
    with pytest.raises(PayloadInvalid) as e:
        bench.store.append(OWNER, boundary, (event,))
    assert e.value.path == path
    assert not any(t.startswith("child.") for t in bench.types())


def test_each_outcome_the_shape_allows_commits(bench: Bench) -> None:
    for n, outcome in enumerate(("done", "failed", "needs_input", "abandoned"), start=1):
        name = f"sub_t01_c{n:02d}"
        bench.store.append(OWNER, "U2", (_spawned(name, turn=1, call=n),))
        extra = {"question": "Which filing date?"} if outcome == "needs_input" else {}
        bench.store.append(OWNER, "U3", (_returned(name, outcome=outcome, **extra),))
    assert bench.types().count("child.returned") == 4


def test_each_fact_is_refused_outside_its_boundary(bench: Bench) -> None:
    with pytest.raises(BoundaryNotAllowed):
        bench.store.append(OWNER, "U3", (_spawned(),))
    bench.store.append(OWNER, "U2", (_spawned(),))
    with pytest.raises(BoundaryNotAllowed):
        bench.store.append(OWNER, "U2", (_started(),))
    with pytest.raises(BoundaryNotAllowed):
        bench.store.append(OWNER, "U2", (_returned(),))


@pytest.mark.parametrize("name", ["main", "t03", "end", "board", "sub_t3_c1", "sub_t03"])
def test_a_child_name_is_only_ever_a_spawn_name(bench: Bench, name: str) -> None:
    # A child named ``main`` or a step segment would make the readers treat the run's own
    # actor or a step as a child (``is_child``, ``is_sealed``); every fact refuses it.
    for event, boundary in (
        (_spawned(name), "U2"),
        (NewEvent("child.started", {"name": name}, run=RUN), "U3"),
        (_returned(name), "U3"),
    ):
        with pytest.raises(PayloadInvalid) as e:
            bench.store.append(OWNER, boundary, (event,))
        assert e.value.path == "$.name"
    assert not any(t.startswith("child.") for t in bench.types())
