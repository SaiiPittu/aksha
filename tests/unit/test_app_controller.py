"""An agent-controller definition loads, but no session binds it until the controller exists.

ADR-P32 stage 3 adds the ``controller`` field; the agent controller is stage 7. Until then
the composition root refuses to bind such a definition, rather than run it under the
workflow controller over an empty Task tree, which would end it having done nothing.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from aksha.app import session_agent
from aksha.runtime.definitions.loader import load_agents
from aksha.runtime.models.errors import BindRefused
from tests.support.agents import FIXTURES


def test_an_agent_controller_definition_is_refused_controller_unbuilt(tmp_path: Path) -> None:
    folder = tmp_path / "agents" / "toy_agent"
    shutil.copytree(FIXTURES / "agents" / "toy_agent", folder,
                    ignore=shutil.ignore_patterns("__pycache__"))  # fmt: skip
    (loaded,) = load_agents([folder], [])
    with pytest.raises(BindRefused) as caught:
        session_agent(loaded, "fake", adapters={})
    assert [r.code for r in caught.value.refusals] == ["controller_unbuilt"]
