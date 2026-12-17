#!/usr/bin/env python3
"""Build the CUFLynx desktop app: a folder holding the CUFLynx executable.

    python scripts/package.py                # build frontend + freeze
    python scripts/package.py --no-build     # reuse the existing apps/web/dist
    python scripts/package.py --clean        # wipe build/ and dist/ first
    python scripts/package.py --archive CUFLynx-linux-x86_64   # also write the download

Output: ``dist/CUFLynx/`` with ``CUFLynx`` (``CUFLynx.exe`` on Windows) inside it, and on
macOS ``dist/CUFLynx.app``. ``--archive NAME`` packs what users download into ``dist/``:
``NAME.tar.gz`` on Linux, ``NAME.zip`` on Windows and macOS (the .app), and on macOS also
``NAME.dmg``, a disk image to drag ``CUFLynx.app`` from into Applications (unsigned: #71).

PyInstaller cannot cross-compile: run this on the OS you want to ship for. The
release workflow (.github/workflows/release.yml) does exactly that on Linux,
macOS and Windows runners.

The build interpreter's installed packages are what get frozen, so run this in an
environment that has the app's deps *and* the simulation stack (myokit, libcellml,
casadi) — see packaging/cuflynx.spec for why. ``scripts/install.py`` sets that up.
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB_DIR = ROOT / "apps" / "web"
SPEC = ROOT / "packaging" / "cuflynx.spec"
DIST = ROOT / "dist"
BUILD = ROOT / "build"

# Needed to build, but not to run the app from source, so they're not in
# apps/api/pyproject.toml's runtime deps.
BUILD_REQUIREMENTS = ["pyinstaller>=6.0", "pywebview>=5.0"]


def node_cmd(script: str) -> list[str]:
    """yarn <script> if available, else npm run <script> (resolved via which, so
    Windows' .CMD shims work — CreateProcess doesn't consult PATHEXT)."""
    yarn = shutil.which("yarn")
    if yarn:
        return [yarn, script]
    npm = shutil.which("npm")
    if npm:
        return [npm, "run", script]
    sys.exit(
        "error: neither 'yarn' nor 'npm' is on PATH. Install Node.js — it's only "
        "needed to build the frontend."
    )


def ensure_build_deps() -> None:
    """Install PyInstaller / pywebview into the *building* interpreter if absent."""
    missing = []
    for mod, req in (("PyInstaller", BUILD_REQUIREMENTS[0]), ("webview", BUILD_REQUIREMENTS[1])):
        try:
            __import__(mod)
        except ImportError:
            missing.append(req)
    if not missing:
        return
    print(f"Installing build deps: {' '.join(missing)}", flush=True)
    subprocess.run([sys.executable, "-m", "pip", "install", *missing], check=True)


def check_mpi_is_freezable() -> None:
    """Refuse to build against an MPI that cannot survive being frozen (#330).

    A locally built macOS app aborted on its first simulation with

        The MPI_Comm_dup() function was called before MPI_INIT was invoked
        Local abort before MPI_INIT completed

    while the *downloaded* build of the same version worked. That wording is
    OpenMPI's, and the asymmetry is the whole diagnosis: CI installs
    ``.[analysis]``, which brings the pip ``mpich`` wheel, and MPICH is a single
    shared library. OpenMPI instead loads its MCA components as separate plugins
    from ``<prefix>/lib/openmpi/*.so``, and PyInstaller does not collect them --
    so inside the bundle ``MPI_Init`` cannot complete and the next MPI call
    aborts exactly like that.

    The failure is therefore invisible at build time and fatal at run time, on a
    toolchain that works perfectly when running from source. That is precisely
    the shape the spec already refuses to ship for casadi, Sundials and
    ``Python.h``: fail here, where the fix is one ``pip install``, rather than in
    a user's hands.

    A warning rather than a hard error when MPI cannot be inspected at all: the
    bundle is usable single-core without MPI, and this must not block a build
    that never wanted it.
    """
    try:
        import mpi4py  # noqa: PLC0415 - optional, and only needed here

        # Only the library's name is needed, which MPI allows before MPI_Init. Importing
        # mpi4py.MPI would otherwise initialise MPI in this build process, and its finalize at
        # exit aborts on macOS with the mpich wheel ("OFI poll failed", #330).
        rc = getattr(mpi4py, "rc", None)
        if rc is not None:
            rc.initialize = False
            rc.finalize = False
        from mpi4py import MPI  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001 - no mpi4py is a legitimate build
        print(
            f"note: mpi4py is not importable ({exc.__class__.__name__}), so this build "
            "will be single-core only.",
            flush=True,
        )
        return

    try:
        library = MPI.Get_library_version().strip().replace("\x00", "")
    except Exception as exc:  # noqa: BLE001
        print(f"warning: could not identify the MPI library ({exc}).", flush=True)
        return

    first = library.splitlines()[0] if library else "(unknown)"
    print(f"MPI: {first}", flush=True)

    if "open mpi" in library.lower() or "open-mpi" in library.lower():
        sys.exit(
            "error: mpi4py in this environment is linked against Open MPI, which does "
            "not survive PyInstaller.\n"
            "  Open MPI loads its MCA components as plugins from <prefix>/lib/openmpi,\n"
            "  which are not collected into the bundle, so the built app dies at the\n"
            "  first simulation with 'MPI_Comm_dup() ... called before MPI_INIT' (#330)\n"
            "  -- even though running from source works fine.\n"
            "\n"
            "  Use the self-contained MPICH wheel the released builds use:\n"
            "      pip install mpich\n"
            "      pip install --force-reinstall --no-cache-dir --no-binary=mpi4py mpi4py\n"
            "  (the second line rebuilds mpi4py against it), then re-run this script."
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Package CUFLynx as a desktop app.")
    parser.add_argument(
        "--no-build", action="store_true", help="reuse the existing apps/web/dist"
    )
    parser.add_argument(
        "--clean", action="store_true", help="remove build/ and dist/ before building"
    )
    parser.add_argument(
        "--archive", metavar="NAME",
        help="also write the download, dist/NAME.tar.gz (Linux) or dist/NAME.zip, "
        "and dist/NAME.dmg on macOS",
    )
    args = parser.parse_args()

    if args.clean:
        for d in (BUILD, DIST):
            if d.is_dir():
                print(f"Removing {d}", flush=True)
                shutil.rmtree(d)

    ensure_build_deps()
    check_mpi_is_freezable()

    if not args.no_build:
        cmd = node_cmd("build")
        print(f"Building frontend: {' '.join(cmd)}", flush=True)
        subprocess.run(cmd, cwd=str(WEB_DIR), check=True)

    print("Freezing with PyInstaller...", flush=True)
    subprocess.run(
        [
            sys.executable, "-m", "PyInstaller",
            "--noconfirm",
            "--distpath", str(DIST),
            "--workpath", str(BUILD),
            str(SPEC),
        ],
        cwd=str(ROOT),
        check=True,
    )

    exe = executable(DIST, sys.platform)
    if not exe.is_file():
        sys.exit(f"error: expected executable not found at {exe}")
    app = app_dir(DIST, sys.platform)
    if sys.platform.startswith("linux"):
        saved = link_duplicates(app)
        print(f"Linked duplicate libraries: {saved / 2 ** 20:.0f} MB saved", flush=True)
    print(f"\nBuilt {app}  ({_size_mb(app):.0f} MB)\nRun {exe}.")
    if args.archive:
        outs = [write_archive(app, DIST / args.archive, sys.platform)]
        if sys.platform == "darwin":
            outs.append(write_dmg(app, DIST / args.archive))
        for out in outs:
            print(f"Download: {out}  ({out.stat().st_size / 2 ** 20:.0f} MB)")
    return 0


def app_dir(dist: Path, platform: str) -> Path:
    """What users get: the CUFLynx folder, or CUFLynx.app on macOS."""
    return dist / ("CUFLynx.app" if platform == "darwin" else "CUFLynx")


def executable(dist: Path, platform: str) -> Path:
    """The executable to run inside :func:`app_dir`."""
    if platform == "darwin":
        return dist / "CUFLynx.app" / "Contents" / "MacOS" / "CUFLynx"
    return dist / "CUFLynx" / ("CUFLynx.exe" if platform == "win32" else "CUFLynx")


def link_duplicates(folder: Path) -> int:
    """Replace byte-identical files in one directory by relative symlinks; return bytes saved.

    Wheels cannot hold symlinks, so casadi ships ``libcasadi.so``, ``libcasadi.so.3.7`` and
    the like as separate copies (126 MB of the Linux bundle). The longest name, the fully
    versioned one, stays a file and the others point at it, as an installed library's are.
    Linux only: a symlink added to a macOS .app breaks its signature, and Windows has none.
    """
    saved = 0
    for directory in [folder, *(d for d in folder.rglob("*") if d.is_dir() and not d.is_symlink())]:
        groups: dict[tuple[int, bytes], list[Path]] = {}
        for f in directory.iterdir():
            if f.is_file() and not f.is_symlink() and f.stat().st_size >= 4096:
                digest = hashlib.blake2b(f.read_bytes(), digest_size=16).digest()
                groups.setdefault((f.stat().st_size, digest), []).append(f)
        for (size, _), files in groups.items():
            if len(files) < 2:
                continue
            keep, *rest = sorted(files, key=lambda f: (-len(f.name), f.name))
            for f in rest:
                f.unlink()
                f.symlink_to(keep.name)
                saved += size
    return saved


def write_archive(app: Path, stem: Path, platform: str) -> Path:
    """Pack ``app`` (kept as the archive's one top-level entry) as the download.

    Linux gets a .tar.gz, which keeps the executable bit and symlinks. macOS gets a zip
    made by ``ditto``, the one zip writer that keeps an app bundle's symlinks and
    signature. Windows gets a plain zip.
    """
    if platform == "darwin":
        out = stem.with_name(stem.name + ".zip")
        subprocess.run(["ditto", "-c", "-k", "--keepParent", str(app), str(out)], check=True)
        return out
    fmt = "zip" if platform == "win32" else "gztar"
    return Path(shutil.make_archive(str(stem), fmt, root_dir=app.parent, base_dir=app.name))


def stage_dmg(app: Path, folder: Path) -> Path:
    """Lay out the disk image's contents in ``folder``: ``app`` copied by ``ditto`` (which
    keeps the bundle's symlinks and signature) next to an ``Applications`` link, so the
    window that opens shows where to drag it."""
    folder.mkdir(parents=True)
    subprocess.run(["ditto", str(app), str(folder / app.name)], check=True)
    (folder / "Applications").symlink_to("/Applications")
    return folder


def write_dmg(app: Path, stem: Path) -> Path:
    """Pack ``app`` as ``stem.dmg``, a compressed read-only disk image (macOS only, made by
    ``hdiutil``). It is not signed or notarised (#71), so Finder still blocks the copied app
    until its quarantine flag is cleared, as for the zip."""
    out = stem.with_name(stem.name + ".dmg")
    with tempfile.TemporaryDirectory(dir=stem.parent) as tmp:
        staged = stage_dmg(app, Path(tmp) / "CUFLynx")
        subprocess.run(["hdiutil", "create", "-volname", "CUFLynx", "-srcfolder", str(staged),
                        "-fs", "HFS+", "-format", "UDZO", "-ov", str(out)], check=True)
    return out


def _size_mb(path: Path) -> float:
    return sum(f.lstat().st_size for f in path.rglob("*")) / 2 ** 20


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except subprocess.CalledProcessError as exc:
        sys.exit(f"\nerror: command failed ({exc.returncode}): {' '.join(map(str, exc.cmd))}")
