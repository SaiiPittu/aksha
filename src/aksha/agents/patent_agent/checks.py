"""The patent agent's one check of its own in agent style (ADR-P32 stage 14).

Every other milestone check is the workflow agent's (``patent.checks``), unchanged, and
the selection's is the runtime's ``chosen_by_person``. Under the workflow controller the
supervisor Task's completion check is the portfolio kit's goal (every candidate carded,
then decided, then the audit clean), and the scheduler gives the audit sample of the drops
deep work. Under the agent controller there is no supervisor Task and no scheduler:
``main`` decides through ``commit_round`` and does the deep work itself. So the goal
becomes the ``audit`` milestone's check, and it also holds the deep work to the audit
sample: every candidate the latest round sampled has its prior art and its comparison
saved, so a finish cannot skip the audit the workflow's scheduler would have run.
"""

from __future__ import annotations

from typing import Any

from aksha.extensions.portfolio import audit, goal, supervised
from aksha.runtime.api import CheckResult

from .tools import SPEC

FIRST = 5
"""How many keys a failing message names."""


def audit_sample_covered(view: Any) -> CheckResult:
    """Every candidate decided, the audit's misses re-opened, the sampled drops deep-worked.

    The portfolio kit's goal over the saved directives and the latest round (carded,
    decided, no open miss above the threshold), then each candidate the round sampled for
    the audit has its prior-art record and its comparison saved. With at most
    ``supervise_above`` candidates nothing is decided and nothing sampled: the goal asks
    only that every candidate has its extraction.
    """
    result: CheckResult = goal(SPEC)(view)
    if not result.ok:
        return result
    if not supervised(view, SPEC):
        return CheckResult(True)
    sampled = audit(view, SPEC).sampled
    missing = [
        k for k in sampled if view.latest("prior_art", k) is None
        or view.latest("comparison", k) is None
    ]  # fmt: skip
    if missing:
        shown = ", ".join(missing[:FIRST])
        return CheckResult(
            False, f"the audit sampled {len(sampled)} dropped candidates; {len(missing)} have "
            f"no prior-art record or comparison yet ({shown}): search and compare each",
            count=len(missing), keys=tuple(missing[:FIRST]),
        )  # fmt: skip
    return CheckResult(True)
