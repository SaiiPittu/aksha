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
6. A save builds on the latest version ``main`` read of each artifact: reading ``v2``
   after ``v1`` supersedes the ``v1`` read, and a save that never re-read ``v2`` is still
   refused ``read_invalidated`` (ADR-P32 T5).
7. Order rules (ADR-P32 D18): a save before its milestone's ``after`` is met is refused
   ``requires_unmet`` and succeeds once it is met; a save at a key the person did not
   choose is refused ``not_selected``; both refusals re-derive from the log, and the
   pinned checklist marks the item the order blocks.

Every run is also held to the invariant of (1) by :func:`_never_complete_with_a_failing_gate`.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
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
from aksha.runtime.tasks.types import CheckResult, InstanceRef, artifact_keys
from tests.support.agent_bench import RUN, AgentBench, copy_toy_agent, step, toy_fake
from tests.support.loop import Recorder
from tests.support.steps import Crash


@pytest.fixture
def make(tmp_path: Path) -> Iterator[Any]:
    benches: list[AgentBench] = []

    def build(
        model: Any | None = None, *, start: bool = True, reads: bool = False, recall: bool = False
    ) -> AgentBench:
        n = len(benches)
        folder = copy_toy_agent(tmp_path / f"plugins-{n}")
        if reads:
            _add_look_tool(folder)
        if recall:
            _add_recall_tool(folder)
        b = AgentBench(tmp_path / f"aksha-{n}.sqlite", folder, model)
        if start:
            b.start()
        benches.append(b)
        return b

    yield build
    for b in benches:
        _never_complete_with_a_failing_gate(b)
        b.close()


LOOK_TOOL = """

def _look(ctx: Any, args: Mapping[str, Any]) -> ToolOutcome:
    \"\"\"Read one synthetic record: its text, and the read as lineage.\"\"\"
    rid = str(args["id"])
    read = InputRef("record", f"notes/{rid}", "v1")
    return ToolOutcome(Ok({"text": f"record {rid}"}, reads=(read,)))


LOOK = ToolSpec("look", "toy_agent", "read", "Read one record.",
                {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]})
"""


def _add_look_tool(folder: Path) -> None:
    """Give the copied toy a read tool, ``look``, whose result records a tool read."""
    path = folder / "agent.py"
    text = path.read_text(encoding="utf-8")
    text = text.replace("    EffectSpec,\n", "    EffectSpec,\n    InputRef,\n", 1)
    text = text.replace("\nAGENT = Agent(", LOOK_TOOL + "\nAGENT = Agent(", 1)
    tools = 'tools=(ToolDecl(PUBLISH, _never), ToolUse("save_artifact")),'
    assert tools in text
    text = text.replace(tools, tools[:-2] + ", ToolDecl(LOOK, _look)),", 1)
    path.write_text(text, encoding="utf-8")


RECALL_TOOL = """

def _recall(ctx: Any, args: Mapping[str, Any]) -> ToolOutcome:
    \"\"\"The current version of each line saved: its content, and each a recorded read.\"\"\"
    found = ctx.artifacts.latest("toy_agent.line")
    shown = [{"ref": str(v.ref), "content": v.content} for v in found]
    return ToolOutcome(Ok({"versions": shown}, reads=tuple(v.ref.as_input() for v in found)))

RECALL = ToolSpec("recall", "toy_agent", "read", "Read the lines saved so far.",
                  {"type": "object", "properties": {}}, reads_kinds=frozenset({"line"}))
"""


def _add_recall_tool(folder: Path) -> None:
    """Give the copied toy an artifact read tool, ``recall``, that returns each line's
    current version as a recorded read (the shape of an agent's own ``read_artifact``)."""
    path = folder / "agent.py"
    text = path.read_text(encoding="utf-8")
    text = text.replace("\nAGENT = Agent(", RECALL_TOOL + "\nAGENT = Agent(", 1)
    tools = 'tools=(ToolDecl(PUBLISH, _never), ToolUse("save_artifact")),'
    assert tools in text
    text = text.replace(tools, tools[:-2] + ", ToolDecl(RECALL, _recall)),", 1)
    path.write_text(text, encoding="utf-8")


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


class Chatty:
    """The toy's own fake model, replying in plain text at the given turns instead.

    A model on a real provider often answers the person mid-run ("the summary is not done
    yet") without calling a tool; at every other turn this one does the toy's work.
    """

    def __init__(self, inner: Any, text_at: set[str], text: str = "Not done yet.") -> None:
        self.inner, self.text_at, self.text = inner, text_at, text
        self.model_class = inner.model_class
        self.capabilities = inner.capabilities
        self.requests: list[GenerationRequest] = []

    def generate(self, request: GenerationRequest) -> GenerationResult:
        self.requests.append(request)
        if request.step_id in self.text_at:
            return GenerationResult(self.text, (), "text")
        result: GenerationResult = self.inner.generate(request)
        return result


def _users(request: GenerationRequest) -> list[str]:
    return [m.text or "" for m in request.messages if m.role == "user"]


def _decision_after(b: AgentBench, turn: int) -> dict[str, Any]:
    (found,) = [dict(e.payload) for e in b.events("stop.decided")
                if e.payload.get("after_turn") == turn]  # fmt: skip
    return found


def test_text_only_replies_are_messages_and_the_run_still_completes(make: Any) -> None:
    """Three plain-text replies after the person answers: no gate, no veto, run complete.

    The live failure of 1 Dec 2026: a model answered the person in text mid-run, each
    reply was read as a finish, refused, and the third refusal ended the wake blocked.
    Making a text-only reply a finish again fails this test.
    """
    b = make(start=False)
    b.model = Chatty(toy_fake(b.folder), {step(2), step(3), step(4)})
    b.setup = b._setup(b.store)
    b.start()
    _run_to_end(b)
    assert b.ended()["outcome"] == "complete"
    for turn in (2, 3, 4):
        d = _decision_after(b, turn)
        assert (d["candidate"], d["verdict"], d.get("reply")) == ("finish", "continue", True)
        assert "limit" not in d
        assert d["reason"].startswith("Your reply was shown to the person as a message.")
        assert "Still unmet: lines (0 of 2 keys met), summary, summary_saved." in d["reason"]
        assert "Next: lines[n1]: save one line for note n1." in d["reason"]
        # The reply is recorded like any reply: the session thread shows its text.
        assert b.completed(step(turn))["value"]["result"]["text"] == "Not done yet."
    # Only the explicit finish ran the gate, once, and passed.
    gates = [e.payload for e in b.events("completion_check.evaluated")]
    assert [(g["on"], g["ok"]) for g in gates] == [("finish", True)]
    # The next turn reads the nudge as it was recorded, not as a refused finish.
    nudged = _users(b.model.requests[2])  # the request of turn 3, after turn 2's reply
    assert nudged[-1] == _decision_after(b, 2)["reason"]
    assert not any(u.startswith("The runtime did not accept your finish") for u in nudged)


def test_a_reply_is_no_veto_so_explicit_finishes_keep_their_own_limit(make: Any) -> None:
    """Replies are not counted; the third refused ``finish`` still ends ``main``."""
    text = GenerationResult("Working on it.", (), "text")
    finish = _reply(_call("finish", summary="done"))
    model = Recorder([text, finish, text, text, finish, text, finish])
    b = make(model)
    assert b.drive().outcome == "blocked"
    decided = [e.payload for e in b.events("stop.decided") if e.payload["candidate"] == "finish"]
    assert [bool(d.get("reply")) for d in decided] == [True, False, True, True, False, True,
                                                       False]  # fmt: skip
    assert decided[-1]["limit"] == "stop_veto_limit"
    assert decided[-1]["counts"] == {"allowed": 3, "vetoes": 3}
    assert b.ended()["reason"].startswith("blocked: main (stop_veto_limit); unmet: lines[n1]")


def test_a_refused_finish_returns_the_todo_list(make: Any) -> None:
    """The veto's reason and the next context name what is unmet and what to do next."""
    line = _call("save_artifact", kind="line", key="n1", content={"line": "note n1"})
    model = Recorder([_reply(line, _call("finish", 2, summary="done")),
                      _reply(_call("finish", summary="done"))] * 2)  # fmt: skip
    b = make(model)
    b.drive()
    reason = _decision_after(b, 1)["reason"]
    assert reason.startswith(
        "Still unmet: lines (1 of 2 keys met), summary, tone, summary_saved. "
        "Next: lines[n2]: save one line for note n2. Keep working with your tools"
    )
    assert reason.endswith("call finish only when every milestone in the checklist is met.")
    tail = _users(model.requests[1])
    assert tail[-1] == f"The runtime did not accept your finish: {reason}"


def test_the_checklist_is_pinned_in_every_turn_and_rederives_from_the_log(make: Any) -> None:
    """Every request ends with the checklist the log prefix gives; a changed one is caught."""
    b = make(start=False)
    b.model = Chatty(toy_fake(b.folder), {step(2)})
    b.setup = b._setup(b.store)
    b.start()
    _run_to_end(b)
    view = b.view()
    for request in b.model.requests:
        (started,) = [e for e in view.events
                      if e.type == "step.started" and e.step == request.step_id]  # fmt: skip
        before = view.upto(started.seq - 1)
        expected = b.controller.checklist(b.controller.stop_gate(before, RUN))
        pinned = [u for u in _users(request) if u.startswith(agent_module.CHECKLIST_HEAD)]
        assert pinned == [expected], request.step_id
    first, last = (_users(r) for r in (b.model.requests[0], b.model.requests[-1]))
    assert first[-1] == (
        f"{agent_module.CHECKLIST_HEAD}\n"
        "- [unmet] lines: 0 of 2 keys met\n"
        "  - [unmet] lines[n1]: save one line for note n1\n"
        "  - [unmet] lines[n2]: save one line for note n2\n"
        "- [unmet] summary: save the summary [blocked by order: after lines[n1], lines[n2]]\n"
        "- [unmet] tone: ask the person to choose a tone\n"
        "- [unmet] summary_saved (completion check): save the summary\n"
        "Next: lines[n1]: save one line for note n1."
    )
    assert last[-1].endswith(agent_module.ALL_MET)
    assert "- [met] lines: all 2 keys" in last[-1]
    # Replay: every recorded decision re-derives, and a resumed turn rebuilds the same
    # context bytes (the recorded args_hash), because the checklist is read from the log.
    assert [r.walk for r in rederive_decisions(b.setup, RUN) if not r.same] == []


def test_masking_never_drops_the_checklist(make: Any) -> None:
    """With masking forced on every turn, the checklist is still each request's tail."""
    from aksha.runtime.context.types import ContextPolicy

    policy = ContextPolicy(high_water_chars=1, low_water_chars=1, keep_recent_pairs=0,
                           summary=None)  # fmt: skip
    saves = [_call("save_artifact", n, kind="line", key=k, content={"line": f"note {k}"})
             for n, k in ((1, "n1"), (2, "n2"))]  # fmt: skip
    summary = _call("save_artifact", 3, kind="summary", content={"text": "note n1; note n2"})
    publish = _call("publish", 4, text="note n1; note n2")
    model = Recorder([_reply(_call("ask", question="Which tone?")),
                      _reply(*saves, summary, publish), _reply(publish),
                      _reply(_call("finish", summary="done"))])  # fmt: skip
    b = make(model, start=False)
    b.setup = replace(b.setup, context_policy=policy)
    b.start()
    _run_to_end(b)
    masked = [e for e in b.events("step.started") if e.payload.get("masked")]
    assert masked  # the policy did mask
    for request in model.requests:
        assert _users(request)[-1].startswith(agent_module.CHECKLIST_HEAD), request.step_id
    assert _users(model.requests[-1])[-1].endswith(agent_module.ALL_MET)


def test_a_resumed_turn_rebuilds_the_same_checklist(make: Any) -> None:
    """A crash inside a model step: the resumed request hashes as recorded (no mismatch)."""
    clean = make()
    _run_to_end(clean)
    b = make(CrashOnce(Chatty(toy_fake(clean.folder), {step(2)}), step(3)))
    assert b.drive().state == "held"
    b.answer_tone("plain")
    with pytest.raises(Crash):
        b.drive()
    b.restart()
    b.resume()
    assert b.drive().state == "held"
    b.approve_open()
    b.drive()
    assert b.ended()["outcome"] == "complete"
    assert not [e for e in b.events("step.failed") if e.payload.get("code") == "step_mismatch"]


# --- the no-progress limit ----------------------------------------------------------------


N = agent_module.NO_PROGRESS_TURNS


def _big(b: AgentBench) -> None:
    b.start(budget={"model_turns": 40, "tool_calls": 40, "active_ms": 600_000})


def test_the_no_progress_limit_ends_a_model_that_only_talks(make: Any) -> None:
    """N text-only turns in a row change nothing: ``main`` FAIL, the wake blocked."""
    b = make(Recorder([GenerationResult("Still thinking.", (), "text")] * 20), start=False)
    _big(b)
    assert b.drive().outcome == "blocked"
    last = [e.payload for e in b.events("stop.decided") if "after_turn" in e.payload][-1]
    assert last["after_turn"] == N == 12
    assert (last["limit"], last["counts"]) == ("no_progress", {"allowed": N, "turns": N})
    assert b.ended()["reason"].startswith("blocked: main (no_progress); unmet: lines[n1]")
    (gate,) = [e.payload for e in b.events("completion_check.evaluated")]
    assert (gate["on"], gate["ok"]) == ("limit", False)
    assert {u["key"] for u in b.ended()["unknowns"]} >= {"lines[n1]", "summary", "tone"}


def test_the_no_progress_limit_counts_tool_turns_that_change_nothing(make: Any) -> None:
    """A model looping on a refused save is stuck too; a save starts the count again."""
    bad = _reply(_call("save_artifact", kind="nope", content={}))
    good = _reply(_call("save_artifact", 2, kind="line", key="n1", content={"line": "x"}))
    b = make(Recorder([bad] * 5 + [good] + [bad] * 20), start=False)
    _big(b)
    assert b.drive().outcome == "blocked"
    last = [e.payload for e in b.events("stop.decided") if "after_turn" in e.payload][-1]
    assert (last["after_turn"], last["limit"]) == (6 + N, "no_progress")


def test_a_save_that_changes_no_milestone_still_starts_the_count_again(make: Any) -> None:
    """Progress is a save, an ask or a person's input, not only a milestone turning met."""
    text = GenerationResult("Working.", (), "text")

    def line(n: int, said: str) -> GenerationResult:
        return _reply(_call("save_artifact", n, kind="line", key="n1", content={"line": said}))

    b = make(Recorder([line(1, "a")] + [text] * 7 + [line(2, "b")] + [text] * 20), start=False)
    _big(b)
    assert b.drive().outcome == "blocked"
    last = [e.payload for e in b.events("stop.decided") if "after_turn" in e.payload][-1]
    assert (last["after_turn"], last["limit"]) == (9 + N, "no_progress")


def test_a_milestone_that_turns_met_on_its_own_starts_the_window_again(make: Any) -> None:
    """The limit compares the met or unmet state across the last N turns, not only facts.

    The planted check turns met once five model turns are recorded (no save, no ask), so
    the limit fires only N turns after that change, at turn 5 + N, not at turn N.
    """
    from aksha.runtime.tasks.types import CheckResult

    def five_turns(view: Any) -> CheckResult:
        """Met once five model turns are recorded."""
        turns = agent_module.idle_turns(view.log, RUN, "main")
        return CheckResult(ok=len(turns) >= 5, message="wait for five turns")

    b = make(Recorder([GenerationResult("Working.", (), "text")] * 20), start=False)
    tone = replace(b.agent.milestones[2], check=five_turns)
    b.controller = AgentController(replace(b.agent, milestones=(*b.agent.milestones[:2], tone)))
    b.setup = replace(b.setup, controller=b.controller)
    _big(b)
    assert b.drive().outcome == "blocked"
    last = [e.payload for e in b.events("stop.decided") if "after_turn" in e.payload][-1]
    assert (last["after_turn"], last["limit"]) == (5 + N, "no_progress")


def test_the_no_progress_limit_is_a_controller_setting(make: Any) -> None:
    b = make(Recorder([GenerationResult("Hmm.", (), "text")] * 10), start=False)
    b.controller = AgentController(b.agent, no_progress_turns=3)
    b.setup = replace(b.setup, controller=b.controller)
    _big(b)
    assert b.drive().outcome == "blocked"
    last = [e.payload for e in b.events("stop.decided") if "after_turn" in e.payload][-1]
    assert (last["after_turn"], last["limit"]) == (3, "no_progress")
    with pytest.raises(agent_module.ControllerRefused) as caught:
        AgentController(b.agent, no_progress_turns=0)
    assert caught.value.code == "no_progress_invalid"


def test_the_no_progress_limit_ends_a_finished_job_complete(make: Any) -> None:
    """Everything is met but the model never calls finish: the limit runs the gate, DONE."""
    b = make(start=False)
    inner = toy_fake(b.folder)

    class NeverFinishes(Chatty):
        def generate(self, request: GenerationRequest) -> GenerationResult:
            result = super().generate(request)
            if any(c.name == "finish" for c in result.tool_calls):
                return GenerationResult("All saved and published.", (), "text")
            return result

    b.model = NeverFinishes(inner, set())
    b.setup = b._setup(b.store)
    _big(b)
    _run_to_end(b)
    last = [e.payload for e in b.events("stop.decided") if "after_turn" in e.payload][-1]
    assert last["limit"] == "no_progress"
    (gate,) = [e.payload for e in b.events("completion_check.evaluated")]
    assert (gate["on"], gate["ok"]) == ("limit", True)
    # Every nudge after the work was done said to call finish.
    assert all(agent_module.ALL_MET in str(e.payload.get("reason", ""))
               for e in b.events("stop.decided") if e.payload.get("reply"))  # fmt: skip


class Reads(Chatty):
    """The toy's own fake model, reading the record ``read(turn)`` names at those turns."""

    def __init__(self, inner: Any, read: Any) -> None:
        super().__init__(inner, set())
        self.read = read

    def generate(self, request: GenerationRequest) -> GenerationResult:
        turn = int(request.step_id.rsplit("/t", 1)[1])
        rid = self.read(turn)
        if rid is None:
            return super().generate(request)
        self.requests.append(request)
        return _reply(_call("look", turn, id=rid))


def test_a_long_stretch_of_new_reads_is_progress(make: Any) -> None:
    """More reading turns than the limit, each a record not read before, then the work.

    A model on a real provider reads a good deal before its first save (pages, documents,
    searches across items). New evidence starts the count again, so the run completes.
    Counting a new read as no progress ends ``main`` ``no_progress`` at turn N.
    """
    b = make(start=False, reads=True)
    reading = N + 2
    b.model = Reads(toy_fake(b.folder), lambda t: f"r{t}" if t <= reading else None)
    b.setup = b._setup(b.store)
    _big(b)
    _run_to_end(b)
    assert b.ended()["outcome"] == "complete"
    reads = [e for e in b.events("read.recorded") if e.payload["via"] == "tool"]
    assert len({canonical_json(e.payload["input"]) for e in reads}) >= reading
    assert all("limit" not in e.payload for e in b.events("stop.decided"))


def test_reading_the_same_record_again_is_no_progress(make: Any) -> None:
    """A model re-reading one record brings nothing new: the limit ends ``main`` N turns on."""
    b = make(start=False, reads=True)
    b.model = Reads(toy_fake(b.folder), lambda t: "r1")
    b.setup = b._setup(b.store)
    _big(b)
    assert b.drive().outcome == "blocked"
    last = [e.payload for e in b.events("stop.decided") if "after_turn" in e.payload][-1]
    # Turn 1's read was new; the N re-reads after it were not.
    assert (last["after_turn"], last["limit"]) == (1 + N, "no_progress")


def test_the_no_progress_limit_is_off_for_the_workflow_controller() -> None:
    """Only the agent controller's log level carries it: the Task level has no such limit."""
    from aksha.runtime.stop_policy import core

    assert not hasattr(core.TaskPolicy, "no_progress")
    assert "no_progress" not in core.__dict__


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
    lines = [_call("save_artifact", n, kind="line", key=k, content={"line": k})
             for n, k in ((7, "n1"), (8, "n2"))]  # fmt: skip
    summary = _call("save_artifact", 1, kind="summary", content={"text": "S"})
    model = Recorder([_reply(*lines, summary), _reply(_call("publish", 2, text="S"))])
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


# --- 6. a save builds on the latest version read of each artifact ------------------------


def _revise_then_summarise(*, reread: bool) -> list[GenerationResult]:
    """The live run's shape: save lines n1 and n2, read them, save n1 again, maybe read it
    again, then save the summary that builds on it (after every line: its order); then
    only talk."""
    turns = [
        _reply(
            _call("save_artifact", 1, kind="line", key="n1", content={"line": "draft"}),
            _call("save_artifact", 9, kind="line", key="n2", content={"line": "other"}),
        ),
        _reply(_call("recall", 1)),
        _reply(_call("save_artifact", 2, kind="line", key="n1", content={"line": "final"})),
        *([_reply(_call("recall", 2))] if reread else []),
        _reply(_call("save_artifact", 3, kind="summary", content={"text": "final"})),
    ]
    return turns + [GenerationResult("Working.", (), "text")] * (N + 2)


def _summary_save(b: AgentBench, turn: int) -> Mapping[str, Any]:
    return b.completed(step(turn, 1))


def test_reading_the_new_version_supersedes_the_old_read_and_the_save_succeeds(
    make: Any,
) -> None:
    """``main`` read v1, saved v2 over it and read v2: the summary builds on v2 alone.

    Under the agent controller one actor holds every read of the run, so before the
    per-input read generation the v1 read stayed in every later save's lineage and each
    save was refused ``read_invalidated`` however often v2 was read (live run, 2 Dec 2026).
    """
    b = make(Recorder(_revise_then_summarise(reread=True)), start=False, recall=True)
    _big(b)
    b.drive()
    assert _summary_save(b, 5)["outcome"] == "ok"
    (summary,) = [e.payload for e in b.events("artifact.saved")
                  if e.payload["kind"] == "toy_agent.summary"]  # fmt: skip
    lines = [r for r in summary["reads"] if r["id"] == "toy_agent.line/n1"]
    assert [r["version"] for r in lines] == ["v2"]
    # Both reads stay recorded facts; only the lineage of the save drops the superseded one.
    recorded = [e.payload["input"]["version"] for e in b.events("read.recorded")
                if e.payload["input"]["id"] == "toy_agent.line/n1"]  # fmt: skip
    assert recorded == ["v1", "v2"]
    found = rederive_decisions(b.setup, RUN)
    assert found and [r.walk for r in found if not r.same] == []


def test_a_save_that_never_read_the_new_version_is_still_refused(make: Any) -> None:
    """Without the read of v2, ``main``'s latest read of line n1 is v1, which v2 replaced."""
    b = make(Recorder(_revise_then_summarise(reread=False)), start=False, recall=True)
    _big(b)
    b.drive()
    refused = _summary_save(b, 4)
    assert (refused["outcome"], refused["code"]) == ("error", "read_invalidated")
    text = refused["value"]["view"]["text"]
    assert "toy_agent.line/n1@v1 was read, and toy_agent.line/n1@v2 has replaced it" in text
    assert "read the current version, toy_agent.line/n1@v2, then save again" in text
    assert not [e for e in b.events("artifact.saved")
                if e.payload["kind"] == "toy_agent.summary"]  # fmt: skip
    found = rederive_decisions(b.setup, RUN)
    assert found and [r.walk for r in found if not r.same] == []


# --- 7. order rules (D18) -----------------------------------------------------------------


def _post_saved(view: Any) -> CheckResult:
    """A post was saved for this tone."""
    return CheckResult(view.own("post") is not None, f"save the post for tone {view.key}")


def _with_posts(b: AgentBench) -> None:
    """The toy plus ``posts``: one post per tone the person chose, after ``tone``."""
    post = ArtifactKind("post", {"type": "object"}, keyed=True)
    posts = Milestone("posts", writes=("post",), check=_post_saved,
                      for_each=artifact_keys("tone", "tone"), after=("tone",))  # fmt: skip
    agent = replace(b.agent, artifacts=(*b.agent.artifacts, post),
                    milestones=(*b.agent.milestones, posts))  # fmt: skip
    b.controller = AgentController(agent)
    kinds = {**b.loaded.kinds, "toy_agent.post": post}
    b.setup = replace(b.setup, controller=b.controller, agent=agent, kinds=kinds,
                      artifacts=ArtifactStore(kinds))  # fmt: skip


def _ordered_run(make: Any) -> tuple[AgentBench, Recorder]:
    """A post before the tone is chosen, then one for an unchosen tone, then the chosen one."""
    early = _call("save_artifact", 1, kind="post", key="plain", content={"text": "P"})
    ask = _call("ask", 2, question="Which tone?")
    unchosen = _call("save_artifact", 3, kind="post", key="warm", content={"text": "W"})
    chosen = _call("save_artifact", 4, kind="post", key="plain", content={"text": "P"})
    lines = [_call("save_artifact", n, kind="line", key=k, content={"line": k})
             for n, k in ((5, "n1"), (6, "n2"))]  # fmt: skip
    summary = _call("save_artifact", 7, kind="summary", content={"text": "n1; n2"})
    finish = _call("finish", 9, summary="done")
    model = Recorder([_reply(early, ask), _reply(_call("recall", 8), unchosen, chosen),
                      _reply(*lines, summary), _reply(finish)])  # fmt: skip
    b = make(model, start=False, recall=True)
    _with_posts(b)
    b.start()
    assert b.drive().state == "held"
    b.answer_tone("plain")
    result = b.drive()
    assert (result.state, result.outcome) == ("ended", "complete")
    return b, model


def _shown_text(found: Mapping[str, Any]) -> str:
    return str(found["value"]["view"]["text"])


def test_a_save_before_its_after_is_met_is_refused_and_succeeds_once_it_is(make: Any) -> None:
    """``posts[plain]`` comes after ``tone``: refused before the choice, saved after it."""
    b, _ = _ordered_run(make)
    early = b.completed(step(1, 1))
    assert (early["outcome"], early["code"]) == ("error", "requires_unmet")
    text = _shown_text(early)
    assert "posts[plain] comes after tone, not met yet: tone:" in text
    assert "Meet tone first, then save post again." in text
    assert json.loads(text.split("\n", 1)[0])["paths"] == ["/kind"]
    assert b.completed(step(2, 3))["outcome"] == "ok"
    posts = [(e.payload["key"], e.payload["version"]) for e in b.events("artifact.saved")
             if e.payload["kind"] == "toy_agent.post"]  # fmt: skip
    assert posts == [("plain", 1)]  # the refused save committed nothing


def test_a_save_for_a_key_the_person_did_not_choose_is_refused_not_selected(make: Any) -> None:
    b, _ = _ordered_run(make)
    unchosen = b.completed(step(2, 2))
    assert (unchosen["outcome"], unchosen["code"]) == ("error", "not_selected")
    text = _shown_text(unchosen)
    assert "warm is not among the keys the person chose: tone lists plain." in text
    assert json.loads(text.split("\n", 1)[0])["paths"] == ["/key"]
    # Before any choice, the order refuses first; a key the choice lists is allowed.
    main = InstanceRef(RUN, "main")
    assert b.controller.order_refusal(b.view(), main, "toy_agent.post", "plain") is None
    assert b.controller.order_refusal(b.view(), main, "toy_agent.post", "plain~x") is None
    warm = b.controller.order_refusal(b.view(), main, "toy_agent.post", "warm~x")
    assert warm is not None and warm[0] == "not_selected"
    assert b.controller.order_refusal(b.view(), main, "toy_agent.note", "warm") is None


def test_the_order_refusals_are_a_pure_function_of_the_log_and_replay_rederives(
    make: Any,
) -> None:
    """Each refusal recomputes from the log before its step; every decision re-derives."""
    b, _ = _ordered_run(make)
    view = b.view()
    main = InstanceRef(RUN, "main")
    for at, key, code in ((step(1, 1), "plain", "requires_unmet"),
                          (step(2, 2), "warm", "not_selected")):  # fmt: skip
        (started,) = [e for e in view.events if e.type == "step.started" and e.step == at]
        again = b.controller.order_refusal(view.upto(started.seq - 1), main, "toy_agent.post", key)
        assert again is not None and again[0] == code == b.completed(at)["code"]
        assert again[2] in _shown_text(b.completed(at))
    assert [r.walk for r in rederive_decisions(b.setup, RUN) if not r.same] == []


def test_the_checklist_marks_the_item_an_order_blocks(make: Any) -> None:
    """Before the choice ``posts`` waits for ``tone``; after it, ``posts[plain]`` is free."""
    b, model = _ordered_run(make)
    first, second = (_users(r)[-1] for r in model.requests[:2])
    assert (
        "- [unmet] posts: tone has no record yet, so posts has no keys to check "
        "[blocked by order: after tone]"
    ) in first.splitlines()
    assert "  - [unmet] posts[plain]: save the post for tone plain" in second.splitlines()
    assert "blocked by order" not in second.split("posts", 1)[1]
    gate = b.controller.stop_gate(b.view().upto(0), RUN)
    assert b.controller.blocked_by(gate, "posts", None)[0].item == "tone"
    assert b.controller.blocked_by(gate, "lines", "n1") == ()


def _tone_after_lines(b: AgentBench, *, options: bool = True) -> None:
    """The toy with ``tone`` after ``lines``; with no options when ``options`` is False."""
    tone = next(m for m in b.agent.milestones if m.name == "tone")
    asks = tone.asks if options else replace(tone.asks, options=lambda view: ())
    moved = replace(tone, after=("lines",), asks=asks)
    milestones = tuple(moved if m.name == "tone" else m for m in b.agent.milestones)
    agent = replace(b.agent, milestones=milestones)
    b.controller = AgentController(agent)
    b.setup = replace(b.setup, controller=b.controller, agent=agent)


def _no_answer_save_refused(b: AgentBench) -> None:
    """No step was refused by order: the answer step's save went through."""
    codes = {e.payload.get("code") for e in b.events("step.completed")}
    assert not codes & {"requires_unmet", "not_selected"}


def test_the_runtime_saves_an_answer_its_milestones_after_does_not_allow_yet(
    make: Any,
) -> None:
    """``tone`` after ``lines``: an ask before any line is answered, and the answer is saved.

    Asking is never refused by order, so the runtime's save of the answer is not either:
    the turn after the answer saves the tone and the run carries on to complete.
    """
    ask = _call("ask", 1, question="Which tone?")
    lines = [_call("save_artifact", n, kind="line", key=k, content={"line": k})
             for n, k in ((2, "n1"), (3, "n2"))]  # fmt: skip
    summary = _call("save_artifact", 4, kind="summary", content={"text": "n1; n2"})
    finish = _call("finish", 5, summary="ok")
    model = Recorder([_reply(ask), _reply(*lines, summary), _reply(finish)])
    b = make(model, start=False)
    _tone_after_lines(b)
    b.start()
    main = InstanceRef(RUN, "main")
    early = b.controller.order_refusal(b.view(), main, "toy_agent.tone", None)
    assert early is not None and early[0] == "requires_unmet"  # a tool's save is refused
    assert b.drive().state == "held"
    b.answer_tone("plain")
    result = b.drive()
    _no_answer_save_refused(b)
    assert (result.state, result.outcome) == ("ended", "complete")
    (tone,) = [e.payload for e in b.events("artifact.saved")
               if e.payload["kind"] == "toy_agent.tone"]  # fmt: skip
    assert tone["version"] == 1


def test_the_runtime_records_an_empty_choice_its_milestones_after_does_not_allow_yet(
    make: Any,
) -> None:
    """An ask with nothing to choose, before any line: the next turn records the empty choice."""
    ask = _call("ask", 1, question="Which tone?")
    model = Recorder([_reply(ask)], rule=lambda r: GenerationResult("waiting", (), "text"))
    b = make(model, start=False)
    _tone_after_lines(b, options=False)
    b.start()
    b.drive()
    assert b.completed(step(1, 1))["code"] == "nothing_to_choose"
    _no_answer_save_refused(b)
    saved = [e.payload for e in b.events("artifact.saved") if e.payload["kind"] == "toy_agent.tone"]
    assert [p["answer"] for p in saved] == [""]
    assert len(model.requests) >= 2  # the run went on past the empty choice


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
