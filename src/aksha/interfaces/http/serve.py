"""``aksha serve``: the runtime thread, the HTTP app and the server file (decision 22).

The runtime thread opens the session, and so the writer lock, before the server
listens: while it runs, an embedded mutating command is refused (exit code 8) and read
commands still work. The server file beside the store names the URL, so CLI commands
send their commands here; it is removed on exit.

Authentication is real accounts by default, in ``accounts.sqlite`` beside the store
(``AKSHA_ACCOUNTS_PATH`` moves it): until someone signs up or claims the server, it runs
in local mode for loopback clients. ``AKSHA_GUESTS=1`` turns on the guest sandbox and
``AKSHA_COOKIE_SECURE=1`` marks the session cookie Secure behind a TLS proxy.
``AKSHA_UPLOAD_MAX_MB`` (default 50) caps an upload's body; a larger one is refused 413.
``--trust-user-header`` trusts ``X-Aksha-User`` instead, as before accounts existed.

The server answers only to the ``Host`` names it knows, against DNS rebinding (a page on
another name that resolves to this machine): loopback names (``localhost``, ``*.localhost``,
``127.0.0.1``, ``::1``), the ``--host`` address when it is not a wildcard, and the names in
``AKSHA_ALLOWED_HOSTS`` (comma-separated, for example the public host name behind a
proxy). A request with any other ``Host`` is refused 400 ``host_not_allowed``, on the API
and the web app alike. Bound to ``0.0.0.0`` or ``::`` with no ``AKSHA_ALLOWED_HOSTS``, it
warns at start that only loopback names are accepted.

``--web DIR`` (or ``AKSHA_WEB_DIST``) also serves the built web app from that folder on the
same port (``web.py``), so one process is the whole product: ``aksha serve --web web/dist``.

The listening socket is bound before anything else starts, so a taken port fails at once
with :class:`PortInUse` (``aksha serve`` reports it in one line and exits 8), and the
``serving`` line, like the server file, names a URL only once the server holds it.
"""

from __future__ import annotations

import errno
import json
import os
import socket
from collections.abc import Callable, Mapping
from pathlib import Path

import uvicorn

from aksha.app import (
    RuntimeConfig,
    open_blob_store,
    open_reader,
    open_session,
    session_capabilities,
    session_views,
)
from aksha.interfaces.http.accounts.service import Accounts
from aksha.interfaces.http.accounts.store import AccountStore
from aksha.interfaces.http.auth import AuthConfig, command_tenant, principal_by, read_tenant
from aksha.interfaces.http.common import WILDCARD_BINDS, allowed_hosts, upload_max_bytes
from aksha.interfaces.http.impact import impact_router
from aksha.interfaces.http.reads import reads_router
from aksha.interfaces.http.server import create_app
from aksha.interfaces.http.web import check_dist, mount_web
from aksha.runtime.session.worker import RuntimeThread
from aksha.runtime.views import ViewIndex, ViewSpec

ACCOUNTS_FILE = "accounts.sqlite"


class CannotListen(Exception):
    """``aksha serve`` could not bind its address and port; the message says why."""


class PortInUse(CannotListen):
    """Another process already listens on the address and port ``aksha serve`` was given."""

    def __init__(self, host: str, port: int) -> None:
        """Name the taken ``port`` on ``host`` and the way out."""
        super().__init__(f"port {port} on {host} is already in use; choose another with --port N")
        self.host = host
        self.port = port


def bind_socket(host: str, port: int) -> socket.socket:
    """The listening socket for ``host:port``, bound now.

    Raises :class:`PortInUse` when the port is taken and :class:`CannotListen` for any other
    bind failure (a privileged port, an address this machine does not have).

    The same socket uvicorn would open (IPv6 for an address with a colon, ``SO_REUSEADDR``,
    which on Linux reuses a port in TIME_WAIT but never one another process listens on).
    """
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind((host, port))
    except OSError as e:
        sock.close()
        if e.errno == errno.EADDRINUSE:
            raise PortInUse(host, port) from e
        raise CannotListen(f"cannot listen on {host}:{port}: {e.strerror or e}") from e
    sock.set_inheritable(True)
    return sock


def auth_config(config: RuntimeConfig, env: Mapping[str, str], *,
                trust_user_header: bool) -> AuthConfig:  # fmt: skip
    """The auth settings of ``aksha serve``, opening the accounts database unless trusting."""
    if trust_user_header:
        return AuthConfig(trust_user_header=True)
    raw = env.get("AKSHA_ACCOUNTS_PATH")
    path = Path(raw) if raw else config.storage.sqlite_path.parent / ACCOUNTS_FILE
    return AuthConfig(accounts=Accounts(AccountStore(path)), guests=env.get("AKSHA_GUESTS") == "1",
                      cookie_secure=env.get("AKSHA_COOKIE_SECURE") == "1")  # fmt: skip


def web_dist(web: Path | None, env: Mapping[str, str]) -> Path | None:
    """The web app folder to serve: ``--web``, else ``AKSHA_WEB_DIST``, else none; checked."""
    raw = (
        web
        if web is not None
        else (Path(env["AKSHA_WEB_DIST"]) if env.get("AKSHA_WEB_DIST") else None)
    )
    return check_dist(raw) if raw is not None else None


def server_url(bind: str, port: int) -> str:
    """The URL the server file names for CLI commands on this machine.

    A wildcard bind is reached over loopback (its own address is no ``Host`` the allow-list
    takes); an IPv6 address is bracketed.
    """
    host = {"": "127.0.0.1", "0.0.0.0": "127.0.0.1", "::": "::1"}.get(bind.strip(), bind)
    return f"http://[{host}]:{port}" if ":" in host else f"http://{host}:{port}"


def host_warning(bind: str, env: Mapping[str, str]) -> str | None:
    """The start-up warning for a wildcard bind that names no host; None otherwise."""
    if bind.strip() not in WILDCARD_BINDS or allowed_hosts(bind, env).names:
        return None
    return (f"warning: bound to {bind or 'every interface'} with no AKSHA_ALLOWED_HOSTS: "
            "only loopback names (localhost, 127.0.0.1, ::1) are accepted, and a request "
            "for any other host name is refused 400 host_not_allowed. To reach this server "
            "by its name or address, set AKSHA_ALLOWED_HOSTS=<name>[,<name>...]")  # fmt: skip


def serve(config: RuntimeConfig, host: str, port: int, *, say: Callable[[str], None],
          trust_user_header: bool = False, web: Path | None = None,
          env: Mapping[str, str] | None = None) -> int:  # fmt: skip
    """Serve until interrupted; returns the exit code.

    ``web`` (else ``AKSHA_WEB_DIST``) is a built web app folder to serve beside the API.
    """
    environ = os.environ if env is None else env
    dist = web_dist(web, environ)
    sock = bind_socket(host, port)
    try:
        return _serve_on(sock, config, host, port, say=say, trust_user_header=trust_user_header,
                         dist=dist, environ=environ)  # fmt: skip
    finally:
        sock.close()


def _serve_on(sock: socket.socket, config: RuntimeConfig, host: str, port: int, *,
              say: Callable[[str], None], trust_user_header: bool, dist: Path | None,
              environ: Mapping[str, str]) -> int:  # fmt: skip
    """Serve on the bound ``sock`` until interrupted."""
    auth = auth_config(config, environ, trust_user_header=trust_user_header)
    runtime = RuntimeThread(lambda: open_session(config))
    runtime.start()
    record: dict[str, object] = {}

    def capability_record() -> dict[str, object]:
        if not record:
            future = runtime.call(lambda s: session_capabilities(s, config).as_json())
            record.update(future.result(timeout=30))
        return record

    index: list[ViewIndex] = []

    def views_for(kind: str) -> ViewSpec | None:
        """A kind's view spec, from the loaded agents (read once, on the runtime thread)."""
        if not index:
            index.append(runtime.call(session_views).result(timeout=30))
        return index[0](kind)

    cap = upload_max_bytes(environ)
    reads = reads_router(
        lambda: open_reader(config),
        lambda: open_blob_store(config.storage),
        read_tenant,
        submit=runtime.submit,
        session_meta=auth.accounts.store if auth.accounts is not None else None,
        command_tenant_dep=command_tenant,
        principal_by_dep=principal_by,
        upload_max_bytes=cap,
        views=views_for,
    )
    impacts = impact_router(lambda: open_reader(config),
                            lambda: open_blob_store(config.storage), read_tenant)  # fmt: skip
    app = create_app(runtime, lambda: open_reader(config), capability_record, auth=auth,
                     extra_routers=(reads, impacts), upload_max_bytes=cap,
                     allowed_hosts=allowed_hosts(host, environ))  # fmt: skip
    if dist is not None:
        mount_web(app, dist)
    url = server_url(host, port)
    server_file = config.server_file()
    server_file.parent.mkdir(parents=True, exist_ok=True)
    server_file.write_text(json.dumps({"url": url, "pid": os.getpid()}), encoding="utf-8")
    say(f"serving {url}" + (" (trusting X-Aksha-User)" if trust_user_header else "")
        + (f", the web app from {dist}" if dist is not None else ""))  # fmt: skip
    if (warning := host_warning(host, environ)) is not None:
        say(warning)
    try:
        uvicorn.Server(uvicorn.Config(app, host=host, port=port, log_level="warning")).run(
            sockets=[sock]
        )
    finally:
        app.state.closing.set()
        runtime.stop()
        auth.close()
        server_file.unlink(missing_ok=True)
    return 0
