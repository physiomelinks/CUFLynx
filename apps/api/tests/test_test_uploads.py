"""The suite's own housekeeping (conftest)."""

import subprocess
import sys
import tempfile
from pathlib import Path

import main
import pytest
from conftest import SESSION_DIR

PRINT_DIRS = """
import conftest, main, os
main.UPLOAD_DIR.joinpath("m.cellml").write_text("x")
print(conftest.SESSION_DIR)
"""


def test_temp_files_go_to_the_runs_own_folder_and_tmp_path_does_not(tmp_path):
    assert main.UPLOAD_DIR.parent == SESSION_DIR
    assert Path(tempfile.gettempdir()) == SESSION_DIR
    child = subprocess.run([sys.executable, "-c", "import tempfile; print(tempfile.gettempdir())"],
                           capture_output=True, text=True, timeout=60)
    assert Path(child.stdout.strip()) == SESSION_DIR
    assert SESSION_DIR not in tmp_path.parents


def test_the_runs_folder_is_removed_when_it_ends():
    done = subprocess.run([sys.executable, "-c", PRINT_DIRS], cwd=Path(__file__).parent,
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    folder = Path(done.stdout.split()[-1])
    assert folder.name.startswith("cuflynx-test-") and not folder.exists()


@pytest.mark.skipif(sys.platform == "win32", reason="sends SIGTERM")
def test_the_runs_folder_is_removed_when_it_is_stopped_by_sigterm():
    run = subprocess.Popen(
        [sys.executable, "-c", PRINT_DIRS + "import sys, time; sys.stdout.flush(); time.sleep(60)"],
        cwd=Path(__file__).parent, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    try:
        folder = Path(run.stdout.readline().strip())
        assert folder.is_dir()
        run.terminate()
        run.wait(timeout=30)
    finally:
        run.kill()
        run.communicate()
    assert folder.name.startswith("cuflynx-test-") and not folder.exists()
