"""A modular CellML model from a folder or a plain zip keeps its modules (#524).

PhLynx's modular export (``resources/phlynx_modular_decay.omex``) unpacked into loose
files: ``model.cellml`` imports ``decay.cellml`` and ``units/ticks.cellml``. Dropped as a
folder (each file named by its path) or as a zip with no ``manifest.xml``, it loads as
the archive does, and a send to PhLynx returns the module and units files unchanged.
"""

from __future__ import annotations

import base64
import io
import zipfile

import omex_import
import pytest
from conftest import RESOURCES_DIR

MODULAR = RESOURCES_DIR / "phlynx_modular_decay.omex"
FILES = ("model.cellml", "decay.cellml", "units/ticks.cellml")


def _members() -> dict[str, bytes]:
    with zipfile.ZipFile(MODULAR) as zf:
        return {n: zf.read(n) for n in FILES}


def _read(blob: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        return {n: zf.read(n) for n in zf.namelist() if not n.endswith("/")}


def _plain_zip(members: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, blob in members.items():
            zf.writestr(name, blob)
    return buf.getvalue()


def _upload_folder(client, tmp_path, members: dict[str, bytes], folder="decay_study"):
    files = [("files", (f"{folder}/{name}", blob, "application/xml"))
             for name, blob in members.items()]
    return client.post("/api/models/upload", params={"working_dir": str(tmp_path)},
                       files=files)


def test_bundle_zip_keeps_paths_and_strips_the_shared_folder():
    blob = omex_import.bundle_zip({
        "/study/model.cellml": b"m", "study/units/ticks.cellml": b"u", "study\\decay.cellml": b"d",
    })
    assert _read(blob) == {"model.cellml": b"m", "units/ticks.cellml": b"u", "decay.cellml": b"d"}
    # Loose files with no folder in common keep their names.
    assert set(_read(omex_import.bundle_zip({"a.cellml": b"", "units/u.cellml": b""}))) == {
        "a.cellml", "units/u.cellml"}


@pytest.mark.parametrize("name", ["../model.cellml", "study/../../x.cellml", "C:/x.cellml"])
def test_bundle_zip_refuses_a_path_out_of_the_folder(name):
    with pytest.raises(omex_import.OmexImportError):
        omex_import.bundle_zip({name: b"", "model.cellml": b""})


def test_a_folder_upload_with_a_path_out_of_it_is_refused(client):
    resp = client.post("/api/models/upload", files=[
        ("files", ("../model.cellml", b"<model/>", "application/xml")),
        ("files", ("decay.cellml", b"<model/>", "application/xml")),
    ])
    assert resp.status_code == 422
    assert "not a path inside the folder" in resp.json()["detail"]


def test_a_modular_folder_loads_and_sends_its_modules_back(client, tmp_path, requires_simulation):
    members = _members()
    resp = _upload_folder(client, tmp_path, members)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["model_filename"] == "model.cellml"
    variables = client.get(f"/api/models/{body['model_id']}/variables").json()
    assert variables["odes"] == ["decay_1/x", "decay_2/x"]

    resp = client.post("/api/phlynx/send", json={
        "model_id": body["model_id"], "source": "current",
        "values": {"instance_parameters/decay_1_k": 0.25},
    })
    assert resp.status_code == 200, resp.text
    assert resp.json()["unresolved"] == []
    sent = base64.b64decode(resp.json()["base64"])
    out = _read(sent)
    assert out["decay.cellml"] == members["decay.cellml"]
    assert out["units/ticks.cellml"] == members["units/ticks.cellml"]
    assert 'xlink:href="units/ticks.cellml"' in out["model.cellml"].decode()
    # The folder had no manifest: the one sent lists every file, the model as master.
    with zipfile.ZipFile(io.BytesIO(sent)) as zf:
        entries = omex_import.read_manifest(zf)["entries"]
    assert {omex_import.member_path(e["location"]) for e in entries} >= set(FILES)
    assert [omex_import.member_path(e["location"]) for e in entries if e["master"]] == [
        "model.cellml"]

    resp = client.post("/api/omex/upload", params={"working_dir": str(tmp_path / "back")},
                       files={"file": ("back.omex", sent, "application/zip")})
    assert resp.status_code == 200, resp.text
    variables = client.get(f"/api/models/{resp.json()['model_id']}/variables").json()
    assert variables["initial_values"]["instance_parameters/decay_1_k"] == pytest.approx(0.25)


def test_a_plain_zip_of_a_modular_folder_is_read_as_an_archive(client, tmp_path,
                                                                requires_simulation):
    blob = _plain_zip({f"decay_study/{n}": b for n, b in _members().items()})
    resp = client.post("/api/working-dir/zip",
                       files={"file": ("decay_study.zip", blob, "application/zip")})
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"kind": "omex"}
    resp = client.post("/api/omex/upload", params={"working_dir": str(tmp_path)},
                       files={"file": ("decay_study.zip", blob, "application/zip")})
    assert resp.status_code == 200, resp.text
    variables = client.get(f"/api/models/{resp.json()['model_id']}/variables").json()
    assert variables["odes"] == ["decay_1/x", "decay_2/x"]


def test_a_zip_with_no_model_and_no_study_is_still_refused(client):
    blob = _plain_zip({"notes.txt": b"hello"})
    resp = client.post("/api/working-dir/zip",
                       files={"file": ("notes.zip", blob, "application/zip")})
    assert resp.status_code == 422
