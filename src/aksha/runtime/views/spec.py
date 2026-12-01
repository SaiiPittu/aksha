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
        "blocks": {"type": "array", "items": {"type": "object"}},
    },
}
"""The fixed shape of a spec file. The templates inside ``blocks`` are checked by
:func:`spec_refusals`, since JSON Schema cannot say "one operator key per binding"."""

BLOCK_TYPES: Final[frozenset[str]] = frozenset(
    {
        "doc_header", "heading", "paragraph", "pull_quote", "properties", "stat_strip",
        "progress", "callout", "list", "field_list", "table", "cards", "quote_list", "claim",
        "entry_line", "unknown", "absence", "timeline", "state_grid", "diff_summary",
        "section", "raw_hint",
    }
)  # fmt: skip
"""The closed block vocabulary, as ``web/src/app/views/document/types.ts`` declares it."""

INLINE_TYPES: Final[frozenset[str]] = frozenset({"text", "pill", "cite", "ref", "file", "date"})
"""The inline runs a cell, a property value or a list item holds."""

OTHER_FIELDS: Final = "other_fields"
"""The one block the server adds that no spec writes: the top-level keys the spec left
unbound, as JSON pointers, rendered by the shell's generic expander (ADR-P33 V5)."""

REQUIRED: Final[Mapping[str, tuple[str, ...]]] = {
    "text": ("text",),
    "pill": ("text",),
    "ref": ("ref",),
    "file": ("path",),
    "date": ("iso",),
    "cite": ("form",),
    "heading": ("text",),
    "paragraph": ("text",),
    "pull_quote": ("text",),
    "properties": ("rows",),
    "stat_strip": ("items",),
    "callout": ("title",),
    "list": ("items",),
    "table": ("columns", "rows"),
    "cards": ("items",),
    "entry_line": ("value",),
    "unknown": ("question",),
    "absence": ("statement",),
    "section": ("title", "children"),
}
"""The fields a typed object cannot render without: one whose binding came back absent, or
an empty list, is left out, never sent half-filled."""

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
    "$inline": frozenset({"stack"}),
    "$entries": frozenset(),
    "$cite": frozenset(),
}
"""Every binding operator and the modifier keys it takes. ``$path``, ``$first``, ``$each``,
``$read``, ``$if``, ``$fmt`` and ``$group`` are the spec language of the design; ``$key``,
``$object``, ``$concat`` and ``$merge`` build lists and objects from them; ``$inline``,
``$entries`` and ``$cite`` turn a sourced value, an unknown or a cite into inline runs or
entry blocks, resolving an artifact cite against the version it names."""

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
        _template(block, f"blocks/{i}", out)
    return tuple(out)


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
    for k in ("sort_by",):
        if k in node and not _pointer_ok(node[k]):
            out.append(f"{where}/{k}: {node[k]!r} is not a JSON pointer")
    if "order" in node and node["order"] not in ("asc", "desc"):
        out.append(f"{where}/order: asc or desc")
    for k in ("do", "then", "else", "key", "value", "default"):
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
    kind = node.get("type")
    if isinstance(kind, str) and kind not in BLOCK_TYPES and kind not in INLINE_TYPES:
        out.append(f"{where}: unknown block or inline type {kind!r}")
    for k, v in node.items():
        _template(v, f"{where}/{k}", out)
