"""The three hashes of a version (content, canonical, reads) and the entry hash of a path.

ADR-P04 D5. ``content_hash`` (the full content, the chain's encoding) answers "is this the
exact document a person approved?". ``canonical_hash`` (a canonical form) answers "did a
regeneration change anything a reader cares about?". ``reads_hash`` (the sorted lineage
inputs) answers "was it built from the same inputs?". All pure.

The canonical form, in order:

1. The kind's ``canonicalize`` function, if it declares one (pure, for normalisation the
   rules below cannot express).
2. Each pointer in ``canon_exclude`` removed.
3. Each array named in ``list_keys`` sorted by its items' key (:func:`list_key_fields`).
   A declared pointer is a pattern: at a list index, ``*`` (or any index) stands for every
   index, so ``/sections/*/cells`` names the cells of every section; an object key, digits
   or not, names only that key.
4. Every string that is a whole artifact ref (``kind/key@vN``) reduced to its slot
   (``kind/key``), every excerpt (an object holding ``source`` and ``quote``) reduced
   to the source's kind and id and the quote, and every span cite (``{span, quote}``,
   ADR-P13) reduced to its quote: a moved record, a re-minted span or a new ref version
   with the same words is the same claim.
5. The result encoded like the chain (RFC 8785 subset) and hashed.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from aksha.runtime.artifacts.types import ArtifactKind, ArtifactRef, InputRef, sorted_inputs
from aksha.runtime.canonical import canonical_bytes, sha256_ref, thaw
from aksha.runtime.storage.chain import content_hash as _chain_content_hash


def content_hash(content: Mapping[str, Any]) -> str:
    """``sha256:`` over the content's canonical bytes; the hash ``artifact.saved`` carries."""
    return _chain_content_hash(content)


def pointer_parts(pointer: str) -> list[str]:
    """The unescaped parts of a JSON pointer (RFC 6901); ``""`` is the whole document."""
    if pointer == "":
        return []
    if not pointer.startswith("/"):
        raise ValueError(f"a JSON pointer starts with '/': {pointer!r}")
    return [p.replace("~1", "/").replace("~0", "~") for p in pointer[1:].split("/")]


def resolve(content: Any, pointer: str) -> tuple[bool, Any]:
    """``(True, value)`` at ``pointer`` in ``content``, or ``(False, None)``."""
    value = content
    for part in pointer_parts(pointer):
        found, value = _child(value, part)
        if not found:
            return False, None
    return True, value


def entry_hash(content: Mapping[str, Any], pointer: str) -> str:
    """The content hash of the entry at ``pointer``: what a path-scoped read pins (S3).

    ``KeyError`` when the version has no such entry.
    """
    found, value = resolve(content, pointer)
    if not found:
        raise KeyError(pointer)
    return sha256_ref(canonical_bytes(value))


def _child(value: Any, part: str) -> tuple[bool, Any]:
    if isinstance(value, Mapping) and part in value:
        return True, value[part]
    if isinstance(value, list | tuple) and part.isdigit() and int(part) < len(value):
        return True, value[int(part)]
    return False, None


def _remove(work: Any, pointer: str) -> None:
    parts = pointer_parts(pointer)
    if not parts:
        return
    parent = work
    for part in parts[:-1]:
        found, parent = _child(parent, part)
        if not found:
            return
    last = parts[-1]
    if isinstance(parent, dict):
        parent.pop(last, None)
    elif isinstance(parent, list) and last.isdigit() and int(last) < len(parent):
        parent.pop(int(last))


def list_key_fields(spec: str) -> tuple[str, ...]:
    """The fields a ``list_keys`` value names: one (``id``), or several (``element,family``)."""
    return tuple(f.strip() for f in spec.split(",") if f.strip())


Segment = tuple[str, bool]
"""One step of a path as the walks take it: the (escaped) object key or list index, and
whether it is a list index."""


def list_keys_at(
    declared: Mapping[str, tuple[str, ...]], path: tuple[Segment, ...]
) -> tuple[str, ...] | None:
    """The key fields declared for the list at ``path``, or None.

    A declared pointer matches part by part: at a list index, ``*`` or any index matches
    every index; at an object key, only that key matches (``/by_year/2024`` is the key
    ``2024``, never a pattern).
    """
    for pointer, fields in declared.items():
        parts = pointer.split("/")[1:] if pointer else []
        if len(parts) == len(path) and all(
            (p == "*" or p.isdigit()) if index else p == step
            for p, (step, index) in zip(parts, path, strict=True)
        ):
            return fields
    return None


def list_item_key(item: Any, fields: tuple[str, ...]) -> tuple[Any, ...]:
    """An item's key under ``fields`` (absent fields read as None)."""
    return tuple(item.get(f) if isinstance(item, Mapping) else None for f in fields)


def _sort_lists(work: Any, list_keys: Mapping[str, str]) -> None:
    if list_keys:
        declared = {p: list_key_fields(k) for p, k in sorted(list_keys.items())}
        _sort_at(work, (), declared)


def _sort_at(
    value: Any, path: tuple[Segment, ...], declared: Mapping[str, tuple[str, ...]]
) -> None:
    """Sort every keyed list under ``value``, innermost first (``path``: where it is)."""
    if isinstance(value, dict):
        for k, v in value.items():
            _sort_at(v, (*path, (_escape(k), False)), declared)
    elif isinstance(value, list):
        for i, v in enumerate(value):
            _sort_at(v, (*path, (str(i), True)), declared)
        fields = list_keys_at(declared, path)
        if fields:
            value.sort(key=_sort_key(fields))


def _escape(part: str) -> str:
    return part.replace("~", "~0").replace("/", "~1")


def _sort_key(fields: tuple[str, ...]) -> Any:
    def by(item: Any) -> bytes:
        if len(fields) == 1:  # one field sorts as before compound keys: by its value alone
            return canonical_bytes(item.get(fields[0]) if isinstance(item, dict) else item)
        return canonical_bytes(list(list_item_key(item, fields)))

    return by


def _is_excerpt(value: Mapping[str, Any]) -> bool:
    source = value.get("source")
    return "quote" in value and isinstance(source, Mapping) and "id" in source


def _reduce(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return ArtifactRef.parse(value).slot_id()
        except ValueError:
            return value
    if isinstance(value, dict):
        if set(value) == {"span", "quote"} and isinstance(value["span"], str):
            return {"quote": value["quote"]}
        if _is_excerpt(value):
            src = value["source"]
            return {"source": {"kind": src.get("kind"), "id": src["id"]}, "quote": value["quote"]}
        return {k: _reduce(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_reduce(v) for v in value]
    return value


def canonical_form(kind: ArtifactKind, content: Mapping[str, Any]) -> Any:
    """The canonical form of ``content`` under ``kind``'s rules (module doc, steps 1 to 4)."""
    base = kind.canonicalize(content) if kind.canonicalize is not None else content
    work = thaw(base)
    for pointer in kind.canon_exclude:
        _remove(work, pointer)
    _sort_lists(work, kind.list_keys)
    return _reduce(work)


def canonical_hash(kind: ArtifactKind, content: Mapping[str, Any]) -> str:
    """``sha256:`` over the canonical form's bytes (ADR-P04 D5)."""
    return sha256_ref(canonical_bytes(canonical_form(kind, content)))


def reads_hash(reads: Iterable[InputRef]) -> str:
    """``sha256:`` over the sorted, deduplicated lineage inputs."""
    return sha256_ref(canonical_bytes([r.as_json() for r in sorted_inputs(reads)]))
