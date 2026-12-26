"""The PyInstaller runtime hook points Myokit at the bundle with paths Myokit can use.

Myokit 1.41 builds its C template paths as ``myokit.DIR_CFUNC / SOURCE_FILE``. A
string there fails every CellML simulation in the packaged app with
``TypeError: unsupported operand type(s) for /: 'str' and 'str'``, so the hook must
set Paths, which the older versions' ``os.path.join`` also takes.
"""

import os
import runpy
import subprocess
import sys
import types
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[3] / "packaging" / "rthook_myokit.py"


def test_hook_sets_myokit_dirs_that_join_with_slash_and_os_path(tmp_path, monkeypatch):
    fake = types.ModuleType("myokit")
    monkeypatch.setitem(sys.modules, "myokit", fake)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)

    runpy.run_path(str(HOOK))

    sim = tmp_path / "myokit" / "_sim"
    assert fake.DIR_CFUNC / "cvodessim.c" == sim / "cvodessim.c"  # Myokit >= 1.41
    assert os.path.join(fake.DIR_CFUNC, "cvodessim.c") == str(sim / "cvodessim.c")  # older
    assert fake.DIR_DATA / "beeler-1977.mmt" == tmp_path / "myokit" / "_bin" / "beeler-1977.mmt"
    assert fake.DIR_MYOKIT == tmp_path / "myokit"


BLOCKERS = [
    "file",  # a file at ~/.config: Myokit's makedirs fails on every system
    pytest.param("read-only", marks=pytest.mark.skipif(
        os.name == "nt", reason="chmod does not make a folder read-only on Windows")),
]


def _run_hook_with_blocked_home(tmp_path, blocker="file", extra=""):
    """Run the hook as the packaged app does, with a home Myokit cannot write to.

    Returns the home and the script's stdout lines (DIR_USER, HOME afterwards, the
    folder's mode, then ``extra``'s output), and checks the fallback ran.
    """
    home = tmp_path / "home"
    home.mkdir()
    if blocker == "file":
        (home / ".config").write_text("")
    else:
        home.chmod(0o555)
    script = (
        "import runpy, sys\n"
        f"sys._MEIPASS = {str(tmp_path / 'bundle')!r}\n"
        f"runpy.run_path({str(HOOK)!r})\n"
        "import myokit, os, stat\n"
        "print(myokit.DIR_USER)\n"
        "print(os.environ['HOME'])\n"
        "print(oct(stat.S_IMODE(os.stat(os.path.dirname(os.path.dirname(myokit.DIR_USER))).st_mode)))\n"
        + extra
    )
    env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home)}
    env.update({k: str(tmp_path) for k in ("TMPDIR", "TEMP", "TMP")})  # tempfile's dir on every system
    try:
        out = subprocess.run(
            [sys.executable, "-c", script], env=env, capture_output=True, text=True, timeout=120
        )
    finally:
        home.chmod(0o755)
    assert out.returncode == 0, out.stderr
    lines = out.stdout.splitlines()
    folder = Path(lines[0]).parents[1]
    assert folder.name.startswith("cuflynx-myokit-home-"), lines[0]  # the fallback ran
    return home, lines


@pytest.mark.integration
@pytest.mark.parametrize("blocker", BLOCKERS)
def test_hook_imports_myokit_with_a_read_only_home(tmp_path, blocker):
    """Myokit makes ~/.config/myokit on import; a home it cannot write must not stop the app (#774)."""
    pytest.importorskip("myokit")
    home, (dir_user, home_after, mode, *_) = _run_hook_with_blocked_home(tmp_path, blocker)
    folder = Path(dir_user).parents[1]
    assert os.path.samefile(folder.parent, tmp_path)
    if os.name != "nt":
        assert mode == "0o700"  # no other user can prepare or block it
    assert home_after == str(home)  # the hook gives the app its home back
    assert not folder.exists()  # removed when the process exits


@pytest.mark.integration
def test_hook_does_not_read_a_planted_shared_myokit_folder(tmp_path):
    """A myokit.ini another user left in a shared temp folder is never read."""
    pytest.importorskip("myokit")
    planted = tmp_path / "cuflynx-myokit-home" / ".config" / "myokit"
    planted.mkdir(parents=True)
    (planted / "myokit.ini").write_text("[sundials]\nlib = /planted/lib\ninc = /planted/inc\n")
    _, lines = _run_hook_with_blocked_home(tmp_path, extra="print(myokit.SUNDIALS_LIB, myokit.SUNDIALS_INC)\n")
    assert Path(lines[0]).parents[1].name != "cuflynx-myokit-home"
    assert "/planted" not in lines[3]
