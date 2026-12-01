"""The agent definition version hash, and the fields it puts on ``run.started`` (D7).

The hash is SHA-256 over the canonical list of (relative path, file hash) for every file
in the agent folder except ``tests/``, the view specs in ``views/`` (ADR-P33 V7, the only
files the loader lets that folder hold) and bytecode, each imported
extension's name, version and file hashes, each other agent's package it imports (its name and file
hashes, ADR-P32 stage 13), the tool registry's canonical hash (ADR-P10 D4) and
``API_VERSION``. File hashes are used, never only version
strings, because a version string can stay the same while the code changes. A run never
resumes under a different hash.

A module imported from outside the folders is pinned by its installed distribution's name
and version, or as absent, and the pins enter the hash; one the hash cannot cover is
refused by the loader (``imports.py``, ADR-P20 B10).
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from aksha.runtime.canonical import sha256_hex
from aksha.runtime.definitions.imports import ImportPin, external_imports, pin_imports
from aksha.runtime.definitions.versions import API_VERSION

if TYPE_CHECKING:
    from aksha.runtime.definitions.loader import LoadedDefinition, LoadedExtension

FileHashes = tuple[tuple[str, str], ...]
"""(relative POSIX path, hex SHA-256 of the bytes), sorted by path."""

_SKIPPED_DIRS = frozenset({"tests", "__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache"})
_VIEWS = "views"
"""The top-level folder of view specs (ADR-P33 V7). Only its ``.json`` files are left out:
the loader refuses any other file there (``views_folder_invalid``), and one that slipped
past would still be hashed."""


@dataclass(frozen=True)
class SharedAgent:
    """Another agent's package an agent imports (``loader._shared_agents``, ADR-P32 stage 13).

    Its files and its import pins enter the importing agent's definition hash, so an edit
    to the shared modules is a new definition of every agent that imports them.
    """

    name: str
    folder: Path
    file_hashes: FileHashes
    imports: tuple[tuple[str, str], ...] = ()


def file_hashes(folder: Path) -> FileHashes:
    """Hash every file under ``folder``, skipping top-level ``tests/``, view specs and caches."""
    out: list[tuple[str, str]] = []
    for path in sorted(folder.rglob("*")):
        rel = path.relative_to(folder)
        if not path.is_file() or path.suffix == ".pyc":
            continue
        if rel.parts[0] == _VIEWS and path.suffix == ".json":
            continue
        if rel.parts[0] == "tests" or any(p in _SKIPPED_DIRS - {"tests"} for p in rel.parts):
            continue
        out.append((rel.as_posix(), hashlib.sha256(path.read_bytes()).hexdigest()))
    return tuple(out)


def import_pins(folder: Path) -> tuple[ImportPin, ...]:
    """The pins of what ``folder``'s sources import from outside it (refusals dropped)."""
    pins, _ = pin_imports(external_imports(folder), folder)
    return pins


def tree_hash(hashes: FileHashes) -> str:
    """``sha256:<hex>`` over a list of file hashes."""
    return "sha256:" + sha256_hex([list(pair) for pair in hashes])


def definition_hash(
    folder: Path,
    extensions: Sequence[LoadedExtension],
    api_version: str,
    *,
    tools_hash: str,
    context_hash: str | None = None,
    invalidation: str | None = None,
    invalidation_keys: str | None = None,
    controller: str | None = None,
    shared: Sequence[SharedAgent] = (),
) -> str:
    """The agent definition version hash of the agent in ``folder`` (``sha256:<64 hex>``).

    ``tools_hash`` is ``ToolRegistry.canonical_hash()``, so a changed tool set or schema
    changes the hash even where file hashes alone would not show it. ``context_hash`` is
    ``context.policy.policy_hash`` of the agent's context policy (ADR-P08 D9): it carries
    the runtime's ``CONTEXT_POLICY_VERSION``, which no file of the agent shows.
    ``invalidation`` is the agent's resolved invalidation mode (decision 38): a definition
    that declares none gets the runtime's default, which no file of the agent shows either.
    ``invalidation_keys`` (ADR-P05 M2) is hashed only when it is not the default ``reads``,
    so a definition written before the setting keeps its hash.
    ``controller`` (ADR-P32 D16) is hashed only when it is not the permanent default
    ``workflow``, for the same reason: every definition that names no controller, or names
    ``workflow``, keeps its hash, and a log never resumes under another controller.
    ``shared`` are the other agents' packages the agent imports (ADR-P32 stage 13): their
    files and pins are hashed only when there are some, so every earlier hash stays equal.
    """

    def extension(e: LoadedExtension) -> dict[str, Any]:
        entry: dict[str, Any] = {
            "name": e.ext.name,
            "version": e.ext.version,
            "files": [list(p) for p in e.file_hashes],
        }
        if e.imports:  # added only when there are some, so earlier hashes stay equal
            entry["imports"] = [list(p) for p in e.imports]
        return entry

    material: dict[str, Any] = {
        "agent": [list(pair) for pair in file_hashes(folder)],
        "extensions": [extension(e) for e in sorted(extensions, key=lambda e: e.ext.name)],
        "tools": tools_hash,
        "context": context_hash,
        "api_version": api_version,
    }
    if invalidation is not None:
        material["invalidation"] = invalidation
    if invalidation_keys is not None and invalidation_keys != "reads":
        material["invalidation_keys"] = invalidation_keys
    if controller is not None and controller != "workflow":
        material["controller"] = controller
    if shared:
        material["agents"] = [
            {"name": a.name, "files": [list(p) for p in a.file_hashes],
             "imports": [list(p) for p in a.imports]}
            for a in sorted(shared, key=lambda a: a.name)
        ]  # fmt: skip
    pins = import_pins(folder)
    if pins:
        material["imports"] = [list(p) for p in pins]
    return "sha256:" + sha256_hex(material)


def run_started_fields(
    loaded: LoadedDefinition, *, runtime_commit: str, dirty: bool
) -> Mapping[str, Any]:
    """The fields D7 adds to ``run.started``; the composition root reads the commit.

    ``invalidation`` is the agent's mode (decision 38), so every reader of the log derives
    what invalidation the run gets from the run's own facts.
    """
    fields: dict[str, Any] = {
        "definition_hash": loaded.definition_hash,
        "extension_versions": {
            e.ext.name: {"version": e.ext.version, "hash": tree_hash(e.file_hashes)}
            for e in loaded.extensions
        },
        "api_version": API_VERSION,
        "runtime_commit": runtime_commit,
        "dirty": dirty,
        "invalidation": loaded.agent.invalidation,
        "invalidation_keys": loaded.agent.invalidation_keys,
    }
    if loaded.agent.reuse == "off":
        fields["reuse"] = "off"  # ADR-P04 R1; a run that records none reuses
    return fields


def resume_refusal(recorded: str | None, loaded: str) -> str | None:
    """``definition_changed`` when a run recorded a different hash (or none); else None."""
    return None if recorded == loaded else "definition_changed"
