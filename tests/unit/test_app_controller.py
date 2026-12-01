"""The composition root binds an agent-controller definition with its controller (ADR-P32).

ADR-P32 stage 3 adds the ``controller`` field; stage 7 runs it in the kernel
(``tests/integration/test_agent_controller.py``) and binds it in a session: the bound
agent carries an ``AgentController`` over the agent as this mode limits it, its tree is the
sentinel, and the session reads no Task tree for it. A definition this cut cannot run is
refused with the controller's own code before any store opens, rather than run under the
workflow controller over an empty Task tree.
"""

from __future__ import annotations

import shutil
from dataclasses import replace
from pathlib import Path

import pytest

from aksha.app import DEFAULT_AGENTS, DEFAULT_EXTENSIONS, session_agent
from aksha.runtime.controllers.agent import NO_TREE, AgentController
from aksha.runtime.definitions.loader import LoadedDefinition, load_agents
from aksha.runtime.models.errors import BindRefused
from tests.support.agents import FIXTURES


def _toy_agent(tmp_path: Path) -> LoadedDefinition:
    folder = tmp_path / "agents" / "toy_agent"
    shutil.copytree(FIXTURES / "agents" / "toy_agent", folder,
                    ignore=shutil.ignore_patterns("__pycache__"))  # fmt: skip
    (loaded,) = load_agents([folder], [])
    return loaded


def test_an_agent_controller_definition_binds_with_its_controller(tmp_path: Path) -> None:
    loaded = _toy_agent(tmp_path)
    bound = session_agent(loaded, "fake", turn_factor=2)
    assert isinstance(bound.controller, AgentController)
    assert bound.controller.agent is bound.agent, "the controller holds the limited agent"
    assert bound.agent.budget is not None and loaded.agent.budget is not None
    assert bound.agent.budget.model_turns == 2 * loaded.agent.budget.model_turns
    assert bound.tree is NO_TREE and bound.task_tree is None
    setup = bound.setup(store=None, owner="o", request="r")  # type: ignore[arg-type]
    assert setup.controller is bound.controller and setup.tree is NO_TREE


def test_a_workflow_definition_binds_with_no_controller() -> None:
    (loaded,) = load_agents([DEFAULT_AGENTS / "research"], [DEFAULT_EXTENSIONS])
    bound = session_agent(loaded, "fake")
    assert bound.controller is None and bound.task_tree is bound.tree


def test_a_definition_the_controller_cannot_run_is_refused_with_its_code(tmp_path: Path) -> None:
    loaded = _toy_agent(tmp_path)
    opted = replace(loaded, agent=replace(loaded.agent, invalidation="rebuild"))
    with pytest.raises(BindRefused) as caught:
        session_agent(opted, "fake")
    assert [r.code for r in caught.value.refusals] == ["invalidation_unbuilt"]
