"""The artifact read carries the expanded view document (ADR-P33 V2, V6).

A store holds the GPT-6.2 Sol live run's outputs (the web fixtures), saved as the runtime
saves them, with the matrix's recorded reads from the run's own log; the same matrix is
saved again under ``research_agent``, the agent-style research agent that reuses the
workflow's kinds. The reads router is given the view index of the loaded definitions, as
``aksha serve`` builds it.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest
from fastapi import FastAPI, Header
from fastapi.testclient import TestClient

from aksha.adapters.clock.fake import FakeClock
from aksha.app import (
    DEFAULT_AGENTS,
    open_blob_store,
    open_event_store,
    open_reader,
    open_session,
    session_views,
)
from aksha.interfaces.http.reads import reads_router
from aksha.runtime.definitions.loader import load_agents
from aksha.runtime.events.envelope import NewEvent
from aksha.runtime.session.worker import RuntimeThread
from aksha.runtime.storage.chain import content_hash
from aksha.runtime.storage.rows import ArtifactRow
from aksha.runtime.views import ViewIndex
from tests.support.session import config

ROOT = Path(__file__).resolve().parents[2]
LIVE = ROOT / "web" / "src" / "test" / "fixtures" / "artifacts" / "live-research"
EVENTS = ROOT / "examples" / "live" / "research-2026-11-28" / "events.jsonl"
EXTENSIONS = ROOT / "src" / "aksha" / "extensions"
OWNER = "maya"
H = {"X-Aksha-User": OWNER}


def header_tenant(x_aksha_user: str = Header()) -> str:
    return x_aksha_user


def _live_reads() -> list[dict[str, str]]:
    for line in EVENTS.read_text("utf-8").splitlines():
        e = json.loads(line)
        if e["type"] == "artifact.saved" and e["payload"]["kind"] == "research.matrix":
            reads: list[dict[str, str]] = e["payload"]["reads"]
            return reads
    raise AssertionError("no matrix save in the live log")


def _live_citations(carrier: str) -> list[dict[str, Any]]:
    out = []
    for line in EVENTS.read_text("utf-8").splitlines():
        e = json.loads(line)
        if e["type"] == "citation.bound" and e["payload"]["carrier"] == carrier:
            out.append(e["payload"])
    return out


def _save(
    store: Any,
    ref: str,
    kind: str,
    key: str | None,
    content: Any,
    reads: list[dict[str, str]],
    agent: str,
    *,
    version: int = 1,
    owner: str = OWNER,
) -> None:
    payload = {
        "ref": ref,
        "kind": kind,
        "key": key,
        "version": version,
        "content_hash": content_hash(content),
        "reads": reads,
        "origin": "task",
        "writer": {"agent": agent, "task_path": "report", "key": None},
    }
    row = ArtifactRow(
        ref=ref,
        kind=kind,
        key=key,
        version=version,
        content=content,
        content_hash=content_hash(content),
        canonical_hash="c1",
    )
    store.append(owner, "U2", [NewEvent("artifact.saved", payload, run="R-0001")], artifacts=[row])


def _drift_paths(m: Any) -> Any:
    out = json.loads(json.dumps(m))
    for row in out["rows"]:
        for p in row.get("prices", []):
            if isinstance(p.get("cite"), dict):
                p["cite"]["path"] = 7
    return out


FINDINGS_SPANS = [
    ("EX-0001", "inputs", "input/reviews/reviews.json", "sha256:77aa", 120, 410),
    ("EX-0116", "web", "web/brightfield.example/product", "sha256:5a9a", 12, 96),
    ("EX-0311", "statement", "I-0001", "c-ans-1/q1", 0, 70),
]
"""Spans the findings cite: an uploaded file, a world-web page and a person's answer."""


def _findings_spans() -> list[NewEvent]:
    spans = [
        {"span_id": i, "source": src, "record_id": rec, "version": ver, "start": a, "end": b,
         "text": f"SOURCE TEXT OF {i}", "tool": "read"}
        for i, src, rec, ver, a, b in FINDINGS_SPANS
    ]  # fmt: skip
    shown = [i for i, *_ in FINDINGS_SPANS]
    payload = {"tool": "read", "spans": spans, "shown": shown}
    return [NewEvent("excerpts.minted", payload, run="R-0001", instance="findings")]


def _findings_cites() -> list[NewEvent]:
    carrier = "research.findings@v1"
    forms = [("span", "EX-0001"), ("span", "EX-0116"), ("statement", "EX-0311")]
    out = [
        NewEvent("citation.bound", {"carrier": carrier, "form": form, "n": n, "target": target,
                                    "pointer": f"/findings/{n}/cite", "quote": "q"}, run="R-0001")
        for n, (form, target) in enumerate(forms)
    ]  # fmt: skip
    profile = {"carrier": carrier, "form": "artifact", "n": 3, "pointer": "/findings/3/cite",
               "target": "research.profile/corvane-group@v1", "path": "/prices/0"}  # fmt: skip
    return [*out, NewEvent("citation.bound", profile, run="R-0001")]


DRIFTED: list[Callable[[Any], Any]] = [
    _drift_paths,
    lambda m: {**m, "rows": {"not": "a list"}},
    lambda m: {**m, "rows": [None, 3, "x", [], {"cells": "flat", "company": 5, "prices": {}}]},
    lambda m: {**m, "columns": 4, "pages_found": {"a": 1}, "note": ["n"]},
]
"""Drifted matrix contents a model could save under a kind with no cite policy."""


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> Iterator[TestClient]:
    tmp = tmp_path_factory.mktemp("views")
    cfg = config(tmp)
    store = open_event_store(
        cfg.storage, FakeClock(datetime(2026, 11, 28, tzinfo=UTC)), writer=True
    )
    try:
        matrix_content: Any = None
        for p in sorted(LIVE.glob("*.json")):
            d = json.loads(p.read_text("utf-8"))
            reads = _live_reads() if d["kind"] == "research.matrix" else []
            if d["kind"] == "research.matrix":
                matrix_content = d["content"]
            _save(store, d["ref"], d["kind"], d.get("key"), d["content"], reads, "research")
        cites = [
            NewEvent("citation.bound", c, run="R-0001")
            for c in _live_citations("research.matrix@v1")
        ]
        store.append(OWNER, "U2", cites)
        agent_reads = [
            {**r, "id": r["id"].replace("research.", "research_agent.", 1)} for r in _live_reads()
        ]
        scope = json.loads((LIVE / "research.scope@v1.json").read_text("utf-8"))["content"]
        _save(
            store,
            "research_agent.scope@v1",
            "research_agent.scope",
            None,
            scope,
            [],
            "research_agent",
        )
        _save(
            store,
            "research_agent.matrix@v1",
            "research_agent.matrix",
            None,
            matrix_content,
            agent_reads,
            "research_agent",
        )
        # Drifted versions: the read must answer, never 500.
        for n, drifted in enumerate(DRIFTED, start=2):
            _save(store, f"research.matrix@v{n}", "research.matrix", None, drifted(matrix_content),
                  [], "research", version=n)  # fmt: skip
        # Another owner's profile, cited by this owner's matrix: never read across owners.
        secret = {"prices": [{"value": "XYZ 1 per secret", "cite": {"span": "EX-9", "quote": "q"}}]}
        _save(store, "research.profile/secret@v1", "research.profile", "secret", secret, [],
              "research", owner="someone-else")  # fmt: skip
        pointer = {"cite": {"artifact": "research.profile/secret@v1", "path": "/prices/0"}}
        crossing = {
            "rows": [{"key": "secret", "company": {"value": "Secret"}, "prices": [pointer]}]
        }
        _save(store, f"research.matrix@v{len(DRIFTED) + 2}", "research.matrix", None, crossing, [],
              "research", version=len(DRIFTED) + 2)  # fmt: skip
        store.append(OWNER, "U2", [*_findings_spans(), *_findings_cites()])
    finally:
        store.close()
    loaded = load_agents(
        [DEFAULT_AGENTS / "research", DEFAULT_AGENTS / "research_agent"], [EXTENSIONS]
    )
    index = ViewIndex({k: v for d in loaded for k, v in d.views.items()})
    app = FastAPI()
    app.include_router(
        reads_router(
            lambda: open_reader(cfg),
            lambda: open_blob_store(cfg.storage),
            header_tenant,
            views=index,
        )
    )
    with TestClient(app) as c:
        yield c


def _get(client: TestClient, ref: str) -> dict[str, Any]:
    r = client.get(f"/api/v1/artifacts/{quote(ref, safe='/@')}", headers=H)
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


def _without_numbers(x: Any) -> Any:
    if isinstance(x, list):
        return [_without_numbers(i) for i in x]
    if isinstance(x, dict):
        return {
            k: _without_numbers(v)
            for k, v in x.items()
            if not (k == "n" and x.get("type") == "cite")
        }
    return x


def _walk(x: Any) -> list[dict[str, Any]]:
    if isinstance(x, list):
        return [y for i in x for y in _walk(i)]
    if isinstance(x, dict):
        return [x, *(y for v in x.values() for y in _walk(v))]
    return []


def test_the_matrix_read_returns_its_document_with_every_pointer_resolved(
    client: TestClient,
) -> None:
    body = _get(client, "research.matrix@v1")
    assert body["document_title"] == "Competitor matrix"
    doc = body["document"]
    assert [b["type"] for b in doc] == ["paragraph", "stat_strip", "table"]
    table = doc[2]
    assert [c["label"] for c in table["columns"]] == [
        "Company",
        "Prices",
        "Privacy",
        "Counting accuracy",
        "Installation effort",
        "Battery life",
    ]
    assert table["rows"][0]["href"] == "research.profile/corvane-group@v1"
    runs = _walk(doc)
    assert sum(1 for r in runs if r.get("text") == "from profile") == 21
    assert not [
        r for r in runs if r.get("type") == "ref" and str(r.get("label", "")).startswith("see ")
    ]
    assert body["content"]["rows"][0]["key"] == "corvane-group"  # the content is sent unchanged


def test_the_agent_style_matrix_reads_with_the_same_view_by_its_local_name(
    client: TestClient,
) -> None:
    workflow = _get(client, "research.matrix@v1")
    agent_style = _get(client, "research_agent.matrix@v1")
    assert agent_style["document_title"] == "Competitor matrix"
    # Its reads name research_agent.scope, so the headers come from that scope; its cells
    # cite the research profiles, which resolve from the same store. It bound no citations
    # here, so its chips carry no numbers; everything else reads the same.
    a, w = agent_style["document"][2], workflow["document"][2]
    assert a["columns"] == w["columns"]
    got, want = [r["cells"] for r in a["rows"]], _without_numbers([r["cells"] for r in w["rows"]])
    assert got == want


def test_a_kind_without_a_spec_gets_no_document(client: TestClient) -> None:
    body = _get(client, "research.findings@v1")
    assert "document" not in body and "document_title" not in body
    assert body["content"]["findings"]


def test_a_chip_carries_the_number_the_citations_list_gives_it(client: TestClient) -> None:
    body = _get(client, "research.matrix@v1")
    assert len(body["citations"]) == 28  # what the live run bound to its matrix
    numbered: dict[str, int] = {}
    for i, c in enumerate(body["citations"]):
        numbered.setdefault(c["pointer"], i + 1)
    row = body["document"][2]["rows"][0]["cells"]
    company = next(r for r in row["company"] if r["type"] == "cite")
    assert company["n"] == numbered["/rows/0/company/cite"]
    price = next(r for r in row["prices"] if r["type"] == "cite")
    assert price["n"] == numbered["/rows/0/prices/0/cite"]
    assert price["form"] == "artifact" and price["quote"]  # numbered, and still shows the quote
    chips = [r for r in _walk(body["document"]) if r.get("type") == "cite" and "n" in r]
    assert {c["n"] for c in chips} <= set(numbered.values())
    assert {c["n"] for c in chips} == set(numbered.values())  # every bound cite has its chip


def test_a_citation_names_where_its_passage_is_never_its_text(client: TestClient) -> None:
    body = _get(client, "research.findings@v1")
    got = {c["target"]: c for c in body["citations"]}
    for span_id, source, record, version, start, end in FINDINGS_SPANS:
        c = got[span_id]
        assert (c["record_id"], c["source"], c["version"]) == (record, source, version)
        assert (c["start"], c["end"]) == (start, end)
    assert got["EX-0311"]["form"] == "statement"
    profile = got["research.profile/corvane-group@v1"]
    assert profile["form"] == "artifact" and profile["path"] == "/prices/0"
    assert profile["record_id"] is None and profile["start"] is None
    assert "SOURCE TEXT" not in json.dumps(body)  # ADR-P19 B5: the passage is never on a read


def test_serve_builds_the_index_from_the_session(tmp_path: Path) -> None:
    cfg = config(tmp_path, agent_paths=(DEFAULT_AGENTS,))
    runtime = RuntimeThread(lambda: open_session(cfg))
    runtime.start()
    try:
        index = runtime.call(session_views).result(timeout=60)
    finally:
        runtime.stop()
    assert index("research.matrix") is not None
    assert index("research_agent.matrix") == index("research.matrix")
    assert index("patent.table") is None


@pytest.mark.parametrize("n", range(2, 2 + len(DRIFTED)))
def test_a_drifted_matrix_reads_with_a_document_never_a_500(client: TestClient, n: int) -> None:
    body = _get(client, f"research.matrix@v{n}")
    assert body["document_title"] == "Competitor matrix"
    assert all(
        b["type"] in ("paragraph", "stat_strip", "table", "other_fields") for b in body["document"]
    )


def test_a_cite_never_resolves_against_another_owners_artifact(client: TestClient) -> None:
    body = _get(client, f"research.matrix@v{len(DRIFTED) + 2}")
    runs = _walk(body["document"])
    link = "research.profile/secret@v1"
    assert {"type": "ref", "ref": link, "label": f"see {link}"} in runs
    assert "XYZ 1 per secret" not in json.dumps(body["document"])
    other = client.get(
        "/api/v1/artifacts/research.profile/secret@v1", headers={"X-Aksha-User": "someone-else"}
    )
    assert other.status_code == 200  # it exists, for its owner
