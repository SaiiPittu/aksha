"""JSON pointers (RFC 6901) over plain JSON values, and the value that stands for "absent"."""

from __future__ import annotations

from typing import Any, Final


class _Missing:
    """The one absent value: a pointer that reaches nothing, or a binding that renders nothing."""

    _instance: _Missing | None = None

    def __new__(cls) -> _Missing:
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __repr__(self) -> str:
        return "MISSING"

    def __bool__(self) -> bool:
        return False


MISSING: Final = _Missing()


def unescape(token: str) -> str:
    """One reference token: ``~1`` is ``/`` and ``~0`` is ``~``."""
    return token.replace("~1", "/").replace("~0", "~")


def escape(token: str) -> str:
    """The inverse of :func:`unescape`."""
    return token.replace("~", "~0").replace("/", "~1")


def tokens(pointer: str) -> list[str]:
    """The tokens of ``pointer`` (``""`` is the whole value, so no tokens)."""
    return [] if pointer == "" else [unescape(t) for t in pointer.split("/")[1:]]


def is_pointer(text: str) -> bool:
    """A JSON pointer: empty, or starting with ``/``."""
    return text == "" or text.startswith("/")


def get(value: Any, pointer: str) -> Any:
    """The value at ``pointer`` in ``value``, or :data:`MISSING`."""
    if not is_pointer(pointer):
        return MISSING
    cur = value
    for t in tokens(pointer):
        if isinstance(cur, dict):
            if t not in cur:
                return MISSING
            cur = cur[t]
        elif isinstance(cur, list):
            if not t.isdigit() or int(t) >= len(cur) or (len(t) > 1 and t.startswith("0")):
                return MISSING
            cur = cur[int(t)]
        else:
            return MISSING
    return cur


def join(base: str | None, pointer: str) -> str | None:
    """``base`` extended by ``pointer``; None stays None (a value from outside the content)."""
    return None if base is None else base + pointer


def child(base: str | None, key: str | int) -> str | None:
    """``base`` extended by one token."""
    return None if base is None else f"{base}/{escape(str(key))}"
