"""The expander is total: no content, however drifted, makes it raise (review of #139).

Every node of both matrix runs' content (the fake run and the GPT-6.2 Sol live run) is
replaced, one at a time, by each odd value below; the expander must return a document whose
every typed object the shell can render (``FIELDS``, the same vocabulary as the web's
``types.ts``). The resolved profiles are drifted the same way, through the resolver.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from aksha.runtime.views import expand
from aksha.runtime.views.spec import BLOCK_TYPES, FIELDS, OTHER_FIELDS

ROOT = Path(__file__).resolve().parents[4]
FIXTURES = ROOT / "web" / "src" / "test" / "fixtures" / "artifacts"
SPEC = json.loads(
    (ROOT / "src" / "aksha" / "agents" / "research" / "views" / "matrix.json").read_text("utf-8")
)
REF = "research.profile/x@v1"

ODD: list[Any] = [
    None, 0, -1, 3.5, True, False, "", "<b>x</b>", [], [None, 1], {}, {"a": [1, {"b": None}]},
    {"cite": {"artifact": 5, "path": "/x"}}, {"cite": {"artifact": REF, "path": 7}},
    {"cite": {"artifact": REF, "path": "/loop"}}, {"unknown": 3}, {"question": 1, "reason": []},
    {"value": {"nested": True}, "cite": "not a cite", "label": 4},
]  # fmt: skip


def _paths(v: Any, p: tuple[Any, ...] = ()) -> Iterator[tuple[Any, ...]]:
    yield p
    if isinstance(v, dict):
        for k, x in v.items():
            yield from _paths(x, (*p, k))
    elif isinstance(v, list):
        for i, x in enumerate(v):
            yield from _paths(x, (*p, i))


def _set(root: Any, path: tuple[Any, ...], value: Any) -> Any:
    if not path:
        return value
    out = copy.deepcopy(root)
    cur = out
    for k in path[:-1]:
        cur = cur[k]
    cur[path[-1]] = value
    return out


def renderable(x: Any, top: bool = True) -> None:
    """Every typed object is one the shell renders, with the fields it needs."""
    if isinstance(x, list):
        for i in x:
            renderable(i, False)
        return
    if not isinstance(x, dict):
        return
    kind = x.get("type")
    if top:
        assert kind in BLOCK_TYPES or kind == OTHER_FIELDS, x
    if isinstance(kind, str) and kind in FIELDS:
        assert set(x) - {"type"} <= set(FIELDS[kind]), x
        for k, needed in FIELDS[kind].items():
            assert not needed or k in x, (kind, k, x)
        if kind in ("text", "pill"):
            assert isinstance(x["text"], str), x
        if kind == "ref":
            assert isinstance(x["ref"], str) and isinstance(x.get("label", ""), str), x
    for v in x.values():
        renderable(v, False)


def _matrix(group: str) -> tuple[Any, dict[str, Any]]:
    arts = {}
    for f in (FIXTURES / group).glob("*.json"):
        d = json.loads(f.read_text("utf-8"))
        arts[d["ref"]] = d["content"]
    (matrix,) = [c for r, c in arts.items() if r.startswith("research.matrix")]
    return matrix, arts


@pytest.mark.parametrize("group", ["fake-research", "live-research"])
def test_drifted_matrix_content_never_raises(group: str) -> None:
    matrix, arts = _matrix(group)
    arts = {**arts, REF: {"loop": {"cite": {"artifact": REF, "path": "/loop"}}}}
    cases = 0
    for path in _paths(matrix):
        for odd in ODD:
            doc = expand(SPEC, _set(matrix, path, odd), resolve=arts.get, today="2026-12-01")
            renderable(doc.blocks)
            json.dumps(doc.blocks)
            cases += 1
    assert cases > 1000


@pytest.mark.parametrize("group", ["live-research"])
def test_drifted_profiles_behind_the_pointers_never_raise(group: str) -> None:
    matrix, arts = _matrix(group)
    profile = "research.profile/corvane-group@v1"
    for path in _paths(arts[profile]):
        for odd in ODD:
            drifted = {**arts, profile: _set(arts[profile], path, odd)}
            renderable(expand(SPEC, matrix, resolve=drifted.get).blocks)


def test_the_content_itself_may_be_any_value() -> None:
    for odd in ODD:
        doc = expand(SPEC, odd)
        renderable(doc.blocks)
