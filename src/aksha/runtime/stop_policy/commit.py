"""Committing a stop decision (ADR-P16 D3, step 6): the one module here that holds a store.

The decision's facts commit in one transaction (U3), the ``stop.decided`` record last. Its
dedup key ``stop:{run}/w{nnn}`` (and ``run.ended``'s ``rend:{run}``) make a restart that
reaches the same decision write nothing: the store refuses the whole transaction with
``AlreadyRecorded``, which here means "another pass got here first".

The recorded decision wins (ADR-P32 D11, site 4). When the store refuses the transaction,
the kernel does not act on its own decision but on the one the log holds for that walk
(:func:`recorded_decision`):

1. The same record: nothing raced, or a pass reached the same decision. Act on it.
2. A different record that read another prefix than the losing pass (its ``seq_read`` is
   another, or it has none): a person's answer, a stop request or another fact committed
   between the two reads, so the winner legitimately decided otherwise. This is not an
   error. The winner need not be an evaluation at all: recovery's resume record
   (``cause: resume``) and a stop request's ending write ``stop.decided`` with the same
   walk numbering and no ``seq_read``. So the driver does not map the winner's verdict
   itself; it reads its next point from the log (``loop.drive.control_point``), which
   already skips resume records and reads ended and held runs.
3. A different record that read the same prefix: the same log gave two answers, which is
   a purity bug in a stop policy or a controller. Refused ``decision_mismatch``. Two
   processes whose setups differ (another stop policy, limit or context policy) and race
   the same prefix also land here; a restart resumes from the recorded decision.

When no record holds the walk, the transaction was refused for another of its facts (a run
already ended), nothing of this decision was recorded, and the kernel acts on it as it
always has: such a pass ends or holds on the log it reads next.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass

from aksha.runtime.canonical import canonical_json
from aksha.runtime.events.envelope import Event
from aksha.runtime.projections.view import LogView
from aksha.runtime.stop_policy.errors import StopRefused
from aksha.runtime.stop_policy.types import StopDecision, VerdictKind
from aksha.runtime.storage.errors import AlreadyRecorded
from aksha.runtime.storage.ports import EventStore
from aksha.runtime.tasks.status import STOP_DECIDED
from aksha.runtime.tasks.types import InstanceRef

STOP_DECISION = "U3"
"""The boundary every stop decision commits in."""

DECISION_MISMATCH = "decision_mismatch"
"""The refusal of a recorded decision that differs from one decided on the same prefix."""


def commit_stop_decision(store: EventStore, owner: str, d: StopDecision) -> bool:
    """Commit ``d`` in one transaction (U3); False when another pass already recorded it."""
    with contextlib.suppress(AlreadyRecorded):
        store.append(owner, STOP_DECISION, d.facts)
        return True
    return False


@dataclass(frozen=True)
class RecordedDecision:
    """The part of one walk's ``stop.decided`` the driver acts on.

    ``verdict`` is the decision's kind, ``instance`` the instance a CONTINUE or a HOLD
    concerns (None for the run), ``turn`` the turn a CONTINUE charged (None for a resumed
    turn), ``seq_read`` the prefix the decision was made over.
    """

    run: str
    walk: int
    verdict: VerdictKind
    instance: InstanceRef | None
    turn: int | None
    seq_read: int

    @classmethod
    def of(cls, d: StopDecision) -> RecordedDecision:
        """What ``d`` records, as the driver acts on it."""
        run = d.candidate.run
        return cls(run, d.seq_no, d.verdict.kind, d.instance, d.turn, d.seq_read)

    @classmethod
    def from_event(cls, e: Event) -> RecordedDecision:
        """What a recorded ``stop.decided`` says, as the driver acts on it."""
        run = e.run or ""
        p = e.payload
        instance = None if e.instance is None else InstanceRef.parse(run, e.instance)
        turn = p.get("turn")
        return cls(
            run, int(p["walk"]), p["verdict"], instance,
            None if turn is None else int(turn), int(p.get("seq_read", 0)),
        )  # fmt: skip


def _same(e: Event, d: StopDecision) -> bool:
    record = d.record
    return e.instance == record.instance and canonical_json(e.payload) == canonical_json(
        record.payload
    )


def recorded_decision(view: LogView, d: StopDecision) -> RecordedDecision:
    """The decision the kernel acts on once ``d``'s commit was refused (module doc). Pure."""
    run = d.candidate.run
    found: Event | None = None
    for e in view.events:
        if e.type == STOP_DECIDED and e.run == run and e.payload.get("walk") == d.seq_no:
            found = e
    if found is None or _same(found, d):
        return RecordedDecision.of(d)
    if int(found.payload.get("seq_read", -1)) == d.seq_read:
        raise StopRefused(
            DECISION_MISMATCH,
            f"walk {d.seq_no} of run {run} was decided twice on the log up to seq "
            f"{d.seq_read}, with different results",
        )
    return RecordedDecision.from_event(found)
