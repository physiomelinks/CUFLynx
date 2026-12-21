"""Tests for the server-side filesystem browser endpoint (/api/fs/list)."""

import io
import zipfile
from pathlib import Path

import omex_import
import pytest


def test_fs_list_directory(client, tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "a.txt").write_text("x")
    body = client.get("/api/fs/list", params={"path": str(tmp_path)}).json()
    assert body["path"] == str(tmp_path)
    assert body["parent"] == str(tmp_path.parent)
    names = [e["name"] for e in body["entries"]]
    # directories sort before files
    assert names == ["sub", "a.txt"]
    assert body["entries"][0]["is_dir"] is True
    assert body["entries"][1]["is_dir"] is False


def test_fs_list_dirs_only(client, tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "a.txt").write_text("x")
    body = client.get(
        "/api/fs/list", params={"path": str(tmp_path), "dirs_only": True}
    ).json()
    assert [e["name"] for e in body["entries"]] == ["sub"]


def test_fs_list_defaults_to_home(client):
    body = client.get("/api/fs/list").json()
    assert body["path"]  # some absolute home path
    assert "entries" in body


def test_fs_list_missing_dir_404(client, tmp_path):
    resp = client.get("/api/fs/list", params={"path": str(tmp_path / "nope")})
    assert resp.status_code == 404


def test_fs_mkdir_creates_folder(client, tmp_path):
    resp = client.post("/api/fs/mkdir", json={"parent": str(tmp_path), "name": "outputs"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["path"] == str(tmp_path / "outputs")
    assert (tmp_path / "outputs").is_dir()


def test_fs_mkdir_rejects_bad_name(client, tmp_path):
    for bad in ["", "a/b", "..", "."]:
        resp = client.post("/api/fs/mkdir", json={"parent": str(tmp_path), "name": bad})
        assert resp.status_code == 422, bad


def test_fs_mkdir_conflict_409(client, tmp_path):
    (tmp_path / "dup").mkdir()
    resp = client.post("/api/fs/mkdir", json={"parent": str(tmp_path), "name": "dup"})
    assert resp.status_code == 409


def test_fs_model_serves_a_model_file(client, tmp_path):
    (tmp_path / "m.cellml").write_bytes(b"<model/>")
    resp = client.get("/api/fs/model", params={"path": str(tmp_path / "m.cellml")})
    assert resp.status_code == 200, resp.text
    assert resp.content == b"<model/>"


def test_fs_model_zips_a_folder_by_its_paths_without_hidden_files(client, tmp_path):
    (tmp_path / "units").mkdir()
    (tmp_path / ".git").mkdir()
    (tmp_path / "m.cellml").write_text("<model/>")
    (tmp_path / "units" / "ticks.cellml").write_text("<model/>")
    (tmp_path / ".git" / "config").write_text("x")
    resp = client.get("/api/fs/model", params={"path": str(tmp_path)})
    assert resp.status_code == 200, resp.text
    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        assert sorted(zf.namelist()) == ["m.cellml", "units/ticks.cellml"]


def test_fs_model_folder_loads_as_an_archive(client, tmp_path):
    source = Path(__file__).resolve().parents[3] / "resources" / "Lotka_Volterra_forced.cellml"
    (tmp_path / source.name).write_bytes(source.read_bytes())
    data = client.get("/api/fs/model", params={"path": str(tmp_path)}).content
    resp = client.post("/api/omex/upload", files={"file": ("study.zip", data)})
    assert resp.status_code == 200, resp.text
    assert resp.json()["model_filename"] == source.name


def test_fs_model_refuses_what_is_not_a_model(client, tmp_path, monkeypatch):
    def status(path):
        return client.get("/api/fs/model", params={"path": str(path)}).status_code

    (tmp_path / "id_rsa").write_text("x")
    (tmp_path / "empty").mkdir()
    assert status(tmp_path / "id_rsa") == 422
    assert status(tmp_path / "empty") == 422
    assert status(tmp_path / "nope.cellml") == 404
    assert status("m.cellml") == 422
    monkeypatch.setattr(omex_import, "MAX_UNCOMPRESSED_BYTES", 0)
    resp = client.get("/api/fs/model", params={"path": str(tmp_path)})
    assert resp.status_code == 422
    assert "holds more than" in resp.json()["detail"]


@pytest.mark.parametrize("origin", ["https://phlynx.com", "https://www.phlynx.com", "null"])
@pytest.mark.parametrize("name", ["m.cellml", ""])  # a file, and its folder
def test_fs_model_refuses_other_pages(client, tmp_path, origin, name):
    (tmp_path / "m.cellml").write_text("<model/>")
    resp = client.get("/api/fs/model", params={"path": str(tmp_path / name)}, headers={"Origin": origin})
    assert resp.status_code == 403
    assert b"<model/>" not in resp.content


@pytest.mark.parametrize("origin", ["http://testserver", "http://localhost:5173", "http://127.0.0.1:5173"])
def test_fs_model_serves_its_own_page(client, tmp_path, origin):
    (tmp_path / "m.cellml").write_text("<model/>")
    resp = client.get(
        "/api/fs/model", params={"path": str(tmp_path / "m.cellml")}, headers={"Origin": origin})
    assert resp.status_code == 200, resp.text
