"""Controller values (ADR-P32 D6): what a controller answers the kernel with.

1. ``Levels``: the stop-policy levels a controller supplies for one actor. The kernel keeps
   the stack machinery (the run's interrupt policy, the order, the pops and pushes); the
   controller supplies the root level, the actor's group and, for a pushed child, whether
   the child is entered or offered ``next``.
2. ``Ending``: the blockers and the explicit unknowns of a partial or blocked run's
   ``run.ended`` (ADR-P24 D6).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from aksha.runtime.finalization.types import UnknownEntry
    from aksha.runtime.stop_policy.ports import StopPolicy

ENTERED_FROM: frozenset[str] = frozenset({"new", "done", "blocked"})
"""Statuses a pushed instance is entered from; a settled one the scheduler picked is a
re-entry for a rebuild (ADR-P05 D7). Any other status is offered ``next``. The workflow
controller's offer and ``TaskPolicy.judge`` read this one constant, so they cannot
disagree."""


@dataclass(frozen=True)
class Levels:
    """The levels for one actor, outer to inner (module doc, item 1).

    ``root`` is the run's level. ``group`` is the actor's own levels, empty when no actor
    is named. ``entering`` answers, for an actor a level pushed, whether the candidate is
    offered to it as ``enter`` (True) or as ``next`` (False); None when it was not asked.
    """

    root: StopPolicy
    group: tuple[StopPolicy, ...] = ()
    entering: bool | None = None


@dataclass(frozen=True)
class Ending:
    """How a partial or blocked run ends: the blocked actors and the explicit unknowns."""

    blockers: tuple[str, ...] = ()
    unknowns: tuple[UnknownEntry, ...] = ()
