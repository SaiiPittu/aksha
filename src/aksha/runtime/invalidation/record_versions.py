"""Record version numbers (ADR-P05 amendment I1): a source record's versions as 1, 2, 3.

A record's version is what its source says (a ``sha256:`` of an uploaded file's bytes, a
source's own token); nobody reads that. The change-impact reads name a record's versions
by number instead, counted from the log alone:

1. A record's first version is 1: the first ``document.stored`` of an uploaded file
   (record ``input/<path>``), or else the first read of it.
2. It counts one more at each fact that gives it other content: a ``document.stored``
   with other bytes (an upload again), and a ``source.changed`` that gives the whole
   record another version (a correction written to the file, a change set) or names a
   part of it (``input/x.csv#row-5``) with no upload since the last change. The upload's
   own ``source.changed`` repeats its document, so it counts nothing. A change that gives
   the whole record None marks it gone, at the same number.
3. A step keeps the uploaded file's ``doc_key``. For a file only ever uploaded, the
   numbers are its document versions.

A read names its record's number by its hash when the hash is a known version of the whole
record, else by when the read was saved. Pure: a function of the events read.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from aksha.runtime.artifacts.types import InputRef
from aksha.runtime.inputs.types import DOCUMENT_STORED
from aksha.runtime.projections.view import LogView

UPLOAD_COLLECTION = "input"
"""The collection an uploaded file's record lives in: ``input/<path>``."""


def base_record(record_id: str) -> str:
    """The whole record a record part names: ``input/x.csv#row-5`` is ``input/x.csv``."""
    return record_id.partition("#")[0]


@dataclass(frozen=True)
class RecordStep:
    """One version of a record: where it became current, its number and what is known of it.

    ``seq`` is 0 for a record's first version when no fact recorded it. ``version`` is the
    whole record's version when the log names it. ``doc_key`` is an uploaded file's key.
    """

    seq: int
    number: int
    version: str | None = None
    doc_key: str | None = None
    gone: bool = False


@dataclass(frozen=True)
class RecordVersions:
    """Each whole record to its versions, oldest first (module doc)."""

    steps: Mapping[str, tuple[RecordStep, ...]]

    @classmethod
    def of(cls, view: LogView) -> RecordVersions:
        """Number every record the log names (module doc), in one pass over the events."""
        steps: dict[str, list[RecordStep]] = {}
        stored: set[str] = set()  # records whose last step a document stored, not yet changed

        def step(rid: str, seq: int, version: str | None, doc_key: str | None = None,
                 gone: bool = False) -> None:  # fmt: skip
            held = steps.setdefault(rid, [])
            number = held[-1].number + (0 if gone else 1) if held else 1
            key = doc_key or (held[-1].doc_key if held else None)
            held.append(RecordStep(seq, number, version, key, gone))

        for e in view.events:
            p = e.payload
            if e.type == "read.recorded":
                read = p["input"]
                rid = str(read["id"])
                if read["kind"] == "record" and base_record(rid) not in steps:
                    steps[base_record(rid)] = [RecordStep(0, 1, None if "#" in rid
                                                          else str(read["version"]))]  # fmt: skip
            elif e.type == DOCUMENT_STORED:
                rid = f"{UPLOAD_COLLECTION}/{p['path']}"
                held = steps.get(rid)
                if not held or held[-1].version != str(p["blob"]):
                    if held and held[-1].seq == 0 and held[-1].version is None:
                        held.pop()  # a part read before the first upload: that upload is v1
                    step(rid, e.seq, str(p["blob"]), str(p["doc_key"]))
                    stored.add(rid)
            elif e.type == "source.changed":
                touched: dict[str, tuple[bool, str | None]] = {}
                for raw, now in p["records"].items():
                    rid = base_record(str(raw))
                    whole = "#" not in str(raw)
                    if whole or rid not in touched:
                        touched[rid] = (whole, None if now is None else str(now))
                for rid, (whole, now) in touched.items():
                    held = steps.setdefault(rid, [RecordStep(0, 1)])
                    if whole and now is None:
                        step(rid, e.seq, None, gone=True)
                    elif whole and now != held[-1].version:
                        step(rid, e.seq, now)
                    elif not whole and rid not in stored:
                        step(rid, e.seq, None)
                    stored.discard(rid)
        return cls(MappingProxyType({k: tuple(v) for k, v in steps.items()}))

    def at(self, record_id: str, seq: int) -> RecordStep:
        """The version of ``record_id`` (or its whole record) current at ``seq``."""
        steps = self.steps.get(base_record(record_id))
        if not steps:
            return RecordStep(0, 1)
        found = steps[0]
        for s in steps:
            if s.seq <= seq:
                found = s
        return found

    def of_read(self, read: InputRef, saved_seq: int) -> RecordStep:
        """The version a record read saw: by its hash when known, else as of its save."""
        if "#" not in read.id:
            for s in self.steps.get(read.id, ()):
                if s.version == read.version:
                    return s
        return self.at(read.id, saved_seq)

    def latest(self, record_id: str) -> RecordStep:
        """The record's newest version the log names."""
        steps = self.steps.get(base_record(record_id))
        return steps[-1] if steps else RecordStep(0, 1)
