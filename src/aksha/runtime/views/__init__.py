"""Artifact views: per-kind view specs expanded into a block document (ADR-P33).

``spec`` holds the fixed spec schema, the block vocabulary and the template grammar the
loader checks; ``expand`` turns a spec and an artifact's content into blocks; ``entries``
renders sourced values, unknowns and cites, resolving an artifact cite against the version
it names; ``formatters`` is the fixed formatter list; ``index`` picks a kind's spec.
"""

from __future__ import annotations

from aksha.runtime.views.expand import Document, ReadLookup, expand
from aksha.runtime.views.index import ViewIndex, ViewSpec, local_name
from aksha.runtime.views.spec import OTHER_FIELDS, VIEW_SCHEMA, spec_refusals

__all__ = [
    "OTHER_FIELDS",
    "VIEW_SCHEMA",
    "Document",
    "ReadLookup",
    "ViewIndex",
    "ViewSpec",
    "expand",
    "local_name",
    "spec_refusals",
]
