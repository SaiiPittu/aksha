"""An agent-controller definition loads, but no session binds it yet.

ADR-P32 stage 3 adds the ``controller`` field; stage 7's first cut runs it in the kernel
(``tests/integration/test_agent_controller.py``). The session surface is not wired to the
controller yet, so the composition root refuses to bind such a definition rather than run
it under the workflow controller over an empty Task tree.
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
