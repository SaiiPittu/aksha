"""``aksha run`` against a server that is slower than one request: the client waits by polling.

A live run keeps the server busy for minutes, while each request of the client has a short
timeout. The server here is an in-process stand-in for ``aksha serve``'s API (the wire
forms are the real ones): a command that commits after the request timed out, run reads
that sometimes answer late, and a run that ends after several request timeouts. The
client must wait it out, and when it stops waiting (its bound passed, or Ctrl-C) it says so
in one line, never with a traceback. Every timeout is scaled down so the tests take seconds,
and each CLI call runs on a thread joined with a deadline, so a client that waits forever
fails the test instead of hanging it.
"""

from __future__ import annotations

import io
import json
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from aksha.interfaces import wire
from aksha.interfaces.cli import client as cli_client
from aksha.interfaces.cli import main as cli_main
from aksha.runtime.session.types import CommandReceipt
from aksha.runtime.session.views import RunStatus, SessionStatus

REQUEST_S = 0.2
"""The scaled-down request timeout: every slow answer below takes longer."""
SLOW_S = 0.6


@dataclass
class World:
    """What the stand-in server answers, and how slowly."""

    commit_after_s: float = 0.0
    """The command commits this long after it arrives (its POST answers then)."""
    commit_504: bool = False
    """The POST answers 504 at once, as the server does when its own wait passes."""
    never_commits: bool = False
    slow_reads: int = 0
    """How many ``/runs`` reads answer after :data:`SLOW_S`."""
    slow_session_reads: int = 0
    """How many ``/sessions/S-0001`` reads answer after :data:`SLOW_S`."""
    session_reads: int = 0
    run_takes_s: float | None = 1.5
    """The run ends complete this long after it starts; None runs on."""
    committed: dict[str, int] = field(default_factory=dict)
    started: float | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)

    def run_status(self) -> RunStatus:
        done = (
            self.run_takes_s is not None
            and self.started is not None
            and time.monotonic() - self.started > self.run_takes_s
        )
        return RunStatus("R-0001", "syn-agent", "S-0001", "ended" if done else "running",
                         "complete" if done else None, False)  # fmt: skip


def handler_for(world: World) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_: Any) -> None:
            pass

        def _send(self, status: int, body: dict[str, Any]) -> None:
            data = json.dumps(body).encode()
            try:
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            except OSError:
                pass  # the client stopped waiting for this answer

        def do_GET(self) -> None:
            path = self.path.removeprefix("/api/v1")
            if path == "/health":
                return self._send(200, {"ok": True})
            if path.startswith("/receipts/"):
                cid = path.removeprefix("/receipts/")
                seq = world.committed.get(cid)
                if seq is None:
                    return self._send(404, {"error": {"code": "not_found", "message": "no"}})
                receipt = CommandReceipt(cid, seq, True, None, False)
                return self._send(200, {"receipt": wire.receipt_to_json(receipt)})
            if path == "/sessions/S-0001":
                with world.lock:
                    world.session_reads += 1
                    slow = world.slow_session_reads > 0
                    world.slow_session_reads -= 1
                if slow:
                    time.sleep(SLOW_S)
                status = SessionStatus("S-0001", world.run_status(), (), 3)
                return self._send(200, wire.session_to_json(status))
            if path == "/runs":
                with world.lock:
                    slow = world.slow_reads > 0
                    world.slow_reads -= 1
                if slow:
                    time.sleep(SLOW_S)
                return self._send(200, {"runs": [wire.run_to_json(world.run_status())]})
            return self._send(404, {"error": {"code": "not_found", "message": path}})

        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            cid = str(body["command_id"])
            if world.commit_504:
                self._send(504, {"error": {"code": "timeout", "message": "not in time"}})
            if world.never_commits:
                return
            time.sleep(world.commit_after_s)
            world.committed[cid] = 2
            world.started = time.monotonic()
            receipt = CommandReceipt(cid, 2, True, None, False)
            if not world.commit_504:
                self._send(200, {"receipt": wire.receipt_to_json(receipt)})

    return Handler


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[World, str]]:
    monkeypatch.setattr(cli_client, "REQUEST_TIMEOUT_S", REQUEST_S)
    monkeypatch.setattr(cli_client, "COMMIT_TIMEOUT_S", REQUEST_S)
    w = World()
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_for(w))
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield w, f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


CLI_DEADLINE_S = 30.0
"""A CLI call that has not returned by now waits forever: the test fails, it does not hang."""


def run_cli(tmp: Path, url: str, **env: str) -> tuple[int, str]:
    out = io.StringIO()
    environ = {"AKSHA_HOME": str(tmp), "AKSHA_SERVER_URL": url, **env}
    argv = ["--user", "o1", "run", "Write a note", "--session", "S-0001"]
    result: list[int] = []
    raised: list[BaseException] = []

    def call() -> None:
        try:
            result.append(cli_main.main(argv, out=out, env=environ))
        except BaseException as e:  # a KeyboardInterrupt the CLI let through, too
            raised.append(e)

    thread = threading.Thread(target=call, daemon=True)
    thread.start()
    thread.join(CLI_DEADLINE_S)
    assert not thread.is_alive(), f"the CLI still waits after {CLI_DEADLINE_S:g} s"
    if raised:
        raise AssertionError(f"the CLI raised {raised[0]!r}") from raised[0]
    return result[0], out.getvalue()


def interrupt(*_: object, **__: object) -> Any:
    """Ctrl-C at this point of the wait."""
    raise KeyboardInterrupt


def test_a_run_longer_than_a_request_is_waited_out_by_polling(
    tmp_path: Path, world: tuple[World, str]
) -> None:
    w, url = world
    w.commit_after_s = SLOW_S  # the command's own request times out before it commits
    w.slow_reads = 2  # and two status reads time out while the run goes on
    code, out = run_cli(tmp_path, url)
    assert "R-0001 syn-agent ended complete" in out, out
    assert code == wire.EXIT_OK
    assert "Traceback" not in out


def test_a_504_from_the_server_is_followed_by_polling_the_receipt(
    tmp_path: Path, world: tuple[World, str]
) -> None:
    w, url = world
    w.commit_504, w.commit_after_s = True, 0.3
    code, out = run_cli(tmp_path, url)
    assert (code, out.splitlines()[-1]) == (wire.EXIT_OK, "R-0001 syn-agent ended complete")


def test_past_the_wait_bound_it_says_the_run_goes_on_and_exits_cleanly(
    tmp_path: Path, world: tuple[World, str]
) -> None:
    w, url = world
    w.run_takes_s = None
    code, out = run_cli(tmp_path, url, AKSHA_CLIENT_WAIT_S="0.8")
    assert code == wire.EXIT_OK
    assert out.splitlines()[-1] == (
        "stopped waiting after 0.8 s; run R-0001 goes on on the server: aksha resume "
        "R-0001 waits for it again, aksha status R-0001 shows where it stands"
    )


def test_a_command_not_committed_in_the_wait_keeps_its_id_for_the_retry(
    tmp_path: Path, world: tuple[World, str]
) -> None:
    w, url = world
    w.commit_504, w.never_commits = True, True
    code, out = run_cli(tmp_path, url, AKSHA_CLIENT_WAIT_S="0.6")
    assert code == wire.EXIT_ENVIRONMENT
    assert out.splitlines()[-1].startswith("stopped waiting after 0.6 s: the server has not")
    assert "run the same command line again" in out
    held = json.loads((tmp_path / "aksha.pending.json").read_text(encoding="utf-8"))
    assert len(held) == 1  # the command ID stays pending, so the retry reuses it


def test_a_malformed_wait_bound_is_an_environment_error(tmp_path: Path) -> None:
    out = io.StringIO()
    env = {"AKSHA_HOME": str(tmp_path), "AKSHA_CLIENT_WAIT_S": "soon"}
    assert cli_main.main(["status"], out=out, env=env) == wire.EXIT_ENVIRONMENT
    assert out.getvalue().strip() == "environment: AKSHA_CLIENT_WAIT_S is seconds above 0"


def test_infinite_wait_bounds_are_refused(tmp_path: Path) -> None:
    out = io.StringIO()
    env = {"AKSHA_HOME": str(tmp_path), "AKSHA_CLIENT_WAIT_S": "inf"}
    assert cli_main.main(["status"], out=out, env=env) == wire.EXIT_ENVIRONMENT
    assert out.getvalue().strip() == "environment: AKSHA_CLIENT_WAIT_S is seconds above 0"


def test_a_slow_session_read_after_the_commit_is_asked_again(
    tmp_path: Path, world: tuple[World, str]
) -> None:
    w, url = world
    w.slow_session_reads = 2  # two reads of the session time out before one answers
    code, out = run_cli(tmp_path, url)
    assert (code, out.splitlines()[-1]) == (wire.EXIT_OK, "R-0001 syn-agent ended complete")
    assert w.session_reads == 3


# --- Ctrl-C ------------------------------------------------------------------------------


def test_ctrl_c_while_waiting_for_the_run_says_it_goes_on_and_exits_cleanly(
    tmp_path: Path, world: tuple[World, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    w, url = world
    w.run_takes_s = None
    monkeypatch.setattr(cli_client.Client, "wait_for_yield", interrupt)
    code, out = run_cli(tmp_path, url)
    assert code == wire.EXIT_OK
    assert out.splitlines()[-1] == cli_client.still_running("R-0001", "(interrupted)")
    assert "Traceback" not in out


@pytest.mark.parametrize("at", ["post", "receipt_poll"])
def test_ctrl_c_before_the_receipt_keeps_the_id_for_the_retry(
    at: str, tmp_path: Path, world: tuple[World, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    w, url = world
    w.commit_504 = w.never_commits = True
    if at == "post":  # Ctrl-C while the command's own request waits for its answer
        real = cli_client.Client._call

        def call(self: cli_client.Client, method: str, *a: Any) -> dict[str, Any]:
            if method == "POST":
                raise KeyboardInterrupt
            return real(self, method, *a)

        monkeypatch.setattr(cli_client.Client, "_call", call)
    else:  # Ctrl-C between two polls of the receipt
        monkeypatch.setattr(time, "sleep", interrupt)  # the stand-in server does not sleep here
    code, out = run_cli(tmp_path, url)
    assert code == wire.EXIT_ENVIRONMENT
    assert out.splitlines()[-1].startswith(
        "stopped waiting (interrupted): the server has not committed command "
    )
    assert "run the same command line again" in out and "Traceback" not in out
    held = json.loads((tmp_path / "aksha.pending.json").read_text(encoding="utf-8"))
    assert len(held) == 1


def test_ctrl_c_while_reading_the_session_after_the_commit_exits_cleanly(
    tmp_path: Path, world: tuple[World, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, url = world
    monkeypatch.setattr(cli_client.Client, "read", interrupt)
    code, out = run_cli(tmp_path, url)
    assert code == wire.EXIT_OK
    assert out.splitlines()[-1] == (
        "stopped waiting (interrupted); the command was committed: "
        "aksha status --session S-0001 shows where it stands"
    )
