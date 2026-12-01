"""The shipped agent-controller example, ``notes_triage``, from the command line (ADR-P32).

The agent runs under the agent controller in the composition root's session, offline,
with its own fake model: it reads the uploaded notes, asks the person which candidate
matters most, saves a cited counsel note, and sends it to the mock counsel mailbox only
after a person approves that exact send.

1. The whole conversation through ``aksha run --input``, ``aksha answer`` and ``aksha
   approve`` ends ``complete`` with one delivery, and every saved output carries the
   cites the runtime verified.
2. The session builds an approval's view through the controller: an edit of the pending
   send asks again with facts read through the agent's approval view, and the outbox
   worker's delivery re-check rebuilds the same body (a raw log view has no ``latest``,
   so either site fails if it skips the controller).
3. A command the agent controller's runs do not support yet (finalize, a steer aimed at
   one instance) is refused ``controller_unbuilt`` with a receipt, never run over the
   sentinel Task tree; a steer to the run is queued.
4. The capability record lists the agent's one person point.
5. The stop gate reads the facts behind two saves, not only the saves: the ``priority``
   must be the one code the cited answer names, to the ``priority candidate`` question,
   and the ``handoff`` must name a counsel note the outbox delivered.
"""

from __future__ import annotations

import dataclasses
import io
import json
import re
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from aksha import data
from aksha.agents.notes_triage.agent import AGENT
from aksha.app import (
    DEFAULT_AGENTS,
    DEFAULT_EXTENSIONS,
    RuntimeConfig,
    open_session,
    session_capabilities,
)
from aksha.interfaces import wire
from aksha.interfaces.cli.main import main
from aksha.runtime.controllers.agent import AgentController, GateResult
from aksha.runtime.events.envelope import Event
from aksha.runtime.interrupts.reducers import approvals
from aksha.runtime.projections.view import LogView, load_view
from aksha.runtime.session import named as n
from tests.support.session import env

OWNER = "o1"
WORLD = data.world_path("stillroom") / "sources"
REQUEST = "Triage the invention notes for counsel"
ANSWER = "C3, the privacy-preserving coordination"
NOTE = "notes_triage.counsel_note@v1"


def defaults(**extra: str) -> dict[str, str]:
    out = {"AKSHA_AGENTS": str(DEFAULT_AGENTS), "AKSHA_EXTENSIONS": str(DEFAULT_EXTENSIONS)}
    out.update(extra)
    return out


def aksha(tmp: Path, *argv: str, **extra: str) -> tuple[int, str]:
    out = io.StringIO()
    code = main(["--user", OWNER, *argv], out=out, env=env(tmp, **defaults(**extra)))
    return code, out.getvalue()


def mailbox(tmp: Path) -> dict[str, str]:
    return {"AKSHA_SYSTEMS": f"counsel_mail=mailbox:{tmp / 'mail'}"}


def deliveries(tmp: Path) -> dict[str, Any]:
    ledger = tmp / "mail" / "mailbox.json"
    found: dict[str, Any] = json.loads(ledger.read_text("utf-8")) if ledger.exists() else {}
    return found


@pytest.fixture(scope="module")
def at_approval(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, str, str, str]:
    """One run driven through its question to the send's approval; tests copy the folder."""
    tmp = tmp_path_factory.mktemp("notes")
    shutil.copytree(WORLD, tmp / "inputs")
    inputs = str(tmp / "inputs")
    code, out = aksha(tmp, "run", REQUEST, "--agent", "notes_triage", "--input", inputs,
                      "--session", "S-1", **mailbox(tmp))  # fmt: skip
    assert code == wire.EXIT_WAITING_INPUT, out
    assert "waiting for input (priority candidate)" in out, out
    assert all(f"{c} (Engineering note: " in out for c in ("C1", "C2", "C3", "C4")), out
    asked = re.search(r"aksha answer (I-\d+)", out)
    assert asked is not None
    code, out = aksha(tmp, "answer", asked.group(1), ANSWER, **mailbox(tmp))
    assert code == wire.EXIT_WAITING_APPROVAL, out
    found = re.search(r"aksha approve (A-\d+) --signature (v1:[0-9a-f]{64})", out)
    assert found is not None, out
    assert "candidate: C3" in out and f"note: {NOTE}" in out, out
    assert deliveries(tmp) == {}, "nothing is sent before the approval"
    return tmp, found.group(1), found.group(2), out


def _copy(src: Path, tmp: Path) -> Path:
    shutil.copytree(src / "var", tmp / "var")
    return tmp


def _config(tmp: Path) -> RuntimeConfig:
    return RuntimeConfig.from_env(env(tmp, **defaults(**mailbox(tmp))))


def test_the_example_runs_from_the_cli_to_one_approved_delivery(
    at_approval: tuple[Path, str, str, str], tmp_path: Path
) -> None:
    src, approval, signature, _ = at_approval
    tmp = _copy(src, tmp_path)
    code, out = aksha(tmp, "approve", approval, "--signature", signature, **mailbox(tmp))
    assert code == wire.EXIT_OK, out
    assert "R-0001 notes_triage ended complete" in out, out
    (row,) = deliveries(tmp).values()
    assert row["request"] == {"note": NOTE, "recipient": "counsel-primary"}
    code, out = aksha(tmp, "resume", **mailbox(tmp))
    assert len(deliveries(tmp)) == 1, "a resume after the end never sends again"

    session = open_session(_config(tmp))
    try:
        view = load_view(session.store, OWNER)
    finally:
        session.store.close()
    saved = {str(e.payload["kind"]): e for e in view.events if e.type == "artifact.saved"}
    assert set(saved) == {f"notes_triage.{k}" for k in
                          ("triage", "priority", "counsel_note", "handoff")}  # fmt: skip
    bound = [e.payload for e in view.events if e.type == "citation.bound"]
    on_note = {(p["pointer"], p["form"]) for p in bound if p["carrier"] == NOTE}
    assert ("/priority/cite", "statement") in on_note
    assert {ptr for ptr, form in on_note if form == "span"} >= {"/points/0/cite"}
    titles = [p for p in bound if p["carrier"] == "notes_triage.triage@v1"]
    assert len(titles) == 4 and all(p["form"] == "span" for p in titles)
    gates = [e.payload for e in view.events if e.type == "completion_check.evaluated"]
    assert [(g["check"], g["ok"], g["count"]) for g in gates] == [("stop_gate", True, 0)]


def test_an_edit_asks_again_with_facts_read_through_the_controllers_view(
    at_approval: tuple[Path, str, str, str], tmp_path: Path
) -> None:
    src, approval, _, _ = at_approval
    tmp = _copy(src, tmp_path)
    session = open_session(_config(tmp))
    try:
        edit = n.EditAction(owner=OWNER, approval_id=approval,
                            changes={"recipient": "counsel-backup"})  # fmt: skip
        receipt = session.dispatch(edit)
        assert receipt.accepted, receipt
        found = approvals(load_view(session.store, OWNER))
    finally:
        session.store.close()
    asked = [a for a in found.values() if a.state == "requested"]
    assert len(asked) == 1, found
    facts = dict(asked[0].body.facts)
    assert facts == {"candidate": "C3", "note": NOTE, "recipient": "counsel-backup"}


def test_finalize_is_refused_for_an_agent_controller_run(
    at_approval: tuple[Path, str, str, str], tmp_path: Path
) -> None:
    src, approval, _, _ = at_approval
    tmp = _copy(src, tmp_path)
    session = open_session(_config(tmp))
    try:
        receipt = session.dispatch(n.Finalize(owner=OWNER, interrupt_id=approval))
    finally:
        session.store.close()
    assert not receipt.accepted and receipt.refused == "controller_unbuilt", receipt


def test_a_steer_at_one_instance_is_refused_and_a_steer_to_the_run_is_queued(
    at_approval: tuple[Path, str, str, str], tmp_path: Path
) -> None:
    tmp = _copy(at_approval[0], tmp_path)
    session = open_session(_config(tmp))
    try:
        aimed = session.dispatch(n.Steer(owner=OWNER, run_id="R-0001", text="x", instance="main"))
        plain = session.dispatch(n.Steer(owner=OWNER, run_id="R-0001", text="keep it short"))
    finally:
        session.store.close()
    assert not aimed.accepted and aimed.refused == "controller_unbuilt", aimed
    assert plain.accepted, plain


@pytest.fixture(scope="module")
def complete_log(
    at_approval: tuple[Path, str, str, str], tmp_path_factory: pytest.TempPathFactory
) -> LogView:
    """The owner's log once the approved send was delivered and the run ended complete."""
    src, approval, signature, _ = at_approval
    tmp = _copy(src, tmp_path_factory.mktemp("complete"))
    code, out = aksha(tmp, "approve", approval, "--signature", signature, **mailbox(tmp))
    assert code == wire.EXIT_OK and "R-0001 notes_triage ended complete" in out, out
    session = open_session(_config(tmp))
    try:
        return load_view(session.store, OWNER)
    finally:
        session.store.close()


def _gate(log: LogView, edit: Callable[[Event], Event | None]) -> GateResult:
    """The stop gate over ``log`` with each event passed through ``edit`` (None drops it)."""
    kept = tuple(e for e in (edit(e) for e in log.events) if e is not None)
    return AgentController(AGENT).stop_gate(dataclasses.replace(log, events=kept), "R-0001")


def _failing(gate: GateResult) -> set[str]:
    return {i.item for i in gate.items if not i.ok}


def _answered(**changes: str) -> Callable[[Event], Event | None]:
    """Change the minted statement span of the person's answer (``text``, ``record_id``)."""

    def edit(e: Event) -> Event | None:
        spans = [dict(s) for s in e.payload.get("spans") or ()]
        if e.type != "excerpts.minted" or not any(s["source"] == "statement" for s in spans):
            return e
        spans = [{**s, **changes} if s["source"] == "statement" else s for s in spans]
        return dataclasses.replace(e, payload={**e.payload, "spans": spans})

    return edit


def test_the_stop_gate_passes_on_the_real_run(complete_log: LogView) -> None:
    assert _gate(complete_log, lambda e: e).ok


def test_a_priority_the_cited_answer_does_not_name_fails_the_gate(complete_log: LogView) -> None:
    """The saved priority is C3; the answer it cites, rewritten, names C1."""
    gate = _gate(complete_log, _answered(text="C1, the low-power sensor"))
    assert _failing(gate) == {"priority"}, gate.message()
    both = _gate(complete_log, _answered(text="C3 or C1"))
    assert _failing(both) == {"priority"}, both.message()


def test_a_priority_cited_to_another_question_fails_the_gate(complete_log: LogView) -> None:
    gate = _gate(complete_log, _answered(record_id="I-9999"))
    assert _failing(gate) == {"priority"}, gate.message()


def test_a_handoff_with_no_delivery_fails_the_gate(complete_log: LogView) -> None:
    """The model saved a handoff saying ``sent``; the outbox never completed the send."""
    gate = _gate(complete_log, lambda e: None if e.type == "outbox.completed" else e)
    assert _failing(gate) == {"handoff"}, gate.message()


def test_the_capability_record_lists_the_agents_person_point(
    at_approval: tuple[Path, str, str, str], tmp_path: Path
) -> None:
    tmp = _copy(at_approval[0], tmp_path)
    config = _config(tmp)
    session = open_session(config)
    try:
        record = session_capabilities(session, config)
    finally:
        session.store.close()
    (agent,) = [a for a in record.agents if a.name == "notes_triage"]
    assert agent.interrupt_labels == (("input", "priority candidate"),)
    assert agent.approval_tools == ("send_counsel_note",)
