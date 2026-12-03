"""The change-impact projection (ADR-P05 amendment I1): one change, what it reopened and why.

A person who sees "Inputs changed" asks three things: what went stale and because of what,
what stayed as it was and why it could, and where the rebuild stands. Every answer is
already in the log; this module joins it for one change, read-only, never stored (P-2).

A **change** is one transaction that moved inputs: a ``source.changed`` (an upload, a
change set, recovery's check, or an approved source correction, change set
``correction:<id>``) with the facts committed after it in the same transaction
(:data:`TAIL`) and, for an upload, the document facts just before it; or an artifact
correction's saved version (``corrections.view``). Its ``seq`` is the ``source.changed``
(or the saved version) and its ``end`` the last fact of the transaction.

1. **Stale.** The latest versions the invalidation view holds stale just after the change
   (as of ``end``) and did not hold stale just before its transaction, in save
   order. That is the outcome rule of ``corrections.view.outcome`` (C1f), for any change.
2. **Why.** For an invalidated version, each read that moved or is gone: a record read is
   ``cite`` when the version cites a span over that record whose text changed (the span,
   and the quote it held; ``quote_after`` stays None, the new text is not a span), else
   ``read``; a query, a statement, the clock and an artifact read are ``read``; the
   ``reason`` is citation keying's (M2: ``cited span``, ``scoped record``, ``cites
   nothing, so read-keyed``, ...). For a dirty version, each read that is
   unsettled is ``downstream``, ``through`` the upstream version it read, with the record
   or query the chain ends at.
3. **Status** of each stale version now: ``waiting_review`` while a diff review of it is
   open (``rebuilt_as`` the pending revision); ``rebuilt`` once a newer version of its slot,
   on its line, saved after the change, is latest and not stale, or ``waiting_approval``
   while an approval request names that version and nobody decided it; ``settled`` when it
   is no longer stale with no new version (early cutoff); ``rebuilding`` while an open
   rebuild run of its writer's agent has ``for_runs`` that meet its line; ``blocked`` when
   its review was rejected (S4) or such a rebuild run ended without completing; else
   ``pending`` (a version held behind an input that is being rebuilt is ``rebuilding``
   or ``pending``, never ``blocked``).
4. **Kept.** The latest versions before the change that are still latest and not stale
   after it, each with one reason, the first that holds: ``weak_read_noticed`` (a read the
   change moved is weak under M2 and the change noticed it), ``no_cite_to_change`` (a weak
   read with no notice), ``not_tracked`` (its agent does not rebuild, decision 38, and it
   read what moved), ``early_cutoff_equal`` (an input was rebuilt equal, a search it read
   ran again with the same hits, or the part of a moved record it read did not move),
   ``not_downstream`` (it read nothing the change moved).
5. **Plan.** The rebuild runs opened after the change and before the next one, with what
   each reworks: the stale slots it saved a replacement of, and, while it runs, the stale
   slots its agent writes on its ``for_runs`` that are not replaced yet.
6. **Counts.** ``rebuilt`` (status ``rebuilt`` or ``waiting_approval``), ``kept``,
   ``if_keyed_on_every_read`` (the same two views with citation keying off, as the demo
   prints), ``reviews_open`` and ``approvals_waiting``; and ``stale``, ``invalidated``
   and ``downstream`` (dirty).

All pure: functions of the log as read, and of the blob store for offloaded content.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Literal

from aksha.runtime.artifacts.ports import BlobStore
from aksha.runtime.artifacts.types import ArtifactRef, InputRef
from aksha.runtime.artifacts.versions import all_versions
from aksha.runtime.grounding.spans import span_index
from aksha.runtime.grounding.types import SpanIndex
from aksha.runtime.inputs.types import DOCUMENT_FACTS
from aksha.runtime.invalidation.keying import EVIDENCE_NOTICED, EXCERPTS_RECHECKED, Keyed
from aksha.runtime.invalidation.modes import UNRECORDED_MODE, run_modes, tracks_versions
from aksha.runtime.invalidation.record_versions import RecordVersions, base_record
from aksha.runtime.invalidation.reviews import approvals
from aksha.runtime.invalidation.types import EXPIRED, ReadStatus, VersionState
from aksha.runtime.invalidation.view import InvalidationView, invalidation_view
from aksha.runtime.projections.view import LogView

TAIL = frozenset(
    {
        "query.reexecuted",
        "excerpts.rechecked",
        EVIDENCE_NOTICED,
        "approval.revoked",
        "interrupt.voided",
        "correction.applied",
        "source.expired",
    }
)
"""The facts a change's transaction commits after its ``source.changed`` or saved version."""

CORRECTION_CHANGE_SET = "correction:"
"""The ``change_set`` prefix an applied source correction records (``corrections.view``)."""

ChangeKind = Literal["source_change", "correction"]
Via = Literal["cite", "read", "downstream"]
KeptWhy = Literal[
    "weak_read_noticed", "no_cite_to_change", "not_tracked", "early_cutoff_equal", "not_downstream"
]
Status = Literal[
    "rebuilt", "waiting_approval", "waiting_review", "blocked", "settled", "rebuilding", "pending"
]
REBUILT: frozenset[str] = frozenset({"rebuilt", "waiting_approval"})


@dataclass(frozen=True)
class Change:
    """One change (module doc): where it is in the log and what it moved.

    ``records`` is the ``source.changed`` payload's records (a record or part to its new
    version, None when gone); ``artifact`` is an artifact correction's (old, new) versions.
    """

    kind: ChangeKind
    seq: int
    end: int
    at: str
    correction: str | None = None
    records: Mapping[str, str | None] = field(default_factory=lambda: MappingProxyType({}))
    artifact: tuple[str, str] | None = None
    start: int | None = None
    """The transaction's first fact when it precedes ``seq``: an upload's document facts."""

    @property
    def first(self) -> int:
        """The seq the transaction starts at: ``before`` is the log up to just under it."""
        return self.seq if self.start is None else self.start


@dataclass(frozen=True)
class ChangedRecord:
    """One input the change moved: a record (numbered, ``record_versions``) or a corrected slot."""

    id: str
    kind: Literal["record", "artifact"]
    from_version: int | None
    to_version: int | None
    doc_key: str | None = None
    spans: Mapping[str, int] | None = None
    gone: bool = False


@dataclass(frozen=True)
class Why:
    """One reason a version went stale (module doc, item 2).

    ``quote_after`` is always None, by design: the changed text of a cited span is not
    stored as a span, so only the old quote (``quote_before``) can be named. The field is
    kept so the wire shape holds it (null) for a client that renders both.
    """

    via: Via
    reason: str
    record: str | None = None
    query: str | None = None
    span: str | None = None
    quote_before: str | None = None
    quote_after: str | None = None
    through: str | None = None
    now: str | None = None


@dataclass(frozen=True)
class StaleEntry:
    """One version the change reopened, why, and where its rebuild stands."""

    ref: str
    freshness: str
    why: tuple[Why, ...]
    status: Status
    rebuilt_as: str | None = None


@dataclass(frozen=True)
class KeptEntry:
    """One version the change did not reopen, and the reason (module doc, item 4)."""

    ref: str
    why: KeptWhy
    detail: str


@dataclass(frozen=True)
class PlanEntry:
    """One rebuild run the change opened, and the slots it reworks."""

    run: str
    agent: str
    for_runs: tuple[str, ...]
    reworks: tuple[str, ...]
    state: Literal["running", "ended"]


@dataclass(frozen=True)
class ImpactCounts:
    """The numbers of the change (module doc, item 6)."""

    stale: int
    invalidated: int
    downstream: int
    rebuilt: int
    kept: int
    if_keyed_on_every_read: int
    reviews_open: int
    approvals_waiting: int


@dataclass(frozen=True)
class Impact:
    """One change's impact, as of ``as_of_seq``."""

    change: Change
    records: tuple[ChangedRecord, ...]
    queries_rerun: int
    queries_changed: tuple[str, ...]
    stale: tuple[StaleEntry, ...]
    kept: tuple[KeptEntry, ...]
    plan: tuple[PlanEntry, ...]
    counts: ImpactCounts
    as_of_seq: int


# --- finding a change -------------------------------------------------------------------


def change_end(view: LogView, seq: int) -> int:
    """The last seq of the transaction whose change is at ``seq`` (its :data:`TAIL` facts)."""
    end = seq
    for e in view.events:
        if e.seq <= seq:
            continue
        if e.type not in TAIL:
            break
        end = e.seq
    return end


def change_start(view: LogView, seq: int) -> int:
    """The first seq of the transaction whose ``source.changed`` is at ``seq``.

    An upload commits its document facts just before the source change they cause
    (``inputs.reducers.documents_after``), so they belong to the change.
    """
    start = seq
    for e in reversed(view.events):
        if e.seq >= seq:
            continue
        if e.type not in DOCUMENT_FACTS:
            break
        start = e.seq
    return start


def source_change(view: LogView, since_seq: int) -> Change | None:
    """The first ``source.changed`` at or after ``since_seq``, as a change; None if none."""
    for e in view.events:
        if e.seq < since_seq or e.type != "source.changed":
            continue
        name = str(e.payload.get("change_set") or "")
        ident = (
            name[len(CORRECTION_CHANGE_SET) :] if name.startswith(CORRECTION_CHANGE_SET) else None
        )
        records = {str(k): None if v is None else str(v) for k, v in e.payload["records"].items()}
        return Change(
            kind="correction" if ident else "source_change",
            seq=e.seq,
            end=change_end(view, e.seq),
            at=e.at,
            correction=ident,
            records=MappingProxyType(records),
            start=change_start(view, e.seq),
        )
    return None


# --- the projection -----------------------------------------------------------------------


def impact(view: LogView, change: Change, *, blobs: BlobStore | None = None) -> Impact:
    """The impact of ``change`` in ``view`` (module doc). Pure."""
    return _Impact(view, change, blobs).run()


class _Impact:
    def __init__(self, view: LogView, change: Change, blobs: BlobStore | None) -> None:
        self.view = view
        self.change = change
        before_view = view.upto(change.first - 1)
        self.after_view = view.upto(change.end)
        self.before = invalidation_view(before_view, blobs=blobs)
        self.after = invalidation_view(self.after_view, blobs=blobs)
        self.now = invalidation_view(view, blobs=blobs)
        self.read_before = invalidation_view(before_view, blobs=blobs, keyed=False)
        self.read_after = invalidation_view(self.after_view, blobs=blobs, keyed=False)
        self.versions = {str(v.ref): v for v in all_versions(view, blobs=blobs)}
        self.spans: SpanIndex = span_index(view)
        self.keyed = Keyed.of(self.after_view, span_index(self.after_view))
        self.numbers = RecordVersions.of(view)
        self.modes = run_modes(view)
        window = [e for e in view.events if change.seq <= e.seq <= change.end]
        self.checks: dict[str, str] = {}
        self.noticed: dict[str, tuple[str, ...]] = {}
        self.queries: dict[str, bool] = {}
        for e in window:
            p = e.payload
            if e.type == EXCERPTS_RECHECKED:
                self.checks.update({str(k): str(v) for k, v in p["spans"].items()})
            elif e.type == EVIDENCE_NOTICED:
                ids = tuple(sorted({str(r["id"]) for r in p["reads"]}))
                self.noticed[str(p["version"])] = ids
            elif e.type == "query.reexecuted":
                self.queries[str(p["query"])] = bool(p["changed"])
        self.corrected = None if change.artifact is None else change.artifact[1]
        self.outcomes = {
            e.run: str(e.payload.get("outcome")) for e in view.events
            if e.type == "run.ended" and e.run
        }  # fmt: skip
        self.ended = frozenset(self.outcomes)
        self.rebuild_runs = self._rebuild_runs()
        self.asked = frozenset(
            t for a in approvals(view) if a.state == "requested" for t in a.targets
        )

    def run(self) -> Impact:
        stale_states = self.stale_states()
        stale = tuple(self.stale_entry(s) for s in stale_states)
        stale_refs = {s.ref for s in stale}
        kept = tuple(self.kept())
        plan = tuple(self.plan(stale, stale_states))
        read_keyed = _newly_stale(self.read_before, self.read_after, self.corrected)
        counts = ImpactCounts(
            stale=len(stale),
            invalidated=sum(1 for s in stale if s.freshness == "invalidated"),
            downstream=sum(1 for s in stale if s.freshness == "dirty"),
            rebuilt=sum(1 for s in stale if s.status in REBUILT),
            kept=len(kept),
            if_keyed_on_every_read=len(read_keyed),
            reviews_open=sum(1 for s in stale if s.status == "waiting_review"),
            approvals_waiting=sum(1 for s in stale if s.status == "waiting_approval"),
        )
        assert not stale_refs & {k.ref for k in kept}
        return Impact(
            change=self.change,
            records=self.changed_records(),
            queries_rerun=len(self.queries),
            queries_changed=tuple(sorted(q for q, moved in self.queries.items() if moved)),
            stale=stale,
            kept=kept,
            plan=plan,
            counts=counts,
            as_of_seq=self.view.seq_read,
        )

    # --- what moved ---

    def changed_records(self) -> tuple[ChangedRecord, ...]:
        c = self.change
        if c.artifact is not None:
            old, new = (ArtifactRef.parse(r) for r in c.artifact)
            return (ChangedRecord(new.slot_id(), "artifact", old.version, new.version),)
        out: list[ChangedRecord] = []
        for rid in sorted({base_record(r) for r in c.records}):
            before = self.numbers.at(rid, c.first - 1)
            after = self.numbers.at(rid, c.end)
            counts = {"kept": 0, "changed": 0, "gone": 0}
            for span_id, state in self.checks.items():
                span = self.spans.get(span_id)
                if span is not None and span.record_id == rid and state in counts:
                    counts[state] += 1
            known = before.seq <= c.first - 1
            out.append(ChangedRecord(rid, "record", before.number if known else None,
                                     None if after.gone else after.number,
                                     after.doc_key or before.doc_key,
                                     MappingProxyType(counts), after.gone))  # fmt: skip
        return tuple(out)

    # --- stale ---

    def stale_states(self) -> list[VersionState]:
        return [
            s for s in self.after.latest()
            if s.stale and str(s.ref) != self.corrected
            and not ((b := self.before.versions.get(str(s.ref))) is not None and b.stale)
        ]  # fmt: skip

    def stale_entry(self, state: VersionState) -> StaleEntry:
        ref = str(state.ref)
        if state.freshness == "invalidated":
            why = tuple(self.why_moved(state, r) for r in state.changed_reads())
        else:
            why = tuple(self.why_downstream(r) for r in state.reads if r.state == "unsettled")
        status, rebuilt_as = self.status(state)
        return StaleEntry(ref, state.freshness, why, status, rebuilt_as)

    def why_moved(self, state: VersionState, r: ReadStatus) -> Why:
        read = r.input
        version = self.versions.get(str(state.ref))
        reason = "gone" if r.state == "gone" else "moved"
        if r.now == EXPIRED:
            reason = "expired"
        elif version is not None and read.kind in ("record", "query"):
            reason = self.keyed.why(version, read)
        if read.kind == "artifact":
            return Why("read", reason, through=str(ArtifactRef.from_input(read)), now=r.now)
        if read.kind == "query":
            return Why("read", reason, query=read.id)
        if read.kind != "record":
            return Why("read", reason, record=read.id)
        base = base_record(read.id)
        span = self.changed_cite(state.ref, base)
        if span is None:
            return Why("read", reason, record=base)
        found = self.spans.get(span)
        return Why("cite", reason, record=base, span=span,
                   quote_before=None if found is None else found.text)  # fmt: skip

    def changed_cite(self, ref: ArtifactRef, record: str) -> str | None:
        """The first span ``ref`` cites over ``record`` whose recheck found it changed or gone."""
        cited = sorted(self.keyed.cited.get(str(ref), ()))
        for span_id in cited:
            span = self.spans.get(span_id)
            if (
                span is not None
                and span.record_id == record
                and self.checks.get(span_id)
                in (
                    "changed",
                    "gone",
                )
            ):
                return span_id
        return None

    def why_downstream(self, r: ReadStatus) -> Why:
        through = str(ArtifactRef.from_input(r.input))
        record, query = self.root(through, set())
        return Why("downstream", "read a version the change reopened", record=record,
                   query=query, through=through)  # fmt: skip

    def root(self, ref: str, seen: set[str]) -> tuple[str | None, str | None]:
        """The record or query a stale version's chain ends at, as of the change."""
        state = self.after.versions.get(ref)
        if state is None or ref in seen:
            return None, None
        seen.add(ref)
        if state.freshness == "invalidated":
            for r in state.changed_reads():
                if r.input.kind == "record":
                    return base_record(r.input.id), None
                if r.input.kind == "query":
                    return None, r.input.id
                if r.input.kind == "artifact":
                    return self.root(str(ArtifactRef.from_input(r.input)), seen)
            return None, None
        for r in state.reads:
            if r.state == "unsettled" and r.input.kind == "artifact":
                return self.root(str(ArtifactRef.from_input(r.input)), seen)
        return None, None

    def status(self, state: VersionState) -> tuple[Status, str | None]:
        ref = str(state.ref)
        held = self.now.versions.get(ref)
        if held is not None and held.open_revision is not None:
            return "waiting_review", str(held.open_revision)
        mine = frozenset(state.line)
        later = [
            s for s in self.now.versions.values()
            if s.ref.slot() == state.ref.slot() and s.ref.version > state.ref.version
            and s.event_seq > self.change.end and str(s.ref) not in self.now.unaccepted
            and (not s.line or bool(frozenset(s.line) & mine) or s.origin == "correction")
        ]  # fmt: skip
        settled = [s for s in later if s.is_latest and not s.stale]
        if settled:
            new = str(settled[-1].ref)
            return ("waiting_approval" if new in self.asked else "rebuilt"), new
        newest = str(later[-1].ref) if later else None
        if held is not None and not held.stale:
            return "settled", newest
        if self.rebuilding(state):
            return "rebuilding", newest
        if ref in self.now.rejected or self.gave_up(state):
            return "blocked", newest
        return "pending", newest

    def gave_up(self, state: VersionState) -> bool:
        """Whether a rebuild run for ``state``'s line ended without completing (none open)."""
        line = frozenset(state.line)
        return any(
            self.outcomes.get(run) not in (None, "complete")
            and agent == state.writer.agent and bool(for_runs & line)
            for run, (agent, for_runs) in self.rebuild_runs.items()
        )  # fmt: skip

    def rebuilding(self, state: VersionState) -> bool:
        line = frozenset(state.line)
        return any(
            run not in self.ended and agent == state.writer.agent and bool(for_runs & line)
            for run, (agent, for_runs) in self.rebuild_runs.items()
        )

    # --- runs ---

    def _rebuild_runs(self) -> Mapping[str, tuple[str, frozenset[str]]]:
        """The rebuild runs opened after the change and before the next source change."""
        out: dict[str, tuple[str, frozenset[str]]] = {}
        for e in self.view.events:
            if e.seq <= self.change.end:
                continue
            if e.type == "source.changed":
                break
            if e.type == "run.started" and e.run and e.payload.get("cause") == "rebuild":
                for_runs = frozenset(str(r) for r in e.payload.get("for_runs") or ())
                out[e.run] = (str(e.payload.get("agent", "")), for_runs)
        return out

    def plan(
        self, stale: Iterable[StaleEntry], states: Iterable[VersionState]
    ) -> Iterable[PlanEntry]:
        ended = self.ended
        by_ref = {str(s.ref): s for s in states}
        entries = list(stale)
        for run, (agent, for_runs) in self.rebuild_runs.items():
            reworks: set[str] = set()
            for entry in entries:
                slot = ArtifactRef.parse(entry.ref).slot_id()
                saved = self.versions.get(entry.rebuilt_as or "")
                if saved is not None and saved.run == run:
                    reworks.add(slot)
                elif run not in ended and entry.status in ("rebuilding", "pending"):
                    state = by_ref[entry.ref]
                    if state.writer.agent == agent and frozenset(state.line) & for_runs:
                        reworks.add(slot)
            yield PlanEntry(run, agent, tuple(sorted(for_runs)), tuple(sorted(reworks)),
                            "ended" if run in ended else "running")  # fmt: skip

    # --- kept ---

    def kept(self) -> Iterable[KeptEntry]:
        stale = {str(s.ref) for s in self.stale_states()}
        for s in self.before.latest():
            ref = str(s.ref)
            after = self.after.versions.get(ref)
            if s.stale or ref in stale or after is None or not after.is_latest or after.stale:
                continue
            yield self.kept_entry(ref, after)

    def kept_entry(self, ref: str, after: VersionState) -> KeptEntry:
        version = self.versions.get(ref)
        reads = () if version is None else version.reads
        if ref in self.noticed:
            what = ", ".join(self.noticed[ref])
            return KeptEntry(ref, "weak_read_noticed",
                             f"read {what} outside what it rests on; noticed for a recheck, "
                             "not rebuilt")  # fmt: skip
        weak = sorted({r.input.id for r in after.weak_reads()})
        if weak:
            return KeptEntry(
                ref,
                "no_cite_to_change",
                f"read {', '.join(weak)}, but cites nothing in it that changed",
            )
        touched = sorted({r.id for r in reads if self.moved(r)})
        mode = self.modes.get(version.run or "", UNRECORDED_MODE) if version else UNRECORDED_MODE
        if touched and not tracks_versions(mode):
            return KeptEntry(ref, "not_tracked",
                             f"read {', '.join(touched)}, but its agent does not rebuild on "
                             f"an input change (invalidation {mode})")  # fmt: skip
        now = self.now.versions.get(ref)
        if now is not None and now.freshness == "current_by_cutoff":
            equal = [r for r in now.reads if r.state == "equivalent"]
            if equal:
                r = equal[0]
                return KeptEntry(ref, "early_cutoff_equal",
                                 f"{ArtifactRef.from_input(r.input)} was rebuilt as {r.now} "
                                 "with equal content")  # fmt: skip
        same = sorted(
            {r.id for r in reads if r.kind == "query" and self.queries.get(r.id) is False}
        )
        if same:
            n = len(same)
            return KeptEntry(ref, "early_cutoff_equal",
                             f"{n} search{'es' if n > 1 else ''} it read ran again and found "
                             "the same hits")  # fmt: skip
        parts = sorted(
            {
                base_record(r.id)
                for r in reads
                if r.kind == "record"
                and base_record(r.id) in self.moved_bases
                and not self.moved(r)
            }
        )
        if parts:
            return KeptEntry(ref, "early_cutoff_equal",
                             f"the part of {', '.join(parts)} it read did not change")  # fmt: skip
        return KeptEntry(ref, "not_downstream", "read nothing the change moved")

    @property
    def moved_bases(self) -> frozenset[str]:
        return frozenset(base_record(r) for r in self.change.records)

    def moved(self, read: InputRef) -> bool:
        """Whether this change moved ``read``: its record (or part), or its query's hits."""
        if read.kind == "record" and read.id in self.change.records:
            return self.change.records[read.id] != read.version
        return read.kind == "query" and self.queries.get(read.id) is True


def _newly_stale(
    before: InvalidationView, after: InvalidationView, corrected: str | None
) -> tuple[str, ...]:
    return tuple(
        str(s.ref) for s in after.latest()
        if s.stale and str(s.ref) != corrected
        and not ((b := before.versions.get(str(s.ref))) is not None and b.stale)
    )  # fmt: skip
