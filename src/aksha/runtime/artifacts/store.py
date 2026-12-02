"""``ArtifactStore``: the one save path (ADR-P04 D7) and the readers over it.

``save`` checks a ``SaveRequest`` and returns the facts to commit (``Saved``); it never
appends. The step that ran the tool puts ``Saved.events`` and ``Saved.rows`` into its
``StepOutput``, so the artifact row, ``artifact.saved``, every ``relation.saved`` and the
step's ``step.completed`` commit in one transaction (U2), and a retried step replays the
recorded result instead of saving twice. The checks, in order, each refusing with a
``SaveRefused`` code and the pointer of the part to fix:

1. The kind is declared (``kind_unknown``) and the Task writes it (``rights``); a keyed
   kind has a key and an unkeyed one has none (``key_required``, ``key_not_allowed``).
2. The kind's computed fields (``compute``, ADR-P04 K1) are written over the request's
   first, so what is stored, hashed and checked is the computed content and a count a
   completion check asserts is the code's, never the model's. The content is then in the
   chain's encoding (``not_canonical_content``) and matches the kind's schema
   (``schema``). The schema half runs after check 5, so a bare ``0`` in a
   cited field is refused ``ungrounded_value``, which says what to do, not ``schema``.
3. Lineage inputs: every read the instance recorded, never a subset (D6), by generation:
   a read of an artifact version is superseded by the instance's later read of a newer
   version of that artifact (``lineage.read_generation``, ADR-P32 T5). Every primary input
   and every relation end and evidence source must be one of them (``read_not_seen``; a
   primary input whose read a newer one superseded is ``read_invalidated``).
4. Every read current (``read_invalidated``): an artifact read of a version this agent
   wrote must be its slot's current version (the latest that is not a pending revision,
   ADR-P05 D1), or, for a path-scoped read (S3), the current version's entry at that path
   must hash the same. A read of another agent's version is
   pinned (D11) and stays current; only invalidation (ADR-P05) can make it stale. A read
   that the same writer superseded in this run before saving (a version saved with
   ``supersedes``: an instance that recalled a memory record and then replaced it, ADR-P09
   D4, M5) stays current too: the writer saw both versions. A plain revision in the same
   run is not exempt. A read the instance superseded by reading the newer version is not
   in the lineage (check 3), so only the latest version it read of each artifact is
   checked; the refusal names the current version to read before saving again.
5. Grounding (ADR-P13 D2, D4, D5): every citation in the content verified, and every field
   a kind's ``CitePolicy`` names cited or, where allowed, an explicit unknown, with the
   verifier's code (``unknown_span``, ``span_not_seen``, ``stale_source``,
   ``quote_not_verbatim``, ``quote_too_short``, ``form_not_allowed``,
   ``ungrounded_value``, ...) and the pointer under ``/content``, every failing field in
   one refusal. No kind or extension can switch it off; each verified citation commits a
   ``citation.bound``.
6. Relations: never ``derived_from`` or ``supersedes`` (``provenance_relation_forbidden``),
   a declared kind (``relation_undeclared``), a declared label (``relation_label_invalid``),
   ends of the declared kinds that exist (``relation_end_invalid``), and evidence: at
   least one excerpt, one per end for ``cites="per_end"`` (``citation_missing``), each
   quote found where it points in an artifact source (``citation_invalid``), and any other
   source's quote verified against the span it names, which must be over that source
   (``span_not_of_source``; no span is ``unknown_span``, so a search hit cannot be cited).
7. One writer per slot (D4): another writer is refused ``foreign_writer``, unless its
   content equals the latest version, which it adopts as a read. A ``writers="chain"`` kind
   lets every instance of one declared Task write the slot in turn (S4).
8. Idempotency against the slot's latest version only (D8): equal content, reads and
   relations return it and commit nothing. A reverted change is a new version, and so is
   an equal save by a run that recomputes a version another run's line saved and this
   run did not reuse (ADR-P04 R1).
9. ``supersedes`` (ADR-P09 D11), checked with the relations: it must name the slot's
   latest version (``supersedes_invalid``). The store, not the request, then adds the
   ``supersedes`` relation (new version to old, no evidence: the relation is lineage, which
   only the runtime records) to the save's ``relation.saved`` facts.

A request that names the answer it is saved from (``SaveRequest.answer``, set only by the
runtime's answer save, ``loop/answers.py``: the choice binding of ADR-P04) records it on
the version; the agent loop refuses a tool's save of a kind a declared choice saves.

Phrase rules, validators (S1), derived kinds (D9) and lifecycle are not built; nor is a
kind's ``save="tool_only"``, which needs the tool's name on the request.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Callable, Collection, Iterable, Mapping
from types import MappingProxyType
from typing import Any, Literal

from jsonschema import Draft202012Validator

from aksha.runtime.artifacts import lineage as _lineage
from aksha.runtime.artifacts import relations as _relations
from aksha.runtime.artifacts import versions as _versions
from aksha.runtime.artifacts.errors import BlobError, SaveRefused
from aksha.runtime.artifacts.hashing import (
    canonical_hash,
    content_hash,
    entry_hash,
    reads_hash,
    resolve,
)
from aksha.runtime.artifacts.ports import BlobStore
from aksha.runtime.artifacts.types import (
    PROVENANCE_RELATIONS,
    SELF,
    ArtifactKind,
    ArtifactRef,
    ArtifactVersion,
    End,
    Excerpt,
    InputRef,
    LineageGraph,
    Origin,
    Relation,
    RelationKind,
    RelationRequest,
    Saved,
    SaveRequest,
    WriterId,
    sorted_inputs,
)
from aksha.runtime.canonical import NotCanonical, nul_path, thaw
from aksha.runtime.events.envelope import NewEvent
from aksha.runtime.grounding.facts import citation_bound
from aksha.runtime.grounding.facts import evidence as save_evidence
from aksha.runtime.grounding.types import CiteError, SpanCite, Verified
from aksha.runtime.grounding.verify import Evidence, verify_citation, verify_content
from aksha.runtime.projections.view import LogView
from aksha.runtime.storage.rows import ArtifactRow

_Resolved = tuple[str, str | None, InputRef, InputRef, tuple[Excerpt, ...]]
"""A checked relation: full kind, label, src, dst, evidence."""


def _resolve_name(name: str, namespace: str) -> str:
    """A full name: ``name`` if it has a dot, else ``namespace.name`` (as the loader does)."""
    return name if "." in name or name.startswith("record:") else f"{namespace}.{name}"


def _json_pointer(parts: Iterable[str | int]) -> str:
    return "".join("/" + str(p).replace("~", "~0").replace("/", "~1") for p in parts)


def _strings(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, list | tuple):
        for v in value:
            yield from _strings(v)


def _not_in_reads(item: InputRef, reads: frozenset[InputRef], at: str) -> SaveRefused:
    """``read_not_seen`` for an end or source the save's reads do not hold.

    When the instance read a newer version of the same artifact, the version named may have
    been read and then superseded (``lineage.read_generation``), so the refusal names the
    newer version to use, not "never read here".
    """
    if item.kind == "artifact":
        named = ArtifactRef.from_input(item)
        read = [ArtifactRef.from_input(r).version for r in reads if r.kind == "artifact"
                and r.id == item.id]  # fmt: skip
        if read and max(read) > named.version:
            newer = ArtifactRef(named.kind, named.key, max(read))
            return SaveRefused(
                "read_not_seen", at,
                f"{item} is not among the reads this save builds on: a newer version of it, "
                f"{newer}, was read here since; name that version",
            )  # fmt: skip
    return SaveRefused("read_not_seen", at, f"{item} was never read here")


def _whole(read: InputRef) -> InputRef:
    return read if read.path is None else InputRef(read.kind, read.id, read.version)


class ArtifactStore:
    """The save path and the version, lineage and relation readers for one definition.

    ``kinds`` and ``relations`` are keyed by full name (``LoadedDefinition.kinds``).
    ``blobs`` is where offloaded payload values live; without it a reader refuses a
    payload holding a stub (``blob_store_required``).
    """

    def __init__(
        self,
        kinds: Mapping[str, ArtifactKind],
        relations: Mapping[str, RelationKind] | None = None,
        *,
        blobs: BlobStore | None = None,
    ) -> None:
        """Hold the declared kinds and relations and the blob store."""
        self._kinds = dict(kinds)
        self._relations = dict(relations or {})
        self._blobs = blobs

    # --- readers ---------------------------------------------------------------------

    @property
    def kinds(self) -> Mapping[str, ArtifactKind]:
        """The declared kinds by full name."""
        return MappingProxyType(self._kinds)

    def kind_name(self, name: str, agent: str) -> str:
        """The full name a save of ``name`` by ``agent`` resolves to."""
        return _resolve_name(name, agent)

    def latest(self, view: LogView, kind: str, key: str | None) -> ArtifactVersion | None:
        """The slot's newest version."""
        return _versions.latest(view, kind, key, blobs=self._blobs)

    def current(self, view: LogView, kind: str, key: str | None) -> ArtifactVersion | None:
        """The latest version that is not an unaccepted pending revision."""
        return _versions.current(view, kind, key, blobs=self._blobs)

    def version(self, view: LogView, ref: ArtifactRef) -> ArtifactVersion | None:
        """The version ``ref`` names."""
        return _versions.version(view, ref, blobs=self._blobs)

    def versions(self, view: LogView, kind: str, key: str | None) -> tuple[ArtifactVersion, ...]:
        """The slot's versions, oldest first."""
        return _versions.versions(view, kind, key, blobs=self._blobs)

    def lineage(
        self,
        view: LogView,
        ref: ArtifactRef,
        *,
        direction: Literal["up", "down"] = "up",
        depth: int | None = None,
    ) -> LineageGraph:
        """What ``ref`` was built from (``up``) or what was built from it (``down``)."""
        return _lineage.lineage(view, ref, direction=direction, depth=depth, blobs=self._blobs)

    def relations(
        self,
        view: LogView,
        *,
        kind: str | None = None,
        touching: ArtifactRef | InputRef | None = None,
    ) -> tuple[Relation, ...]:
        """The current relations, by kind or by an end."""
        return _relations.relations(view, kind=kind, touching=touching, blobs=self._blobs)

    def components(self, view: LogView, kind: str) -> tuple[frozenset[InputRef], ...]:
        """The groups of ends the current relations of ``kind`` join (S2)."""
        return _relations.components(view, kind, blobs=self._blobs)

    def put_blob(self, data: bytes) -> str:
        """Store ``data`` in the blob store; its ref, ``sha256:<hex>``."""
        return self._need_blobs().put(data)

    def get_blob(self, ref: str) -> bytes:
        """The bytes named ``ref``, re-hashed by the blob store."""
        return self._need_blobs().get(ref)

    def _need_blobs(self) -> BlobStore:
        if self._blobs is None:
            raise BlobError("blob_store_required", "this artifact store has no blob store")
        return self._blobs

    # --- the save path -----------------------------------------------------------------

    def save(
        self,
        view: LogView,
        request: SaveRequest,
        *,
        writer: WriterId,
        run: str,
        instance: str,
        step: str,
        writes: Collection[str],
        pending_reads: Iterable[InputRef] = (),
        origin: Origin = "task",
    ) -> Saved:
        """Check ``request`` and return the facts that save it (module doc, checks 1 to 8).

        ``view`` is the owner's log as the step sees it; ``writes`` are the full kind
        names the Task may write; ``pending_reads`` are reads recorded in this same step
        and not yet committed. The returned version's ``event_seq`` is 0 until the step's
        result commits.
        """
        kind_name = _resolve_name(request.kind, writer.agent)
        kind = self._kinds.get(kind_name)
        writable = ", ".join(repr(w) for w in sorted(writes)) or "no kind"
        if kind is None:
            raise SaveRefused(
                "kind_unknown",
                "/kind",
                f"no artifact kind {kind_name!r}; this Task writes {writable}",
            )
        if kind_name not in writes:
            raise SaveRefused(
                "rights", "/kind", f"this Task does not write {kind_name!r}; it writes {writable}"
            )
        if kind.keyed and request.key is None:
            raise SaveRefused("key_required", "/key", f"{kind_name} is keyed")
        if not kind.keyed and request.key is not None:
            raise SaveRefused("key_not_allowed", "/key", f"{kind_name} is not keyed")
        content = computed(
            kind, request.content,
            lambda n: self.current(view, _resolve_name(n, writer.agent), None),
        )  # fmt: skip
        hashed = _content_hash(content)
        pending = tuple(pending_reads)
        reads = _lineage.lineage_reads(view, run, instance, pending)
        made = _lineage.recorded_reads(view, run, instance) | frozenset(pending)
        for i, primary in enumerate(request.primary_inputs):
            if primary in reads:
                continue
            if primary in made:
                raise SaveRefused(
                    "read_invalidated", f"/primary_inputs/{i}",
                    f"{primary} was read, and a newer version of it was read since: "
                    "name the version read last",
                )  # fmt: skip
            raise SaveRefused(
                "read_not_seen", f"/primary_inputs/{i}", f"{primary} was never read here"
            )
        self._check_current(view, reads, writer, run)
        ev = save_evidence(
            view, run=run, instance=instance, reads=reads, artifact=lambda r: self._content(view, r)
        )
        bound = _grounded(verify_content(content, kind.cites, ev))
        _check_schema(kind, content)
        prior = self.latest(view, kind_name, request.key)
        number = 1 if prior is None else prior.ref.version + 1
        ref = ArtifactRef(kind_name, request.key, number)
        checked = tuple(
            self._check_relation(view, i, rr, writer, reads, ref, ev)
            for i, rr in enumerate(request.relations)
        )
        if request.supersedes is not None:
            checked += (_supersedes(request.supersedes, prior, ref),)
        lineage = sorted_inputs(reads)
        if prior is not None and not _may_write(kind, prior.writer, writer):
            if prior.content_hash == hashed:
                return self._adopt(view, prior, run=run, instance=instance, step=step)
            raise SaveRefused(
                "foreign_writer",
                "",
                f"{ref.slot_id()} is written by {prior.writer.task_path!r} of agent "
                f"{prior.writer.agent!r}; this instance may only adopt an equal version",
            )
        if (
            prior is not None
            and self._equal(view, prior, hashed, lineage, checked)
            and not _hidden_from(view, run, writer, prior)
        ):
            return Saved(prior, replayed=True)
        return self._new(
            view, kind, ref, content, hashed, lineage, checked, bound, request, writer,
            origin=origin, run=run, instance=instance, step=step,
        )  # fmt: skip

    def _content(self, view: LogView, ref: ArtifactRef) -> Mapping[str, Any] | None:
        found = self.version(view, ref)
        return None if found is None else found.content

    def _adopt(
        self, view: LogView, prior: ArtifactVersion, *, run: str, instance: str, step: str
    ) -> Saved:
        """Another writer's equal save: no new version, the version is read instead (D4)."""
        events = _lineage.reads_to_record(
            view, (prior.ref.as_input(),), run=run, instance=instance, step=step
        )
        return Saved(prior, events=events, replayed=True)

    def _equal(
        self,
        view: LogView,
        prior: ArtifactVersion,
        hashed: str,
        lineage: tuple[InputRef, ...],
        checked: tuple[_Resolved, ...],
    ) -> bool:
        """Whether a save repeats ``prior`` in content, reads and relations (D8)."""
        if prior.content_hash != hashed or prior.reads_hash != reads_hash(lineage):
            return False
        own = _relations.relations(view, carrier=prior.ref, current_only=False, blobs=self._blobs)
        mine = prior.ref.as_input()
        then = sorted(_relation_key(r.kind, r.label, r.src, r.dst, r.evidence, mine) for r in own)
        new_self = dataclasses.replace(mine, version=f"v{prior.ref.version + 1}")
        now = sorted(_relation_key(*c, new_self) for c in checked)
        return then == now

    def _new(
        self,
        view: LogView,
        kind: ArtifactKind,
        ref: ArtifactRef,
        content: Mapping[str, Any],
        hashed: str,
        lineage: tuple[InputRef, ...],
        checked: tuple[_Resolved, ...],
        bound: tuple[Verified, ...],
        request: SaveRequest,
        writer: WriterId,
        *,
        origin: Origin,
        run: str,
        instance: str,
        step: str,
    ) -> Saved:
        canonical = canonical_hash(kind, content)
        r_hash = reads_hash(lineage)
        primary = sorted_inputs(request.primary_inputs)
        payload: dict[str, Any] = {
            "ref": str(ref),
            "kind": ref.kind,
            "key": ref.key,
            "version": ref.version,
            "content_hash": hashed,
            "canonical_hash": canonical,
            "reads": [r.as_json() for r in lineage],
            "reads_hash": r_hash,
            "primary_inputs": [r.as_json() for r in primary],
            "writer": writer.as_json(),
            "origin": origin,
        }
        if request.answer is not None:
            payload["answer"] = request.answer
        envelope = {"run": run, "instance": instance, "step": step}
        events: list[NewEvent] = [NewEvent("artifact.saved", payload, **envelope)]
        for n, (rkind, label, src, dst, evidence) in enumerate(checked):
            events.append(
                _relations.relation_saved(rkind, label, src, dst, evidence, ref, n, **envelope)
            )
        for n, verified in enumerate(bound):
            events.append(citation_bound(verified, carrier=str(ref), n=n, **envelope))
        row = ArtifactRow(str(ref), ref.kind, ref.key, ref.version, content, hashed, canonical)
        version = ArtifactVersion(
            owner=view.owner, ref=ref, content=content, content_hash=hashed,
            canonical_hash=canonical, reads=lineage, reads_hash=r_hash, writer=writer,
            origin=origin, run=run, step=step, event_seq=0, primary_inputs=primary,
            answer=request.answer,
        )  # fmt: skip
        return Saved(version, events=tuple(events), rows=(row,))

    def _check_current(
        self, view: LogView, reads: frozenset[InputRef], writer: WriterId, run: str | None
    ) -> None:
        """Check 4: every artifact read this agent wrote is still its slot's latest."""
        for read in sorted_inputs(reads):
            if read.kind != "artifact":
                continue
            ref = ArtifactRef.from_input(read)
            seen = self.version(view, ref)
            if seen is None:
                raise SaveRefused("read_invalidated", "", f"{read} is not in the store")
            if seen.writer.agent != writer.agent:
                continue  # pinned: another agent's version (D11)
            newest = self.current(view, *ref.slot())
            if newest is None or newest.ref == ref:
                continue
            if newest.writer == writer and newest.run == run and _supersedes_slot(view, newest):
                continue  # this writer superseded it in this run, after reading it
            if read.path is not None and read.entry_hash is not None:
                try:
                    if entry_hash(newest.content, read.path) == read.entry_hash:
                        continue
                except KeyError:
                    pass
            if ref.version > newest.ref.version:
                raise SaveRefused(
                    "read_invalidated", "",
                    f"{read} was read, and it is a pending revision under review; the current "
                    f"version is {newest.ref}",
                )  # fmt: skip
            raise SaveRefused(
                "read_invalidated", "",
                f"{read} was read, and {newest.ref} has replaced it: read the current "
                f"version, {newest.ref}, then save again",
            )  # fmt: skip

    def _check_relation(
        self,
        view: LogView,
        i: int,
        rr: RelationRequest,
        writer: WriterId,
        reads: frozenset[InputRef],
        carrier: ArtifactRef,
        ev: Evidence,
    ) -> _Resolved:
        """Check 6 for the ``i``-th requested relation; its full kind, label, ends, evidence."""
        at = f"/relations/{i}"
        if rr.kind.rsplit(".", 1)[-1] in PROVENANCE_RELATIONS:
            raise SaveRefused(
                "provenance_relation_forbidden", f"{at}/kind",
                f"{rr.kind!r} is lineage, which only the runtime records",
            )  # fmt: skip
        name = _resolve_name(rr.kind, writer.agent)
        spec = self._relations.get(name)
        if spec is None:
            raise SaveRefused("relation_undeclared", f"{at}/kind", f"no relation kind {name!r}")
        if (rr.label not in spec.labels) if spec.labels else (rr.label is not None):
            allowed = list(spec.labels) or "no label"
            raise SaveRefused(
                "relation_label_invalid", f"{at}/label", f"{rr.label!r}: {name} takes {allowed}"
            )
        namespace = name.rsplit(".", 1)[0]
        src = self._end(view, rr.src, spec.src, namespace, reads, carrier, f"{at}/src")
        dst = self._end(view, rr.dst, spec.dst, namespace, reads, carrier, f"{at}/dst")
        if not rr.evidence:
            raise SaveRefused("citation_missing", f"{at}/evidence", "a relation cites evidence")
        if spec.cites == "per_end":
            for side, end in (("src", src), ("dst", dst)):
                if end != carrier.as_input() and not any(
                    x.source.same_source(end) for x in rr.evidence
                ):
                    raise SaveRefused(
                        "citation_missing", f"{at}/evidence", f"no excerpt from the {side} end"
                    )
        for j, excerpt in enumerate(rr.evidence):
            self._check_excerpt(view, excerpt, reads, f"{at}/evidence/{j}", ev)
        return (name, rr.label, src, dst, tuple(rr.evidence))

    def _end(
        self,
        view: LogView,
        end: End,
        allowed: tuple[str, ...],
        namespace: str,
        reads: frozenset[InputRef],
        carrier: ArtifactRef,
        at: str,
    ) -> InputRef:
        """One relation end, resolved (``self`` is the carrier) and checked."""
        kinds = {_resolve_name(a, namespace) for a in allowed}
        if end == SELF:
            if carrier.kind not in kinds:
                raise SaveRefused("relation_end_invalid", at, f"{carrier.kind} is not {kinds}")
            return carrier.as_input()
        if not isinstance(end, InputRef):
            raise SaveRefused("relation_end_invalid", at, f"an end is an input or 'self': {end!r}")
        if end.kind == "record":
            declared = f"record:{end.id.split('/', 1)[0]}"
            if declared not in kinds:
                raise SaveRefused("relation_end_invalid", at, f"{declared} is not {sorted(kinds)}")
        elif end.kind == "artifact":
            ref = ArtifactRef.from_input(end)
            if ref.kind not in kinds:
                raise SaveRefused("relation_end_invalid", at, f"{ref.kind} is not {sorted(kinds)}")
            if self.version(view, ref) is None:
                raise SaveRefused("relation_end_invalid", at, f"{ref} is not in the store")
        else:
            raise SaveRefused("relation_end_invalid", at, f"a {end.kind} input is no relation end")
        if _whole(end) not in {_whole(r) for r in reads}:
            raise _not_in_reads(end, reads, at)
        return _whole(end)

    def _check_excerpt(
        self, view: LogView, excerpt: Excerpt, reads: frozenset[InputRef], at: str, ev: Evidence
    ) -> None:
        source = _whole(excerpt.source)
        if source not in {_whole(r) for r in reads}:
            raise _not_in_reads(source, reads, f"{at}/source")
        if not excerpt.quote.strip():
            raise SaveRefused("citation_invalid", f"{at}/quote", "an excerpt quotes something")
        if source.kind != "artifact":
            _check_span_excerpt(excerpt, source, ev, at)
            return
        cited = self.version(view, ArtifactRef.from_input(source))
        try:
            found, value = resolve(cited.content, excerpt.pointer) if cited else (False, None)
        except ValueError:
            found, value = False, None
        if not found:
            raise SaveRefused(
                "citation_invalid", f"{at}/pointer", f"{source} has no {excerpt.pointer!r}"
            )
        if not any(excerpt.quote in s for s in _strings(value)):
            raise SaveRefused(
                "citation_invalid", f"{at}/quote",
                f"the quote is not in {source} at {excerpt.pointer or '/'}",
            )  # fmt: skip


GROUNDING_ERRORS_SHOWN = 20
"""The most grounding errors one refusal spells out; the rest are counted, not listed."""


def _grounded(results: Iterable[Verified | CiteError]) -> tuple[Verified, ...]:
    """Check 5 (grounding): the verified citations, or one ``SaveRefused`` for every failure.

    Like a schema refusal, every failing field is reported at once, each with the rule it
    broke, so the model can fix them all in its next call. The code is the first failure's.
    """
    out: list[Verified] = []
    errors: list[CiteError] = []
    for result in results:
        if isinstance(result, CiteError):
            errors.append(result)
        else:
            out.append(result)
    if not errors:
        return tuple(out)
    first = errors[0]
    if len(errors) == 1:
        raise SaveRefused(first.code, "/content" + first.pointer, first.message)
    paths = tuple("/content" + e.pointer for e in errors)
    listed = "; ".join(
        f"/content{e.pointer}: {e.code}: {e.message}" for e in errors[:GROUNDING_ERRORS_SHOWN]
    )
    more = len(errors) - GROUNDING_ERRORS_SHOWN
    listed += f"; and {more} more" if more > 0 else ""
    raise SaveRefused(
        first.code, "/content",
        f"{len(errors)} grounding errors, fix them all: {listed}", paths=paths,
    )  # fmt: skip


def _check_span_excerpt(excerpt: Excerpt, source: InputRef, ev: Evidence, at: str) -> None:
    """A non-artifact excerpt's quote, verified against the span minted over its source."""
    if excerpt.span is None:
        raise SaveRefused(
            "unknown_span", f"{at}/span",
            f"a quote from {source} cites the span a tool minted over its text",
        )  # fmt: skip
    span = ev.spans.get(excerpt.span)
    if span is not None and (span.record_id, span.version) != (source.id, source.version):
        raise SaveRefused(
            "span_not_of_source", f"{at}/span",
            f"{excerpt.span} is over {span.record_id}@{span.version}, not {source}",
        )  # fmt: skip
    result = verify_citation(SpanCite(excerpt.span, excerpt.quote), ev, pointer=at)
    if isinstance(result, CiteError):
        raise SaveRefused(result.code, result.pointer, result.message)


SUPERSEDES = "supersedes"
"""The relation kind a ``SaveRequest.supersedes`` commits (ADR-P09 D11)."""


def _supersedes(target: str, prior: ArtifactVersion | None, ref: ArtifactRef) -> _Resolved:
    """Check 9: ``target`` is the slot's latest version; the relation that records it."""
    try:
        old = ArtifactRef.parse(target)
    except ValueError:
        msg = f"not a version: {target!r}"
        raise SaveRefused("supersedes_invalid", "/supersedes", msg) from None
    if prior is None or old != prior.ref:
        latest = "nothing" if prior is None else str(prior.ref)
        raise SaveRefused(
            "supersedes_invalid", "/supersedes",
            f"{old} is not the latest version of {ref.slot_id()} (it holds {latest})",
        )  # fmt: skip
    return (SUPERSEDES, None, ref.as_input(), old.as_input(), ())


def _supersedes_slot(view: LogView, version: ArtifactVersion) -> bool:
    """Whether ``version`` was saved with ``supersedes`` (the M5 exemption's condition)."""
    carrier = str(version.ref)
    return any(
        e.type == "relation.saved"
        and e.payload.get("kind") == SUPERSEDES
        and e.payload.get("carrier") == carrier
        for e in view.events
    )


def _may_write(kind: ArtifactKind, owner: WriterId, writer: WriterId) -> bool:
    """Whether ``writer`` may write a slot ``owner`` wrote first (D4, S4)."""
    if kind.writers == "chain":
        return (owner.agent, owner.task_path) == (writer.agent, writer.task_path)
    return owner == writer


def _relation_key(
    kind: str,
    label: str | None,
    src: InputRef,
    dst: InputRef,
    evidence: tuple[Excerpt, ...],
    carrier: InputRef,
) -> tuple[Any, ...]:
    """A relation as compared across two saves, with the carrier end written as ``self``."""

    def end(x: InputRef) -> tuple[str, ...]:
        return ("self",) if x == carrier else x.sort_key()

    proof = tuple(sorted((x.source.sort_key(), x.quote, x.pointer, x.span or "") for x in evidence))
    return (kind, label or "", end(src), end(dst), proof)


def _hidden_from(view: LogView, run: str, writer: WriterId, prior: ArtifactVersion) -> bool:
    """Whether ``prior`` was written for another run's line that ``run`` did not reuse.

    Cross-run reuse (ADR-P04 R1): a run that recomputes a writer's work does not see the
    earlier run's versions, so an equal save is a new version for it, not a repeat (D8
    stays: a retry within one line returns the version it saved).
    """
    from aksha.runtime.tasks.reuse import hidden_for  # the tasks layer reads this store

    return str(prior.ref) in hidden_for(view, run, writer)


def computed(
    kind: ArtifactKind,
    content: Mapping[str, Any],
    latest: Callable[[str], ArtifactVersion | None] | None = None,
) -> Mapping[str, Any]:
    """Check 2's first step: ``content`` with the kind's computed fields written over it.

    The function gets a plain copy, so it may change it in place. A kind with
    ``compute_reads`` also gets each named kind's current content, found by ``latest``
    (a name as the kind declares it, to its current version). One that raises, or returns
    no object, refuses the save ``schema`` with the reason, as a malformed content would be.
    """
    if kind.compute is None:
        return content
    try:
        if kind.compute_reads:
            reads = {}
            for name in kind.compute_reads:
                found = None if latest is None else latest(name)
                reads[name] = None if found is None else thaw(found.content)
            out = kind.compute(thaw(content), reads)  # type: ignore[call-arg]
        else:
            out = kind.compute(thaw(content))
    except Exception as e:  # an agent's function: its failure is the save's refusal
        raise SaveRefused(
            "schema", "/content", f"{kind.name}: its computed fields could not be derived "
            f"from this content ({type(e).__name__}: {e}); check the content's shape"
        ) from None  # fmt: skip
    if not isinstance(out, Mapping):
        raise SaveRefused("schema", "/content", f"{kind.name}: compute returned no object")
    return out


def checked_content(kind: ArtifactKind, content: Mapping[str, Any]) -> str:
    """Check 2 for a save made outside a Task (an approved correction): the content hash.

    Raises ``SaveRefused`` (``not_canonical_content`` or ``schema``) as a Task's save would.
    """
    hashed = _content_hash(content)
    _check_schema(kind, content)
    return hashed


def _content_hash(content: Mapping[str, Any]) -> str:
    """Check 2's encoding half: the content hash, or ``not_canonical_content``."""
    nul = nul_path(content)
    if nul is not None:
        raise SaveRefused("not_canonical_content", "/content", f"NUL (\\u0000) at {nul}")
    try:
        return content_hash(content)
    except NotCanonical as e:
        raise SaveRefused("not_canonical_content", "/content", f"{e.path}: {e.reason}") from None


_FRAGMENT_CHARS = 400
"""The longest expected-schema fragment a schema refusal quotes for one path."""


def _fragment(schema: Any) -> str:
    text = json.dumps(thaw(schema), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return text if len(text) <= _FRAGMENT_CHARS else text[: _FRAGMENT_CHARS - 3] + "..."


def _schema_errors(schema: Mapping[str, Any], content: Mapping[str, Any]) -> list[tuple[str, str]]:
    """Every (pointer, message) of ``content`` against ``schema``, each with what was expected.

    A missing required property is reported at its own path with its own schema; any other
    error at the failing value's path with the schema part that refused it.
    """
    found: dict[str, str] = {}
    for error in Draft202012Validator(dict(schema)).iter_errors(thaw(content)):
        base = list(error.absolute_path)
        sub = error.schema if isinstance(error.schema, Mapping) else {}
        if error.validator == "required" and isinstance(error.instance, Mapping):
            props = sub.get("properties", {})
            for name in error.validator_value:
                if name not in error.instance:
                    expected = props.get(name, {}) if isinstance(props, Mapping) else {}
                    pointer = "/content" + _json_pointer([*base, name])
                    found.setdefault(
                        pointer, f"{name!r} is required; expected {_fragment(expected)}"
                    )
            continue
        if error.validator == "additionalProperties" and isinstance(error.instance, Mapping):
            allowed = sub.get("properties", {})
            for name in error.instance:
                if name not in allowed:
                    pointer = "/content" + _json_pointer([*base, name])
                    found.setdefault(
                        pointer, f"{name!r} is not allowed; allowed: {sorted(allowed)}"
                    )
            continue
        pointer = "/content" + _json_pointer(base)
        found.setdefault(pointer, f"{error.message}; expected {_fragment(sub)}")
    return sorted(found.items())


def _check_schema(kind: ArtifactKind, content: Mapping[str, Any]) -> None:
    """Check 2's schema half: a JSON Schema, or a dataclass's fields.

    Every error is reported in one refusal, each path with what it expected, so the model
    can fix them all in its next call.
    """
    schema = kind.schema
    if isinstance(schema, Mapping):
        # A body's arguments are frozen (``tools.bodies``); the validator reads plain JSON.
        errors = _schema_errors(schema, content)
    elif dataclasses.is_dataclass(schema):
        fields = {f.name: f for f in dataclasses.fields(schema)}
        errors = [
            ("/content" + _json_pointer([n]), f"{kind.name} has no field {n!r}")
            for n in sorted(set(content) - set(fields))
        ]
        for name, f in sorted(fields.items()):
            needed = f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING
            if needed and name not in content:
                errors.append(("/content" + _json_pointer([name]), f"{kind.name} needs {name!r}"))
        errors.sort()
    else:
        raise SaveRefused("schema", "", f"{kind.name}: a schema is a JSON Schema or a dataclass")
    if not errors:
        return
    if len(errors) == 1:
        raise SaveRefused("schema", errors[0][0], errors[0][1])
    paths = tuple(p for p, _ in errors)
    listed = "; ".join(f"{p}: {m}" for p, m in errors)
    raise SaveRefused(
        "schema", "/content", f"{len(errors)} schema errors, fix them all: {listed}", paths=paths
    )
