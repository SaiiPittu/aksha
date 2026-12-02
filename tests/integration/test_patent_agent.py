"""The patent agent in agent style, ``patent_agent``, beside the workflow one (ADR-P32).

1. From the command line, on the stillroom world offline: the run asks the vent gap at the
   ``extraction`` point, then the choice of candidates at the ``selection`` point, and the
   send waits for its approval; after the answers and the approval it ends ``complete``
   under the agent controller, the stop gate's fact passing, one delivery in the mock
   mailbox. The selection is the runtime's save from the answer, owned by its milestone.
2. Its saved outputs are the workflow Patent agent's for the same request, answers and
   approval, save for span IDs and the namespace.
3. The Patent eval set passes under it, case for case as under the workflow agent.
4. The portfolio eval set under it: the audit catches the planted wrong drop, the tiers save
   turns and the goal holds; the board-only check fails, and must, until child logs
   (stage 9): one actor decides with every document it read in its window.
5. Its definition imports the workflow agent's package, which the loader hashes in, and the
   shipped workflow Patent definition is loaded unchanged beside it; only the runtime may
   save its selection, and its ``ask`` names one of its two points.
6. A request that names no agent is not routed to it.
7. Its order (ADR-P32 D18), on the conversation's own log: a form for C1 before the
   person's selection is refused ``requires_unmet`` and allowed after it, a form for a
   candidate not selected is refused ``not_selected``, the checklist before the selection
   marks the forms blocked, and the fake model's run never needed a refusal.
"""

from __future__ import annotations

import io
import json
import re
import shutil
from pathlib import Path
from typing import Any

import pytest

from aksha import data
from aksha.adapters.clock.fake import FakeClock
from aksha.adapters.storage.sqlite import open_store
from aksha.app import DEFAULT_AGENTS, DEFAULT_EXTENSIONS, eval_agents, eval_judge
from aksha.evals.case import load_suite
from aksha.evals.runner import SuiteRun, run_suite
from aksha.interfaces import wire
from aksha.interfaces.cli.main import main
from aksha.runtime.canonical import thaw
from aksha.runtime.controllers.agent import AgentController
from aksha.runtime.definitions.hashing import file_hashes
from aksha.runtime.definitions.loader import load_agents
from aksha.runtime.projections.view import load_view
from aksha.runtime.tasks.types import InstanceRef
from tests.support.evals import FIXTURES, OPEN, SUITES
from tests.support.events import START
from tests.support.session import env

OWNER = "o1"
WORLD = data.world_path("stillroom") / "sources"
REQUEST = (
    "Which of these inventions should we take to a patent attorney, and why? Prepare the "
    "selected disclosure documents."
)
"""The request of ``examples/patent-conversation.md``: the workflow agent's own example."""
VENT = "0.5 m from the vent edge, so its air flow stays outside the footprint."
SPAN = re.compile(r"EX-\d+")


def aksha(tmp: Path, *argv: str) -> tuple[int, str]:
    out = io.StringIO()
    settings = {"AKSHA_AGENTS": str(DEFAULT_AGENTS), "AKSHA_EXTENSIONS": str(DEFAULT_EXTENSIONS),
                "AKSHA_SEARCH": "world:stillroom",
                "AKSHA_SYSTEMS": f"counsel_mail=mailbox:{tmp / 'mock-counsel'}"}  # fmt: skip
    code = main(["--user", OWNER, *argv], out=out, env=env(tmp, **settings))
    return code, out.getvalue()


def _converse(tmp: Path, agent: str) -> Path:
    """Run ``agent`` on the request: answer the gap, choose C1, approve the send."""
    shutil.copytree(WORLD, tmp / "inputs")
    code, out = aksha(tmp, "run", REQUEST, "--agent", agent, "--input", str(tmp / "inputs"))
    assert code == wire.EXIT_WAITING_INPUT, out
    assert "waiting for input (missing detail)" in out, out
    gap = re.search(r"aksha answer (I-\d+)", out)
    assert gap is not None, out
    code, out = aksha(tmp, "answer", gap.group(1), VENT)
    assert "waiting for choice (candidate selection)" in out, out
    choice = re.search(r"aksha answer (I-\d+)", out)
    assert choice is not None, out
    code, out = aksha(tmp, "answer", choice.group(1), "C1")
    found = re.search(r"aksha approve (A-\d+) --signature (v1:[0-9a-f]+)", out)
    assert found is not None, out
    code, out = aksha(tmp, "approve", found.group(1), "--signature", found.group(2))
    assert code == wire.EXIT_OK, out
    assert f"R-0001 {agent} ended complete" in out, out
    return tmp


@pytest.fixture(scope="module")
def agent_run(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return _converse(tmp_path_factory.mktemp("patent_agent"), "patent_agent")


@pytest.fixture(scope="module")
def workflow_run(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return _converse(tmp_path_factory.mktemp("patent"), "patent")


def _events(tmp: Path) -> list[Any]:
    store = open_store(tmp / "var" / "aksha.sqlite", FakeClock(START), writer=False)
    try:
        return list(store.read(OWNER))
    finally:
        store.close()


def _outputs(tmp: Path, agent: str) -> dict[str, str]:
    """Every current output as ``aksha show`` prints it, span IDs and namespace normalised."""
    code, listing = aksha(tmp, "show")
    assert code == wire.EXIT_OK, listing
    refs = [line.strip() for line in listing.splitlines() if line.startswith(f"{agent}.")]
    out: dict[str, str] = {}
    for ref in refs:
        code, text = aksha(tmp, "show", ref.rsplit("@", 1)[0])
        assert code == wire.EXIT_OK, text
        slot = ref.rsplit("@", 1)[0].removeprefix(f"{agent}.")
        out[slot] = SPAN.sub("EX", text).replace(f"{agent}.", "patent.")
    return out


def test_the_conversation_ends_complete_under_the_agent_controller(agent_run: Path) -> None:
    events = _events(agent_run)
    (started,) = [thaw(e.payload) for e in events if e.type == "run.started"]
    assert started["agent"] == "patent_agent"
    steps = {str(e.step).split("/")[1] for e in events if e.type == "step.completed" and e.step}
    assert steps == {"main"}, "one actor takes every turn"
    raised = [thaw(e.payload) for e in events if e.type == "interrupt.raised"]
    points = [(r["kind"], r.get("point")) for r in raised if r["kind"] != "approval"]
    assert points == [("input", "extraction"), ("choice", "selection")]
    gate = [thaw(e.payload) for e in events if e.type == "completion_check.evaluated"]
    assert gate and gate[-1]["check"] == "stop_gate" and gate[-1]["ok"] is True
    (ended,) = [thaw(e.payload) for e in events if e.type == "run.ended"]
    assert ended["outcome"] == "complete"
    saved = [thaw(e.payload) for e in events if e.type == "artifact.saved"]
    (selection,) = [s for s in saved if s["kind"] == "patent_agent.selection"]
    assert selection["origin"] == "choice" and selection["writer"]["task_path"] == "selection"
    mailbox = json.loads((agent_run / "mock-counsel" / "mailbox.json").read_text())
    assert [m["request"] for m in mailbox.values()] == [
        {"packet": "patent_agent.packet/C1@v1", "recipient": "counsel-primary"}
    ]


def test_every_artifact_cite_rests_on_a_read_artifact_read_before_it(agent_run: Path) -> None:
    """``main`` declares no reads: an artifact it cites, it read through ``read_artifact``."""
    read: set[str] = set()
    for e in _events(agent_run):
        payload = thaw(e.payload)
        if e.type == "read.recorded" and payload["input"]["kind"] == "artifact":
            read.add(f"{payload['input']['id']}@{payload['input']['version']}")
        elif e.type == "citation.bound" and payload["form"] == "artifact":
            assert payload["target"] in read, payload


def test_its_outputs_are_the_workflow_agents_for_the_same_conversation(
    agent_run: Path, workflow_run: Path
) -> None:
    mine, theirs = _outputs(agent_run, "patent_agent"), _outputs(workflow_run, "patent")
    assert set(mine) == set(theirs)
    assert {s for s in mine if s.startswith("packet/")} == {"packet/C1"}
    for slot in sorted(mine):
        assert mine[slot] == theirs[slot], slot


def _suite(name: str, out: Path) -> SuiteRun:
    return run_suite(load_suite(SUITES / name), fixtures_root=FIXTURES, agents=eval_agents(),
                     open_store=OPEN, out=out, judge=eval_judge(), selftests=False,
                     agent_override="patent_agent",
                     conditions={"runtime_commit": "test", "dirty": True})  # fmt: skip


def test_the_patent_eval_set_passes_under_the_agent_style_definition(tmp_path: Path) -> None:
    suite = load_suite(SUITES / "patent")
    run = _suite("patent", tmp_path / "eval")
    verdicts = {f"{c}/{w}": v.outcome for (c, w, _), v in run.verdicts.items()}
    assert set(verdicts) == {f"{c.id}/{w}" for c in suite.cases for w in c.worlds}
    assert set(verdicts.values()) == {"pass"}, verdicts


def test_the_portfolio_set_under_it_fails_only_the_board_only_check(tmp_path: Path) -> None:
    """Three of four portfolio checks pass; ``board_only`` fails until child logs.

    The agent controller has one actor: the turns that read the board and commit a round
    are ``main``'s, offered every tool and holding every document it read. A supervisor
    that reads only the board needs a child log of its own (ADR-P32 stage 9).
    """
    run = _suite("portfolio", tmp_path / "eval")
    ((_, verdict),) = run.verdicts.items()
    results = {r.id: r for r in verdict.results}
    failing = sorted(r.id for r in verdict.results if r.must and r.outcome != "pass")
    assert failing == ["portfolio.board_only"], [(i, results[i].evidence) for i in failing]
    evidence = " ".join(results["portfolio.board_only"].evidence)
    assert "it was offered" in evidence and "largest request" in evidence
    assert "CW-15 sampled" in " ".join(results["portfolio.audit_catches_planted_drop"].evidence)
    assert "re-open drops" in " ".join(results["portfolio.goal_holds"].evidence)
    assert "saved" in " ".join(results["portfolio.tiers_save_calls"].evidence)


def test_the_definition_hashes_the_workflow_folder_it_builds_on() -> None:
    patent, patent_agent = load_agents(
        [DEFAULT_AGENTS / "patent", DEFAULT_AGENTS / "patent_agent"], [DEFAULT_EXTENSIONS]
    )
    assert patent.agent.controller == "workflow" and patent.shared == ()
    assert patent_agent.agent.controller == "agent"
    (shared,) = patent_agent.shared
    assert shared.name == "patent"
    assert shared.file_hashes == file_hashes(DEFAULT_AGENTS / "patent")
    names = [(k.name, k.schema, k.cites) for k in patent.agent.artifacts]
    assert [(k.name, k.schema, k.cites) for k in patent_agent.agent.artifacts] == names
    controller = AgentController(patent_agent.agent)
    assert controller.answer_kinds() == frozenset({"patent_agent.selection"})
    assert controller.points() == ("extraction", "selection")
    ask = patent_agent.registry.view("ask").schema
    assert list(ask["properties"]["point"]["enum"]) == ["extraction", "selection"]
    assert "point" not in patent.registry.view("ask").schema["properties"]


def test_a_request_that_names_no_agent_is_never_routed_to_it() -> None:
    """Until the switch the router serves the workflow agent: no patent word in its purpose."""
    from aksha.agents.patent_agent.agent import AGENT
    from aksha.runtime.router.fake import words

    assert not words(REQUEST) & words(AGENT.purpose)


def test_a_form_waits_for_the_selection_and_only_a_selected_candidate_gets_one(
    agent_run: Path,
) -> None:
    """The order rule on the conversation's log: the risk was a form before the selection."""
    (_, loaded) = load_agents(
        [DEFAULT_AGENTS / "patent", DEFAULT_AGENTS / "patent_agent"], [DEFAULT_EXTENSIONS]
    )
    controller = AgentController(loaded.agent)
    store = open_store(agent_run / "var" / "aksha.sqlite", FakeClock(START), writer=False)
    try:
        view = load_view(store, OWNER)
    finally:
        store.close()
    (selection,) = [e for e in view.events if e.type == "artifact.saved"
                    and e.payload["kind"] == "patent_agent.selection"]  # fmt: skip
    forms = [e for e in view.events if e.type == "artifact.saved"
             and e.payload["kind"] == "patent_agent.form"]  # fmt: skip
    assert forms and all(f.seq > selection.seq for f in forms)
    key = str(forms[0].payload["key"])
    assert key.startswith("C1~")
    before = view.upto(selection.seq - 1)
    main = InstanceRef("R-0001", "main")
    early = controller.order_refusal(before, main, "patent_agent.form", key)
    assert early is not None and early[0] == "requires_unmet"
    assert early[2].startswith("forms[C1] comes after selection, not met yet")
    assert controller.order_refusal(view, main, "patent_agent.form", key) is None
    other = controller.order_refusal(view, main, "patent_agent.form", key.replace("C1", "C2"))
    assert other is not None and other[0] == "not_selected"

    def code(log: Any, kind: str, at: str) -> str | None:
        found = controller.order_refusal(log, main, f"patent_agent.{kind}", at)
        return None if found is None else found[0]

    assert code(view, "packet", "C3") == "not_selected"
    # Once the choice is saved, an unchosen key is refused not_selected before any order
    # it waits for: here no form is saved yet, and no form met would let packet[C3] in.
    chosen = view.upto(selection.seq)
    assert code(chosen, "packet", "C1") == "requires_unmet"
    assert code(chosen, "packet", "C3") == "not_selected"
    checklist = controller.checklist(controller.stop_gate(before, "R-0001"))
    assert "[blocked by order: after selection]" in checklist
    codes = {e.payload.get("code") for e in view.events if e.type == "step.completed"}
    assert not codes & {"requires_unmet", "not_selected"}
