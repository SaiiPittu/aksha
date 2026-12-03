"""Sourced values, unknowns and cites as inline runs or entry blocks (ADR-P33 V4).

This is what ``$inline``, ``$entries`` and ``$cite`` render. Only grounding's shapes are
known here (ADR-P13): a sourced value (``{value | statement, cite?, label?, date?, page?}``),
an explicit unknown (flat ``{question, reason}`` or wrapped ``{unknown: {...}}``), a bare
cite, and a *pointer-only* entry ``{cite: {artifact, path}}`` that says "the value is in that
other output". An agent's own shape (a listed price, say) is composed by its spec: the
caller's :class:`Shape` gives each entry's text, note and highlight from templates.

A pointer-only entry is resolved against the version it names, through the caller's
``resolve``: the entry found there is inlined and marked as coming from that output. One
that cannot be found, or that leads back to a cite already followed (a cycle) or past
:data:`MAX_DEPTH` hops, is a link "see <ref>" instead, never a blank and never an error.

Total: no content, however drifted, raises; a value of an unexpected type renders as text
or not at all. Every text stays plain text; quotes pass through ``strip_html`` because
fetched pages can leave markup in them.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from aksha.runtime.views.formatters import enum_label, strip_html
from aksha.runtime.views.pointers import MISSING, child, get

Json = dict[str, Any]
Resolve = Callable[[str], Any]
"""An artifact ref (``notes.line/n1@v2``) -> that version's content, or None."""
Hook = Callable[[Json, str | None], str | None]
"""An entry (resolved, when it was a pointer) and its pointer -> a text, or None."""

MAX_DEPTH = 4
"""How many pointer-only hops are followed before the entry is shown as a link."""


@dataclass(frozen=True)
class Shape:
    """How a spec composes an entry: its text, the muted note after it, the value to mark."""

    text: Hook | None = None
    note: Hook | None = None
    highlight: Hook | None = None


PLAIN = Shape()


@dataclass
class Env:
    """What rendering a value needs beside it: the bound citations and the store's versions."""

    resolve: Resolve
    cites: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    """Content pointer of a cite -> ``{n, record_id, target, quote, form}`` (the read's list)."""
    labels: Mapping[str, str] = field(default_factory=dict)
    """The spec's own words for enum values (``labels``), before the runtime's."""


_TONES = {"inference": "muted", "fact": "info"}
"""A claim's label tone; any other label (a claim the source makes about itself) is ``warn``."""
_CITE_KEYS = frozenset({"quote", "span", "artifact", "path", "statement", "record_id", "file"})
_Seen = frozenset[tuple[str, str]]


def _is_obj(v: Any) -> bool:
    return isinstance(v, dict)


def _scalar(v: Any) -> bool:
    return isinstance(v, str | int | float | bool)


def _word(value: str, env: Env) -> str:
    return str(enum_label(value, env.labels))


def unknown_of(v: Any) -> Json | None:
    """An explicit unknown, flat or wrapped, as ``{question, reason?, status?, cite?}``."""
    if not _is_obj(v):
        return None
    inner = v.get("unknown")
    if _is_obj(inner) and isinstance(inner.get("question"), str):
        out: Json = {"question": inner["question"]}
        for k in ("reason", "status"):
            if isinstance(inner.get(k), str):
                out[k] = inner[k]
        cite = v.get("cite", inner.get("cite"))
        if _is_obj(cite):
            out["cite"] = cite
        return out
    if (
        isinstance(v.get("question"), str)
        and "value" not in v
        and "statement" not in v
        and (isinstance(v.get("reason"), str) or v.get("status") in ("unknown", "not_checked"))
    ):
        out = {"question": v["question"]}
        for k in ("reason", "status"):
            if isinstance(v.get(k), str):
                out[k] = v[k]
        if _is_obj(v.get("cite")):
            out["cite"] = v["cite"]
        return out
    return None


def pointer_only(v: Any) -> Json | None:
    """``{cite: {artifact, path}}`` (with at most a kind or label beside it), or None."""
    if not _is_obj(v) or not _is_obj(v.get("cite")):
        return None
    cite = v["cite"]
    if not isinstance(cite.get("artifact"), str) or set(v) - {"cite", "kind", "label"}:
        return None
    path = cite.get("path")
    return {"artifact": cite["artifact"], "path": path if isinstance(path, str) else ""}


def is_cite(v: Any) -> bool:
    """A bare cite object: a span, an artifact, a statement, or a quote from a file."""
    if not _is_obj(v) or not v or set(v) - _CITE_KEYS:
        return False
    return any(isinstance(v.get(k), str) for k in ("span", "artifact", "statement")) or (
        isinstance(v.get("quote"), str) and isinstance(v.get("file"), str)
    )


def _plain_text(v: Json) -> str | None:
    if _scalar(v.get("value")):
        return str(v["value"])
    if isinstance(v.get("statement"), str):
        return str(v["statement"])
    return None


def value_pointer(v: Any, pointer: str | None) -> str | None:
    """The pointer of the content value a person sees for ``v`` at ``pointer``, or None.

    A sourced value's own ``value`` (or its ``statement``), else ``v`` itself when it is a
    scalar. None for a cite, an object with no one value, and the content root. A block
    carries it as ``pointer``, so a correction can name exactly that value (ADR-P05 C1);
    the web shell's generic expander computes the same pointer (``valuePointer``).
    """
    if not pointer:
        return None
    if _is_obj(v):
        if is_cite(v):
            return None
        if v.get("value") is not None:
            return child(pointer, "value")
        return child(pointer, "statement") if isinstance(v.get("statement"), str) else None
    return pointer if _scalar(v) else None


def _with_pointer(block: Json, pointer: str | None) -> Json:
    if pointer:
        block["pointer"] = pointer
    return block


def _hook(hook: Hook | None, v: Json, pointer: str | None) -> str | None:
    got = hook(v, pointer) if hook is not None else None
    return got if isinstance(got, str) and got else None


def _text(v: Json, pointer: str | None, shape: Shape) -> str | None:
    return _hook(shape.text, v, pointer) or _plain_text(v)


def cite_run(
    c: Any,
    pointer: str | None,
    env: Env,
    *,
    highlight: str | None = None,
    meta: Json | None = None,
) -> Json | None:
    """A cite object at ``pointer`` as a ``cite`` inline, numbered when the read bound it."""
    if not _is_obj(c):
        return None
    bound = env.cites.get(pointer) if pointer is not None else None
    form = (
        "artifact"
        if isinstance(c.get("artifact"), str)
        else "statement"
        if isinstance(c.get("statement"), str)
        else "file"
        if isinstance(c.get("file"), str) and not isinstance(c.get("span"), str)
        else "span"
    )
    run: Json = {"type": "cite", "form": form}
    if bound is not None and isinstance(bound.get("n"), int):
        run["n"] = bound["n"]
    quote = c.get("quote") if isinstance(c.get("quote"), str) else (bound or {}).get("quote")
    if isinstance(quote, str):
        run["quote"] = strip_html(quote)
    target = next((c[k] for k in ("span", "statement") if isinstance(c.get(k), str)), None)
    if target is None and form != "artifact":  # an artifact cite's bound target is its ref
        target = (bound or {}).get("target")
    if isinstance(target, str):
        run["target"] = target
    record = (bound or {}).get("record_id")
    if isinstance(record, str):
        run["recordId"] = record
    for k in ("artifact", "path", "file"):
        if isinstance(c.get(k), str):
            run[k] = c[k]
    if highlight:
        run["highlight"] = highlight
    for k, x in (meta or {}).items():
        if isinstance(x, str) and x:
            run[k] = x
    return run


def _source_meta(v: Json) -> Json:
    """What a sourced value says about its source, shown in the chip's hover card."""
    return {
        "label": v.get("label"),
        "passage": v.get("passage"),
        "date": v.get("date", v.get("published")),
        "page": v.get("page", v.get("record")),
    }


def _from_label(ref: str) -> str:
    """``notes.line/n1@v2`` -> ``from line``."""
    kind = ref.split("@")[0].split("/")[0]
    return f"from {kind.split('.', 1)[-1].replace('_', ' ')}"


def _link(target: Json) -> Json:
    return {"type": "ref", "ref": target["artifact"], "label": f"see {target['artifact']}"}


def _resolved(target: Json, env: Env, seen: _Seen) -> Any:
    """The entry a pointer-only cite names, or MISSING: not found, a cycle, or too deep."""
    key = (target["artifact"], target["path"])
    if key in seen or len(seen) >= MAX_DEPTH:
        return MISSING
    try:
        content = env.resolve(target["artifact"])
    except Exception:  # a resolver that cannot read the ref shows the link, never a 500
        return MISSING
    if content is None:
        return MISSING
    found = get(content, target["path"])
    return MISSING if found is None else found


def _unknown_runs(u: Json, pointer: str | None, env: Env) -> list[Json]:
    runs: list[Json] = [{"type": "pill", "text": f"? {u['question']}", "tone": "muted"}]
    if isinstance(u.get("reason"), str):
        runs.append({"type": "text", "text": _word(u["reason"], env).lower(), "muted": True})
    elif isinstance(u.get("status"), str) and u["status"] != "unknown":
        runs.append({"type": "text", "text": _word(u["status"], env).lower(), "muted": True})
    chip = cite_run(u.get("cite"), child(pointer, "cite"), env)
    return runs + ([chip] if chip else [])


def _artifact_cite(found: Any, target: Json, pointer: str | None, env: Env, shape: Shape) -> Json:
    """The chip of a resolved entry: it opens the output it came from, and shows its quote."""
    obj: Json = found if _is_obj(found) else {}
    inner: Json = obj["cite"] if _is_obj(obj.get("cite")) else {}
    meta = _source_meta(obj)
    highlight = _hook(shape.highlight, obj, None) or _text(obj, None, shape) if obj else None
    cite: Json = {"artifact": target["artifact"], "path": target["path"]}
    if isinstance(inner.get("quote"), str):
        cite["quote"] = inner["quote"]
    if isinstance(inner.get("span"), str):
        meta["target"] = inner["span"]
    run = cite_run(cite, child(pointer, "cite"), env, highlight=highlight, meta=meta)
    assert run is not None
    return run


def inline(
    v: Any,
    pointer: str | None,
    env: Env,
    *,
    stack: bool = False,
    shape: Shape = PLAIN,
    seen: _Seen = frozenset(),
) -> list[Json]:
    """``v`` (at ``pointer`` in the content, None outside it) as inline runs."""
    if v is MISSING:
        return []
    if isinstance(v, list):
        out: list[Json] = []
        for i, x in enumerate(v):
            runs = inline(x, child(pointer, i), env, shape=shape, seen=seen)
            if not runs:
                continue
            if out and stack:
                out.append({"type": "text", "text": "", "newline": True})
            out.extend(runs)
        return out
    if v is None:
        return [{"type": "text", "text": "Not filled", "muted": True}]
    if isinstance(v, bool):
        return [{"type": "text", "text": "Yes" if v else "No"}]
    if isinstance(v, str | int | float):
        return [{"type": "text", "text": str(v)}]
    if not _is_obj(v):
        return []
    target = pointer_only(v)
    if target is not None:
        found = _resolved(target, env, seen)
        if found is MISSING:
            return [_link(target)]
        deeper = seen | {(target["artifact"], target["path"])}
        runs = [
            r for r in inline(found, None, env, shape=shape, seen=deeper) if r["type"] != "cite"
        ]
        mark = {"type": "text", "text": _from_label(target["artifact"]), "muted": True}
        return [*runs, mark, _artifact_cite(found, target, pointer, env, shape)]
    u = unknown_of(v)
    if u is not None:
        return _unknown_runs(u, pointer, env)
    if is_cite(v):
        chip = cite_run(v, pointer, env)
        return [chip] if chip else []
    value = _text(v, pointer, shape)
    if value is not None:
        runs = [{"type": "text", "text": value}]
        note = _hook(shape.note, v, pointer)
        if note:
            runs.append({"type": "text", "text": f"· {note}", "muted": True})
        label = v.get("label")
        if isinstance(label, str) and label != "fact":
            tone = _TONES.get(label, "warn")
            runs.append({"type": "pill", "text": _word(label, env), "tone": tone})
        hl = _hook(shape.highlight, v, pointer) or value
        chip = cite_run(
            v.get("cite"), child(pointer, "cite"), env, highlight=hl, meta=_source_meta(v)
        )
        return runs + ([chip] if chip else [])
    # Anything else: "Key value · Key value", so nothing it holds is lost.
    out = []
    for i, (k, x) in enumerate(v.items()):
        out.append(
            {"type": "text", "text": f"{'· ' if i else ''}{_word(str(k), env)}", "muted": True}
        )
        out.extend(inline(x, child(pointer, k), env, shape=shape, seen=seen))
    return out


def entry_blocks(
    v: Any, pointer: str | None, env: Env, *, shape: Shape = PLAIN, seen: _Seen = frozenset()
) -> list[Json]:
    """``v`` (one entry or a list of them) as ``entry_line`` and ``unknown`` blocks."""
    if v is MISSING:
        return []
    if isinstance(v, list):
        return [
            b
            for i, x in enumerate(v)
            for b in entry_blocks(x, child(pointer, i), env, shape=shape, seen=seen)
        ]
    target = pointer_only(v)
    if target is not None:
        found = _resolved(target, env, seen)
        if found is MISSING:
            return [{"type": "paragraph", "text": [_link(target)]}]
        deeper = seen | {(target["artifact"], target["path"])}
        inner = entry_blocks(found, None, env, shape=shape, seen=deeper)
        for b in inner:
            if b["type"] in ("entry_line", "unknown"):
                b["cite"] = _artifact_cite(found, target, pointer, env, shape)
            if b["type"] == "entry_line":
                b["from_artifact"] = target["artifact"]
        return inner
    u = unknown_of(v)
    if u is not None:
        block: Json = {"type": "unknown", "question": u["question"]}
        if isinstance(u.get("reason"), str):
            block["reason"] = u["reason"]
        chip = cite_run(u.get("cite"), child(pointer, "cite"), env)
        if chip:
            block["cite"] = chip
        return [_with_pointer(block, pointer)]
    value = _text(v, pointer, shape) if _is_obj(v) else None
    if value is not None:
        line: Json = {"type": "entry_line", "value": value}
        if isinstance(v.get("label"), str):
            line["label"] = v["label"]
        meta = _source_meta(v)
        if isinstance(meta["date"], str):
            line["date"] = meta["date"]
        if isinstance(meta["page"], str):
            line["page"] = meta["page"]
        note = _hook(shape.note, v, pointer)
        if note:
            line["note"] = note
        hl = _hook(shape.highlight, v, pointer) or value
        chip = cite_run(v.get("cite"), child(pointer, "cite"), env, highlight=hl, meta=meta)
        if chip:
            line["cite"] = chip
        return [_with_pointer(line, value_pointer(v, pointer))]
    runs = inline(v, pointer, env, shape=shape, seen=seen)
    if not runs:
        return []
    return [_with_pointer({"type": "paragraph", "text": runs}, value_pointer(v, pointer))]
