"""The view spec: its fixed schema, the closed block vocabulary, and the template grammar.

A view spec is a JSON file in an agent's ``views/`` folder (ADR-P33 V1). It is data: a
title and a list of block templates. A template is plain JSON whose objects may be
*bindings*, each named by exactly one operator key (``$path``, ``$first``, ``$each`` and
so on, :data:`OPERATORS`) with that operator's modifiers beside it. There are no
expressions and no code: every operator, formatter and block type is from a fixed list,
and :func:`spec_refusals` names anything else, so the loader refuses the spec
``view_invalid`` before any run starts.

Pointers are JSON pointers (RFC 6901) relative to the current item (the content at the top
level, an item inside ``$each``); ``#`` and ``#/...`` always start from the content's root.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from jsonschema import Draft202012Validator

from aksha.runtime.views.formatters import FORMATTERS

VIEW_SCHEMA: Final[Mapping[str, Any]] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "required": ["blocks"],
    "additionalProperties": False,
    "properties": {
        "title": {"type": "string", "minLength": 1},
        "description": {"type": "string"},
        "labels": {"type": "object", "additionalProperties": {"type": "string", "minLength": 1}},
        "blocks": {"type": "array", "items": {"type": "object"}},
    },
}
"""The fixed shape of a spec file. ``labels`` gives the spec's own words for its agent's
enum values (``{"in_use": "In use"}``), so the runtime holds none. The templates
inside ``blocks`` are checked by :func:`spec_refusals`, since JSON Schema cannot say "one
operator key per binding"."""

FIELDS: Final[Mapping[str, Mapping[str, bool]]] = {
    # Blocks: each field, and whether the shell needs it (True) or takes it optionally.
    "doc_header": {"title": True, "subtitle": False, "kind": True, "ref": False, "version": False,
                   "versions": False, "freshness": False, "writer": False, "saved_at": False,
                   "run": False},
    "heading": {"text": True, "level": True, "count": False},
    "paragraph": {"text": True, "tone": False, "pointer": False},
    "pull_quote": {"text": True, "cite": False, "pill": False, "pointer": False},
    "properties": {"rows": True},
    "stat_strip": {"items": True},
    "progress": {"segments": True},
    "callout": {"tone": True, "title": True, "body": False, "icon": False},
    "list": {"items": True, "ordered": False, "checklist": False, "pointers": False},
    "field_list": {"fields": True},
    "table": {"columns": True, "rows": True, "caption": False, "narrow": True},
    "cards": {"items": True, "layout": True},
    "quote_list": {"quotes": True, "show": True},
    "claim": {"text": True, "label": True, "evidence": True, "id": False, "details": False,
              "pointer": False},
    "entry_line": {"value": True, "label": False, "date": False, "page": False, "cite": False,
                   "from_artifact": False, "note": False, "pointer": False},
    "unknown": {"question": True, "reason": False, "cite": False, "checked": False,
                "extra": False, "pointer": False},
    "absence": {"statement": True, "scope": False, "not_new": False},
    "timeline": {"events": True},
    "state_grid": {"rows": True, "cols": True, "cells": True, "legend": False, "row_flag": False},
    "diff_summary": {"reasons": True, "ref_bumps": True, "groups": True, "truncated": False},
    "section": {"title": True, "collapsed": False, "count": False, "children": True},
    "raw_hint": {"pointer": True},
    # Inline runs.
    "text": {"text": True, "strong": False, "muted": False, "mono": False, "newline": False},
    "pill": {"text": True, "tone": False, "icon": False},
    "cite": {"n": False, "form": True, "quote": False, "target": False, "recordId": False,
             "artifact": False, "path": False, "file": False, "highlight": False, "label": False,
             "passage": False, "page": False, "date": False},
    "ref": {"ref": True, "label": False},
    "file": {"path": True},
    "date": {"iso": True, "relative": False},
}  # fmt: skip
"""Every block and inline type the shell renders, with its fields, exactly as
``web/src/app/views/document/types.ts`` declares them (a test parses that file and compares).
A block's ``pointer`` (a list's ``pointers``, one per item) is the JSON pointer of the content
value it shows, never shown as text; the expander sets it (:data:`POINTER_FIELD`)."""

POINTER_FIELD: Final[Mapping[str, str]] = {
    "paragraph": "text", "pull_quote": "text", "claim": "text", "entry_line": "value",
    "unknown": "question",
}  # fmt: skip
"""The field whose bound value a block's ``pointer`` names, for the blocks that carry one."""

INLINE_TYPES: Final[frozenset[str]] = frozenset({"text", "pill", "cite", "ref", "file", "date"})
"""The inline runs a cell, a property value or a list item holds."""

BLOCK_TYPES: Final[frozenset[str]] = frozenset(FIELDS) - INLINE_TYPES
"""The closed block vocabulary."""

OTHER_FIELDS: Final = "other_fields"
"""The one block the server adds that no spec writes: the top-level keys the spec left
unbound, as JSON pointers, rendered by the shell's generic expander (ADR-P33 V5)."""

REQUIRED: Final[Mapping[str, tuple[str, ...]]] = {
    t: tuple(k for k, needed in f.items() if needed) for t, f in FIELDS.items()
}
"""The fields a typed object cannot render without: one whose binding came back absent is
left out, never sent half-filled."""

NONEMPTY: Final[Mapping[str, tuple[str, ...]]] = {
    "pill": ("text",), "ref": ("ref",), "heading": ("text",),
    "paragraph": ("text",), "pull_quote": ("text",), "properties": ("rows",),
    "stat_strip": ("items",), "callout": ("title",), "list": ("items",),
    "table": ("columns", "rows"), "cards": ("items",), "entry_line": ("value",),
    "unknown": ("question",), "absence": ("statement",), "section": ("title", "children"),
}  # fmt: skip
STRINGS: Final[Mapping[str, tuple[str, ...]]] = {
    "text": ("text",), "pill": ("text", "icon"), "ref": ("ref", "label"), "file": ("path",),
    "date": ("iso",), "heading": ("text",), "pull_quote": ("text",), "callout": ("title", "icon"),
    "table": ("caption",),
    "entry_line": ("value", "label", "date", "page", "from_artifact", "note"),
    "unknown": ("question", "reason"), "absence": ("statement", "scope"), "section": ("title",),
    "raw_hint": ("pointer",), "claim": ("text", "label", "id"), "doc_header": ("title", "kind"),
}  # fmt: skip
"""The fields the shell reads as text: a number bound there is written as text, and any
other value leaves the field out (and the object, when the field is required)."""

"""The required fields that say nothing when empty: an empty one drops the object too. A
``text`` run is not among them, since an empty one with ``newline`` is a line break."""

_VALUE_MODS = frozenset({"$fmt", "by", "order", "default"})
OPERATORS: Final[Mapping[str, frozenset[str]]] = {
    "$path": _VALUE_MODS,
    "$first": _VALUE_MODS,
    "$read": _VALUE_MODS,
    "$key": frozenset({"$fmt"}),
    "$each": frozenset({"do", "where", "sort_by", "order"}),
    "$group": frozenset({"by", "prefix_map", "other", "do"}),
    "$if": frozenset({"then", "else"}),
    "$object": frozenset({"key", "value"}),
    "$concat": frozenset(),
    "$merge": frozenset(),
    "$inline": frozenset({"stack", "text", "note", "highlight"}),
    "$entries": frozenset({"text", "note", "highlight"}),
    "$join": frozenset({"sep"}),
    "$cite": frozenset(),
}
"""Every binding operator and the modifier keys it takes. ``$path``, ``$first``, ``$each``,
``$read``, ``$if``, ``$fmt`` and ``$group`` are the spec language of the design; ``$key``,
``$object``, ``$concat``, ``$merge`` and ``$join`` build lists, objects and strings from
them; ``$inline``, ``$entries`` and ``$cite`` turn a sourced value, an unknown or a cite
into inline runs or entry blocks, resolving an artifact cite against the version it names.
``text``, ``note`` and ``highlight`` beside ``$inline`` or ``$entries`` are templates read
in each entry, so a spec composes its agent's own shapes (a listed price) as data."""

BLOCK_OPERATORS: Final[frozenset[str]] = frozenset(
    {"$each", "$group", "$if", "$concat", "$entries"}
)
"""The operators that may stand where a block goes; each must yield blocks."""

CONDITIONS: Final[frozenset[str]] = frozenset(
    {"exists", "nonempty", "truthy", "eq", "in", "not", "any", "all"}
)
READ_KEYS: Final[frozenset[str]] = frozenset({"kind", "key", "path", "match", "get", "ref"})

_VALIDATOR = Draft202012Validator(dict(VIEW_SCHEMA))


def operator_of(node: Mapping[str, Any]) -> str | None:
    """The operator key of a binding, or None for a plain object."""
    ops = [k for k in node if k in OPERATORS]
    return ops[0] if len(ops) == 1 else None


def _pointer_ok(text: object) -> bool:
    if not isinstance(text, str):
        return False
    rest = text[1:] if text.startswith("#") else text
    return rest == "" or rest.startswith("/")


def spec_refusals(spec: object) -> tuple[str, ...]:
    """Every reason ``spec`` is not a valid view spec, as messages; empty when it is valid."""
    if not isinstance(spec, Mapping):
        return ("a view spec is a JSON object",)
    errors = [
        f"{'/'.join(str(p) for p in e.absolute_path) or 'spec'}: {e.message}"
        for e in sorted(_VALIDATOR.iter_errors(dict(spec)), key=lambda e: list(e.absolute_path))
    ]
    if errors:
        return tuple(errors)
    out: list[str] = []
    for i, block in enumerate(spec["blocks"]):
        _block(block, f"blocks/{i}", out)
    return tuple(out)


def _block(node: object, where: str, out: list[str]) -> None:
    """Where a block goes: a typed block, or an operator that yields blocks.

    A bare value binding (``$path``), an inline run or an object with no literal ``type``
    there would reach the shell as something it cannot render, so each is refused.
    """
    if isinstance(node, list):
        for i, t in enumerate(node):
            _block(t, f"{where}/{i}", out)
        return
    if not isinstance(node, Mapping):
        out.append(f"{where}: a block is an object with a type, or a binding that yields blocks")
        return
    op = operator_of(node)
    if op is None and any(k in OPERATORS for k in node):
        _template(node, where, out)  # reports "one operator per binding"
        return
    if op is not None:
        if op not in BLOCK_OPERATORS:
            message = (
                f"{where}: {op} yields a value, not a block; use one of {sorted(BLOCK_OPERATORS)}"
            )
            out.append(message)
            return
        rest = {
            k: v for k, v in node.items() if k not in ("do", "then", "else") or op == "$entries"
        }
        if op == "$concat":
            arg = node["$concat"]
            if not isinstance(arg, list):
                out.append(f"{where}/$concat: takes a list")
            else:
                _block(arg, f"{where}/$concat", out)
            return
        _template(rest, where, out)
        for k in ("do", "then", "else"):
            if k in node and op != "$entries":
                _block(node[k], f"{where}/{k}", out)
        return
    kind = node.get("type")
    if not isinstance(kind, str) or kind not in BLOCK_TYPES:
        shown = "no literal type" if not isinstance(kind, str) else f"type {kind!r}"
        out.append(f"{where}: a block has a literal type from {sorted(BLOCK_TYPES)}, not {shown}")
        return
    _template(node, where, out)


def _source(value: object, where: str, out: list[str]) -> None:
    """A source: a pointer, or a binding that yields a value."""
    if isinstance(value, str):
        if not _pointer_ok(value):
            out.append(f"{where}: {value!r} is not a JSON pointer ('', '/a', '#' or '#/a')")
        return
    if isinstance(value, Mapping) and operator_of(value) is not None:
        _template(value, where, out)
        return
    out.append(f"{where}: a source is a JSON pointer or a binding")


def _fmt(value: object, where: str, out: list[str]) -> None:
    names = value if isinstance(value, list) else [value]
    for name in names:
        if name not in FORMATTERS:
            out.append(f"{where}: unknown formatter {name!r}; one of {', '.join(FORMATTERS)}")


def _condition(value: object, where: str, out: list[str]) -> None:
    if not isinstance(value, Mapping) or len(value) != 1 or next(iter(value)) not in CONDITIONS:
        out.append(f"{where}: a condition is one of {', '.join(sorted(CONDITIONS))}")
        return
    op, arg = next(iter(value.items()))
    if op in ("exists", "nonempty", "truthy"):
        _source(arg, f"{where}/{op}", out)
    elif op in ("eq", "in"):
        if not isinstance(arg, list) or len(arg) != 2:
            out.append(f"{where}/{op}: takes [source, value]")
        else:
            _source(arg[0], f"{where}/{op}/0", out)
            if op == "in" and not isinstance(arg[1], list):
                out.append(f"{where}/in/1: takes a list of values")
    elif op == "not":
        _condition(arg, f"{where}/not", out)
    elif not isinstance(arg, list) or not arg:
        out.append(f"{where}/{op}: takes a list of conditions")
    else:
        for i, c in enumerate(arg):
            _condition(c, f"{where}/{op}/{i}", out)


def _read(value: object, where: str, out: list[str]) -> None:
    if not isinstance(value, Mapping) or not isinstance(value.get("kind"), str):
        out.append(f"{where}: $read names a kind: {{'kind': 'scope', 'path': '/themes'}}")
        return
    for k in value:
        if k not in READ_KEYS:
            out.append(f"{where}: $read takes {', '.join(sorted(READ_KEYS))}, not {k!r}")
    if "ref" in value and value["ref"] is not True:
        out.append(f"{where}/ref: takes true")
    for k in ("path", "get"):
        if k in value and not _pointer_ok(value[k]):
            out.append(f"{where}/{k}: {value[k]!r} is not a JSON pointer")
    if "key" in value:
        _template(value["key"], f"{where}/key", out)
    match = value.get("match")
    if match is not None:
        if not isinstance(match, list) or len(match) != 2 or not _pointer_ok(match[0]):
            out.append(f"{where}/match: takes [pointer, value]")
        else:
            _template(match[1], f"{where}/match/1", out)


def _binding(node: Mapping[str, Any], op: str, where: str, out: list[str]) -> None:
    allowed = OPERATORS[op]
    for k in node:
        if k != op and k not in allowed:
            out.append(f"{where}: {op} takes {sorted(allowed) or 'no modifiers'}, not {k!r}")
    arg = node[op]
    if "$fmt" in node:
        _fmt(node["$fmt"], f"{where}/$fmt", out)
    if op in ("$path", "$each", "$group", "$inline", "$entries", "$cite", "$object"):
        _source(arg, f"{where}/{op}", out)
    elif op == "$first":
        if not isinstance(arg, list) or not arg:
            out.append(f"{where}/$first: takes a list of sources")
        else:
            for i, s in enumerate(arg):
                _source(s, f"{where}/$first/{i}", out)
    elif op == "$read":
        _read(arg, f"{where}/$read", out)
    elif op == "$key":
        if arg is not True:
            out.append(f"{where}/$key: takes true")
    elif op == "$if":
        _condition(arg, f"{where}/$if", out)
    elif op in ("$concat", "$merge"):
        if not isinstance(arg, list):
            out.append(f"{where}/{op}: takes a list")
        else:
            for i, t in enumerate(arg):
                _template(t, f"{where}/{op}/{i}", out)
    if op == "$each" and "where" in node:
        _condition(node["where"], f"{where}/where", out)
    if op == "$group":
        pm = node.get("prefix_map")
        if not isinstance(pm, Mapping) or not all(isinstance(v, str) for v in pm.values()):
            out.append(f"{where}/prefix_map: maps an id prefix to a title")
        if not _pointer_ok(node.get("by")):
            out.append(f"{where}/by: a JSON pointer in each item")
        if "other" in node and not isinstance(node["other"], str):
            out.append(f"{where}/other: the title of the rest, a string")
    elif "by" in node:
        fmt = node.get("$fmt")
        names: list[Any] = fmt if isinstance(fmt, list) else [fmt]
        if "sort_by" not in names:
            out.append(f"{where}/by: only with $fmt sort_by")
        elif not _pointer_ok(node["by"]):
            out.append(f"{where}/by: {node['by']!r} is not a JSON pointer")
    if op == "$join":
        if not isinstance(arg, list):
            out.append(f"{where}/$join: takes a list")
        else:
            for i, t in enumerate(arg):
                _template(t, f"{where}/$join/{i}", out)
        if "sep" in node and not isinstance(node["sep"], str):
            out.append(f"{where}/sep: a string")
    if "stack" in node and not isinstance(node["stack"], bool):
        out.append(f"{where}/stack: true or false")
    for k in ("sort_by",):
        if k in node and not _pointer_ok(node[k]):
            out.append(f"{where}/{k}: {node[k]!r} is not a JSON pointer")
    if "order" in node and node["order"] not in ("asc", "desc"):
        out.append(f"{where}/order: asc or desc")
    for k in ("do", "then", "else", "key", "value", "default", "text", "note", "highlight"):
        if k in node:
            _template(node[k], f"{where}/{k}", out)


def _template(node: object, where: str, out: list[str]) -> None:
    if isinstance(node, list):
        for i, t in enumerate(node):
            _template(t, f"{where}/{i}", out)
        return
    if not isinstance(node, Mapping):
        return
    ops = [k for k in node if k in OPERATORS]
    strays = [k for k in node if isinstance(k, str) and k.startswith("$") and k not in OPERATORS]
    if strays and not ops:
        out.append(f"{where}: unknown operator {strays[0]!r}; one of {', '.join(OPERATORS)}")
        return
    if len(ops) > 1:
        out.append(f"{where}: one operator per binding, not {ops}")
        return
    if ops:
        _binding(node, ops[0], where, out)
        return
    if "type" in node:
        kind = node["type"]
        if not isinstance(kind, str):
            out.append(f"{where}/type: a literal type, never a binding: content never picks one")
            return
        if kind not in FIELDS:
            out.append(f"{where}: unknown block or inline type {kind!r}")
            return
        for k in node:
            if k != "type" and k not in FIELDS[kind]:
                out.append(f"{where}: {kind} has no field {k!r}; it takes {sorted(FIELDS[kind])}")
        for k in REQUIRED[kind]:
            if k not in node:
                out.append(f"{where}: {kind} needs {k!r}")
    for k, v in node.items():
        _template(v, f"{where}/{k}", out)
