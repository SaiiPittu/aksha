"""The agent loop through the controller seam (ADR-P32 stage 2), on SQLite.

A run whose setup names the workflow controller sends byte-identical model requests and
writes the same facts as a run that names none, and the loop asks the controller for the
actor's Task, the slot owner of a save, the kinds only the runtime saves, the finalizers
the reserve is held for and the controller's part of the window. A planted answer shows
each site reads it: the slot owner a save records, the reserve the stop evaluation holds
back and the meter the gate reads. (The choice options and the answer save's view are
pinned in ``test_choice_saves.py``.)
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from aksha.runtime.artifacts.types import WriterId
from aksha.runtime.controllers.workflow import WorkflowController
from aksha.runtime.loop import calls as calls_module
from aksha.runtime.policy.gate import check as gate_check
from aksha.runtime.policy.types import MeterReading
from tests.support.controllers import Spy
from tests.support.loop import AGENT, SAVE_NOTE, Bench, Recorder, call, finish_reply, tools_reply

TIGHT = {"model_turns": 2, "tool_calls": 1_000, "active_ms": 10**9}
"""Two model turns: with one finalizer named, one of them is held back (ADR-P24 D5)."""


def _run(path: Path, controller: Any = None) -> Bench:
    model = Recorder([tools_reply(call("read_file", path="a.py"), SAVE_NOTE), finish_reply()])
    b = Bench(path, model)
    if controller is not None:
        b.setup = replace(b.setup, controller=controller)
    b.start()
    assert b.drive().outcome == "complete"
    return b


def _facts(b: Bench) -> list[tuple[str, Any, str | None]]:
    return [(e.type, e.payload, e.instance) for e in b.events()]


def test_the_loop_asks_the_controller_and_sends_the_same_bytes(tmp_path: Path) -> None:
    bare = _run(tmp_path / "bare.sqlite")
    spy = Spy(WorkflowController(bare.setup.tree, agent=bare.setup.agent.name))
    named = _run(tmp_path / "named.sqlite", spy)
    try:
        assert [r.context_hash for r in named.model.requests] == [
            r.context_hash for r in bare.model.requests
        ]
        assert [r.messages for r in named.model.requests] == [
            r.messages for r in bare.model.requests
        ]
        assert _facts(named) == _facts(bare)
        asked = set(spy.calls)
        assert {"task", "writer", "answer_kinds", "finalizers", "frame", "levels"} <= asked
    finally:
        for b in (bare, named):
            b.close()


def _spied(path: Path, plant: dict[str, Any], budget: dict[str, int] | None = None) -> Bench:
    model = Recorder([tools_reply(call("read_file", path="a.py")), finish_reply()])
    b = Bench(path, model, budget=budget)
    spy = Spy(WorkflowController(b.setup.tree, agent=b.setup.agent.name))
    spy.answers.update(plant)
    b.setup = replace(b.setup, controller=spy)
    b.start()
    return b


def _gate_meters(monkeypatch: pytest.MonkeyPatch) -> list[MeterReading]:
    """The meter reading each gate check receives (the gate itself still decides)."""
    seen: list[MeterReading] = []
    real = gate_check

    def watched(gate: Any, registry: Any) -> Any:
        seen.append(gate.meter)
        return real(gate, registry)

    monkeypatch.setattr(calls_module, "check", watched)
    return seen


def test_the_save_records_the_slot_owner_the_controller_names(tmp_path: Path) -> None:
    def planted(actor: Any, kind: str) -> WriterId:
        return WriterId(AGENT, "SYN-slot-owner", actor.key)

    b = _spied(tmp_path / "w.sqlite", {"writer": planted})
    try:
        b.drive()
        (saved,) = b.events("artifact.saved")
        assert saved.payload["writer"]["task_path"] == "SYN-slot-owner"
    finally:
        b.close()


def test_the_stop_evaluation_holds_the_reserve_for_the_controllers_finalizers(
    tmp_path: Path,
) -> None:
    bare = _spied(tmp_path / "bare.sqlite", {}, TIGHT)
    named = _spied(tmp_path / "named.sqlite", {"finalizers": lambda: ("SYN-final",)}, TIGHT)
    try:
        bare.drive()
        named.drive()
        verdicts = [[e.payload["verdict"] for e in b.decisions()] for b in (bare, named)]
        # The tree has no finalizer Task: only the controller's answer holds a turn back.
        assert verdicts == [["continue", "continue", "hold"], ["continue", "hold"]]
    finally:
        for b in (bare, named):
            b.close()


def test_the_gate_reads_the_meter_with_the_controllers_reserve_held_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = _gate_meters(monkeypatch)
    bare = _spied(tmp_path / "bare.sqlite", {}, TIGHT)
    named = _spied(tmp_path / "named.sqlite", {"finalizers": lambda: ("SYN-final",)}, TIGHT)
    try:
        bare.drive()
        first_bare = seen[0]
        seen.clear()
        named.drive()
        # Turn 1's call: one of two turns used; with one held back, the meter reads spent.
        assert first_bare.exhausted == frozenset()
        assert seen[0].exhausted == frozenset({"model_turns"})
    finally:
        for b in (bare, named):
            b.close()
