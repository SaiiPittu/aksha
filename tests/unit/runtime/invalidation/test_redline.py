import json
from pathlib import Path
from typing import Any

from aksha.agents.patent.agent import KINDS as PATENT_KINDS
from aksha.runtime.invalidation.redline import MAX_HUNKS, is_ref_bump, redline, review_redline
from aksha.runtime.invalidation.types import Hunk
from tests.support.invalidation import KINDS, kind

COMPARE = KINDS["p.compare"]


def test_keyed_rows_match_by_key_not_position() -> None:
    old = {"rows": [{"id": "F1", "state": "partial"}, {"id": "F2", "state": "none"}]}
    new = {"rows": [{"id": "F2", "state": "none"}, {"id": "F1", "state": "disclosed"}]}
    assert redline(COMPARE, old, new) == (Hunk("/rows/F1/state", "partial", "disclosed"),)


def test_added_and_removed_rows_and_fields() -> None:
    old = {"rows": [{"id": "F1"}], "note": "x"}
    new = {"rows": [{"id": "F1"}, {"id": "F3"}], "closest": "E"}
    assert redline(COMPARE, old, new) == (
        Hunk("/closest", None, "E"),
        Hunk("/note", "x", None),
        Hunk("/rows/F3", None, {"id": "F3"}),
    )


def test_unkeyed_lists_compare_by_position_and_equal_content_has_no_hunks() -> None:
    plain = kind("plain")
    assert redline(plain, {"a": [1, 2]}, {"a": [1, 3, 4]}) == (
        Hunk("/a/1", 2, 3),
        Hunk("/a/2", None, 4),
    )
    assert redline(plain, {"a": {"b": [1]}}, {"a": {"b": [1]}}) == ()


def test_redline_is_capped() -> None:
    plain = kind("plain")
    old = {f"k{i:02d}": i for i in range(50)}
    new = {k: v + 1 for k, v in old.items()}
    hunks = redline(plain, old, new, max_hunks=40)
    assert len(hunks) == 40 and hunks[0].path == "/k00"


# --- the review cap: meaning first, ref bumps summarised, list items matched by key ------

FIXTURE = Path(__file__).resolve().parents[3] / "fixtures" / "redline" / "packet-c1-rebuild.json"
PACKET = next(k for k in PATENT_KINDS if k.name == "packet")


def _packet_rebuild() -> tuple[dict[str, Any], dict[str, Any]]:
    """The patent packet for C1 before and after the demo change set (fixture note)."""
    data = json.loads(FIXTURE.read_text())
    return data["old"], data["new"]


def test_the_packet_rebuild_shows_the_changes_of_meaning_within_the_cap() -> None:
    """The 57-change packet review hid its next action and its outside-contribution date.

    Version bumps of the refs it reads (``x@v1`` to ``x@v2``) crowded them out of the 40
    hunks, and the prior-art cells matched by position. Ranked and keyed, every change of
    meaning is shown and the ref bumps are one count.
    """
    old, new = _packet_rebuild()
    for k in (PACKET, kind("unkeyed")):
        card = review_redline(k, old, new)
        shown = {h.path: h for h in card.hunks}
        assert len(card.hunks) <= MAX_HUNKS
        assert shown["/sections/4/next_action"] == Hunk(
            "/sections/4/next_action", "prioritize_counsel_review", "collect_more_evidence"
        )
        assert shown["/sections/5/outside_contributions/0/date"] == Hunk(
            "/sections/5/outside_contributions/0/date", "2026-01-05", "2025-11-21"
        )
        bumps = [is_ref_bump(h) for h in card.hunks]
        assert bumps == sorted(bumps)  # every ref bump after every change of meaning
    # By position (no list keys) the grid's misaligned cells alone gave 22 hunks: 57 in
    # all, so the card shows the 34 changes of meaning and counts the 23 ref bumps.
    unkeyed = review_redline(kind("unkeyed"), old, new)
    assert (len(unkeyed.hunks), unkeyed.total, unkeyed.ref_bumps) == (34, 57, 23)
    assert unkeyed.truncated and not any(is_ref_bump(h) for h in unkeyed.hunks)
    # The packet kind matches cells by element and family: the grid's change is the five
    # cells family E adds, and the whole change (39 hunks) fits on the card.
    keyed = review_redline(PACKET, old, new)
    assert (keyed.total, keyed.ref_bumps, keyed.truncated) == (39, 0, False)
    assert sum(is_ref_bump(h) for h in keyed.hunks) == 23
    cells = [h for h in keyed.hunks if h.path.startswith("/sections/3/cells/")]
    assert [(h.path, h.old) for h in cells] == [
        (f'/sections/3/cells/["{e}","SYN-PRI-2023-0215"]', None)
        for e in ("F1", "F2", "F3", "F4", "F5")
    ]


def test_ref_bumps_rank_after_every_other_change_and_show_when_all_fit() -> None:
    plain = kind("plain")
    old = {"a": "k.x/A@v1", "b": 1, "c": "k.y@v3", "d": "k.x/A@v1"}
    new = {"a": "k.x/A@v2", "b": 2, "c": "k.y@v4", "d": "k.x/B@v2"}
    card = review_redline(plain, old, new)
    # A ref to another slot is a change of meaning, not a bump.
    assert [h.path for h in card.hunks] == ["/b", "/d", "/a", "/c"]
    assert (card.total, card.ref_bumps, card.truncated) == (4, 0, False)
    assert redline(plain, old, new) == card.hunks


def test_compound_list_keys_match_reordered_items_with_no_spurious_changes() -> None:
    grid = kind("grid", list_keys={"/sections/*/cells": "element,family"})
    cells = [
        {"element": e, "family": f, "state": "partial"} for e in ("F1", "F2") for f in ("A", "B")
    ]
    old = {"sections": [{"title": "Scope"}, {"cells": cells}]}
    new = {"sections": [{"title": "Scope"}, {"cells": list(reversed(cells))}]}
    assert redline(grid, old, new) == ()
    changed = {**cells[0], "state": "disclosed"}
    moved = {"sections": [{"title": "Scope"}, {"cells": [*reversed(cells[1:]), changed]}]}
    assert redline(grid, old, moved) == (
        Hunk('/sections/1/cells/["F1","A"]/state', "partial", "disclosed"),
    )
    # Items that do not all carry the key, or repeat one, are compared by position.
    twice = {"sections": [{}, {"cells": [cells[0], cells[0]]}]}
    assert redline(grid, twice, {"sections": [{}, {"cells": [cells[0]]}]}) == (
        Hunk("/sections/1/cells/1", cells[0], None),
    )


def test_compound_keys_never_collide_whatever_their_values_hold() -> None:
    """``("a,b", "c")`` and ``("a", "b,c")`` are two items, not one key seen twice."""
    pair = kind("pair", list_keys={"/items": "x,y"})
    one, two = {"x": "a,b", "y": "c", "n": 1}, {"x": "a", "y": "b,c", "n": 1}
    old = {"items": [one, two]}
    new = {"items": [two, {**one, "n": 2}]}
    assert redline(pair, old, new) == (Hunk('/items/["a,b","c"]/n', 1, 2),)
    # A value holding "/" or "~" is escaped as any pointer part is.
    slash = {"items": [{"x": "a/b", "y": "~", "n": 1}]}
    changed = {"items": [{"x": "a/b", "y": "~", "n": 2}]}
    assert redline(pair, slash, changed) == (Hunk('/items/["a~1b","~0"]/n', 1, 2),)


def test_an_all_digit_object_key_in_a_declared_pointer_names_that_key() -> None:
    by_year = kind("by_year", list_keys={"/by_year/2024": "id"})
    old = {"by_year": {"2024": [{"id": "a", "v": 1}, {"id": "b"}], "2025": [{"id": "a"}]}}
    new = {"by_year": {"2024": [{"id": "b"}, {"id": "a", "v": 2}], "2025": [{"id": "a"}]}}
    assert redline(by_year, old, new) == (Hunk("/by_year/2024/a/v", 1, 2),)
    other = {"by_year": {"2024": old["by_year"]["2024"], "2025": [{"id": "b"}, {"id": "a"}]}}
    swapped = {"by_year": {"2024": old["by_year"]["2024"], "2025": [{"id": "a"}, {"id": "b"}]}}
    assert len(redline(by_year, other, swapped)) == 2  # 2025 is not keyed: by position


def test_the_patent_kinds_key_their_lists_of_records() -> None:
    keys = {k.name: dict(k.list_keys) for k in PATENT_KINDS}
    assert keys["packet"] == {"/sections/*/cells": "element,family"}
    assert keys["comparison"] == {"/cells": "element,family"}
    assert keys["table"] == {"/rows": "candidate"}
    assert keys["prior_art"] == {"/publications": "id", "/families": "family"}
    assert keys["extraction"] == {"/elements": "id", "/disclosures": "disclosure_id"}
