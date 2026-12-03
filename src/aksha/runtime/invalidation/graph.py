"""The artifact graph of a session or a run (ADR-P05 amendment I1): versions, inputs, edges.

What a person sees when asked "what was built from what". A projection over the log, never
stored (P-2):

1. **Scope.** The runs given (a session's runs, or one run) and every rebuild run whose
   ``for_runs`` reach them (S1), followed through rebuilds of rebuilds.
2. **Versions.** Each version a run in scope saved that is the latest of its line (an
   unaccepted revision is never a node: its slot's node names it as ``pending_revision``).
   With ``all_versions`` every accepted version in scope is a node. Then, until nothing is
   added: each node's artifact reads (a version out of scope that a node read is reached
   from the work, so it is a node too), the version before each node of its slot (the
   source of its ``revision_of`` edge), and the version a ``supersedes`` relation names.
3. **Inputs.** Each source record a node read, at the version it read (numbered,
   :mod:`record_versions`), except the agents' definition records and the clock; and each
   recorded query a node read whose hits a later re-run changed, the path a change took.
4. **Edges**, always from the thing read to its reader: ``cite`` (the reader cites a span
   over the record, or the version, with ``detail.span`` and its ``pointer``),
   ``primary_input`` (the reader's declared primary input), ``read`` (any other read),
   ``revision_of`` (a slot's earlier version to the next one) and ``supersedes``. One
   edge per pair, the strongest kind. A record or query edge says ``strength``: ``weak``
   when the reader keys on citations (M2), names its evidence and this read is not part
   of it, else ``strong``.
5. **Freshness** of an artifact node: ``pending_revision`` while a diff review of it is
   open, ``rebuilding`` while it is stale and an open rebuild run of its writer's agent
   meets its line, else the view's state.

Pure: a function of the log, and of the blob store for offloaded content.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Literal

from aksha.runtime.artifacts.ports import BlobStore
from aksha.runtime.artifacts.types import ArtifactRef, ArtifactVersion, InputRef
from aksha.runtime.artifacts.versions import all_versions
from aksha.runtime.grounding.spans import span_index
from aksha.runtime.invalidation.keying import DEFINITIONS_COLLECTION, Keyed
from aksha.runtime.invalidation.record_versions import RecordVersions, base_record
from aksha.runtime.invalidation.view import InvalidationView, runs_for
from aksha.runtime.projections.view import LogView

NodeType = Literal["record", "query", "artifact"]
EdgeType = Literal["cite", "primary_input", "read", "revision_of", "supersedes"]
RANK: Mapping[str, int] = {"cite": 3, "primary_input": 2, "read": 1}
"""Which kind an edge keeps when one reader reads one thing several ways."""


@dataclass(frozen=True)
class Node:
    """One node: an artifact version, a source record at a version, or a recorded query."""

    id: str
    type: NodeType
    label: str
    version: int
    freshness: str | None = None
    kind: str | None = None
    key: str | None = None
    run: str | None = None
    latest: bool = True
    pending_revision: str | None = None
    record: str | None = None
    doc_key: str | None = None
    changed: bool = False


@dataclass(frozen=True)
class Edge:
    """One edge, from the thing read to its reader (module doc, item 4)."""

    source: str
    target: str
    type: EdgeType
    span: str | None = None
    pointer: str | None = None
    strength: Literal["strong", "weak"] | None = None


@dataclass(frozen=True)
class Graph:
    """A session's or a run's artifact graph as of ``as_of_seq``."""

    nodes: tuple[Node, ...]
    edges: tuple[Edge, ...]
    as_of_seq: int


def scope_runs(view: LogView, runs: Iterable[str]) -> frozenset[str]:
    """``runs`` and every rebuild run that rebuilds for one of them, transitively (item 1)."""
    lines = runs_for(view)
    scope = set(runs)
    grew = True
    while grew:
        grew = False
        for run, line in lines.items():
            if run not in scope and line & scope:
                scope.add(run)
                grew = True
    return frozenset(scope)


def label_of(ref: ArtifactRef) -> str:
    """A version's label: its kind's local name in words, then its key."""
    name = ref.kind.rsplit(".", 1)[-1].replace("_", " ")
    name = name[:1].upper() + name[1:]
    return name if ref.key is None else f"{name} · {ref.key}"


def artifact_graph(
    view: LogView,
    iv: InvalidationView,
    runs: Iterable[str],
    *,
    all_versions_in_scope: bool = False,
    blobs: BlobStore | None = None,
) -> Graph:
    """The graph of the work of ``runs`` (module doc); ``iv`` is ``view``'s invalidation view."""
    return _Build(view, iv, scope_runs(view, runs), blobs).run(all_versions_in_scope)


class _Build:
    def __init__(
        self, view: LogView, iv: InvalidationView, scope: frozenset[str], blobs: BlobStore | None
    ) -> None:
        self.view = view
        self.iv = iv
        self.scope = scope
        self.versions = {str(v.ref): v for v in all_versions(view, blobs=blobs)}
        self.slots: dict[tuple[str, str | None], list[ArtifactVersion]] = {}
        for v in sorted(self.versions.values(), key=lambda v: v.ref.version):
            if str(v.ref) not in iv.unaccepted:
                self.slots.setdefault(v.ref.slot(), []).append(v)
        self.numbers = RecordVersions.of(view)
        self.keyed = Keyed.of(view, span_index(view))
        self.spans = self.keyed.spans
        self.lines = runs_for(view)
        self.cites: dict[str, list[tuple[str, str | None, str | None]]] = {}
        self.supersedes: dict[str, str] = {}
        self.moved_queries: dict[str, list[str]] = {}
        ended: set[str] = set()
        open_rebuilds: dict[str, str] = {}
        for e in view.events:
            p = e.payload
            if e.type == "citation.bound":
                self.cites.setdefault(str(p["carrier"]), []).append(
                    (str(p.get("form")), _text(p.get("target")), _text(p.get("pointer")))
                )
            elif e.type == "relation.saved" and p.get("kind") == "supersedes":
                old = InputRef.from_json(p["dst"])
                if old.kind == "artifact":
                    self.supersedes[str(p["carrier"])] = str(ArtifactRef.from_input(old))
            elif e.type == "query.reexecuted" and p.get("changed"):
                held = self.moved_queries.setdefault(str(p["query"]), [str(p["previous"])])
                held.append(str(p["hash"]))
            elif e.type == "run.started" and e.run and p.get("cause") == "rebuild":
                open_rebuilds[e.run] = str(p.get("agent", ""))
            elif e.type == "run.ended" and e.run:
                ended.add(e.run)
        self.rebuilding = {r: a for r, a in open_rebuilds.items() if r not in ended}
        self.nodes: dict[str, Node] = {}
        self.edges: dict[tuple[str, str], Edge] = {}

    def run(self, every: bool) -> Graph:
        start = [
            v for v in self.versions.values()
            if v.run in self.scope and str(v.ref) not in self.iv.unaccepted
            and (every or self._latest(v))
        ]  # fmt: skip
        queue = sorted(start, key=lambda v: v.event_seq)
        seen: set[str] = set()
        while queue:
            v = queue.pop(0)
            ref = str(v.ref)
            if ref in seen:
                continue
            seen.add(ref)
            self.nodes[ref] = self._artifact_node(v)
            for more in self._link(v):
                if str(more.ref) not in seen:
                    queue.append(more)
        nodes = sorted(self.nodes.values(), key=lambda n: (n.type != "record", n.type, n.id))
        edges = sorted(self.edges.values(), key=lambda e: (e.source, e.target))
        return Graph(tuple(nodes), tuple(edges), self.view.seq_read)

    def _latest(self, v: ArtifactVersion) -> bool:
        state = self.iv.versions.get(str(v.ref))
        return state is None or state.is_latest

    # --- nodes ---

    def _artifact_node(self, v: ArtifactVersion) -> Node:
        ref = str(v.ref)
        state = self.iv.versions.get(ref)
        freshness = "current" if state is None else str(state.freshness)
        pending = None if state is None or state.open_revision is None else state.open_revision
        if pending is not None:
            freshness = "pending_revision"
        elif state is not None and state.stale and self._rebuilding(v, state.line):
            freshness = "rebuilding"
        return Node(
            id=ref, type="artifact", label=label_of(v.ref), version=v.ref.version,
            freshness=freshness, kind=v.ref.kind, key=v.ref.key, run=v.run,
            latest=state is None or state.is_latest,
            pending_revision=None if pending is None else str(pending),
        )  # fmt: skip

    def _rebuilding(self, v: ArtifactVersion, line: tuple[str, ...]) -> bool:
        mine = frozenset(line)
        return any(
            agent == v.writer.agent and bool(self.lines.get(run, frozenset()) & mine)
            for run, agent in self.rebuilding.items()
        )

    def _record_node(self, read: InputRef, saved_seq: int) -> str | None:
        base = base_record(read.id)
        if base.split("/", 1)[0] == DEFINITIONS_COLLECTION:
            return None
        step = self.numbers.of_read(read, saved_seq)
        ident = f"{base}@v{step.number}"
        if ident not in self.nodes:
            label = base.split("/", 1)[1] if base.startswith("input/") else base
            self.nodes[ident] = Node(
                id=ident, type="record", label=label, version=step.number, record=base,
                doc_key=step.doc_key, changed=step.number > 1,
                latest=step.number == self.numbers.latest(base).number,
            )  # fmt: skip
        return ident

    def _query_node(self, read: InputRef) -> str | None:
        hashes = self.moved_queries.get(read.id)
        if hashes is None or read.version not in hashes:
            return None
        number = hashes.index(read.version) + 1
        ident = f"query:{read.id}@v{number}"
        if ident not in self.nodes:
            self.nodes[ident] = Node(
                id=ident, type="query", label=read.id, version=number, record=read.id,
                changed=number > 1, latest=number == len(hashes),
            )  # fmt: skip
        return ident

    # --- edges ---

    def _link(self, v: ArtifactVersion) -> Iterable[ArtifactVersion]:
        """Add ``v``'s edges; return the artifact versions they reach (module doc, item 2)."""
        ref = str(v.ref)
        cited = self.cites.get(ref, [])
        out: list[ArtifactVersion] = []
        kind: EdgeType
        for read in v.reads:
            is_primary = any(read.same_source(p) and read.version == p.version
                             for p in v.primary_inputs)  # fmt: skip
            if read.kind == "artifact":
                target = str(ArtifactRef.from_input(read))
                found = self.versions.get(target)
                if found is None:
                    continue
                cite = next((c for c in cited if c[0] != "span" and c[1] == target), None)
                kind = "cite" if cite else "primary_input" if is_primary else "read"
                self._edge(Edge(target, ref, kind, pointer=None if cite is None else cite[2]))
                out.append(found)
            elif read.kind == "record":
                source = self._record_node(read, v.event_seq)
                if source is None:
                    continue
                base = base_record(read.id)
                span = next((c for c in cited if c[0] == "span" and c[1] is not None
                             and self._span_on(c[1], base)), None)  # fmt: skip
                kind = "cite" if span else "primary_input" if is_primary else "read"
                self._edge(Edge(source, ref, kind, span=None if span is None else span[1],
                                pointer=None if span is None else span[2],
                                strength=self._strength(v, read)))  # fmt: skip
            elif read.kind == "query":
                source = self._query_node(read)
                if source is not None:
                    kind = "primary_input" if is_primary else "read"
                    self._edge(Edge(source, ref, kind, strength=self._strength(v, read)))
        before = self._previous(v)
        if before is not None:
            old = str(before.ref)
            kind = "supersedes" if self.supersedes.get(ref) == old else "revision_of"
            self._edge(Edge(old, ref, kind))
            out.append(before)
        replaced = self.supersedes.get(ref)
        if replaced is not None and (found := self.versions.get(replaced)) is not None:
            self._edge(Edge(replaced, ref, "supersedes"))
            out.append(found)
        return out

    def _previous(self, v: ArtifactVersion) -> ArtifactVersion | None:
        """The slot's accepted version just before ``v``."""
        earlier = [o for o in self.slots.get(v.ref.slot(), ()) if o.ref.version < v.ref.version]
        return earlier[-1] if earlier else None

    def _span_on(self, span_id: str, record: str) -> bool:
        span = self.spans.get(span_id)
        return span is not None and span.record_id == record

    def _strength(self, v: ArtifactVersion, read: InputRef) -> Literal["strong", "weak"]:
        if not self.keyed.keyed_on_citations(v):
            return "strong"
        grounds = self.keyed.grounds(v)
        if not grounds.named:
            return "strong"
        if read.kind == "query":
            return "strong" if read.id in grounds.queries else "weak"
        base = base_record(read.id)
        if base in grounds.records or any(self._span_on(s, base) for s in grounds.spans):
            return "strong"
        return "weak"

    def _edge(self, edge: Edge) -> None:
        key = (edge.source, edge.target)
        held = self.edges.get(key)
        if held is None or RANK.get(edge.type, 0) > RANK.get(held.type, 0):
            self.edges[key] = edge


def _text(value: object) -> str | None:
    return None if value is None else str(value)
