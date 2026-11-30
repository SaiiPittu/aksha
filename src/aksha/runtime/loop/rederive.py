"""Re-derive every recorded stop decision from its log prefix (ADR-P32 D13, the purity audit).

A controller is pure: the same log prefix gives the same decision on every process, every
resume and every audit. :func:`rederive_decisions` checks it for one run. For each
``stop.decided`` an evaluation recorded (it carries ``seq_read``, the log it decided over),
it narrows the log to that prefix, reads the candidate the driver offered from the log
alone (``drive.control_point``), evaluates it again with the same setup, and compares the
recomputed record with the recorded one, as canonical JSON. A record no evaluation wrote
(recovery's resume record, a person's stop) carries no ``seq_read`` and is skipped.

Under the agent controller this checks the harness, not the model: the model's replies are
recorded step results the prefix already holds. Reads only; writes nothing.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from aksha.runtime.canonical import canonical_json
from aksha.runtime.loop.drive import control_point
from aksha.runtime.loop.turn import stop_view
from aksha.runtime.loop.types import LoopSetup
from aksha.runtime.stop_policy.evaluation import evaluate_stop
from aksha.runtime.tasks.status import STOP_DECIDED


@dataclass(frozen=True)
class Rederived:
    """One recorded decision and what evaluating its prefix again gave (None: no candidate)."""

    seq: int
    walk: int
    recorded: Mapping[str, Any]
    again: Mapping[str, Any] | None

    @property
    def same(self) -> bool:
        """Whether the decision re-derives to the recorded record."""
        if self.again is None:
            return False
        return canonical_json(dict(self.again)) == canonical_json(dict(self.recorded))


def rederive_decisions(setup: LoopSetup, run: str) -> tuple[Rederived, ...]:
    """Every evaluated decision of ``run`` in ``setup``'s log, evaluated again (module doc)."""
    log = setup.view()
    out: list[Rederived] = []
    for e in log.events:
        if e.run != run or e.type != STOP_DECIDED or "seq_read" not in e.payload:
            continue
        prefix = log.upto(int(e.payload["seq_read"]))
        point = control_point(prefix, run, blobs=setup.blobs)
        again: Mapping[str, Any] | None = None
        if point.state == "candidate" and point.candidate is not None:
            decision = evaluate_stop(stop_view(setup, run, prefix), point.candidate)
            again = decision.facts[-1].payload
        out.append(Rederived(e.seq, int(e.payload.get("walk", 0)), e.payload, again))
    return tuple(out)
