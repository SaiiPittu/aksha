"""The view expander: each binding, artifact-cite resolution and the other_fields split."""

from __future__ import annotations

from typing import Any

from aksha.runtime.views import expand
from aksha.runtime.views.spec import spec_refusals


def blocks(template: list[Any], content: Any, **kw: Any) -> list[dict[str, Any]]:
    spec = {"title": "T", "blocks": template}
    assert spec_refusals(spec) == ()
    return [b for b in expand(spec, content, **kw).blocks if b["type"] != "other_fields"]


def para(text: Any) -> dict[str, Any]:
    return {"type": "paragraph", "text": [{"type": "text", "text": text}]}


def texts(bs: list[dict[str, Any]]) -> list[str]:
    return [b["text"][0]["text"] for b in bs]


# --- $path, $first, $fmt, defaults -----------------------------------------------------


def test_path_binds_a_pointer_and_fmt_formats_it() -> None:
    got = blocks([para({"$path": "/plan", "$fmt": "enum_label"})], {"plan": "not_located"})
    assert texts(got) == ["Not located"]


def test_a_missing_binding_drops_the_typed_object_or_takes_its_default() -> None:
    assert blocks([para({"$path": "/absent"})], {}) == []
    assert texts(blocks([para({"$path": "/absent", "default": "none"})], {})) == ["none"]


def test_first_takes_the_first_path_that_exists() -> None:
    template = [para({"$first": ["/statement", "/value"]})]
    assert texts(blocks(template, {"value": "fake shape"})) == ["fake shape"]
    assert texts(blocks(template, {"statement": "sol shape", "value": "x"})) == ["sol shape"]
    assert blocks(template, {"other": 1}) == []


def test_fmt_chains_in_order() -> None:
    got = blocks(
        [para({"$path": "/v", "$fmt": ["strip_html", "first_sentence"]})], {"v": "<b>A.</b> B."}
    )
    assert texts(got) == ["A."]


# --- $each, $key, $object ---------------------------------------------------------------


def test_each_repeats_per_item_with_paths_relative_to_the_item() -> None:
    content = {"rows": [{"n": "a"}, {"n": "b"}], "title": "x"}
    got = blocks([{"$each": "#/rows", "do": para({"$path": "/n"})}], content)
    assert texts(got) == ["a", "b"]


def test_each_where_and_sort_by() -> None:
    content = {"needs": [{"id": "a", "count": 2}, {"id": "b", "count": 9}, {"id": "c", "count": 0}]}
    template = [
        {
            "$each": "/needs",
            "where": {"truthy": "/count"},
            "sort_by": "/count",
            "order": "desc",
            "do": para({"$path": "/id"}),
        }
    ]
    assert texts(blocks(template, content)) == ["b", "a"]


def test_each_over_an_object_gives_each_key() -> None:
    content = {"cells": {"power": [1], "privacy": [2]}}
    got = blocks([{"$each": "/cells", "do": para({"$key": True, "$fmt": "humanize"})}], content)
    assert texts(got) == ["Power", "Privacy"]


def test_object_builds_a_map_from_an_object() -> None:
    content = {"cells": {"power": "PoE", "privacy": "thermal"}}
    (table,) = blocks(
        [
            {
                "type": "table",
                "columns": [{"id": "power", "label": "Power"}],
                "narrow": "scroll",
                "rows": [
                    {
                        "cells": {
                            "$object": "/cells",
                            "value": [{"type": "text", "text": {"$path": ""}}],
                        }
                    }
                ],
            }
        ],
        content,
    )
    assert table["rows"][0]["cells"] == {
        "power": [{"type": "text", "text": "PoE"}],
        "privacy": [{"type": "text", "text": "thermal"}],
    }


# --- $if --------------------------------------------------------------------------------


def test_if_shows_or_hides() -> None:
    template = [
        {
            "$if": {"any": [{"truthy": "/price_conflict"}, {"nonempty": "/conflicts"}]},
            "then": para("conflict"),
            "else": para("no conflict"),
        }
    ]
    assert texts(blocks(template, {"price_conflict": True})) == ["conflict"]
    assert texts(blocks(template, {"conflicts": [{}]})) == ["conflict"]
    assert texts(blocks(template, {"conflicts": [], "price_conflict": False})) == ["no conflict"]
    eq = [{"$if": {"eq": ["/status", "not_checked"]}, "then": para("not checked")}]
    assert texts(blocks(eq, {"status": "not_checked"})) == ["not checked"]
    assert blocks(eq, {"status": "complete"}) == []
    is_in = [{"$if": {"not": {"in": ["/plan", ["synthesis"]]}}, "then": para("comparison")}]
    assert texts(blocks(is_in, {"plan": "comparison"})) == ["comparison"]
    assert blocks(is_in, {"plan": "synthesis"}) == []
    both = [{"$if": {"all": [{"exists": "/a"}, {"exists": "/b"}]}, "then": para("both")}]
    assert blocks(both, {"a": 1}) == []
    assert blocks(both, {"a": 1, "b": None}) == []  # null reads as absent
    assert texts(blocks(both, {"a": 1, "b": 0})) == ["both"]


# --- $read ------------------------------------------------------------------------------


SCOPE = {
    "dimensions": [{"id": "power", "name": "Power"}, {"id": "battery_life", "name": "Battery life"}]
}


def reads(kind: str, key: str | None) -> tuple[str, Any] | None:
    if kind == "scope":
        return ("notes.scope@v2", SCOPE)
    if kind == "line" and key == "n1":
        return ("notes.line/n1@v3", {"x": 1})
    return None


def test_read_looks_up_a_value_in_a_recorded_read() -> None:
    template = [
        {
            "$each": "/cells",
            "do": para(
                {
                    "$read": {
                        "kind": "scope",
                        "path": "/dimensions",
                        "match": ["/id", {"$key": True}],
                        "get": "/name",
                    },
                    "default": {"$key": True},
                }
            ),
        }
    ]
    got = blocks(template, {"cells": {"battery_life": [], "price": []}}, reads=reads)
    assert texts(got) == ["Battery life", "price"]


def test_read_gives_the_ref_of_a_keyed_read() -> None:
    template = [
        {
            "$each": "/rows",
            "do": para({"$read": {"kind": "line", "key": {"$path": "/key"}, "ref": True}}),
        }
    ]
    got = blocks(template, {"rows": [{"key": "n1"}, {"key": "n2"}]}, reads=reads)
    assert texts(got) == ["notes.line/n1@v3"]


def test_a_read_that_was_not_recorded_is_absent() -> None:
    assert blocks([para({"$read": {"kind": "tests", "path": ""}})], {}, reads=reads) == []


# --- $group -----------------------------------------------------------------------------


def test_group_by_id_prefix_in_the_maps_order_then_the_rest() -> None:
    content = {
        "findings": [
            {"id": "need-1", "v": "n1"},
            {"id": "price-conflict-1", "v": "p1"},
            {"id": "odd-1", "v": "o1"},
            {"id": "need-2", "v": "n2"},
        ]
    }
    template = [
        {
            "$group": "/findings",
            "by": "/id",
            "other": "Other findings",
            "prefix_map": {
                "price-conflict": "Price conflicts",
                "need": "Customer needs",
                "same": "Same company",
            },
            "do": {
                "type": "section",
                "title": {"$path": "/title"},
                "count": {"$path": "/count"},
                "children": {"$each": "/items", "do": para({"$path": "/v"})},
            },
        }
    ]
    got = blocks(template, content)
    assert [(b["title"], b["count"], texts(b["children"])) for b in got] == [
        ("Price conflicts", 1, ["p1"]),
        ("Customer needs", 2, ["n1", "n2"]),
        ("Other findings", 1, ["o1"]),
    ]


def test_a_grouped_item_keeps_its_pointer_for_its_cite_number() -> None:
    content = {
        "findings": [{"id": "x-1"}, {"id": "need-1", "cite": {"span": "EX-1", "quote": "q"}}]
    }
    template = [
        {
            "$group": "/findings",
            "by": "/id",
            "prefix_map": {"need": "Needs"},
            "do": {"type": "list", "items": {"$each": "/items", "do": [{"$cite": "/cite"}]}},
        }
    ]
    (lst,) = blocks(
        template, content, citations={"/findings/1/cite": {"n": 4, "record_id": "web/a.example/p"}}
    )
    assert lst["items"][0][0]["n"] == 4
    assert lst["items"][0][0]["recordId"] == "web/a.example/p"


# --- $inline, $entries, $cite and artifact-cite resolution ------------------------------

PROFILE = {
    "prices": [
        {
            "value": "USD 199 per unit",
            "basis": "one-off",
            "label": "fact",
            "date": "2026-09-15",
            "cite": {"quote": "USD 199 per unit</td><td>one-off", "span": "EX-0171"},
        }
    ],
    "cells": {"battery": [{"unknown": {"question": "How long?", "reason": "not_located"}}]},
}
REF = "notes.profile/acme@v1"


def resolve(ref: str) -> Any:
    return PROFILE if ref == REF else None


def cell(value: Any, shape: dict[str, Any] | None = None, **kw: Any) -> list[dict[str, Any]]:
    (table,) = blocks(
        [
            {
                "type": "table",
                "columns": [{"id": "c", "label": "C"}],
                "narrow": "scroll",
                "rows": [{"cells": {"c": {"$inline": "/v", "stack": True, **(shape or {})}}}],
            }
        ],
        {"v": value},
        **kw,
    )
    cells: list[dict[str, Any]] = table["rows"][0]["cells"]["c"]
    return cells


def test_a_pointer_only_entry_is_resolved_against_the_version_it_names() -> None:
    runs = cell(
        [{"cite": {"artifact": REF, "path": "/prices/0"}}],
        resolve=resolve,
        citations={"/v/0/cite": {"n": 9}},
    )
    assert runs[0] == {"type": "text", "text": "USD 199 per unit"}
    assert {"type": "text", "text": "from profile", "muted": True} in runs
    chip = runs[-1]
    assert chip["form"] == "artifact" and chip["artifact"] == REF and chip["path"] == "/prices/0"
    assert chip["n"] == 9
    assert chip["quote"] == "USD 199 per unit one-off"  # markup stripped
    assert chip["highlight"] == "USD 199 per unit"
    assert not any(r.get("type") == "ref" for r in runs)


def test_a_resolved_unknown_stays_an_unknown_from_that_output() -> None:
    runs = cell([{"cite": {"artifact": REF, "path": "/cells/battery/0"}}], resolve=resolve)
    assert runs[0] == {"type": "pill", "text": "? How long?", "tone": "muted"}
    assert {"type": "text", "text": "from profile", "muted": True} in runs


def test_an_unresolvable_artifact_cite_is_a_link_never_a_blank() -> None:
    for value in (
        [{"cite": {"artifact": REF, "path": "/prices/7"}}],
        [{"cite": {"artifact": "notes.profile/gone@v1", "path": ""}}],
    ):
        runs = cell(value, resolve=resolve)
        (link,) = runs
        assert link["type"] == "ref" and link["label"] == f"see {link['ref']}"


def test_entries_resolve_to_entry_lines_with_from_artifact() -> None:
    got = blocks(
        [{"$entries": "/v", "note": {"$path": "/basis"}}],
        {
            "v": [
                {"cite": {"artifact": REF, "path": "/prices/0"}},
                {
                    "value": "PoE",
                    "label": "vendor_claim",
                    "published": "2026-10-14",
                    "record": "web/a.example/p",
                    "cite": {"span": "EX-2", "quote": "PoE powered"},
                },
                {"unknown": {"question": "Q?", "reason": "not_found"}},
                {"cite": {"artifact": "notes.profile/gone@v1", "path": "/x"}},
            ]
        },
        resolve=resolve,
    )
    a, b, c, d = got
    assert (
        a["type"] == "entry_line" and a["from_artifact"] == REF and a["value"] == "USD 199 per unit"
    )
    assert a["cite"]["form"] == "artifact" and a["note"] == "one-off"
    assert b == {
        "type": "entry_line",
        "value": "PoE",
        "label": "vendor_claim",
        "date": "2026-10-14",
        "page": "web/a.example/p",
        "cite": b["cite"],
        "pointer": "/v/1/value",
    }
    assert b["cite"]["target"] == "EX-2" and b["cite"]["highlight"] == "PoE"
    assert c == {"type": "unknown", "question": "Q?", "reason": "not_found", "pointer": "/v/2"}
    # A value read from another artifact is not this content's: it carries no pointer.
    assert "pointer" not in a
    assert d["type"] == "paragraph" and d["text"][0]["type"] == "ref"


PER = {"$if": {"exists": "/per"}, "then": {"$join": [" per ", {"$path": "/per"}]}}
PRICE = {
    "text": {
        "$if": {"all": [{"exists": "/currency"}, {"exists": "/number"}]},
        "then": {"$join": [{"$path": "/currency"}, " ", {"$path": "/number"}, PER]},
    },
    "note": {"$join": [{"$path": "/item"}, {"$path": "/terms"}, {"$path": "/basis"}], "sep": " · "},
    "highlight": {"$path": "/number"},
}  # fmt: skip
"""A listed price composed by the spec, as data: the runtime knows no price shape."""


def test_a_listed_price_reads_as_the_spec_composes_it() -> None:
    runs = cell(
        [
            {
                "currency": "EUR",
                "number": "249",
                "per": "unit",
                "item": "TS-32",
                "terms": "one-off",
                "value": "249",
                "label": "fact",
                "cite": {"span": "EX-1", "quote": "EUR 249 per unit"},
            }
        ],
        PRICE,
    )
    assert runs[0] == {"type": "text", "text": "EUR 249 per unit"}
    assert runs[1] == {"type": "text", "text": "· TS-32 · one-off", "muted": True}
    assert runs[2]["highlight"] == "249"


def test_without_a_shape_a_price_is_its_value_alone() -> None:
    runs = cell([{"currency": "EUR", "number": "249", "item": "TS-32", "value": "249"}])
    assert runs == [{"type": "text", "text": "249"}]


def test_stacked_entries_are_separated_by_a_line_break() -> None:
    runs = cell(["a", "b"])
    assert runs == [
        {"type": "text", "text": "a"},
        {"type": "text", "text": "", "newline": True},
        {"type": "text", "text": "b"},
    ]


# --- other_fields ------------------------------------------------------------------------


def test_every_top_level_key_the_spec_does_not_bind_is_listed_for_the_shell() -> None:
    content = {"note": "n", "rows": [], "invented/by~model": 1, "extra": {"a": 1}, "alt": 2}
    spec = {
        "blocks": [
            para({"$first": ["#/missing", "#/note", "#/alt"]}),
            {"$each": "#/rows", "do": para("row")},
        ]
    }
    doc = expand(spec, content)
    *_, last = doc.blocks
    # $first binds every alternative it names, used or not; the rest go to the shell.
    assert last == {"type": "other_fields", "pointers": ["/invented~1by~0model", "/extra"]}


def test_a_spec_that_binds_everything_adds_no_other_fields() -> None:
    doc = expand({"blocks": [para({"$path": "/a"})]}, {"a": "x"})
    assert [b["type"] for b in doc.blocks] == ["paragraph"]
    assert doc.title is None


def test_a_key_read_only_inside_an_item_binds_its_top_level_key() -> None:
    doc = expand(
        {"blocks": [{"$each": "/rows", "do": para({"$path": "/n"})}]},
        {"rows": [{"n": "a"}], "x": 1},
    )
    assert doc.blocks[-1] == {"type": "other_fields", "pointers": ["/x"]}


# --- the expander is total and deterministic (review of #139) ------------------------------


def test_a_group_then_an_each_over_a_built_list_reads_no_stale_pointers() -> None:
    """Pointers were kept by id() of a group's list; a later list could reuse that id."""
    content = {"findings": [{"id": "need-1", "v": "a"}]}
    template = [
        {"$group": "/findings", "by": "/id", "prefix_map": {"need": "Needs"},
         "do": {"type": "heading", "level": 2, "text": {"$path": "/title"}}},
        {"type": "list", "items": {"$each": {"$concat": [[f"x{i}" for i in range(50)]]},
                                   "do": [{"type": "text", "text": {"$path": ""}}]}},
    ]  # fmt: skip
    for _ in range(20):  # the id of a freed list is reused within a few allocations
        heading, lst = blocks(template, content)
        assert heading["text"] == "Needs"
        assert len(lst["items"]) == 50


def test_a_cite_path_of_any_type_resolves_to_the_root_or_a_link_never_an_error() -> None:
    for odd in (-1, True, [1], {"a": 1}, None, 3.5):
        runs = cell([{"cite": {"artifact": REF, "path": odd}}], resolve=resolve)
        assert runs, odd


def test_a_cite_cycle_ends_in_a_link() -> None:
    loop_a = {"x": {"cite": {"artifact": "n.p/b@v1", "path": "/x"}}}
    loop_b = {"x": {"cite": {"artifact": "n.p/a@v1", "path": "/x"}}}
    store = {"n.p/a@v1": loop_a, "n.p/b@v1": loop_b}
    runs = cell([{"cite": {"artifact": "n.p/a@v1", "path": "/x"}}], resolve=store.get)
    assert any(r["type"] == "ref" and r["label"].startswith("see ") for r in runs)
    got = blocks([{"$entries": "/v"}], {"v": [{"cite": {"artifact": "n.p/a@v1", "path": "/x"}}]},
                 resolve=store.get)  # fmt: skip
    assert got and got[0]["type"] in ("paragraph", "entry_line", "unknown")


def test_a_self_citing_entry_ends_in_a_link() -> None:
    me = {"x": {"cite": {"artifact": "n.p/a@v1", "path": "/x"}}}
    runs = cell([{"cite": {"artifact": "n.p/a@v1", "path": "/x"}}], resolve={"n.p/a@v1": me}.get)
    assert any(r["type"] == "ref" for r in runs)


def test_a_resolver_that_raises_shows_the_link() -> None:
    def broken(ref: str) -> Any:
        raise ValueError(ref)

    runs = cell([{"cite": {"artifact": REF, "path": "/prices/0"}}], resolve=broken)
    assert runs == [{"type": "ref", "ref": REF, "label": f"see {REF}"}]


def test_only_blocks_of_the_vocabulary_leave_the_expander_even_from_an_unchecked_spec() -> None:
    """The load check refuses these specs; the expander still never sends them on."""
    spec = {"blocks": [{"$path": "/x"}, {"foo": 1}, {"type": "text", "text": "inline"}, para("ok")]}
    doc = expand(spec, {"x": {"type": "iframe", "src": "x"}})
    assert [b["type"] for b in doc.blocks] == ["paragraph"]


# --- content pointers (a correction names the value a block shows) --------------------


def test_a_block_carries_the_pointer_of_the_one_value_it_binds() -> None:
    content = {
        "verdict": "file_now",
        "needs": [{"phrase": "battery life", "count": 7}],
        "price": {"value": 199, "cite": {"span": "EX-1", "quote": "199"}},
        "gone": {"question": "Who signed?", "reason": "not_found"},
    }
    got = blocks(
        [
            {"type": "pull_quote", "text": {"$path": "/verdict", "$fmt": "enum_label"}},
            {"$each": "/needs", "do": {"type": "paragraph", "text": {"$inline": "/phrase"}}},
            {"type": "pull_quote", "text": {"$first": ["/missing", "/needs/0/count"]}},
            {"type": "pull_quote", "text": {"$path": "/absent", "default": "none"}},
            {"type": "pull_quote", "text": {"$join": [{"$path": "/verdict"}, "!"]}},
            {"$entries": "/price"},
            {"$entries": "/gone"},
        ],
        content,
    )
    assert [b.get("pointer") for b in got] == [
        "/verdict",
        "/needs/0/phrase",
        "/needs/0/count",
        None,  # a default is no content value
        None,  # nor is a join
        "/price/value",
        "/gone",
    ]


def test_a_pointer_the_spec_writes_is_kept() -> None:
    template = [{"type": "paragraph", "text": {"$inline": "/a"}, "pointer": "/b"}]
    got = blocks(template, {"a": "x", "b": "y"})
    assert got[0]["pointer"] == "/b"
