"""A controller reads no clock, randomness, store or model (ADR-P32 D13); plants are caught.

The guard runs on the real ``runtime/controllers`` package, then on planted violations in
a temporary copy, so it is seen to fail before it is trusted.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from tests.architecture.rules import controller_impurities

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src"  # the source root: the folder that holds the aksha package
AGENT = "aksha/runtime/controllers/agent.py"


@pytest.fixture
def copy(tmp_path: Path) -> Path:
    shutil.copytree(SRC / "aksha", tmp_path / "aksha", ignore=shutil.ignore_patterns("__pycache__"))
    return tmp_path


def test_the_controllers_read_no_clock_or_randomness() -> None:
    assert [str(v) for v in controller_impurities(SRC)] == []


def test_the_real_controller_modules_are_scanned() -> None:
    """The guard is not vacuous: it reads the agent and workflow controllers' modules."""
    scanned = sorted(p.name for p in (SRC / "aksha/runtime/controllers").glob("*.py"))
    assert {"agent.py", "workflow.py", "ports.py"} <= set(scanned)


@pytest.mark.parametrize(
    ("planted", "target"),
    [
        ("import time\n", "time"),
        ("from datetime import datetime\n", "datetime"),
        ("import random\n", "random"),
        ("from uuid import uuid4\n", "uuid"),
        ("from aksha.runtime.storage.ports import EventStore\n", "aksha.runtime.storage.ports"),
        ("from aksha.runtime.models.steps import generation_step\n", "aksha.runtime.models.steps"),
        ("from aksha.adapters.clock.system import SystemClock\n", "aksha.adapters.clock.system"),
    ],
)
def test_a_planted_import_is_caught(copy: Path, planted: str, target: str) -> None:
    path = copy / AGENT
    text = path.read_text(encoding="utf-8")
    anchor = "from __future__ import annotations\n"
    path.write_text(text.replace(anchor, anchor + planted, 1), encoding="utf-8")
    found = [v.target for v in controller_impurities(copy)]
    assert any(t == target or t.startswith(target + ".") for t in found), found


@pytest.mark.parametrize("call", ["clock.now()", "time.monotonic()", "os.urandom(4)", "open('x')"])
def test_a_planted_call_is_caught(copy: Path, call: str) -> None:
    path = copy / AGENT
    text = path.read_text(encoding="utf-8")
    old = "        return 16 + 4 + 4 * still_open\n"
    assert old in text
    path.write_text(text.replace(old, f"        {call}\n" + old, 1), encoding="utf-8")
    assert controller_impurities(copy), call
