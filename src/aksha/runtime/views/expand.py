"""The view expander: a spec plus an artifact's content -> a block document (ADR-P33 V2).

Pure: it reads the content, the versions this version recorded in its reads (``reads``),
other versions an artifact cite names (``resolve``) and the read's bound citations, and
returns plain JSON blocks in the shape ``web/src/app/views/document/types.ts`` declares.
It never reads a clock or a store itself.

What the spec binds is expanded here; every top-level key of the content the spec does not
name is listed, by pointer, in one closing ``other_fields`` block, which the web shell
renders with its generic expander under "Other fields" (V5). So a key a model invents
still shows, and the generic shape testers are not written twice.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from aksha.runtime.views import formatters
from aksha.runtime.views.entries import Env, Shape, cite_run, entry_blocks, inline, value_pointer
from aksha.runtime.views.pointers import MISSING, child, escape, get, tokens
from aksha.runtime.views.spec import (
    BLOCK_TYPES,
    NONEMPTY,
    OTHER_FIELDS,
    POINTER_FIELD,
    REQUIRED,
    STRINGS,
    operator_of,
)

ReadLookup = Callable[[str, str | None], tuple[str, Any] | None]
"""``(kind, key)`` -> ``(ref, content)`` of a version this one recorded in its reads, or None.
The kind is matched on its local name (``scope`` matches ``notes.scope`` and
``notes_agent.scope``)."""

_SPLICE = frozenset({"$each", "$group", "$concat", "$if", "$entries", "$inline"})


class _Located(list[Any]):
    """A list built here whose items sit elsewhere in the content (a group's items).

    It carries each item's pointer with it, so ``$each`` over it numbers each cite as the
    content does; the pointers live and die with the list, never in a side table.
    """

    def __init__(self, items: list[Any], pointers: list[str | None]) -> None:
        super().__init__(items)
        self.pointers = pointers


@dataclass(frozen=True)
class Document:
    """An expanded spec: the document's title (None when the spec names none) and its blocks."""

    title: str | None
    blocks: list[dict[str, Any]]


@dataclass
class _Frame:
    value: Any
    pointer: str | None
    """Where ``value`` is in the content; None for a value from elsewhere (a read)."""
    key: str | int | None = None
    parent: _Frame | None = None


@dataclass
class _Ctx:
    content: Any
    reads: ReadLookup
    env: Env
    today: str | None
    touched: set[str] = field(default_factory=set)
    labels: Mapping[str, str] = field(default_factory=dict)


def no_reads(kind: str, key: str | None) -> tuple[str, Any] | None:
    """A read lookup that finds nothing (a version that recorded no reads)."""
    return None


def no_artifacts(ref: str) -> Any:
    """A resolver that finds no other version."""
    return None


def expand(
    spec: Mapping[str, Any],
    content: Any,
    *,
    reads: ReadLookup = no_reads,
    resolve: Callable[[str], Any] = no_artifacts,
    citations: Mapping[str, Mapping[str, Any]] | None = None,
    today: str | None = None,
) -> Document:
    """Expand ``spec`` (already checked by ``spec_refusals``) against ``content``.

    ``citations`` maps a content pointer to its bound citation (``n``, ``record_id``,
    ``target``, ``quote``, ``form``), so a chip carries its number. ``today`` is the ISO date
    ``days_ago`` counts to.
    """
    given = spec.get("labels")
    labels: Mapping[str, str] = given if isinstance(given, Mapping) else {}
    ctx = _Ctx(content, reads, Env(resolve, citations or {}, labels), today, labels=labels)
    root = _Frame(content, "")
    blocks = _list(spec.get("blocks", []), root, ctx)
    # Only blocks of the vocabulary leave here; the load check refuses a spec that writes
    # anything else at the top level, and this keeps a read safe whatever the content.
    out = [b for b in blocks if isinstance(b, dict) and b.get("type") in BLOCK_TYPES]
    if isinstance(content, dict):
        unbound = [f"/{escape(k)}" for k in content if k not in ctx.touched]
        if unbound:
            out.append({"type": OTHER_FIELDS, "pointers": unbound})
    title = spec.get("title")
    return Document(title if isinstance(title, str) else None, out)


# --- sources and pointers -------------------------------------------------------------


def _locate(pointer: str, frame: _Frame, ctx: _Ctx) -> tuple[Any, str | None]:
    """The value at ``pointer`` from ``frame`` (or the root, for ``#``) and where it is."""
    base_ptr: str | None
    if pointer.startswith("#"):
        rel, base_value, base_ptr = pointer[1:], ctx.content, ""
    else:
        rel, base_value, base_ptr = pointer, frame.value, frame.pointer
    where = None if base_ptr is None else base_ptr + rel
    if where:
        first = tokens(where)
        if first:
            ctx.touched.add(first[0])
    return get(base_value, rel), where


def _source(src: Any, frame: _Frame, ctx: _Ctx) -> tuple[Any, str | None]:
    """A source (a pointer, or a binding) -> its value and, when in the content, its pointer."""
    if isinstance(src, str):
        return _locate(src, frame, ctx)
    if isinstance(src, dict):
        op = operator_of(src)
        if op in ("$path", "$first"):
            return _value_binding(src, op, frame, ctx)
        return _eval(src, frame, ctx), None
    return MISSING, None


def _formatted(node: Mapping[str, Any], value: Any, ctx: _Ctx) -> Any:
    names = node.get("$fmt")
    if names is None:
        return value
    for name in names if isinstance(names, list) else [names]:
        value = formatters.apply(
            name,
            value,
            by=node.get("by", ""),
            order=node.get("order", "asc"),
            today=ctx.today,
            labels=ctx.labels,
        )
    return value


def _value_binding(
    node: Mapping[str, Any], op: str, frame: _Frame, ctx: _Ctx
) -> tuple[Any, str | None]:
    """``$path`` or ``$first``, with ``$fmt`` and ``default``."""
    value: Any = MISSING
    where: str | None = None
    if op == "$path":
        value, where = _source(node["$path"], frame, ctx)
    else:
        alternatives = node["$first"]
        for alt in alternatives:  # every pointer the spec names is bound, used or not
            if isinstance(alt, str):
                _locate(alt, frame, ctx)
        for alt in alternatives:
            value, where = _source(alt, frame, ctx)
            if value is not MISSING and value is not None:
                break
    if value is MISSING or value is None:
        if "default" in node:
            return _eval(node["default"], frame, ctx), None
        return MISSING, None
    return _formatted(node, value, ctx), where


# --- conditions -----------------------------------------------------------------------


def _holds(cond: Mapping[str, Any], frame: _Frame, ctx: _Ctx) -> bool:
    op, arg = next(iter(cond.items()))
    if op in ("exists", "nonempty", "truthy"):
        value, _ = _source(arg, frame, ctx)
        if op == "exists":
            return value is not MISSING and value is not None
        if op == "truthy":
            return value is not MISSING and bool(value)
        if value is MISSING or value is None or value is False:
            return False
        return len(value) > 0 if isinstance(value, list | dict | str) else True
    if op in ("eq", "in"):
        value, _ = _source(arg[0], frame, ctx)
        return value == arg[1] if op == "eq" else value in arg[1]
    if op == "not":
        return not _holds(arg, frame, ctx)
    if op == "any":
        return any(_holds(c, frame, ctx) for c in arg)
    return all(_holds(c, frame, ctx) for c in arg)


# --- iteration ------------------------------------------------------------------------


def _items(value: Any, where: str | None, ctx: _Ctx) -> list[tuple[Any, str | None, str | int]]:
    """``(item, pointer, key)`` for each item of a list or each entry of an object."""
    if isinstance(value, _Located):
        return [(x, value.pointers[i], i) for i, x in enumerate(value)]
    if isinstance(value, list):
        return [(x, child(where, i), i) for i, x in enumerate(value)]
    if isinstance(value, dict):
        return [(x, child(where, k), k) for k, x in value.items()]
    return []


def _each(node: Mapping[str, Any], frame: _Frame, ctx: _Ctx) -> Any:
    value, where = _source(node["$each"], frame, ctx)
    if value is MISSING or value is None:
        return MISSING
    items = _items(value, where, ctx)
    if "sort_by" in node:
        keyed = [(formatters.sort_key(x, node["sort_by"]), i) for i, (x, _, _) in enumerate(items)]
        present = [i for k, i in keyed if k[0] < 2]
        absent = [i for k, i in keyed if k[0] == 2]
        lookup = dict(((i, k) for k, i in keyed))
        present.sort(key=lambda i: lookup[i], reverse=node.get("order") == "desc")
        items = [items[i] for i in present + absent]
    out: list[Any] = []
    for x, p, k in items:
        f = _Frame(x, p, k, frame)
        if "where" in node and not _holds(node["where"], f, ctx):
            continue
        result = _eval(node["do"], f, ctx) if "do" in node else x
        if result is not MISSING:
            out.append(result)
    return out


def _group(node: Mapping[str, Any], frame: _Frame, ctx: _Ctx) -> Any:
    """Items grouped by an id prefix, in ``prefix_map`` order; the rest under ``other``.

    Inside ``do`` the current item is ``{title, count, items}``.
    """
    value, where = _source(node["$group"], frame, ctx)
    if not isinstance(value, list):
        return MISSING
    items = _items(value, where, ctx)
    prefixes: Mapping[str, str] = node["prefix_map"]
    groups: dict[str, list[tuple[Any, str | None]]] = {p: [] for p in prefixes}
    rest: list[tuple[Any, str | None]] = []
    for x, p, _ in items:
        ident = get(x, node["by"])
        hit = next((k for k in prefixes if isinstance(ident, str) and ident.startswith(k)), None)
        (groups[hit] if hit is not None else rest).append((x, p))
    ordered = [(prefixes[k], g) for k, g in groups.items() if g]
    if rest and isinstance(node.get("other"), str):
        ordered.append((node["other"], rest))
    out: list[Any] = []
    for title, members in ordered:
        listed = _Located([x for x, _ in members], [p for _, p in members])
        f = _Frame({"title": title, "count": len(listed), "items": listed}, None, title, frame)
        result = _eval(node.get("do", {"$path": ""}), f, ctx)
        if result is not MISSING:
            out.append(result)
    return out


# --- reads ----------------------------------------------------------------------------


def _read(node: Mapping[str, Any], frame: _Frame, ctx: _Ctx) -> Any:
    arg = node["$read"]
    key = _eval(arg["key"], frame, ctx) if "key" in arg else None
    found = ctx.reads(arg["kind"], key if isinstance(key, str) else None)
    if found is None or (("key" in arg) and not isinstance(key, str)):
        return MISSING
    ref, content = found
    if arg.get("ref") is True:
        return ref
    value = get(content, arg.get("path", ""))
    if "match" in arg:
        ptr, want_t = arg["match"]
        want = _eval(want_t, frame, ctx)
        hit = (
            next((x for x in value if get(x, ptr) == want), MISSING)
            if isinstance(value, list)
            else MISSING
        )
        value = hit
    if "get" in arg and value is not MISSING:
        value = get(value, arg["get"])
    if value is MISSING or value is None:
        return _eval(node["default"], frame, ctx) if "default" in node else MISSING
    return _formatted(node, value, ctx)


# --- evaluation -----------------------------------------------------------------------


def _list(items: list[Any], frame: _Frame, ctx: _Ctx) -> list[Any]:
    out: list[Any] = []
    for t in items:
        result = _eval(t, frame, ctx)
        if result is MISSING:
            continue
        if isinstance(t, dict) and operator_of(t) in _SPLICE and isinstance(result, list):
            out.extend(r for r in result if r is not MISSING)
        else:
            out.append(result)
    return out


def _shape(t: Mapping[str, Any], frame: _Frame, ctx: _Ctx) -> Shape:
    """The spec's ``text``, ``note`` and ``highlight`` templates, each read in an entry's frame."""

    def hook(name: str) -> Callable[[dict[str, Any], str | None], str | None] | None:
        template = t.get(name)
        if template is None:
            return None

        def run(entry: dict[str, Any], pointer: str | None) -> str | None:
            got = _eval(template, _Frame(entry, pointer, None, frame), ctx)
            return got if isinstance(got, str) else None

        return run

    return Shape(text=hook("text"), note=hook("note"), highlight=hook("highlight"))


def _typed_complete(obj: dict[str, Any]) -> bool:
    """A typed object has every field it needs, and none of them is an empty list."""
    kind = obj.get("type")
    if not isinstance(kind, str):
        return True
    if not all(k in obj for k in REQUIRED.get(kind, ())):
        return False
    return all(obj[k] not in ([], "") for k in NONEMPTY.get(kind, ()))


def _eval(t: Any, frame: _Frame, ctx: _Ctx) -> Any:
    if isinstance(t, list):
        return _list(t, frame, ctx)
    if not isinstance(t, dict):
        return t
    op = operator_of(t)
    if op is None:
        out = {}
        for k, v in t.items():
            r = _eval(v, frame, ctx)
            if r is not MISSING:
                out[k] = r
        kind = out.get("type")
        for k in STRINGS.get(kind, ()) if isinstance(kind, str) else ():
            if k in out and not isinstance(out[k], str):
                v = out.pop(k)
                if isinstance(v, int | float) and not isinstance(v, bool):
                    out[k] = str(v)
        if isinstance(kind, str) and kind in POINTER_FIELD and "pointer" not in out:
            found = _bound_pointer(t.get(POINTER_FIELD[kind]), frame, ctx)
            if found:
                out["pointer"] = found
        return out if _typed_complete(out) else MISSING
    return _binding(t, op, frame, ctx)


def _bound_pointer(t: Any, frame: _Frame, ctx: _Ctx) -> str | None:
    """The content pointer of the one value template ``t`` binds, or None.

    ``$path``, ``$first`` (the alternative that held a value) and ``$inline`` bind one value;
    a default, a join or anything computed binds none, and so does a value from a read.
    """
    if not isinstance(t, dict):
        return None
    op = operator_of(t)
    if op in ("$path", "$first"):
        value, where = _value_binding(t, op, frame, ctx)
    elif op == "$inline":
        value, where = _source(t[op], frame, ctx)
    else:
        return None
    return None if value is MISSING else value_pointer(value, where)


def _binding(t: Mapping[str, Any], op: str, frame: _Frame, ctx: _Ctx) -> Any:
    if op in ("$path", "$first"):
        return _value_binding(t, op, frame, ctx)[0]
    if op == "$read":
        return _read(t, frame, ctx)
    if op == "$key":
        return MISSING if frame.key is None else _formatted(t, frame.key, ctx)
    if op == "$each":
        return _each(t, frame, ctx)
    if op == "$group":
        return _group(t, frame, ctx)
    if op == "$if":
        branch = "then" if _holds(t["$if"], frame, ctx) else "else"
        return _eval(t[branch], frame, ctx) if branch in t else MISSING
    if op == "$join":
        parts = [_eval(p, frame, ctx) for p in t["$join"]]
        texts = [str(p) for p in parts if isinstance(p, str | int | float) and str(p)]
        return str(t.get("sep", "")).join(texts) if texts else MISSING
    if op == "$concat":
        out: list[Any] = []
        for part in t["$concat"]:
            r = _eval(part, frame, ctx)
            if isinstance(r, list):
                out.extend(x for x in r if x is not MISSING)
            elif r is not MISSING:
                out.append(r)
        return out
    if op == "$merge":
        merged: dict[str, Any] = {}
        for part in t["$merge"]:
            r = _eval(part, frame, ctx)
            if isinstance(r, dict):
                merged.update(r)
        return merged
    if op == "$object":
        value, where = _source(t["$object"], frame, ctx)
        obj: dict[str, Any] = {}
        for x, p, k in _items(value, where, ctx):
            f = _Frame(x, p, k, frame)
            name = _eval(t.get("key", {"$key": True}), f, ctx)
            v = _eval(t.get("value", {"$path": ""}), f, ctx)
            if name is not MISSING and v is not MISSING:
                obj[str(name)] = v
        return obj
    value, where = _source(t[op], frame, ctx)
    if value is MISSING:
        return MISSING
    shape = _shape(t, frame, ctx)
    if op == "$inline":
        return inline(value, where, ctx.env, stack=t.get("stack") is True, shape=shape)
    if op == "$entries":
        return entry_blocks(value, where, ctx.env, shape=shape)
    # $cite
    return cite_run(value, where, ctx.env) if isinstance(value, dict) else MISSING
