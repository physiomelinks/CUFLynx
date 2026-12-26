"""The Windows release is built with a bootloader compiled here, not PyInstaller's stock one
(#73): scripts/windows_bootloader.py, and the steps of release.yml that run it."""

from __future__ import annotations

import importlib.util
import json
import struct
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location(
    "windows_bootloader", ROOT / "scripts" / "windows_bootloader.py")
wb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(wb)


def _exe(path: Path, code: bytes, resources: bytes = b"icon") -> Path:
    """A minimal PE file: a .rsrc section, then a .text section holding ``code``."""
    pe, optional = 0x40, 0xF0
    table = pe + 24 + optional
    start = table + 80
    header = b"MZ".ljust(0x3C, b"\0") + struct.pack("<I", pe)
    coff = b"PE\0\0" + struct.pack("<HHIIIHH", 0x8664, 2, 0, 0, 0, optional, 0)

    def section(name, size, at):
        return name.ljust(8, b"\0") + struct.pack("<IIII", size, 0, size, at) + b"\0" * 16

    path.write_bytes(header + coff + b"\0" * optional
                     + section(b".rsrc", len(resources), start)
                     + section(b".text", len(code), start + len(resources))
                     + resources + code)
    return path


@pytest.fixture
def recorded(tmp_path, monkeypatch):
    monkeypatch.setattr(wb, "installed_dir", lambda: tmp_path)
    stock = wb.code_hash(_exe(tmp_path / "s.exe", b"stock"))
    compiled = wb.code_hash(_exe(tmp_path / "c.exe", b"compiled"))
    (tmp_path / wb.RECORD).write_text(json.dumps(
        {"stock": {"run.exe": stock}, "compiled": {"run.exe": compiled}}))
    return tmp_path


def test_the_hash_is_of_the_code_and_not_of_the_icon(tmp_path):
    plain = wb.code_hash(_exe(tmp_path / "a.exe", b"code"))
    assert wb.code_hash(_exe(tmp_path / "b.exe", b"code", b"another icon")) == plain
    assert wb.code_hash(_exe(tmp_path / "c.exe", b"other")) != plain


@pytest.mark.parametrize("content", [b"", b"MZ", b"\x7fELF" + b"\0" * 100])
def test_a_file_that_is_no_windows_executable_is_refused(tmp_path, content):
    (tmp_path / "x.exe").write_bytes(content)
    with pytest.raises(SystemExit, match="not a Windows executable"):
        wb.code_hash(tmp_path / "x.exe")


def test_a_variant_with_any_stock_code_counts_as_not_compiled():
    stock = {"run.exe": "a", "runw.exe": "b"}
    assert wb.still_stock({"run.exe": "c", "runw.exe": "d"}, stock) == []
    assert wb.still_stock({"run.exe": "b", "runw.exe": "d"}, stock) == ["run.exe"]


def test_check_passes_an_app_with_the_compiled_bootloader(recorded, capsys):
    wb.main(["check", str(_exe(recorded / "app.exe", b"compiled", b"our icon"))])
    assert "has the compiled bootloader" in capsys.readouterr().out


@pytest.mark.parametrize("code, message", [(b"stock", "stock bootloader"), (b"else", "neither")])
def test_check_fails_any_other_app(recorded, code, message):
    with pytest.raises(SystemExit, match=message):
        wb.main(["check", str(_exe(recorded / "app.exe", code))])


def test_check_fails_when_nothing_was_compiled(tmp_path, monkeypatch):
    monkeypatch.setattr(wb, "installed_dir", lambda: tmp_path)
    with pytest.raises(SystemExit, match="no compiled bootloader"):
        wb.main(["check", str(_exe(tmp_path / "app.exe", b"compiled"))])


def test_the_release_compiles_before_the_build_and_checks_after_it():
    workflow = yaml.safe_load(
        (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8"))
    steps = workflow["jobs"]["build"]["steps"]
    names = [step.get("name") for step in steps]
    order = [names.index(name) for name in (
        "Install Python deps", "Compile the bootloader (Windows)",
        "Build the app and its download", "The app has the compiled bootloader (Windows)")]
    assert order == sorted(order)
    for at, command in ((order[1], "build"), (order[3], "check")):
        assert steps[at]["if"] == "runner.os == 'Windows'"
        assert f"scripts/windows_bootloader.py {command}" in steps[at]["run"]
