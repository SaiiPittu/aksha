"""The fixed list of named formatters a view spec may apply with ``$fmt`` (ADR-P33 V3).

A formatter is a pure function of one value (and, for ``sort_by``, a pointer). It never
fails: a value it cannot read comes back as it was, so a spec written for one shape of
content still renders another. ``days_ago`` counts to a date the caller passes; the
runtime reads no clock.
"""

from __future__ import annotations

import html
import re
from collections.abc import Callable, Mapping
from datetime import date
from typing import Any

from aksha.runtime.views.pointers import MISSING, get

FORMATTERS: tuple[str, ...] = (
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
"""Every name ``$fmt`` accepts; the loader refuses any other (``view_invalid``)."""

ENUM_LABELS: Mapping[str, str] = {
    "complete": "Complete",
    "missing": "Missing",
    "not_checked": "Not checked",
    "not_found": "Not found",
    "not_located": "Not located",
    "unverified": "Unverified",
    "unknown": "Unknown",
    "open": "Open",
    "fact": "Fact",
    "inference": "Inference",
    "current": "Current",
    "invalidated": "Out of date",
}
"""Plain words for the runtime's own enum values only: grounding's unknown reasons and claim
labels (ADR-P13), a field's complete or missing, freshness. An agent's values get their
words from its spec's ``labels`` map (data), else are humanized; the web shell's
``labels.ts`` holds a larger table, with a tone and glyph for each."""

_SLUG = re.compile(r"^[a-z0-9]+(?:[_-][a-z0-9]+)*$")
_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_TAG = re.compile(r"<[^>]*>")
_PHRASE = re.compile(r"(\d+)(?:\s+of\s+(\d+))?")


def humanize(value: Any) -> Any:
    """``"built_and_tested"`` -> ``"Built and tested"``; mixed-case text stays as written."""
    if not isinstance(value, str) or not _SLUG.match(value):
        return value
    text = re.sub(r"[_-]+", " ", value).strip()
    return text[:1].upper() + text[1:]


def as_date(value: Any) -> Any:
    """``"2026-10-14"`` -> ``"14 Oct 2026"``; anything else as written."""
    m = _ISO.match(value) if isinstance(value, str) else None
    if m is None:
        return value
    month = int(m.group(2))
    name = _MONTHS[month - 1] if 1 <= month <= 12 else m.group(2)
    return f"{int(m.group(3))} {name} {m.group(1)}"


def days_ago(value: Any, today: str | None) -> Any:
    """``"N days ago"`` counted to ``today`` (an ISO date the caller passes); else as written."""
    m = _ISO.match(value) if isinstance(value, str) else None
    t = _ISO.match(today) if today else None
    if m is None or t is None:
        return value
    try:
        then = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        now = date(int(t.group(1)), int(t.group(2)), int(t.group(3)))
    except ValueError:
        return value
    n = (now - then).days
    if n == 0:
        return "today"
    if n < 0:
        return f"in {-n} day{'s' if n != -1 else ''}"
    return f"{n} day{'s' if n != 1 else ''} ago"


def count(value: Any) -> Any:
    """How many: a list's or an object's length, a number as text; else as written."""
    if isinstance(value, bool):
        return value
    if isinstance(value, list | dict):
        return str(len(value))
    if isinstance(value, int | float):
        return str(value)
    return value


def short_hash(value: Any) -> Any:
    """``"sha256:0123456789ab..."`` -> ``"sha256:01234567"``; else as written."""
    if isinstance(value, str) and re.match(r"^sha256:[0-9a-f]{9,}$", value):
        return value[: len("sha256:") + 8]
    return value


def enum_label(value: Any, labels: Mapping[str, str] | None = None) -> Any:
    """An enum value as plain words: the spec's ``labels``, the runtime's, else humanized."""
    if isinstance(value, str) and labels and isinstance(labels.get(value), str):
        return labels[value]
    if isinstance(value, str) and value in ENUM_LABELS:
        return ENUM_LABELS[value]
    return humanize(value)


def strip_html(value: Any) -> Any:
    """Markup removed (a fetched quote can hold ``</td><td>``): tags as spaces, entities as text."""
    if not isinstance(value, str):
        return value
    return re.sub(r"\s+", " ", html.unescape(_TAG.sub(" ", value))).strip()


def split_clauses(value: Any) -> Any:
    """``"a; b; c"`` -> ``["a", "b", "c"]``; a string without ``"; "`` stays one item."""
    if not isinstance(value, str):
        return value
    return [p.strip() for p in value.split("; ") if p.strip()]


def count_from_phrase(value: Any) -> Any:
    """``"7 of 40 reviews"`` -> ``{"count": 7, "of": 40}``; a number -> ``{"count": n}``."""
    if isinstance(value, int) and not isinstance(value, bool):
        return {"count": value}
    m = _PHRASE.search(value) if isinstance(value, str) else None
    if m is None:
        return value
    out = {"count": int(m.group(1))}
    if m.group(2) is not None:
        out["of"] = int(m.group(2))
    return out


def first_sentence(value: Any) -> Any:
    """The text up to and including its first full stop followed by a space; else as written."""
    if not isinstance(value, str):
        return value
    m = re.search(r"[.!?](?=\s)", value)
    return value[: m.end()] if m else value


def sort_key(item: Any, by: str) -> tuple[int, Any]:
    """How ``sort_by`` orders ``item``: numbers, then text, then items without a value (2)."""
    v = get(item, by)
    if isinstance(v, dict):  # a count read from a phrase
        v = v.get("count", MISSING)
    if isinstance(v, str):
        parsed = count_from_phrase(v)
        v = parsed["count"] if isinstance(parsed, dict) else v
    if isinstance(v, bool) or v is MISSING or v is None:
        return (2, "")
    if isinstance(v, int | float):
        return (0, v)
    return (1, str(v))


def sort_by(value: Any, by: str, *, descending: bool = False) -> Any:
    """A list sorted on the value at ``by`` in each item; items without one keep their order last.

    A phrase such as ``"7 of 40 reviews"`` sorts by its count. The sort is stable.
    """
    if not isinstance(value, list):
        return value
    present = [x for x in value if sort_key(x, by)[0] < 2]
    absent = [x for x in value if sort_key(x, by)[0] == 2]
    ordered = sorted(present, key=lambda x: sort_key(x, by), reverse=descending)
    return ordered + absent


SIMPLE: Mapping[str, Callable[[Any], Any]] = {
    "humanize": humanize,
    "date": as_date,
    "count": count,
    "short_hash": short_hash,
    "enum_label": enum_label,
    "strip_html": strip_html,
    "split_clauses": split_clauses,
    "count_from_phrase": count_from_phrase,
    "first_sentence": first_sentence,
}


def apply(
    name: str,
    value: Any,
    *,
    by: str = "",
    order: str = "asc",
    today: str | None = None,
    labels: Mapping[str, str] | None = None,
) -> Any:
    """Apply the formatter ``name``; the spec was checked at load, so the name is known.

    Total: a value of the wrong type comes back as it was, never an error.
    """
    if value is MISSING:
        return value
    if name == "sort_by":
        return sort_by(value, by, descending=order == "desc")
    if name == "days_ago":
        return days_ago(value, today)
    if name == "enum_label":
        return enum_label(value, labels)
    return SIMPLE[name](value)
