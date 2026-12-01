from __future__ import annotations

from pathlib import Path

import pytest

from aksha.runtime.api import API_VERSION
from aksha.runtime.definitions.errors import LoadError
from aksha.runtime.definitions.hashing import run_started_fields
from aksha.runtime.definitions.loader import discover, load_agents, load_extensions
from aksha.runtime.events.catalogue import CORE_EVENT_TYPES, Catalogue
from tests.support.agents import Plugins, copy_plugins


@pytest.fixture
def plugins(tmp_path: Path) -> Plugins:
    return copy_plugins(tmp_path)


def _refusal_codes(err: pytest.ExceptionInfo[LoadError]) -> list[str]:
    return [r.code for r in err.value.refusals]


def test_discover_lists_extensions_then_agents_in_sorted_order(plugins: Plugins) -> None:
    (plugins.agents / "alpha").mkdir()
    (plugins.agents / "alpha" / "agent.py").write_text("")
    (plugins.agents / "not_an_agent").mkdir()
    found = discover([plugins.agents], [plugins.extensions])
    assert found == (plugins.echo, plugins.agents / "alpha", plugins.toy)


def test_loader_round_trips_the_conformance_agent(plugins: Plugins) -> None:
    (loaded,) = load_agents([plugins.toy], [plugins.extensions])
    assert loaded.agent.name == "toy" and loaded.module == "toy/agent.py"
    assert sorted(loaded.kinds) == ["toy.line", "toy.summary"]
    assert sorted(loaded.relations) == ["toy.summarises"]
    assert sorted(loaded.tools) == ["echo.lookup"]
    assert sorted(loaded.projections) == ["echo.runs_started"]
    assert sorted(loaded.model_aliases) == ["toy.classify.tone"]
    assert [e.ext.name for e in loaded.extensions] == ["echo"]
    assert loaded.definition_hash.startswith("sha256:")
    collect = loaded.agent.tasks[0]
    assert [c.id for c in collect.children] == ["read", "write"]


def test_load_extensions_namespaces_contributions(plugins: Plugins) -> None:
    (echo,) = load_extensions(["echo"], [plugins.extensions])
    assert echo.ext.version == "0.1.0" and echo.folder == plugins.echo
    assert [p for p, _ in echo.file_hashes] == ["__init__.py"]
    assert sorted(echo.tools) == ["echo.lookup"]


def test_unknown_extension_is_refused(plugins: Plugins) -> None:
    with pytest.raises(LoadError) as err:
        load_extensions(["missing"], [plugins.extensions])
    assert _refusal_codes(err) == ["extension_not_found"]


@pytest.mark.parametrize(
    ("source", "code"),
    [
        ('"""No value."""\n', "no_extension_value"),
        ("raise RuntimeError('boom')\n", "extension_import_failed"),
        (
            "from aksha.runtime.api import Extension\n"
            "EXTENSION = Extension(name='other', version='1', requires_api='>=3.0,<4')\n",
            "extension_name_mismatch",
        ),
        (
            "from aksha.runtime.api import Extension\n"
            "EXTENSION = Extension(name='echo', version='1', requires_api='>=9')\n",
            "api_mismatch",
        ),
    ],
)
def test_broken_extension_is_refused(plugins: Plugins, source: str, code: str) -> None:
    (plugins.echo / "__init__.py").write_text(source)
    with pytest.raises(LoadError) as err:
        load_extensions(["echo"], [plugins.extensions])
    assert _refusal_codes(err)[0] == code


def test_requires_api_mismatch_refused(plugins: Plugins) -> None:
    plugins.edit(
        "agents/toy/agent.py",
        'extensions=("echo",),',
        'extensions=("echo",),\n    requires_api=">=4",',
    )
    with pytest.raises(LoadError) as err:
        load_agents([plugins.toy], [plugins.extensions])
    first = err.value.refusals[0]
    assert (first.code, first.module, first.field) == (
        "api_mismatch",
        "toy/agent.py",
        "requires_api",
    )


@pytest.mark.parametrize(
    ("rel", "old", "new", "code", "field"),
    [
        ("agents/toy/agent.py", "AGENT = Agent(", "OTHER = Agent(", "no_agent_value", "AGENT"),
        ("agents/toy/agent.py", 'name="toy"', 'name="other"', "agent_name_mismatch", "name"),
        (
            "agents/toy/agent.py",
            "from . import checks",
            "from . import nothing_here",
            "agent_import_failed",
            "agent.py",
        ),
        (
            "agents/toy/agent.py",
            '"prompts/summarise.md"',
            '"prompts/gone.md"',
            "prompt_missing",
            "brief",
        ),
        (
            "agents/toy/agent.py",
            '"prompts/instructions.md"',
            '"../outside.md"',
            "prompt_missing",
            "instructions",
        ),
        (
            "agents/toy/checks.py",
            "from aksha.runtime.api import CheckResult",
            "from aksha.runtime.tasks.types import CheckResult",
            "import_outside_api",
            "imports",
        ),
    ],
)
def test_broken_agent_folder_is_refused(
    plugins: Plugins, rel: str, old: str, new: str, code: str, field: str
) -> None:
    plugins.edit(rel, old, new)
    with pytest.raises(LoadError) as err:
        load_agents([plugins.toy], [plugins.extensions])
    first = err.value.refusals[0]
    assert (first.code, first.field) == (code, field)


def test_source_root_inside_agent_is_refused(plugins: Plugins) -> None:
    plugins.edit(
        "agents/toy/agent.py",
        'extensions=("echo",),',
        'extensions=("echo",),\n    sources=(VersionedSourceSpec("notes", root="data/notes"),),',
    )
    plugins.edit("agents/toy/agent.py", "    Budget,", "    Budget,\n    VersionedSourceSpec,")
    with pytest.raises(LoadError) as err:
        load_agents([plugins.toy], [plugins.extensions])
    assert _refusal_codes(err) == ["source_root_inside_agent"]


def test_source_root_outside_agent_is_accepted(plugins: Plugins, tmp_path: Path) -> None:
    world = tmp_path / "world"
    plugins.edit(
        "agents/toy/agent.py",
        'extensions=("echo",),',
        f'extensions=("echo",),\n    sources=(VersionedSourceSpec("notes", root={str(world)!r}),),',
    )
    plugins.edit("agents/toy/agent.py", "    Budget,", "    Budget,\n    VersionedSourceSpec,")
    (loaded,) = load_agents([plugins.toy], [plugins.extensions])
    assert loaded.agent.sources[0].name == "notes"


def test_definition_hash_covers_prompts_and_extensions(plugins: Plugins) -> None:
    def current() -> str:
        return load_agents([plugins.toy], [plugins.extensions])[0].definition_hash

    base = current()
    assert current() == base  # stable across loads, bytecode caches included
    plugins.edit("agents/toy/prompts/summarise.md", "every", "each")
    after_prompt = current()
    assert after_prompt != base
    plugins.edit("extensions/echo/__init__.py", "Echo the", "Echo  the")
    assert current() != after_prompt


def test_tests_folder_is_outside_the_hash(plugins: Plugins) -> None:
    base = load_agents([plugins.toy], [plugins.extensions])[0].definition_hash
    (plugins.toy / "tests").mkdir()
    (plugins.toy / "tests" / "test_toy.py").write_text("def test_x() -> None: ...\n")
    assert load_agents([plugins.toy], [plugins.extensions])[0].definition_hash == base


def test_two_agents_with_one_name_are_refused(plugins: Plugins, tmp_path: Path) -> None:
    import shutil

    shutil.copytree(plugins.toy, tmp_path / "more" / "toy")
    with pytest.raises(LoadError) as err:
        load_agents([plugins.toy, tmp_path / "more" / "toy"], [plugins.extensions])
    assert _refusal_codes(err) == ["duplicate_name"]


def _second_agent(plugins: Plugins, reads: str, rights: str) -> Path:
    folder = plugins.agents / "reader"
    folder.mkdir()
    (folder / "__init__.py").write_text('"""A second agent."""\n')
    (folder / "prompts").mkdir()
    (folder / "prompts" / "i.md").write_text("Read.\n")
    (folder / "agent.py").write_text(
        "from aksha.runtime.api import Agent, CheckResult, Task\n"
        "def done(view):\n    return CheckResult(ok=True)\n"
        f"AGENT = Agent(name='reader', purpose='p', instructions='prompts/i.md', reads={rights},\n"
        f"    artifacts=(), tasks=(Task('look', reads=({reads!r},), done=done),))\n"
    )
    return folder


def test_cross_agent_read_of_a_declared_kind_is_accepted(plugins: Plugins) -> None:
    reader = _second_agent(plugins, "toy.line", "('toy.*',)")
    loaded = load_agents([reader, plugins.toy], [plugins.extensions])
    assert [d.agent.name for d in loaded] == ["reader", "toy"]


def test_cross_agent_read_of_an_unknown_kind_is_refused(plugins: Plugins) -> None:
    reader = _second_agent(plugins, "toy.nothing", "('toy.*',)")
    with pytest.raises(LoadError) as err:
        load_agents([reader, plugins.toy], [plugins.extensions])
    first = err.value.refusals[0]
    assert (first.code, first.module, first.task) == (
        "read_kind_unknown",
        "reader/agent.py",
        "look",
    )


def test_run_started_fields_record_the_definition(plugins: Plugins) -> None:
    (loaded,) = load_agents([plugins.toy], [plugins.extensions])
    fields = run_started_fields(loaded, runtime_commit="abc123", dirty=True)
    assert fields["definition_hash"] == loaded.definition_hash
    assert fields["api_version"] == API_VERSION
    assert fields["runtime_commit"] == "abc123" and fields["dirty"] is True
    echo = fields["extension_versions"]["echo"]
    assert echo["version"] == "0.1.0" and echo["hash"].startswith("sha256:")


# --- The boundary: an agent or extension imports aksha.runtime.api only (D1) -----------

LEAKS = [
    "from aksha import runtime\n",
    "import aksha.adapters.storage.sqlite\n",
    "from aksha.app import open_event_store\n",
    "import importlib\nimportlib.import_module('aksha.app')\n",
    "from aksha.extensions import other\n",
]


def test_an_absolute_import_of_the_agents_own_name_is_refused(plugins: Plugins) -> None:
    """``aksha.agents.<own>`` resolves to the installed package, not the hashed folder."""
    (plugins.toy / "leak.py").write_text("from aksha.agents.toy import x\n")
    with pytest.raises(LoadError) as err:
        load_agents([plugins.toy], [plugins.extensions])
    assert _refusal_codes(err) == ["import_outside_api"]


@pytest.mark.parametrize("source", LEAKS)
def test_agent_import_outside_the_api_is_refused(plugins: Plugins, source: str) -> None:
    (plugins.toy / "leak.py").write_text(source)
    with pytest.raises(LoadError) as err:
        load_agents([plugins.toy], [plugins.extensions])
    first = err.value.refusals[0]
    assert (first.code, first.module, first.field) == (
        "import_outside_api",
        "toy/leak.py",
        "imports",
    )


@pytest.mark.parametrize("source", LEAKS)
def test_extension_import_outside_the_api_is_refused(plugins: Plugins, source: str) -> None:
    (plugins.echo / "leak.py").write_text(source)
    with pytest.raises(LoadError) as err:
        load_extensions(["echo"], [plugins.extensions])
    assert _refusal_codes(err)[0] == "import_outside_api"


def test_agent_may_import_an_extension_it_names(plugins: Plugins) -> None:
    (plugins.toy / "uses.py").write_text("from aksha.extensions.echo import EXTENSION\n")
    (loaded,) = load_agents([plugins.toy], [plugins.extensions])
    assert loaded.agent.name == "toy"
    (plugins.echo / "uses.py").write_text("from aksha.extensions.echo import EXTENSION\n")
    with pytest.raises(LoadError) as err:  # an extension names no other extension
        load_extensions(["echo"], [plugins.extensions])
    assert _refusal_codes(err) == ["import_outside_api"]


# --- Names: one space for agents and extensions (D6) ----------------------------------


def test_agent_named_like_an_extension_it_loads_is_refused(plugins: Plugins) -> None:
    folder = plugins.agents / "echo"
    folder.mkdir()
    (folder / "prompts").mkdir()
    (folder / "prompts" / "i.md").write_text("Echo.\n")
    (folder / "agent.py").write_text(
        "from aksha.runtime.api import Agent\n"
        "AGENT = Agent(name='echo', purpose='p', instructions='prompts/i.md', reads=(),\n"
        "    artifacts=(), extensions=('echo',))\n"
    )
    with pytest.raises(LoadError) as err:
        load_agents([folder], [plugins.extensions])
    assert "namespace_collision" in _refusal_codes(err)


def test_a_full_name_declared_twice_is_refused(plugins: Plugins) -> None:
    plugins.edit(
        "extensions/echo/__init__.py",
        "    projections=(",
        '    artifacts=(ArtifactKind("line", {"type": "object"}),),\n    projections=(',
    )
    plugins.edit(
        "extensions/echo/__init__.py", "    ArtifactsView,", "    ArtifactKind,\n    ArtifactsView,"
    )
    folder = plugins.agents / "echo"
    folder.mkdir()
    (folder / "prompts").mkdir()
    (folder / "prompts" / "i.md").write_text("Echo.\n")
    (folder / "agent.py").write_text(
        "from aksha.runtime.api import Agent, ArtifactKind\n"
        "AGENT = Agent(name='echo', purpose='p', instructions='prompts/i.md', reads=(),\n"
        "    artifacts=(ArtifactKind('line', {'type': 'object'}),), extensions=('echo',))\n"
    )
    with pytest.raises(LoadError) as err:
        load_agents([folder], [plugins.extensions])
    refusal = next(r for r in err.value.refusals if r.code == "duplicate_name")
    assert refusal.field == "artifacts" and "echo.line" in refusal.message


# --- Tools an extension may not declare (P10 D8, P11 D3) -------------------------------


def test_extension_reserved_tool_is_refused(plugins: Plugins) -> None:
    plugins.edit("extensions/echo/__init__.py", 'effect="read",', 'effect="reserved",')
    plugins.edit("extensions/echo/__init__.py", "body=lookup,", "body=None,")
    with pytest.raises(LoadError) as err:
        load_extensions(["echo"], [plugins.extensions])
    assert _refusal_codes(err) == ["reserved_effect_not_allowed"]


# --- Extension event types reach the catalogue (P01 D4) --------------------------------


def test_extension_event_types_are_registered_after_a_clean_load(plugins: Plugins) -> None:
    catalogue = Catalogue(CORE_EVENT_TYPES)
    (loaded,) = load_agents([plugins.toy], [plugins.extensions], catalogue=catalogue)
    assert [s.name for s in loaded.extensions[0].event_types] == ["echo.looked_up"]
    assert catalogue.is_extension("echo.looked_up")
    load_agents([plugins.toy], [plugins.extensions], catalogue=catalogue)  # again: no error


@pytest.mark.parametrize(
    ("old", "new"),
    [('name="echo.looked_up"', 'name="other.thing"'), ('writer="echo"', 'writer="execution"'),
     ('name="echo.looked_up"', 'name="run.looked_up"')],
)  # fmt: skip
def test_extension_event_type_outside_its_namespace_is_refused(
    plugins: Plugins, old: str, new: str
) -> None:
    plugins.edit("extensions/echo/__init__.py", old, new)
    catalogue = Catalogue(CORE_EVENT_TYPES)
    with pytest.raises(LoadError) as err:
        load_agents([plugins.toy], [plugins.extensions], catalogue=catalogue)
    assert _refusal_codes(err) == ["event_type_invalid"]
    assert catalogue.names() == Catalogue(CORE_EVENT_TYPES).names()  # nothing registered


def test_a_refused_load_registers_no_event_type(plugins: Plugins) -> None:
    plugins.edit("agents/toy/agent.py", '"prompts/summarise.md"', '"prompts/gone.md"')
    catalogue = Catalogue(CORE_EVENT_TYPES)
    with pytest.raises(LoadError):
        load_agents([plugins.toy], [plugins.extensions], catalogue=catalogue)
    assert "echo.looked_up" not in catalogue


# --- ToolUse overrides are applied, or refused (P10) -----------------------------------


def test_tool_use_overrides_enter_the_registry_and_the_hash(plugins: Plugins) -> None:
    (base,) = load_agents([plugins.toy], [plugins.extensions])
    plugins.edit(
        "agents/toy/agent.py",
        'tools=(ToolUse("echo.lookup"),',
        'tools=(ToolUse("echo.lookup", retries=0, timeout_ms=500),',
    )
    (tuned,) = load_agents([plugins.toy], [plugins.extensions])
    retry = tuned.registry.get("echo.lookup").spec.retry
    assert (retry.max_retries, retry.timeout_ms) == (0, 500)
    assert tuned.tools["echo.lookup"].spec.retry == retry
    assert base.registry.get("echo.lookup").spec.retry.max_retries == 2
    assert tuned.definition_hash != base.definition_hash


@pytest.mark.parametrize(
    ("old", "new", "code"),
    [('ToolUse("save_artifact")', 'ToolUse("save_artifact", retries=1)', "override_not_allowed"),
     ('ToolUse("echo.lookup")', 'ToolUse("echo.lookup", retries=-1)', "override_invalid"),
     ('ToolUse("echo.lookup")', 'ToolUse("echo.lookup", timeout_ms=0)', "override_invalid")],
)  # fmt: skip
def test_bad_tool_use_overrides_are_refused(
    plugins: Plugins, old: str, new: str, code: str
) -> None:
    plugins.edit("agents/toy/agent.py", old, new)
    with pytest.raises(LoadError) as err:
        load_agents([plugins.toy], [plugins.extensions])
    assert _refusal_codes(err) == [code]


def test_a_helper_module_from_outside_the_agent_folder_is_refused(
    plugins: Plugins, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # ADR-P20 B10: a module on sys.path that no installed distribution owns is outside every
    # file the definition hash covers, so an edit to it would let a run resume under changed
    # behaviour with the hash unchanged. The loader refuses it.
    helpers = tmp_path / "helpers"
    helpers.mkdir()
    (helpers / "syn_helper.py").write_text("def tone(text: str) -> str:\n    return text\n")
    monkeypatch.syspath_prepend(str(helpers))
    (plugins.toy / "checks.py").write_text(
        (plugins.toy / "checks.py").read_text(encoding="utf-8") + "\nimport syn_helper\n"
    )
    with pytest.raises(LoadError) as err:
        load_agents([plugins.toy], [plugins.extensions])
    (refusal,) = err.value.refusals
    assert (refusal.code, refusal.module) == ("import_unpinned", "toy/checks.py")
    assert "syn_helper" in refusal.message


@pytest.mark.parametrize(
    "call", ['importlib.import_module("syn_helper")', '__import__("syn_helper")']
)
def test_a_literal_dynamic_import_from_outside_the_agent_folder_is_refused(
    plugins: Plugins, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, call: str
) -> None:
    # ADR-P20 B10 covers a dynamic import by literal name as it covers an import statement:
    # otherwise the helper could change with the definition hash unchanged.
    helpers = tmp_path / "helpers"
    helpers.mkdir()
    (helpers / "syn_helper.py").write_text("def tone(text: str) -> str:\n    return text\n")
    monkeypatch.syspath_prepend(str(helpers))
    (plugins.toy / "checks.py").write_text(
        (plugins.toy / "checks.py").read_text(encoding="utf-8")
        + f"\nimport importlib\n\ndef _helper() -> object:\n    return {call}\n"
    )
    with pytest.raises(LoadError) as err:
        load_agents([plugins.toy], [plugins.extensions])
    (refusal,) = err.value.refusals
    assert (refusal.code, refusal.module) == ("import_unpinned", "toy/checks.py")
    assert "syn_helper" in refusal.message


def test_a_literal_dynamic_import_of_an_installed_module_is_pinned(plugins: Plugins) -> None:
    from aksha.runtime.definitions.hashing import import_pins

    checks = plugins.toy / "checks.py"
    extra = '\nimport importlib\n\nJS = importlib.import_module("jsonschema.validators")\n'
    checks.write_text(checks.read_text(encoding="utf-8") + extra)
    pinned = f"jsonschema=={_version('jsonschema')}"
    assert dict(import_pins(plugins.toy)) == {"jsonschema": pinned}


def test_an_installed_or_absent_import_is_pinned_into_the_definition_hash(
    plugins: Plugins,
) -> None:
    # An installed distribution is pinned by name and version, and a module that is not
    # installed as absent, so installing or upgrading either is a new definition.
    from aksha.runtime.definitions.hashing import import_pins

    base = load_agents([plugins.toy], [plugins.extensions])[0].definition_hash
    checks = plugins.toy / "checks.py"
    source = checks.read_text(encoding="utf-8")
    checks.write_text(source + "\nimport jsonschema\nimport json\n")
    pins = dict(import_pins(plugins.toy))
    assert pins == {"jsonschema": f"jsonschema=={_version('jsonschema')}"}  # json: stdlib
    pinned = load_agents([plugins.toy], [plugins.extensions])[0].definition_hash
    assert pinned != base
    checks.write_text(source + "\ntry:\n    import syn_not_installed_anywhere\n"
                      "except ImportError:\n    pass\n")  # fmt: skip
    assert dict(import_pins(plugins.toy)) == {"syn_not_installed_anywhere": "absent"}
    assert load_agents([plugins.toy], [plugins.extensions])[0].definition_hash not in (
        base,
        pinned,
    )


def _version(dist: str) -> str:
    import importlib.metadata

    return importlib.metadata.version(dist)


# --- Another agent's package (ADR-P32 stage 13) ----------------------------------------

SIBLING = "from aksha.agents.notes_triage import checks as sibling\n"


def test_an_agent_may_import_another_agents_package_and_hashes_its_files(
    plugins: Plugins, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The imported folder's files are part of the definition: an edit there moves the hash."""
    import shutil

    from aksha.runtime.definitions import loader
    from aksha.runtime.definitions.hashing import file_hashes

    base = load_agents([plugins.toy], [plugins.extensions])[0].definition_hash
    copy = tmp_path / "shared" / "notes_triage"
    real = loader._agent_package("notes_triage")
    assert real is not None and (real / "agent.py").is_file()
    shutil.copytree(real, copy, ignore=shutil.ignore_patterns("__pycache__"))
    monkeypatch.setattr(loader, "_agent_package", lambda name: copy if name == "notes_triage"
                        else None)  # fmt: skip
    (plugins.toy / "uses.py").write_text(SIBLING)
    (loaded,) = load_agents([plugins.toy], [plugins.extensions])
    (shared,) = loaded.shared
    assert (shared.name, shared.folder, shared.file_hashes) == (
        "notes_triage", copy, file_hashes(copy),
    )  # fmt: skip
    assert loaded.definition_hash != base
    edited = copy / "checks.py"
    edited.write_text(edited.read_text(encoding="utf-8") + "\n# an edit\n", encoding="utf-8")
    assert load_agents([plugins.toy], [plugins.extensions])[0].definition_hash not in (
        base, loaded.definition_hash,
    )  # fmt: skip


def test_a_definition_that_imports_no_agent_hashes_as_before(plugins: Plugins) -> None:
    """``shared`` enters the hash only when there is some, so every earlier hash stays equal."""
    from aksha.runtime.context.policy import policy_hash
    from aksha.runtime.definitions.hashing import SharedAgent, definition_hash

    (loaded,) = load_agents([plugins.toy], [plugins.extensions])
    assert loaded.shared == ()

    def rehash(*shared: SharedAgent) -> str:
        a = loaded.agent
        return definition_hash(loaded.folder, loaded.extensions, API_VERSION,
                               tools_hash=loaded.registry.canonical_hash(),
                               context_hash=policy_hash(a.context_policy),
                               invalidation=a.invalidation, invalidation_keys=a.invalidation_keys,
                               controller=a.controller, shared=shared)  # fmt: skip

    assert rehash() == loaded.definition_hash
    one = SharedAgent("other", plugins.toy, (("checks.py", "a" * 64),))
    assert rehash(one) != loaded.definition_hash
    assert rehash(SharedAgent("other", plugins.toy, (("checks.py", "b" * 64),))) != rehash(one)


@pytest.mark.parametrize(
    "source",
    ["import aksha.agents\n", "from aksha.agents.no_such_agent import checks\n"],
)
def test_an_import_of_no_agent_folder_stays_refused(plugins: Plugins, source: str) -> None:
    (plugins.toy / "leak.py").write_text(source)
    with pytest.raises(LoadError) as err:
        load_agents([plugins.toy], [plugins.extensions])
    assert _refusal_codes(err) == ["import_outside_api"]


def test_an_agent_that_builds_on_another_agent_cannot_be_built_on(
    plugins: Plugins, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One level only: the imported folder's own files must be all the hash has to add."""
    from aksha.runtime.definitions import loader

    base = tmp_path / "shared" / "middle"
    base.mkdir(parents=True)
    (base / "agent.py").write_text(SIBLING)
    monkeypatch.setattr(loader, "_agent_package", lambda name: base if name == "middle" else None)
    (plugins.toy / "uses.py").write_text("from aksha.agents.middle import agent\n")
    with pytest.raises(LoadError) as err:
        load_agents([plugins.toy], [plugins.extensions])
    assert _refusal_codes(err) == ["agent_import_chained"]
    assert "notes_triage" in err.value.refusals[0].message
