"""The change-impact reads over a real offline conversation and an applied correction (ADR-P05 I1).

The research agent runs on the ``tilldew`` world (synthetic), uploaded through ``POST
/inputs/upload``, on the runtime thread exactly as ``aksha serve`` drives it. A person
proposes a correction to the uploaded review export with evidence and a citation, the
owner (``person``) approves it, the approved text becomes the file's next version, and
the work built on it rebuilds. ``GET /corrections``, ``GET /corrections/{id}``, ``GET
/impact?correction=`` and ``GET /graph`` are read over that log, now and ``as_of_seq``
earlier, and as another owner.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI, Header
from fastapi.testclient import TestClient

from aksha import data
from aksha.adapters.blobs.filesystem import FilesystemBlobStore
from aksha.adapters.clock.fake import FakeClock
from aksha.adapters.storage.sqlite import open_store
from aksha.app import DEFAULT_AGENTS, DEFAULT_EXTENSIONS, open_blob_store, open_reader, open_session
from aksha.interfaces.http.impact import impact_router
from aksha.interfaces.http.reads import reads_router
from aksha.runtime.artifacts.types import ArtifactRef
from aksha.runtime.corrections.commands import decide_correction, propose_correction
from aksha.runtime.corrections.types import Evidence, Target
from aksha.runtime.projections.view import load_view
from aksha.runtime.session import named as n
from aksha.runtime.session.views import RunStatus, run_statuses
from aksha.runtime.session.worker import RuntimeThread
from aksha.runtime.storage.ports import EventStore
from tests.support.events import START
from tests.support.invalidation import KINDS, Bench, catalogue, record
from tests.support.session import config

OWNER = "maya"
H = {"X-Aksha-User": OWNER}
OTHER = {"X-Aksha-User": "someone-else"}
SESSION = "S-impact-0001"
REQUEST = (data.suites() / "tilldew" / "g-research-happy.toml").read_text("utf-8")
PROMPT = re.search(r'^opening = "(.*)"$', REQUEST, re.M).group(1)  # type: ignore[union-attr]
REVIEWS = "exports/farmer-reviews.csv"
RECORD = f"input/{REVIEWS}"
OLD_ROW = "Too expensive for a two-acre plot."
NEW_ROW = "Too expensive, and the battery died."
EVIDENCE = "SYN-RV-07's original post also reports a dead battery"
CITE = "input/mail/dealer-note.eml.txt"
POLL_S = 0.2


def header_tenant(x_aksha_user: str = Header()) -> str:
    """The test tenant dependency: the owner is the header (the accounts layer replaces it)."""
    return x_aksha_user


@dataclass
class World:
    client: TestClient
    runtime: RuntimeThread
    reader: Callable[[], EventStore]
    files: dict[str, str]
    seq: dict[str, int] = field(default_factory=dict)

    def runs(self) -> tuple[RunStatus, ...]:
        store = self.reader()
        try:
            return run_statuses(load_view(store, OWNER))
        finally:
            store.close()

    def last_seq(self) -> int:
        store = self.reader()
        try:
            return store.last_seq(OWNER)
        finally:
            store.close()

    def submit(self, command: n.NamedCommand) -> int:
        receipt = self.runtime.submit(command).result(60)
        assert receipt.accepted, receipt
        return receipt.seq

    def get(self, path: str, headers: dict[str, str] = H, **params: Any) -> Any:
        r = self.client.get(f"/api/v1{path}", headers=headers, params=params)
        assert r.status_code == 200, r.text
        return r.json()

    def status(self, path: str, headers: dict[str, str] = H, **params: Any) -> tuple[int, Any]:
        r = self.client.get(f"/api/v1{path}", headers=headers, params=params)
        return r.status_code, r.json()


def _settled(w: World, at_least: int, timeout: float = 240.0) -> tuple[RunStatus, ...]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        runs = w.runs()
        if len(runs) >= at_least and all(r.state == "ended" for r in runs):
            return runs
        time.sleep(POLL_S)
    raise AssertionError(f"timed out waiting for {at_least} runs to end: {w.runs()}")


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Iterator[World]:
    tmp = tmp_path_factory.mktemp("impact")
    cfg = config(tmp, agent_paths=(DEFAULT_AGENTS,), extension_paths=(DEFAULT_EXTENSIONS,),
                 search="world:tilldew")  # fmt: skip
    runtime = RuntimeThread(lambda: open_session(cfg))
    runtime.start()
    reader, blobs = (lambda: open_reader(cfg)), (lambda: open_blob_store(cfg.storage))
    app = FastAPI()
    app.include_router(reads_router(reader, blobs, header_tenant, submit=runtime.submit))
    app.include_router(impact_router(reader, blobs, header_tenant))
    root = data.world_path("tilldew") / "sources"
    files = {p.relative_to(root).as_posix(): p.read_text("utf-8")
             for p in sorted(root.rglob("*")) if p.is_file()}  # fmt: skip
    try:
        with TestClient(app) as client:
            w = World(client, runtime, reader, files)
            _drive(w)
            yield w
    finally:
        runtime.stop()


def _drive(w: World) -> None:
    parts = [("file", (p, body.encode("utf-8"), "text/plain")) for p, body in w.files.items()]
    up = w.client.post("/api/v1/inputs/upload", headers=H, files=parts)
    assert up.status_code == 200, up.text
    w.submit(n.SendMessage(owner=OWNER, session=SESSION, text=PROMPT, agent="research"))
    (first,) = _settled(w, 1)
    assert first.outcome == "complete", first
    w.seq["before_proposal"] = w.last_seq()
    fixed = w.files[REVIEWS].replace(OLD_ROW, NEW_ROW)
    w.submit(n.ProposeCorrection(owner=OWNER, target=RECORD, value=fixed, evidence=(EVIDENCE,),
                                 cites=(CITE,)))  # fmt: skip
    w.seq["proposed"] = w.last_seq()
    w.submit(n.DecideCorrection(owner=OWNER, correction_id="K-0001", approve=True, by="person"))
    _settled(w, 2)
    w.seq["end"] = w.last_seq()


# --- corrections ---


def test_the_list_shows_a_proposal_then_the_applied_correction(world: World) -> None:
    (then,) = world.get("/corrections", as_of_seq=world.seq["proposed"])["corrections"]
    assert then["id"] == "K-0001" and then["state"] == "proposed"
    assert then["target"] == {"kind": "record", "id": RECORD, "pointer": None, "source": "inputs"}
    assert then["old_value"] == world.files[REVIEWS]
    assert then["new_value"] == world.files[REVIEWS].replace(OLD_ROW, NEW_ROW)
    assert then["evidence"] == [EVIDENCE] and then["cite"] == CITE and then["cites"] == [CITE]
    assert then["proposed_by"] == "person" and then["owner_role"] == "person"
    assert then["decided_by"] is None and then["decided_at"] is None
    assert then["impact_seq"] is None and then["proposed_at"]
    (now,) = world.get("/corrections")["corrections"]
    assert now["state"] == "applied" and now["decided_by"] == "person" and now["decided_at"]
    assert isinstance(now["impact_seq"], int) and now["impact_seq"] > world.seq["proposed"]
    assert world.get("/corrections", as_of_seq=world.seq["before_proposal"]) == {"corrections": []}


def test_the_detail_names_what_it_reopened_and_what_replaced_each(world: World) -> None:
    detail = world.get("/corrections/K-0001")
    assert detail["state"] == "applied" and "research.needs@v1" in detail["reopened"]
    needs = next(r for r in detail["replacements"] if r["old"] == "research.needs@v1")
    assert needs["new"] == "research.needs@v2" and needs["state"] == "replaced"
    assert any(x.startswith(RECORD) for x in needs["lineage"]), needs
    assert set(detail["reopened"]) == {r["old"] for r in detail["replacements"]}
    status, body = world.status("/corrections/K-9999")
    assert status == 404 and body["error"]["code"] == "not_found"


def test_the_impact_of_the_correction_says_why_each_output_reopened(world: World) -> None:
    detail = world.get("/corrections/K-0001")
    found = world.get("/impact", correction="K-0001")
    change = found["change"]
    assert change["kind"] == "correction" and change["id"] == "K-0001"
    assert change["seq"] == detail["impact_seq"] <= change["end_seq"]
    (moved,) = change["records"]
    assert (moved["id"], moved["kind"], moved["from"], moved["to"]) == (RECORD, "record", 1, 2)
    assert moved["doc_key"].startswith("D-") and set(moved["spans"]) == {"kept", "changed", "gone"}
    stale = {s["ref"]: s for s in found["stale"]}
    # The impact's stale list is the correction outcome's reopened list (the same rule, C1f).
    assert set(stale) == set(detail["reopened"])
    needs = stale["research.needs@v1"]
    assert needs["freshness"] == "invalidated" and needs["status"] == "rebuilt"
    assert needs["rebuilt_as"] == "research.needs@v2"
    assert all(w["record"] == RECORD and w["via"] in ("cite", "read") for w in needs["why"])
    assert all(w["reason"] for w in needs["why"])
    for s in found["stale"]:
        if s["freshness"] == "dirty":
            assert s["why"] and all(w["via"] == "downstream" and w["through"] for w in s["why"])
    kept = {k["ref"]: k for k in found["kept"]}
    assert kept and not set(kept) & set(stale)
    assert all(k["why"] in ("weak_read_noticed", "no_cite_to_change", "not_tracked",
                            "early_cutoff_equal", "not_downstream") and k["detail"]
               for k in kept.values())  # fmt: skip
    assert not any(r.startswith(("research.scope", "research.competitors")) for r in stale)
    counts = found["counts"]
    assert counts["stale"] == len(stale) == counts["invalidated"] + counts["downstream"]
    assert counts["rebuilt"] == len(stale) and counts["kept"] == len(kept)
    assert counts["if_keyed_on_every_read"] >= counts["stale"]
    (plan,) = found["plan"]
    assert plan["agent"] == "research" and plan["state"] == "ended" and plan["reworks"]
    assert found["as_of_seq"] == world.seq["end"]
    assert world.get("/impact", since_seq=change["seq"])["change"] == change


def test_since_seq_opens_the_source_correction_from_its_applied_fact_and_its_impact_seq(
    world: World,
) -> None:
    """The "Inputs changed" notice of a correction carries one of these seqs (I1f)."""
    store = world.reader()
    try:
        view = load_view(store, OWNER)
    finally:
        store.close()
    (applied,) = [e.seq for e in view.events if e.type == "correction.applied"]
    found = world.get("/impact", correction="K-0001")
    impact_seq = world.get("/corrections/K-0001")["impact_seq"]
    assert impact_seq == found["change"]["seq"] < applied <= found["change"]["end_seq"]
    assert world.get("/impact", since_seq=applied) == found
    assert world.get("/impact", since_seq=impact_seq) == found
    # A seq after the correction's change, with no input change after it, opens none.
    assert world.status("/impact", since_seq=found["change"]["end_seq"] + 1)[0] == 404


def test_since_seq_opens_an_artifact_correction_from_its_applied_fact_and_its_impact_seq(
    tmp_path: Path,
) -> None:
    bench = Bench(tmp_path)
    try:
        bench.start("R-0001")
        bench.save("R-0001", "p.extract/X", {"v": 1}, reads=[record("K")])
        bench.save("R-0001", "p.compare/X", {"rows": []},
                   reads=[ArtifactRef.parse("p.extract/X@v1").as_input()])  # fmt: skip
        target = Target("artifact", "p.extract/X", "v1", path="/v")
        assert propose_correction(bench.store, bench.owner, bench.ids, target, 7,
                                  [Evidence("the value is seven")], route="artifact",
                                  approver="person", by="person", held=1).accepted  # fmt: skip
        assert decide_correction(bench.store, bench.owner, "K-0001", approve=True,
                                 by="person", version_now=lambda t: t.version,
                                 kinds=KINDS).accepted  # fmt: skip
        (applied,) = [e.seq for e in bench.events() if e.type == "correction.applied"]
    finally:
        bench.close()
    app = FastAPI()
    app.include_router(impact_router(
        lambda: open_store(tmp_path / "aksha.sqlite", FakeClock(START), writer=False,
                           catalogue=catalogue()),
        lambda: FilesystemBlobStore(tmp_path / "blobs"), lambda: bench.owner))  # fmt: skip
    with TestClient(app) as client:

        def get(**params: Any) -> tuple[int, Any]:
            r = client.get("/api/v1/impact", params=params)
            return r.status_code, r.json()

        status, found = get(correction="K-0001")
        assert status == 200, found
        change = found["change"]
        assert change["kind"] == "correction" and change["records"][0]["kind"] == "artifact"
        (listed,) = client.get("/api/v1/corrections").json()["corrections"]
        assert listed["impact_seq"] == change["seq"] < applied <= change["end_seq"]
        assert get(since_seq=applied) == (200, found)
        assert get(since_seq=change["seq"]) == (200, found)
        # A seq in between, with no input change after it, opens none.
        for seq in [*range(change["seq"] + 1, applied), change["end_seq"] + 1]:
            assert get(since_seq=seq)[0] == 404, seq


def test_as_of_seq_reads_the_log_as_it_stood(world: World) -> None:
    status, body = world.status("/impact", correction="K-0001", as_of_seq=world.seq["proposed"])
    assert status == 409 and body["error"]["code"] == "not_applied"
    change = world.get("/impact", correction="K-0001")["change"]
    early = world.get("/impact", correction="K-0001", as_of_seq=change["end_seq"])
    assert {s["status"] for s in early["stale"]} <= {"pending", "rebuilding"}
    assert early["counts"]["rebuilt"] == 0 and early["as_of_seq"] == change["end_seq"]
    later = world.get("/impact", correction="K-0001", as_of_seq=10**9)
    assert later["as_of_seq"] == world.seq["end"]


def test_the_graph_holds_both_versions_of_the_corrected_file_and_the_rebuild(
    world: World,
) -> None:
    g = world.get("/graph", session=SESSION)
    nodes = {x["id"]: x for x in g["nodes"]}
    old, new = nodes[f"{RECORD}@v1"], nodes[f"{RECORD}@v2"]
    assert (old["type"], old["changed"], old["latest"]) == ("record", False, False)
    assert (new["changed"], new["latest"], new["doc_key"]) == (True, True, old["doc_key"])
    assert new["label"] == REVIEWS and new["freshness"] is None
    edges = {(e["from"], e["to"]): e for e in g["edges"]}
    assert edges[("research.needs@v1", "research.needs@v2")]["type"] == "revision_of"
    assert all(a in nodes and b in nodes for a, b in edges)
    cites = [e for e in g["edges"] if e["type"] == "cite"]
    assert cites and all(e["detail"]["span"].startswith("EX-") for e in cites
                         if nodes[e["from"]]["type"] == "record")  # fmt: skip
    needs = nodes["research.needs@v2"]
    assert needs["freshness"] == "current" and needs["latest"] and needs["label"] == "Needs"
    assert world.get("/graph", run="R-0001") == g  # the run's rebuilds are in its scope
    every = world.get("/graph", session=SESSION, versions="all")
    assert {x["id"] for x in every["nodes"]} >= set(nodes)
    then = world.get("/graph", session=SESSION, as_of_seq=world.seq["proposed"])
    assert f"{RECORD}@v2" not in {x["id"] for x in then["nodes"]}
    assert {x["freshness"] for x in then["nodes"] if x["type"] == "artifact"} == {"current"}


def test_another_owner_reads_nothing_of_it(world: World) -> None:
    assert world.get("/corrections", headers=OTHER) == {"corrections": []}
    for path, params in (("/corrections/K-0001", {}), ("/impact", {"correction": "K-0001"}),
                         ("/impact", {"since_seq": 0}), ("/graph", {"session": SESSION}),
                         ("/graph", {"run": "R-0001"})):  # fmt: skip
        status, body = world.status(path, headers=OTHER, **params)
        assert status == 404 and body["error"]["code"] == "not_found", (path, body)


def test_a_read_that_names_neither_or_both_is_refused(world: World) -> None:
    for path, params in (
        ("/graph", {}),
        ("/graph", {"session": SESSION, "run": "R-0001"}),
        ("/impact", {}),
        ("/impact", {"since_seq": 1, "correction": "K-0001"}),
    ):
        status, body = world.status(path, **params)
        assert status == 422 and body["error"]["code"] == "validation", (path, body)
    # A bad query parameter is refused in the same shape, naming the parameter.
    bad: tuple[tuple[str, dict[str, Any], str], ...] = (
        ("/graph", {"session": SESSION, "as_of_seq": -1}, "as_of_seq"),
        ("/graph", {"session": SESSION, "versions": "some"}, "versions"),
        ("/impact", {"since_seq": "soon"}, "since_seq"),
        ("/corrections", {"as_of_seq": "x"}, "as_of_seq"),
        ("/corrections/K-0001", {"as_of_seq": -1}, "as_of_seq"),
    )
    for path, params, name in bad:
        status, body = world.status(path, **params)
        assert status == 422 and set(body) == {"error"}, (path, body)
        assert body["error"]["code"] == "validation" and name in body["error"]["message"]
        assert [d["parameter"] for d in body["error"]["details"]] == [name]
    assert world.status("/impact", since_seq=world.seq["end"] + 1)[0] == 404
