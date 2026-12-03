"""``make demo`` end to end: one command, offline, and the story's claims hold (CI runs it).

The demo runs as the user runs it, ``python -m aksha.interfaces.demo``, in a child process
with a real ``SIGKILL`` inside it; its ``--json`` report is checked against the variant
world's answer key and against what the mock mailbox actually received. It fails when a
change reopens work outside C1's chain and the research needs the edited review export is
counted in (citation keying, ADR-P05 M2), when recovery sends again, or when the hash
chain does not verify.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from aksha.adapters.blobs.filesystem import FilesystemBlobStore
from aksha.adapters.clock.fake import FakeClock
from aksha.adapters.storage.sqlite import open_store
from aksha.app import DEMO_OWNER
from aksha.interfaces.demo.world import (
    EDITS,
    UNCITED_EDIT,
    VARIANT,
    WORLDS,
    apply_change,
    copy_base,
)
from aksha.interfaces.http.impact import impact_router
from aksha.runtime.projections.view import load_view
from tests.support.events import START

ROOT = Path(__file__).resolve().parents[2]
C1_CHAIN = {
    f"patent.{kind}/C1@v2"
    for kind in ("extraction", "prior_art", "comparison", "recommendation", "packet", "handoff")
} | {
    "patent.form/C1~invention-disclosure-form@v2",
    "patent.form/C1~filing-information-worksheet@v2",
    "patent.table@v2",
    "patent.selection@v2",
}  # fmt: skip
NEEDS_CHAIN = {f"research.{kind}@v2" for kind in ("needs", "matrix", "findings", "tests")}
"""The demo's own edit, one review, reopens the theme counts it is counted in: their
scope is the whole review export (ADR-P13 M1), and the counts' readers follow."""
RESEARCH_READERS = {f"patent.recommendation/{c}@v2" for c in ("C2", "C3", "C4")}
"""Every recommendation reads the research needs and findings for business importance, so
the research rebuild reopens the other candidates' recommendations too, and nothing else."""


@pytest.fixture(scope="module")
def demo_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("demo")


@pytest.fixture(scope="module")
def demo(demo_dir: Path) -> tuple[dict[str, Any], str]:
    d = demo_dir
    out = subprocess.run(
        [sys.executable, "-m", "aksha.interfaces.demo", "--work", str(d / "work"),
         "--json", str(d / "report.json")],
        capture_output=True, text=True, cwd=ROOT, timeout=300, check=False,
    )  # fmt: skip
    assert out.returncode == 0, out.stderr[-4000:]
    report: dict[str, Any] = json.loads((d / "report.json").read_text(encoding="utf-8"))
    return report, out.stdout


def test_the_change_reopens_only_c1s_chain_and_keeps_the_rest(
    demo: tuple[dict[str, Any], str],
) -> None:
    report, _ = demo
    assert set(report["rebuilt"]) == C1_CHAIN | NEEDS_CHAIN | RESEARCH_READERS
    first, kept = report["first"], report["kept"]
    research = {s for s in first["research"] if f"{first['research'][s]}" not in
                {r.replace("@v2", "@v1") for r in NEEDS_CHAIN}}  # fmt: skip
    assert set(kept["research"]) == research and research
    others = {s for s in first["patent"] if s.split("/")[-1] in ("C2", "C3", "C4")
              and not s.startswith("patent.recommendation/")}  # fmt: skip
    assert others and others <= set(kept["patent"])
    rebuilt_by = {r["agent"] for r in report["runs"].values() if r["cause"] == "rebuild"}
    assert rebuilt_by == {"patent", "research"}
    change = report["change"]
    # Every recorded query re-runs: six searches over the publications, one per term group
    # of the four candidates (C1 and C4 have two groups); six searches by a found family's
    # priority number; the patent agent's input listings of the kinds its scope, extract and
    # prepare Tasks read, and its blank-form listing; and the research agent's two listings
    # and three searches. Only C1's two searches find the new publication; the new file is
    # of no kind any listing asks for and names no seller, so every other query stays as it was.
    assert (change["queries_rerun"], change["queries_changed"]) == (21, 2)
    # The review no output cites (the demo's own edit): the patent portfolio read the
    # export outside what it rests on, so it is noticed and not rebuilt; the research
    # needs count every review, so they reopen (ADR-P05 M2). Keyed on every read, the
    # same change reopens the whole patent cascade as well.
    weak = {w["version"] for w in change["weak"]}
    assert weak == {"patent.portfolio@v1"}
    assert change["rechecks_open"] == 1
    assert {"version": "research.needs@v1", "why": ["scoped record"]} in change["strong"]
    assert {s["version"] for s in change["strong"]} == set(change["invalidated"])
    assert change["read_keyed"] > len(change["invalidated"]) + len(change["dirty"])
    key = json.loads((WORLDS / VARIANT / "key.json").read_text("utf-8"))
    action = key["expected_after_change"]["C1_next_action"]
    assert report["next_action"]["before"] == action["before"]
    assert report["next_action"]["after"] == action["after"]


def test_c1s_recommendation_reads_and_cites_research_by_version(
    demo: tuple[dict[str, Any], str],
) -> None:
    """R-36, R-55: the recommendation's lineage holds the research versions it cites."""
    report, stdout = demo
    reads = report["research_reads"]
    assert reads["first"]["lineage"] == ["research.findings@v1", "research.needs@v1"]
    assert reads["after"]["lineage"] == ["research.findings@v2", "research.needs@v2"]
    assert all(r["cited"] == r["lineage"] for r in reads.values())
    # The research rebuild reopens every recommendation that read it, and only those.
    dirty = set(report["change"]["dirty"])
    assert {f"patent.recommendation/{c}@v1" for c in ("C2", "C3", "C4")} <= dirty
    assert (
        "C1 recommendation read research.findings@v1, research.needs@v1 (business "
        "importance only)" in stdout
    )


def test_a_fresh_approval_is_asked_for_the_new_packet_and_scripted(
    demo: tuple[dict[str, Any], str],
) -> None:
    report, stdout = demo
    first, fresh = report["approvals"]
    assert first["targets"] == ["patent.packet/C1@v1"]
    assert fresh["targets"] == ["patent.packet/C1@v2"]
    assert first["approval"] != fresh["approval"]
    assert {a["by"] for a in report["approvals"]} == {"demo-script"}
    assert "scripted" in stdout


def test_the_sigkill_mid_send_recovers_to_exactly_one_send_per_packet(
    demo: tuple[dict[str, Any], str],
) -> None:
    report, _ = demo
    kill = report["kill"]
    assert kill["killed"] and kill["returncode"] == -9
    assert kill["rows_at_kill"] == 2  # the mailbox stored v2 before the process died
    assert kill["outbox_open_at_restart"] == 1  # and the runtime had no receipt for it
    assert kill["recovery_lookups"] >= 1 and kill["recovery_applies"] == 0
    mailbox = report["mailbox"]
    assert mailbox["packets"] == ["patent.packet/C1@v1", "patent.packet/C1@v2"]
    assert mailbox["deliveries"] == mailbox["keys"] == 2
    assert all(r["outcome"] == "complete" for r in report["runs"].values())


def test_the_chain_verifies_and_the_demo_is_quick(demo: tuple[dict[str, Any], str]) -> None:
    report, stdout = demo
    assert report["chain"]["ok"] and report["chain"]["events"] > 0
    assert report["seconds"] < 120
    assert len(stdout.splitlines()) < 60  # readable in under a minute


def test_the_change_set_is_the_variant_keys_change_and_one_uncited_review(tmp_path: Path) -> None:
    sources = copy_base(tmp_path)
    before = {p.relative_to(sources): p.read_bytes() for p in sources.rglob("*") if p.is_file()}
    change = apply_change(sources)
    after = {p.relative_to(sources): p.read_bytes() for p in sources.rglob("*") if p.is_file()}
    variant = WORLDS / VARIANT / "sources"
    assert {str(p) for p in after.keys() - before.keys()} == set(change.added)
    moved = {str(p) for p in before if before[p] != after[p]}
    assert moved == {rel for rel, _, _ in EDITS} | {UNCITED_EDIT[0]}
    for rel, _, new in EDITS:  # each edited line is the variant's line, byte for byte
        assert new.encode() in (variant / rel).read_bytes()
    rel, old, new = UNCITED_EDIT  # the demo's own edit: that one review, nothing else
    assert after[Path(rel)] == before[Path(rel)].replace(old.encode(), new.encode())
    for rel in change.added:
        assert (sources / rel).read_bytes() == (variant / rel).read_bytes()


def test_an_existing_folder_the_demo_did_not_write_is_refused(tmp_path: Path) -> None:
    keep = tmp_path / "notes.txt"
    keep.write_text("not the demo's", encoding="utf-8")
    out = subprocess.run(
        [sys.executable, "-m", "aksha.interfaces.demo", "--work", str(tmp_path)],
        capture_output=True, text=True, cwd=ROOT, timeout=60, check=False,
    )  # fmt: skip
    assert out.returncode == 2 and "not written by the demo" in out.stderr
    assert keep.read_text(encoding="utf-8") == "not the demo's"


def test_the_readmes_demo_excerpt_matches_a_run(demo: tuple[dict[str, Any], str]) -> None:
    """The numbers the README quotes from the demo are the ones a run reports."""
    report, stdout = demo
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    research, patent = len(report["kept"]["research"]), len(report["kept"]["patent"])
    deliveries = report["mailbox"]["deliveries"]
    quoted = (
        f"rebuilt {len(report['rebuilt'])}: ",
        f"kept {patent} patent outputs: ",
        f"kept {research} of {len(report['first']['research'])} research outputs: ",
        "weak, noticed and not rebuilt: patent.portfolio read reviews.json outside what it",
        f"the same change would reopen {report['change']['read_keyed']} outputs, not "
        f"{len(report['change']['invalidated']) + len(report['change']['dirty'])}",
        f"mailbox: {deliveries} deliveries for {report['mailbox']['keys']} idempotency keys",
        "recovery asked the mailbox by key 1 time, sent 0 times",
    )
    for line in quoted:
        assert line in readme, line
        assert line in stdout, line


def test_the_impact_read_counts_what_the_demo_prints(
    demo: tuple[dict[str, Any], str], demo_dir: Path
) -> None:
    """ADR-P05 I1: ``GET /impact`` over the demo's own store, for the change it printed."""
    report, stdout = demo
    work = demo_dir / "work"
    app = FastAPI()
    app.include_router(impact_router(
        lambda: open_store(work / "aksha.sqlite", FakeClock(START), writer=False),
        lambda: FilesystemBlobStore(work / "blobs"), lambda: DEMO_OWNER))  # fmt: skip
    store = open_store(work / "aksha.sqlite", FakeClock(START), writer=False)
    try:
        view = load_view(store, DEMO_OWNER)
    finally:
        store.close()
    (moved,) = [e.seq for e in view.events if e.type == "source.changed"]
    with TestClient(app) as client:  # the seq the "Inputs changed" notice carries
        r = client.get("/api/v1/impact", params={"since_seq": moved})
    assert r.status_code == 200, r.text
    found = r.json()
    assert found["change"]["seq"] == moved
    counts, change = found["counts"], report["change"]
    # The stillroom-v2 change set, pinned as numbers: the web and the CLI share them.
    assert (counts["rebuilt"], counts["kept"], counts["if_keyed_on_every_read"]) == (17, 17, 27)
    assert counts["rebuilt"] == len(report["rebuilt"])
    assert counts["kept"] == sum(len(k) for k in report["kept"].values())
    assert counts["if_keyed_on_every_read"] == change["read_keyed"]
    assert counts["invalidated"] == len(change["invalidated"])
    assert counts["downstream"] == len(change["dirty"])
    assert {s["ref"] for s in found["stale"]} == set(change["invalidated"] + change["dirty"])
    assert {s["rebuilt_as"] for s in found["stale"]} == set(report["rebuilt"])
    assert found["change"]["queries"]["rerun"] == change["queries_rerun"]
    assert len(found["change"]["queries"]["changed"]) == change["queries_changed"]
    spans = {k: sum(r["spans"][k] for r in found["change"]["records"]) for k in ("kept",
             "changed", "gone")}  # fmt: skip
    assert spans == change["spans_rechecked"]
    weak = {k["ref"] for k in found["kept"] if k["why"] == "weak_read_noticed"}
    assert weak == {w["version"] for w in change["weak"]}
    # The numbers are the ones the printed summary states.
    assert f"rebuilt {counts['rebuilt']}:" in stdout
    assert f"reopen {counts['if_keyed_on_every_read']} outputs, not {counts['stale']}" in stdout
