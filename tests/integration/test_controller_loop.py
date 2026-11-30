"""The agent loop through the controller seam (ADR-P32 stage 2), on SQLite.

A run whose setup names the workflow controller sends byte-identical model requests and
writes the same facts as a run that names none, and the loop asks the controller for the
actor's Task, the slot owner of a save, the kinds only the runtime saves, the finalizers
the reserve is held for and the controller's part of the window.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

from aksha.runtime.controllers.workflow import WorkflowController
from tests.support.controllers import Spy
from tests.support.loop import SAVE_NOTE, Bench, Recorder, call, finish_reply, tools_reply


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
