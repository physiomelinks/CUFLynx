"""A finished job's first read of CA's results imports Matplotlib, which can take over 30 s.
Status requests wait on the job's lock, so that import must happen before the lock is taken."""

import subprocess
import sys
import textwrap
from pathlib import Path

import ca_imports
import ca_run_history
import calibration
import numpy as np
import pytest
import sensitivity
import uq


def _calibration_results(directory):
    run = directory / "genetic_algorithm_x_obs"
    run.mkdir()
    np.save(run / "best_param_vals.npy", np.array([1.0, 2.0]))
    np.save(run / "best_cost.npy", np.array([0.1]))
    (run / "param_names.csv").write_text("m/a\nm/b\n")


def _uq_results(directory):
    np.save(directory / ca_run_history.UQ_SAMPLES_FILE, np.random.rand(50, 2))
    (directory / "uq_param_names.csv").write_text("m/a\nm/b\n")


def _sobol_results(directory):
    (directory / "all_outputs_n8_Sobol_indices.csv").write_text(
        "Parameter,S1_y,ST_y\nm/a,0.5,0.6\nm/b,0.4,0.5\n")


JOBS = {
    "calibration": (calibration.CalibrationManager, calibration.CalibrationJob,
                    _calibration_results),
    "uq": (uq.UQManager, uq.UQJob, _uq_results),
    "sensitivity": (sensitivity.SensitivityManager, sensitivity.SensitivityJob, _sobol_results),
}


def finish(kind, directory, before=lambda job: None):
    """Finish a successful job of this kind; ``before`` sees it first."""
    manager, job_class, write_results = JOBS[kind]
    job = job_class("j1", str(directory))
    write_results(directory)
    before(job)
    manager()._finalize(job, code=0)
    return job


# Run in a fresh interpreter, where CA and Matplotlib are not imported yet.
_FIRST_IMPORT = textwrap.dedent("""
    import importlib.abc, importlib.util, pathlib, sys
    if not (importlib.util.find_spec("libcuflynx") and importlib.util.find_spec("matplotlib")):
        sys.exit("SKIP")
    import test_first_result_read as t

    def watch(job):
        class Watch(importlib.abc.MetaPathFinder):
            def find_spec(self, name, path, target=None):
                if name == "matplotlib.font_manager":
                    print("FONTS locked" if job.lock.locked() else "FONTS free")
        assert "matplotlib.font_manager" not in sys.modules
        sys.meta_path.insert(0, Watch())

    print("STATE", t.finish(sys.argv[1], pathlib.Path(sys.argv[2]), watch).state)
""")


@pytest.mark.parametrize("kind, fonts", [
    ("calibration", ["FONTS free"]),
    ("uq", ["FONTS free"]),
    ("sensitivity", []),  # reads its indices without Matplotlib, so it has nothing to preload
])
def test_matplotlib_is_first_imported_with_the_job_unlocked(kind, fonts, tmp_path):
    here = Path(__file__).resolve().parent
    path = f"import sys; sys.path[:0] = [{str(here)!r}, {str(here.parent)!r}]\n"
    done = subprocess.run([sys.executable, "-c", path + _FIRST_IMPORT, kind, str(tmp_path)],
                          capture_output=True, text=True, timeout=300)
    if done.stderr.strip() == "SKIP":
        pytest.skip("needs libcuflynx and Matplotlib")
    said = [line for line in done.stdout.splitlines() if line.startswith(("FONTS", "STATE"))]
    assert said == [*fonts, "STATE done"], done.stderr


@pytest.mark.parametrize("kind", JOBS)
def test_a_successful_job_ends_when_ca_breaks_on_import(kind, tmp_path, monkeypatch):
    def broken(*args):
        raise RuntimeError("broken Matplotlib config")

    monkeypatch.setattr(ca_imports, "ca_import", broken)
    monkeypatch.setattr(ca_imports, "ca_from", broken)

    assert finish(kind, tmp_path).state == "done"


def test_a_stopped_uq_does_not_wait_for_the_imports(tmp_path, monkeypatch):
    """Its partial posterior doesn't need them, and the panel looks for it for only 3 s
    after a stop (useUQ.js, collectCancelledResults)."""
    job = uq.UQJob("j1", str(tmp_path))
    job.state = "cancelled"
    calls = []
    monkeypatch.setattr(ca_run_history, "preload", lambda: calls.append("preload"))
    monkeypatch.setattr(uq.UQManager, "_salvage_partial",
                        lambda self, job: calls.append("salvage"))

    uq.UQManager()._finalize(job, code=-15)

    assert calls == ["salvage"]
