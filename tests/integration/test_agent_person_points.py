"""Named person points and the general pieces the agent-style Patent agent needs (ADR-P32).

Each test drives a variant of the agent-style toy (``tests/fixtures/agents/toy_agent``,
its ``agent.py`` edited in the copy) through the real kernel, and fails when the code it
names is removed:

1. Two milestones that ask are two named points (T10): ``ask`` must name one, the raise
   records it, an input and a choice are each raised at their own point, and the runtime
   still saves the choice from the answer (``AgentController.declared_choice``,
   ``loader_added_decls``, ``loop/calls._asked``).
2. ``chosen_by_person`` passes as a milestone check: the saved choice's writer is the
   milestone that owns the kind (``MilestoneView.owner``), not ``main``.
3. An empty choice is recorded only once ``main`` asked and was told there was nothing to
   choose, never at a turn that did not ask (``MilestoneView.empty_choice_due``); and an
   empty choice recorded at an ``ask`` made before the options' sources were saved does
   not pass once the options are not empty: the stop gate refuses ``finish`` until the
   person answers a fresh ask (``chosen_by_person``, its ``option_codes`` re-check).
4. A ``for_each`` key source's ``unless`` leaves keys out of the stop gate, as the
   workflow scheduler leaves them out of a fan-out (``AgentController._milestone_items``).
5. Two points that each save a choice are refused ``points_unbuilt``.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from aksha.runtime.controllers.agent import AgentController, ControllerRefused
from aksha.runtime.interrupts.commands import answer
from aksha.runtime.models.types import GenerationResult, ToolCall
from aksha.runtime.tasks.choices import chosen_by_person
from aksha.runtime.tasks.types import InstanceRef
from aksha.runtime.tasks.view import TaskView
from tests.support.agent_bench import OWNER, RUN, AgentBench, copy_toy_agent, step
from tests.support.loop import Recorder

SUMMARY_ASKS = """            after=("lines",),
            finalizer=True,
        ),"""
"""The toy's summary milestone, where a second person point is planted."""


def _call(name: str, n: int = 1, **args: Any) -> ToolCall:
    return ToolCall(f"call-{name}-{n}", name, args)


def _reply(*calls: ToolCall) -> GenerationResult:
    return GenerationResult(None, calls, "tool_calls")


def _edit(folder: Path, old: str, new: str) -> None:
    path = folder / "agent.py"
    text = path.read_text(encoding="utf-8")
    assert old in text, old
    path.write_text(text.replace(old, new), encoding="utf-8")


@pytest.fixture
def bench(tmp_path: Path) -> Iterator[Any]:
    made: list[AgentBench] = []

    def build(model: Any, *edits: tuple[str, str]) -> AgentBench:
        folder = copy_toy_agent(tmp_path / f"plugins-{len(made)}")
        for old, new in edits:
            _edit(folder, old, new)
        b = AgentBench(tmp_path / f"aksha-{len(made)}.sqlite", folder, model)
        b.start()
        made.append(b)
        return b

    yield build
    for b in made:
        b.close()


TWO_POINTS = (
    SUMMARY_ASKS,
    SUMMARY_ASKS.replace(
        "finalizer=True,", 'finalizer=True,\n            asks=DeclaredInterrupt("input", "length"),'
    ),
)
"""The summary milestone asks too: the toy gets an input point beside its choice of tone."""


def _lines_and_summary(n: int) -> list[ToolCall]:
    return [
        _call("save_artifact", n, kind="line", key="n1", content={"line": "one"}),
        _call("save_artifact", n + 1, kind="line", key="n2", content={"line": "two"}),
        _call("save_artifact", n + 2, kind="summary", content={"text": "one; two"}),
        _call("finish", n + 3, summary="done"),
    ]


def _raised(b: AgentBench) -> list[Any]:
    return [e.payload for e in b.events("interrupt.raised")]


def _answer(b: AgentBench, payload: Any, text: str) -> None:
    answer(b.store, OWNER, str(payload["interrupt"]), by="person", text=text)


def test_two_asking_milestones_are_two_named_points(bench: Any) -> None:
    model = Recorder([
        _reply(_call("ask", question="Which tone?", point="tone")),
        _reply(_call("ask", 2, question="How long?", point="summary")),
        _reply(*_lines_and_summary(3)),
    ])  # fmt: skip
    b = bench(model, TWO_POINTS)
    assert b.controller.points() == ("summary", "tone")
    schema = b.loaded.registry.view("ask").schema
    assert list(schema["properties"]["point"]["enum"]) == ["summary", "tone"]
    assert "point" in schema["required"]
    assert "ask(point='tone')" in b.controller.contract()
    main = InstanceRef(RUN, "main")
    assert b.controller.declared_choice(main, None) is None
    assert b.controller.declared_choice(main, "nope") is None
    point = b.controller.declared_choice(main, "summary")
    assert point is not None and point.kind == "input"

    assert b.drive().state == "held"
    (tone,) = _raised(b)
    assert (tone["kind"], tone["point"], list(tone["options"])) == (
        "choice", "tone", ["plain", "warm"])  # fmt: skip
    _answer(b, tone, "plain")
    assert b.drive().state == "held"
    length = _raised(b)[1]
    assert (length["kind"], length["point"], length["label"]) == ("input", "summary", "length")
    assert "options" not in length
    _answer(b, length, "short")
    result = b.drive()
    assert (result.state, result.outcome) == ("ended", "complete")
    saved = {e.payload["kind"]: e.payload for e in b.events("artifact.saved")}
    # The runtime saved the choice from the answer, at the point that saves one.
    assert saved["toy_agent.tone"]["origin"] == "choice"
    assert saved["toy_agent.tone"]["writer"]["task_path"] == "tone"


def test_an_ask_that_names_no_declared_point_is_refused(bench: Any) -> None:
    model = Recorder([
        _reply(_call("ask", question="Which tone?")),
        _reply(_call("ask", 2, question="Which tone?", point="lines")),
        _reply(_call("finish", 3, summary="done")),
    ] + [_reply(_call("finish", 4, summary="done"))] * 3)  # fmt: skip
    b = bench(model, TWO_POINTS)
    b.drive()
    assert _raised(b) == []
    for turn in (1, 2):
        refused = b.completed(step(turn, 1))
        assert (refused["outcome"], refused["code"]) == ("refused", "schema")


def test_chosen_by_person_passes_as_a_milestone_check(bench: Any) -> None:
    """The choice's writer is the milestone that owns the kind, so the check finds it."""
    model = Recorder([
        _reply(_call("ask", question="Which tone?")),
        _reply(*_lines_and_summary(2)),
    ])  # fmt: skip
    b = bench(model)
    assert b.drive().state == "held"
    b.answer_tone("warm")
    assert b.drive().outcome == "complete"
    main = InstanceRef(RUN, "main")
    view = b.controller.check_view(b.view(), main)
    assert view.owner("tone") == "tone" and view.owner("line") == "lines"
    assert chosen_by_person(view).ok
    # A view that names the actor as the owner (the workflow reading) finds no choice of it.
    assert not chosen_by_person(TaskView(view.log, view.tree, main)).ok
    tone = replace(b.agent.milestones[2], check=chosen_by_person)
    gated = AgentController(replace(b.agent, milestones=(*b.agent.milestones[:2], tone)))
    assert gated.stop_gate(b.view(), RUN).ok


NO_TONES = ('    return (("plain", "Plain"), ("warm", "Warm"))', "    return ()")
"""The toy's options built empty: there is nothing to choose."""


def test_an_empty_choice_is_recorded_only_after_main_asked(bench: Any) -> None:
    model = Recorder([
        _reply(_call("save_artifact", kind="line", key="n1", content={"line": "one"})),
        _reply(_call("ask", 2, question="Which tone?")),
        _reply(_call("finish", 3, summary="done")),
    ] + [_reply(_call("finish", 4, summary="done"))] * 3)  # fmt: skip
    b = bench(model, NO_TONES)
    b.drive()
    asked = b.completed(step(2, 1))
    assert (asked["outcome"], asked["code"]) == ("error", "nothing_to_choose")
    tones = [e for e in b.events("artifact.saved") if e.payload["kind"] == "toy_agent.tone"]
    assert len(tones) == 1, "recorded once, and only after the ask"
    assert tones[0].step == f"{step(3, 1)}/derived"
    assert (tones[0].payload["origin"], tones[0].payload.get("answer")) == ("task", "")


SKIP_N2 = (
    ('            "lines", writes=("line",), check=checks.line_saved, '
     'for_each=source_keys("notes")'),
    ('            "lines", writes=("line",), check=checks.line_saved, '
     'for_each=KeySource("source", "notes", unless=_not_n2)'),
)  # fmt: skip
UNLESS = (
    "AGENT = Agent(",
    "def _not_n2(view: Any) -> CheckResult:\n"
    '    """Leave note n2 out of the lines."""\n'
    '    return CheckResult(view.key == "n2")\n\n\n'
    "AGENT = Agent(",
)
IMPORTS = ("    Budget,\n", "    Budget,\n    CheckResult,\n    KeySource,\n")


def test_a_key_sources_unless_leaves_keys_out_of_the_stop_gate(bench: Any) -> None:
    model = Recorder([
        _reply(_call("ask", question="Which tone?")),
        _reply(
            _call("save_artifact", 2, kind="line", key="n1", content={"line": "one"}),
            _call("save_artifact", 3, kind="summary", content={"text": "one"}),
            _call("finish", 4, summary="done"),
        ),
    ])  # fmt: skip
    b = bench(model, SKIP_N2, UNLESS, IMPORTS)
    assert b.drive().state == "held"
    b.answer_tone()
    result = b.drive()
    assert (result.state, result.outcome) == ("ended", "complete"), b.ended()
    items = [i.item for i in b.controller.stop_gate(b.view(), RUN).items]
    assert "lines[n1]" in items and "lines[n2]" not in items


def test_two_points_that_each_save_a_choice_are_refused(bench: Any) -> None:
    b = bench(Recorder([]))
    tone = b.agent.milestones[2]
    asking = replace(b.agent.milestones[0], asks=tone.asks)
    with pytest.raises(ControllerRefused) as caught:
        AgentController(replace(b.agent, milestones=(asking, *b.agent.milestones[1:])))
    assert caught.value.code == "points_unbuilt"


TONES_AFTER_LINES = (
    '    return (("plain", "Plain"), ("warm", "Warm"))',
    '    if not view.all_latest("line"):\n'
    "        return ()\n"
    '    return (("plain", "Plain"), ("warm", "Warm"))',
)
"""The toy's options are built from saved lines: empty until a line is saved."""
GATED_TONE = ("check=checks.tone_chosen,", "check=chosen_by_person,")
CHOSEN_IMPORT = ("    Budget,\n", "    Budget,\n    chosen_by_person,\n")


def test_an_empty_choice_asked_too_early_does_not_pass_once_there_are_options(
    bench: Any,
) -> None:
    """An ``ask`` before the options' sources are saved records an empty choice; once
    lines are saved the options are not empty, so the stop gate refuses ``finish`` until
    the person answers a fresh ask, and the runtime saves that answer."""
    model = Recorder([
        _reply(_call("ask", question="Which tone?")),
        _reply(*_lines_and_summary(2)),
        _reply(_call("ask", 6, question="Which tone?")),
        _reply(_call("finish", 7, summary="done")),
    ])  # fmt: skip
    b = bench(model, TONES_AFTER_LINES, GATED_TONE, CHOSEN_IMPORT)
    first = b.drive()
    asked = b.completed(step(1, 1))
    assert (asked["outcome"], asked["code"]) == ("error", "nothing_to_choose")
    tones = [e for e in b.events("artifact.saved") if e.payload["kind"] == "toy_agent.tone"]
    assert [(t.payload["origin"], t.payload.get("answer")) for t in tones] == [("task", "")]
    finishes = [e.payload for e in b.events("stop.decided") if e.payload["candidate"] == "finish"]
    assert finishes[0]["verdict"] == "continue", "finish passed; the person never chose"
    assert "tone" in finishes[0]["reason"]
    assert first.state == "held"
    (tone,) = _raised(b)
    assert list(tone["options"]) == ["plain", "warm"]
    _answer(b, tone, "warm")
    result = b.drive()
    assert (result.state, result.outcome) == ("ended", "complete"), b.ended()
    tones = [e.payload for e in b.events("artifact.saved") if e.payload["kind"] == "toy_agent.tone"]
    assert tones[-1]["origin"] == "choice"
    assert tones[-1]["answer"] == tone["interrupt"]
