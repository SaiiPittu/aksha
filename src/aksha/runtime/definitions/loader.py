"""The agent loader: ``discover``, ``load_extensions`` and ``load_agents`` (ADR-P20 D6).

One fixed order, all before any event is written: extensions first, then agents, each in
sorted order. For an extension: find its folder, scan its sources, import its
``EXTENSION``, check its name and ``requires_api``, namespace its contributions, check its
event types. For an agent: scan, import its ``AGENT``, check its name, load the extensions
it names, run ``validate_agent``, check its prompt files, view specs (ADR-P33), source
roots and the subagents its ``agent.py`` exports (``SUBAGENTS``, ADR-P32 stage 9);
then, across agents, a name shared by an agent and an extension, and the kinds one agent
reads from another. Any refusal raises ``LoadError`` with all of them, and nothing starts.

Only when every definition loads are the extensions' event types registered in the
catalogue passed in (``Catalogue.register_extension``), so a refused load leaves the
catalogue as it was.
"""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import MappingProxyType

from aksha.runtime.artifacts.types import ArtifactKind, RelationKind
from aksha.runtime.context.policy import policy_hash
from aksha.runtime.context.types import ContextPolicy
from aksha.runtime.definitions.contributions import (
    CONTRIBUTIONS,
    event_type_refusals,
    local_name,
    merge_refusals,
    own_and_contributed,
)
from aksha.runtime.definitions.errors import LoadError, LoadRefusal, Refusals
from aksha.runtime.definitions.hashing import (
    FileHashes,
    SharedAgent,
    definition_hash,
    file_hashes,
    import_pins,
)
from aksha.runtime.definitions.imports import ImportPin, external_imports, pin_imports
from aksha.runtime.definitions.modules import SourceFinding, import_value, scan_sources
from aksha.runtime.definitions.names import qualify
from aksha.runtime.definitions.subagents import SUBAGENTS, Subagent, read_subagents
from aksha.runtime.definitions.tree_checks import walk_tasks
from aksha.runtime.definitions.types import Agent, Extension, Projection
from aksha.runtime.definitions.validate import (
    api_refusals,
    cross_agent_refusals,
    name_refusals,
    validate_agent,
)
from aksha.runtime.definitions.versions import API_VERSION
from aksha.runtime.definitions.views import view_specs, views_folder_refusals
from aksha.runtime.events.catalogue import Catalogue, EventTypeSpec
from aksha.runtime.models.types import ModelAlias
from aksha.runtime.tools.checks import spec_refusals
from aksha.runtime.tools.loader_added import LOADER_ADDED_DECLS, LOADER_ADDED_TOOLS
from aksha.runtime.tools.registry import ToolRegistry
from aksha.runtime.tools.types import ToolDecl, ToolSpec, ToolUse
from aksha.runtime.views import ViewSpec


@dataclass(frozen=True)
class LoadedExtension:
    """An extension that passed every check, with its contributions under their full names."""

    ext: Extension
    folder: Path
    file_hashes: FileHashes
    tools: Mapping[str, ToolDecl] = field(default_factory=dict)
    kinds: Mapping[str, ArtifactKind] = field(default_factory=dict)
    relations: Mapping[str, RelationKind] = field(default_factory=dict)
    projections: Mapping[str, Projection] = field(default_factory=dict)
    event_types: tuple[EventTypeSpec, ...] = ()
    imports: tuple[ImportPin, ...] = ()
    """What the extension imports from outside its folder, pinned (ADR-P20 B10)."""
    views: Mapping[str, ViewSpec] = field(default_factory=dict)
    """The view specs its kinds name, by full kind name (ADR-P33 V1)."""


@dataclass(frozen=True)
class LoadedDefinition:
    """An agent definition that passed every check: what a run is started from.

    ``tools`` is keyed by the name a Task uses (an own tool's local name, ``ext.tool`` for
    a contributed one) and holds the tools the agent lists, loader-added tools aside, with
    any ``ToolUse`` retry and timeout overrides applied.
    ``registry`` is the ADR-P10 tool registry built from them, reserved tools included; its
    hash is part of ``definition_hash``. Every other mapping is keyed by full name.
    """

    agent: Agent
    module: str
    folder: Path
    extensions: tuple[LoadedExtension, ...]
    tools: Mapping[str, ToolDecl]
    registry: ToolRegistry
    kinds: Mapping[str, ArtifactKind]
    relations: Mapping[str, RelationKind]
    projections: Mapping[str, Projection]
    model_aliases: Mapping[str, ModelAlias]
    definition_hash: str
    file_hashes: FileHashes
    shared: tuple[SharedAgent, ...] = ()
    """The other agents' packages this agent imports, each hashed into its definition."""
    views: Mapping[str, ViewSpec] = field(default_factory=dict)
    """The view specs of its own and its extensions' kinds, by full kind name (ADR-P33 V1).
    Read from ``views/``, which the definition hash leaves out."""
    subagents: tuple[Subagent, ...] = ()
    """The subagents its ``agent.py`` exports as ``SUBAGENTS`` (ADR-P32 stage 9), checked.
    Hashed through the folder's files and the registry's ``spawn_subagent``."""


def with_context_policy(loaded: LoadedDefinition, policy: ContextPolicy) -> LoadedDefinition:
    """``loaded`` with its agent's context policy replaced, and the definition hash recomputed.

    The context policy is in the definition hash (ADR-P08 D9), so a run under the new policy
    is a run of another definition: an eval arm that changes it is never pooled with runs of
    the shipped one, and a session started under one never resumes under the other.
    """
    agent = replace(loaded.agent, context_policy=policy)
    new_hash = definition_hash(loaded.folder, loaded.extensions, API_VERSION,
                             tools_hash=loaded.registry.canonical_hash(),
                             context_hash=policy_hash(policy),
                             invalidation=agent.invalidation,
                             invalidation_keys=agent.invalidation_keys,
                             controller=agent.controller,
                             shared=loaded.shared)  # fmt: skip
    return replace(loaded, agent=agent, definition_hash=new_hash)


def discover(agent_paths: Sequence[Path], extension_paths: Sequence[Path]) -> tuple[Path, ...]:
    """Every extension folder, then every agent folder (one holding ``agent.py``), each sorted."""
    extensions = sorted(
        (
            p
            for root in extension_paths
            if root.is_dir()
            for p in root.iterdir()
            if p.is_dir() and (p / "__init__.py").is_file()
        ),
        key=lambda p: (p.name, str(p)),
    )
    agents = sorted(
        (
            p
            for root in agent_paths
            if root.is_dir()
            for p in root.iterdir()
            if p.is_dir() and (p / "agent.py").is_file()
        ),
        key=lambda p: (p.name, str(p)),
    )
    return (*extensions, *agents)


def load_extensions(
    names: Iterable[str], search: Sequence[Path], *, catalogue: Catalogue | None = None
) -> tuple[LoadedExtension, ...]:
    """Load each named extension from the first search path that has it. Raises ``LoadError``.

    With ``catalogue``, each extension's event types are checked against it and, once all
    load, registered in it.
    """
    loaded, refusals = _load_named(names, search, catalogue)
    if refusals:
        raise LoadError(tuple(refusals))
    if catalogue is not None:
        _register_event_types(loaded, catalogue)
    return loaded


def load_agents(
    paths: Sequence[Path], search: Sequence[Path], *, catalogue: Catalogue | None = None
) -> tuple[LoadedDefinition, ...]:
    """Load, check and hash every agent folder in ``paths``; raise ``LoadError`` on a refusal.

    Writes no event: it runs before any ``run.started``. With ``catalogue``, the event
    types of every extension loaded are registered in it once everything loads.
    """
    refusals: list[LoadRefusal] = []
    found: list[tuple[Agent, str, Path, tuple[LoadedExtension, ...]]] = []
    shared_of: dict[str, tuple[SharedAgent, ...]] = {}
    subagents_of: dict[str, tuple[Subagent, ...]] = {}
    seen: set[str] = set()
    for folder in sorted(paths, key=lambda p: (p.name, str(p))):
        module = f"{folder.name}/agent.py"
        agent, problems, shared_of[module] = _import_agent(folder, module)
        declared = _exported(folder, SUBAGENTS) if agent is not None else None
        refusals += problems
        if agent is None:
            continue
        if agent.name in seen:
            out = Refusals(module)
            out.add("name", "duplicate_name", f"another loaded agent is named {agent.name!r}")
            refusals += out.items
            continue
        seen.add(agent.name)
        present = [n for n in agent.extensions if _find(n, search) is not None]
        exts, problems = _load_named(present, search, catalogue)
        if problems:
            refusals += problems
            continue
        problems = validate_agent(agent, module=module, extensions=exts)
        problems += _file_refusals(agent, folder, module)
        problems += _views(agent, folder, shared_of[module], module)[1]
        problems += views_folder_refusals(folder, module, agent)
        for s in shared_of[module]:
            problems += views_folder_refusals(s.folder, module)
        problems += merge_refusals(agent, module, exts)
        subagents_of[module], refused = read_subagents(
            declared, agent, module=module, folder=folder, specs=_listed_specs(agent, exts)
        )
        problems += refused
        refusals += problems
        if not problems:
            found.append((agent, module, folder, exts))
    every_ext = {e.ext.name for *_, exts in found for e in exts}
    for agent, module, *_ in found:
        if agent.name in every_ext:
            out = Refusals(module)
            message = (
                f"agent {agent.name!r} has the name of a loaded extension; names share one space"
            )
            out.add("name", "namespace_collision", message)
            refusals += out.items
    every_kind = [qualify(a.name, k.name) for a, *_ in found for k in a.artifacts]
    every_kind += [k for *_, exts in found for e in exts for k in e.kinds]
    refusals += cross_agent_refusals([(a, m) for a, m, *_ in found], every_kind)
    refusals += _collection_refusals(found)
    if refusals:
        raise LoadError(tuple(refusals))
    definitions = tuple(
        _definition(a, m, f, exts, shared_of[m], subagents_of[m]) for a, m, f, exts in found
    )
    if catalogue is not None:
        _register_event_types([e for d in definitions for e in d.extensions], catalogue)
    return definitions


def _load_named(
    names: Iterable[str], search: Sequence[Path], catalogue: Catalogue | None
) -> tuple[tuple[LoadedExtension, ...], list[LoadRefusal]]:
    """Each named extension and the refusals found loading them, in sorted order."""
    loaded: list[LoadedExtension] = []
    refusals: list[LoadRefusal] = []
    for name in sorted(set(names)):
        folder = _find(name, search)
        if folder is None:
            out = Refusals(name)
            out.add("extensions", "extension_not_found", f"no folder {name!r} on the search path")
            refusals += out.items
            continue
        one, problems = _load_extension(name, folder, catalogue)
        refusals += problems
        if one is not None and not problems:
            loaded.append(one)
    return tuple(loaded), refusals


def _collection_refusals(
    found: Sequence[tuple[Agent, str, Path, tuple[LoadedExtension, ...]]],
) -> list[LoadRefusal]:
    """A collection that two differently named versioned sources declare.

    A recorded read names a record by its ID alone (``notes/N-0004``), and the collection,
    its first segment, says which source holds it: source moves are matched to reads that
    way (ADR-P05 D6), and so is the edit-time check's evidence (decision 38). Two sources
    serving one collection would make a read of one count as a read of the other, so the
    loader refuses it. An agent's own sources go by their name, an extension's by its full
    name, as the composition root serves them; one name declared twice is one source.
    """
    owner_of: dict[str, str] = {}
    refusals: list[LoadRefusal] = []
    for agent, module, _, exts in found:
        out = Refusals(module)
        named = [(s.name, s) for s in agent.sources]
        named += [(qualify(e.ext.name, s.name), s) for e in exts for s in e.ext.sources]
        for name, spec in named:
            for collection in spec.collections:
                held = owner_of.setdefault(collection, name)
                if held != name:
                    message = (
                        f"source {name!r} declares collection {collection!r}, which source "
                        f"{held!r} already serves; one source serves each collection"
                    )
                    out.add("sources", "collection_served_twice", message)
        refusals += out.items
    return refusals


def _register_event_types(extensions: Iterable[LoadedExtension], catalogue: Catalogue) -> None:
    """Register every loaded extension's event types; already checked, so none is refused."""
    for e in extensions:
        for spec in e.event_types:
            catalogue.register_extension(spec, extension=e.ext.name)


def _find(name: str, search: Sequence[Path]) -> Path | None:
    for root in search:
        if (root / name / "__init__.py").is_file():
            return root / name
    return None


def _scan(folder: Path, findings: Iterable[SourceFinding]) -> list[LoadRefusal]:
    """Source findings as refusals, each naming the file it is in."""
    field_of = {"import_outside_api": "imports", "stop_policy_class": "classes",
                "network_import": "imports", "import_unpinned": "imports"}  # fmt: skip
    refusals: list[LoadRefusal] = []
    for s in findings:
        out = Refusals(f"{folder.name}/{s.file}")
        out.add(field_of[s.code], s.code, f"line {s.line}: {s.message}")
        refusals += out.items
    return refusals


def _load_extension(
    name: str, folder: Path, catalogue: Catalogue | None
) -> tuple[LoadedExtension | None, list[LoadRefusal]]:
    out = Refusals(f"{name}/__init__.py")
    out.items += _scan(folder, scan_sources(folder))  # an extension imports no other extension
    pins, unpinned = pin_imports(external_imports(folder), folder)
    out.items += _scan(folder, unpinned)
    try:
        value = import_value(folder, f"_aksha_extension_{name}", None, "EXTENSION")
    except Exception as exc:  # any error in the extension's own code is a refusal
        out.add("__init__.py", "extension_import_failed", f"{type(exc).__name__}: {exc}")
        return None, out.items
    if not isinstance(value, Extension):
        out.add("EXTENSION", "no_extension_value", "define EXTENSION = Extension(...)")
        return None, out.items
    if value.name != name:
        out.add("name", "extension_name_mismatch", f"named {value.name!r}, folder {name!r}")
    out.items += api_refusals(out.module, value.requires_api)
    for label in CONTRIBUTIONS:
        names = [local_name(item) for item in getattr(value, label)]
        out.items += name_refusals(out.module, label, names)
    for tool in value.tools:
        if tool.spec.name in LOADER_ADDED_TOOLS:
            out.add("tools", "name_invalid", f"{tool.spec.name!r} is a loader-added tool name")
        full = qualify(name, tool.spec.name)
        out.items += spec_refusals(full, tool, declarer=name, module=out.module)
    event_type_refusals(name, value.event_types, catalogue, out)
    views, refused = view_specs(value.artifacts, name, [folder], out.module)
    out.items += refused
    out.items += views_folder_refusals(folder, out.module)
    return LoadedExtension(
        ext=value,
        folder=folder,
        file_hashes=file_hashes(folder),
        tools=MappingProxyType({qualify(name, t.spec.name): t for t in value.tools}),
        kinds=MappingProxyType({qualify(name, k.name): k for k in value.artifacts}),
        relations=MappingProxyType({qualify(name, r.name): r for r in value.relations}),
        projections=MappingProxyType({qualify(name, p.name): p for p in value.projections}),
        event_types=tuple(value.event_types),
        imports=pins,
        views=views,
    ), out.items


def _import_agent(
    folder: Path, module: str
) -> tuple[Agent | None, list[LoadRefusal], tuple[SharedAgent, ...]]:
    out = Refusals(module)
    findings = scan_sources(folder)
    shared, refused, handled = _shared_agents(folder, findings)
    out.items += refused
    try:
        value = import_value(folder, f"_aksha_agent_{folder.name}", "agent", "AGENT")
    except Exception as exc:  # any error in the agent's own code is a refusal
        out.items += _scan(folder, findings)
        out.add("agent.py", "agent_import_failed", f"{type(exc).__name__}: {exc}")
        return None, out.items, shared
    named = set(value.extensions) if isinstance(value, Agent) else set()
    # An absolute import of the agent's own name stays refused: it resolves through the
    # installed package, which need not be this folder, so the hash would not cover it.
    kept = [
        f for f in findings if f.named_extension() not in named and f.named_agent() not in handled
    ]
    out.items += _scan(folder, kept)
    _, unpinned = pin_imports(external_imports(folder), folder)
    out.items += _scan(folder, unpinned)
    if not isinstance(value, Agent):
        out.add("AGENT", "no_agent_value", "agent.py must define AGENT = Agent(...)")
        return None, out.items, shared
    if value.name != folder.name:
        out.add("name", "agent_name_mismatch", f"named {value.name!r}, folder {folder.name!r}")
        return None, out.items, shared
    return value, out.items, shared


def _exported(folder: Path, attr: str) -> object | None:
    """``attr`` of the ``agent.py`` :func:`_import_agent` just imported, or None.

    Read from the module already imported, so the folder's code runs once per load.
    """
    module = sys.modules.get(f"_aksha_agent_{folder.name}.agent")
    return getattr(module, attr, None)


def _listed_specs(agent: Agent, exts: Sequence[LoadedExtension]) -> Mapping[str, ToolSpec]:
    """The spec of every tool ``agent`` lists, by the name a Task uses it under."""
    contributed = {n: d for e in exts for n, d in e.tools.items()}
    out: dict[str, ToolSpec] = {}
    for entry in agent.tools:
        if isinstance(entry, ToolDecl):
            out[entry.spec.name] = entry.spec
        elif isinstance(entry, ToolUse):
            decl = contributed.get(entry.tool) or LOADER_ADDED_DECLS.get(entry.tool)
            if decl is not None:
                out[entry.tool] = decl.spec
    return out


def _agent_package(name: str) -> Path | None:
    """The folder ``aksha.agents.<name>`` imports from, when it is an agent folder."""
    try:
        spec = importlib.util.find_spec(f"aksha.agents.{name}")
    except (ImportError, ValueError):
        return None
    locations = list(spec.submodule_search_locations or ()) if spec is not None else []
    if len(locations) != 1:
        return None
    found = Path(locations[0])
    return found if (found / "agent.py").is_file() else None


def _shared_agents(
    folder: Path, findings: Sequence[SourceFinding]
) -> tuple[tuple[SharedAgent, ...], list[LoadRefusal], set[str]]:
    """The other agents' packages ``folder`` imports, refusals, and the names judged here.

    The names are those of both the allowed and the refused packages: their imports are
    judged here, not by the source scan.

    An agent may build on another agent's modules (a sibling folder that runs the same work
    under another controller, ADR-P32 stage 13). The imported package must be an agent
    folder, and it may import no other agent, so its own files are all the hash must add.
    Its files and pins enter the importing agent's definition hash (``SharedAgent``), so an
    edit there moves this agent's hash too. An import that resolves to no agent folder
    stays refused ``import_outside_api`` by the source scan. The imported folder's own
    imports are checked when it loads as an agent; here only its agent imports are read.
    """
    shared: list[SharedAgent] = []
    refusals: list[LoadRefusal] = []
    handled: set[str] = set()
    names = sorted({n for f in findings if (n := f.named_agent()) and n != folder.name})
    for name in names:
        base = _agent_package(name)
        if base is None or base.resolve() == folder.resolve():
            continue
        handled.add(name)
        chained = sorted({n for f in scan_sources(base) if (n := f.named_agent()) and n != name})
        if chained:
            out = Refusals(f"{folder.name}/agent.py")
            message = (
                f"imports agent {name!r}, which imports agent(s) {chained}; an agent builds "
                "on one level of another agent's modules"
            )
            out.add("imports", "agent_import_chained", message)
            refusals += out.items
            continue
        shared.append(SharedAgent(name, base, file_hashes(base), import_pins(base)))
    return tuple(shared), refusals, handled


def _inside(folder: Path, rel: str) -> bool:
    return (folder / rel).resolve().is_relative_to(folder.resolve())


def _file_refusals(agent: Agent, folder: Path, module: str) -> list[LoadRefusal]:
    """Prompt files that are missing or outside the folder; source roots inside it (S3)."""
    out = Refusals(module)
    prompts: list[tuple[str | None, str, str]] = [(None, "instructions", agent.instructions)]
    prompts += [(path, "brief", t.brief) for path, t in walk_tasks(agent.tasks) if t.brief]
    for task, label, rel in prompts:
        if not (_inside(folder, rel) and (folder / rel).is_file()):
            out.add(label, "prompt_missing", f"{rel!r} is not a file in the agent folder", task)
    for source in agent.sources:
        if source.root is not None and _inside(folder, source.root):
            message = (
                f"source {source.name!r}: root {source.root!r} is inside the agent folder, so "
                "every edit would change the definition hash; keep fixtures outside"
            )
            out.add("sources", "source_root_inside_agent", message)
    return out.items


def _views(
    agent: Agent, folder: Path, shared: Sequence[SharedAgent], module: str
) -> tuple[Mapping[str, ViewSpec], list[LoadRefusal]]:
    """The agent's own kinds' views: in its folder, else in a folder it builds on."""
    return view_specs(agent.artifacts, agent.name, [folder, *(s.folder for s in shared)], module)


def _definition(
    agent: Agent,
    module: str,
    folder: Path,
    exts: tuple[LoadedExtension, ...],
    shared: tuple[SharedAgent, ...] = (),
    subagents: tuple[Subagent, ...] = (),
) -> LoadedDefinition:
    out = Refusals(module)
    kinds, relations, projections = own_and_contributed(agent, exts, out)
    assert not out.items, "merge refusals are checked before a definition is built"
    registry = ToolRegistry.build(agent, exts, subagents)
    return LoadedDefinition(
        agent=agent,
        module=module,
        folder=folder,
        extensions=exts,
        tools=registry.listed(),
        registry=registry,
        kinds=MappingProxyType(kinds),
        relations=MappingProxyType(relations),
        projections=MappingProxyType(projections),
        model_aliases=MappingProxyType(
            {qualify(agent.name, a.name): a for a in agent.model_aliases}
        ),
        definition_hash=definition_hash(
            folder,
            exts,
            API_VERSION,
            tools_hash=registry.canonical_hash(),
            context_hash=policy_hash(agent.context_policy),
            invalidation=agent.invalidation,
            invalidation_keys=agent.invalidation_keys,
            controller=agent.controller,
            shared=shared,
        ),
        file_hashes=file_hashes(folder),
        shared=shared,
        views=MappingProxyType(
            {
                **{k: v for e in exts for k, v in e.views.items()},
                **_views(agent, folder, shared, module)[0],
            }
        ),
        subagents=subagents,
    )
