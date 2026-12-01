"""Reading and checking the view specs a definition's kinds name (ADR-P33 V1).

A kind's ``view`` is a path under the declaring folder's ``views/``. The file is looked for
in the folder itself and then in each folder the agent builds on (another agent's package
it imports, ADR-P32 stage 13): an agent that reuses another's kinds reuses their views with
them. A path outside ``views/`` (which would put the view inside the definition hash), a
file that is not JSON, or a spec :func:`spec_refusals` refuses is ``view_invalid``; a path
found in none of the folders is ``view_missing``. Both stop the load, like any refusal.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Any

from aksha.runtime.artifacts.types import ArtifactKind
from aksha.runtime.definitions.errors import LoadRefusal, Refusals
from aksha.runtime.definitions.names import qualify
from aksha.runtime.views import ViewSpec, spec_refusals

VIEWS_DIR = "views"


def _candidates(rel: str, folders: Sequence[Path]) -> Path | None:
    for folder in folders:
        path = folder / rel
        if path.resolve().is_relative_to((folder / VIEWS_DIR).resolve()) and path.is_file():
            return path
    return None


def view_specs(
    kinds: Iterable[ArtifactKind], namespace: str, folders: Sequence[Path], module: str
) -> tuple[Mapping[str, ViewSpec], list[LoadRefusal]]:
    """Each kind's spec by full kind name, and the refusals; a kind with no ``view`` has none."""
    out = Refusals(module)
    specs: dict[str, ViewSpec] = {}
    for kind in kinds:
        rel = kind.view
        if rel is None:
            continue
        where = f"kind {kind.name!r}: view {rel!r}"
        parts = PurePosixPath(rel).parts
        if (
            PurePosixPath(rel).is_absolute()
            or len(parts) < 2
            or parts[0] != VIEWS_DIR
            or ".." in parts
        ):
            message = (
                f"{where} is not a file under {VIEWS_DIR}/, which the definition hash leaves out"
            )
            out.add("artifacts", "view_invalid", message)
            continue
        path = _candidates(rel, folders)
        if path is None:
            out.add("artifacts", "view_missing", f"{where} is not a file in the agent folder")
            continue
        try:
            spec: Any = json.loads(path.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            out.add("artifacts", "view_invalid", f"{where} is not JSON: {exc}")
            continue
        problems = spec_refusals(spec)
        for p in problems:
            out.add("artifacts", "view_invalid", f"{where}: {p}")
        if not problems:
            specs[qualify(namespace, kind.name)] = MappingProxyType(spec)
    return MappingProxyType(specs), out.items
