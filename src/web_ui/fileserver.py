"""A static file server for the built-in ``files`` service.

It serves one directory tree on a Unix socket (or a loopback port), so
``web-ui up files [DIR]`` puts DIR at ``http://DIR.files.HOST.localhost:PORT/``.
The tree is served at ``/``, so relative and root-relative links work.  A
directory shows its ``index.html`` if it has one, else a listing.

Responses carry ``Cache-Control: no-cache``: the browser keeps a copy but
asks again on each load (getting 304 if the file is unchanged), so edits
show up on reload.
"""

from __future__ import annotations

import contextlib
import functools
import http.server
import logging
import os
import signal
import socket
import socketserver
from pathlib import Path

log = logging.getLogger(__name__)


class Handler(http.server.SimpleHTTPRequestHandler):
    server_version = "web-ui-files"

    def address_string(self) -> str:
        # A Unix socket's client address is "", not (host, port).
        return self.client_address[0] if isinstance(self.client_address, tuple) else "local"

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def log_message(self, format: str, *args) -> None:  # noqa: A002 - the base class's name
        log.debug("%s %s", self.address_string(), format % args)

    def log_error(self, format: str, *args) -> None:  # noqa: A002
        log.info("%s %s", self.address_string(), format % args)


class UnixServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


class TCPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


def serve(directory: Path, socket_path: Path | None = None, port: int | None = None) -> None:
    """Serve ``directory`` until killed, on ``socket_path`` or 127.0.0.1:``port``."""
    directory = directory.resolve()
    if not directory.is_dir():
        raise FileNotFoundError(f"{directory} is not a directory")
    handler = functools.partial(Handler, directory=str(directory))
    if socket_path is not None:
        if _live(socket_path):
            raise OSError(f"something is already listening on {socket_path}")
        with contextlib.suppress(FileNotFoundError):
            if socket_path.is_socket():
                socket_path.unlink()
        old = os.umask(0o077)
        try:
            server: socketserver.BaseServer = UnixServer(str(socket_path), handler)
        finally:
            os.umask(old)
        where = str(socket_path)
    else:
        server = TCPServer(("127.0.0.1", port or 0), handler)
        where = "http://127.0.0.1:%d/" % server.server_address[1]

    def stop(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    log.info("serving %s on %s", directory, where)
    print(f"serving {directory} on {where}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        if socket_path is not None:
            with contextlib.suppress(OSError):
                socket_path.unlink()
        log.info("stopped serving %s", directory)


def _live(path: Path) -> bool:
    with socket.socket(socket.AF_UNIX) as s:
        try:
            s.connect(str(path))
        except OSError:
            return False
    return True
