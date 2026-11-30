"""The recorded decision wins (ADR-P32 D11, site 4), on SQLite through the real driver.

Two passes can evaluate the same walk of one run: two processes, or a restart racing a
stale one. The store keeps the first ``stop.decided`` for a walk and refuses the other's
whole transaction. The driver then acts on what the log recorded, never on what it
computed:

1. a race on the same prefix that reaches the same decision acts on it, once;
2. a race where the winner read a later prefix (a person's stop committed between the two
   reads) acts on the winner and does not raise;
3. two different decisions over the same prefix are a purity bug: ``decision_mismatch``;
4. a winner that is no evaluation (recovery's resume record, with no ``seq_read`` and no
   instance) does not end the driver: the next point is read from the log;
5. a CONTINUE winner on another prefix sends the driver to the winner's instance and turn.

Each race is forced inside the driver's pass: the losing pass evaluates, then the winning
pass evaluates and commits, then the losing pass tries to commit.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from aksha.runtime.cancellation.command import stop
from aksha.runtime.events.envelope import NewEvent
from aksha.runtime.execution import facts
from aksha.runtime.loop import drive as drive_module
from aksha.runtime.loop.turn import stop_view
from aksha.runtime.stop_policy.commit import (
    DECISION_MISMATCH,
    RecordedDecision,
    commit_stop_decision,
    recorded_decision,
)
from aksha.runtime.stop_policy.errors import StopRefused
from aksha.runtime.stop_policy.evaluation import evaluate_stop
from aksha.runtime.stop_policy.types import StopCandidate, StopDecision, StopView
from tests.support.loop import OWNER, RUN, Bench, Recorder, finish_reply

T01 = f"{RUN}/edit/t01"


@pytest.fixture
def bench(tmp_path: Path) -> Iterator[Bench]:
    b = Bench(tmp_path / "aksha.sqlite", Recorder([finish_reply()]))
    b.start()
    yield b
    b.close()


def _race(
    b: Bench, monkeypatch: pytest.MonkeyPatch, winner: Callable[[StopView, StopCandidate], Any]
) -> None:
    """Make the driver's first evaluation lose its walk to ``winner``'s commit."""
    raced: list[StopDecision] = []

    def losing(view: StopView, c: StopCandidate) -> StopDecision:
        d = evaluate_stop(view, c)
        if not raced:
            raced.append(d)
            winner(view, c)
        return d

    monkeypatch.setattr(drive_module, "evaluate_stop", losing)


def _walks(b: Bench) -> list[tuple[int, str]]:
    return [(e.payload["walk"], e.payload["verdict"]) for e in b.decisions()]


def test_a_race_on_the_same_prefix_acts_on_the_recorded_decision_once(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    def same(view: StopView, c: StopCandidate) -> None:
        assert commit_stop_decision(bench.store, OWNER, evaluate_stop(view, c)) is True

    _race(bench, monkeypatch, same)
    result = bench.drive()
    assert (result.state, result.outcome) == ("ended", "complete")
    assert bench.model.steps == [T01]  # the recorded CONTINUE's turn, run once
    assert _walks(bench) == [(1, "continue"), (2, "stop")]


def test_a_race_on_a_later_prefix_acts_on_the_winner_and_does_not_raise(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    def later(view: StopView, c: StopCandidate) -> None:
        stop(bench.store, OWNER, RUN)  # a person's stop commits between the two reads
        fresh = stop_view(bench.setup, RUN)
        assert fresh.log.seq_read > view.log.seq_read
        assert commit_stop_decision(bench.store, OWNER, evaluate_stop(fresh, c)) is True

    _race(bench, monkeypatch, later)
    result = bench.drive()
    # The losing pass computed CONTINUE on the older prefix; the log says STOP, and wins.
    assert (result.state, result.outcome) == ("ended", "stopped")
    assert bench.model.steps == []
    assert _walks(bench) == [(1, "stop")]


def test_two_decisions_over_the_same_prefix_are_refused(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forged(view: StopView, c: StopCandidate) -> None:
        record = evaluate_stop(view, c).record
        other = {**record.payload, "reason": "SYN-impure"}  # same seq_read, another answer
        bench.store.append(
            OWNER, "U3", (NewEvent(record.type, other, run=RUN, instance=record.instance),)
        )

    _race(bench, monkeypatch, forged)
    with pytest.raises(StopRefused) as refused:
        bench.drive()
    assert refused.value.code == DECISION_MISMATCH
    assert bench.model.steps == []


def test_with_nothing_recorded_for_the_walk_the_decision_is_its_own(bench: Bench) -> None:
    d = evaluate_stop(stop_view(bench.setup, RUN), StopCandidate(RUN, "next"))
    acted = recorded_decision(bench.view(), d)
    assert (acted.walk, acted.verdict, acted.turn, acted.seq_read) == (1, "continue", 1, d.seq_read)
    assert acted.instance == d.instance


def test_a_resume_record_winning_the_walk_does_not_end_the_drive(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    def resumed(view: StopView, c: StopCandidate) -> None:
        walk = evaluate_stop(view, c).seq_no
        record = facts.resume_record(RUN, walk, verdict="continue")
        bench.store.append(OWNER, "U3", (record,))  # recovery restarting the run, racing

    _race(bench, monkeypatch, resumed)
    result = bench.drive()
    # The resume record has no instance and no seq_read; mapped as a verdict, it would have
    # returned ("ended", None) for a run still open. Read from the log, the run goes on.
    assert (result.state, result.outcome) == ("ended", "complete")
    assert bench.model.steps == [T01]
    assert [w for w, _ in _walks(bench)] == [1, 2, 3]


def test_a_continue_winner_on_another_prefix_sends_the_driver_to_its_turn(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    def other_turn(view: StopView, c: StopCandidate) -> None:
        record = evaluate_stop(view, c).record
        assert record.payload["verdict"] == "continue" and record.payload["turn"] == 1
        payload = {**record.payload, "turn": 2, "seq_read": record.payload["seq_read"] + 1}
        winner = NewEvent(record.type, payload, run=RUN, instance=record.instance)
        bench.store.append(OWNER, "U3", (winner,))

    _race(bench, monkeypatch, other_turn)
    result = bench.drive()
    assert (result.state, result.outcome) == ("ended", "complete")
    assert bench.model.steps == [f"{RUN}/edit/t02"]  # the winner's turn, not the loser's


def test_a_recorded_continue_reads_back_as_the_decision_it_records(bench: Bench) -> None:
    d = evaluate_stop(stop_view(bench.setup, RUN), StopCandidate(RUN, "next"))
    assert d.verdict.kind == "continue" and d.instance is not None
    assert commit_stop_decision(bench.store, OWNER, d) is True
    (recorded,) = bench.decisions()
    assert RecordedDecision.from_event(recorded) == RecordedDecision.of(d)
