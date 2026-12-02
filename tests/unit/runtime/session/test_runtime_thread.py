"""The runtime thread's guard rules for serving its queue while a step waits (ADR-P19 B21).

The session here is a stand-in that records what ran and when: the thing under test is the
thread's scheduling (when its yield point drains the queue and when it does not), not the
session's commands. Each stand-in step or command calls the yield point exactly where a
waiting step would.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from typing import Any, cast

import pytest

from aksha.runtime.session.service import Session
from aksha.runtime.session.worker import RuntimeThread

WAIT_S = 5.0


class Store:
    def __init__(self, owners: list[str]) -> None:
        self.owners = owners

    def owners_with_open_runs(self) -> list[str]:
        return list(self.owners)

    def owners_with_pending_timers(self) -> list[str]:
        return []

    def close(self) -> None:
        pass


class Stand:
    """A session whose ``resume`` and ``step`` run what the test gives them."""

    def __init__(self, owners: list[str]) -> None:
        self.store = Store(owners)
        self.yield_point: Callable[[], None] | None = None
        self.thread: RuntimeThread | None = None
        self.order: list[str] = []
        self.on_resume: Callable[[Stand, str], None] = lambda s, o: None
        self.on_step: Callable[[Stand, str], None] = lambda s, o: None

    def queue(self, label: str) -> None:
        """Queue a command that only records that it ran (from any thread)."""
        assert self.thread is not None
        self.thread.call(lambda s: self.order.append(label))

    def serve(self) -> None:
        """What a waiting step does between slices: call the yield point."""
        assert self.yield_point is not None
        self.yield_point()

    def resume(self, owner: str) -> None:
        self.on_resume(self, owner)

    def step(self, owner: str) -> bool:
        self.on_step(self, owner)
        return False


@pytest.fixture
def make() -> Iterator[Callable[[list[str]], tuple[Stand, RuntimeThread]]]:
    threads: list[RuntimeThread] = []

    def build(owners: list[str]) -> tuple[Stand, RuntimeThread]:
        stand = Stand(owners)
        thread = RuntimeThread(lambda: cast(Session, stand))
        stand.thread = thread
        threads.append(thread)
        return stand, thread

    yield build
    for thread in threads:
        thread.stop(timeout_s=WAIT_S)


def _until(check: Callable[[], bool]) -> None:
    deadline = time.monotonic() + WAIT_S
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(0.01)
    raise AssertionError("the runtime thread never got there")


def test_a_step_waiting_in_a_pass_serves_the_queue(make: Any) -> None:
    stand, thread = make(["o1"])
    seen: list[list[str]] = []

    def step(s: Stand, owner: str) -> None:
        if not seen:
            s.queue("command")
            s.serve()
            seen.append(list(s.order))

    stand.on_step = step
    thread.start()
    _until(lambda: bool(seen))
    assert seen == [["command"]]  # committed while the step waited, not after the pass


def test_the_yield_point_is_off_until_startup_resume_ends(make: Any) -> None:
    """A command queued while an open run is resumed at start waits for the resume."""
    stand, thread = make(["o1"])

    def resume(s: Stand, owner: str) -> None:
        s.queue("command")
        s.serve()  # the resumed run's step waits on its model
        s.order.append("resumed")

    stand.on_resume = resume
    thread.start()
    _until(lambda: "command" in stand.order)
    assert stand.order == ["resumed", "command"]


def test_a_wait_inside_a_command_serves_no_other_command(make: Any) -> None:
    """The yield point never nests: a command whose own work waits (an outbox retry while a
    correction is applied) runs to its end before the next queued command starts."""
    stand, thread = make([])
    thread.start()

    def first(s: Any) -> None:
        stand.order.append("first starts")
        stand.queue("second")
        stand.serve()
        stand.order.append("first ends")

    thread.call(first).result(WAIT_S)
    _until(lambda: "second" in stand.order)
    assert stand.order == ["first starts", "first ends", "second"]


def test_a_command_served_mid_step_serves_no_other_command(make: Any) -> None:
    stand, thread = make(["o1"])
    done: list[bool] = []

    def first(s: Any) -> None:
        stand.order.append("first starts")
        stand.queue("second")
        stand.serve()
        stand.order.append("first ends")

    def step(s: Stand, owner: str) -> None:
        if not done:
            assert s.thread is not None
            s.thread.call(first)
            s.serve()
            done.append(True)

    stand.on_step = step
    thread.start()
    _until(lambda: "second" in stand.order)
    assert stand.order == ["first starts", "first ends", "second"]


def test_the_queue_is_drained_after_each_owners_pass(make: Any) -> None:
    """ADR-P19 B21 item 5: a command never waits for every other owner's turn first."""
    stand, thread = make(["o1", "o2"])
    seen: dict[str, list[str]] = {}

    def step(s: Stand, owner: str) -> None:
        if owner in seen:
            return
        if owner == "o1":
            s.queue("command")  # sent during o1's turn, which never waits on a model
        seen[owner] = list(s.order)

    stand.on_step = step
    thread.start()
    _until(lambda: "o2" in seen)
    assert seen == {"o1": [], "o2": ["command"]}
