"""The research agent in agent style, ``research_agent``, beside the workflow one (ADR-P32).

1. From the command line, on the stillroom world offline: the run asks the scope question,
   and after the answer ends ``complete`` under the agent controller with the stop gate's
   fact passing; every artifact it cites in a save was read first through ``read_artifact``.
2. Its saved outputs are the workflow Research agent's for the same request and answers,
   save for span IDs and the namespace: the same scope, competitors, profiles, needs,
   matrix, findings and tests.
3. The Research eval set passes under it, case for case as under the workflow agent.
4. Its definition imports the workflow agent's package, which the loader hashes in, and
   the shipped workflow Research definition is loaded unchanged beside it.
5. A request that names no agent is not routed to it, and a world's offline-model hints
   for the workflow agent reach it too.
"""

from __future__ import annotations

import io
import re
import shutil
from pathlib import Path
from typing import Any

import pytest

from aksha import data
from aksha.adapters.clock.fake import FakeClock
from aksha.adapters.storage.sqlite import open_store
from aksha.app import DEFAULT_AGENTS, DEFAULT_EXTENSIONS, eval_agents, eval_judge
from aksha.evals.case import load_suite
from aksha.evals.runner import run_suite
from aksha.interfaces import wire
from aksha.interfaces.cli.main import main
from aksha.runtime.canonical import thaw
from aksha.runtime.definitions.hashing import file_hashes
from aksha.runtime.definitions.loader import load_agents
from tests.support.evals import FIXTURES, OPEN, SUITES
from tests.support.events import START
from tests.support.session import env

OWNER = "o1"
WORLD = data.world_path("stillroom") / "sources"
REQUEST = (
    "Who sells camera-free occupancy sensing, and at what price? Compare power (PoE, "
    "Ethernet, mains, USB-C, battery powered, battery thermal, AA), battery life (battery "
    "life, years of battery, months at) and privacy (privacy, camera, faces, identities, "
    "image). What do customers say about: battery (batter*, not battery powered); stillness "
    "(sit*, sat, seated, still, do not move, barely move); setup (cabl*, electrician, "
    "socket*, wiring, install*, setup); privacy (privacy, works council, image)?"
)
"""The request of ``examples/research-conversation.md``: the workflow agent's own example."""
KINDS = ("scope", "competitors", "needs", "matrix", "findings", "tests")
SPAN = re.compile(r"EX-\d+")


def aksha(tmp: Path, *argv: str) -> tuple[int, str]:
    out = io.StringIO()
    settings = {"AKSHA_AGENTS": str(DEFAULT_AGENTS), "AKSHA_EXTENSIONS": str(DEFAULT_EXTENSIONS),
                "AKSHA_SEARCH": "world:stillroom"}  # fmt: skip
    code = main(["--user", OWNER, *argv], out=out, env=env(tmp, **settings))
    return code, out.getvalue()


def _converse(tmp: Path, agent: str) -> Path:
    """Run ``agent`` on the request, answer its scope question, and expect it complete."""
    shutil.copytree(WORLD, tmp / "inputs")
    code, out = aksha(tmp, "run", REQUEST, "--agent", agent, "--input", str(tmp / "inputs"))
    assert code == wire.EXIT_WAITING_INPUT, out
    assert "--answer segment=TEXT" in out and "--answer geography=TEXT" in out, out
    asked = re.search(r"aksha answer (I-\d+)", out)
    assert asked is not None, out
    code, out = aksha(tmp, "answer", asked.group(1), "--answer", "segment=offices",
                      "--answer", "geography=EU")  # fmt: skip
    assert code == wire.EXIT_OK, out
    assert f"R-0001 {agent} ended complete" in out, out
    return tmp


@pytest.fixture(scope="module")
def agent_run(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return _converse(tmp_path_factory.mktemp("research_agent"), "research_agent")


@pytest.fixture(scope="module")
def workflow_run(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return _converse(tmp_path_factory.mktemp("research"), "research")


def _events(tmp: Path) -> list[Any]:
    store = open_store(tmp / "var" / "aksha.sqlite", FakeClock(START), writer=False)
    try:
        return list(store.read(OWNER))
    finally:
        store.close()


def _outputs(tmp: Path, agent: str) -> dict[str, str]:
    """Every current output as ``aksha show`` prints it, span IDs and namespace normalised."""
    code, listing = aksha(tmp, "show")
    assert code == wire.EXIT_OK, listing
    refs = [line.strip() for line in listing.splitlines() if line.startswith(f"{agent}.")]
    out: dict[str, str] = {}
    for ref in refs:
        code, text = aksha(tmp, "show", ref.rsplit("@", 1)[0])
        assert code == wire.EXIT_OK, text
        slot = ref.rsplit("@", 1)[0].removeprefix(f"{agent}.")
        out[slot] = SPAN.sub("EX", text).replace(f"{agent}.", "research.")
    return out


def test_the_conversation_ends_complete_under_the_agent_controller(agent_run: Path) -> None:
    events = _events(agent_run)
    (started,) = [thaw(e.payload) for e in events if e.type == "run.started"]
    assert started["agent"] == "research_agent"
    steps = {str(e.step).split("/")[1] for e in events if e.type == "step.completed" and e.step}
    assert steps == {"main"}, "one actor takes every turn"
    gate = [thaw(e.payload) for e in events if e.type == "completion_check.evaluated"]
    assert gate and gate[-1]["check"] == "stop_gate" and gate[-1]["ok"] is True
    (ended,) = [thaw(e.payload) for e in events if e.type == "run.ended"]
    assert ended["outcome"] == "complete"
    saved = {str(thaw(e.payload)["kind"]) for e in events if e.type == "artifact.saved"}
    assert saved == {f"research_agent.{k}" for k in (*KINDS, "profile")}


def test_every_artifact_cite_rests_on_a_read_artifact_read_before_it(agent_run: Path) -> None:
    """``main`` declares no reads: an artifact it cites, it read through ``read_artifact``."""
    events = _events(agent_run)
    read: set[str] = set()
    cited = 0
    for e in events:
        payload = thaw(e.payload)
        if e.type == "read.recorded" and payload["input"]["kind"] == "artifact":
            read.add(f"{payload['input']['id']}@{payload['input']['version']}")
        elif e.type == "citation.bound" and payload["form"] == "artifact":
            cited += 1
            assert payload["target"] in read, payload
    assert cited > 0, "the report cites the profiles and the competitors it read"


def test_its_outputs_are_the_workflow_agents_for_the_same_conversation(
    agent_run: Path, workflow_run: Path
) -> None:
    mine, theirs = _outputs(agent_run, "research_agent"), _outputs(workflow_run, "research")
    assert set(mine) == set(theirs)
    assert {s for s in mine if s.startswith("profile/")}, "one profile per company"
    for slot in sorted(mine):
        assert mine[slot] == theirs[slot], slot


def test_the_research_eval_set_passes_under_the_agent_style_definition(tmp_path: Path) -> None:
    suite = load_suite(SUITES / "research")
    run = run_suite(suite, fixtures_root=FIXTURES, agents=eval_agents(), open_store=OPEN,
                    out=tmp_path / "eval", judge=eval_judge(), selftests=False,
                    agent_override="research_agent",
                    conditions={"runtime_commit": "test", "dirty": True})  # fmt: skip
    verdicts = {f"{c}/{w}": v.outcome for (c, w, _), v in run.verdicts.items()}
    expected = {f"{c.id}/{w}" for c in suite.cases for w in c.worlds}
    assert set(verdicts) == expected
    assert set(verdicts.values()) == {"pass"}, verdicts


def test_the_definition_hashes_the_workflow_folder_it_builds_on() -> None:
    research, research_agent = load_agents(
        [DEFAULT_AGENTS / "research", DEFAULT_AGENTS / "research_agent"], [DEFAULT_EXTENSIONS]
    )
    assert research.agent.controller == "workflow" and research.shared == ()
    assert research_agent.agent.controller == "agent"
    (shared,) = research_agent.shared
    assert shared.name == "research"
    assert shared.file_hashes == file_hashes(DEFAULT_AGENTS / "research")
    names = [(k.name, k.schema, k.cites) for k in research.agent.artifacts]
    assert [(k.name, k.schema, k.cites) for k in research_agent.agent.artifacts] == names


def test_a_request_that_names_no_agent_is_never_routed_to_it() -> None:
    """Until the switch the router serves the workflow agent: no research word in its purpose."""
    from aksha.agents.research_agent.agent import AGENT
    from aksha.runtime.router.fake import words

    assert not words(REQUEST) & words(AGENT.purpose)


def test_a_world_tells_it_the_searches_it_tells_the_agent_it_builds_on() -> None:
    """The world names only ``research``; the sibling's offline model gets the same queries."""
    from aksha.app import agent_hints

    research, research_agent = load_agents(
        [DEFAULT_AGENTS / "research", DEFAULT_AGENTS / "research_agent"], [DEFAULT_EXTENSIONS]
    )
    queries = {"queries": ["occupancy sensor"]}
    hints = {"research": queries}
    assert agent_hints(research_agent, "research_agent", hints) == queries
    assert agent_hints(research, "research", hints) == queries
    own = {"queries": ["its own"]}
    assert agent_hints(research_agent, "research_agent", {**hints, "research_agent": own}) == own
    assert agent_hints(research, "research", {"research_agent": own}) == {}
