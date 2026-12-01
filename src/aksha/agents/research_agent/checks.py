"""The research agent's one check of its own in agent style (ADR-P32 stage 13, T8).

Every other milestone check is the workflow agent's (``research.checks``), unchanged. The
competitors check is not, for one reason. An empty comparison passes only when every
record the actor read is left out for an allowed reason (``research.checks``,
``_empty_comparison``). Under the workflow controller the actor is the ``discover`` Task,
which reads only what it judges as a seller. Under the agent controller the actor is
``main``, which also reads the notes it scopes from and the review exports it counts, so
an honest empty market would be refused for not excluding a review export as a seller.

So here "a record read" means a record a reading step classified as a kind that sells
(``reading.SELLER_KINDS``): the shared input and web tools record, beside each record they
read with ``extract``, a read of the extraction schema the decided kind names
(``definitions/<agent>/<alias>``). A record read in a step that recorded a seller kind's
schema is a selling page; any other record read is not one the competitors must account
for. The actor and its reads come from the view's ``instance`` and the log, read
explicitly: a view without an ``instance`` raises instead of passing vacuously.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from aksha.agents.research import checks as shared
from aksha.agents.research.reading import KINDS, SELLER_KINDS
from aksha.runtime.api import CheckResult

SELLER_SCHEMAS = frozenset(k.extract for k in KINDS if k.name in SELLER_KINDS and k.extract)
"""The extraction aliases of the kinds that sell (``page_facts``, ``price_table``)."""
DEFINITIONS = "definitions/"


def _schema(read: Mapping[str, Any]) -> str | None:
    """The alias a definition read names (``definitions/<agent>/<alias>``), else None."""
    rid = str(read.get("id", ""))
    if read.get("kind") != "record" or not rid.startswith(DEFINITIONS):
        return None
    return rid.rsplit("/", 1)[-1]


def selling_records(view: Any) -> frozenset[str]:
    """The records the actor read in a step that classified them as a kind that sells."""
    ref = view.instance
    by_step: dict[str, list[Mapping[str, Any]]] = {}
    for e in view.log.events:
        if e.type != "read.recorded" or e.run != ref.run or e.instance != ref.instance:
            continue
        read = e.payload.get("input")
        if isinstance(read, Mapping) and e.step is not None:
            by_step.setdefault(str(e.step), []).append(read)
    out: set[str] = set()
    for reads in by_step.values():
        if any(_schema(r) in SELLER_SCHEMAS for r in reads):
            out.update(
                str(r.get("id", "")).partition("#")[0]
                for r in reads
                if r.get("kind") == "record" and _schema(r) is None
            )
    return frozenset(out)


@dataclass(frozen=True)
class _Log:
    events: Sequence[Any]


class SellingReads:
    """``view`` with every record read that was not a selling page left out of its log.

    Only ``read.recorded`` facts of other records are dropped; queries, spans, relations
    and everything else stay, so the shared check reads the same log otherwise.
    """

    def __init__(self, view: Any) -> None:
        """Wrap ``view``; its ``instance`` is read here, never defaulted."""
        self._view = view
        self.instance = view.instance
        keep = selling_records(view)
        self.log = _Log(tuple(e for e in view.log.events if _kept(e, keep)))

    def __getattr__(self, name: str) -> Any:
        """Everything else the view answers (``latest``, ``key``), unchanged."""
        return getattr(self._view, name)


def _kept(event: Any, selling: frozenset[str]) -> bool:
    if event.type != "read.recorded":
        return True
    read = event.payload.get("input")
    if not isinstance(read, Mapping) or read.get("kind") != "record":
        return True
    rid = str(read.get("id", "")).partition("#")[0]
    return rid.startswith(DEFINITIONS) or rid in selling


def discover_done(view: Any) -> CheckResult:
    """Each page belongs to one company; an empty market accounts for every selling page read.

    The workflow agent's check (``research.checks.discover_done``) over the log with the
    records that are not selling pages left out (module doc).
    """
    return shared.discover_done(SellingReads(view))
