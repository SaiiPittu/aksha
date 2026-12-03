"""The definition names its controller and declares milestones (ADR-P32 stage 3, D15 to D19).

Four guarantees: a workflow definition's hash does not move because the controller field
exists (the controller is hashed only when it is not ``workflow``); an agent-controller
definition hashes differently from the same folder under the workflow controller, so a log
never resumes under another controller; the loader refuses an agent-controller definition
whose milestones do not check saved outputs; and the workflow's state table is the one
printed before, with the contract table derived from the same Tasks.
"""

from __future__ import annotations

import hashlib
import shutil
from dataclasses import replace
from pathlib import Path

import pytest

from aksha.runtime.api import (
    Agent,
    AnswerSave,
    ApprovalRule,
    CheckResult,
    DeclaredInterrupt,
    Milestone,
    Task,
    ToolDecl,
    ToolSpec,
    artifact_keys,
    source_keys,
)
from aksha.runtime.context.policy import policy_hash
from aksha.runtime.definitions.contract import LIFECYCLE_TABLE, contract_table, milestones_of
from aksha.runtime.definitions.errors import LoadError
from aksha.runtime.definitions.hashing import definition_hash, resume_refusal
from aksha.runtime.definitions.loader import LoadedDefinition, load_agents
from aksha.runtime.definitions.validate import validate_agent
from aksha.runtime.definitions.versions import API_VERSION
from aksha.runtime.tasks.tree import compile_tree, state_table
from tests.support.agents import FIXTURES, copy_plugins

ROOT = Path(__file__).resolve().parents[4]
SHIPPED = ROOT / "src" / "aksha" / "agents"
EXTENSIONS = ROOT / "src" / "aksha" / "extensions"

HASHES_AT_3_3 = {
    "research": "sha256:05170b431f2eeee131f799f46629ff2d4f1c67ab7fabb8b253285d91fb6d80cd",
    "patent": "sha256:1408586f1f0ad38f51f58dc339cf3477e63d9f3dd4390e1544071cc14fb57adc",
    "toy": "sha256:d207410520afb07cb05c47c5ca904f8b40bcf31f1b02e59508881b8f8a668c87",
}
"""Each definition's hash as main loaded it under API 3.3, before the controller field.

Recomputed here with the version string ``3.3``, the only input the API bump to 3.4 moves.
If an intended edit to one of these folders (or an extension it names) fails this test,
update the pin in the same change and say so; until the switch (ADR-P32 stage 16) the
shipped Research and Patent folders are not edited (T12, recommended default, pending
owner review). Patent's pin moved once, on 1 Dec 2026: its kinds declare ``list_keys`` for
the review card's cap (ADR-P05 B3), the one intended edit to the shipped folder.
Research's pin moved once, on 1 Dec 2026: its ``matrix`` kind names its view spec
(``view="views/matrix.json"``, ADR-P33), one line of ``agent.py``; the spec file itself is
under ``views/``, outside the hash. It moved again on 3 Dec 2026: the ``needs`` kind's
``sample`` names its fields and refuses any other (``status`` any string, ``checked`` a list
of any items), the content refuses any top-level field but ``sample`` and ``needs``,
``needs_done`` names ``sample.checked`` in its message and ``prompts/voice.md`` says it; the
tools hash is unchanged. Both moved again on 3 Dec 2026 with no change to a declaration:
their offline fake models (``fakes.py``, a file under the definition folder and so in its
hash) ask the person in plain words; the tools hash is unchanged."""

STATE_TABLES = {
    "research": "c132b3800ca2c2e2f600d96d79c7819ba6de04ace50f96c4eea592c9d812d358",
    "patent": "911e953d70115a98d366981554fc4ad9692ac043cf3c415ff7eb3a884d9aaf42",
    "toy": "db67bd7911fef3da1b7baa15c0949883fb8d39df9b9a0567d658e30d376f60e3",
}
"""SHA-256 of each definition's state table as main printed it, before stage 3."""


def _shipped(name: str) -> LoadedDefinition:
    (loaded,) = load_agents([SHIPPED / name], [EXTENSIONS])
    return loaded


def _toy(tmp: Path) -> LoadedDefinition:
    plugins = copy_plugins(tmp)
    (loaded,) = load_agents([plugins.toy], [plugins.extensions])
    return loaded


def _toy_agent(tmp: Path) -> LoadedDefinition:
    folder = tmp / "agents" / "toy_agent"
    shutil.copytree(FIXTURES / "agents" / "toy_agent", folder,
                    ignore=shutil.ignore_patterns("__pycache__"))  # fmt: skip
    (loaded,) = load_agents([folder], [])
    return loaded


def _rehash(loaded: LoadedDefinition, api_version: str, controller: str | None) -> str:
    agent = loaded.agent
    return definition_hash(loaded.folder, loaded.extensions, api_version,
                           tools_hash=loaded.registry.canonical_hash(),
                           context_hash=policy_hash(agent.context_policy),
                           invalidation=agent.invalidation,
                           invalidation_keys=agent.invalidation_keys,
                           controller=controller)  # fmt: skip


def _loaded(name: str, tmp: Path) -> LoadedDefinition:
    return _toy(tmp) if name == "toy" else _shipped(name)


# --- the hash ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["research", "patent", "toy"])
def test_the_shipped_definitions_hash_as_before_the_controller_field(
    name: str, tmp_path: Path
) -> None:
    """Every input main hashed is unchanged; only the API version string moved, 3.3 to 3.4."""
    loaded = _loaded(name, tmp_path)
    assert loaded.agent.controller == "workflow"
    assert _rehash(loaded, "3.3", loaded.agent.controller) == HASHES_AT_3_3[name]
    assert loaded.definition_hash == _rehash(loaded, API_VERSION, None)


def test_the_controller_enters_the_hash_only_when_it_is_not_workflow(tmp_path: Path) -> None:
    loaded = _toy(tmp_path)
    unset = _rehash(loaded, API_VERSION, None)
    assert _rehash(loaded, API_VERSION, "workflow") == unset
    assert _rehash(loaded, API_VERSION, "agent") != unset


def test_an_agent_definition_never_resumes_under_the_workflow_controller(tmp_path: Path) -> None:
    """The same folder hashed as a workflow is another definition: resume is refused."""
    loaded = _toy_agent(tmp_path)
    assert loaded.agent.controller == "agent"
    assert loaded.definition_hash == _rehash(loaded, API_VERSION, "agent")
    as_workflow = _rehash(loaded, API_VERSION, "workflow")
    assert loaded.definition_hash != as_workflow
    assert resume_refusal(as_workflow, loaded.definition_hash) == "definition_changed"


# --- the tables -------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["research", "patent", "toy"])
def test_the_state_table_is_the_one_main_printed(name: str, tmp_path: Path) -> None:
    agent = _loaded(name, tmp_path).agent
    table = state_table(compile_tree(agent.name, agent.tasks))
    assert hashlib.sha256(table.encode()).hexdigest() == STATE_TABLES[name]


@pytest.mark.parametrize("name", ["research", "patent", "toy"])
def test_a_workflow_contract_is_derived_from_its_tasks(name: str, tmp_path: Path) -> None:
    """One milestone per Task with a check, in walk order, finalizers carried over."""
    loaded = _loaded(name, tmp_path)
    agent = loaded.agent
    tree = compile_tree(agent.name, agent.tasks)
    checked = [n for n in tree.walk() if n.task.done is not None]
    milestones = milestones_of(agent)
    assert [m.name for m in milestones] == [n.path for n in checked]
    assert [m.check for m in milestones] == [n.task.done for n in checked]
    assert [m.finalizer for m in milestones] == [n.task.finalizer for n in checked]
    assert [m.asks for m in milestones] == [n.task.interrupt for n in checked]
    rows = contract_table(loaded).splitlines()[2:]
    assert len(rows) == len(checked)
    assert all(r.endswith("| scheduler |") for r in rows)
    if name == "patent":
        assert any("approval on `send_packet`" in r for r in rows)


def test_the_toys_derived_milestones_inherit_the_key_and_read_needs_as_after(
    tmp_path: Path,
) -> None:
    by_name = {m.name: m for m in milestones_of(_toy(tmp_path).agent)}
    assert list(by_name) == ["collect/read", "collect/write", "summarise"]
    assert by_name["collect/write"].for_each == source_keys("notes")
    assert by_name["summarise"].after == ("collect",)
    assert by_name["summarise"].writes == ("summary",)


def test_an_agent_contract_lists_its_declared_milestones(tmp_path: Path) -> None:
    loaded = _toy_agent(tmp_path)
    assert milestones_of(loaded.agent) == loaded.agent.milestones
    rows = contract_table(loaded).splitlines()
    assert rows[0] == "| Milestone | Writes | After | For each | Check | Person point | Enforced |"
    assert rows[2] == (
        "| `lines` | line |  | per record of notes | `line_saved`: A line was saved for this "
        "key. |  | free |"
    )
    assert rows[3].startswith("| `summary` (finalizer) | summary | lines |  | ")
    assert rows[3].endswith("|  | order |")  # its saves wait for lines (ADR-P32 D18)
    assert "| complete |" in LIFECYCLE_TABLE and "| open |" in LIFECYCLE_TABLE


def _approve_facts(view: object, args: object) -> dict[str, str]:
    return {"line": "approve"}


def test_an_agent_contract_names_the_approval_on_a_tool_over_a_milestone_kind(
    tmp_path: Path,
) -> None:
    """An own tool names its kinds locally; the table must still find its approval."""
    loaded = _toy_agent(tmp_path)
    spec = ToolSpec("publish_line", "toy_agent", "external", "Publish a line.", {},
                    writes_kinds=frozenset({"line"}),
                    approval=ApprovalRule(facts=_approve_facts))  # fmt: skip
    loaded = replace(loaded, tools={**loaded.tools, "publish_line": ToolDecl(spec, None)})
    rows = contract_table(loaded).splitlines()
    assert rows[2].startswith("| `lines` |")
    assert "approval on `publish_line`" in rows[2]
    assert "approval on" not in rows[3]


# --- the loader -------------------------------------------------------------------------


def _ok(view: object) -> CheckResult:
    """Always passes."""
    return CheckResult(ok=True)


def _codes(agent: Agent) -> list[str]:
    return [r.code for r in validate_agent(agent, module="toy_agent/agent.py", extensions=())]


@pytest.fixture
def agent_style(tmp_path: Path) -> Agent:
    return _toy_agent(tmp_path).agent


def test_the_agent_style_toy_loads_with_no_refusal(agent_style: Agent) -> None:
    assert _codes(agent_style) == []


def _with(agent: Agent, *milestones: Milestone) -> Agent:
    return replace(agent, milestones=milestones)


def _choice_saving(kind: str) -> DeclaredInterrupt:
    """A choice whose answer the runtime saves as ``kind``."""
    return DeclaredInterrupt(
        "choice",
        "pick",
        options=lambda view: (("a", "A"), ("b", "B")),
        saves=AnswerSave(kind, "chosen", lambda view, codes: {"chosen": list(codes)}),
    )


@pytest.mark.parametrize(
    ("change", "code"),
    [
        (lambda a: replace(a, controller="hybrid"), "controller_unknown"),
        (lambda a: replace(a, tasks=(Task("t", writes=("line",), done=_ok),)),
         "agent_tasks_declared"),
        (lambda a: _with(a), "milestones_missing"),
        (lambda a: _with(a, Milestone("lines", writes=(), check=_ok)),
         "milestone_without_output"),
        (lambda a: _with(a, Milestone("lines", writes=("nope",), check=_ok)),
         "write_kind_unknown"),
        (lambda a: _with(a, Milestone("a", writes=("line",), check=_ok),
                         Milestone("b", writes=("line",), check=_ok)), "kind_written_twice"),
        (lambda a: _with(a, Milestone("lines", writes=("line",), check="line_saved")),  # type: ignore[arg-type]
         "check_not_callable"),
        (lambda a: _with(a, Milestone("lines", writes=("line",), check=_ok, after=("x",))),
         "after_unknown"),
        (lambda a: _with(a, Milestone("a", writes=("line",), check=_ok, after=("b",)),
                         Milestone("b", writes=("summary",), check=_ok, after=("a",))),
         "after_cycle"),
        (lambda a: _with(a, Milestone("a", writes=("line",), check=_ok),
                         Milestone("a", writes=("summary",), check=_ok)), "duplicate_milestone"),
        (lambda a: _with(a, Milestone("Lines", writes=("line",), check=_ok)), "name_invalid"),
        (lambda a: _with(a, Milestone("lines", writes=("line",), check=_ok,
                                      for_each=artifact_keys("nope", "items"))),
         "per_kind_unknown"),
        (lambda a: _with(a, Milestone("lines", writes=("line",), check=_ok,
                                      asks="a question")),  # type: ignore[arg-type]
         "asks_invalid"),
        (lambda a: _with(a, Milestone("lines", writes=("line",), check=_ok,
                                      on_item_blocked="skip")),  # type: ignore[arg-type]
         "on_item_blocked_unknown"),
        (lambda a: _with(a, "lines"), "milestone_invalid"),  # type: ignore[arg-type]
        (lambda a: _with(a, Milestone("lines", writes=("line",), check=_ok,
                                      for_each="notes")),  # type: ignore[arg-type]
         "per_not_key_source"),
        (lambda a: _with(a, Milestone("lines", writes=("line",), check=_ok,
                                      asks=_choice_saving("summary"))),
         "answer_save_not_written"),
    ],
)  # fmt: skip
def test_the_loader_refuses_milestones_that_do_not_check_saved_outputs(
    agent_style: Agent, change: object, code: str
) -> None:
    assert callable(change)
    assert code in _codes(change(agent_style))


def test_a_milestone_may_ask_a_person(agent_style: Agent) -> None:
    asks = DeclaredInterrupt("input", "missing detail")
    agent = _with(agent_style, Milestone("lines", writes=("line",), check=_ok, asks=asks))
    assert _codes(agent) == []


def test_a_milestone_may_save_a_persons_choice_as_a_kind_it_writes(agent_style: Agent) -> None:
    milestone = Milestone("lines", writes=("line",), check=_ok, asks=_choice_saving("line"))
    assert _codes(_with(agent_style, milestone)) == []


def test_a_workflow_definition_declares_no_milestones(tmp_path: Path) -> None:
    toy = _toy(tmp_path).agent
    agent = replace(toy, milestones=(Milestone("lines", writes=("line",), check=_ok),))
    codes = [r.code for r in validate_agent(agent, module="toy/agent.py", extensions=())]
    assert "milestones_derived" in codes


def test_the_loader_refuses_an_agent_folder_whose_milestone_names_no_output(
    tmp_path: Path,
) -> None:
    folder = tmp_path / "agents" / "toy_agent"
    shutil.copytree(FIXTURES / "agents" / "toy_agent", folder,
                    ignore=shutil.ignore_patterns("__pycache__"))  # fmt: skip
    path = folder / "agent.py"
    text = path.read_text(encoding="utf-8")
    old = '"lines", writes=("line",),'
    assert old in text
    path.write_text(text.replace(old, '"lines", writes=(),', 1), encoding="utf-8")
    with pytest.raises(LoadError) as caught:
        load_agents([folder], [])
    assert "milestone_without_output" in [r.code for r in caught.value.refusals]
