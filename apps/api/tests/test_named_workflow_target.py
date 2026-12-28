"""A run that names a workflow changes that workflow or is refused before it starts (#829).

The app sends the workflow it shows with a run (``workflow_target.workflow``). When that file
cannot be the one changed (moved or deleted, outside the working dir and not the workflow open
in the Workflow view, or without the step the run changes), the run is refused with a message
naming the file and why, and no workflow file or stored input changes. It never falls back to
a step of the same name in another workflow of the working dir."""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

import study_workflow
from conftest import BG_MODEL_PATH
from test_study_workflow import SLIDERS, _calibrate, _setup, _steps, fake_runs  # noqa: F401


def _files(root: Path) -> dict:
    """Every file under ``root``; ``inputs/index.json`` without its ``stored`` times, which
    binding the study to the working dir refreshes for any run, refused or not."""
    def content(p):
        if p.name != "index.json" or p.parent.name != "inputs":
            return p.read_bytes()
        index = json.loads(p.read_text())
        for version in index.get("versions") or []:
            version.pop("stored", None)
        return index
    return {p: content(p) for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.fixture
def study(client, fake_runs, tmp_path):  # noqa: F811
    """A working dir whose study workflow has calibration-1, and the model it is of."""
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    return work, model_id, Path(study_workflow.workflow_path(str(work)))


def _refused(client, tmp_path, model_id, work, target) -> str:
    before = _files(tmp_path)
    r = client.post("/api/calibration/run", json={
        "model_id": model_id, "current_params": SLIDERS,
        "settings": {"config_outputs_dir": str(work), "param_id_method": "CMA-ES",
                     "num_calls_to_function": 50, "workflow_target": target}})
    assert r.status_code == 422, r.text
    after = _files(tmp_path)
    assert after == before, sorted(str(p) for p in set(after) ^ set(before)) or [str(p) for p in after if after[p] != before.get(p)]  # every workflow file and stored input
    return r.json()["detail"]


def test_an_edit_naming_a_moved_or_deleted_workflow_is_refused(client, tmp_path, study):
    work, model_id, own = study
    gone = work / "workflow" / "moved" / "calibration_workflow.json"
    detail = _refused(client, tmp_path, model_id, work,
                      {"mode": "edit", "step": "calibration-1", "workflow": str(gone)})
    assert str(gone) in detail and "not found" in detail
    assert list(_steps(work)) == ["calibration-1"]


def test_an_edit_naming_a_workflow_outside_the_working_dir_not_open_is_refused(
        client, tmp_path, study):
    """On the same model file: it fell back to the working dir's step of the same name."""
    work, model_id, own = study
    outside = tmp_path / "elsewhere" / "calibration_workflow.json"
    outside.parent.mkdir()
    shutil.copy(own, outside)
    detail = _refused(client, tmp_path, model_id, work,
                      {"mode": "edit", "step": "calibration-1", "workflow": str(outside)})
    assert str(outside) in detail and str(work) in detail and "Workflow view" in detail


def test_an_edit_naming_a_workflow_of_another_model_without_the_step_is_refused(
        client, tmp_path, study):
    work, model_id, own = study
    other = work / "workflow" / "other" / "calibration_workflow.json"
    other.parent.mkdir()
    other.write_text(json.dumps({
        "workflow_name": "other", "target": {"cellml_model_path": str(BG_MODEL_PATH)},
        "steps": [{"id": "fit"}]}))
    detail = _refused(client, tmp_path, model_id, work,
                      {"mode": "edit", "step": "calibration-1", "workflow": str(other)})
    assert str(other) in detail and "has no step 'calibration-1'" in detail


def test_a_default_run_naming_a_deleted_workflow_is_refused(client, tmp_path, study):
    work, model_id, own = study
    gone = work / "workflow" / "deleted" / "calibration_workflow.json"
    detail = _refused(client, tmp_path, model_id, work,
                      {"mode": "default", "workflow": str(gone)})
    assert str(gone) in detail and "not found" in detail


def test_a_run_naming_no_workflow_still_changes_the_last_step_of_its_kind(
        client, tmp_path, study):
    work, model_id, own = study
    assert _calibrate(client, model_id, work)["state"] == "done"
    assert list(_steps(work)) == ["calibration-1"]


def _configure(client, model_id, work_dir: str, own: Path, calls: int):
    """Configure ``calls`` into calibration-1 of ``own``, named by its real path."""
    return client.post("/api/calibration/run", json={
        "model_id": model_id, "current_params": SLIDERS,
        "settings": {"config_outputs_dir": work_dir, "param_id_method": "CMA-ES",
                     "num_calls_to_function": calls, "workflow_target": {
                         "mode": "edit", "step": "calibration-1", "workflow": str(own),
                         "configure_only": True}}})


def _calls(own: Path) -> int:
    step = json.loads(own.read_text())["steps"][0]
    return step["settings"]["optimiser_options"]["num_calls_to_function"]


@pytest.mark.skipif(not hasattr(os, "symlink"), reason="no symlinks on this OS")
def test_the_own_workflow_named_through_a_linked_working_dir_changes_its_step(
        client, tmp_path, study):
    work, model_id, own = study
    link = tmp_path / "link"
    try:
        link.symlink_to(work, target_is_directory=True)
    except OSError:
        pytest.skip("this OS user cannot make a symlink")
    r = _configure(client, model_id, str(link), own.resolve(), 77)
    assert r.status_code == 200, r.text
    assert _calls(own) == 77


def test_the_own_workflow_named_with_dot_dot_in_the_working_dir_changes_its_step(
        client, tmp_path, study):
    work, model_id, own = study
    r = _configure(client, model_id, f"{work}{os.sep}..{os.sep}{work.name}", own, 78)
    assert r.status_code == 200, r.text
    assert _calls(own) == 78


def test_an_edit_naming_another_working_dirs_workflow_names_that_working_dir(
        client, tmp_path, study):
    work, model_id, own = study
    w2 = tmp_path / "w2"
    shutil.copytree(work, w2)
    theirs = w2 / own.relative_to(work)
    detail = _refused(client, tmp_path, model_id, work,
                      {"mode": "edit", "step": "calibration-1", "workflow": str(theirs)})
    assert f"working dir {w2}'s, not this working dir {work}'s" in detail
    assert f"set the working dir to {w2}" in detail


def test_an_edit_naming_an_unreadable_workflow_says_it_cannot_be_read(
        client, tmp_path, study):
    work, model_id, own = study
    broken = work / "workflow" / "broken" / "calibration_workflow.json"
    broken.parent.mkdir()
    broken.write_text("{ not json")
    detail = _refused(client, tmp_path, model_id, work,
                      {"mode": "edit", "step": "calibration-1", "workflow": str(broken)})
    assert f"the workflow {broken} cannot be read" in detail
