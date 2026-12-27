"""The physiome-modules release the packaged app ships, and libcuflynx's cache of it."""
import hashlib
import io
import tarfile
from pathlib import Path

import pytest

import bundled_library
from ca_imports import ca_import

pytest.importorskip("libcuflynx")

_SPEC = Path(__file__).resolve().parents[3] / "packaging" / "cuflynx.spec"


@pytest.fixture
def release(tmp_path, monkeypatch):
    """A small release libcuflynx pins, its archive outside the cache, and no network."""
    name = "physiome-modules-v1.tar.gz"
    archive = tmp_path / "server" / name
    archive.parent.mkdir()
    with tarfile.open(archive, "w:gz") as tar:
        info = tarfile.TarInfo("physiome-modules-v1/modules/a/a_modules.cellml")
        info.size = 4
        tar.addfile(info, io.BytesIO(b"<a/>"))
    pinned = {"url": f"https://no.invalid/{name}", "tag": "v1",
              "sha256": hashlib.sha256(archive.read_bytes()).hexdigest()}
    monkeypatch.setenv("CUFLYNX_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(ca_import("utilities.library_download"), "pinned_release",
                        lambda: dict(pinned))
    monkeypatch.setattr(bundled_library, "resource_path",
                        lambda *parts: tmp_path.joinpath("bundle", *parts))
    return {**pinned, "archive": archive}


def _ship(tmp_path, release, content=None):
    shipped = tmp_path / "bundle" / bundled_library.FOLDER / release["archive"].name
    shipped.parent.mkdir(parents=True)
    shipped.write_bytes(release["archive"].read_bytes() if content is None else content)
    return shipped


def test_the_shipped_library_is_used_without_a_network(tmp_path, release):
    release_file = _ship(tmp_path, release)
    assert bundled_library.status() == {"tag": "v1", "downloaded": False, "path": None}
    assert bundled_library.install() is True
    status = bundled_library.status()
    assert status["downloaded"] and Path(status["path"], "a", "a_modules.cellml").is_file()
    # what libcuflynx itself reads, with the archive's url unreachable
    assert ca_import("utilities.library_download").pinned_library_dir() == status["path"]
    release_file.unlink()
    assert bundled_library.install() is True    # kept in the cache


def test_an_app_that_ships_another_release_leaves_the_download_to_libcuflynx(release):
    assert bundled_library.install() is False
    assert bundled_library.status()["downloaded"] is False


def test_a_damaged_archive_is_not_installed(tmp_path, release):
    _ship(tmp_path, release, b"not the archive")
    with pytest.raises(ValueError, match="sha256"):
        bundled_library.install()
    assert bundled_library.status()["downloaded"] is False


def test_the_build_ships_only_the_pinned_bytes(tmp_path, release, monkeypatch):
    served = [b"something else", release["archive"].read_bytes()]
    monkeypatch.setattr(bundled_library.urllib.request, "urlopen",
                        lambda url, timeout: io.BytesIO(served.pop(0)))
    with pytest.raises(RuntimeError, match="sha256"):
        bundled_library.build_archive(tmp_path / "build")
    built = bundled_library.build_archive(tmp_path / "build")
    assert built.read_bytes() == release["archive"].read_bytes()
    assert bundled_library.build_archive(tmp_path / "build") == built   # not fetched again


def test_the_spec_ships_the_library():
    spec = _SPEC.read_text(encoding="utf-8")
    assert "bundled_library.build_archive(" in spec and "bundled_library.FOLDER" in spec


def test_config_names_the_library(client, release):
    assert client.get("/api/config").json()["pinned_module_library"] == {
        "tag": "v1", "downloaded": False, "path": None}
