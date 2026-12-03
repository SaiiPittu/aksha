"""The change-impact projection (ADR-P05 I1): stale with why, kept with why, the plan, counts."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from aksha.runtime.canonical import canonical_json
from aksha.runtime.corrections.commands import decide_correction, propose_correction
from aksha.runtime.corrections.types import Evidence, Target
from aksha.runtime.corrections.view import applied_change, change_at
from aksha.runtime.interrupts.approvals import request_events
from aksha.runtime.interrupts.types import ActionBody
from aksha.runtime.invalidation.commands import apply_source_change
from aksha.runtime.invalidation.impact import (
    Change,
    Impact,
    change_end,
    impact,
    source_change,
)
from aksha.runtime.invalidation.keying import notice_event
from tests.support.invalidation import (
    KINDS,
    OWNER,
    Bench,
    FakeQueries,
    FakeSource,
    build_demo,
    record,
    ref,
)


@pytest.fixture
def bench(tmp_path: Path) -> Iterator[Bench]:
    b = Bench(tmp_path)
    yield b
    b.close()


def move(b: Bench, *records: str, queries: FakeQueries | None = None) -> int:
    """Move ``refs/<r>`` to version 2 in one change; return the ``source.changed`` seq."""
    source = FakeSource()
    n = len([e for e in b.events() if e.type == "source.changed"])
    source.versions[OWNER] = n
    source.change(OWNER, {f"refs/{r}": "2" for r in records})
    assert apply_source_change(b.store, OWNER, [source], f"cs-{n}", run_query=queries).accepted
    return max(e.seq for e in b.events() if e.type == "source.changed")


def chain(b: Bench, run: str = "R-0001") -> None:
    b.start(run)
    b.save(run, "p.extract/X", {"v": 1}, reads=[record("K")])
    b.save(run, "p.compare/X", {"rows": []}, reads=[ref("p.extract/X@v1").as_input()])
    b.save(run, "p.recommend/X", {"go": 1}, reads=[ref("p.compare/X@v1").as_input()])


def of(b: Bench, seq: int) -> Impact:
    view = b.view()
    change = source_change(view, seq)
    assert change is not None
    return impact(view, change)


def stale(i: Impact) -> dict[str, tuple[str, str, str | None]]:
    return {s.ref: (s.freshness, s.status, s.rebuilt_as) for s in i.stale}


def test_a_moved_record_names_its_read_and_the_chain_names_what_it_read_through(
    bench: Bench,
) -> None:
    chain(bench)
    seq = move(bench, "K")
    i = of(bench, seq)
    assert stale(i) == {
        "p.extract/X@v1": ("invalidated", "pending", None),
        "p.compare/X@v1": ("dirty", "pending", None),
        "p.recommend/X@v1": ("dirty", "pending", None),
    }
    (extract, compare, recommend) = i.stale
    (why,) = extract.why
    assert (why.via, why.record, why.reason) == ("read", "refs/K", "read-keyed")
    (why,) = compare.why
    assert (why.via, why.through, why.record) == ("downstream", "p.extract/X@v1", "refs/K")
    (why,) = recommend.why
    assert (why.via, why.through, why.record) == ("downstream", "p.compare/X@v1", "refs/K")
    (moved,) = i.records
    assert (moved.id, moved.kind, moved.from_version, moved.to_version) == (
        "refs/K",
        "record",
        1,
        2,
    )
    assert i.change.kind == "source_change" and i.change.seq == seq
    assert (i.counts.stale, i.counts.invalidated, i.counts.downstream) == (3, 1, 2)
    assert i.counts.rebuilt == 0 and i.kept == () and i.plan == ()


def test_the_rebuild_moves_each_status_from_rebuilding_to_rebuilt_or_settled(
    bench: Bench,
) -> None:
    chain(bench)
    seq = move(bench, "K")
    bench.rebuild_run("R-0002", ["R-0001"])
    i = of(bench, seq)
    assert {s.status for s in i.stale} == {"rebuilding"}
    (plan,) = i.plan
    assert (plan.run, plan.agent, plan.state, plan.for_runs) == ("R-0002", "p", "running",
                                                                 ("R-0001",))  # fmt: skip
    assert plan.reworks == ("p.compare/X", "p.extract/X", "p.recommend/X")
    # An equal rebuild of the extraction: early cutoff settles the readers with no new version.
    bench.save("R-0002", "p.extract/X", {"v": 1}, reads=[record("K", "2")])
    bench.end("R-0002")
    i = of(bench, seq)
    assert stale(i) == {
        "p.extract/X@v1": ("invalidated", "rebuilt", "p.extract/X@v2"),
        "p.compare/X@v1": ("dirty", "settled", None),
        "p.recommend/X@v1": ("dirty", "settled", None),
    }
    (plan,) = i.plan
    assert plan.state == "ended" and plan.reworks == ("p.extract/X",)
    assert i.counts.rebuilt == 1


def test_a_rebuild_that_ends_without_completing_leaves_its_work_blocked(bench: Bench) -> None:
    chain(bench)
    seq = move(bench, "K")
    bench.rebuild_run("R-0002", ["R-0001"])
    bench.end("R-0002", outcome="blocked")
    i = of(bench, seq)
    assert {s.status for s in i.stale} == {"blocked"}
    (plan,) = i.plan
    assert plan.state == "ended" and plan.reworks == ()


def test_as_of_an_earlier_seq_the_impact_is_what_it_was_then(bench: Bench) -> None:
    chain(bench)
    seq = move(bench, "K")
    bench.rebuild_run("R-0002", ["R-0001"])
    bench.save("R-0002", "p.extract/X", {"v": 2}, reads=[record("K", "2")])
    then = bench.view().upto(seq + 1)
    change = source_change(then, seq)
    assert change is not None
    earlier = impact(then, change)
    assert {s.status for s in earlier.stale} == {"rebuilding"} and earlier.as_of_seq == seq + 1
    assert stale(of(bench, seq))["p.extract/X@v1"] == ("invalidated", "rebuilt", "p.extract/X@v2")


def test_a_noticed_weak_read_is_the_first_reason_a_version_was_kept(bench: Bench) -> None:
    build_demo(bench)
    seq = move(bench, "K-C1")
    # The change's transaction noticed C2's extraction (M2 notices commit with the change).
    notice = notice_event("p.extract/C2@v1", "weak", [record("K-C2")], 1, "R-0001")
    bench.store.append(OWNER, "U8", (notice,))
    kept = {k.ref: (k.why, k.detail) for k in of(bench, seq).kept}
    assert kept["p.extract/C2@v1"] == (
        "weak_read_noticed",
        "read refs/K-C2 outside what it rests on; noticed for a recheck, not rebuilt",
    )


def test_kept_versions_each_say_why(bench: Bench) -> None:
    build_demo(bench)
    bench.start("R-0003", invalidation="off")
    bench.save("R-0003", "p.note/N", {"n": 1}, reads=[record("K-C1")])
    queries = FakeQueries()  # every query hashes as before: the same hits
    seq = move(bench, "K-C1", queries=queries)
    i = of(bench, seq)
    assert set(stale(i)) == {"p.extract/C1@v1", "p.form/C1@v1", "p.packet/C1@v1"}
    kept = {k.ref: (k.why, k.detail) for k in i.kept}
    assert kept["p.note/N@v1"][0] == "not_tracked" and "invalidation off" in kept["p.note/N@v1"][1]
    assert kept["p.prior/C1@v1"] == (
        "early_cutoff_equal",
        "1 search it read ran again and found the same hits",
    )
    assert kept["p.extract/C2@v1"] == ("not_downstream", "read nothing the change moved")
    assert kept["r.matrix@v1"][0] == "not_downstream"
    # Every latest version before the change is stale or kept, never both.
    before = {s.ref for s in i.stale} | set(kept)
    assert len(before) == len(i.stale) + len(i.kept) == 17
    assert i.counts.kept == len(i.kept) and i.queries_rerun == 2 and i.queries_changed == ()


def test_a_pending_revision_waits_on_review_and_a_requested_send_on_approval(
    bench: Bench,
) -> None:
    build_demo(bench)
    seq = move(bench, "K-C1")
    bench.rebuild_run("R-0002", ["R-0001"])
    bench.save("R-0002", "p.extract/C1", {"contributors": ["a", "b"]}, reads=[record("K-C1", "2")])
    inputs = [ref("p.selection@v1").as_input(), ref("p.extract/C1@v2").as_input()]
    bench.save("R-0002", "p.form/C1", {"names": ["a", "b"]}, reads=inputs)
    bench.save("R-0002", "p.packet/C1", {"forms": ["C1", "b"]},
               reads=[ref("p.form/C1@v2").as_input()], review="I-0100")  # fmt: skip
    i = of(bench, seq)
    assert stale(i)["p.packet/C1@v1"] == ("dirty", "waiting_review", "p.packet/C1@v2")
    assert stale(i)["p.form/C1@v1"] == ("dirty", "rebuilt", "p.form/C1@v2")
    assert i.counts.reviews_open == 1 and i.counts.approvals_waiting == 0
    # A send of the rebuilt form waits on a person: the form's status says so.
    body = ActionBody(tool="send", owner=OWNER, canonical_args=canonical_json({}),
                      targets=(("p.form/C1@v2", "sha256:" + "1" * 64),),
                      idempotency_key="send:A-0002", definition_hash="sha256:" + "0" * 64,
                      facts={})  # fmt: skip
    bench.store.append(OWNER, "U4", request_events("A-0002", body, run="R-0002", instance=None))
    i = of(bench, seq)
    assert stale(i)["p.form/C1@v1"] == ("dirty", "waiting_approval", "p.form/C1@v2")
    assert i.counts.approvals_waiting == 1 and i.counts.rebuilt == 2


def test_a_second_change_lists_only_what_it_reopened_not_what_was_stale_already(
    bench: Bench,
) -> None:
    chain(bench)
    bench.save("R-0001", "p.note/N", {"n": 1}, reads=[record("W")])
    first = move(bench, "K")
    second = move(bench, "K", "W")  # K holds its version 2: only W moves
    assert set(stale(of(bench, first))) == {"p.extract/X@v1", "p.compare/X@v1",
                                            "p.recommend/X@v1"}  # fmt: skip
    i = of(bench, second)
    assert set(stale(i)) == {"p.note/N@v1"} and i.counts.if_keyed_on_every_read == 1
    assert i.kept == ()  # the chain was stale before the second change: neither list


def test_read_keying_counts_what_every_read_would_reopen(bench: Bench) -> None:
    chain(bench)
    i = of(bench, move(bench, "K"))
    assert i.counts.if_keyed_on_every_read == i.counts.stale == 3


def test_the_change_spans_its_transaction_and_a_later_seq_finds_the_next_change(
    bench: Bench,
) -> None:
    build_demo(bench)
    first = move(bench, "K-C1", queries=FakeQueries())
    view = bench.view()
    end = change_end(view, first)
    types = [e.type for e in view.events if first < e.seq <= end]
    assert types == ["query.reexecuted", "query.reexecuted"]  # Q-C1 and Q-C2, run again
    assert end == view.seq_read and source_change(view, first + 1) is None
    second = move(bench, "K-C2")
    found = source_change(bench.view(), first + 1)
    assert found is not None and found.seq == second


def test_an_artifact_correction_is_a_change_its_readers_rebuild_from(bench: Bench) -> None:
    chain(bench)
    target = Target("artifact", "p.extract/X", "v1", path="/v")
    assert propose_correction(bench.store, OWNER, bench.ids, target, 7,
                              [Evidence("the value is seven")], route="artifact",
                              approver="person", by="person", held=1).accepted  # fmt: skip
    view = bench.view()
    assert applied_change(view, "K-0001") is None  # proposed, not applied
    assert decide_correction(bench.store, OWNER, "K-0001", approve=True, by="person",
                             version_now=lambda t: t.version, kinds=KINDS).accepted  # fmt: skip
    view = bench.view()
    change = applied_change(view, "K-0001")
    assert isinstance(change, Change)
    assert change.kind == "correction" and change.correction == "K-0001"
    assert change.artifact == ("p.extract/X@v1", "p.extract/X@v2")
    i = impact(view, change)
    (moved,) = i.records
    assert (moved.id, moved.kind, moved.from_version, moved.to_version) == (
        "p.extract/X", "artifact", 1, 2)  # fmt: skip
    assert stale(i) == {"p.compare/X@v1": ("invalidated", "pending", None),
                        "p.recommend/X@v1": ("dirty", "pending", None)}  # fmt: skip
    (why,) = i.stale[0].why
    assert (why.via, why.through, why.now) == ("read", "p.extract/X@v1", "p.extract/X@v2")


def test_since_seq_opens_a_correction_from_its_applied_fact_and_from_its_impact_seq(
    bench: Bench,
) -> None:
    """The contract's ``since_seq``: a correction's applied fact, or its change's first seq."""
    chain(bench)
    target = Target("artifact", "p.extract/X", "v1", path="/v")
    assert propose_correction(bench.store, OWNER, bench.ids, target, 7,
                              [Evidence("the value is seven")], route="artifact",
                              approver="person", by="person", held=1).accepted  # fmt: skip
    assert decide_correction(bench.store, OWNER, "K-0001", approve=True, by="person",
                             version_now=lambda t: t.version, kinds=KINDS).accepted  # fmt: skip
    later = move(bench, "K")
    view = bench.view()
    (applied,) = [e.seq for e in view.events if e.type == "correction.applied"]
    change = applied_change(view, "K-0001")
    assert change is not None and change.seq < applied <= change.end < later
    assert change_at(view, applied) == change_at(view, change.seq) == change
    # Any other seq opens the first input change at or after it, as before.
    for seq in [*range(change.seq + 1, applied), *range(applied + 1, later + 1)]:
        found = change_at(view, seq)
        assert found is not None and found.seq == later, seq
    assert change_at(view, 0) == source_change(view, 0)
    assert change_at(view, later + 1) is None
