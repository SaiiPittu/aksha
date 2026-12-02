"""``aksha score``: a finished run scored against its world's answer key, after the fact.

A run ends ``complete`` when its own checks passed; no check knows the key, which no agent
tool can read. The score maps the run's saved outputs through the agent's own eval adapter
and reads each item with the eval graders (:mod:`aksha.evals.recall`).

1. A fake-model Research run over stillroom, from the command line, scores 5 of 5
   competitors, the merge and the review counts; scoring it writes nothing to the store.
2. The same run with one competitor planted out of its saved competitors scores 4 of 5 and
   names the miss, and the eval grader on the same state fails too.
3. The exported live runs in ``examples/live`` score as their READMEs compared them by hand,
   the agent-style twins on the same items as their workflow agents.
"""

from __future__ import annotations

import hashlib
import io
import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from aksha import data
from aksha.adapters.clock.fake import FakeClock
from aksha.adapters.storage.sqlite import open_store
from aksha.app import DEFAULT_AGENTS, DEFAULT_EXTENSIONS
from aksha.evals.errors import EvalError
from aksha.evals.key import load_key
from aksha.evals.recall import Score, exported_view, find_run, score
from aksha.evals.world import load_world
from aksha.interfaces import wire
from aksha.interfaces.cli.main import main
from aksha.runtime.projections.view import ArtifactsView, LogView, load_view
from aksha.runtime.storage.rows import ArtifactRow, StoredArtifact
from tests.support.events import START
from tests.support.session import env

OWNER = "o1"
REPO = Path(__file__).resolve().parents[2]
LIVE = REPO / "examples" / "live"
WORLD = data.world_path("stillroom")
REQUEST = (
    "Who sells camera-free occupancy sensing, and at what price? Compare power (PoE, "
    "Ethernet, mains, USB-C, battery powered, battery thermal, AA), battery life (battery "
    "life, years of battery, months at) and privacy (privacy, camera, faces, identities, "
    "image). What do customers say about: battery (batter*, not battery powered); stillness "
    "(sit*, sat, seated, still, do not move, barely move); setup (cabl*, electrician, "
    "socket*, wiring, install*, setup); privacy (privacy, works council, image)?"
)
"""The request of ``examples/research-conversation.md``: the workflow agent's own example."""


def aksha(tmp: Path, *argv: str) -> tuple[int, str]:
    out = io.StringIO()
    settings = {"AKSHA_AGENTS": str(DEFAULT_AGENTS), "AKSHA_EXTENSIONS": str(DEFAULT_EXTENSIONS),
                "AKSHA_SEARCH": "world:stillroom"}  # fmt: skip
    code = main(["--user", OWNER, *argv], out=out, env=env(tmp, **settings))
    return code, out.getvalue()


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A fake-model Research run over stillroom, its scope question answered, complete."""
    tmp = tmp_path_factory.mktemp("research")
    shutil.copytree(WORLD / "sources", tmp / "inputs")
    code, out = aksha(tmp, "run", REQUEST, "--agent", "research", "--input", str(tmp / "inputs"))
    assert code == wire.EXIT_WAITING_INPUT, out
    code, out = aksha(tmp, "answer", "I-0001", "--answer", "segment=offices",
                      "--answer", "geography=EU")  # fmt: skip
    assert code == wire.EXIT_OK and "R-0001 research ended complete" in out, out
    return tmp


def _items(found: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {i["name"]: i for i in found["items"]}


def _key() -> tuple[Any, Any]:
    world = load_world("stillroom", data.root())
    return world, load_key(world)


def test_a_full_fake_run_scores_five_of_five_competitors(run: Path) -> None:
    code, out = aksha(run, "score", "R-0001", "--world", "stillroom", "--json")
    assert code == wire.EXIT_OK, out
    found = json.loads(out)
    assert found["agent"] == "research" and found["ended"]["outcome"] == "complete"
    assert "not a rate" in found["label"]
    items = _items(found)
    assert (items["competitors"]["got"], items["competitors"]["want"]) == (5, 5)
    assert items["competitors"]["missed"] == [] and items["competitors"]["extra"] == []
    assert (items["merged companies"]["got"], items["merged companies"]["want"]) == (1, 1)
    assert (items["unique reviews"]["got"], items["unique reviews"]["want"]) == (40, 40)
    graders = {g["id"]: g["outcome"] for g in found["graders"]}
    assert graders["research.competitor_count"] == "pass"
    code, text = aksha(run, "score", "R-0001", "--world", "stillroom")
    assert code == wire.EXIT_OK and "competitors" in text and "5/5" in text, text
    assert "an observation of one run" in text


def test_scoring_writes_nothing_to_the_store(run: Path) -> None:
    files = sorted(p for p in (run / "var").rglob("*") if p.is_file())

    def snapshot() -> dict[str, str]:
        return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}

    before = snapshot()
    store = open_store(run / "var" / "aksha.sqlite", FakeClock(START), writer=False)
    try:
        head = store.head()
    finally:
        store.close()
    code, out = aksha(run, "score", "R-0001", "--world", "stillroom")
    assert code == wire.EXIT_OK, out
    assert snapshot() == before
    # A read handle may open SQLite's shared-memory index beside the file; nothing else.
    now = {p for p in (run / "var").rglob("*") if p.is_file()} - set(files)
    assert {p.name for p in now} <= {"aksha.sqlite-shm", "aksha.sqlite-wal"}
    store = open_store(run / "var" / "aksha.sqlite", FakeClock(START), writer=False)
    try:
        assert store.head() == head
    finally:
        store.close()


def _planted(view: LogView, drop: str) -> LogView:
    """``view`` with the company named ``drop`` taken out of the latest saved competitors."""
    rows = list(view.artifacts.rows)
    i = max(k for k, a in enumerate(rows) if a.row.kind == "research.competitors")
    old = rows[i].row
    content = dict(old.content)
    content["companies"] = [c for c in old.content["companies"] if c["canonical"]["value"] != drop]
    assert len(content["companies"]) == len(old.content["companies"]) - 1
    row = ArtifactRow(old.ref, old.kind, old.key, old.version, content, old.content_hash,
                      old.canonical_hash)  # fmt: skip
    rows[i] = StoredArtifact(rows[i].owner, rows[i].event_seq, row)
    return LogView(view.owner, view.seq_read, view.events,
                   ArtifactsView(tuple(rows), view.artifacts.seq_read))  # fmt: skip


def test_a_planted_missing_competitor_scores_four_of_five_and_names_it(run: Path) -> None:
    store = open_store(run / "var" / "aksha.sqlite", FakeClock(START), writer=False)
    try:
        view = load_view(store, OWNER)
    finally:
        store.close()
    world, key = _key()
    full = score(view, "R-0001", world, key)
    planted = score(_planted(view, "Kelvra Systems"), "R-0001", world, key)
    whole = {i.name: i for i in full.items}["competitors"]
    assert (whole.got, whole.want, whole.missed) == (5, 5, ())
    item = {i.name: i for i in planted.items}["competitors"]
    assert (item.got, item.want, item.missed) == (4, 5, ("kelvra-systems",))
    assert not item.ok
    line = next(x for x in planted.text().splitlines() if x.startswith("competitors"))
    assert line.split()[1:] == ["4/5", "missed:", "kelvra-systems"]
    graders = {g.id: g.outcome for g in planted.graders}
    assert graders["research.competitor_count"] == "fail"


def test_an_unknown_run_is_refused(run: Path) -> None:
    code, out = aksha(run, "score", "R-0042", "--world", "stillroom")
    assert code == wire.EXIT_REFUSED and "run_missing" in out, out


def _live(folder: str, run_id: str = "R-0001") -> Score:
    world, key = _key()
    return score(exported_view(LIVE / folder), run_id, world, key)


def _by_name(found: Score) -> dict[str, Any]:
    return {i.name: i for i in found.items}


def test_the_live_research_runs_score_five_of_five_as_their_readmes_say() -> None:
    workflow = _by_name(_live("research-2026-11-28"))
    agent = _by_name(_live("research-agent-2026-12-02"))
    assert list(workflow) == list(agent), "an agent-style twin scores on the same items"
    for items in (workflow, agent):
        assert (items["competitors"].got, items["competitors"].want) == (5, 5)
        assert (items["merged companies"].got, items["merged companies"].want) == (1, 1)
        assert (items["review rows"].got, items["unique reviews"].got) == (42, 40)
    # 2 Dec: battery 7 and privacy 3 of 40, the key's counts; its other two themes are the
    # run's own names (README, "Against the world's answer key").
    assert set(agent["review themes"].found) == {"battery", "privacy"}
    assert set(agent["review themes"].extra) == {"accuracy 10", "installation 9"}


def test_the_live_patent_runs_score_as_their_readmes_say() -> None:
    agent = _by_name(_live("patent-agent-2026-12-02"))
    assert agent["families C1"].missed == ("C",) and agent["families C3"].missed == ("B",)
    assert (agent["families C2"].got, agent["families C4"].got) == (1, 1)
    actions = agent["next actions"]
    assert (actions.got, actions.want) == (2, 4)
    assert [m.split()[0] for m in actions.missed] == ["C1", "C3"]
    workflow = _by_name(_live("patent-2026-11-28"))
    assert all(workflow[f"families C{n}"].ok for n in range(1, 5))
    assert workflow["family members joined"].missed == ("D",)


def test_an_exported_store_numbers_its_runs_in_the_order_they_started() -> None:
    view = exported_view(LIVE / "patent-2026-11-28")
    spans = [find_run(view, f"R-000{n}") for n in (1, 2, 3)]
    assert [(s.ended, s.outcome) for s in spans if s] == [
        (1080, "complete"),
        (1368, "stopped"),
        (1471, "blocked"),
    ]
    assert find_run(view, "R-0004") is None


def _copy_export(src: str, dst: Path) -> Path:
    """A scratch copy of an ``examples/live`` export: ``events.jsonl`` and ``outputs/``."""
    shutil.copy(LIVE / src / "events.jsonl", dst / "events.jsonl")
    shutil.copytree(LIVE / src / "outputs", dst / "outputs")
    return dst


def test_an_export_without_its_outputs_is_refused_not_scored_as_misses(tmp_path: Path) -> None:
    folder = _copy_export("research-2026-11-28", tmp_path)
    shutil.rmtree(folder / "outputs")
    world, key = _key()
    with pytest.raises(EvalError) as refused:
        score(exported_view(folder), "R-0001", world, key, source=f"{folder}/outputs")
    assert refused.value.code == "outputs_missing"
    assert "research.competitors@v1" in refused.value.message
    code, out = aksha(tmp_path, "score", "R-0001", "--world", "stillroom",
                      "--exported", str(folder))  # fmt: skip
    assert code == wire.EXIT_REFUSED and "outputs_missing" in out, out
    assert "0/5" not in out


def test_an_export_holding_only_an_older_version_is_refused_not_scored_stale(
    tmp_path: Path,
) -> None:
    folder = _copy_export("research-agent-2026-12-02", tmp_path)
    latest = folder / "outputs" / "research_agent.competitors.json"
    shown = json.loads(latest.read_text(encoding="utf-8"))
    assert shown["ref"] == "research_agent.competitors@v2"
    latest.unlink()
    shown["ref"] = "research_agent.competitors@v1"
    (folder / "outputs" / "research_agent.competitors@v1.json").write_text(
        json.dumps(shown), encoding="utf-8"
    )
    world, key = _key()
    with pytest.raises(EvalError) as refused:
        score(exported_view(folder), "R-0001", world, key)
    assert refused.value.code == "outputs_missing"
    assert "research_agent.competitors@v2" in refused.value.message
    assert "research_agent.competitors@v1" not in refused.value.message


def test_every_run_of_every_shipped_export_has_its_latest_outputs() -> None:
    world, key = _key()
    for folder in sorted(p for p in LIVE.iterdir() if (p / "events.jsonl").is_file()):
        view = exported_view(folder)
        n = 1
        while find_run(view, f"R-{n:04d}") is not None:
            score(view, f"R-{n:04d}", world, key)
            n += 1
        assert n > 1, folder


@pytest.mark.parametrize(
    "line", ["{not json", '{"seq": 1, "payload": {}}', '{"type": "run.started", "payload": {}}']
)
def test_a_malformed_events_line_is_refused_export_unreadable(tmp_path: Path, line: str) -> None:
    (tmp_path / "events.jsonl").write_text(line + "\n", encoding="utf-8")
    with pytest.raises(EvalError) as refused:
        exported_view(tmp_path)
    assert refused.value.code == "export_unreadable"


def test_a_malformed_output_file_is_refused_export_unreadable(tmp_path: Path) -> None:
    folder = _copy_export("research-2026-11-28", tmp_path)
    (folder / "outputs" / "research.competitors.json").write_text("{trunc", encoding="utf-8")
    with pytest.raises(EvalError) as refused:
        exported_view(folder)
    assert refused.value.code == "export_unreadable"
