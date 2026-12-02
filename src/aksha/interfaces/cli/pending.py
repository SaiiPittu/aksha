"""The CLI's pending command IDs (ADR-P19 D2): one random ID per invocation until its receipt.

A CLI command takes its command ID from here before it dispatches and clears it once a
receipt arrives. A command killed in between leaves its ID behind, so running the same
command line again (the retry) reuses that ID and gets the first command's receipt
instead of committing twice. Once the receipt arrived, the next identical command line is
a new invocation with a new ID. The file sits beside the store; it is a convenience for
retries, never a record: deleting it loses nothing the event store holds.

Two CLI processes may start at once (two ``aksha run`` in the same second), so every
read-modify-write of the file holds an exclusive ``flock`` on ``aksha.pending.lock`` beside
it, and every save writes a temporary file of its own in the same folder and renames it
over the file: no writer loses another's ID, and none renames a temporary file another
writer already moved.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import tempfile
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

from aksha.interfaces.wire import new_command_id

PENDING_FILE = "aksha.pending.json"
LOCK_SUFFIX = ".lock"


def invocation_key(owner: str, argv: Sequence[str]) -> str:
    """The key of one command line for one owner."""
    return hashlib.sha256(json.dumps([owner, list(argv)]).encode("utf-8")).hexdigest()[:32]


class PendingIds:
    """Pending command IDs by invocation key, in one small JSON file."""

    def __init__(self, path: Path) -> None:
        """Keep the IDs in ``path``."""
        self.path = path

    def _load(self) -> dict[str, str]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}

    @contextmanager
    def _locked(self) -> Iterator[None]:
        """Hold the exclusive lock on the file's lock file (module doc)."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock = self.path.with_name(self.path.stem + LOCK_SUFFIX)
        fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)  # closing the descriptor frees the lock

    def _save(self, held: dict[str, str]) -> None:
        fd, tmp = tempfile.mkstemp(prefix=self.path.name + ".", suffix=".tmp",
                                   dir=self.path.parent)  # fmt: skip
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(json.dumps(held, sort_keys=True))
            os.replace(tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def take(self, key: str, make: Callable[[], str] = new_command_id) -> str:
        """The pending value of ``key``, or a new one from ``make`` recorded as pending.

        The CLI keeps the command ID here, and a generated session ID beside it, so a
        retry names the same session as the command it repeats.
        """
        with self._locked():
            held = self._load()
            if key not in held:
                held[key] = make()
                self._save(held)
            return held[key]

    def clear(self, key: str) -> None:
        """Forget ``key``'s ID: its receipt arrived."""
        with self._locked():
            held = self._load()
            if held.pop(key, None) is not None:
                self._save(held)
