"""The controller seam (ADR-P32 stages 1 and 2): the kernel asks the controller, not the tree.

The workflow controller changes nothing: a run under it decides exactly what a run with no
controller named decides. And each kernel site reads the controller's answer, which a
planted controller shows: change one answer and the recorded facts follow it.
"""

from __future__ import annotations

from typing import Any

from aksha.runtime.controllers.types import Ending
from aksha.runtime.controllers.workflow import WorkflowController
from aksha.runtime.stop_policy.evaluation import evaluate_stop
from aksha.runtime.stop_policy.types import StopCandidate, StopDecision, StopView
from aksha.runtime.tasks.tree import CompiledTree
from aksha.runtime.tasks.types import InstanceRef
from tests.support.budgets import RUN
from tests.support.controllers import Spy
from tests.support.tasks import TaskLog, demo_tree, ref


def _decide(log: TaskLog, tree: CompiledTree, c: StopCandidate, ctl: Any = None) -> StopDecision:
    d = evaluate_stop(StopView(log.view(), tree, RUN, controller=ctl), c)
    log.commit(d.facts)
    return d


def _finish(instance: InstanceRef, turn: int) -> StopCandidate:
    return StopCandidate(RUN, "finish", instance, after_turn=turn)


def _retry_cap(ctl: Any = None) -> list[StopDecision]:
    """A run whose only pick is refused three finishes: it ends ``blocked``."""
    log, tree = TaskLog(), demo_tree()
    log.started()
    out = [_decide(log, tree, StopCandidate(RUN, "next"), ctl)]
    out += [_decide(log, tree, _finish(ref("scope"), n), ctl) for n in (1, 2, 3)]
    return out


def test_the_workflow_controller_decides_exactly_what_no_controller_decides() -> None:
    tree = demo_tree()
    bare = _retry_cap()
    named = _retry_cap(WorkflowController(tree))
    assert [d.facts for d in named] == [d.facts for d in bare]
    assert bare[-1].verdict.outcome == "blocked"


def test_every_stop_site_asks_the_controller() -> None:
    spy = Spy(WorkflowController(demo_tree()))
    decisions = _retry_cap(spy)
    assert [d.facts for d in decisions] == [d.facts for d in _retry_cap()]
    assert {"levels", "finalizers", "turns_used", "ending"} <= set(spy.calls)


def test_the_ending_is_the_controllers() -> None:
    spy = Spy(WorkflowController(demo_tree()))
    spy.answers["ending"] = lambda view, run: Ending(("SYN-blocker",), ())
    last = _retry_cap(spy)[-1]
    (ended,) = [f for f in last.facts if f.type == "run.ended"]
    assert ended.payload["blockers"] == ["SYN-blocker"]


def test_the_turn_number_counts_on_the_controllers_turns() -> None:
    spy = Spy(WorkflowController(demo_tree()))
    spy.answers["turns_used"] = lambda log, run, instance: 41
    first = _retry_cap(spy)[0]
    assert first.turn == 42 and first.record.payload["turn"] == 42


def test_the_pushed_level_and_its_entry_are_the_controllers() -> None:
    spy = Spy(WorkflowController(demo_tree()))
    real = spy.inner.levels

    def never_entered(view: Any, run: str, actor: Any, *, pushed: bool = False) -> Any:
        found = real(view, run, actor, pushed=pushed)
        return found if not pushed else type(found)(found.root, found.group, False)

    assert "task.entered" in [f.type for f in _retry_cap()[0].facts]  # the baseline enters
    spy.answers["levels"] = never_entered
    first = _retry_cap(spy)[0]
    # Offered ``next`` instead of ``enter``, the instance takes a turn without an entry.
    assert "task.entered" not in [f.type for f in first.facts]
