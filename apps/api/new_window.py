"""A second CUFLynx server, for a second working dir while a run goes on in this one.

The working dir, the open workflow and every running job belong to one server, so a
second working dir needs a second server: the desktop shell started on a free port with
``--serve-only`` (it opens no window and no browser; the page shows a link). It stops on
its own when its last tab has gone, or five minutes after starting if no tab ever came
(:mod:`presence`). The page it is opened in reads the working dir from ``?working_dir=``.

Started from source it is ``<python> apps/desktop/app.py``; in the packaged app it is
the bundle itself (``sys.executable`` *is* the app there, which here is the point), with
the inherited PyInstaller state cleared so the bootloader starts it as a new application.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import runtime_paths
from inbox import RECEIVE_PORTS


class NewWindowError(RuntimeError):
    """The second server did not start (the reason, with the tail of its log)."""


def free_port() -> int:
    """An OS-assigned free port, never one of PhLynx's (``inbox.RECEIVE_PORTS``): those
    are for the first window, which PhLynx sends studies to."""
    while True:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        if port not in RECEIVE_PORTS:
            return port


def command(port: int) -> list[str]:
    """The command line that starts a server-only CUFLynx on ``port``."""
    args = ["--serve-only", "--port", str(port)]
    if runtime_paths.is_frozen():
        return [sys.executable, *args]
    app = Path(__file__).resolve().parents[1] / "desktop" / "app.py"
    return [sys.executable, str(app), *args]


def environment() -> dict:
    env = dict(os.environ)
    return runtime_paths.reset_pyinstaller_state(env) if runtime_paths.is_frozen() else env


def window_url(port: int, working_dir: str) -> str:
    query = urllib.parse.urlencode({"working_dir": working_dir}) if working_dir else ""
    return f"http://127.0.0.1:{port}/" + (f"?{query}" if query else "")


def _healthy(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1) as r:
            return r.status == 200
    except (urllib.error.URLError, OSError, TimeoutError):
        return False


def _tail(path: str, lines: int = 15) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return "".join(handle.readlines()[-lines:]).strip()
    except OSError:
        return ""


def start(working_dir: str, timeout: float = 90.0) -> str:
    """Start a second server and return the URL that opens it on ``working_dir``.

    Raises:
        NewWindowError: it exited, or did not answer within ``timeout`` seconds.
    """
    port = free_port()
    fd, log = tempfile.mkstemp(prefix="cuflynx-window-", suffix=".log")
    with os.fdopen(fd, "w") as out:
        proc = subprocess.Popen(  # noqa: S603 - our own app, a fixed command line
            command(port), stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            env=environment(), start_new_session=True)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _healthy(port):
            return window_url(port, working_dir)
        if proc.poll() is not None:
            raise NewWindowError(f"the new window's server stopped (exit {proc.returncode}): "
                                 f"{_failed_log(log)}")
        time.sleep(0.25)
    proc.kill()
    proc.wait()
    raise NewWindowError(f"the new window's server did not answer within {timeout:.0f} s: "
                         f"{_failed_log(log)}")


def _failed_log(path: str) -> str:
    """The tail of a server that did not start, its log removed (the error carries it)."""
    tail = _tail(path) or "no output"
    try:
        os.remove(path)
    except OSError:
        pass
    return tail
