"""When each finished workflow step's run was asked for (``run_requests``)."""

from __future__ import annotations

import json
import os

import pytest
import run_requests
import workflow_manager
from workflow_runner import EVENT_MARKER


def _result(run_dir, step, started):
    (run_dir / step).mkdir(parents=True, exist_ok=True)
    (run_dir / step / "step_result.json").write_text(json.dumps(
        {"step": step, "status": "done", "started": started}))


def _event(kind, step):
    return EVENT_MARKER + json.dumps({"event": kind, "step": step})


def test_only_steps_that_finish_are_recorded_and_the_others_kept(tmp_path):
    """A panel's run, replayed when it ends, records the time it was asked for against each
    step that finished; a failed or skipped step keeps its earlier entry."""
    run_requests.record(str(tmp_path), "b", "2026-12-27T09:00:00", "2026-12-27T09:00:05")
    for step in ("a", "b", "c"):
        _result(tmp_path, step, "2026-12-27T09:00:05" if step == "b" else "2026-12-27T10:00:05")
    asked_at = 1_798_000_000.5
    workflow_manager.record_study_step(
        {"step": "a", "run_dir": str(tmp_path)},
        [_event("step_started", "a"), _event("step_finished", "a"),
         _event("step_skipped", "b"), _event("step_started", "c"), _event("step_failed", "c")],
        0, asked_at)
    found = json.loads((tmp_path / run_requests.FILE).read_text())
    assert found == {
        "a": {"asked": run_requests.at(asked_at), "started": "2026-12-27T10:00:05"},
        "b": {"asked": "2026-12-27T09:00:00", "started": "2026-12-27T09:00:05"}}
    assert not list(tmp_path.glob("*.part"))


def test_a_workflow_run_records_the_time_it_was_asked_for(tmp_path):
    job = workflow_manager.WorkflowJob("j", str(tmp_path))
    job.asked = "2026-12-27T10:00:00.5"
    _result(tmp_path, "s", "2026-12-27T10:00:04")
    workflow_manager.WorkflowManager._apply_event(job, {"event": "step_finished", "step": "s"})
    assert run_requests.asked(str(tmp_path), {"step": "s", "status": "done",
                                              "started": "2026-12-27T10:00:04"}) == job.asked


@pytest.mark.parametrize("result, expected", [
    ({"step": "s", "status": "done", "started": "T2"}, "T1"),
    ({"step": "s", "status": "done", "started": "T3"}, "T3"),
    ({"step": "other", "status": "done", "started": "T2"}, "T2"),
    ({"step": "s", "status": "failed", "started": "T2"}, None),
    (None, None),
])
def test_the_record_counts_only_for_the_result_it_was_written_with(tmp_path, result, expected):
    run_requests.record(str(tmp_path), "s", "T1", "T2")
    assert run_requests.asked(str(tmp_path), result) == expected


def test_an_unwritable_record_never_fails_the_run(tmp_path):
    missing = tmp_path / "gone"
    run_requests.record(str(missing), "s", "T1", "T2")
    assert not os.path.exists(missing)
    assert run_requests.asked(str(missing), {"step": "s", "status": "done", "started": "T2"}) == "T2"
