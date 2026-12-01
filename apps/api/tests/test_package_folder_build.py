"""scripts/package.py builds a folder and packs it as the download (T-0315).

A onefile executable unpacked the whole bundle into a temp folder on every launch, most of
a 13.6 s start. The folder build is downloaded as one archive per OS, and on Linux the
copies casadi's wheel ships of each library are turned into symlinks first.
"""
import importlib.util
import os
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

PACKAGE_SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "package.py"


@pytest.fixture
def packager():
    spec = importlib.util.spec_from_file_location("cuflynx_packager_folder", PACKAGE_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    yield module
    sys.modules.pop(spec.name, None)


@pytest.mark.unit
@pytest.mark.parametrize("platform, app, exe", [
    ("linux", "CUFLynx", "CUFLynx/CUFLynx"),
    ("win32", "CUFLynx", "CUFLynx/CUFLynx.exe"),
    ("darwin", "CUFLynx.app", "CUFLynx.app/Contents/MacOS/CUFLynx"),
])
def test_what_is_built_per_platform(packager, platform, app, exe):
    dist = Path("dist")
    assert packager.app_dir(dist, platform) == dist / app
    assert packager.executable(dist, platform) == dist / exe


def _fake_bundle(root: Path) -> Path:
    app = root / "CUFLynx"
    lib = app / "_internal" / "casadi"
    lib.mkdir(parents=True)
    body = os.urandom(8192)
    for name in ("libcasadi.so", "libcasadi.so.3", "libcasadi.so.3.7"):
        (lib / name).write_bytes(body)
    (lib / "other.so").write_bytes(os.urandom(8192))
    (app / "_internal" / "libcasadi.so.3.7").write_bytes(body)  # same bytes, other folder
    exe = app / "CUFLynx"
    exe.write_bytes(b"#!/bin/sh\n" + b"x" * 5000)
    exe.chmod(0o755)
    return app


@pytest.mark.unit
@pytest.mark.skipif(sys.platform == "win32", reason="symlinks")
def test_duplicate_libraries_become_symlinks_to_the_versioned_one(packager, tmp_path):
    app = _fake_bundle(tmp_path)
    lib = app / "_internal" / "casadi"

    saved = packager.link_duplicates(app)

    assert saved == 2 * 8192
    assert not (lib / "libcasadi.so.3.7").is_symlink()
    for name in ("libcasadi.so", "libcasadi.so.3"):
        assert os.readlink(lib / name) == "libcasadi.so.3.7"
        assert (lib / name).read_bytes() == (lib / "libcasadi.so.3.7").read_bytes()
    assert not (lib / "other.so").is_symlink()
    # Only within one folder: a link across folders would be a path the loader never asked for.
    assert not (app / "_internal" / "libcasadi.so.3.7").is_symlink()


@pytest.mark.unit
@pytest.mark.skipif(sys.platform == "win32", reason="symlinks and the executable bit")
def test_the_linux_download_keeps_symlinks_and_the_executable_bit(packager, tmp_path):
    app = _fake_bundle(tmp_path)
    packager.link_duplicates(app)

    out = packager.write_archive(app, tmp_path / "CUFLynx-linux-x86_64", "linux")

    assert out.name == "CUFLynx-linux-x86_64.tar.gz"
    with tarfile.open(out) as tar:
        members = {m.name: m for m in tar.getmembers()}
    assert members["CUFLynx/CUFLynx"].mode & 0o111
    link = members["CUFLynx/_internal/casadi/libcasadi.so"]
    assert link.issym() and link.linkname == "libcasadi.so.3.7"


@pytest.mark.unit
def test_the_windows_download_is_a_zip_of_the_folder(packager, tmp_path):
    app = _fake_bundle(tmp_path)

    out = packager.write_archive(app, tmp_path / "CUFLynx-windows-x86_64", "win32")

    assert out.name == "CUFLynx-windows-x86_64.zip"
    names = zipfile.ZipFile(out).namelist()
    assert "CUFLynx/CUFLynx" in names  # one top-level folder, as Extract All makes it
    assert all(n.startswith("CUFLynx/") for n in names)
