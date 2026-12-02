"""The CLI's pending-ID file under concurrent writers: no crash and no lost ID.

Two ``aksha run`` processes started in the same second both save the file. Each save
must write its own temporary file and hold the lock across its read-modify-write, or one
process renames a temporary file the other already moved (``FileNotFoundError``) or
overwrites the other's ID. The processes here are real ones writing one file at once.
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from pathlib import Path

from aksha.interfaces.cli.pending import PendingIds

WRITERS = 6
KEYS_EACH = 40

SCRIPT = """
import sys
from pathlib import Path
from aksha.interfaces.cli.pending import PendingIds

path, writer, count = Path(sys.argv[1]), sys.argv[2], int(sys.argv[3])
ids = PendingIds(path)
sys.stdin.readline()  # start together
for i in range(count):
    ids.take(f"{writer}-{i}", lambda: f"cid-{writer}-{i}")
for i in range(0, count, 2):
    ids.clear(f"{writer}-{i}")
"""


def test_concurrent_processes_never_crash_or_lose_a_pending_id(tmp_path: Path) -> None:
    path = tmp_path / "var" / "aksha.pending.json"
    procs = [
        subprocess.Popen(
            [sys.executable, "-c", SCRIPT, str(path), f"w{n}", str(KEYS_EACH)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for n in range(WRITERS)
    ]
    for p in procs:
        assert p.stdin is not None
        p.stdin.write("go\n")
        p.stdin.flush()
    for p in procs:
        _, err = p.communicate(timeout=120)
        assert p.returncode == 0, err
    held = json.loads(path.read_text(encoding="utf-8"))
    expected = {f"w{n}-{i}": f"cid-w{n}-{i}"
                for n in range(WRITERS) for i in range(1, KEYS_EACH, 2)}  # fmt: skip
    assert held == expected
    assert sorted(p.name for p in path.parent.iterdir()) == [
        "aksha.pending.json", "aksha.pending.lock"]  # no temporary file left behind  # fmt: skip


def test_threads_taking_one_key_at_once_all_get_the_same_id(tmp_path: Path) -> None:
    ids = PendingIds(tmp_path / "aksha.pending.json")
    made: list[str] = []
    got: list[str] = []
    barrier = threading.Barrier(8)

    def make() -> str:
        made.append(f"cid-{len(made)}")
        return made[-1]

    def take() -> None:
        barrier.wait()
        got.append(ids.take("same", make))

    threads = [threading.Thread(target=take) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert len(made) == 1 and got == made * 8
