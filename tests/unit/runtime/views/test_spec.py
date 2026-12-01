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


def p(value: Any) -> dict[str, Any]:
    """A spec with ``value`` where a paragraph's text goes."""
    return {"blocks": [{"type": "paragraph", "text": [{"type": "text", "text": value}]}]}


@pytest.mark.parametrize(
    "spec,needle",
    [
        ([], "a view spec is a JSON object"),
        ({"title": "x"}, "'blocks' is a required property"),
        ({"blocks": [], "script": "alert(1)"}, "Additional properties"),
        ({"blocks": [], "labels": {"x": 3}}, "is not of type 'string'"),
        (p({"$eval": "1+1"}), "unknown operator '$eval'"),
        (p({"$path": "/a", "$each": "/b"}), "one operator per binding"),
        ({"blocks": [{"type": "iframe"}]}, "not type 'iframe'"),
        (p([{"type": "iframe"}]), "unknown block or inline type 'iframe'"),
        (p({"$path": "rows"}), "is not a JSON pointer"),
        (p({"$path": "/a", "$fmt": "eval"}), "unknown formatter 'eval'"),
        (p({"$path": "/a", "$fmt": ["count", "upper"]}), "unknown formatter 'upper'"),
        (p({"$path": "/a", "do": {}}), "$path takes"),
        (p({"$path": "/a", "by": "/x"}), "only with $fmt sort_by"),
        (p({"$path": "/a", "$fmt": "sort_by", "by": "count"}), "is not a JSON pointer"),
        (
            {"blocks": [{"$if": {"matches": "/a"}, "then": {"type": "raw_hint", "pointer": ""}}]},
            "a condition is one of",
        ),
        ({"blocks": [{"$if": {"eq": "/a"}}]}, "takes [source, value]"),
        (p({"$read": {"path": "/x"}}), "$read names a kind"),
        (p({"$read": {"kind": "scope", "url": "http://x"}}), "not 'url'"),
        (p({"$read": {"kind": "scope", "ref": "yes"}}), "ref: takes true"),
        (
            {"blocks": [{"$group": "/f", "by": "/id", "do": {"type": "raw_hint", "pointer": ""}}]},
            "prefix_map",
        ),
        (
            {"blocks": [{"$group": "/f", "by": "/id", "prefix_map": {}, "other": 3}]},
            "other: the title",
        ),
        ({"blocks": [{"$each": "/f", "sort_by": "count"}]}, "not a JSON pointer"),
        ({"blocks": [{"$each": "/f", "order": "random"}]}, "asc or desc"),
        (p({"$key": "x"}), "takes true"),
        (p({"$first": []}), "takes a list of sources"),
        ({"blocks": [{"$concat": "/a"}]}, "takes a list"),
        (p({"$join": ["a"], "sep": 1}), "sep: a string"),
        (p({"$inline": "/a", "stack": "yes"}), "stack: true or false"),
        # What the shell cannot render where a block goes (review of #139).
        ({"blocks": [{"foo": 1}]}, "no literal type"),
        ({"blocks": [{"type": "text", "text": "an inline run"}]}, "not type 'text'"),
        ({"blocks": [{"type": {"$path": "/t"}}]}, "no literal type"),
        (p([{"type": {"$path": "/t"}, "text": "x"}]), "a literal type, never a binding"),
        ({"blocks": [{"$path": "/x"}]}, "yields a value, not a block"),
        ({"blocks": [{"$each": "/rows", "do": {"$path": ""}}]}, "yields a value, not a block"),
        (
            {"blocks": [{"$if": {"exists": "/a"}, "then": {"type": "pill", "text": "x"}}]},
            "not type 'pill'",
        ),
        ({"blocks": [{"$concat": [[{"x": 1}]]}]}, "no literal type"),
        ({"blocks": [{"type": "paragraph", "text": [], "colour": "red"}]}, "has no field 'colour'"),
        ({"blocks": [{"type": "table", "columns": [], "rows": []}]}, "table needs 'narrow'"),
        (p([{"type": "pill"}]), "pill needs 'text'"),
    ],
)
def test_a_spec_outside_the_grammar_is_refused(spec: Any, needle: str) -> None:
    problems = spec_refusals(spec)
    assert problems, spec
    assert any(needle in p for p in problems), problems


def test_a_refusal_names_where_it_is() -> None:
    spec = {
        "blocks": [
            {
                "type": "table",
                "columns": [],
                "narrow": "scroll",
                "rows": {"$each": "#/rows", "do": {"$fmt": "x", "$path": ""}},
            }
        ]
    }
    (problem,) = spec_refusals(spec)
    assert problem.startswith("blocks/0/rows/do/$fmt:")
