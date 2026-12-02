"""ADR-P19 B21: the single writer commits commands while a step waits on a slow model call.

The runtime thread of server mode both commits commands and drives runs. Before B21 it
waited on a model call with its queue untouched, so a command sent mid-call (another
owner's message, the same owner's next message, a stop) committed only after the whole
turn, and over HTTP it was answered 504 once the turn outlasted ``COMMAND_TIMEOUT_S``. The
model here is the scribe's scripted one held on a gate: it does not answer until the test
releases it, so every assertion below is made while the call is still in flight.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from aksha.app import DEFAULT_AGENTS, open_reader, open_session, session_capabilities
from aksha.interfaces.http import commands as http_commands
from aksha.interfaces.http.common import HostAllowList
from aksha.interfaces.http.server import create_app
from aksha.runtime.events.envelope import Event
from aksha.runtime.models.routing import AliasTable
from aksha.runtime.session import named as n
from aksha.runtime.session.worker import RuntimeThread
from tests.support.session import OWNER, SESSION, config, scribe_only

PROMPT_S = 2.0
"""How long a command served mid-call may take: far less than the held model call."""
HELD_S = 30.0
"""The longest the gate holds a model call before the test fails on its own."""


class Gate:
    """Holds every generation call until :attr:`release` is set; counts the calls."""

    def __init__(self) -> None:
        self.entered = threading.Event()
        self.release = threading.Event()
        self.calls = 0


@pytest.fixture
def gate(monkeypatch: pytest.MonkeyPatch) -> Iterator[Gate]:
    held = Gate()
    real = AliasTable.generation

    class Held:
        def __init__(self, inner: Any) -> None:
            self._inner = inner

        def __getattr__(self, name: str) -> Any:
            return getattr(self._inner, name)

        def generate(self, request: Any) -> Any:
            held.calls += 1
            held.entered.set()
            assert held.release.wait(HELD_S), "the test never released the model"
            return self._inner.generate(request)

    def generation(self: AliasTable, alias: str = "generate") -> Any:
        return Held(real(self, alias))

    monkeypatch.setattr(AliasTable, "generation", generation)
    yield held
    held.release.set()


@pytest.fixture
def runtime(tmp_path: Path, gate: Gate) -> Iterator[RuntimeThread]:
    cfg = config(tmp_path)
    thread = RuntimeThread(lambda: open_session(cfg))
    thread.start()
    yield thread
    gate.release.set()
    thread.stop(timeout_s=HELD_S)


def _events(runtime: RuntimeThread, owner: str = OWNER) -> tuple[Event, ...]:
    return runtime.call(lambda s: tuple(s.store.read(owner))).result(PROMPT_S)


def _model_step(events: tuple[Event, ...], run: str) -> tuple[Event, Event | None]:
    """The run's first model step's ``step.started`` and its ``step.completed`` if recorded."""
    started = next(
        e for e in events if e.type == "step.started" and e.run == run
        and e.payload["kind"] == "model"
    )  # fmt: skip
    done = [e for e in events if e.type == "step.completed" and e.step == started.step]
    return started, (done[0] if done else None)


def _start(runtime: RuntimeThread, gate: Gate) -> None:
    first = n.SendMessage(owner=OWNER, session=SESSION, text="Write a note", command_id="c-1")
    # Setup: the first command also waits for startup, so it gets the startup allowance.
    assert runtime.submit(first).result(HELD_S).accepted
    assert gate.entered.wait(HELD_S), "the run never called its model"


def _ended(runtime: RuntimeThread, run: str, timeout_s: float = HELD_S) -> Event:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        ended = [e for e in _events(runtime) if e.type == "run.ended" and e.run == run]
        if ended:
            return ended[0]
        time.sleep(0.05)
    raise AssertionError(f"{run} never ended")


def test_commands_commit_while_the_runs_model_call_is_in_flight(
    runtime: RuntimeThread, gate: Gate
) -> None:
    _start(runtime, gate)
    other_owner = n.SendMessage(owner="o2", session=SESSION, text="Write a note",
                                command_id="c-2")  # fmt: skip
    same_owner = n.SendMessage(owner=OWNER, session="S-0002", text="Write a note",
                               command_id="c-3")  # fmt: skip
    t0 = time.monotonic()
    receipts = [runtime.submit(c).result(PROMPT_S) for c in (other_owner, same_owner)]
    waited = time.monotonic() - t0
    assert all(r.accepted and not r.duplicate for r in receipts)
    assert waited < PROMPT_S
    # Both committed while the first run's model step was still open: started, not ended.
    started, done = _model_step(_events(runtime), "R-0001")
    assert done is None
    assert not gate.release.is_set()
    assert receipts[1].seq is not None and started.seq < receipts[1].seq  # same owner's log


def test_a_stop_sent_during_a_model_call_commits_before_the_step_ends(
    runtime: RuntimeThread, gate: Gate
) -> None:
    _start(runtime, gate)
    stop = n.Stop(owner=OWNER, run_id="R-0001", command_id="c-stop")
    receipt = runtime.submit(stop).result(PROMPT_S)
    assert receipt.accepted
    started, done = _model_step(_events(runtime), "R-0001")
    assert done is None  # the model has not answered yet
    gate.release.set()
    ended = _ended(runtime, "R-0001")
    events = _events(runtime)
    _, done = _model_step(events, "R-0001")
    assert done is not None
    requested = next(e for e in events if e.type == "run.stop_requested")
    assert started.seq < requested.seq < done.seq
    # Every step after the stop was skipped, never run, and the run ended stopped.
    later = [e for e in events if e.type == "step.completed" and e.run == "R-0001"
             and e.seq > done.seq]  # fmt: skip
    assert all(e.payload["outcome"] == "skipped" for e in later)
    assert not [e for e in events if e.type == "step.started" and e.seq > done.seq
                and e.run == "R-0001"]  # fmt: skip
    assert ended.payload["outcome"] == "stopped"
    assert gate.calls == 1


def test_a_pass_never_runs_from_inside_a_waiting_step(runtime: RuntimeThread, gate: Gate) -> None:
    _start(runtime, gate)
    nested = runtime.call(lambda s: s.step(OWNER))
    with pytest.raises(RuntimeError, match="a pass is already running"):
        nested.result(PROMPT_S)
    _, done = _model_step(_events(runtime), "R-0001")
    assert done is None


def test_over_http_a_command_sent_mid_call_is_answered_not_timed_out(
    tmp_path: Path, gate: Gate, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1 s stands in for the 60 s default: the held model call outlasts it.
    monkeypatch.setattr(http_commands, "COMMAND_TIMEOUT_S", 1.0)
    cfg = config(tmp_path)
    runtime = RuntimeThread(lambda: open_session(cfg))
    runtime.start()

    def record() -> dict[str, Any]:
        return runtime.call(lambda s: session_capabilities(s, cfg).as_json()).result(10)

    app = create_app(runtime, lambda: open_reader(cfg), record, heartbeat_s=0.05,
                     allowed_hosts=HostAllowList.of(["testserver"]))  # fmt: skip
    try:
        with TestClient(app) as client:
            first = client.post(f"/api/v1/sessions/{SESSION}/messages",
                                headers={"X-Aksha-User": OWNER},
                                json={"text": "Write a note", "command_id": "h-1"})  # fmt: skip
            assert first.status_code == 200, first.text
            assert gate.entered.wait(HELD_S)
            time.sleep(1.2)  # the model call is now longer than COMMAND_TIMEOUT_S
            for owner, session, cid in ((OWNER, "S-0002", "h-2"), ("o2", SESSION, "h-3")):
                r = client.post(f"/api/v1/sessions/{session}/messages",
                                headers={"X-Aksha-User": owner},
                                json={"text": "Write a note", "command_id": cid})  # fmt: skip
                assert r.status_code == 200, r.text
            assert not gate.release.is_set()
            gate.release.set()
        app.state.closing.set()
    finally:
        gate.release.set()
        runtime.stop(timeout_s=HELD_S)


def _applied(runtime: RuntimeThread, owner: str) -> list[Event]:
    """The owner's correction facts that show it was applied: the source change and the
    ``correction.applied`` record (ADR-P05 C1)."""
    return [e for e in _events(runtime, owner)
            if e.type == "correction.applied"
            or (e.type == "source.changed"
                and str(e.payload.get("change_set", "")).startswith("correction:"))]  # fmt: skip


def _until_applied(runtime: RuntimeThread, owner: str, timeout_s: float = HELD_S) -> list[Event]:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        found = _applied(runtime, owner)
        if any(e.type == "correction.applied" for e in found):
            return found
        time.sleep(0.05)
    raise AssertionError(f"{owner}'s approved correction was never applied")


@pytest.fixture
def with_inputs(tmp_path: Path, gate: Gate) -> Iterator[RuntimeThread]:
    """The runtime with the shipped agents loaded beside the scribe, so the inputs source
    (which an upload correction writes to) is declared; the scribe is named to start."""
    cfg = config(tmp_path, agent_paths=(scribe_only(tmp_path), DEFAULT_AGENTS),
                 search="world:tilldew")  # fmt: skip
    thread = RuntimeThread(lambda: open_session(cfg))
    thread.start()
    yield thread
    gate.release.set()
    thread.stop(timeout_s=HELD_S)


def test_an_approved_correction_served_mid_step_is_applied_by_the_next_pass(
    with_inputs: RuntimeThread, gate: Gate
) -> None:
    """ADR-P19 B21 item 4: a decision served while a step waits commits as a fact only.

    Applying it there could drain the owner's outbox while that owner's worker is the one
    waiting, so the next pass applies it: for the owner whose run is open, and for an owner
    with no run at all (the pass a command earns its owner).
    """
    runtime = with_inputs
    for owner in (OWNER, "o2"):
        upload = n.UploadInputs(owner=owner, files={"notes.md": "SYN draft: old line\n"},
                                command_id=f"up-{owner}")  # fmt: skip
        # Setup, before any step waits: the first command also waits for startup, which
        # loads every shipped agent, so it gets the startup allowance, not PROMPT_S.
        assert runtime.submit(upload).result(HELD_S).accepted
    first = n.SendMessage(owner=OWNER, session=SESSION, text="Write a note", agent="scribe",
                          command_id="c-1")  # fmt: skip
    assert runtime.submit(first).result(HELD_S).accepted
    assert gate.entered.wait(HELD_S), "the run never called its model"
    for owner in (OWNER, "o2"):
        proposed = n.ProposeCorrection(owner=owner, target="input/notes.md",
                                       value="SYN draft: new line\n",
                                       evidence=("the synthetic source says so",),
                                       command_id=f"k-{owner}")  # fmt: skip
        receipt = runtime.submit(proposed).result(PROMPT_S)
        assert receipt.accepted, receipt
        (correction,) = [e.payload["correction"] for e in _events(runtime, owner)
                         if e.type == "correction.proposed"]  # fmt: skip
        decided = n.DecideCorrection(owner=owner, correction_id=correction, approve=True,
                                     command_id=f"d-{owner}")  # fmt: skip
        receipt = runtime.submit(decided).result(PROMPT_S)
        assert receipt.accepted, receipt
    # Both decisions committed while the model step is open, and neither was applied.
    _, done = _model_step(_events(runtime), "R-0001")
    assert done is None
    assert not gate.release.is_set()
    assert _applied(runtime, OWNER) == []
    assert _applied(runtime, "o2") == []
    gate.release.set()
    for owner in (OWNER, "o2"):
        applied = _until_applied(runtime, owner)
        assert len([e for e in applied if e.type == "correction.applied"]) == 1
