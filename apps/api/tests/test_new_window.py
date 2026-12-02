"""A second CUFLynx server for a second working dir (new_window.py)."""

import sys
import urllib.parse

import pytest

import new_window
import runtime_paths
from inbox import RECEIVE_PORTS


def test_the_port_is_never_one_phlynx_sends_to(monkeypatch):
    ports = iter([RECEIVE_PORTS[0], RECEIVE_PORTS[-1], 40123])

    class FakeSocket:
        def __init__(self, *_):
            self.port = next(ports)

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def bind(self, _):
            pass

        def getsockname(self):
            return ("127.0.0.1", self.port)

    monkeypatch.setattr(new_window.socket, "socket", FakeSocket)
    assert new_window.free_port() == 40123


def test_from_source_it_runs_the_shell_script_server_only(monkeypatch):
    monkeypatch.setattr(runtime_paths, "is_frozen", lambda: False)
    cmd = new_window.command(40123)
    assert cmd[0] == sys.executable
    assert cmd[1].endswith("apps/desktop/app.py".replace("/", __import__("os").sep))
    assert cmd[2:] == ["--serve-only", "--port", "40123"]
    assert new_window.environment().get("PYINSTALLER_RESET_ENVIRONMENT") is None


def test_frozen_it_relaunches_the_bundle_as_a_new_application(monkeypatch):
    monkeypatch.setattr(runtime_paths, "is_frozen", lambda: True)
    monkeypatch.setenv("_PYI_ARCHIVE_FILE", "/bundle")
    assert new_window.command(40123) == [sys.executable, "--serve-only", "--port", "40123"]
    env = new_window.environment()
    assert "_PYI_ARCHIVE_FILE" not in env and env["PYINSTALLER_RESET_ENVIRONMENT"] == "1"


def test_the_url_opens_the_working_dir():
    url = new_window.window_url(40123, "/my studies/heart & lung")
    assert url.startswith("http://127.0.0.1:40123/?")
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    assert query == {"working_dir": ["/my studies/heart & lung"]}
    assert new_window.window_url(40123, "") == "http://127.0.0.1:40123/"


def test_a_server_that_stops_says_why(monkeypatch, tmp_path):
    """Stand in a command that prints and exits: the error carries its output, and its log
    goes."""
    monkeypatch.setattr(new_window.tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(new_window, "command", lambda port: [
        sys.executable, "-c", "print('no module named uvicorn'); raise SystemExit(3)"])
    with pytest.raises(new_window.NewWindowError, match="exit 3.*no module named uvicorn"):
        new_window.start("/w", timeout=20)
    assert list(tmp_path.iterdir()) == []


def test_the_route_returns_the_url_or_the_reason(client, monkeypatch):
    monkeypatch.setattr(new_window, "start", lambda wd: f"http://127.0.0.1:40123/?working_dir={wd}")
    r = client.post("/api/window/new", json={"working_dir": " /w "})
    assert r.status_code == 200 and r.json() == {"url": "http://127.0.0.1:40123/?working_dir=/w"}

    def fails(_):
        raise new_window.NewWindowError("the new window's server stopped (exit 1): boom")

    monkeypatch.setattr(new_window, "start", fails)
    r = client.post("/api/window/new", json={"working_dir": "/w"})
    assert r.status_code == 500 and "boom" in r.json()["detail"]
