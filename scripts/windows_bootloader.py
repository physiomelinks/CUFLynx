#!/usr/bin/env python3
"""Compile PyInstaller's Windows bootloader from source, and check the app was built with it.

The bootloader in PyInstaller's wheel is one fixed binary that antivirus signatures match,
because malware built with PyInstaller carries it too. Compiled here, its code is our own.

    python scripts/windows_bootloader.py build            # before scripts/package.py
    python scripts/windows_bootloader.py check CUFLynx.exe  # after it

``build`` takes the source of the PyInstaller version already installed, deletes the
bootloaders shipped in it, compiles them (needs the MSVC build tools) and installs the
result over the wheel. Both commands compare the ``.text`` section, the machine code:
PyInstaller rewrites an app's icon, version resource and checksum, never its code.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import struct
import subprocess
import sys
import tarfile
import tempfile
from importlib import metadata, util
from pathlib import Path

#: Console and windowed, each with a debug form.
VARIANTS = ("run.exe", "run_d.exe", "runw.exe", "runw_d.exe")
PLATFORM_DIR = "Windows-64bit-intel"
#: What ``build`` leaves beside the installed bootloaders for ``check``.
RECORD = "cuflynx_bootloader.json"


def code_hash(exe: Path) -> str:
    """The sha256 of a Windows executable's ``.text`` section."""
    data = Path(exe).read_bytes()
    try:
        if data[:2] != b"MZ":
            raise ValueError
        pe = struct.unpack_from("<I", data, 0x3C)[0]
        if data[pe:pe + 4] != b"PE\0\0":
            raise ValueError
        count = struct.unpack_from("<H", data, pe + 6)[0]
        table = pe + 24 + struct.unpack_from("<H", data, pe + 20)[0]
        for at in range(table, table + 40 * count, 40):
            if data[at:at + 8].rstrip(b"\0") == b".text":
                size, start = struct.unpack_from("<II", data, at + 16)
                if size and start + size <= len(data):
                    return hashlib.sha256(data[start:start + size]).hexdigest()
    except (ValueError, struct.error):
        pass
    raise SystemExit(f"{exe} is not a Windows executable with a .text section")


def code_hashes(directory: Path) -> dict[str, str]:
    return {name: code_hash(directory / name) for name in VARIANTS}


def still_stock(compiled: dict[str, str], stock: dict[str, str]) -> list[str]:
    """The compiled variants whose code is one of the stock bootloaders'."""
    return [name for name, digest in compiled.items() if digest in stock.values()]


def installed_dir() -> Path:
    spec = util.find_spec("PyInstaller")
    if spec is None:
        raise SystemExit("PyInstaller is not installed")
    return Path(spec.origin).parent / "bootloader" / PLATFORM_DIR


def fetch_source(version: str, into: Path) -> Path:
    subprocess.run([sys.executable, "-m", "pip", "download", "--no-binary", ":all:", "--no-deps",
                    f"pyinstaller=={version}", "-d", str(into)], check=True)
    archive, = into.glob("*.tar.gz")
    with tarfile.open(archive) as tar:
        tar.extractall(into, filter="data")
    return into / archive.name[:-len(".tar.gz")]


def build() -> None:
    version = metadata.version("pyinstaller")
    stock = code_hashes(installed_dir())
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        source = fetch_source(version, Path(tmp))
        built = source / "PyInstaller" / "bootloader" / PLATFORM_DIR
        for exe in built.glob("*.exe"):
            exe.unlink()
        print(f"Compiling the PyInstaller {version} bootloader", flush=True)
        subprocess.run([sys.executable, "./waf", "distclean", "all", "--target-arch=64bit"],
                       cwd=source / "bootloader", check=True)
        compiled = code_hashes(built)
        if same := still_stock(compiled, stock):
            raise SystemExit(f"the compiled bootloader has the stock one's code: {', '.join(same)}")
        subprocess.run([sys.executable, "-m", "pip", "install", "--force-reinstall", "--no-deps",
                        str(source)], check=True)
    if code_hashes(installed_dir()) != compiled:
        raise SystemExit("the installed PyInstaller does not have the compiled bootloader")
    (installed_dir() / RECORD).write_text(json.dumps({"stock": stock, "compiled": compiled}))
    for name in VARIANTS:
        print(f"{name}: stock {stock[name][:16]}, compiled {compiled[name][:16]}")


def check(exe: Path) -> None:
    record = installed_dir() / RECORD
    if not record.is_file():
        raise SystemExit("no compiled bootloader: run `windows_bootloader.py build` first")
    hashes = json.loads(record.read_text())
    code = code_hash(exe)
    if code in hashes["stock"].values():
        raise SystemExit(f"{exe} was built with PyInstaller's stock bootloader")
    if code not in hashes["compiled"].values():
        raise SystemExit(f"{exe} has neither the compiled bootloader's code nor the stock one's")
    print(f"{exe} has the compiled bootloader ({code[:16]})")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("build")
    commands.add_parser("check").add_argument("exe", type=Path)
    args = parser.parse_args(argv)
    build() if args.command == "build" else check(args.exe)


if __name__ == "__main__":
    main()
