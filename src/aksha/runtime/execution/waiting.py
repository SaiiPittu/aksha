"""Waiting while the single writer keeps serving its queue (ADR-P19 B21).

In server mode one thread, the runtime thread, both commits commands and drives runs. A
step's work (a model call, a tool body) runs on a worker thread while the calling thread
waits for it, and a retry's backoff is slept on the calling thread. Without these helpers
that wait holds the writer: no command commits until the turn ends.

A ``YieldPoint`` is what the waiting thread calls between slices of its wait. The runtime
thread passes one that commits the commands queued meanwhile, each in its own transaction
on this same thread, so there is still one writer and every append stays serialized. With
no yield point, :func:`wait_serving` and :func:`sleep_serving` wait in one piece, exactly as
before. Time is read only through the ``Deadline`` (the real monotonic clock, ``Clock.mono_ms``)
and slept only on the injected ``Clock``, so the runtime reads no wall clock of its own.
"""

from __future__ import annotations

import threading
from collections.abc import Callable

from aksha.runtime.execution.ports import Clock
from aksha.runtime.execution.types import Deadline

YieldPoint = Callable[[], None]
"""Called between slices of a wait; commits queued commands and returns (module doc)."""

SERVE_SLICE_MS = 50
"""How long one slice of a serving wait lasts: the most a queued command waits on a step."""


def wait_serving(
    finished: threading.Event,
    deadline: Deadline,
    yield_point: YieldPoint | None,
    slice_ms: int = SERVE_SLICE_MS,
) -> bool:
    """Wait until ``finished`` is set or ``deadline`` passes; whether it was set.

    With a ``yield_point``, the wait is cut into slices of ``slice_ms`` and the yield point
    runs between them. Time spent in the yield point counts against the same deadline, so
    an attempt's timeout is never extended by the commands served during it.
    """
    if yield_point is None:
        return finished.wait(deadline.remaining_ms() / 1000)
    while not finished.wait(min(slice_ms, deadline.remaining_ms()) / 1000):
        if deadline.expired():
            return False
        yield_point()
    return True


def sleep_serving(
    clock: Clock,
    ms: int,
    yield_point: YieldPoint | None,
    slice_ms: int = SERVE_SLICE_MS,
) -> None:
    """Sleep ``ms`` on ``clock``; with a ``yield_point``, in slices with it run between them.

    The slices sum to ``ms``, so a fake clock moves by exactly the backoff either way.
    """
    if yield_point is None:
        clock.sleep(ms / 1000)
        return
    left = ms
    while left > 0:
        part = min(slice_ms, left)
        clock.sleep(part / 1000)
        left -= part
        yield_point()
