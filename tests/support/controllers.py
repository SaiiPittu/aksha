"""A controller spy for the seam tests (ADR-P32): the workflow controller, watched."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from aksha.runtime.controllers.workflow import WorkflowController
from aksha.runtime.tasks.tree import CompiledTree


@dataclass
class Spy:
    """The workflow controller, with every question asked recorded and any answer replaced."""

    inner: WorkflowController
    calls: list[str] = field(default_factory=list)
    answers: dict[str, Callable[..., Any]] = field(default_factory=dict)

    @property
    def kind(self) -> Any:
        return self.inner.kind

    @property
    def tree(self) -> CompiledTree:
        return self.inner.tree

    def __getattr__(self, name: str) -> Any:
        real = getattr(self.inner, name)

        def asked(*args: Any, **kw: Any) -> Any:
            self.calls.append(name)
            planted = self.answers.get(name)
            return planted(*args, **kw) if planted is not None else real(*args, **kw)

        return asked
