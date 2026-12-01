"""Each named formatter of the fixed ``$fmt`` list (ADR-P33 V3)."""

from __future__ import annotations

import pytest

from aksha.runtime.views import formatters as f
from aksha.runtime.views.formatters import FORMATTERS, apply


def test_the_list_is_the_designs_and_each_name_applies() -> None:
    assert FORMATTERS == (
        "humanize",
        "date",
        "days_ago",
        "count",
        "short_hash",
        "enum_label",
        "strip_html",
        "split_clauses",
        "count_from_phrase",
        "first_sentence",
        "sort_by",
    )
    for name in FORMATTERS:
        apply(name, "x", by="/a", today="2026-12-01")  # no formatter raises on a string


def test_humanize() -> None:
    assert f.humanize("built_and_tested") == "Built and tested"
    assert f.humanize("battery-life") == "Battery life"
    assert f.humanize("C1") == "C1"
    assert f.humanize("battery life") == "battery life"
    assert f.humanize(3) == 3


def test_date() -> None:
    assert f.as_date("2026-10-14") == "14 Oct 2026"
    assert f.as_date("2026-03-01T09:00:00Z") == "1 Mar 2026"
    assert f.as_date("undated") == "undated"


def test_days_ago_counts_to_the_date_given_never_the_clock() -> None:
    assert f.days_ago("2026-11-30", "2026-12-01") == "1 day ago"
    assert f.days_ago("2026-03-13", "2026-12-01") == "263 days ago"
    assert f.days_ago("2026-12-01", "2026-12-01") == "today"
    assert f.days_ago("2026-12-03", "2026-12-01") == "in 2 days"
    assert f.days_ago("2026-11-30", None) == "2026-11-30"
    assert f.days_ago("2026-02-30", "2026-12-01") == "2026-02-30"


def test_count() -> None:
    assert f.count([1, 2, 3]) == "3"
    assert f.count({"a": 1}) == "1"
    assert f.count(6) == "6"
    assert f.count(True) is True
    assert f.count("six") == "six"


def test_short_hash() -> None:
    assert f.short_hash("sha256:0123456789abcdef0123") == "sha256:01234567"
    assert f.short_hash("sha256:0123") == "sha256:0123"
    assert f.short_hash("plain") == "plain"


def test_enum_label() -> None:
    assert f.enum_label("not_located") == "Not located"
    # An agent's values are humanized unless the spec gives its own words.
    assert f.enum_label("needs_counsel_confirmation") == "Needs counsel confirmation"
    assert (
        f.enum_label("needs_counsel_confirmation", {"needs_counsel_confirmation": "Needs counsel"})
        == "Needs counsel"
    )
    assert f.apply("enum_label", "vendor_claim", labels={"vendor_claim": "Claimed"}) == "Claimed"
    assert f.enum_label("some_new_state") == "Some new state"


def test_strip_html_keeps_the_text_of_a_quote_with_markup() -> None:
    assert f.strip_html("USD 199 per unit</td><td>one-off") == "USD 199 per unit one-off"
    assert f.strip_html("a &amp; b<br/>c") == "a & b c"
    assert f.strip_html(None) is None


def test_split_clauses() -> None:
    assert f.split_clauses("serves R4; built; filed abroad") == [
        "serves R4",
        "built",
        "filed abroad",
    ]
    assert f.split_clauses("one clause") == ["one clause"]
    assert f.split_clauses(["already", "a list"]) == ["already", "a list"]


def test_count_from_phrase() -> None:
    assert f.count_from_phrase("7 of 40 reviews in this sample") == {"count": 7, "of": 40}
    assert f.count_from_phrase("12 reviews") == {"count": 12}
    assert f.count_from_phrase(5) == {"count": 5}
    assert f.count_from_phrase("none") == "none"


def test_first_sentence() -> None:
    assert f.first_sentence("Battery wins. Then price.") == "Battery wins."
    assert f.first_sentence("No stop here") == "No stop here"
    assert f.first_sentence("Version 2.5 ships. Later.") == "Version 2.5 ships."


@pytest.mark.parametrize(
    "order,want", [("asc", ["b", "c", "a", "d"]), ("desc", ["a", "c", "b", "d"])]
)
def test_sort_by_a_path_with_phrase_counts_and_absent_values_last(
    order: str, want: list[str]
) -> None:
    items = [
        {"id": "a", "count": 9},
        {"id": "b", "phrase": "2 of 40 reviews", "count": "2 of 40 reviews"},
        {"id": "c", "count": 5},
        {"id": "d"},
    ]
    got = apply("sort_by", items, by="/count", order=order)
    assert [x["id"] for x in got] == want
