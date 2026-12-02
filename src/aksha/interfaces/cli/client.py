"""The CLI's client of a running server (server mode, decision 22): JSON over HTTP, stdlib only.

A CLI command finds the server from ``AKSHA_SERVER_URL`` or the server file ``serve``
writes beside the store, and checks it answers ``/health``; with no server answering, the
command runs embedded. Every write is one ``POST /api/v1/commands``, so the server's
runtime thread stays the only writer.

A live run can keep the server busy for minutes, so no request waits long: each has a
bounded timeout (:data:`REQUEST_TIMEOUT_S`, a command :data:`COMMIT_TIMEOUT_S`), and the
client waits by polling. A command whose answer does not come in time (a read timeout, or
the server's own 504) may still commit, so the client then polls its receipt by command
ID; a poll of a run's status that times out is polled again. Polls back off from
:data:`POLL_S` to :data:`POLL_MAX_S`. When the client stops waiting (its wait bound passed,
or the person pressed Ctrl-C), :class:`StillRunning` says so and what goes on: the command
stays pending, so the same command line again picks up its receipt, and ``aksha resume
RUN`` waits for the run again.

Against a server with accounts, ``AKSHA_TOKEN`` (an API token, ``aksha_pat_...``) goes as
``Authorization: Bearer``; the ``X-Aksha-User`` header still goes too, for a server in
local mode or one that trusts the header.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from aksha.interfaces import wire
from aksha.runtime.session.named import NamedCommand
from aksha.runtime.session.types import CommandReceipt
from aksha.runtime.session.views import RunStatus

HEALTH_TIMEOUT_S = 2.0
REQUEST_TIMEOUT_S = 30.0
"""How long one read waits for the server's answer."""
COMMIT_TIMEOUT_S = 90.0
"""How long one command waits for its receipt before the client polls for it."""
RECEIPT_WAIT_S = 600.0
"""How long the client polls a command's receipt when no wait bound is set."""
POLL_S = 0.1
POLL_MAX_S = 1.0


class RequestTimedOut(TimeoutError):
    """One request had no answer within its timeout (the server may still be working)."""

    def __init__(self, method: str, path: str, timeout: float) -> None:
        """Name the request and its timeout."""
        super().__init__(f"no answer to {method} {path} within {timeout:g} s")
        self.path = path


class StillRunning(Exception):
    """The client stopped waiting while the work goes on on the server (module doc)."""

    def __init__(self, message: str) -> None:
        """Hold what to tell the person."""
        super().__init__(message)
        self.message = message


class NotCommitted(StillRunning):
    """The client stopped waiting for a command's receipt; it may still commit."""


class ServerError(Exception):
    """The server answered with an error body: its HTTP status, code and message."""

    def __init__(self, status: int, code: str, message: str, details: object = None) -> None:
        """Hold the error the server sent."""
        super().__init__(f"{status} {code}: {message}")
        self.status = status
        self.code = code
        self.message = message
        self.details = details


def find_server(url: str | None, server_file: Path) -> str | None:
    """The URL of a server that answers ``/health``, or None (then the CLI runs embedded)."""
    if url is None and server_file.is_file():
        try:
            url = str(json.loads(server_file.read_text(encoding="utf-8"))["url"])
        except (ValueError, KeyError, OSError):
            url = None
    if url is None:
        return None
    try:
        Client(url, "health").get("/health", timeout=HEALTH_TIMEOUT_S)
    except (OSError, ServerError):
        return None
    return url


@dataclass
class Client:
    """One owner's calls to the server at ``url``, with an API token when given."""

    url: str
    owner: str
    token: str | None = field(default=None, repr=False)
    wait_s: float | None = None
    """How long each wait (a receipt, a read, a run) lasts; None waits until it comes."""

    def _call(self, method: str, path: str, body: Mapping[str, Any] | None,
              timeout: float) -> dict[str, Any]:  # fmt: skip
        data = None if body is None else json.dumps(body).encode("utf-8")
        headers = {"Content-Type": "application/json", "X-Aksha-User": self.owner}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        request = urllib.request.Request(
            self.url.rstrip("/") + "/api/v1" + path, data=data, method=method, headers=headers
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                loaded: dict[str, Any] = json.loads(response.read() or b"{}")
                return loaded
        except TimeoutError as e:
            raise RequestTimedOut(method, path, timeout) from e
        except urllib.error.HTTPError as e:
            try:
                err = json.loads(e.read() or b"{}").get("error") or {}
            except ValueError:
                err = {}
            raise ServerError(
                e.code,
                str(err.get("code", "http_error")),
                str(err.get("message", e.reason)),
                err.get("details"),
            ) from None
        except urllib.error.URLError as e:
            if isinstance(e.reason, TimeoutError):
                raise RequestTimedOut(method, path, timeout) from e
            raise

    def get(self, path: str, *, timeout: float | None = None) -> dict[str, Any]:
        """``GET`` a JSON read, waiting at most ``timeout`` (:data:`REQUEST_TIMEOUT_S`)."""
        return self._call("GET", path, None, REQUEST_TIMEOUT_S if timeout is None else timeout)

    def dispatch(self, command: NamedCommand) -> CommandReceipt:
        """Send one command; a refusal comes back as its receipt, not as an error.

        No answer in :data:`COMMIT_TIMEOUT_S` (or the server's 504) is not a failure: the
        command may commit later, so its receipt is polled (module doc). Ctrl-C while the
        command or its receipt is awaited is :class:`NotCommitted`: the ID stays pending.
        """
        try:
            return self._dispatch(command)
        except KeyboardInterrupt:
            if command.command_id is None:
                raise
            raise NotCommitted(not_committed(command.command_id, "(interrupted)")) from None

    def _dispatch(self, command: NamedCommand) -> CommandReceipt:
        try:
            data = self._call("POST", "/commands", wire.command_to_json(command),
                              COMMIT_TIMEOUT_S)  # fmt: skip
        except ServerError as e:
            if isinstance(e.details, Mapping) and "command_id" in e.details:
                return wire.receipt_from_json(e.details)
            if e.status != 504 or command.command_id is None:
                raise
            return self._await_receipt(command.command_id)
        except RequestTimedOut:
            if command.command_id is None:
                raise
            return self._await_receipt(command.command_id)
        return wire.receipt_from_json(data["receipt"])

    def _await_receipt(self, command_id: str) -> CommandReceipt:
        """Poll the receipt of ``command_id`` until it commits or the wait bound passes."""
        wait = RECEIPT_WAIT_S if self.wait_s is None else self.wait_s
        deadline = time.monotonic() + wait
        pause = POLL_S
        while True:
            try:
                found = self.get(f"/receipts/{command_id}")
                return wire.receipt_from_json(found["receipt"])
            except ServerError as e:
                if e.status != 404:
                    raise
            except RequestTimedOut:
                pass
            if time.monotonic() > deadline:
                raise NotCommitted(not_committed(command_id, f"after {wait:g} s"))
            time.sleep(pause)
            pause = min(pause * 2, POLL_MAX_S)

    def read(self, path: str) -> dict[str, Any]:
        """``GET`` a read the command needs, asking again while the server is too slow."""
        wait = RECEIPT_WAIT_S if self.wait_s is None else self.wait_s
        deadline = time.monotonic() + wait
        pause = POLL_S
        while True:
            try:
                return self.get(path)
            except RequestTimedOut:
                if time.monotonic() > deadline:
                    raise
            time.sleep(pause)
            pause = min(pause * 2, POLL_MAX_S)

    def run(self, run: str) -> RunStatus | None:
        """One run's status, or None if the owner has no such run."""
        for row in self.get("/runs")["runs"]:
            if row["run"] == run:
                return wire.run_from_json(row)
        return None

    def wait_for_yield(self, run: str, timeout_s: float | None = None) -> RunStatus | None:
        """Poll until ``run`` waits on a person or ends (ADR-P19 D3).

        A poll with no answer in time is polled again. With a wait bound (``timeout_s``,
        else :attr:`wait_s`) that passes first, :class:`StillRunning` says the run goes on.
        """
        bound = self.wait_s if timeout_s is None else timeout_s
        deadline = None if bound is None else time.monotonic() + bound
        pause = POLL_S
        while True:
            try:
                status = self.run(run)
            except RequestTimedOut:
                pass
            else:
                if status is None or status.state != "running":
                    return status
            if deadline is not None and time.monotonic() > deadline:
                raise StillRunning(still_running(run, f"after {bound:g} s"))
            time.sleep(pause)
            pause = min(pause * 2, POLL_MAX_S)


def not_committed(command_id: str, when: str) -> str:
    """What the CLI says when it stops waiting for a command's receipt."""
    return (
        f"stopped waiting {when}: the server has not committed command {command_id}; "
        "it may still be queued: run the same command line again to get its receipt "
        "(it reuses the command ID, so it never commits twice)"
    )


def still_running(run: str, when: str) -> str:
    """What the CLI says when it stops waiting for ``run`` while the run goes on."""
    return (
        f"stopped waiting {when}; run {run} goes on on the server: "
        f"aksha resume {run} waits for it again, aksha status {run} shows where it stands"
    )
