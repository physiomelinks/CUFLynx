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
