"""The view spec's fixed schema and template grammar: what the loader refuses (ADR-P33 V1)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from aksha.runtime.views import spec_refusals

ROOT = Path(__file__).resolve().parents[4]
MATRIX = ROOT / "src" / "aksha" / "agents" / "research" / "views" / "matrix.json"


def test_the_shipped_matrix_spec_is_valid() -> None:
    assert spec_refusals(json.loads(MATRIX.read_text("utf-8"))) == ()


@pytest.mark.parametrize(
    "spec,needle",
    [
        ([], "a view spec is a JSON object"),
        ({"title": "x"}, "'blocks' is a required property"),
        ({"blocks": [], "script": "alert(1)"}, "Additional properties"),
        ({"blocks": [{"$eval": "1+1"}]}, "unknown operator '$eval'"),
        ({"blocks": [{"$path": "/a", "$each": "/b"}]}, "one operator per binding"),
        ({"blocks": [{"type": "iframe"}]}, "unknown block or inline type 'iframe'"),
        ({"blocks": [{"type": "paragraph", "text": {"$path": "rows"}}]}, "is not a JSON pointer"),
        ({"blocks": [{"$path": "/a", "$fmt": "eval"}]}, "unknown formatter 'eval'"),
        ({"blocks": [{"$path": "/a", "$fmt": ["count", "upper"]}]}, "unknown formatter 'upper'"),
        ({"blocks": [{"$path": "/a", "do": {}}]}, "$path takes"),
        ({"blocks": [{"$if": {"matches": "/a"}, "then": {}}]}, "a condition is one of"),
        ({"blocks": [{"$if": {"eq": "/a"}}]}, "takes [source, value]"),
        ({"blocks": [{"$read": {"path": "/x"}}]}, "$read names a kind"),
        ({"blocks": [{"$read": {"kind": "scope", "url": "http://x"}}]}, "not 'url'"),
        ({"blocks": [{"$group": "/f", "by": "/id"}]}, "prefix_map"),
        ({"blocks": [{"$each": "/f", "sort_by": "count"}]}, "not a JSON pointer"),
        ({"blocks": [{"$each": "/f", "order": "random"}]}, "asc or desc"),
        ({"blocks": [{"$key": "x"}]}, "takes true"),
        ({"blocks": [{"$first": []}]}, "takes a list of sources"),
        ({"blocks": [{"$concat": "/a"}]}, "takes a list"),
    ],
)
def test_a_spec_outside_the_grammar_is_refused(spec: Any, needle: str) -> None:
    problems = spec_refusals(spec)
    assert problems, spec
    assert any(needle in p for p in problems), problems


def test_a_refusal_names_where_it_is() -> None:
    spec = {
        "blocks": [{"type": "table", "rows": {"$each": "#/rows", "do": {"$fmt": "x", "$path": ""}}}]
    }
    (problem,) = spec_refusals(spec)
    assert problem.startswith("blocks/0/rows/do/$fmt:")
