"""The artifact graph (ADR-P05 I1): scope, versions, inputs, edges and freshness."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from aksha.runtime.invalidation.commands import apply_source_change
from aksha.runtime.invalidation.graph import Graph, artifact_graph, label_of, scope_runs
from aksha.runtime.invalidation.view import invalidation_view
from tests.support.invalidation import (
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
    build_demo(b)
    yield b
    b.close()


def graph(b: Bench, *runs: str, every: bool = False) -> Graph:
    view = b.view()
    return artifact_graph(view, invalidation_view(view), runs, all_versions_in_scope=every)


def nodes(g: Graph) -> dict[str, dict[str, object]]:
    return {n.id: vars(n) for n in g.nodes}


def edges(g: Graph) -> dict[tuple[str, str], str]:
    return {(e.source, e.target): e.type for e in g.edges}


def move_c1(b: Bench, queries: FakeQueries | None = None) -> None:
    source = FakeSource()
    source.change(OWNER, {"refs/K-C1": "2"})
    assert apply_source_change(b.store, OWNER, [source], "cs", run_query=queries).accepted


def test_a_runs_graph_holds_its_latest_versions_their_records_and_edges_read_to_reader(
    bench: Bench,
) -> None:
    g = graph(bench, "R-0001")
    found = nodes(g)
    artifacts = {i for i, n in found.items() if n["type"] == "artifact"}
    assert "p.packet/C1@v1" in artifacts and "p.selection@v1" in artifacts
    assert not any(i.startswith("r.") for i in found)  # R-0009's work: out of scope, unread
    rec = found["refs/K-C1@v1"]
    assert (rec["type"], rec["label"], rec["version"], rec["changed"]) == ("record", "refs/K-C1",
                                                                           1, False)  # fmt: skip
    e = edges(g)
    assert e[("refs/K-C1@v1", "p.extract/C1@v1")] == "read"
    assert e[("p.selection@v1", "p.form/C1@v1")] == "read"
    assert all(t in found for edge in e for t in edge)  # every edge's ends are nodes
    strong = {x.strength for x in g.edges if x.source.startswith("refs/")}
    assert strong == {"strong"}  # read-keyed runs: every record read is strong
    packet = found["p.packet/C1@v1"]
    assert (packet["freshness"], packet["latest"], packet["label"]) == ("current", True,
                                                                        "Packet · C1")  # fmt: skip
    assert g.as_of_seq == bench.view().seq_read


def test_a_rebuild_run_is_in_scope_and_its_stale_slots_read_rebuilding(bench: Bench) -> None:
    move_c1(bench)
    assert nodes(graph(bench, "R-0001"))["p.extract/C1@v1"]["freshness"] == "invalidated"
    bench.rebuild_run("R-0002", ["R-0001"])
    view = bench.view()
    assert scope_runs(view, ["R-0001"]) == {"R-0001", "R-0002"}
    found = nodes(graph(bench, "R-0001"))
    assert found["p.extract/C1@v1"]["freshness"] == "rebuilding"
    assert found["p.form/C1@v1"]["freshness"] == "rebuilding"
    assert found["p.extract/C2@v1"]["freshness"] == "current"


def test_a_rebuilt_version_shows_its_revision_of_edge_and_the_record_versions(
    bench: Bench,
) -> None:
    move_c1(bench)
    bench.rebuild_run("R-0002", ["R-0001"])
    bench.save("R-0002", "p.extract/C1", {"contributors": ["a", "b"]},
               reads=[record("K-C1", "2")])  # fmt: skip
    g = graph(bench, "R-0001")
    found, e = nodes(g), edges(g)
    assert found["p.extract/C1@v2"]["latest"] and not found["p.extract/C1@v1"]["latest"]
    assert e[("p.extract/C1@v1", "p.extract/C1@v2")] == "revision_of"
    assert e[("refs/K-C1@v2", "p.extract/C1@v2")] == "read"
    assert found["refs/K-C1@v2"]["changed"] and not found["refs/K-C1@v1"]["latest"]
    # A version older than the latest appears only as the source of its revision_of edge.
    assert "p.extract/C2@v1" in found and not any(i.endswith("@v0") for i in found)


def test_an_open_review_marks_the_slot_and_the_revision_is_no_node(bench: Bench) -> None:
    move_c1(bench)
    bench.rebuild_run("R-0002", ["R-0001"])
    bench.save("R-0002", "p.extract/C1", {"contributors": ["b"]}, reads=[record("K-C1", "2")])
    inputs = [ref("p.selection@v1").as_input(), ref("p.extract/C1@v2").as_input()]
    bench.save("R-0002", "p.form/C1", {"names": ["b"]}, reads=inputs)
    bench.save("R-0002", "p.packet/C1", {"forms": ["b"]},
               reads=[ref("p.form/C1@v2").as_input()], review="I-0100")  # fmt: skip
    found = nodes(graph(bench, "R-0001"))
    packet = found["p.packet/C1@v1"]
    assert packet["freshness"] == "pending_revision"
    assert packet["pending_revision"] == "p.packet/C1@v2" and "p.packet/C1@v2" not in found
    every = nodes(graph(bench, "R-0001", every=True))
    assert "p.packet/C1@v2" not in every and "p.extract/C1@v1" in every


def test_a_query_whose_hits_changed_is_a_node_on_the_path_the_change_took(bench: Bench) -> None:
    queries = FakeQueries({(OWNER, "Q-C1"): "h2"})
    move_c1(bench, queries)
    g = graph(bench, "R-0001")
    found = nodes(g)
    q = found["query:Q-C1@v1"]
    assert (q["type"], q["changed"], q["latest"]) == ("query", False, False)
    assert edges(g)[("query:Q-C1@v1", "p.prior/C1@v1")] == "read"
    assert "query:Q-C2@v1" not in found  # the same hits: no path


def test_a_versions_label_is_its_kind_in_words_and_its_key() -> None:
    assert label_of(ref("p.form/C1~a@v2")) == "Form · C1~a"
    assert label_of(ref("p.table@v1")) == "Table"


def test_supersedes_is_an_edge_from_the_old_version(bench: Bench) -> None:
    bench.start("R-0003")
    bench.save("R-0003", "p.note/N", {"n": 1}, reads=[record("W")])
    bench.save("R-0003", "p.note/N", {"n": 2}, reads=[record("W")], instance="again",
               supersedes="p.note/N@v1")  # fmt: skip
    e = edges(graph(bench, "R-0003"))
    assert e[("p.note/N@v1", "p.note/N@v2")] == "supersedes"
