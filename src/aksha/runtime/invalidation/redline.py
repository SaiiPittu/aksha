"""The field-level redline of a diff review (ADR-P05 D1, AE-8): what moved, as tracked changes.

``redline`` walks the old and the new content together. Objects are compared key by key;
a list the kind keys (``ArtifactKind.list_keys``: a pointer pattern, ``*`` for any list
index, to the field or fields its items are matched by) is compared item by item on that key, so
an item that moved position is not a change and the pointer names the item's key (several
fields as a JSON array: ``/cells/["F1","A"]/state``); any other list, or a keyed one whose items
do not all carry a distinct key, is compared by position. Leaves that differ, and keys or
items only one side has, are hunks.

The card is capped at ``max_hunks`` (ADR-P05 amendment B3). Changes of meaning come first,
in pointer order; a *ref bump* (old and new are refs to the same slot, differing only in
version: ``kind/key@v1`` to ``kind/key@v2``) comes after every other change. When every
hunk fits, all are shown; when they do not, the ref bumps are left out and counted, and the
changes of meaning are shown up to the cap. ``Redline.total`` is the true count, so a card
can say how much it does not show. Word-level redlines and quote columns are later work.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from aksha.runtime.artifacts.hashing import Segment, list_item_key, list_key_fields, list_keys_at
from aksha.runtime.artifacts.types import ArtifactKind, ArtifactRef
from aksha.runtime.canonical import canonical_json
from aksha.runtime.invalidation.types import Hunk, Redline

MAX_HUNKS = 40
"""The redline's cap (AE-8 lean: field level, capped at 40 hunks)."""


def _escape(part: str | int) -> str:
    return str(part).replace("~", "~0").replace("/", "~1")


def review_redline(
    kind: ArtifactKind,
    old: Mapping[str, Any],
    new: Mapping[str, Any],
    *,
    max_hunks: int = MAX_HUNKS,
) -> Redline:
    """The hunks a review card shows from ``old`` to ``new``, and what it leaves out. Pure."""
    keyed = {p: list_key_fields(f) for p, f in sorted(kind.list_keys.items())}
    out: list[Hunk] = []
    _walk(old, new, "", (), keyed, out)
    meaning = sorted((h for h in out if not is_ref_bump(h)), key=lambda h: h.path)
    bumps = sorted((h for h in out if is_ref_bump(h)), key=lambda h: h.path)
    if len(out) <= max_hunks:
        return Redline(tuple(meaning + bumps), len(out), 0)
    return Redline(tuple(meaning[:max_hunks]), len(out), len(bumps))


def redline(
    kind: ArtifactKind,
    old: Mapping[str, Any],
    new: Mapping[str, Any],
    *,
    max_hunks: int = MAX_HUNKS,
) -> tuple[Hunk, ...]:
    """The hunks :func:`review_redline` shows (module doc). Pure."""
    return review_redline(kind, old, new, max_hunks=max_hunks).hunks


def is_ref_bump(hunk: Hunk) -> bool:
    """Whether ``hunk`` only moves a ref to a later or earlier version of the same slot."""
    if not isinstance(hunk.old, str) or not isinstance(hunk.new, str):
        return False
    try:
        old, new = ArtifactRef.parse(hunk.old), ArtifactRef.parse(hunk.new)
    except ValueError:
        return False
    return old.slot() == new.slot() and old.version != new.version


def _walk(
    old: Any, new: Any, path: str, shape: tuple[Segment, ...],
    keyed: Mapping[str, tuple[str, ...]], out: list[Hunk],
) -> None:  # fmt: skip
    if isinstance(old, Mapping) and isinstance(new, Mapping):
        for k in sorted(set(old) | set(new)):
            sub, sub_shape = f"{path}/{_escape(k)}", (*shape, (_escape(k), False))
            if k not in old:
                out.append(Hunk(sub, None, new[k]))
            elif k not in new:
                out.append(Hunk(sub, old[k], None))
            else:
                _walk(old[k], new[k], sub, sub_shape, keyed, out)
        return
    if _is_list(old) and _is_list(new):
        fields = list_keys_at(keyed, shape)
        if fields and _keys(old, fields) is not None and _keys(new, fields) is not None:
            _walk_keyed(old, new, path, shape, fields, keyed, out)
            return
        for i in range(max(len(old), len(new))):
            sub, sub_shape = f"{path}/{i}", (*shape, (str(i), True))
            if i >= len(old):
                out.append(Hunk(sub, None, new[i]))
            elif i >= len(new):
                out.append(Hunk(sub, old[i], None))
            else:
                _walk(old[i], new[i], sub, sub_shape, keyed, out)
        return
    if old != new:
        out.append(Hunk(path, old, new))


def _walk_keyed(
    old: Any, new: Any, path: str, shape: tuple[Segment, ...], fields: tuple[str, ...],
    keyed: Mapping[str, tuple[str, ...]], out: list[Hunk],
) -> None:  # fmt: skip
    before = dict(zip(_keys(old, fields) or (), old, strict=True))
    after = dict(zip(_keys(new, fields) or (), new, strict=True))
    for k in sorted(set(before) | set(after)):
        sub = f"{path}/{k}"
        if k not in before:
            out.append(Hunk(sub, None, after[k]))
        elif k not in after:
            out.append(Hunk(sub, before[k], None))
        else:
            _walk(before[k], after[k], sub, (*shape, ("*", True)), keyed, out)


def _is_list(value: Any) -> bool:
    return isinstance(value, list | tuple)


def _keys(items: Any, fields: tuple[str, ...]) -> list[str] | None:
    """Each item's key as a pointer part, or None when one lacks a field or repeats a key."""
    keys: list[str] = []
    for item in items:
        if not isinstance(item, Mapping) or any(f not in item for f in fields):
            return None
        values = list_item_key(item, fields)
        # One field: its value as text. Several: their values as a JSON array, so no two
        # keys collide whatever the values hold (``["a,b","c"]`` is not ``["a","b,c"]``).
        part = str(values[0]) if len(values) == 1 else canonical_json(list(values))
        keys.append(_escape(part))
    return keys if len(set(keys)) == len(keys) else None
