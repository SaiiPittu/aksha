"""Declaring subagents (ADR-P32 stage 9) moves no API version and no other definition's hash.

A definition opts in by exporting ``SUBAGENTS`` from its ``agent.py``; only its own
registry gains the reserved ``spawn_subagent``, and only its hash moves. The loader
refuses a subagent that could reach what a child may never hold, each by its own code:
an external-effect tool, a tool behind an approval, ``ask``, ``spawn_subagent`` and a kind
a person's answer saves.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from aksha.runtime.context.policy import policy_hash
from aksha.runtime.definitions.errors import LoadError
from aksha.runtime.definitions.hashing import definition_hash
from aksha.runtime.definitions.loader import LoadedDefinition, load_agents
from aksha.runtime.definitions.subagents import Subagent
from aksha.runtime.definitions.versions import API_VERSION
from aksha.runtime.tools.loader_added import SPAWN_TOOL
from aksha.runtime.tools.registry import ToolRegistry
from tests.support.agents import FIXTURES, copy_plugins

ROOT = Path(__file__).resolve().parents[4]
SHIPPED = ROOT / "src" / "aksha" / "agents"
EXTENSIONS = ROOT / "src" / "aksha" / "extensions"
AGENT = "toy_children"

AGENT_STYLE_HASHES = {
    "research_agent": "sha256:5c35d9a1a79a78cbfe2535cc073a1331e1247d27c45054aa2956c4d9f32c1e8c",
    "patent_agent": "sha256:5236f421c08c2d503d55679774b46cb1662ab153f90c8873db40ed57b1e76b7f",
    "notes_triage": "sha256:2aec70852407cc1e24707c727897e60e890f9d5ff119576a9e75dce58a5810ba",
}
"""The shipped agent-style definitions' hashes as they loaded before subagents existed
(stage 9's first pull request). None declares ``SUBAGENTS``, so none may move. The workflow
``research`` and ``patent`` hashes are pinned in ``test_controller_definitions.py``.
``research_agent`` moved once, on 3 Dec 2026, with no subagent: the ``needs`` kind it shares
with ``research`` names its sample's fields and its own top-level fields (``sample``,
``needs``) and refuses any other, and its instructions name ``sample.checked``; its tools
hash is unchanged. All three moved on 3 Dec 2026 with no subagent and no change to a
declaration: the offline fake models ask the person in plain words, in ``fakes.py`` of
``notes_triage`` and ``patent_agent`` and of the ``research`` and ``patent`` packages the
agent-style definitions import (shared files are in the importer's hash)."""

TOOLS = '"tools": ("look", "save_artifact"),'
WRITES = '"writes": ("line",),'
GATE = '"gate": "lines",'


def _copy(tmp: Path, name: str = AGENT) -> Path:
    folder = tmp / "agents" / name
    shutil.copytree(FIXTURES / "agents" / name, folder,
                    ignore=shutil.ignore_patterns("__pycache__"))  # fmt: skip
    return folder


def _edit(folder: Path, old: str, new: str) -> None:
    path = folder / "agent.py"
    text = path.read_text(encoding="utf-8")
    assert old in text, old
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def _load(folder: Path) -> LoadedDefinition:
    (loaded,) = load_agents([folder], [])
    return loaded


def _refused(folder: Path, search: list[Path] | None = None) -> list[str]:
    with pytest.raises(LoadError) as err:
        load_agents([folder], search or [])
    return [r.code for r in err.value.refusals]


# --- the registry and the hash -------------------------------------------------------------


def test_only_a_definition_that_declares_subagents_gets_spawn_subagent(tmp_path: Path) -> None:
    loaded = _load(_copy(tmp_path))
    assert loaded.subagents == (
        Subagent("liner", "prompts/liner.md", ("look", "save_artifact"), ("line",), "lines"),
    )
    assert SPAWN_TOOL in loaded.registry.names()
    spec = loaded.registry.get(SPAWN_TOOL).spec
    assert spec.effect == "reserved" and loaded.registry.is_reserved(SPAWN_TOOL)
    assert loaded.registry.check_arguments(SPAWN_TOOL, {"subagent": "liner"}) is None
    assert loaded.registry.check_arguments(SPAWN_TOOL, {"subagent": "other"}) is not None
    assert SPAWN_TOOL not in loaded.tools  # no Task lists it: loader-added, not listed
    bare = _load(_copy(tmp_path / "bare", "toy_agent"))
    assert bare.subagents == () and SPAWN_TOOL not in bare.registry.names()
    plugins = copy_plugins(tmp_path / "workflow")
    (toy,) = load_agents([plugins.toy], [plugins.extensions])
    assert toy.subagents == () and SPAWN_TOOL not in toy.registry.names()


@pytest.mark.parametrize("name", ["research", "patent", *AGENT_STYLE_HASHES])
def test_no_shipped_definition_declares_subagents(name: str) -> None:
    (loaded,) = load_agents([SHIPPED / name], [EXTENSIONS])
    assert loaded.subagents == () and SPAWN_TOOL not in loaded.registry.names()
    if name in AGENT_STYLE_HASHES:
        assert loaded.definition_hash == AGENT_STYLE_HASHES[name]


def test_subagents_move_only_the_declaring_definitions_tools_hash(tmp_path: Path) -> None:
    """``spawn_subagent`` enters the registry hash; the API version stays where it was."""
    loaded = _load(_copy(tmp_path))
    without = ToolRegistry.build(loaded.agent, ())
    assert without.canonical_hash() != loaded.registry.canonical_hash()
    agent = loaded.agent
    rehashed = definition_hash(loaded.folder, (), API_VERSION,
                               tools_hash=without.canonical_hash(),
                               context_hash=policy_hash(agent.context_policy),
                               invalidation=agent.invalidation,
                               invalidation_keys=agent.invalidation_keys,
                               controller=agent.controller)  # fmt: skip
    assert rehashed != loaded.definition_hash
    # the same inputs with the full registry give the loaded hash: only the tools hash moved
    same = definition_hash(loaded.folder, (), API_VERSION,
                           tools_hash=loaded.registry.canonical_hash(),
                           context_hash=policy_hash(agent.context_policy),
                           invalidation=agent.invalidation,
                           invalidation_keys=agent.invalidation_keys,
                           controller=agent.controller)  # fmt: skip
    assert same == loaded.definition_hash
    assert API_VERSION == "3.5"


def test_the_subagents_brief_and_declaration_are_hashed_with_the_folder(tmp_path: Path) -> None:
    first = _load(_copy(tmp_path / "a")).definition_hash
    folder = _copy(tmp_path / "b")
    assert _load(folder).definition_hash == first
    (folder / "prompts" / "liner.md").write_text("Save the line.\n", encoding="utf-8")
    briefed = _load(folder).definition_hash
    assert briefed != first
    _edit(folder, TOOLS, '"tools": ("look",),')
    assert _load(folder).definition_hash not in (first, briefed)


# --- what a child may never hold, each refused by its code ---------------------------------


def _drop_approval(folder: Path) -> None:
    _edit(folder, "    approval=ApprovalRule(facts=_facts),\n", "")


@pytest.mark.parametrize(
    ("old", "new", "code"),
    [
        (TOOLS, '"tools": ("look", "publish"),', "subagent_approval_tool"),
        (TOOLS, '"tools": ("spawn_subagent",),', "subagent_spawn"),
        (TOOLS, '"tools": ("ask", "look"),', "subagent_asks"),
        (TOOLS, '"tools": ("search",),', "subagent_tool_unknown"),
        (WRITES, '"writes": ("line", "tone"),', "subagent_answer_kind"),
        (WRITES, '"writes": ("draft",),', "subagent_kind_unowned"),
        (GATE, '"gate": "draft",', "subagent_gate_unknown"),
        ('"name": "liner",', '"name": "main",', "subagent_name_invalid"),
        ('"brief": "prompts/liner.md",', '"brief": "prompts/none.md",', "prompt_missing"),
        ('"brief": "prompts/liner.md",', '"brief": "../liner.md",', "prompt_missing"),
        (GATE, '"gate": "lines", "asks": True,', "subagents_invalid"),
        (GATE, '"gate": "lines", "takes_input": "yes",', "subagents_invalid"),
        (GATE, '"gate": "lines", "recite": "lines",', "subagents_invalid"),
    ],
)
def test_the_loader_refuses_a_subagent_by_its_code(
    old: str, new: str, code: str, tmp_path: Path
) -> None:
    folder = _copy(tmp_path)
    _edit(folder, old, new)
    assert _refused(folder) == [code]


def test_an_external_effect_tool_is_refused_without_an_approval_too(tmp_path: Path) -> None:
    folder = _copy(tmp_path)
    _drop_approval(folder)
    assert _load(folder).subagents  # publish without approval loads for main
    _edit(folder, TOOLS, '"tools": ("look", "publish"),')
    assert _refused(folder) == ["subagent_effect_tool"]


def test_a_subagent_is_declared_once_and_subagents_is_a_tuple(tmp_path: Path) -> None:
    folder = _copy(tmp_path / "twice")
    _edit(
        folder,
        "SUBAGENTS = (\n",
        'SUBAGENTS = (\n    {"name": "liner", "brief": "prompts/liner.md"},\n',
    )
    assert _refused(folder) == ["subagent_duplicate"]
    folder = _copy(tmp_path / "empty")
    path = folder / "agent.py"
    text = path.read_text(encoding="utf-8")
    path.write_text(text[: text.index("SUBAGENTS = (")] + "SUBAGENTS = ()\n", encoding="utf-8")
    assert _refused(folder) == ["subagents_invalid"]
    folder = _copy(tmp_path / "list")  # a list is not the tuple the declaration is
    _edit(folder, "SUBAGENTS = (\n", "SUBAGENTS = [\n")
    _edit(folder, "    },\n)\n", "    },\n]\n")
    assert _refused(folder) == ["subagents_invalid"]


def test_a_workflow_definition_declares_no_subagents(tmp_path: Path) -> None:
    plugins = copy_plugins(tmp_path)
    path = plugins.toy / "agent.py"
    text = path.read_text(encoding="utf-8")
    path.write_text(text + '\nSUBAGENTS = ({"name": "x", "brief": "prompts/x.md"},)\n',
                    encoding="utf-8")  # fmt: skip
    assert _refused(plugins.toy, [plugins.extensions]) == ["subagents_need_agent_controller"]


def test_no_agent_declares_a_tool_named_spawn_subagent(tmp_path: Path) -> None:
    folder = _copy(tmp_path)
    _edit(folder, 'LOOK = ToolSpec("look",', 'LOOK = ToolSpec("spawn_subagent",')
    _edit(folder, TOOLS, '"tools": ("save_artifact",),')
    assert _refused(folder) == ["name_invalid"]
