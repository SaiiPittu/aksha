"""Which view spec a kind gets: its own, else the one bound to its local name (ADR-P33 V6).

Specs bind by the kind's local name, the part after the first dot. An agent that reuses
another agent's kinds under its own namespace (``notes_agent.line`` reusing ``notes``'s
``line``) therefore reads with the same view. A kind's own full name is
looked up first, so two agents may still give one local name different views; when only
the local name matches and the loaded agents bind it to different specs, the first in
sorted kind order is taken, so the choice never depends on load order.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

ViewSpec = Mapping[str, Any]


def local_name(kind: str) -> str:
    """``notes_agent.line`` -> ``line``; a name without a dot is its own local name."""
    return kind.split(".", 1)[1] if "." in kind else kind


class ViewIndex:
    """Full kind name -> spec, with a local-name fallback."""

    def __init__(self, specs: Mapping[str, ViewSpec]) -> None:
        """Index ``specs`` (full kind name -> spec) by full name and by local name."""
        self._full = MappingProxyType(dict(specs))
        local: dict[str, ViewSpec] = {}
        for kind in sorted(specs):
            local.setdefault(local_name(kind), specs[kind])
        self._local = MappingProxyType(local)

    def __call__(self, kind: str) -> ViewSpec | None:
        """The spec for ``kind``, or None when no loaded agent binds one to it."""
        return self._full.get(kind) or self._local.get(local_name(kind))

    def kinds(self) -> tuple[str, ...]:
        """The full kind names that declare a view, sorted."""
        return tuple(sorted(self._full))


EMPTY = ViewIndex({})
