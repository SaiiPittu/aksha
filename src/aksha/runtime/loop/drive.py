"""``drive``: alternate stop-policy evaluation and ``run_turn`` until a run holds or ends.

ADR-P06 D1, D4 (Accepted: the loop never decides whether the work is over). The driver
holds no state between iterations; each pass re-reads the event store:

1. :func:`control_point` says where the run stands, from the log alone: ended, waiting on
   a person (``awaiting_person``: nothing new since a run-level HOLD, so nothing is
   written), a turn a CONTINUE authorised whose end is not recorded yet (run it, which
   returns every recorded step and runs only the rest: a resume mid-turn), or a stop
   candidate (the run's start, a recorded turn end no decision has judged, or ``next``
   after a HOLD).
2. Every candidate goes to stop-policy evaluation (ADR-P16), which commits one
   ``stop.decided`` and returns the verdict. Only CONTINUE starts a turn, the turn it
   charged (or, for a CONTINUE that re-authorises a turn a crash swallowed, the turn in
   progress). A HOLD of one instance offers ``next``, so the run's other work goes on
   (ADR-P16 S1); a HOLD of the run returns ``held``; a STOP returns ``ended``. PASS, PUSH,
   DONE and FAIL resolve inside evaluation and never reach the driver.
3. The driver acts on the decision the log records, never only on the one it computed
   (ADR-P32 D11, site 4): when another pass recorded the same walk first, that decision
   wins (``stop_policy.commit.recorded_decision``), and two different decisions over the
   same prefix are refused ``decision_mismatch``.

The turn limit, the stop-veto limit, a person's stop request and an open interrupt are all
read in evaluation, never here. :func:`drive_rebuilds` opens and drives the rebuild runs
an agent's invalidated work calls for (ADR-P05 D8). :class:`LoopDriver` is the
``RunDriver`` recovery calls to resume a run (ADR-P02 D10).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from aksha.runtime.artifacts.ports import BlobStore
from aksha.runtime.budgets.limits import turns_used
from aksha.runtime.events.envelope import Event
from aksha.runtime.execution.ports import DurableStepExecutor, IdSource
from aksha.runtime.invalidation.rebuild import open_rebuild_runs
from aksha.runtime.loop.classify import recorded_turn_end
from aksha.runtime.loop.turn import run_turn, stop_view
from aksha.runtime.loop.types import DriveResult, LoopSetup, TurnEnd
from aksha.runtime.projections.project import rebuild
from aksha.runtime.projections.runs import RUNS, RunSummary
from aksha.runtime.projections.view import LogView
from aksha.runtime.stop_policy.commit import (
    RecordedDecision,
    commit_stop_decision,
    recorded_decision,
)
from aksha.runtime.stop_policy.errors import StopRefused
from aksha.runtime.stop_policy.evaluation import awaiting_person, evaluate_stop
from aksha.runtime.stop_policy.types import StopCandidate
from aksha.runtime.tasks.status import STOP_DECIDED
from aksha.runtime.tasks.types import InstanceRef

RESUME_CAUSE = "resume"
"""The cause of a resume record (ADR-P02 D7): it re-authorises a turn, it decides nothing."""

DEFAULT_MAX_EVALUATIONS = 10_000
"""More evaluations than any run needs: a bound on a runtime bug, never a run limit."""

PointState = Literal["ended", "held", "turn", "candidate"]


@dataclass(frozen=True)
class ControlPoint:
    """Where a run stands, read from the log: what the driver does next (module doc)."""

    state: PointState
    candidate: StopCandidate | None = None
    instance: InstanceRef | None = None
    turn: int | None = None


def _last_decision(view: LogView, run: str) -> Event | None:
    """The run's last ``stop.decided`` that decided something (resume records aside)."""
    last: Event | None = None
    for e in view.events:
        if e.run == run and e.type == STOP_DECIDED and e.payload.get("cause") != RESUME_CAUSE:
            last = e
    return last


def _summary(view: LogView, run: str) -> RunSummary:
    summary = rebuild(RUNS, view).get(run)
    if summary is None:
        raise StopRefused("run_not_open", f"run {run} never started")
    return summary


def control_point(view: LogView, run: str, *, blobs: BlobStore | None = None) -> ControlPoint:
    """Where ``run`` stands in ``view`` (module doc, point 1). Pure."""
    if _summary(view, run).outcome is not None:
        return ControlPoint("ended")
    if awaiting_person(view, run):
        return ControlPoint("held")
    last = _last_decision(view, run)
    nxt = ControlPoint("candidate", StopCandidate(run, "next"))
    if last is None or last.payload.get("verdict") != "continue" or last.instance is None:
        return nxt
    ref = InstanceRef.parse(run, last.instance)
    turn = int(last.payload.get("turn") or max(1, turns_used(view, run, last.instance)))
    end = recorded_turn_end(view, ref, turn, blobs=blobs)
    if end is None:
        return ControlPoint("turn", instance=ref, turn=turn)
    return ControlPoint("candidate", end.candidate())


def _advance(
    setup: LoopSetup, executor: DurableStepExecutor, run: str, point: ControlPoint,
    ends: list[TurnEnd],
) -> ControlPoint:  # fmt: skip
    """One pass from a ``turn`` or ``candidate`` point: the turn if any, then one decision."""
    if point.state == "turn":
        assert point.instance is not None and point.turn is not None
        end = run_turn(setup, executor, point.instance, point.turn)
        ends.append(end)
        candidate = end.candidate()
    else:
        assert point.candidate is not None
        candidate = point.candidate
    decision = evaluate_stop(stop_view(setup, run), candidate)
    if commit_stop_decision(setup.store, setup.owner, decision):
        acted = RecordedDecision.of(decision)
    else:  # another pass recorded this walk first: its record wins (ADR-P32 D11, site 4)
        acted = recorded_decision(setup.view(), decision)  # decision_mismatch on one prefix
        if acted != RecordedDecision.of(decision):
            # The winner may be no evaluation at all (recovery's resume record, a stop
            # request's ending), so the next point is read from the log, not mapped here.
            return control_point(setup.view(), run, blobs=setup.blobs)
    verdict, instance = acted.verdict, acted.instance
    if verdict == "continue" and instance is not None:
        turn = acted.turn or max(1, turns_used(setup.view(), run, instance.instance))
        return ControlPoint("turn", instance=instance, turn=turn)
    if verdict == "hold" and instance is not None:
        return ControlPoint("candidate", StopCandidate(run, "next"))
    if verdict == "hold":
        return ControlPoint("held")
    return ControlPoint("ended")


def drive(
    setup: LoopSetup,
    executor: DurableStepExecutor,
    run: str,
    *,
    max_evaluations: int = DEFAULT_MAX_EVALUATIONS,
) -> DriveResult:
    """Drive ``run`` until a decision holds it for a person or ends it (module doc)."""
    ends: list[TurnEnd] = []
    point = control_point(setup.view(), run, blobs=setup.blobs)
    for _ in range(max_evaluations):
        if point.state == "ended":
            outcome = _summary(setup.view(), run).outcome
            return DriveResult(run, "ended", outcome, tuple(ends))
        if point.state == "held":
            return DriveResult(run, "held", None, tuple(ends))
        point = _advance(setup, executor, run, point, ends)
    raise StopRefused("evaluation_loop", f"run {run} did not hold or end")


PassState = Literal["ended", "held", "running"]
"""What one pass found: the run had ended, it waits on a person, or it moved."""


def drive_pass(setup: LoopSetup, executor: DurableStepExecutor, run: str) -> PassState:
    """One pass of ``run`` from where the log says it stands (ADR-P19 D4).

    ``ended`` and ``held`` write nothing. ``running`` means the pass committed one
    stop-policy decision and, when an earlier CONTINUE or this one authorised it, ran the
    turn first. Because :func:`control_point` reads the next point from the log alone, a
    run of passes writes exactly what one :func:`drive` writes, and a caller may commit
    other facts (a person's answer, a stop request) between any two passes.
    """
    point = control_point(setup.view(), run, blobs=setup.blobs)
    if point.state in ("ended", "held"):
        return "ended" if point.state == "ended" else "held"
    _advance(setup, executor, run, point, [])
    return "running"


DEFAULT_MAX_REBUILD_RUNS = 100
"""More rebuild runs than one settling needs: a bound on a runtime bug, never a run limit."""


def drive_rebuilds(
    setup: LoopSetup,
    executor: DurableStepExecutor,
    ids: IdSource,
    *,
    max_runs: int = DEFAULT_MAX_REBUILD_RUNS,
) -> tuple[DriveResult, ...]:
    """Open and drive the rebuild runs ``setup``'s agent needs, until none opens (ADR-P05 D8).

    Each pass asks ``invalidation.rebuild.open_rebuild_runs`` for this agent (one run per
    set of runnable work, never while the work is held, headless only with a sandbox),
    then drives each run like any other: the scheduler re-enters only the invalidated
    writers by writer key, a human-reviewed rebuild raises its diff review, and the run
    ends once nothing it re-enters may run. A run that waits on a person (``held``) keeps
    the agent busy, so no further run opens until it ends. Returns every drive's result.
    """
    agent = setup.agent.name
    hashes = {agent: setup.definition_hash} if setup.definition_hash else None
    out: list[DriveResult] = []
    for _ in range(max_runs):
        opened = open_rebuild_runs(
            setup.store, setup.owner, ids, definition_hashes=hashes, agents=(agent,),
            sandbox=setup.sandbox, reentry=setup.reentry,
            budgets=None if setup.agent.budget is None else {
                agent: setup.agent.budget.as_payload()},
        )  # fmt: skip
        if not opened:
            return tuple(out)
        out.extend(drive(setup, executor, run) for run in opened)
    raise StopRefused("rebuild_loop", f"{agent} kept opening rebuild runs")


class LoopDriver:
    """The :class:`~aksha.runtime.execution.ports.RunDriver` that runs the agent loop.

    Recovery calls it with a fresh executor to resume a run (ADR-P02 D10); every recorded
    step returns its recorded result, so the run continues at its first unrecorded step.
    """

    def __init__(self, setup: LoopSetup) -> None:
        """Drive runs of ``setup``'s owner and agent."""
        self.setup = setup

    def __call__(self, run: RunSummary, steps: DurableStepExecutor, /) -> None:
        """Drive ``run`` until it holds or ends."""
        drive(self.setup, steps, run.run)
