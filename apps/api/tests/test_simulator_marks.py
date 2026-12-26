"""conftest marks every test that needs a simulator `integration`, so none runs in no CI tier."""
import pathlib
import subprocess
import sys

import pytest

from conftest import SIMULATOR_FIXTURES, mark_simulator_tests

API_DIR = pathlib.Path(__file__).resolve().parents[1]


class _Item:
    def __init__(self, fixturenames):
        self.fixturenames = fixturenames
        self.marks = []

    def add_marker(self, mark):
        self.marks.append(mark.name)


@pytest.mark.parametrize("fixture", sorted(SIMULATOR_FIXTURES))
def test_a_test_taking_a_simulator_fixture_is_marked_integration(fixture):
    item = _Item(["tmp_path", fixture])
    mark_simulator_tests([item])
    assert item.marks == ["integration"]


def test_a_test_taking_no_simulator_fixture_is_left_alone():
    plain, no_names = _Item(["tmp_path", "requires_ca"]), _Item(())
    mark_simulator_tests([plain, no_names])
    assert plain.marks == no_names.marks == []


def _collected(marker: str) -> str:
    return subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider",
         "-m", marker, "tests/test_myokit_import.py"],
        cwd=API_DIR, capture_output=True, text=True, check=False).stdout


def test_the_mark_is_on_before_pytest_selects_by_marker():
    # This test has no @pytest.mark.integration: only its requires_myokit_parser fixture marks it.
    name = "test_unreadable_myokit_source_is_a_clear_error"
    assert name in _collected("integration")
    assert name not in _collected("not integration")
