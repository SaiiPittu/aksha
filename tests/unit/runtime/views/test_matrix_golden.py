"""The research.matrix view on the fake run and on the GPT-6.2 Sol live run (ADR-P33, design 4.1).

The inputs are the read responses the web tests use (``web/src/test/fixtures/artifacts``);
the live matrix's recorded reads come from the run's own log
(``examples/live/research-2026-11-28/events.jsonl``), as the server reads them. Each
document is compared with a golden file; ``AKSHA_UPDATE_VIEW_GOLDENS=1`` rewrites them. The
goldens live with the web fixtures (``web/src/test/fixtures/views``), where the shell's
tests render the same documents.
The live run wrote 21 of its matrix entries as pointers into the profiles (20 of the 36
price and cell entries, and one price note); every one must
resolve, so the document holds no "see <ref>" link and no empty cell where a pointer was.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from aksha.runtime.artifacts.types import ArtifactRef
from aksha.runtime.views import expand, local_name
from aksha.runtime.views.entries import pointer_only

ROOT = Path(__file__).resolve().parents[4]
FIXTURES = ROOT / "web" / "src" / "test" / "fixtures" / "artifacts"
SPEC = ROOT / "src" / "aksha" / "agents" / "research" / "views" / "matrix.json"
EVENTS = ROOT / "examples" / "live" / "research-2026-11-28" / "events.jsonl"
GOLDEN = ROOT / "web" / "src" / "test" / "fixtures" / "views"
TODAY = "2026-12-01"


def _group(name: str) -> dict[str, dict[str, Any]]:
    out = {}
    for p in sorted((FIXTURES / name).glob("*.json")):
        d = json.loads(p.read_text("utf-8"))
        out[d["ref"]] = d
    return out


def _live_reads() -> list[dict[str, str]]:
    for line in EVENTS.read_text("utf-8").splitlines():
        e = json.loads(line)
        if e["type"] == "artifact.saved" and e["payload"]["kind"] == "research.matrix":
            reads: list[dict[str, str]] = e["payload"]["reads"]
            return reads
    raise AssertionError("no matrix save in the live log")


def matrix_document(group: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    arts = _group(group)
    (matrix,) = [d for d in arts.values() if d["kind"] == "research.matrix"]
    recorded = matrix["reads"] or _live_reads()

    def reads(kind: str, key: str | None) -> tuple[str, Any] | None:
        for r in recorded:
            ref = ArtifactRef.parse(f"{r['id']}@{r['version']}")
            if (
                r["kind"] == "artifact"
                and local_name(ref.kind) == kind
                and (key is None or ref.key == key)
            ):
                return str(ref), arts[str(ref)]["content"]
        return None

    def resolve(ref: str) -> Any:
        return arts[ref]["content"] if ref in arts else None

    cites = {c["pointer"]: {**c, "n": i + 1} for i, c in enumerate(matrix["citations"])}
    spec = json.loads(SPEC.read_text("utf-8"))
    doc = expand(
        spec, matrix["content"], reads=reads, resolve=resolve, citations=cites, today=TODAY
    )
    assert doc.title == "Competitor matrix"
    return matrix, doc.blocks


def _walk(x: Any) -> list[dict[str, Any]]:
    if isinstance(x, list):
        return [y for i in x for y in _walk(i)]
    if isinstance(x, dict):
        return [x, *(y for v in x.values() for y in _walk(v))]
    return []


TONES = {"info", "warn", "danger", "success", "muted"}
FORMS = {"span", "artifact", "file", "statement"}


def _inline_ok(run: Any) -> None:
    """One inline run in the shape ``web/src/app/views/document/types.ts`` declares."""
    assert isinstance(run, dict), run
    kind = run["type"]
    if kind == "text":
        assert isinstance(run["text"], str), run
    elif kind == "pill":
        assert isinstance(run["text"], str) and run.get("tone", "muted") in TONES, run
    elif kind == "cite":
        assert run["form"] in FORMS and isinstance(run.get("n", 0), int), run
        assert all(isinstance(run[k], str) for k in run if k not in ("type", "n")), run
    elif kind == "ref":
        assert isinstance(run["ref"], str) and isinstance(run.get("label", ""), str), run
    else:
        raise AssertionError(f"unexpected inline {run}")


def _conforms(blocks: list[dict[str, Any]]) -> None:
    caption, stats, table = blocks
    assert caption["type"] == "paragraph" and caption["tone"] == "muted"
    for run in caption["text"]:
        _inline_ok(run)
    assert all(isinstance(i["label"], str) and isinstance(i["value"], str) for i in stats["items"])
    assert table["narrow"] in ("cards", "scroll")
    assert all(isinstance(c["id"], str) and isinstance(c["label"], str) for c in table["columns"])
    for row in table["rows"]:
        assert set(row) <= {"cells", "href"}
        for runs in row["cells"].values():
            for run in runs:
                _inline_ok(run)


def _pointer_entries(content: dict[str, Any]) -> int:
    rows = content["rows"]
    lists = [r.get("prices", []) for r in rows] + [
        v for r in rows for v in r.get("cells", {}).values()
    ]
    lists += [r["price_notes"] for r in rows if isinstance(r.get("price_notes"), list)]
    return sum(1 for entries in lists for e in entries if pointer_only(e) is not None)


@pytest.mark.parametrize("group", ["fake-research", "live-research"])
def test_the_matrix_document_matches_its_golden(group: str) -> None:
    _, blocks = matrix_document(group)
    _conforms(blocks)
    path = GOLDEN / f"research.matrix.{group}.json"
    text = json.dumps(blocks, indent=1, ensure_ascii=False, sort_keys=True) + "\n"
    if os.environ.get("AKSHA_UPDATE_VIEW_GOLDENS") == "1":
        path.write_text(text, encoding="utf-8")
    assert json.loads(path.read_text("utf-8")) == blocks


@pytest.mark.parametrize("group", ["fake-research", "live-research"])
def test_the_matrix_reads_caption_stats_then_the_table(group: str) -> None:
    matrix, blocks = matrix_document(group)
    assert [b["type"] for b in blocks] == ["paragraph", "stat_strip", "table"]
    caption, stats, table = blocks
    assert "never converted or averaged" in caption["text"][0]["text"]
    assert stats["items"][0] == {"label": "companies", "value": str(len(matrix["content"]["rows"]))}
    assert [c["id"] for c in table["columns"][:2]] == ["company", "prices"]
    assert table["columns"][0]["sticky"] is True
    assert len(table["rows"]) == len(matrix["content"]["rows"])
    assert all(r["href"].startswith("research.profile/") for r in table["rows"])


def test_the_live_matrix_shows_zero_unresolved_pointer_cells() -> None:
    matrix, blocks = matrix_document("live-research")
    assert _pointer_entries(matrix["content"]) == 21
    runs = _walk(blocks)
    assert [
        r for r in runs if r.get("type") == "ref" and str(r.get("label", "")).startswith("see ")
    ] == []
    marks = [r for r in runs if r == {"type": "text", "text": "from profile", "muted": True}]
    assert len(marks) == 21
    # Column headers come from the scope the matrix read, not from field names.
    assert [c["label"] for c in blocks[2]["columns"][2:]] == [
        "Privacy",
        "Counting accuracy",
        "Installation effort",
        "Battery life",
    ]
    for row in blocks[2]["rows"]:
        for cell_id, cell in row["cells"].items():
            assert cell, (row["href"], cell_id)


def test_without_its_reads_the_live_matrix_still_resolves_but_shows_raw_column_names() -> None:
    """A version that recorded no reads loses only what reads give: header names, row links."""
    arts = _group("live-research")
    (matrix,) = [d for d in arts.values() if d["kind"] == "research.matrix"]
    doc = expand(
        json.loads(SPEC.read_text("utf-8")),
        matrix["content"],
        resolve=lambda ref: arts[ref]["content"] if ref in arts else None,
    )
    table = doc.blocks[2]
    assert [c["label"] for c in table["columns"][2:]] == [
        "Privacy",
        "Counting accuracy",
        "Installation effort",
        "Battery life",
    ]
    assert all("href" not in r for r in table["rows"])
    assert sum(1 for r in _walk(doc.blocks) if r.get("text") == "from profile") == 21


def test_without_the_store_a_pointer_cell_is_a_link_to_its_output_never_blank() -> None:
    _, _ = matrix_document("live-research")
    arts = _group("live-research")
    (matrix,) = [d for d in arts.values() if d["kind"] == "research.matrix"]
    doc = expand(json.loads(SPEC.read_text("utf-8")), matrix["content"])
    links = [r for r in _walk(doc.blocks) if r.get("type") == "ref"]
    assert len(links) == 21
    assert all(r["label"] == f"see {r['ref']}" for r in links)


def test_the_matrix_spec_binds_every_top_level_key_of_both_runs() -> None:
    for group in ("fake-research", "live-research"):
        _, blocks = matrix_document(group)
        assert all(b["type"] != "other_fields" for b in blocks), group
