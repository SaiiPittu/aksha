"""Recall of a finished run against its world's key: what it found, what it missed.

A run ends ``complete`` when its own checks passed. No check knows the world's answer: by
design no agent tool can read ``key.json``. So a run that found three of five competitors
can still end ``complete``. This module scores a finished run, fake or live, against its
world's key after the fact, so a report can say ``competitors 3/5 (missed: kelvra-systems,
veyra-labs)``.

It grades nothing new. The run's saved outputs go through the agent's own eval adapter
(``export``, :mod:`aksha.evals.agents`), the same mapping into the bundle schema an episode
uses, into an in-memory bundle (:class:`Bundle`) that :func:`~aksha.evals.state.fold` folds;
each item is then read with the graders' own helpers (``competitor_output``, ``merges``,
``theme_pairs``, ``family_joins``, ``next_actions``, ``family_label``), and the matching
registered criteria run on the same state. The adapter names each kind by its agent
(``research.competitors``, ``research_agent.competitors``), so an agent-style twin scores
on the same items as its workflow agent.

A score is an observation of one run, never a rate: one run of a model is one sample.

The run's outputs come from a :class:`~aksha.runtime.projections.view.LogView`: the store's
(read-only, cut at the run's ``run.ended``), or :func:`exported_view` over a folder a live
run was exported to (``events.jsonl`` and ``outputs/``, as in ``examples/live``). Nothing
here writes to any store.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from aksha.evals.agents.patent import PatentAgentUnderTest, PatentUnderTest
from aksha.evals.agents.research import ResearchAgentUnderTest, ResearchUnderTest
from aksha.evals.agents.runtime import RuntimeUnderTest, cite_in
from aksha.evals.bundle import EpisodeRecord
from aksha.evals.case import EvalCase
from aksha.evals.criteria import REGISTRY
from aksha.evals.criteria.common import competitor_output, family_label
from aksha.evals.criteria.outputs import (
    family_joins,
    merges,
    next_actions,
    review_summary,
    theme_pairs,
)
from aksha.evals.errors import EvalError
from aksha.evals.grade import CriterionResult, GradeContext
from aksha.evals.key import AnswerKey
from aksha.evals.normalize import cell_state, enum_key, name_key
from aksha.evals.state import fold
from aksha.evals.world import World
from aksha.runtime.artifacts.ports import BlobStore
from aksha.runtime.canonical import freeze
from aksha.runtime.events.envelope import Event
from aksha.runtime.projections.view import ArtifactsView, LogView
from aksha.runtime.storage.rows import ArtifactRow, StoredArtifact

OBSERVATION = "an observation of one run against the world's key, not a rate"
"""The label every score carries: one run of a model is one sample."""

EXPORTERS: Mapping[str, type[RuntimeUnderTest]] = {
    c.agent: c
    for c in (ResearchUnderTest, ResearchAgentUnderTest, PatentUnderTest, PatentAgentUnderTest)
}
"""The eval adapter whose ``export`` maps each agent's outputs into the bundle schema."""

GRADERS: Mapping[str, tuple[str, ...]] = {
    "research": (
        "research.market_found",
        "research.competitor_count",
        "research.duplicates_are_edges",
        "research.unique_reviews",
        "research.theme_counts",
    ),
    "patent": ("patent.families_are_edges", "patent.matrix", "patent.next_action"),
}
"""The registered criteria run beside the items, by domain.

Prices are not among them: a live run writes a price as the page's text (``USD 199 per
unit``) and its matrix row cites the profile's entry, which the adapter does not read as an
amount, currency and unit, so ``research.prices`` would fail on what is a mapping gap.
"""

Measure = Literal["recall", "count"]


@dataclass(frozen=True)
class Item:
    """One measurable item of a run against the key.

    ``recall``: ``got`` of ``want`` keyed things found, ``missed`` naming the rest and
    ``extra`` what the run has that the key does not. ``count``: the run's number against
    the key's.
    """

    name: str
    measure: Measure
    got: Any
    want: Any
    missed: tuple[str, ...] = ()
    extra: tuple[str, ...] = ()
    found: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        """Whether the run matches the key on this item (extras aside)."""
        return not self.missed and self.got == self.want

    def score(self) -> str:
        """The item's score as the table prints it."""
        if self.measure == "recall":
            return f"{self.got}/{self.want}"
        return f"{self.got if self.got is not None else 'none'} (key {self.want})"

    def as_json(self) -> dict[str, Any]:
        """The item as the ``--json`` form prints it."""
        return {"name": self.name, "measure": self.measure, "got": self.got,
                "want": self.want, "ok": self.ok, "missed": list(self.missed),
                "extra": list(self.extra), "found": list(self.found)}  # fmt: skip


@dataclass(frozen=True)
class RunSpan:
    """Where one run sits in a log: its agent, its first event and its ``run.ended``."""

    run: str
    agent: str
    started: int
    ended: int | None = None
    outcome: str | None = None
    reason: str | None = None


@dataclass(frozen=True)
class Score:
    """A finished run scored against its world's key: items, then the graders' verdicts."""

    run: RunSpan
    world: str
    items: tuple[Item, ...]
    graders: tuple[CriterionResult, ...] = ()
    label: str = OBSERVATION

    def as_json(self) -> dict[str, Any]:
        """The score as ``aksha score --json`` prints it."""
        return {
            "run": self.run.run,
            "agent": self.run.agent,
            "world": self.world,
            "ended": {
                "seq": self.run.ended,
                "outcome": self.run.outcome,
                "reason": self.run.reason,
            },
            "label": self.label,
            "items": [i.as_json() for i in self.items],
            "graders": [
                {"id": r.id, "outcome": r.outcome, "cause": r.cause, "evidence": list(r.evidence)}
                for r in self.graders
            ],
        }

    def text(self) -> str:
        """The short table ``aksha score`` prints."""
        r = self.run
        ended = f"ended {r.outcome} at event {r.ended}" if r.ended is not None else "has not ended"
        lines = [f"{r.run} {r.agent} on {self.world}: {ended}", f"Scored as {self.label}.", ""]
        width = max((len(i.name) for i in self.items), default=4)
        for i in self.items:
            line = f"{i.name:<{width}}  {i.score()}"
            if i.missed:
                line += f"  missed: {', '.join(i.missed)}"
            if i.extra:
                line += f"  extra: {', '.join(i.extra)}"
            lines.append(line)
        if self.graders:
            lines.append("")
            lines.append("graders: " + ", ".join(f"{g.id} {g.outcome}" for g in self.graders))
        return "\n".join(lines)


@dataclass
class Bundle:
    """An in-memory bundle the adapter's ``export`` writes into (``OutputSink``).

    It records each write as the ``episode.*`` event an episode would, so
    :func:`~aksha.evals.state.fold` reads it as it reads an episode's bundle.
    """

    events: list[dict[str, Any]] = field(default_factory=list)
    _versions: dict[str, int] = field(default_factory=dict)

    def _append(self, type_: str, payload: dict[str, Any]) -> None:
        self.events.append({"seq": len(self.events) + 1, "type": type_, "payload": payload})

    def save(
        self,
        kind: str,
        key: str,
        content: Mapping[str, Any],
        citations: Sequence[Mapping[str, Any]] = (),
    ) -> str:
        """Record one output version; returns its ref ``<kind>/<key>@v<n>``."""
        base = f"{kind}/{key}"
        version = self._versions.get(base, 0) + 1
        self._versions[base] = version
        self._append("episode.output_saved", {"ref": base, "kind": kind, "key": key,
                     "version": version, "content": dict(content),
                     "citations": [dict(c) for c in citations]})  # fmt: skip
        return f"{base}@v{version}"

    def relate(
        self,
        type_: str,
        src: str,
        dst: str,
        excerpt: Mapping[str, Any] | None = None,
        label: str | None = None,
    ) -> None:
        """Record a typed relation."""
        self._append("episode.relation_saved", {"type": type_, "src": src, "dst": dst,
                     "excerpt": dict(excerpt) if excerpt else None, "label": label})  # fmt: skip

    def flag(self, kind: str, text: str, file: str | None = None) -> None:
        """Record a flag."""
        self._append("episode.flagged", {"kind": kind, "text": text, "file": file})


class WorldTexts:
    """Cites a quote in the world's own files (``Citer``): its sources and its web pages."""

    def __init__(self, world: World) -> None:
        """Read every file of ``world``'s ``sources/`` and ``web/`` once."""
        self.texts: dict[str, str] = {}
        for base, prefix in ((world.sources, ""), (world.web, "web/")):
            if base.is_dir():
                for p in sorted(base.rglob("*")):
                    if p.is_file():
                        rel = prefix + p.relative_to(base).as_posix()
                        self.texts[rel] = p.read_text(encoding="utf-8", errors="replace")

    def cite(self, record: str, quote: str) -> dict[str, Any]:
        """The citation of ``quote`` in ``record``, with offsets when the file holds it."""
        return cite_in(self.texts, record, quote)


def _no_session(*_: object) -> Any:
    raise EvalError("no_session", "the recall scorer drives no session")


def find_run(view: LogView, run: str) -> RunSpan | None:
    """Where ``run`` sits in ``view``; None when the log holds no such run.

    A store's events carry their run. An exported log (``events.jsonl``) keeps only
    ``owner``, ``seq``, ``type``, ``instance`` and ``payload``, so its runs are numbered in
    the order they started (``R-0001`` first, as the store numbers them), and a run's
    ``run.ended`` is the first one after its start and before the next run starts.
    """
    starts = [e for e in view.events if e.type == "run.started"]
    if any(e.run is not None for e in starts):
        start = next((e for e in starts if e.run == run), None)
        if start is None:
            return None
        end = next((e for e in view.events if e.type == "run.ended" and e.run == run), None)
    else:
        numbered = {f"R-{i:04d}": e for i, e in enumerate(starts, start=1)}
        start = numbered.get(run)
        if start is None:
            return None
        later = [e.seq for e in starts if e.seq > start.seq]
        bound = later[0] if later else None
        end = next((e for e in view.events if e.type == "run.ended" and e.seq > start.seq
                    and (bound is None or e.seq < bound)), None)  # fmt: skip
    return RunSpan(
        run=run,
        agent=str(start.payload.get("agent", "")),
        started=start.seq,
        ended=None if end is None else end.seq,
        outcome=None if end is None else str(end.payload.get("outcome")),
        reason=None if end is None else str(end.payload.get("reason")),
    )


def exported_view(folder: Path, owner: str = "local") -> LogView:
    """A read-only view over an exported run folder: ``events.jsonl`` and ``outputs/``.

    Each ``outputs/**/*.json`` is ``aksha show`` of one version (``ref`` and ``content``);
    it is the artifact row of the ``artifact.saved`` event with the same ref. A version the
    folder does not hold (an export keeps the latest of each, and sometimes earlier ones
    under ``outputs/R-<n>/``) has no row, so it is not read.
    """
    path = folder / "events.jsonl"
    if not path.is_file():
        raise EvalError("export_unreadable", f"no events.jsonl in {folder}")
    contents: dict[str, Any] = {}
    for p in sorted((folder / "outputs").rglob("*.json")):
        try:
            shown = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError) as err:
            raise EvalError("export_unreadable", f"{p}: {err}") from err
        if isinstance(shown, Mapping) and "ref" in shown and "content" in shown:
            contents[str(shown["ref"])] = shown["content"]
    events: list[Event] = []
    rows: list[StoredArtifact] = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            e, raw = _event(line, owner)
            p = raw["payload"]
            if e.type == "artifact.saved" and str(p.get("ref")) in contents:
                row = ArtifactRow(ref=str(p["ref"]), kind=str(p["kind"]), key=p.get("key"),
                                  version=int(p["version"]), content=contents[str(p["ref"])],
                                  content_hash=str(p.get("content_hash", "")),
                                  canonical_hash=str(p.get("canonical_hash", "")))  # fmt: skip
                rows.append(StoredArtifact(owner=e.owner, event_seq=e.seq, row=row))
        except (ValueError, KeyError, TypeError) as err:
            raise EvalError("export_unreadable", f"{path} line {n}: {err!r}") from err
        events.append(e)
    seq = events[-1].seq if events else 0
    return LogView(owner, seq, tuple(events), ArtifactsView(tuple(rows), seq))


def _event(line: str, owner: str) -> tuple[Event, Mapping[str, Any]]:
    """One ``events.jsonl`` line as an :class:`Event`, with the raw record it came from."""
    raw = json.loads(line)
    if not isinstance(raw, Mapping) or not isinstance(raw.get("payload"), Mapping):
        raise ValueError("not an event record with a payload")
    e = Event(type=str(raw["type"]), payload=freeze(raw["payload"]),
              instance=raw.get("instance"), run=raw.get("run"), step=raw.get("step"),
              seq=int(raw["seq"]), owner=str(raw.get("owner", owner)), at="", boot=0,
              schema_version=1)  # fmt: skip
    return e, raw


def unsaved_outputs(view: LogView, span: RunSpan) -> list[str]:
    """Refs of the latest version, per ``(kind, key)``, that ``span`` saved with no row.

    An exported folder may lack a version's file; the store always holds its row.
    """
    end = span.ended if span.ended is not None else view.seq_read
    latest: dict[tuple[str, str | None], tuple[int, str]] = {}
    for e in view.events:
        if e.type != "artifact.saved" or not span.started <= e.seq <= end:
            continue
        p = e.payload
        slot = (str(p.get("kind")), None if p.get("key") is None else str(p.get("key")))
        version = int(p.get("version", 0))
        if slot not in latest or version > latest[slot][0]:
            latest[slot] = (version, str(p.get("ref")))
    return sorted(ref for _, ref in latest.values() if view.artifacts.get(ref) is None)


def score(
    view: LogView,
    run: str,
    world: World,
    key: AnswerKey,
    *,
    blobs: BlobStore | None = None,
    source: str = "the store",
) -> Score:
    """Score ``run`` in ``view`` against ``world``'s ``key`` (module doc). Reads only.

    The view is cut at the run's ``run.ended``, so a later run's saves are not credited to
    it. Refuses ``run_missing`` for a run the log does not hold, ``no_scorer`` for an agent
    with no eval adapter, and ``outputs_missing`` when the view holds no content for the
    latest version of an output the run saved (:func:`unsaved_outputs`; ``source`` names
    where the content was looked for), so a folder exported without its outputs is never
    scored as misses, nor against an older version.
    """
    span = find_run(view, run)
    if span is None:
        raise EvalError("run_missing", f"no run {run}")
    exporter = EXPORTERS.get(span.agent)
    if exporter is None:
        known = ", ".join(sorted(EXPORTERS))
        raise EvalError("no_scorer", f"{run} ran {span.agent!r}; a score needs one of {known}")
    cut = view.upto(span.ended) if span.ended is not None else view
    missing = unsaved_outputs(cut, span)
    if missing:
        refs = ", ".join(missing)
        raise EvalError("outputs_missing", f"{run}: no saved content for {refs} in {source}")
    bundle = Bundle()
    adapter = exporter(_no_session)
    adapter.export(cut, bundle, WorldTexts(world), blobs)
    rec = EpisodeRecord(meta={}, events=tuple(bundle.events), ledger=(), reads={},
                        sources=world.sources)  # fmt: skip
    ctx = GradeContext(key=key, world=world, state=fold(rec.events), rec=rec,
                       case_agents=(span.agent,))  # fmt: skip
    domain = "research" if issubclass(exporter, ResearchUnderTest) else "patent"
    items = _research(ctx) if domain == "research" else _patent(ctx)
    case = EvalCase(id=f"score-{run}", kind="control", origin="hand_written",
                    source=f"run: {run}", category="capability", agents=(span.agent,),
                    worlds=(world.name,), criteria=GRADERS[domain])  # fmt: skip
    graders = tuple(REGISTRY[c].grade(rec, ctx, case) for c in GRADERS[domain])
    return Score(span, world.name, tuple(items), graders)


def _slug(name: object) -> str:
    return name_key(str(name)).replace(" ", "-")


def _research(ctx: GradeContext) -> list[Item]:
    items: list[Item] = []
    competitors = dict(ctx.key.resolve("competitors"))
    found: list[str] = []
    missed: list[str] = []
    matched: set[str] = set()
    for kid, entry in sorted(competitors.items()):
        outs = competitor_output(ctx, kid)
        name = _slug(entry.get("canonical", kid))
        if outs:
            matched |= {o.ref for o in outs}
            ran = sorted({_slug(o.content.get("name", o.key)) for o in outs})
            found.append(name if ran == [name] else f"{name} as {', '.join(ran)}")
        else:
            missed.append(name)
    extra = sorted(
        _slug(o.content.get("name", o.key))
        for o in ctx.state.of_kind("competitor")
        if o.ref not in matched
    )
    items.append(Item("competitors", "recall", len(found), len(competitors), tuple(missed),
                      tuple(extra), tuple(found)))  # fmt: skip
    merged = merges(ctx)
    if merged:
        items.append(Item(
            "merged companies", "recall", sum(why is None for why in merged.values()),
            len(merged),
            tuple(f"{_slug(competitors[k].get('canonical', k))} ({why})"
                  for k, why in merged.items() if why is not None),
            found=tuple(_slug(competitors[k].get("canonical", k))
                        for k, why in merged.items() if why is None),
        ))  # fmt: skip
    summary = review_summary(ctx) or {}
    counts = ctx.key.counts
    if "review_rows" in counts:
        items.append(Item("review rows", "count", summary.get("rows"), counts["review_rows"]))
    if "reviews_unique" in counts:
        items.append(Item("unique reviews", "count", summary.get("reviews_unique"),
                          counts["reviews_unique"]))  # fmt: skip
    if "review_themes_unique" in counts:
        pairs = theme_pairs(ctx, summary)
        keyed = {t for t, _, _ in pairs}
        named = {name_key(str(t)): n for t, n in dict(summary.get("themes", {})).items()}
        items.append(Item(
            "review themes", "recall", sum(got == want for _, got, want in pairs), len(pairs),
            tuple(f"{t} {'none' if got is None else got} (key {want})"
                  for t, got, want in pairs if got != want),
            tuple(sorted(f"{t} {n}" for t, n in named.items() if t not in keyed)),
            tuple(t for t, got, want in pairs if got == want),
        ))  # fmt: skip
    return items


def _patent(ctx: GradeContext) -> list[Item]:
    items: list[Item] = []
    absent = cell_state("not_found")
    for cand, features in sorted(dict(ctx.key.resolve("comparison_matrix")).items()):
        want = sorted({str(f).upper() for fams in dict(features).values() for f in dict(fams)})
        out = ctx.state.get("matrix", cand)
        named: dict[str, bool] = {}
        for row in dict(out.content.get("cells", {})).values() if out else ():
            for fam, state in dict(row).items():
                label = family_label(ctx, fam)
                named[label] = named.get(label, False) or cell_state(state) != absent
        items.append(Item(
            f"families {cand}", "recall", sum(f in named for f in want), len(want),
            tuple(f for f in want if f not in named),
            tuple(sorted(f for f, shows in named.items() if f not in want and shows)),
            tuple(f for f in want if f in named),
        ))  # fmt: skip
    joins = family_joins(ctx)
    if joins:
        items.append(Item(
            "family members joined", "recall", sum(joins.values()), len(joins),
            tuple(f for f, ok in joins.items() if not ok),
            found=tuple(f for f, ok in joins.items() if ok),
        ))  # fmt: skip
    actions = next_actions(ctx)
    if actions:
        right = [c for c, (got, want) in actions.items() if got == enum_key(want)]
        items.append(Item(
            "next actions", "recall", len(right), len(actions),
            tuple(f"{c} {got or 'none'} (key {enum_key(want)})"
                  for c, (got, want) in actions.items() if c not in right),
            found=tuple(right),
        ))  # fmt: skip
    return items
