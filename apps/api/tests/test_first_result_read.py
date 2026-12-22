"""A finished job's first read of CA's results imports Matplotlib, which can take over 30 s.
Status requests wait on the job's lock, so that import must happen before the lock is taken."""

import ca_run_history
import calibration
import pytest
import sensitivity
import uq


@pytest.mark.parametrize("manager, job_class", [
    (calibration.CalibrationManager, calibration.CalibrationJob),
    (sensitivity.SensitivityManager, sensitivity.SensitivityJob),
    (uq.UQManager, uq.UQJob),
])
def test_the_result_reader_is_imported_before_the_job_is_locked(
        manager, job_class, tmp_path, monkeypatch):
    job = job_class("j1", str(tmp_path))
    locked_at_import = []
    monkeypatch.setattr(ca_run_history, "_ca_run_history",
                        lambda: locked_at_import.append(job.lock.locked()))

    manager()._finalize(job, code=1)

    assert locked_at_import[:1] == [False]
    assert job.state == "error"


def test_a_stopped_uq_does_not_wait_for_the_result_reader(tmp_path, monkeypatch):
    """Its partial posterior doesn't need the reader, and the panel looks for it for only
    3 s after a stop (useUQ.js, collectCancelledResults)."""
    job = uq.UQJob("j1", str(tmp_path))
    job.state = "cancelled"
    calls = []
    monkeypatch.setattr(ca_run_history, "preload", lambda: calls.append("preload"))
    monkeypatch.setattr(uq.UQManager, "_salvage_partial",
                        lambda self, job: calls.append("salvage"))

    uq.UQManager()._finalize(job, code=-15)

    assert calls == ["salvage"]


@pytest.mark.parametrize("manager, job_class", [
    (calibration.CalibrationManager, calibration.CalibrationJob),
    (sensitivity.SensitivityManager, sensitivity.SensitivityJob),
    (uq.UQManager, uq.UQJob),
])
def test_a_reader_that_breaks_on_import_does_not_leave_the_job_running(
        manager, job_class, tmp_path, monkeypatch):
    job = job_class("j1", str(tmp_path))

    def broken():
        raise RuntimeError("broken Matplotlib config")

    monkeypatch.setattr(ca_run_history, "_ca_run_history", broken)

    manager()._finalize(job, code=1)

    assert job.state == "error"
