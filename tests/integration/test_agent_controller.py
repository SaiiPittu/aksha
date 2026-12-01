"""The agent controller on the agent-style toy (ADR-P32 stage 7), through the real kernel.

The model chooses every step; the runtime keeps every guarantee. Each test drives the
toy_agent's run on SQLite with the durable step executor, the outbox worker and real
stop-policy evaluation, and checks one guarantee in a way that fails when the code that
enforces it is removed:

1. No wake ends ``complete`` while a milestone check fails: a finish is vetoed, the veto
   limit ends the wake ``blocked`` with the unmet milestones as unknowns, and the root
   runs the gate again, so even a level that wrongly passes ``main`` cannot end it complete.
2. A model's save of a kind a person's choice saves is refused ``answer_only``; the
   runtime saves it from the answer.
3. An approval-requiring tool waits for a person, and the approval is bound to the exact
   arguments: other arguments ask again and run nothing.
4. A crash mid-run resumes to the same result without repeating an effect.
5. Replay re-derives every recorded decision from its log prefix.

Every run is also held to the invariant of (1) by :func:`_never_complete_with_a_failing_gate`.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from aksha.runtime.artifacts.store import ArtifactStore
from aksha.runtime.artifacts.types import ArtifactKind
from aksha.runtime.canonical import canonical_json
from aksha.runtime.controllers import agent as agent_module
from aksha.runtime.controllers.agent import NO_TREE, AgentController, LogPolicy
from aksha.runtime.controllers.workflow import WorkflowController
from aksha.runtime.definitions.types import Milestone
from aksha.runtime.events.envelope import NewEvent
from aksha.runtime.inputs.types import INPUT_QUEUED
from aksha.runtime.interrupts.approvals import approvals
from aksha.runtime.interrupts.commands import approve
from aksha.runtime.loop.rederive import rederive_decisions
from aksha.runtime.models.types import GenerationRequest, GenerationResult, ToolCall
from aksha.runtime.stop_policy.types import Verdict
from aksha.runtime.tasks.tree import compile_tree
from aksha.runtime.tasks.types import InstanceRef, artifact_keys
from tests.support.agent_bench import RUN, AgentBench, copy_toy_agent, step, toy_fake
from tests.support.loop import Recorder
from tests.support.steps import Crash


@pytest.fixture
def make(tmp_path: Path) -> Iterator[Any]:
    benches: list[AgentBench] = []

    def build(model: Any | None = None, *, start: bool = True) -> AgentBench:
        n = len(benches)
        folder = copy_toy_agent(tmp_path / f"plugins-{n}")
        b = AgentBench(tmp_path / f"aksha-{n}.sqlite", folder, model)
        if start:
            b.start()
        benches.append(b)
        return b

    yield build
    for b in benches:
        _never_complete_with_a_failing_gate(b)
        b.close()


def _never_complete_with_a_failing_gate(b: AgentBench) -> None:
    """The invariant every run here keeps: ``complete`` only when the stop gate passes."""
    ended = [e.payload for e in b.events("run.ended")]
    if ended and ended[-1]["outcome"] == "complete":
        gate = b.controller.stop_gate(b.view(), RUN)
        assert gate.ok, gate.message()


def _call(name: str, n: int = 1, **args: Any) -> ToolCall:
    return ToolCall(f"call-{name}-{n}", name, args)


def _reply(*calls: ToolCall) -> GenerationResult:
    return GenerationResult(None, calls, "tool_calls")


def _run_to_end(b: AgentBench) -> None:
    """Drive the toy's whole script: the choice of tone, the approval, then the finish."""
    assert b.drive().state == "held"
    b.answer_tone("plain")
    assert b.drive().state == "held"
    b.approve_open()
    result = b.drive()
    assert (result.state, result.outcome) == ("ended", "complete")


# --- the toy runs, end to end ----------------------------------------------------------


def test_the_toy_agent_runs_to_complete_through_the_kernel(make: Any) -> None:
    """Ask, the runtime's save of the choice, saves, an approved publish, the stop gate."""
    b = make()
    assert b.setup.tree is NO_TREE and b.setup.control() is b.controller
    assert b.controller.kind == "agent"
    assert WorkflowController(compile_tree("t", ())).kind == "workflow"
    _run_to_end(b)
    assert b.ended()["outcome"] == "complete"
    assert len(b.board.rows) == 1
    (row,) = b.board.rows.values()
    assert row["text"] == "note n1 in one line; note n2 in one line"
    # The choice was saved by the runtime from the person's answer, never by the model.
    derived = b.completed(f"{step(2, 1)}/derived")
    assert derived["outcome"] == "ok"
    saved = {str(e.payload["kind"]): e.payload for e in b.events("artifact.saved")}
    assert saved["toy_agent.tone"]["origin"] == "choice"
    # Each kind's slot is owned by the milestone that writes it.
    writers = {(str(e.payload["kind"]), e.payload["writer"]["task_path"])
               for e in b.events("artifact.saved")}  # fmt: skip
    assert writers == {("toy_agent.line", "lines"), ("toy_agent.summary", "summary"),
                       ("toy_agent.tone", "tone")}  # fmt: skip
    # The finish ran the stop gate once and recorded it with the decision.
    (gate,) = [e.payload for e in b.events("completion_check.evaluated")]
    assert (gate["task"], gate["on"], gate["check"], gate["ok"]) == (
        "main", "finish", "stop_gate", True)  # fmt: skip
    # The approval's facts read the controller's approval view: the saved summary.
    (requested,) = [e.payload for e in b.events("approval.requested")]
    assert requested["body"]["facts"] == {"text": row["text"], "summary": row["text"]}


def test_the_frame_carries_the_request_and_the_milestone_contract(make: Any) -> None:
    model = Recorder([_reply(_call("finish", summary="done"))] * 3)
    b = make(model)
    b.drive()
    first = model.requests[0]
    users = [m.text or "" for m in first.messages if m.role == "user"]
    assert users[0] == "Summarise the notes: n1, n2."
    assert users[1].startswith("Milestones, checked in code when you call finish:")
    assert "- lines: saves line, one per key of notes. A line was saved for this key." in users[1]
    assert {t.name for t in first.tools} == {"ask", "finish", "publish", "save_artifact"}


# --- 1. no wake ends complete with a failing milestone -----------------------------------


def test_a_finish_with_a_failing_milestone_is_vetoed_and_never_ends_complete(make: Any) -> None:
    """Three finishes with only one line saved: two vetoes, then FAIL and a blocked wake."""
    line = _call("save_artifact", kind="line", key="n1", content={"line": "note n1"})
    finish = _call("finish", 2, summary="done")
    model = Recorder([_reply(line, finish), _reply(finish), _reply(finish)])
    b = make(model)
    result = b.drive()
    assert (result.state, result.outcome) == ("ended", "blocked")
    decided = [e.payload for e in b.events("stop.decided")]
    finishes = [d for d in decided if d["candidate"] == "finish"]
    assert [d["verdict"] for d in finishes] == ["continue", "continue", "stop"]
    assert "lines[n2]: save one line for note n2" in finishes[0]["reason"]
    assert finishes[-1]["limit"] == "stop_veto_limit"
    ended = b.ended()
    assert list(ended["blockers"]) == ["main"]
    unknowns = {u["key"] for u in ended["unknowns"]}
    assert unknowns == {"lines[n2]", "summary", "tone"}


def test_a_finish_with_a_persons_input_pending_takes_another_turn_and_is_no_veto(
    make: Any,
) -> None:
    """A follow-up queued for ``main`` holds its finish back before the gate (ADR-P27 D4)."""
    finish = _call("finish", 1, summary="done")
    b = make(Recorder([_reply(finish)] * 6))
    queued = {"input_id": "IN-0001", "lane": "follow_up", "text": "one more thing",
              "instance": None, "by": "person", "command_id": "c-1"}  # fmt: skip
    b.store.append("o", "U4", (NewEvent(INPUT_QUEUED, queued, run=RUN),))
    b.drive()
    finishes = [e.payload for e in b.events("stop.decided") if e.payload["candidate"] == "finish"]
    # The first finish reads the person's input: no gate, no veto, the input consumed.
    assert finishes[0]["inputs"] == ("IN-0001",)
    assert finishes[0]["reason"].endswith("one more thing")
    assert [f["verdict"] for f in finishes] == ["continue", "continue", "continue", "stop"]
    assert finishes[-1]["counts"] == {"allowed": 3, "vetoes": 3}
    assert len(b.events("completion_check.evaluated")) == 3


def test_text_only_replies_are_finishes_and_hit_the_same_gate(make: Any) -> None:
    model = Recorder([GenerationResult("All done.", (), "text")] * 3)
    b = make(model)
    assert b.drive().outcome == "blocked"
    gates = [e.payload for e in b.events("completion_check.evaluated")]
    assert [(g["check"], g["ok"]) for g in gates] == [("stop_gate", False)] * 3
    finishes = [e.payload for e in b.events("stop.decided") if e.payload["candidate"] == "finish"]
    assert [f["verdict"] for f in finishes] == ["continue", "continue", "stop"]
    assert finishes[-1]["limit"] == "stop_veto_limit"


def test_the_root_runs_the_gate_again_before_it_ends_a_wake_complete(
    make: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A level below the root that wrongly passes ``main`` cannot end the wake complete.

    The planted bug makes ``main``'s level answer DONE to every finish; the root's own
    gate still refuses ``complete``. Removing the root's check makes this test fail.
    """
    real = LogPolicy.judge

    def lenient(self: LogPolicy, view: Any, c: Any) -> Verdict:
        if c.kind == "finish":
            return Verdict("done")
        return real(self, view, c)

    monkeypatch.setattr(LogPolicy, "judge", lenient)
    b = make(Recorder([_reply(_call("finish", summary="done"))]))
    result = b.drive()
    assert result.outcome == "blocked"
    assert b.ended()["reason"].startswith("blocked: lines[n1]")


def test_a_check_that_raises_fails_main_at_once(make: Any) -> None:
    """Another turn cannot clear a check that raises: ``main`` fails on the first finish."""
    b = make(Recorder([_reply(_call("finish", summary="done"))]))

    def broken(view: Any) -> Any:
        raise RuntimeError("bug in a check")

    first = replace(b.agent.milestones[0], check=broken)
    b.controller = AgentController(replace(b.agent, milestones=(first, *b.agent.milestones[1:])))
    b.setup = replace(b.setup, controller=b.controller)
    assert b.drive().outcome == "blocked"
    (gate,) = [e.payload for e in b.events("completion_check.evaluated")]
    assert (gate["ok"], gate["code"]) == (False, "check_raised")
    finishes = [e.payload for e in b.events("stop.decided") if e.payload["candidate"] == "finish"]
    assert [f["verdict"] for f in finishes] == ["stop"]


# --- 2. the choice binding --------------------------------------------------------------


def test_a_model_save_of_a_choice_kind_is_refused_answer_only(make: Any) -> None:
    pick = _call("save_artifact", kind="tone", content={"tone": ["warm"]})
    model = Recorder([_reply(pick), _reply(_call("finish", 2, summary="done"))] * 2)
    b = make(model)
    b.drive()
    refused = b.completed(step(1, 1))
    assert (refused["outcome"], refused["code"]) == ("error", "answer_only")
    assert [e for e in b.events("artifact.saved") if e.payload["kind"] == "toy_agent.tone"] == []
    assert b.controller.answer_kinds() == frozenset({"toy_agent.tone"})
    # The model is never offered the choice kind as something it may save.
    save = next(t for t in model.requests[0].tools if t.name == "save_artifact")
    assert "toy_agent.tone" not in save.description


# --- 3. approvals bound to the exact action --------------------------------------------


def test_an_approval_waits_and_is_bound_to_the_exact_arguments(make: Any) -> None:
    """Approve publishing "A"; a publish of "B" asks again and runs nothing; then both run."""
    a, other = _call("publish", 1, text="A"), _call("publish", 2, text="B")
    model = Recorder([_reply(a), _reply(other), _reply(a), _reply(other)])
    b = make(model)
    assert b.drive().state == "held"
    assert b.board.rows == {} and approvals(b.view())["A-0001"].state == "requested"
    first = b.approve_open()
    assert first == "A-0001"
    assert b.drive().state == "held"  # "B" is another action: a second request, nothing sent
    assert b.board.rows == {}
    found = approvals(b.view())
    assert (found["A-0001"].state, found["A-0002"].state) == ("granted", "requested")
    assert b.completed(step(2, 1))["outcome"] == "ok"  # recorded as the approval request
    approve(b.store, "o", "A-0002", found["A-0002"].signature, by="reviewer")
    b.model.replies.append(_reply(_call("finish", 5, summary="done")))
    b.drive()
    sent = sorted(row["text"] for row in b.board.rows.values())
    assert sent == ["A", "B"]
    found = approvals(b.view())
    assert (found["A-0001"].state, found["A-0002"].state) == ("used", "used")


def test_the_approval_facts_read_the_controllers_approval_view(
    make: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The rule's ``facts`` reads ``approval_view``: a summary saved first is in the body."""
    summary = _call("save_artifact", 1, kind="summary", content={"text": "S"})
    model = Recorder([_reply(summary), _reply(_call("publish", 2, text="S"))])
    b = make(model)
    assert b.drive().state == "held"
    (requested,) = [e.payload for e in b.events("approval.requested")]
    assert requested["body"]["facts"] == {"text": "S", "summary": "S"}
    seen = b.controller.approval_view(b.view(), InstanceRef(RUN, "main"))
    assert seen.latest("summary").content == {"text": "S"}


# --- the listed-keys refusal for an artifact key source ---------------------------------


def _planned(b: AgentBench) -> AgentController:
    """The toy with its lines fanned out over a ``plan`` artifact ``main`` writes."""
    plan = ArtifactKind("plan", {"type": "object"})
    planned = Milestone("plan", writes=("plan",), check=b.agent.completion[0])
    lines = replace(b.agent.milestones[0], for_each=artifact_keys("plan", "keys"))
    agent = replace(b.agent, artifacts=(*b.agent.artifacts, plan),
                    milestones=(planned, lines, *b.agent.milestones[1:]))  # fmt: skip
    return AgentController(agent)


def test_a_save_that_lists_keys_badly_is_refused_key_invalid(make: Any) -> None:
    """A ``for_each`` over an artifact refuses a save whose listed keys are not keys."""
    not_a_list = _call("save_artifact", 1, kind="plan", content={"keys": "n1"})
    bad_key = _call("save_artifact", 2, kind="plan", content={"keys": ["n1", "a/b"]})
    good = _call("save_artifact", 3, kind="plan", content={"keys": ["n1"]})
    model = Recorder([_reply(not_a_list, bad_key, good)] + [_reply(_call("finish", 4))] * 3)
    b = make(model, start=False)
    b.controller = _planned(b)
    kinds = {**b.loaded.kinds, "toy_agent.plan": ArtifactKind("plan", {"type": "object"})}
    b.setup = replace(b.setup, controller=b.controller, agent=b.controller.agent, kinds=kinds,
                      artifacts=ArtifactStore(kinds))  # fmt: skip
    b.start()
    b.drive()
    first, second = b.completed(step(1, 1)), b.completed(step(1, 2))
    assert (first["outcome"], first["code"]) == ("error", "key_invalid")
    assert (second["outcome"], second["code"]) == ("error", "key_invalid")
    assert b.completed(step(1, 3))["outcome"] == "ok"
    shown = [json.loads(r["value"]["view"]["text"]) for r in (first, second)]
    assert [x["paths"] for x in shown] == [["/content/keys"], ["/content/keys/1"]]
    plans = [e for e in b.events("artifact.saved") if e.payload["kind"] == "toy_agent.plan"]
    assert len(plans) == 1  # only the save that lists keys was kept
    refuse = b.controller.listed_key_refusal
    assert refuse("toy_agent.plan", {"keys": "n1"})[0] == "/content/keys"
    assert refuse("toy_agent.plan", {"keys": ["n1", "a/b"]})[0] == "/content/keys/1"
    assert refuse("toy_agent.plan", {"keys": ["n1"]}) is None
    assert refuse("toy_agent.line", {"keys": "n1"}) is None


# --- 4. crash-safe resume ---------------------------------------------------------------


class CrashOnce:
    """The toy's fake model, killed once when asked for ``at``."""

    def __init__(self, inner: Any, at: str) -> None:
        self.inner, self.at, self.done = inner, at, False
        self.model_class = inner.model_class
        self.capabilities = inner.capabilities

    def generate(self, request: GenerationRequest) -> GenerationResult:
        if request.step_id == self.at and not self.done:
            self.done = True
            raise Crash(f"killed while asking the model for {self.at}")
        result: GenerationResult = self.inner.generate(request)
        return result


def _produced(b: AgentBench) -> tuple[str, str, int, list[str]]:
    contents = sorted(
        canonical_json({"kind": e.payload["kind"], "key": e.payload.get("key"),
                        "writer": e.payload["writer"]})
        for e in b.events("artifact.saved")
    )  # fmt: skip
    return (b.ended()["outcome"], canonical_json(contents), len(b.board.rows),
            sorted(r["text"] for r in b.board.rows.values()))  # fmt: skip


def test_a_crash_inside_the_effect_resumes_without_sending_twice(make: Any) -> None:
    clean = make()
    _run_to_end(clean)
    b = make()
    assert b.drive().state == "held"
    b.answer_tone("plain")
    assert b.drive().state == "held"
    b.approve_open()
    b.board.crash_after_apply = True  # the board lands the row, then the process dies
    with pytest.raises(Crash):
        b.drive()
    assert len(b.board.rows) == 1
    b.board.crash_after_apply = False
    b.restart()
    b.resume()
    assert _produced(b) == _produced(clean)
    assert len(b.board.applied) == 1  # resume asked the board by key; it never posted again


def test_a_crash_inside_a_model_step_resumes_to_the_same_result(make: Any) -> None:
    clean = make()
    _run_to_end(clean)
    b = make(CrashOnce(toy_fake(clean.folder), step(4)))
    assert b.drive().state == "held"
    b.answer_tone("plain")
    assert b.drive().state == "held"
    b.approve_open()
    with pytest.raises(Crash):
        b.drive()
    b.restart()
    b.resume()
    assert _produced(b) == _produced(clean)
    assert len(b.board.applied) == 1
    assert [r.walk for r in rederive_decisions(b.setup, RUN) if not r.same] == []


# --- 5. replay re-derives every recorded decision ----------------------------------------


def test_replay_rederives_every_recorded_decision(make: Any) -> None:
    b = make()
    _run_to_end(b)
    found = rederive_decisions(b.setup, RUN)
    evaluated = [e for e in b.events("stop.decided") if "seq_read" in e.payload]
    assert len(found) == len(evaluated) >= 8
    assert [r.walk for r in found if not r.same] == []


def test_rederivation_catches_a_controller_that_decides_differently(
    make: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same prefix must give the same record: a changed answer is reported."""
    b = make()
    _run_to_end(b)
    real = AgentController.turns_used
    monkeypatch.setattr(AgentController, "turns_used",
                        lambda self, log, run, i: real(self, log, run, i) + 1)  # fmt: skip
    changed = [r.walk for r in rederive_decisions(b.setup, RUN) if not r.same]
    assert changed  # every CONTINUE records a turn number the planted count moves


# --- the sentinel tree and the refusals -------------------------------------------------


def test_the_sentinel_tree_raises_on_every_read() -> None:
    for name in ("node", "kind", "walk", "nodes", "key_source", "agent", "reads"):
        with pytest.raises(agent_module.TreeTouched):
            getattr(NO_TREE, name)


def test_a_milestone_view_has_no_tree_questions(make: Any) -> None:
    b = make(start=False)
    view = b.controller.check_view(b.view(), InstanceRef(RUN, "main"))
    with pytest.raises(AttributeError):
        view.child_status("x")
    with pytest.raises(AttributeError):
        view.spent()


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"stop_policies": ("planted",)}, "stop_policies_unbuilt"),
        ({"invalidation": "rebuild"}, "invalidation_unbuilt"),
        ({"controller": "workflow"}, "controller_mismatch"),
    ],
)
def test_the_controller_refuses_what_this_cut_cannot_run(
    make: Any, change: dict[str, Any], code: str
) -> None:
    b = make(start=False)
    changed = replace(b.agent, **change)
    with pytest.raises(agent_module.ControllerRefused) as caught:
        AgentController(changed)
    assert caught.value.code == code


def test_two_person_points_are_refused_until_named_interrupts(make: Any) -> None:
    b = make(start=False)
    asking = replace(b.agent.milestones[0], asks=b.agent.milestones[2].asks)
    changed = replace(b.agent, milestones=(asking, *b.agent.milestones[1:]))
    with pytest.raises(agent_module.ControllerRefused) as caught:
        AgentController(changed)
    assert caught.value.code == "points_unbuilt"
