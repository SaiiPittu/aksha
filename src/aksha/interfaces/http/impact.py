"""The change-impact reads: the artifact graph, one change's impact, the corrections (ADR-P05 I1).

:func:`impact_router` is an ``APIRouter`` of reads only: every endpoint takes the read
tenant (``tenant_dep``: the principal's own, or a member's for an Admin or the Owner with
``?as_user=``, audited), opens a read-only store handle, loads that owner's view (up to
``?as_of_seq=`` when given) and closes it. Nothing here writes; the corrections'
commands stay on ``POST /commands`` (``ProposeCorrection``, ``DecideCorrection``). The
projections live in the runtime (``invalidation.graph``, ``invalidation.impact``,
``corrections.view``); this module only shapes them for the wire. Paths are under
``/api/v1``:

=======  ==========================================  =========================================
Method   Path                                        What
=======  ==========================================  =========================================
GET      ``/graph?session=S|run=R``                  the versions, records and edges of the
                                                     work (``&versions=all`` for every one)
GET      ``/impact?since_seq=N|correction=K``        one change: stale with why, kept with
                                                     why, the rebuild plan and the counts
GET      ``/corrections``                            every correction, newest first
GET      ``/corrections/{id}``                       one, with what it reopened and replaced
=======  ==========================================  =========================================

Every read takes ``?as_of_seq=N``: the log up to that seq (a later seq reads the latest).
``?since_seq=`` opens a correction's change from its applied fact or its ``impact_seq``,
else the first input change at or after it (``corrections.view.change_at``). Every
refusal, a bad query parameter included, is ``{"error": {"code", "message", "details"}}``.
Another owner's session, run, change or correction reads as unknown, 404 (ADR-P19 D9).
The shapes are the contract in the change-impact design note; the web app codes against
them.
"""

from __future__ import annotations

from collections.abc import Callable, Coroutine, Iterator, Mapping
from contextlib import contextmanager
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from aksha.runtime.artifacts.ports import BlobStore
from aksha.runtime.canonical import thaw
from aksha.runtime.corrections.types import Correction
from aksha.runtime.corrections.view import (
    applied_change,
    change_at,
    corrections,
    old_value,
    outcome,
)
from aksha.runtime.invalidation.graph import Edge, Graph, Node, artifact_graph
from aksha.runtime.invalidation.impact import Impact, Why, impact
from aksha.runtime.invalidation.view import invalidation_view, runs_for
from aksha.runtime.projections.view import LogView, load_view
from aksha.runtime.session.views import run_sessions
from aksha.runtime.storage.ports import EventStore

API = "/api/v1"
AsOf = Annotated[int | None, Query(ge=0)]
"""``?as_of_seq=N``: read the log up to that seq."""
CITES_PREFIX = "cites "
"""The text ``ProposeCorrection`` gives the evidence item each ``cites`` entry becomes."""


def error(status: int, code: str, message: str, details: Any = None) -> JSONResponse:
    """The one error shape: ``{"error": {"code", "message", "details"}}``."""
    body = {"error": {"code": code, "message": message, "details": details}}
    return JSONResponse(body, status_code=status)


def invalid(e: RequestValidationError) -> JSONResponse:
    """FastAPI's refusal of a bad parameter, as 422 ``validation`` in the one error shape.

    ``details`` lists each bad parameter (the last part of FastAPI's location) and why.
    """
    details = [{"parameter": str(x["loc"][-1]) if x.get("loc") else None,
                "in": str(x["loc"][0]) if x.get("loc") else None, "problem": str(x["msg"])}
               for x in e.errors()]  # fmt: skip
    message = "; ".join(f"{d['parameter']}: {d['problem']}" for d in details)
    return error(422, "validation", message or "invalid request", details)


class ShapedErrors(APIRoute):
    """A route whose request validation fails in the one error shape, not FastAPI's.

    An exception handler can only be set on the app; this keeps the mapping to this
    router's routes. (``reads.py`` still answers a bad query parameter with FastAPI's
    ``{"detail": ...}`` body.)
    """

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        """The handler, with a ``RequestValidationError`` answered as :func:`invalid`."""
        handler = super().get_route_handler()

        async def shaped(request: Request) -> Response:
            try:
                return await handler(request)
            except RequestValidationError as e:
                return invalid(e)

        return shaped


# --- shaping: pure functions from runtime values to the wire --------------------------


def node_to_json(n: Node) -> dict[str, Any]:
    """One graph node: an artifact version, a record at a version, or a recorded query."""
    if n.type == "artifact":
        return {"id": n.id, "type": "artifact", "kind": n.kind, "key": n.key,
                "version": n.version, "label": n.label, "run": n.run,
                "freshness": n.freshness, "latest": n.latest,
                "pending_revision": n.pending_revision}  # fmt: skip
    out: dict[str, Any] = {"id": n.id, "type": n.type, "label": n.label, "version": n.version,
                           "changed": n.changed, "freshness": None, "latest": n.latest}  # fmt: skip
    if n.type == "record":
        out |= {"record": n.record, "doc_key": n.doc_key}
    else:
        out["query"] = n.record
    return out


def edge_to_json(e: Edge) -> dict[str, Any]:
    """One edge, from the thing read to its reader, with its detail."""
    return {"from": e.source, "to": e.target, "type": e.type,
            "detail": {"span": e.span, "pointer": e.pointer, "strength": e.strength}}  # fmt: skip


def graph_to_json(g: Graph) -> dict[str, Any]:
    """``GET /graph``."""
    return {"as_of_seq": g.as_of_seq, "nodes": [node_to_json(n) for n in g.nodes],
            "edges": [edge_to_json(e) for e in g.edges]}  # fmt: skip


def why_to_json(w: Why) -> dict[str, Any]:
    """One reason a version went stale."""
    return {"via": w.via, "reason": w.reason, "record": w.record, "query": w.query,
            "span": w.span, "quote_before": w.quote_before, "quote_after": w.quote_after,
            "through": w.through, "now": w.now}  # fmt: skip


def impact_to_json(i: Impact) -> dict[str, Any]:
    """``GET /impact``."""
    c = i.change
    records = [{"id": r.id, "kind": r.kind, "from": r.from_version, "to": r.to_version,
                "doc_key": r.doc_key, "gone": r.gone,
                "spans": None if r.spans is None else dict(r.spans)}
               for r in i.records]  # fmt: skip
    counts = i.counts
    return {
        "as_of_seq": i.as_of_seq,
        "change": {"kind": c.kind, "seq": c.seq, "end_seq": c.end, "id": c.correction,
                   "at": c.at, "records": records,
                   "queries": {"rerun": i.queries_rerun, "changed": list(i.queries_changed)}},
        "stale": [{"ref": s.ref, "freshness": s.freshness,
                   "why": [why_to_json(w) for w in s.why], "rebuilt_as": s.rebuilt_as,
                   "status": s.status} for s in i.stale],
        "kept": [{"ref": k.ref, "why": k.why, "detail": k.detail} for k in i.kept],
        "plan": [{"run": p.run, "agent": p.agent, "for_runs": list(p.for_runs),
                  "reworks": list(p.reworks), "state": p.state} for p in i.plan],
        "counts": {"rebuilt": counts.rebuilt, "kept": counts.kept,
                   "if_keyed_on_every_read": counts.if_keyed_on_every_read,
                   "reviews_open": counts.reviews_open,
                   "approvals_waiting": counts.approvals_waiting, "stale": counts.stale,
                   "invalidated": counts.invalidated, "downstream": counts.downstream},
    }  # fmt: skip


def correction_to_json(
    c: Correction, at: Mapping[int, str], old: Any, impact_seq: int | None
) -> dict[str, Any]:
    """One correction in ``GET /corrections``: ``at`` maps a seq to its time."""
    t = c.target
    ident = f"{t.id}@{t.version}" if t.kind == "artifact" and t.version else t.id
    stated = [e.text for e in c.evidence if not (e.ref and e.text == f"{CITES_PREFIX}{e.ref}")]
    cites = [e.ref for e in c.evidence if e.ref]
    return {
        "id": c.correction,
        "state": c.state,
        "target": {"kind": t.kind, "id": ident, "pointer": t.path, "source": t.source},
        "route": c.route,
        "old_value": old,
        "new_value": thaw(c.value),
        "evidence": stated,
        "cite": cites[0] if cites else None,
        "cites": cites,
        "reason": c.reason or None,
        "proposed_by": c.by,
        "owner_role": c.approver,
        "decided_by": c.decided_by,
        "note": c.note or None,
        "proposed_at": at.get(c.proposed_seq),
        "decided_at": None if c.decided_seq is None else at.get(c.decided_seq),
        "impact_seq": impact_seq,
    }


def detail_to_json(found: Correction, base: dict[str, Any]) -> dict[str, Any]:
    """``GET /corrections/{id}``: the list item, what it reopened and what replaced each."""
    return {
        **base,
        "reopened": [a.ref for a in found.affected],
        "replacements": [{"old": a.ref, "new": a.replacement, "state": a.state,
                          "lineage": list(a.lineage)} for a in found.affected],
    }  # fmt: skip


# --- the router -----------------------------------------------------------------------


def impact_router(
    open_reader: Callable[[], EventStore],
    open_blobs: Callable[[], BlobStore],
    tenant_dep: Callable[..., str],
) -> APIRouter:
    """The change-impact reads (module doc) over a read-only store and the blob store."""
    router = APIRouter(prefix=API, route_class=ShapedErrors)

    @contextmanager
    def reading(owner: str, as_of_seq: int | None) -> Iterator[LogView]:
        store = open_reader()
        try:
            last = store.last_seq(owner)
            upto = last if as_of_seq is None else min(as_of_seq, last)
            yield load_view(store, owner, upto_seq=upto)
        finally:
            store.close()

    @router.get("/graph", response_model=None)
    def graph(
        owner: str = Depends(tenant_dep),
        session: str | None = None,
        run: str | None = None,
        versions: Literal["latest", "all"] = "latest",
        as_of_seq: AsOf = None,
    ) -> dict[str, Any] | JSONResponse:
        if (session is None) == (run is None):
            return error(422, "validation", "name one of session and run")
        blobs = open_blobs()
        with reading(owner, as_of_seq) as view:
            if session is not None:
                runs = [r for r, s in run_sessions(view).items() if session in s]
                if not runs:
                    return error(404, "not_found", f"no session {session}")
            else:
                if run not in runs_for(view):
                    return error(404, "not_found", f"no run {run}")
                runs = [str(run)]
            iv = invalidation_view(view, blobs=blobs)
            found = artifact_graph(view, iv, runs, all_versions_in_scope=versions == "all",
                                   blobs=blobs)  # fmt: skip
        return graph_to_json(found)

    @router.get("/impact", response_model=None)
    def change_impact(
        owner: str = Depends(tenant_dep),
        since_seq: Annotated[int | None, Query(ge=0)] = None,
        correction: str | None = None,
        as_of_seq: AsOf = None,
    ) -> dict[str, Any] | JSONResponse:
        if (since_seq is None) == (correction is None):
            return error(422, "validation", "name one of since_seq and correction")
        blobs = open_blobs()
        with reading(owner, as_of_seq) as view:
            if correction is not None:
                if correction not in corrections(view):
                    return error(404, "not_found", f"no correction {correction}")
                change = applied_change(view, correction)
                if change is None:
                    return error(409, "not_applied", f"{correction} is not applied")
            else:
                change = change_at(view, int(since_seq or 0))
                if change is None:
                    return error(404, "not_found", f"no change at or after {since_seq}")
            found = impact(view, change, blobs=blobs)
        return impact_to_json(found)

    def one(view: LogView, c: Correction, blobs: BlobStore, at: Mapping[int, str]) -> Any:
        change = applied_change(view, c.correction) if c.state == "applied" else None
        return correction_to_json(c, at, old_value(view, c, blobs),
                                  None if change is None else change.seq)  # fmt: skip

    @router.get("/corrections")
    def list_corrections(
        owner: str = Depends(tenant_dep), as_of_seq: AsOf = None
    ) -> dict[str, Any]:
        blobs = open_blobs()
        with reading(owner, as_of_seq) as view:
            at = {e.seq: e.at for e in view.events}
            found = sorted(corrections(view).values(), key=lambda c: c.proposed_seq,
                           reverse=True)  # fmt: skip
            return {"corrections": [one(view, c, blobs, at) for c in found]}

    @router.get("/corrections/{correction}", response_model=None)
    def correction_detail(
        correction: str, owner: str = Depends(tenant_dep), as_of_seq: AsOf = None
    ) -> dict[str, Any] | JSONResponse:
        blobs = open_blobs()
        with reading(owner, as_of_seq) as view:
            found = outcome(view, correction)
            if found is None:
                return error(404, "not_found", f"no correction {correction}")
            at = {e.seq: e.at for e in view.events}
            return detail_to_json(found, one(view, found, blobs, at))

    return router
