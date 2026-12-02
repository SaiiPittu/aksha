"""What the agent controller's no-progress count treats as progress (``idle_turns``).

Pure over a hand-built log: a model turn is the ``step.completed`` of ``R-0001/main/tNN``.
New evidence starts the count again: a tool read of an input the run has not read, or
passages minted or first shown to ``main`` (a document paged further). A repeated read,
a context read and another instance's passages do not.
"""

from __future__ import annotations

from typing import Any

from aksha.runtime.controllers.agent import idle_turns
from aksha.runtime.events.envelope import Event
from aksha.runtime.projections.view import ArtifactsView, LogView

RUN = "R-0001"


class Log:
    def __init__(self) -> None:
        self.events: list[Event] = []

    def add(self, type_: str, payload: dict[str, Any], step: str | None, instance: str = "main",
            run: str = RUN) -> None:  # fmt: skip
        self.events.append(Event(
            type=type_, payload=payload, run=run, instance=instance, step=step,
            seq=len(self.events) + 1, owner="o", at="", boot=1, schema_version=1,
        ))  # fmt: skip

    def turn(self, n: int, instance: str = "main") -> None:
        self.add("step.completed", {"kind": "model"}, f"{RUN}/{instance}/t{n:02d}", instance)

    def read(self, n: int, rid: str, version: str = "v1", via: str = "tool",
             instance: str = "main", run: str = RUN) -> None:  # fmt: skip
        ref = {"kind": "record", "id": rid, "version": version}
        self.add("read.recorded", {"input": ref, "via": via},
                 f"{run}/{instance}/t{n:02d}/c01", instance, run)  # fmt: skip

    def minted(self, n: int, spans: list[str], shown: list[str], instance: str = "main") -> None:
        drafted = [{"span_id": s} for s in spans]
        self.add("excerpts.minted", {"tool": "read_document", "spans": drafted, "shown": shown},
                 f"{RUN}/{instance}/t{n:02d}/c01", instance)  # fmt: skip

    def idle(self) -> int:
        view = LogView("o", len(self.events), tuple(self.events), ArtifactsView((), 0))
        return len(idle_turns(view, RUN, "main"))


def test_a_read_of_a_record_not_read_before_starts_the_count_again() -> None:
    log = Log()
    for n in range(1, 4):
        log.turn(n)
    assert log.idle() == 3
    log.read(3, "notes/a")
    assert log.idle() == 0
    log.turn(4)
    log.read(4, "notes/a", version="v2")  # a new version is new evidence too
    assert log.idle() == 0


def test_a_repeated_read_is_no_progress() -> None:
    log = Log()
    log.turn(1)
    log.read(1, "notes/a")
    for n in range(2, 6):
        log.turn(n)
        log.read(n, "notes/a")
    assert log.idle() == 4


def test_a_context_read_or_another_runs_read_is_no_progress() -> None:
    log = Log()
    log.turn(1)
    log.read(1, "notes/a", via="context")
    log.turn(2)
    log.read(2, "notes/b", run="R-0002")
    assert log.idle() == 2
    # The other run's read does not make this run's first read of the record old.
    log.read(2, "notes/b")
    assert log.idle() == 0


def test_another_instances_new_read_is_not_mains_progress() -> None:
    log = Log()
    log.turn(1)
    log.read(1, "notes/c", instance="helper")
    assert log.idle() == 1
    log.turn(2)
    log.read(2, "notes/c")  # main's read of a record the run already read
    assert log.idle() == 2


def test_passages_minted_or_first_shown_start_the_count_again() -> None:
    """Paging one document further reads the same record but mints new passages."""
    log = Log()
    log.turn(1)
    log.minted(1, ["EX-0001"], ["EX-0001"])
    assert log.idle() == 0
    log.turn(2)
    log.minted(2, [], ["EX-0002"])  # minted earlier, first shown to main now
    assert log.idle() == 0
    log.turn(3)
    log.minted(3, ["EX-0003"], [], instance="helper")
    assert log.idle() == 1
