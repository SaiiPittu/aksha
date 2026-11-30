"""The controller a view or a loop setup uses (ADR-P32 D2): the given one, else the workflow.

``workflow`` is the permanent default: a stop view or a loop setup built without a
controller runs under the workflow controller over its own Task tree, exactly as before
the seam existed.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from aksha.runtime.controllers.ports import Controller
    from aksha.runtime.tasks.tree import CompiledTree


def controller_for(
    tree: CompiledTree, given: Controller | None = None, *, agent: str | None = None
) -> Controller:
    """``given``, or the workflow controller over ``tree`` (``agent`` names the slot owner)."""
    if given is not None:
        return given
    # deferred: the workflow controller wraps the stop-policy and context modules that call this
    from aksha.runtime.controllers.workflow import WorkflowController

    return WorkflowController(tree, agent=agent)
