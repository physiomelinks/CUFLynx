"""scripts/package.py builds a folder and packs it as the download (T-0315).

A onefile executable unpacked the whole bundle into a temp folder on every launch, most of
a 13.6 s start. The folder build is downloaded as one archive per OS, and on Linux the
copies casadi's wheel ships of each library are turned into symlinks first.
"""
import importlib.util
import os
import shutil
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


def _record_macos_tools(packager, monkeypatch):
    """Stand in for ``ditto`` (a copy keeping symlinks) and ``hdiutil`` (recorded with the
    staged folder's layout as it was when the image was made)."""
    calls = []

    def run(cmd, check):
        assert check
        if cmd[0] == "ditto":
            shutil.copytree(cmd[1], cmd[2], symlinks=True)
            return
        src = Path(cmd[cmd.index("-srcfolder") + 1])
        layout = {p.name: os.readlink(p) if p.is_symlink() else p.is_dir() for p in src.iterdir()}
        calls.append((cmd, layout))
        Path(cmd[-1]).write_bytes(b"dmg")

    monkeypatch.setattr(packager.subprocess, "run", run)
    return calls


@pytest.mark.unit
@pytest.mark.skipif(sys.platform == "win32", reason="symlinks")
def test_the_macos_disk_image_holds_the_app_beside_an_applications_link(
        packager, tmp_path, monkeypatch):
    calls = _record_macos_tools(packager, monkeypatch)
    dist = tmp_path / "dist"
    exe = packager.executable(dist, "darwin")
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"exe")

    out = packager.write_dmg(packager.app_dir(dist, "darwin"), dist / "CUFLynx-macos-arm64")

    assert out == dist / "CUFLynx-macos-arm64.dmg" and out.is_file()
    ((cmd, layout),) = calls
    assert layout == {"CUFLynx.app": True, "Applications": "/Applications"}
    assert cmd[:2] == ["hdiutil", "create"]
    assert cmd[cmd.index("-volname") + 1] == "CUFLynx"
    assert cmd[cmd.index("-format") + 1] == "UDZO"  # compressed, read-only
    assert sorted(p.name for p in dist.iterdir()) == ["CUFLynx-macos-arm64.dmg", "CUFLynx.app"]


@pytest.mark.unit
@pytest.mark.parametrize("platform, downloads", [
    ("darwin", ["CUFLynx-x.zip", "CUFLynx-x.dmg"]),
    ("linux", ["CUFLynx-x.tar.gz"]),
])
def test_the_disk_image_is_written_on_macos_only(packager, tmp_path, monkeypatch,
                                                 platform, downloads):
    monkeypatch.setattr(packager, "DIST", tmp_path)
    monkeypatch.setattr(packager.sys, "platform", platform)
    monkeypatch.setattr(packager.sys, "argv", ["package.py", "--no-build", "--archive", "CUFLynx-x"])
    for name in ("ensure_build_deps", "check_mpi_is_freezable", "link_duplicates"):
        monkeypatch.setattr(packager, name, lambda *a: 0)
    monkeypatch.setattr(packager.subprocess, "run", lambda *a, **k: None)  # PyInstaller
    exe = packager.executable(tmp_path, platform)
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"exe")
    written = []

    def writer(suffix):
        def write(app, stem, *platform_arg):
            out = stem.with_name(stem.name + suffix)
            out.write_bytes(b"x")
            written.append(out.name)
            return out
        return write

    monkeypatch.setattr(packager, "write_archive", writer(".zip" if platform == "darwin" else ".tar.gz"))
    monkeypatch.setattr(packager, "write_dmg", writer(".dmg"))

    assert packager.main() == 0
    assert written == downloads
