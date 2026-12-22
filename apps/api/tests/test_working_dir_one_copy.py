"""A working dir that keeps one copy of each input, for git to keep the history (#676).

libcuflynx records the mode (``keep_one_copy``) and finds it (``one_copy_root``); these tests
stand in for it and check what the app asks and answers.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import working_dir


@pytest.fixture
def ca(monkeypatch, tmp_path):
    """A working dir, and a libcuflynx holding the mode in memory."""
    work = tmp_path / "study"
    work.mkdir()
    roots = set()

    def keep_one_copy(directory, on):
        (roots.add if on else roots.discard)(directory)

    def one_copy_root(directory):
        return next((r for r in roots if Path(directory).is_relative_to(r)), None)

    fakes = {"keep_one_copy": keep_one_copy, "one_copy_root": one_copy_root}
    monkeypatch.setattr(working_dir, "_ca", lambda name, needs=None: fakes[name])
    return work


def test_a_working_dir_keeps_dated_copies_until_turned_on(client, ca):
    resp = client.get("/api/working-dir/one-copy", params={"dir": str(ca)})
    assert resp.json() == {"on": False, "root": None}
    resp = client.post("/api/working-dir/one-copy", json={"dir": str(ca), "on": True})
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"on": True, "root": str(ca)}
    resp = client.post("/api/working-dir/one-copy", json={"dir": str(ca), "on": False})
    assert resp.json() == {"on": False, "root": None}


def test_a_folder_inside_a_one_copy_working_dir_says_which_one(client, ca):
    inner = ca / "system_models" / "output"
    inner.mkdir(parents=True)
    client.post("/api/working-dir/one-copy", json={"dir": str(ca), "on": True})
    resp = client.get("/api/working-dir/one-copy", params={"dir": str(inner)})
    assert resp.json() == {"on": True, "root": str(ca)}


def test_not_a_folder_is_refused(client, ca):
    resp = client.post("/api/working-dir/one-copy", json={"dir": str(ca / "nope"), "on": True})
    assert resp.status_code == 422


def test_a_ca_without_it_says_which_ca_is_needed(client, monkeypatch, tmp_path):
    from ca_imports import CaImportError

    def missing(module, name):
        raise CaImportError(name)

    monkeypatch.setattr(working_dir, "ca_from", missing)
    assert client.get("/api/working-dir/one-copy",
                      params={"dir": str(tmp_path)}).json() == {"on": False, "root": None}
    resp = client.post("/api/working-dir/one-copy", json={"dir": str(tmp_path), "on": True})
    assert resp.status_code == 422
    assert "circulatory_autogen#896" in resp.json()["detail"]
