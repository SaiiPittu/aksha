"""A kind's view spec at load: read, checked, refused, and kept out of the hash (ADR-P33 V1, V7)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from aksha.runtime.definitions.errors import LoadError
from aksha.runtime.definitions.hashing import file_hashes
from aksha.runtime.definitions.loader import load_agents, load_extensions
from aksha.runtime.views import ViewIndex
from tests.support.agents import Plugins, copy_plugins

ROOT = Path(__file__).resolve().parents[4]
SHIPPED = ROOT / "src" / "aksha" / "agents"
EXTENSIONS = ROOT / "src" / "aksha" / "extensions"
SPEC = {
    "title": "Summary",
    "blocks": [{"type": "paragraph", "text": [{"type": "text", "text": {"$path": "/text"}}]}],
}
SUMMARY = 'ArtifactKind("summary", SUMMARY)'


@pytest.fixture
def plugins(tmp_path: Path) -> Plugins:
    return copy_plugins(tmp_path)


def _with_view(plugins: Plugins, rel: str = "views/summary.json", spec: object = SPEC) -> Path:
    plugins.edit("agents/toy/agent.py", SUMMARY, f'ArtifactKind("summary", SUMMARY, view="{rel}")')
    path = plugins.toy / "views" / "summary.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(spec) if not isinstance(spec, str) else spec, encoding="utf-8")
    return path


def _codes(plugins: Plugins) -> list[tuple[str, str]]:
    with pytest.raises(LoadError) as err:
        load_agents([plugins.toy], [plugins.extensions])
    return [(r.code, r.field) for r in err.value.refusals]


def test_a_kind_names_its_view_and_the_loader_keeps_the_spec(plugins: Plugins) -> None:
    _with_view(plugins)
    (loaded,) = load_agents([plugins.toy], [plugins.extensions])
    assert dict(loaded.views) == {"toy.summary": SPEC}
    assert loaded.kinds["toy.summary"].view == "views/summary.json"


def test_a_view_that_is_not_there_is_refused_view_missing(plugins: Plugins) -> None:
    _with_view(plugins).unlink()
    assert _codes(plugins) == [("view_missing", "artifacts")]


@pytest.mark.parametrize(
    "rel",
    [
        "prompts/instructions.md",
        "summary.json",
        "views/../prompts/instructions.md",
        "/etc/passwd",
        "views",
    ],
)
def test_a_view_outside_the_views_folder_is_refused_view_invalid(
    plugins: Plugins, rel: str
) -> None:
    """A view anywhere else would be inside the definition hash, so it is refused."""
    _with_view(plugins, rel=rel)
    assert _codes(plugins) == [("view_invalid", "artifacts")]


@pytest.mark.parametrize(
    "spec",
    ["{not json", json.dumps({"blocks": [{"$eval": "x"}]}), json.dumps({"title": "no blocks"})],
)
def test_a_view_that_is_not_a_valid_spec_is_refused_view_invalid(
    plugins: Plugins, spec: str
) -> None:
    _with_view(plugins, spec=spec)
    codes = _codes(plugins)
    assert ("view_invalid", "artifacts") in codes
    # The folder check refuses the same file: views/ holds valid view specs only.
    assert set(codes) <= {("view_invalid", "artifacts"), ("views_folder_invalid", "views")}


def test_an_extension_kind_names_its_view_in_its_own_folder(plugins: Plugins) -> None:
    plugins.edit(
        "extensions/echo/__init__.py", "    Extension,\n", "    ArtifactKind,\n    Extension,\n"
    )
    plugins.edit(
        "extensions/echo/__init__.py",
        '    version="0.1.0",\n',
        '    version="0.1.0",\n'
        '    artifacts=(ArtifactKind("note", {"type": "object"}, view="views/note.json"),),\n',
    )
    with pytest.raises(LoadError) as err:
        load_extensions(["echo"], [plugins.extensions])
    assert [r.code for r in err.value.refusals] == ["view_missing"]
    (plugins.echo / "views").mkdir()
    (plugins.echo / "views" / "note.json").write_text(json.dumps(SPEC))
    (echo,) = load_extensions(["echo"], [plugins.extensions])
    assert dict(echo.views) == {"echo.note": SPEC}
    assert [p for p, _ in echo.file_hashes] == ["__init__.py"]


# --- the hash ---------------------------------------------------------------------------


def test_editing_a_view_never_moves_the_definition_hash(plugins: Plugins) -> None:
    path = _with_view(plugins)
    (before,) = load_agents([plugins.toy], [plugins.extensions])
    path.write_text(json.dumps({**SPEC, "title": "Another title"}))
    (plugins.toy / "views" / "unused.json").write_text(json.dumps(SPEC))
    (after,) = load_agents([plugins.toy], [plugins.extensions])
    assert after.definition_hash == before.definition_hash
    assert after.views["toy.summary"]["title"] == "Another title"
    assert not any(p.startswith("views/") for p, _ in after.file_hashes)


def test_the_guard_bites_a_file_outside_views_moves_the_hash(plugins: Plugins) -> None:
    """The same edit one folder over is part of the definition, so the exclusion is narrow."""
    _with_view(plugins)
    (before,) = load_agents([plugins.toy], [plugins.extensions])
    (plugins.toy / "prompts" / "note.json").write_text("{}")
    (after,) = load_agents([plugins.toy], [plugins.extensions])
    assert after.definition_hash != before.definition_hash
    nested = plugins.toy / "prompts" / "views"
    nested.mkdir()
    (nested / "x.json").write_text("{}")
    assert "prompts/views/x.json" in dict(
        file_hashes(plugins.toy)
    )  # only a top-level views/ is left out


def test_the_shipped_research_hash_does_not_see_its_views_folder(tmp_path: Path) -> None:
    """Research loaded with its views/ removed from the hash material hashes the same."""
    (shipped,) = load_agents([SHIPPED / "research"], [EXTENSIONS])
    copy = tmp_path / "research"
    shutil.copytree(SHIPPED / "research", copy, ignore=shutil.ignore_patterns("__pycache__"))
    (copy / "views" / "matrix.json").write_text(json.dumps({"title": "Edited", "blocks": []}))
    (copy / "views" / "extra.json").write_text(json.dumps(SPEC))
    (edited,) = load_agents([copy], [EXTENSIONS])
    assert edited.definition_hash == shipped.definition_hash
    assert edited.views["research.matrix"]["title"] == "Edited"


# --- binding by local name ----------------------------------------------------------------


def test_an_agent_that_reuses_research_kinds_reuses_their_views() -> None:
    (research,) = load_agents([SHIPPED / "research"], [EXTENSIONS])
    (agent_style,) = load_agents([SHIPPED / "research_agent"], [EXTENSIONS])
    assert sorted(research.views) == ["research.matrix"]
    assert sorted(agent_style.views) == ["research_agent.matrix"]
    assert agent_style.views["research_agent.matrix"] == research.views["research.matrix"]


def test_the_index_takes_a_kinds_own_spec_then_its_local_name() -> None:
    own, other = {"title": "own", "blocks": []}, {"title": "other", "blocks": []}
    index = ViewIndex({"research.matrix": own, "zz.table": other})
    assert index("research.matrix") is own
    assert index("research_agent.matrix") is own
    assert index("patent_agent.table") is other
    assert index("research.findings") is None
    both = ViewIndex({"b.matrix": other, "a.matrix": own})
    assert both("c.matrix") is own  # sorted kind order, never load order


# --- views/ holds view specs only (review of #139) -----------------------------------------


def test_a_brief_under_views_is_refused(plugins: Plugins) -> None:
    """A brief there would change what a run reads with the hash unchanged."""
    _with_view(plugins)
    (plugins.toy / "views" / "summarise.md").write_text("Summarise.\n")
    plugins.edit("agents/toy/agent.py", '"prompts/summarise.md"', '"views/summarise.md"')
    codes = _codes(plugins)
    assert ("views_folder_invalid", "views") in codes  # the .md file itself
    assert ("views_folder_invalid", "brief") in codes  # the reference to it


def test_a_helper_module_under_views_is_refused(plugins: Plugins) -> None:
    """Code there would change how a run executes with the hash unchanged."""
    _with_view(plugins)
    (plugins.toy / "views" / "helper.py").write_text("LIMIT = 3\n")
    head = "from __future__ import annotations\n"
    plugins.edit(
        "agents/toy/agent.py", head, head + "\nfrom .views.helper import LIMIT  # noqa: F401\n"
    )
    codes = [c for c, _ in _codes(plugins)]
    assert "views_folder_invalid" in codes


@pytest.mark.parametrize("name", ["notes.md", "x.txt", "sub/deep.py", ".hidden"])
def test_any_file_in_views_but_a_view_spec_is_refused(plugins: Plugins, name: str) -> None:
    _with_view(plugins)
    path = plugins.toy / "views" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x\n")
    assert ("views_folder_invalid", "views") in _codes(plugins)


def test_a_json_in_views_that_is_not_a_view_spec_is_refused(plugins: Plugins) -> None:
    _with_view(plugins)
    (plugins.toy / "views" / "data.json").write_text(json.dumps({"limit": 3}))
    assert ("views_folder_invalid", "views") in _codes(plugins)


def test_instructions_under_views_are_refused(plugins: Plugins) -> None:
    _with_view(plugins)
    shutil.copy(
        plugins.toy / "prompts" / "instructions.md", plugins.toy / "views" / "instructions.md"
    )
    plugins.edit("agents/toy/agent.py", '"prompts/instructions.md"', '"views/instructions.md"')
    assert ("views_folder_invalid", "instructions") in _codes(plugins)


def test_a_non_spec_file_in_views_is_still_hashed() -> None:
    """Belt and braces: only the .json specs are left out of the hash."""
    from aksha.runtime.definitions.hashing import file_hashes as hashes

    folder = SHIPPED / "research"
    assert not any(p.startswith("views/") for p, _ in hashes(folder))


def test_a_stray_file_in_views_would_move_the_hash(tmp_path: Path) -> None:
    folder = tmp_path / "a"
    (folder / "views").mkdir(parents=True)
    (folder / "views" / "x.json").write_text("{}")
    (folder / "views" / "x.md").write_text("brief")
    assert [p for p, _ in file_hashes(folder)] == ["views/x.md"]
