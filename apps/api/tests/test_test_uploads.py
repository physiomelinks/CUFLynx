"""The suite's own housekeeping (conftest)."""

import subprocess
import sys
import tempfile
from pathlib import Path

import main
from conftest import SESSION_DIR

PRINT_DIRS = """
import conftest, main, os
main.UPLOAD_DIR.joinpath("m.cellml").write_text("x")
print(conftest.SESSION_DIR)
"""


def test_uploads_and_settings_go_to_the_runs_own_folder():
    assert main.UPLOAD_DIR.parent == SESSION_DIR
    assert Path(tempfile.gettempdir()) != SESSION_DIR  # tmp_path is not in it


def test_the_runs_folder_is_removed_when_it_ends():
    done = subprocess.run([sys.executable, "-c", PRINT_DIRS], cwd=Path(__file__).parent,
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    folder = Path(done.stdout.split()[-1])
    assert folder.name.startswith("cuflynx-test-") and not folder.exists()
