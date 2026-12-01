"""The agent-style competitors check (ADR-P32 T8): an empty market accounts for selling pages.

Under the agent controller one actor reads everything: the notes it scopes from, the
review exports it counts and the pages that sell. The workflow check asks an empty
comparison to exclude every record the actor read, so it would refuse an honest empty
market for not excluding a review export as a seller. The agent-style check leaves out
only the records a reading step classified as a kind that does not sell; a record read
without a recorded kind decision still counts (fail closed).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import pytest

from aksha.agents.research import checks as workflow
from aksha.agents.research_agent import checks
from aksha.runtime.api import InstanceRef

RUN = "R-0001"
MAIN = InstanceRef(RUN, "main")
SCOPE = {
    "segment": {"value": "offices", "basis": "request"},
    "geography": {"value": "EU", "basis": "answer"},
    "boundary": {"in": "products that do the job", "out": []},
    "dimensions": [{"id": "power", "name": "power"}],
    "themes": [{"id": "battery", "name": "battery"}],
    "plan": {"kind": "comparison"},
}
PAGE = "web/a.example/p"
REVIEWS = "input/reviews.json"
ABSENCE = {"absence": {"statement": "no page read sells the product",
                       "scope": {"records": [f"record:{PAGE}@sha256:1"]}}}  # fmt: skip
ADVERT = {"record": PAGE, "reason": "advert",
          "cite": {"span": "EX-1", "quote": "Deals of the day on every brand"}}  # fmt: skip


@dataclass
class _Version:
    content: Mapping[str, Any]


@dataclass
class _Event:
    type: str
    payload: Mapping[str, Any]
    step: str | None = None
    run: str = RUN
    instance: str = "main"


@dataclass
class _Log:
    events: list[_Event] = field(default_factory=list)


@dataclass
class _View:
    """The parts of a ``MilestoneView`` the check reads."""

    slots: dict[tuple[str, str | None], Mapping[str, Any]]
    instance: InstanceRef = MAIN
    log: _Log = field(default_factory=_Log)

    def latest(self, kind: str, key: str | None = None) -> _Version | None:
        found = self.slots.get((kind, key))
        return None if found is None else _Version(found)


def _read(step: str, record: str, schema: str | None) -> list[_Event]:
    """One reading step: the record, and the schema read its decided kind named, if any."""
    out = [_Event("read.recorded", {"input": {"kind": "record", "id": record,
                                               "version": "sha256:1"}}, step)]  # fmt: skip
    if schema is not None:
        definition = {"kind": "record", "id": f"definitions/research_agent/{schema}",
                      "version": "def-1"}  # fmt: skip
        out.append(_Event("read.recorded", {"input": definition}, step))
    return out


def _empty_market() -> _View:
    """A comparison whose one selling page is excluded, after reading a review export too."""
    view = _View({("scope", None): SCOPE,
                  ("competitors", None): {"companies": [], "resolved": 0, "pages_found": 0,
                                          "absence": ABSENCE, "excluded": [ADVERT]}})  # fmt: skip
    view.log.events += _read(f"{RUN}/main/t02/c01", PAGE, "page_facts")
    view.log.events += _read(f"{RUN}/main/t05/c01", REVIEWS, "feedback_items")
    spans = [{"span_id": "EX-1", "record_id": PAGE}]
    view.log.events.append(_Event("excerpts.minted", {"spans": spans, "shown": []}))
    return view


def test_an_honest_empty_market_passes_though_the_actor_read_the_reviews() -> None:
    view = _empty_market()
    assert checks.selling_records(view) == frozenset({PAGE})
    assert checks.discover_done(view).ok
    # The workflow check, run on main's reads, would ask to exclude the review export.
    refused = workflow.discover_done(view)
    assert not refused.ok and REVIEWS in refused.message


def test_a_selling_page_read_and_not_excluded_still_fails() -> None:
    view = _empty_market()
    other = "input/sites/b.html"
    view.log.events += _read(f"{RUN}/main/t06/c01", other, "price_table")
    result = checks.discover_done(view)
    assert not result.ok and other in result.message and REVIEWS not in result.message


def test_a_page_read_without_a_kind_decision_still_counts() -> None:
    """Fail closed: a page fetched without ``extract`` records no kind, so it must be excluded."""
    view = _empty_market()
    unread = "web/b.example/q"
    view.log.events += _read(f"{RUN}/main/t06/c01", unread, None)
    assert unread not in checks.non_selling_records(view)
    result = checks.discover_done(view)
    assert not result.ok and unread in result.message and REVIEWS not in result.message


def test_a_record_with_a_recorded_non_selling_decision_is_left_out() -> None:
    """The decide alias with no selling schema is a recorded kind decision: not a seller."""
    view = _empty_market()
    notes = "input/notes.md"
    view.log.events += _read(f"{RUN}/main/t06/c01", notes, "doc_kind")
    view.log.events += _read(f"{RUN}/main/t07/c01", REVIEWS, "doc_kind")
    view.log.events += _read(f"{RUN}/main/t07/c01", REVIEWS, "feedback_items")[1:]
    assert checks.non_selling_records(view) == frozenset({notes, REVIEWS})
    assert checks.discover_done(view).ok


def test_a_record_classified_as_a_seller_anywhere_counts() -> None:
    """A seller classification in any step outweighs a non-selling one in another."""
    view = _empty_market()
    page = "web/c.example/r"
    view.log.events += _read(f"{RUN}/main/t06/c01", page, "doc_kind")
    view.log.events += _read(f"{RUN}/main/t07/c01", page, "page_facts")
    assert page not in checks.non_selling_records(view)
    result = checks.discover_done(view)
    assert not result.ok and page in result.message


def test_a_read_of_another_actor_or_run_is_not_this_actors() -> None:
    view = _empty_market()
    elsewhere = [_Event(e.type, e.payload, "R-0002/main/t01/c01", run="R-0002")
                 for e in _read("", "input/sites/c.html", "page_facts")]  # fmt: skip
    view.log.events += elsewhere
    assert checks.selling_records(view) == frozenset({PAGE})


def test_a_view_without_its_actor_raises_instead_of_passing() -> None:
    """The workflow helpers default a missing ``instance``; this check reads it explicitly."""

    @dataclass
    class _NoActor:
        slots: dict[tuple[str, str | None], Mapping[str, Any]]
        log: _Log = field(default_factory=_Log)

        def latest(self, kind: str, key: str | None = None) -> _Version | None:
            found = self.slots.get((kind, key))
            return None if found is None else _Version(found)

    with pytest.raises(AttributeError):
        checks.discover_done(_NoActor(_empty_market().slots))


def test_a_company_listed_is_checked_as_the_workflow_checks_it() -> None:
    """Outside the empty market nothing changes: a merge without its relation still fails."""
    company = {"key": "a", "pages": [{"record": PAGE}, {"record": "web/b.example/q"}],
               "merge_evidence": []}  # fmt: skip
    found = {"companies": [company], "resolved": 1, "pages_found": 2}
    view = _View({("scope", None): SCOPE, ("competitors", None): found})
    assert not checks.discover_done(view).ok
    assert checks.discover_done(view).message == workflow.discover_done(view).message
