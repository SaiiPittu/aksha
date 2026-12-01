"""The runtime's block vocabulary is the shell's: ``FIELDS`` against ``types.ts`` (ADR-P33 V3).

The load check refuses what the shell cannot render, so the two must agree on every block
and inline type, each field, and which fields are required. This parses
``web/src/app/views/document/types.ts`` (every object type with a literal ``type``) and
compares.
"""

from __future__ import annotations

import re
from pathlib import Path

from aksha.runtime.views.spec import BLOCK_TYPES, FIELDS, INLINE_TYPES, OTHER_FIELDS, REQUIRED

ROOT = Path(__file__).resolve().parents[4]
TYPES = ROOT / "web" / "src" / "app" / "views" / "document" / "types.ts"


def _objects(text: str) -> list[str]:
    """The body of every ``{ ... }`` in ``text`` (outermost first, nested ones too)."""
    out, stack = [], []
    for i, ch in enumerate(text):
        if ch == "{":
            stack.append(i)
        elif ch == "}" and stack:
            out.append(text[stack.pop() + 1 : i])
    return out


def _top_level(body: str) -> str:
    """``body`` with every nested ``{ ... }`` removed."""
    depth, out = 0, []
    for ch in body:
        depth += ch == "{"
        if depth == 0:
            out.append(ch)
        depth -= ch == "}"
    return "".join(out)


def shell_vocabulary() -> dict[str, dict[str, bool]]:
    text = re.sub(r"/\*.*?\*/", "", TYPES.read_text("utf-8"), flags=re.S)
    text = re.sub(r"//[^\n]*", "", text)
    out: dict[str, dict[str, bool]] = {}
    for body in _objects(text):
        flat = _top_level(body)
        m = re.search(r'(?:^|[;{\s])type:\s*"([a-z_]+)"', flat)
        if not m:
            continue
        fields = {
            f: q != "?" for f, q in re.findall(r"(?:^|[;\n,]|\s)(\w+)(\??):", flat) if f != "type"
        }
        out[m.group(1)] = fields
    if 'type: "cite"' in text and "cite" not in out:
        raise AssertionError("the Cite interface was not read")
    return out


def test_types_ts_is_read() -> None:
    vocab = shell_vocabulary()
    assert {"table", "entry_line", "text", "cite", "section"} <= set(vocab)
    assert vocab["table"] == {"columns": True, "rows": True, "caption": False, "narrow": True}


def test_the_runtime_vocabulary_is_the_shells() -> None:
    vocab = shell_vocabulary()
    # The one wire-only block: the server sends it, the shell turns it into "Other fields".
    assert vocab.pop(OTHER_FIELDS) == {"pointers": True}
    assert set(FIELDS) == set(vocab)
    for kind, fields in vocab.items():
        assert dict(FIELDS[kind]) == fields, kind
        assert set(REQUIRED[kind]) == {f for f, need in fields.items() if need}, kind
    assert set(vocab) == BLOCK_TYPES | INLINE_TYPES


def test_the_comparison_bites_on_a_field_the_shell_does_not_have() -> None:
    vocab = shell_vocabulary()
    drifted = {**FIELDS, "table": {**FIELDS["table"], "colour": False}}
    assert dict(drifted["table"]) != vocab["table"]
