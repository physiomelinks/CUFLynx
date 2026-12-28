"""An exit signal stops the live runs first, so the server exits during a live solve (#819).

uvicorn stops on SIGINT/SIGTERM only once the open requests finish, and a live solve can take
minutes. ``main`` wraps uvicorn's signal handlers at startup; the desktop shell, whose server
runs on a thread with no signal handlers, cancels the live runs in ``stop_server``.
"""

from __future__ import annotations

import importlib.util
import os
import signal
import socket
import subprocess
import sys
import textwrap
import threading
import time
import types
import urllib.request
from pathlib import Path

import pytest

API_DIR = Path(__file__).resolve().parents[1]
DESKTOP_APP = API_DIR.parent / "desktop" / "app.py"

# The app under test: main's app, with one route standing in for a live solve. It blocks
# until the live runs are cancelled (as a real solve stops on its request's stop event), and
# writes a file once it has started.
BLOCKING_APP = textwrap.dedent('''
    import threading
    from pathlib import Path

    import main

    stopped = threading.Event()
    main.engine.cancel_live = lambda page=None: (stopped.set(), True)[1]


    @main.app.get("/api/test-live-solve")
    def live_solve():
        Path({started!r}).write_text("started")
        stopped.wait(30)
        return {{"stopped": stopped.is_set()}}


    # Ahead of the built frontend's mount at "/", which would answer for it.
    main.app.router.routes.insert(0, main.app.router.routes.pop())
    app = main.app
''')


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_for(check, timeout: float, what: str) -> None:
    deadline = time.monotonic() + timeout
    while not check():
        if time.monotonic() > deadline:
            pytest.fail(f"timed out waiting for {what}")
        time.sleep(0.05)


def _health(url: str) -> bool:
    try:
        with urllib.request.urlopen(f"{url}/api/health", timeout=1) as resp:
            return resp.status == 200
    except OSError:
        return False


@pytest.mark.skipif(sys.platform == "win32", reason="sends SIGTERM")
@pytest.mark.parametrize("launch", [[], ["--reload"]], ids=["uvicorn", "dev-reload"])
def test_sigterm_exits_during_a_live_solve(tmp_path, launch):
    """`scripts/run.py` runs `python -m uvicorn`, and in dev mode with --reload, whose
    supervisor passes the signal on to the worker process that serves."""
    started = tmp_path / "started"
    (tmp_path / "blocking_app.py").write_text(BLOCKING_APP.format(started=str(started)))
    port = _free_port()
    url = f"http://127.0.0.1:{port}"
    env = {**os.environ,
           "PYTHONPATH": os.pathsep.join(filter(None, [str(API_DIR), os.environ.get("PYTHONPATH")]))}
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "blocking_app:app", "--app-dir", str(tmp_path),
         "--port", str(port), "--log-level", "warning", *launch],
        cwd=str(API_DIR), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        _wait_for(lambda: _health(url) or server.poll() is not None, 120, "the server to start")
        assert server.poll() is None, server.stderr.read().decode()[-2000:]
        threading.Thread(
            target=lambda: urllib.request.urlopen(f"{url}/api/test-live-solve", timeout=40).read(),
            daemon=True).start()
        _wait_for(started.exists, 10, "the live solve to start")

        sent = time.monotonic()
        server.send_signal(signal.SIGTERM)
        server.wait(timeout=10)
        assert time.monotonic() - sent < 5
    finally:
        if server.poll() is None:
            server.kill()
            server.wait()


def test_wrapped_handler_cancels_live_runs_first(monkeypatch):
    import main

    calls = []
    monkeypatch.setattr(main.engine, "cancel_live", lambda page=None: calls.append("cancel"))
    previous = {sig: signal.getsignal(sig) for sig in main.EXIT_SIGNALS}
    try:
        for sig in main.EXIT_SIGNALS:
            signal.signal(sig, lambda signum, frame: calls.append(signum))
        main.cancel_live_on_exit_signals()
        signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
    assert calls == ["cancel", signal.SIGTERM]


def _wrapped_exit_handlers(main, server_handler):
    """Install ``server_handler`` as uvicorn's on each exit signal and wrap it; returns a
    function that puts the original handlers back."""
    previous = {sig: signal.getsignal(sig) for sig in main.EXIT_SIGNALS}
    for sig in main.EXIT_SIGNALS:
        signal.signal(sig, server_handler)
    main.cancel_live_on_exit_signals()

    def restore():
        for sig, handler in previous.items():
            signal.signal(sig, handler)

    return restore


def test_a_signal_during_the_cancel_skips_it_and_reaches_uvicorn(monkeypatch):
    """A second signal landing inside cancel_live, which holds a lock that is not re-entrant,
    must not cancel again on the same thread (the real server hung until kill -9)."""
    import main

    lock = threading.Lock()
    calls = []

    def cancel_live(page=None):
        if not lock.acquire(blocking=False):
            calls.append("re-entered")
            return
        try:
            calls.append("cancel")
            os.kill(os.getpid(), signal.SIGINT)
            time.sleep(0.05)  # the signal's handler runs here, inside the locked block
        finally:
            lock.release()

    monkeypatch.setattr(main.engine, "cancel_live", cancel_live)
    restore = _wrapped_exit_handlers(main, lambda signum, frame: calls.append(signum))
    try:
        signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)
    finally:
        restore()
    assert calls == ["cancel", signal.SIGINT, signal.SIGTERM]


def test_uvicorns_handler_runs_when_the_cancel_raises(monkeypatch):
    import main

    def cancel_live(page=None):
        raise RuntimeError("cancel failed")

    calls = []
    monkeypatch.setattr(main.engine, "cancel_live", cancel_live)
    restore = _wrapped_exit_handlers(main, lambda signum, frame: calls.append(signum))
    try:
        with pytest.raises(RuntimeError, match="cancel failed"):
            signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)
    finally:
        restore()
    assert calls == [signal.SIGTERM]


def test_off_the_main_thread_the_handlers_stay(monkeypatch):
    import main

    before = signal.getsignal(signal.SIGTERM)
    thread = threading.Thread(target=main.cancel_live_on_exit_signals)
    thread.start()
    thread.join()
    assert signal.getsignal(signal.SIGTERM) is before


def test_desktop_stop_server_cancels_live_runs_first(monkeypatch):
    import main

    spec = importlib.util.spec_from_file_location("cuflynx_desktop_shell_exit", DESKTOP_APP)
    shell = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(shell)
    server = types.SimpleNamespace(should_exit=False)
    seen = []
    monkeypatch.setattr(main.engine, "cancel_live",
                        lambda page=None: seen.append(server.should_exit))
    shell.stop_server(server)
    assert seen == [False]
    assert server.should_exit
