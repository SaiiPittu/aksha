"""Record version numbers (ADR-P05 I1): uploads by document version, other records by change."""

from __future__ import annotations

from typing import Any

from aksha.runtime.artifacts.types import InputRef
from aksha.runtime.events.envelope import Event
from aksha.runtime.invalidation.record_versions import RecordVersions, base_record
from aksha.runtime.projections.view import ArtifactsView, LogView


def _view(*facts: tuple[str, dict[str, Any]]) -> LogView:
    events = tuple(
        Event(type=t, payload=p, seq=i, owner="o1", at=f"t{i}", boot=0, schema_version=1)
        for i, (t, p) in enumerate(facts, start=1)
    )
    return LogView("o1", len(events), events, ArtifactsView((), len(events)), complete=True)


def _doc(path: str, version: int, blob: str) -> tuple[str, dict[str, Any]]:
    return ("document.stored", {"path": path, "version": version, "blob": blob,
                                "doc_key": "D-0001"})  # fmt: skip


def _changed(records: dict[str, str | None]) -> tuple[str, dict[str, Any]]:
    return ("source.changed", {"source_version": 1, "sources": {}, "records": records})


def _read(rid: str, version: str) -> tuple[str, dict[str, Any]]:
    return ("read.recorded", {"input": {"kind": "record", "id": rid, "version": version}})


def test_an_upload_takes_its_document_version() -> None:
    view = _view(
        _doc("disclosures/history.csv", 1, "sha256:a"),
        _read("input/disclosures/history.csv", "sha256:a"),
        _doc("disclosures/history.csv", 2, "sha256:b"),
        _changed({"input/disclosures/history.csv": "sha256:b"}),
    )
    numbers = RecordVersions.of(view)
    rid = "input/disclosures/history.csv"
    assert numbers.at(rid, 2).number == 1 and numbers.at(rid, 4).number == 2
    assert numbers.at(rid, 4).doc_key == "D-0001"
    assert numbers.of_read(InputRef("record", rid, "sha256:a"), 9).number == 1  # by its hash
    assert numbers.latest(rid).number == 2


def test_an_uploads_own_change_of_a_part_counts_nothing_and_a_correction_counts_one() -> None:
    rid = "input/disclosures/history.csv"
    view = _view(
        _doc("disclosures/history.csv", 1, "sha256:a"),
        _read(f"{rid}#row-2", "p1"),
        _doc("disclosures/history.csv", 2, "sha256:b"),
        _changed({f"{rid}#row-2": "p2"}),  # the upload's own change: the part it moved
        _changed({f"{rid}#row-2": "p3"}),  # a correction written to the file, no upload
    )
    assert [(s.number, s.doc_key) for s in RecordVersions.of(view).steps[rid]] == [
        (1, "D-0001"), (2, "D-0001"), (3, "D-0001")]  # fmt: skip


def test_any_other_record_counts_its_changes_and_a_part_names_its_whole() -> None:
    view = _view(
        _read("refs/K", "1"),
        _changed({"refs/K#row-1": "p2", "refs/K#row-2": "p3"}),
        _changed({"refs/K": "3"}),
        _changed({"refs/K": None}),
    )
    numbers = RecordVersions.of(view)
    assert [s.number for s in numbers.steps["refs/K"]] == [1, 2, 3, 3]
    assert numbers.steps["refs/K"][-1].gone
    assert numbers.of_read(InputRef("record", "refs/K#row-1", "p2"), 2).number == 2  # by its save
    assert numbers.of_read(InputRef("record", "refs/K", "3"), 1).number == 3
    assert numbers.at("refs/unknown", 5).number == 1
    assert base_record("input/a.csv#row-5") == "input/a.csv"
