"""Editing a workflow on its chart (``workflow_layout``, ``/api/workflow/{draft,link,position}``):
new steps put on the chart before they run, arrows drawn between steps (written into the
workflow file and checked by CA) or to a new step (kept until it is a step), and where each
box sits.

The last test is the one Finbar asked for: set up a study, then calibrate three parameters
of the model in three calibration steps, one parameter each, the later steps fixing what the
earlier ones found.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import sys
import time

import pytest
from fastapi.testclient import TestClient

import main
import study_workflow
import workflow_layout
from test_study_workflow import (  # noqa: F401  (fake_runs is a fixture)
    NEW_STEP,
    _calibrate,
    _run,
    _setup,
    _steps,
    _workflow,
    _workflow_dir,
    fake_runs,
)


def _study_runs(work) -> Path:
    """The working dir's study workflow run directory, where CA writes its steps."""
    return Path(study_workflow.run_dir(study_workflow.workflow_path(str(work)), "study", str(work)))


MODULE = "Lotka_Volterra_module"
#: The LV fixture's bounds (resources/Lotka_Volterra_params_for_id.csv).
BOUNDS = {"alpha": (0.1, 7.0), "beta": (0.01, 2.0), "delta": (0.01, 2.0), "gamma": (0.1, 10.0)}


def _params_for(client, model_id, *names):
    """Calibrate only ``names`` from now on: the study's params_for_id, one entry each."""
    doc = {"version": 1, "params": [
        {"targets": [f"{MODULE}/{n}"], "min": BOUNDS[n][0], "max": BOUNDS[n][1]} for n in names]}
    r = client.post(f"/api/params_for_id/upload?model_id={model_id}", files={
        "file": (f"{'_'.join(names)}_params_for_id.json", json.dumps(doc), "application/json")})
    assert r.status_code == 200, r.text


def _calibrated(step: dict, work) -> list[str]:
    path = _workflow_dir(work) / step["params_for_id"]
    return [t for p in json.loads(path.read_text())["params"] for t in p["targets"]]


def _draft(client) -> str:
    r = client.post("/api/workflow/draft", json={})
    assert r.status_code == 200, r.text
    return r.json()["draft"]


def _link(client, source, target, key, **extra):
    return client.post("/api/workflow/link", json={"source": source, "target": target,
                                                   "key": key, **extra})


def test_an_arrow_between_steps_is_written_into_the_workflow_and_checked_by_ca(
        client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    _run(client, "uq", {"model_id": model_id, "settings": {
        "config_outputs_dir": str(work), "method": "mcmc", "num_steps": 20, "num_walkers": 8}})
    assert _calibrate(client, model_id, work, workflow_target=NEW_STEP)["state"] == "done"

    r = _link(client, "calibration-1", "calibration-2", "fixed_from")
    assert r.status_code == 200, r.text
    assert _steps(work)["calibration-2"]["fixed_from"] == ["calibration-1"]
    # what each kind of arrow can be is CA's
    kinds = r.json()["link_kinds"]
    assert "calibration" in kinds["fixed_from"]["sources"]
    assert "calibration" in kinds["start_from"]["users"]

    # a calibration gives a prior only when it stores its distribution, which needs MCMC
    # settings: CA says so, and nothing is guessed for it
    r = _link(client, "calibration-1", "calibration-2", "priors_from", old_key="fixed_from")
    assert r.status_code == 422
    assert "store_distribution" in r.json()["detail"]
    assert _steps(work)["calibration-2"]["fixed_from"] == ["calibration-1"]
    # a uq step's posterior is a prior, with its options; the calibration it goes to uses it
    # only when it optimises the log posterior, which the arrow asks for explicitly
    prior = {"kind": "normal", "inflate": 2.0, "parameters": [f"{MODULE}/alpha"]}
    r = _link(client, "mcmc-1", "calibration-2", "priors_from", options=prior)
    assert r.status_code == 422
    assert "ignore the priors" in r.json()["detail"]
    r = _link(client, "mcmc-1", "calibration-2", "priors_from",
              options={**prior, "objective": "likelihood"})
    assert r.status_code == 200, r.text
    step = _steps(work)["calibration-2"]
    assert step["priors_from"] == [{"step": "mcmc-1", **prior}]
    assert step["settings"]["optimiser_options"]["objective_function"] == "likelihood"

    # CA refuses what it does not take, with its reason, and the file is unchanged
    r = _link(client, "calibration-2", "calibration-1", "fixed_from")
    assert r.status_code == 422
    assert "fixed_from" not in _steps(work)["calibration-1"]
    r = _link(client, "calibration-1", "calibration-2", "sensitivity_from")
    assert r.status_code == 422

    r = client.post("/api/workflow/link/delete", json={
        "source": "mcmc-1", "target": "calibration-2", "key": "priors_from"})
    assert r.status_code == 200, r.text
    assert "priors_from" not in _steps(work)["calibration-2"]


def test_a_fixed_arrow_names_its_parameters_only_where_ca_takes_them(
        client, fake_runs, tmp_path, monkeypatch):
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    assert _calibrate(client, model_id, work, workflow_target=NEW_STEP)["state"] == "done"
    monkeypatch.setattr(workflow_layout, "fixed_parameters_supported", lambda: False)
    r = _link(client, "calibration-1", "calibration-2", "fixed_from",
              options={"parameters": [f"{MODULE}/alpha"]})
    assert r.status_code == 422
    assert "fixes every value" in r.json()["detail"]
    assert client.get("/api/workflow").json()["fixed_parameters"] is False


def test_a_fixed_arrow_fixes_only_the_parameters_it_names_where_ca_takes_them(
        client, fake_runs, tmp_path):
    """CA #684: a fixed_from entry {"step", "parameters"} fixes only those values (model
    names in the source step, as a prior's parameters)."""
    if not workflow_layout.fixed_parameters_supported():
        pytest.skip("this circulatory_autogen fixes every value of a fixed_from step (CA #684)")
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    assert _calibrate(client, model_id, work, workflow_target=NEW_STEP)["state"] == "done"
    assert client.get("/api/workflow").json()["fixed_parameters"] is True
    r = _link(client, "calibration-1", "calibration-2", "fixed_from",
              options={"parameters": ["alpha_Lotka_Volterra_module"]})
    assert r.status_code == 200, r.text
    assert _steps(work)["calibration-2"]["fixed_from"] == [
        {"step": "calibration-1", "parameters": ["alpha_Lotka_Volterra_module"]}]
    # every value again: the bare id
    r = _link(client, "calibration-1", "calibration-2", "fixed_from")
    assert _steps(work)["calibration-2"]["fixed_from"] == ["calibration-1"]


def test_a_new_step_is_placed_and_wired_before_it_runs_and_its_run_makes_it_a_step(
        client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"

    draft = _draft(client)
    assert draft == "new-1"
    assert client.post("/api/workflow/position",
                       json={"node": draft, "col": 3, "row": 0.5}).status_code == 200
    assert _link(client, "calibration-1", draft, "fixed_from").status_code == 200
    described = client.get("/api/workflow").json()
    assert described["layout"]["drafts"] == [{"id": "new-1"}]
    assert described["layout"]["links"] == [
        {"source": "calibration-1", "target": "new-1", "key": "fixed_from"}]
    # nothing in the workflow file yet: a draft has no kind until it runs
    assert list(_steps(work)) == ["calibration-1"]

    status = _calibrate(client, model_id, work,
                        workflow_target={"mode": "new_step", "draft": draft})
    assert status["state"] == "done", status["lines"]
    assert _steps(work)["calibration-2"]["fixed_from"] == ["calibration-1"]
    layout = client.get("/api/workflow").json()["layout"]
    assert layout["drafts"] == [] and layout["links"] == []
    assert layout["positions"]["calibration-2"] == {"col": 3, "row": 0.5}


def test_a_refused_arrow_to_a_new_step_stops_its_run_and_stays_to_be_changed(
        client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    draft = _draft(client)
    # a calibration takes no sensitivity_from (a reduction does): CA says so at the run
    assert _link(client, "calibration-1", draft, "sensitivity_from").status_code == 200
    r = client.post("/api/calibration/run", json={
        "model_id": model_id, "settings": {
            "config_outputs_dir": str(work), "param_id_method": "CMA-ES",
            "num_calls_to_function": 50, "workflow_target": {"mode": "new_step", "draft": draft}}})
    assert r.status_code == 422
    assert "arrow drawn to it was refused" in r.json()["detail"]
    links = client.get("/api/workflow").json()["layout"]["links"]
    assert links == [{"source": "calibration-1", "target": "calibration-2",
                      "key": "sensitivity_from"}]


def test_renaming_or_deleting_a_step_carries_its_place_and_arrows(client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    draft = _draft(client)
    client.post("/api/workflow/position", json={"node": "calibration-1", "col": 2, "row": 0})
    _link(client, "calibration-1", draft, "fixed_from")
    r = client.post("/api/workflow/step/rename", json={"step": "calibration-1", "to": "fit_a"})
    assert r.status_code == 200, r.text
    layout = r.json()["layout"]
    assert layout["positions"]["fit_a"] == {"col": 2, "row": 0.0}
    assert layout["links"][0]["source"] == "fit_a"
    r = client.post("/api/workflow/draft/delete", json={"draft": draft})
    assert r.json()["layout"]["drafts"] == [] and r.json()["layout"]["links"] == []


def test_the_workflows_description_is_set_changed_and_cleared(
        client, fake_runs, tmp_path, monkeypatch):
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    steps = _steps(work)

    r = client.post("/api/workflow/description", json={"description": "  First fit.  "})
    assert r.status_code == 200, r.text
    assert _workflow(work)["description"] == "First fit."
    assert r.json()["workflow"]["description"] == "First fit."

    r = client.post("/api/workflow/description", json={"description": "Fit a, then b."})
    assert r.status_code == 200, r.text
    assert _workflow(work)["description"] == "Fit a, then b."

    # empty removes the key; the steps are untouched throughout
    r = client.post("/api/workflow/description", json={"description": "  "})
    assert r.status_code == 200, r.text
    assert "description" not in _workflow(work)
    assert "description" not in r.json()["workflow"]
    assert _steps(work) == steps

    # not while a step runs
    import main  # noqa: PLC0415

    monkeypatch.setattr(main, "_study_running_step", lambda: "calibration-1")
    r = client.post("/api/workflow/description", json={"description": "late"})
    assert r.status_code == 409
    assert "description" not in _workflow(work)


def test_a_calibration_steps_settings_are_changed_without_running_it(
        client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    before = _steps(work)["calibration-1"]
    runs = len(fake_runs())

    r = client.post("/api/workflow/step/settings", json={"step_id": "calibration-1", "settings": {
        "param_id_method": "genetic_algorithm", "num_calls_to_function": 80, "num_elite": 3,
        "DEBUG": True, "start_from": "best_fit", "num_cores": 4}})
    assert r.status_code == 200, r.text
    settings = _steps(work)["calibration-1"]["settings"]
    assert settings["param_id_method"] == "genetic_algorithm"
    assert settings["optimiser_options"]["num_calls_to_function"] == 80
    assert settings["optimiser_options"]["num_elite"] == 3
    # CA reads the debug options under DEBUG, as a panel run writes them
    assert settings["DEBUG"] is True
    assert settings["debug_optimiser_options"] == settings["optimiser_options"]
    # the run's own settings are not the step's, and what the form does not send stays
    assert "start_from" not in settings["optimiser_options"]
    assert "num_cores" not in settings["optimiser_options"]
    for key in ("model_type", "solver", "solver_info", "dt"):
        assert settings.get(key) == before["settings"].get(key)
    # nothing ran, and the described workflow comes back (CA marks the step stale by its
    # settings' hash, which the fake runner's results do not record)
    assert len(fake_runs()) == runs
    assert "calibration-1" in r.json()["status"]["steps"]

    # DEBUG off takes its options away again
    r = client.post("/api/workflow/step/settings", json={"step_id": "calibration-1", "settings": {
        "param_id_method": "genetic_algorithm", "num_calls_to_function": 80, "DEBUG": False}})
    assert r.status_code == 200, r.text
    settings = _steps(work)["calibration-1"]["settings"]
    assert "DEBUG" not in settings and "debug_optimiser_options" not in settings


def test_a_step_settings_change_names_an_unknown_step_or_cas_refusal(
        client, fake_runs, tmp_path, monkeypatch):
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    before = _steps(work)

    r = client.post("/api/workflow/step/settings",
                    json={"step_id": "no-such-step", "settings": {"param_id_method": "CMA-ES"}})
    assert r.status_code == 404
    assert "no-such-step" in r.json()["detail"]

    def refuse(raw, path):
        raise study_workflow.StudyWorkflowError("CA's reason for refusing it")

    monkeypatch.setattr(study_workflow, "_checked", refuse)
    r = client.post("/api/workflow/step/settings",
                    json={"step_id": "calibration-1", "settings": {"param_id_method": "CMA-ES"}})
    assert r.status_code == 422
    assert r.json()["detail"] == "CA's reason for refusing it"
    assert _steps(work) == before


def test_a_box_after_the_target_is_a_sweep_made_from_its_form(client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    r = client.post("/api/workflow/draft", json={"col": 2, "row": 0, "on_target": True})
    assert r.status_code == 200, r.text
    draft = r.json()["draft"]
    assert r.json()["layout"]["drafts"] == [{"id": draft, "on_target": True}]

    # a panel's run cannot make it: only a sweep runs on the merged target
    r = client.post("/api/calibration/run", json={"model_id": model_id, "settings": {
        "config_outputs_dir": str(work), "param_id_method": "CMA-ES",
        "num_calls_to_function": 50, "workflow_target": {"mode": "new_step", "draft": draft}}})
    assert r.status_code == 422
    assert "fill in its form" in r.json()["detail"]

    r = client.post("/api/workflow/sweep", json={
        "draft": draft, "model_id": model_id, "outputs": [f"{MODULE}/x"],
        "parameters": {f"{MODULE}/alpha": {"values": [1.0, 2.0]}}, "design": "one_at_a_time"})
    assert r.status_code == 200, r.text
    step = _steps(work)[draft]
    assert step["kind"] == "sweep" and step["on_target"] is True
    assert step["sweep"] == {"parameters": {f"{MODULE}/alpha": {"values": [1.0, 2.0]}},
                             "outputs": [f"{MODULE}/x"], "design": "one_at_a_time"}
    # CA needs a step to record at: the one the app's solver uses
    assert step["settings"]["dt"] > 0
    # the study's obs_data, written relative to the workflow file
    assert (_workflow_dir(work) / step["obs_data"]).is_file()
    assert r.json()["layout"]["drafts"] == []
    assert r.json()["layout"]["positions"][draft] == {"col": 2, "row": 0.0}


def test_a_simulation_varies_what_its_obs_data_protocol_does_and_records_its_items(
        client, fake_runs, tmp_path):
    """A Simulation box takes the study's obs_data: what varies is that protocol's
    params_to_change, so it sweeps no parameters and is CA's simulate step (one run); it
    records the variables the obs_data's items name."""
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    draft = client.post("/api/workflow/draft", json={"on_target": True}).json()["draft"]
    r = client.post("/api/workflow/sweep", json={"draft": draft, "model_id": model_id})
    assert r.status_code == 200, r.text
    step = _steps(work)[draft]
    assert step["kind"] == "simulate" and step["on_target"] is True and "sweep" not in step
    # kept beside the workflow, which depends on it (not in the session's uploads)
    assert step["obs_data"] == f"data/{draft}_obs_data.json"
    obs = json.loads((_workflow_dir(work) / step["obs_data"]).read_text())
    named = [v for i in obs["data_items"] for v in i["operands"]]
    assert named and step["simulate"]["outputs"] == list(dict.fromkeys(named))


def test_simulate_and_sweep_action_boxes_go_after_the_target_and_are_made_by_their_forms(
        client, fake_runs, tmp_path):
    """The step prep box's Simulate and Sweep actions: boxes after the target, a simulate step
    of the merged target from the study's obs_data, and a sweep step, which needs a parameter
    swept."""
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    sim = client.post("/api/workflow/draft",
                      json={"on_target": True, "action": "simulate"}).json()["draft"]
    sweep = client.post("/api/workflow/draft",
                        json={"on_target": True, "action": "sweep"}).json()["draft"]
    r = client.post("/api/workflow/sweep", json={"draft": sim, "model_id": model_id})
    assert r.status_code == 200, r.text
    assert _steps(work)[sim]["kind"] == "simulate"

    r = client.post("/api/workflow/sweep", json={"draft": sweep, "model_id": model_id})
    assert r.status_code == 422 and "at least one parameter" in r.json()["detail"]
    assert sweep not in _steps(work)
    r = client.post("/api/workflow/sweep", json={
        "draft": sweep, "model_id": model_id, "design": "grid",
        "parameters": {f"{MODULE}/alpha": {"min": 0.5, "max": 2.0, "points": 3,
                                            "scale": "log"}}})
    assert r.status_code == 200, r.text
    step = _steps(work)[sweep]
    assert step["kind"] == "sweep" and step["on_target"] is True
    assert step["sweep"]["parameters"] == {
        f"{MODULE}/alpha": {"min": 0.5, "max": 2.0, "points": 3, "scale": "log"}}
    assert step["sweep"]["design"] == "grid"
    assert r.json()["layout"]["drafts"] == []


def test_a_drop_in_a_gap_moves_the_boxes_right_of_it_in_one_go(client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    draft = _draft(client)
    r = client.post("/api/workflow/positions", json={"positions": {
        draft: {"col": 0, "row": 0}, "calibration-1": {"col": 1, "row": 0}}})
    assert r.status_code == 200, r.text
    assert r.json()["layout"]["positions"] == {draft: {"col": 0, "row": 0.0},
                                               "calibration-1": {"col": 1, "row": 0.0}}
    r = client.post("/api/workflow/positions", json={"positions": {"nope": {"col": 0, "row": 0}}})
    assert r.status_code == 422


def _external_copy(work):
    """The study workflow copied to a folder that is not a study workflow's
    (``<W>/project/enterocyte/``, as a workflow opened from elsewhere is), its relative input
    paths still resolving."""
    src = _workflow_dir(work) / "calibration_workflow.json"
    dst = work / "project" / "enterocyte" / "calibration_workflow.json"
    dst.parent.mkdir(parents=True)
    dst.write_text(src.read_text())
    return dst


def test_a_model_box_on_a_workflow_from_elsewhere_is_made_there_by_a_panel_run(
        client, fake_runs, tmp_path):
    """A workflow opened from elsewhere (enterocyte's, of library models) is not a study
    workflow: a run that makes one of its model boxes writes the step into its own file, on
    the box's model, and runs it in its own run directory."""
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    ext = _external_copy(work)
    run_dir = tmp_path / "ext_run"
    r = client.post("/api/workflow/load", json={"path": str(ext), "run_dir": "",
                                                "config_outputs_dir": str(run_dir)})
    assert r.status_code == 200, r.text
    model = json.loads(ext.read_text())["steps"][-1]["model"]
    r = client.post("/api/workflow/draft", json={"col": 1, "row": 0, "model": model})
    assert r.status_code == 200, r.text
    draft = r.json()["draft"]
    assert r.json()["layout"]["drafts"] == [{"id": draft, "model": model}]

    status = _calibrate(client, model_id, work, workflow_target={
        "mode": "new_step", "draft": draft, "workflow": str(ext)})
    assert status["state"] == "done", status["lines"]
    steps = {s["id"]: s for s in json.loads(ext.read_text())["steps"]}
    assert list(steps) == ["calibration-1", "calibration-2"]
    assert steps["calibration-2"]["model"] == model
    config = fake_runs()[-1]
    assert config["workflow"] == str(ext)
    assert config["write_calibrated"] is False
    # the study workflow in the working dir is untouched
    assert list(_steps(work)) == ["calibration-1"]


def test_a_step_of_a_workflow_from_elsewhere_is_changed_in_its_own_file(
        client, fake_runs, tmp_path):
    """Run only a step of a workflow opened from elsewhere (#728): the panel's settings go
    into that workflow's file, its run directory and module libraries stay, and the working
    dir gains no workflow."""
    from main import workflow

    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    ext = _external_copy(work)
    run_dir, empty, library = tmp_path / "ext_run", tmp_path / "empty", tmp_path / "library"
    library.mkdir()
    r = client.post("/api/workflow/load", json={"path": str(ext), "run_dir": "",
                                                "config_outputs_dir": str(run_dir)})
    assert r.status_code == 200, r.text
    workflow.module_library_dirs = [str(library)]
    opened_run_dir = workflow.output_dir
    before = json.loads(ext.read_text())["steps"][-1]
    target = {"mode": "edit", "step": "calibration-1", "workflow": str(ext)}

    r = client.post("/api/calibration/run", json={"model_id": model_id, "settings": {
        "config_outputs_dir": str(empty), "num_calls_to_function": 77,
        "workflow_target": {**target, "configure_only": True}}})
    assert r.status_code == 200, r.text
    assert r.json() == {"configured": ["calibration-1"]}
    (step,) = json.loads(ext.read_text())["steps"]
    assert step["settings"]["optimiser_options"]["num_calls_to_function"] == 77
    assert step.get("model") == before.get("model")
    assert (workflow.path, workflow.output_dir, workflow.module_library_dirs) == (
        str(ext), opened_run_dir, [str(library)])
    assert not list(empty.glob("workflow/*"))

    status = _calibrate(client, model_id, empty, workflow_target=target)
    assert status["state"] == "done", status["lines"]
    config = fake_runs()[-1]
    assert config["workflow"] == str(ext) and config["run_steps"] == ["calibration-1"]
    assert config["workflow_output_dir"] == opened_run_dir
    assert config["module_library_dirs"] == [str(library)]
    assert not list(empty.glob("workflow/*"))
    assert list(_steps(work)) == ["calibration-1"]


def test_changing_a_step_no_workflow_has_leaves_no_new_workflow(client, fake_runs, tmp_path):
    """A refused change of a step makes no workflow folder (#728)."""
    empty = tmp_path / "empty"
    r = client.post("/api/calibration/run", json={"model_id": _setup(client), "settings": {
        "config_outputs_dir": str(empty),
        "workflow_target": {"mode": "edit", "step": "gone", "workflow": str(tmp_path / "x.json")}}})
    assert r.status_code == 422
    assert "gone" in r.json()["detail"]
    assert not list(empty.glob("workflow/*"))


def _snapshot(folder: Path) -> dict:
    """``{relative path: bytes}`` of every file under ``folder``."""
    return {f.relative_to(folder).as_posix(): f.read_bytes() for f in folder.rglob("*") if f.is_file()}


def _edit(client, model_id, work, ext, **target):
    return client.post("/api/calibration/run", json={"model_id": model_id, "settings": {
        "config_outputs_dir": str(work), "num_calls_to_function": 33, "workflow_target": {
            "mode": "edit", "step": "calibration-1", "workflow": str(ext), **target}}})


def test_changing_a_step_the_open_outside_workflow_lost_changes_no_workflow(
        client, fake_runs, tmp_path):
    """Run only a step the open outside workflow's file no longer has, which the working
    dir's workflow has: refused, and neither workflow's file or results change (#728)."""
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    ext, run_dir = _external_copy(work), tmp_path / "ext_run"
    r = client.post("/api/workflow/load", json={"path": str(ext), "run_dir": "",
                                                "config_outputs_dir": str(run_dir)})
    assert r.status_code == 200, r.text
    status = _calibrate(client, model_id, work, workflow_target={
        "mode": "edit", "step": "calibration-1", "workflow": str(ext)})
    assert status["state"] == "done", status["lines"]
    data = json.loads(ext.read_text())
    data["steps"] = []
    ext.write_text(json.dumps(data))
    before = _snapshot(tmp_path)
    assert any(k.startswith("ext_run/") for k in before)

    r = _edit(client, model_id, work, ext)
    assert r.status_code == 422, r.text
    assert "calibration-1" in r.json()["detail"] and str(ext) in r.json()["detail"]
    # the input store's index only notes when the run's inputs were last given
    changed = {k for k, v in _snapshot(tmp_path).items() ^ before.items()} - {"w/inputs/index.json"}
    assert changed == set()


@pytest.mark.skipif(sys.platform.startswith("win") or os.geteuid() == 0,
                    reason="root, or Windows, writes into a chmod 0o555 folder")
def test_a_workflow_in_a_read_only_folder_refuses_run_only_and_configure(
        client, fake_runs, tmp_path):
    """Run only or Configure of a step whose workflow's folder is read-only: a 422 naming
    the workflow file, and the file is unchanged, for an outside workflow and the working
    dir's own (#728)."""
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    ext = _external_copy(work)
    own = _workflow_dir(work) / "calibration_workflow.json"
    for path, run_dir in ((ext, tmp_path / "ext_run"), (own, "")):
        r = client.post("/api/workflow/load", json={"path": str(path), "run_dir": "",
                                                    "config_outputs_dir": str(run_dir or work)})
        assert r.status_code == 200, r.text
        for configure in (True, False):
            before = path.read_bytes()
            path.parent.chmod(0o555)
            try:
                r = _edit(client, model_id, work, path, configure_only=configure)
            finally:
                path.parent.chmod(0o755)
            assert r.status_code == 422, r.text
            assert str(path) in r.json()["detail"] and "nothing ran" in r.json()["detail"]
            assert path.read_bytes() == before


def test_an_outside_workflow_of_the_same_name_leaves_the_working_dirs_runs_alone(
        client, fake_runs, tmp_path):
    """A workflow from outside the working dir named as the working dir's own workflow runs
    into a folder of its own: the working dir's run folder and workflow file stay as they
    were (#812)."""
    import shutil  # noqa: PLC0415

    from main import workflow  # noqa: PLC0415

    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    own_file = Path(study_workflow.workflow_path(str(work)))
    own_runs = _study_runs(work)
    before = _snapshot(own_runs), own_file.read_bytes()
    other = tmp_path / "other"
    shutil.copytree(work / "inputs", other / "inputs")
    ext = other / "project" / "study" / own_file.name
    ext.parent.mkdir(parents=True)
    ext.write_bytes(own_file.read_bytes())
    assert json.loads(ext.read_text())["workflow_name"] == "study"
    r = client.post("/api/workflow/load", json={"path": str(ext), "run_dir": "",
                                                "config_outputs_dir": str(work)})
    assert r.status_code == 200, r.text
    assert not Path(workflow.output_dir).is_relative_to(own_runs.parent)
    model = json.loads(ext.read_text())["steps"][-1]["model"]
    draft = client.post("/api/workflow/draft", json={"col": 1, "row": 0, "model": model})
    status = _calibrate(client, model_id, work, workflow_target={
        "mode": "new_step", "draft": draft.json()["draft"], "workflow": str(ext)})
    assert status["state"] == "done", status["lines"]
    assert fake_runs()[-1]["workflow"] == str(ext)
    assert (Path(workflow.output_dir) / "calibration-2" / "step_result.json").is_file()
    after = _snapshot(own_runs)
    assert {k for k in after.keys() | before[0].keys() if after.get(k) != before[0].get(k)} == set()
    assert own_file.read_bytes() == before[1]


def test_run_only_in_an_outside_workflow_of_the_same_name_keeps_to_its_own_folder(
        client, fake_runs, tmp_path):
    """Run only a step of an outside workflow named as the working dir's own: the step's
    results go to the outside workflow's own folder and its settings to its own file; the
    working dir's workflow file and runs stay as they were (#728, #812)."""
    import shutil  # noqa: PLC0415

    from main import workflow  # noqa: PLC0415

    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    own_file, own_runs = Path(study_workflow.workflow_path(str(work))), _study_runs(work)
    before = _snapshot(own_runs), own_file.read_bytes()
    other = tmp_path / "other"
    shutil.copytree(work / "inputs", other / "inputs")
    ext = other / "project" / "study" / own_file.name
    ext.parent.mkdir(parents=True)
    ext.write_bytes(own_file.read_bytes())
    r = client.post("/api/workflow/load", json={"path": str(ext), "run_dir": "",
                                                "config_outputs_dir": str(work)})
    assert r.status_code == 200, r.text
    opened_run_dir = workflow.output_dir
    assert not Path(opened_run_dir).is_relative_to(own_runs.parent)

    status = _calibrate(client, model_id, work, num_calls_to_function=33, workflow_target={
        "mode": "edit", "step": "calibration-1", "workflow": str(ext)})
    assert status["state"] == "done", status["lines"]
    assert fake_runs()[-1]["workflow_output_dir"] == opened_run_dir == workflow.output_dir
    assert (Path(opened_run_dir) / "calibration-1" / "step_result.json").is_file()
    (step,) = json.loads(ext.read_text())["steps"]
    assert step["settings"]["optimiser_options"]["num_calls_to_function"] == 33
    assert (_snapshot(own_runs), own_file.read_bytes()) == before


def test_a_new_step_of_an_outside_workflow_never_takes_a_deleted_steps_results(
        client, fake_runs, tmp_path):
    """A step of an outside workflow deleted after it ran leaves its folder in that
    workflow's own run directory: the next new step is numbered past it (#812)."""
    from main import workflow  # noqa: PLC0415

    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    ext = _external_copy(work)
    r = client.post("/api/workflow/load", json={"path": str(ext), "run_dir": "",
                                                "config_outputs_dir": str(work)})
    assert r.status_code == 200, r.text
    (Path(workflow.output_dir) / "calibration-2").mkdir(parents=True)
    model = json.loads(ext.read_text())["steps"][-1]["model"]
    draft = client.post("/api/workflow/draft", json={"col": 1, "row": 0, "model": model})
    status = _calibrate(client, model_id, work, workflow_target={
        "mode": "new_step", "draft": draft.json()["draft"], "workflow": str(ext)})
    assert status["state"] == "done", status["lines"]
    assert [s["id"] for s in json.loads(ext.read_text())["steps"]] == [
        "calibration-1", "calibration-3"]


def test_an_action_box_sets_values_by_hand(client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    r = client.post("/api/workflow/draft", json={"col": 0, "row": 0, "action": "set"})
    draft = r.json()["draft"]
    assert r.json()["layout"]["drafts"] == [{"id": draft, "action": "set"}]
    assert "set" in r.json()["step_kinds"]
    r = client.post("/api/workflow/set_values", json={"draft": draft, "entries": [
        {"parameter": f"{MODULE}/gamma", "value": 1.5, "reason": ""}]})
    assert r.status_code == 422
    assert "say why" in r.json()["detail"]
    r = client.post("/api/workflow/set_values", json={"draft": draft, "entries": [
        {"parameter": f"{MODULE}/gamma", "value": 1.5, "reason": "Smith 2001, Table 2"}]})
    assert r.status_code == 200, r.text
    assert _steps(work)[draft] == {"id": draft, "kind": "set", "set": [
        {"parameter": f"{MODULE}/gamma", "value": 1.5, "reason": "Smith 2001, Table 2"}]}
    r = client.post("/api/workflow/draft", json={"action": "teleport"})
    assert r.status_code == 422


def test_a_figure_action_box_draws_from_the_steps_its_form_names(client, fake_runs, tmp_path):
    """A Draw figures box: its form lists libcuflynx's standard figures and the scripts
    beside the workflow, with CA's input kinds; making it writes CA's figure step, the
    standard script copied beside the workflow, and CA refuses an input the step cannot give
    or a script whose function does not take the inputs given."""
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    r = client.post("/api/workflow/draft", json={"action": "figure"})
    assert r.status_code == 200, r.text
    if "figure" not in r.json()["step_kinds"]:
        pytest.skip("this CA has no figure step (CA #705)")
    draft = r.json()["draft"]
    here = _workflow_dir(work)
    (here / "figures").mkdir()
    (here / "figures" / "mine.py").write_text(
        "def draw(values, extra, out_dir):\n    return []\n\n\n"
        "def _helper(out_dir):\n    pass\n\n\ndef main(argv=None):\n    pass\n")

    listed = client.get("/api/workflow/figure_functions").json()
    by_function = {f["function"]: f for f in listed["functions"]}
    best = by_function["figures/standard_figures.py:best_fit"]
    assert best["standard"] and best["parameters"] == ["fit"] and best["doc"]
    assert by_function["figures/mine.py:draw"]["parameters"] == ["values", "extra"]
    assert not by_function["figures/mine.py:draw"]["standard"]
    assert "figures/mine.py:_helper" not in by_function
    assert "calibration" in listed["kinds"]["best_fit"]["step_kinds"]

    figure = {"draft": draft, "function": "figures/standard_figures.py:best_fit"}
    r = client.post("/api/workflow/figure_step", json={**figure, "inputs": {"fit": {"kind": "best_fit"}}})
    assert r.status_code == 422 and "choose the step" in r.json()["detail"]
    r = client.post("/api/workflow/figure_step", json={
        **figure, "inputs": {"fit": {"kind": "sensitivity", "step": "calibration-1"}}})
    assert r.status_code == 422 and "sensitivity step" in r.json()["detail"]
    r = client.post("/api/workflow/figure_step", json={
        "draft": draft, "function": "figures/mine.py:draw",
        "inputs": {"values": {"kind": "values", "step": "calibration-1"}}})
    assert r.status_code == 422 and "parameters" in r.json()["detail"]
    assert draft not in _steps(work)

    r = client.post("/api/workflow/figure_step", json={
        **figure, "inputs": {"fit": {"kind": "best_fit", "step": "calibration-1"}},
        "description": "the fit"})
    assert r.status_code == 200, r.text
    assert _steps(work)[draft] == {"id": draft, "kind": "figure",
                                   "function": "figures/standard_figures.py:best_fit",
                                   "inputs": {"fit": {"best_fit": "calibration-1"}},
                                   "description": "the fit"}
    assert (here / "figures" / "standard_figures.py").is_file()
    assert r.json()["layout"]["drafts"] == []
    assert not r.json().get("plan_error")


def test_create_your_own_figure_opens_a_template_plots_it_and_makes_it_the_step(
        client, fake_runs, tmp_path):
    """Draw figures, Create your own: a template script for the inputs picked, saved beside
    the workflow (figures/<name>.py); Plot saves it and draws it from the run as the figure
    step will (CA's loaders, in the runner), serving what it drew; a script that fails says
    why; and the saved script is the step's."""
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    r = client.post("/api/workflow/draft", json={"action": "figure"})
    assert r.status_code == 200, r.text
    if "figure" not in r.json()["step_kinds"]:
        pytest.skip("this CA has no figure step (CA #705)")
    draft = r.json()["draft"]
    here = _workflow_dir(work)
    inputs = {"fit": {"kind": "values", "step": "calibration-1"}}

    for bad in ("my fig", "standard_figures"):
        r = client.post("/api/workflow/figure_script/open", json={"name": bad})
        assert r.status_code == 422, bad
    r = client.post("/api/workflow/figure_script/open",
                    json={"name": "mine", "inputs": inputs, "description": "The fit"})
    assert r.status_code == 200, r.text
    opened = r.json()
    assert opened["script"] == "figures/mine.py" and not opened["exists"]
    assert Path(opened["path"]) == here / "figures" / "mine.py"
    assert "def draw(fit, out_dir):" in opened["text"] and "def main(" in opened["text"]
    assert not (here / "figures" / "mine.py").exists()  # opening writes nothing

    r = client.post("/api/workflow/figure_preview", json={
        "name": "mine", "text": opened["text"], "function": "draw", "inputs": inputs})
    assert r.status_code == 200, r.text
    assert r.json()["files"] == ["draw.png"]
    assert [f["function"] for f in r.json()["functions"]] == ["figures/mine.py:draw"]
    assert (here / "figures" / "mine.py").read_text() == opened["text"]
    png = client.get("/api/workflow/figure_preview", params={"name": "draw.png"})
    assert png.status_code == 200 and png.content[:4] == b"\x89PNG"
    assert client.get("/api/workflow/figure_preview",
                      params={"name": "../mine.py"}).status_code == 404
    # reopened, it is the saved file
    again = client.post("/api/workflow/figure_script/open", json={"name": "mine.py"}).json()
    assert again["exists"] and again["text"] == opened["text"]

    broken = opened["text"].replace('    import matplotlib.pyplot as plt\n',
                                    '    raise ValueError("no such column")\n')
    r = client.post("/api/workflow/figure_preview", json={
        "name": "mine", "text": broken, "function": "draw", "inputs": inputs})
    assert r.status_code == 422 and "no such column" in r.json()["detail"]

    client.post("/api/workflow/figure_script", json={"name": "mine", "text": opened["text"]})
    r = client.post("/api/workflow/figure_step", json={
        "draft": draft, "function": "figures/mine.py:draw", "inputs": inputs})
    assert r.status_code == 200, r.text
    assert _steps(work)[draft]["function"] == "figures/mine.py:draw"

    # The last Plot's files go when the workflow closes, and when the server stops.
    def plot():
        r = client.post("/api/workflow/figure_preview", json={
            "name": "mine", "function": "draw", "inputs": inputs})
        assert r.status_code == 200, r.text
        folder = Path(main.workflow.preview_path("draw.png")).parent
        assert folder.is_dir()
        return folder

    drawn = plot()
    with TestClient(main.app, base_url="http://localhost"):
        pass
    assert not drawn.exists()
    # An edit, or opening the same workflow again, keeps them: the form still shows them.
    drawn = plot()
    path = main.workflow.path
    for route, body in (("description", {"description": "edited"}),
                        ("step/move", {"step": draft, "index": 1}),
                        ("load", {"path": path, "config_outputs_dir": str(work)})):
        r = client.post(f"/api/workflow/{route}", json=body)
        assert r.status_code == 200, r.text
        assert client.get("/api/workflow/figure_preview",
                          params={"name": "draw.png"}).status_code == 200, route
    # Another run of it does not.
    other = tmp_path / "other_run"
    shutil.copytree(main.workflow.output_dir, other)
    shutil.copy(path, other / "calibration_workflow.json")  # as CA leaves there
    r = client.post("/api/workflow/load", json={"run_dir": str(other)})
    assert r.status_code == 200, r.text
    assert not drawn.exists()
    r = client.post("/api/workflow/load", json={"path": path, "config_outputs_dir": str(work)})
    assert r.status_code == 200, r.text
    drawn = plot()
    assert client.post("/api/workflow/close").status_code == 200
    assert not drawn.exists()
    assert client.get("/api/workflow/figure_preview",
                      params={"name": "draw.png"}).status_code == 404


def test_an_action_box_combines_the_calibrations_drawn_into_it(client, fake_runs, tmp_path):
    """Two calibrations of one parameter that do not take from each other: CA will not
    merge both into the target (CA #685); a combine step drawn from both gives it one value."""
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    r = client.post("/api/workflow/draft", json={"action": "combine"})
    if "combine" not in r.json()["step_kinds"]:
        pytest.skip("this CA has no combine step (CA #685)")
    draft = r.json()["draft"]
    assert r.json()["link_kinds"]["combine_from"]["users"] == ["combine"]
    assert _calibrate(client, model_id, work, workflow_target=NEW_STEP)["state"] == "done"
    assert "calibration-1" in " ".join(client.get("/api/workflow").json()["problems"])
    assert _link(client, "calibration-1", draft, "combine_from").status_code == 200
    r = client.post("/api/workflow/combine", json={"draft": draft})
    assert r.status_code == 422 and "two or more" in r.json()["detail"]
    assert _link(client, "calibration-2", draft, "combine_from").status_code == 200
    r = client.post("/api/workflow/combine", json={"draft": draft, "method": "median"})
    assert r.status_code == 422
    r = client.post("/api/workflow/combine", json={"draft": draft, "method": "mean"})
    assert r.status_code == 200, r.text
    assert _steps(work)[draft] == {"id": draft, "kind": "combine",
                                   "combine_from": ["calibration-1", "calibration-2"],
                                   "combine": {"method": "mean"}}
    described = r.json()
    assert not described.get("plan_error") and described["problems"] == []
    assert described["layout"]["links"] == []
    assert described["layout"]["drafts"] == []


def _box_of_two_calibrations(client, work):
    """Two calibrations drawn into a Fit calibrations together box: its id."""
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    r = client.post("/api/workflow/draft", json={"action": "shared_fit"})
    assert r.status_code == 200, r.text
    if "shared_fit" not in r.json()["step_kinds"]:
        pytest.skip("this CA has no shared fit step")
    draft = r.json()["draft"]
    assert _calibrate(client, model_id, work, workflow_target=NEW_STEP)["state"] == "done"
    assert _link(client, "calibration-1", draft, "parts").status_code == 200
    assert _link(client, "calibration-2", draft, "parts").status_code == 200
    return draft


def _edit_file(client, work, change):
    """The workflow file changed by hand (``change(steps by id, raw)``) and opened again."""
    path = study_workflow.workflow_path(str(work))
    raw = study_workflow.read_raw(path)
    change({s["id"]: s for s in raw["steps"]}, raw)
    study_workflow._write_raw(path, raw)
    r = client.post("/api/workflow/load", json={"path": path})
    assert r.status_code == 200, r.text


def _make(client, draft):
    return client.post("/api/workflow/shared_fit/make", json={"draft": draft})


def test_a_box_makes_the_calibrations_drawn_into_it_one_shared_fit(client, fake_runs, tmp_path):
    """The calibrations leave the workflow and become the parts of one shared fit, each with its
    model, files and settings; the fit's own settings are the first one's, and the steps and
    waiting arrows that read a calibration read the shared fit."""
    work = tmp_path / "w"
    draft = _box_of_two_calibrations(client, work)

    def readers(steps, raw):
        steps["calibration-1"]["settings"] = {
            "dt": 0.5, "param_id_method": "CMA-ES",
            "optimiser_options": {"num_calls_to_function": 9}}
        steps["calibration-2"]["settings"] = {"dt": 0.25, "param_id_method": "genetic_algorithm"}
        files = {k: steps["calibration-1"][k] for k in ("model", "obs_data", "params_for_id")}
        raw["steps"] += [{"id": "after", **files, "fixed_from": ["calibration-1", "calibration-2"]},
                         {"id": "all", **files, "fixed_from": "all"},
                         {"id": "point", **files, "start_from": "calibration-2"}]
    _edit_file(client, work, readers)
    before = _steps(work)
    waiting = _draft(client)
    assert _link(client, "calibration-1", waiting, "fixed_from").status_code == 200

    r = _make(client, draft)
    assert r.status_code == 200, r.text
    steps = _steps(work)
    assert list(steps) == [draft, "after", "all", "point"]
    files = ("model", "obs_data", "params_for_id")
    made = steps[draft]
    assert made["kind"] == "shared_fit" and "tie" not in made
    assert made["settings"] == {"param_id_method": "CMA-ES",
                                "optimiser_options": {"num_calls_to_function": 9}}
    for part, dt in zip(made["parts"], (0.5, 0.25)):
        assert {k: part[k] for k in files} == {k: before[part["id"]][k] for k in files}
        assert part["settings"] == {"dt": dt}
    assert [p["id"] for p in made["parts"]] == ["calibration-1", "calibration-2"]
    assert steps["after"]["fixed_from"] == [draft]
    assert steps["all"]["fixed_from"] == "all"
    assert steps["point"]["start_from"] == draft
    layout = r.json()["layout"]
    assert [d["id"] for d in layout["drafts"]] == [waiting]
    assert layout["links"] == [{"source": draft, "target": waiting, "key": "fixed_from"}]
    assert not {"calibration-1", "calibration-2"} & set(layout["positions"])


def test_a_made_shared_fit_is_one_ca_can_plan(client, fake_runs, tmp_path):
    work = tmp_path / "w"
    draft = _box_of_two_calibrations(client, work)
    r = _make(client, draft)
    assert r.status_code == 200, r.text
    assert not r.json().get("plan_error"), r.json().get("plan_error")
    assert list(_steps(work)) == [draft]
    # made once: the box is a step now
    assert _make(client, draft).status_code == 422


def _modifier(steps, raw):
    step = steps["calibration-1"]
    path = Path(raw["_dir"]) / step["params_for_id"]
    doc = json.loads(path.read_text())
    doc["params"] = [{"name": "scale_both", "modifies": [f"{MODULE}/beta", f"{MODULE}/delta"],
                      "modifier": "scale", "min": 0.5, "max": 2.0}]
    path.write_text(json.dumps(doc))


def _add(step_id, **keys):
    """A change that adds a step with ``calibration-1``'s files where ``keys`` name no kind."""
    def change(steps, raw):
        files = {} if "kind" in keys else {
            k: steps["calibration-1"][k] for k in ("model", "obs_data", "params_for_id")}
        raw["steps"].append({"id": step_id, **files, **keys})
    return change


@pytest.mark.parametrize("change, why", [
    (lambda s, raw: s["calibration-2"].update(fixed_from=["calibration-1"]),
     "calibration-2 takes from calibration-1 (fixed_from)"),
    (lambda s, raw: s["calibration-2"].update(start_from="calibration-1"),
     "calibration-2 takes from calibration-1 (start_from)"),
    (lambda s, raw: s["calibration-1"].update(
        store_distribution=True, settings={"UQ_options": {"num_steps": 9, "num_walkers": 8}}),
     "calibration-1 has store_distribution"),
    (_modifier, "calibration-1 calibrates modifier entries"),
    (lambda s, raw: s["calibration-2"].update(
        settings={"optimiser_options": {"cost_type": "AE"}}), "different cost functions"),
    (_add("best", kind="combine", combine_from=["calibration-1", "calibration-2"],
          combine={"method": "best_fit"}), "best chooses between calibrations by their cost"),
    (_add("mean", kind="combine", combine_from=["calibration-1", "calibration-2"],
          combine={"method": "mean"}), "mean combines only these calibrations"),
    (_add("some", fixed_from=[{"step": "calibration-1", "parameters": [f"{MODULE}/alpha"]}]),
     "some fixes only some of the values of calibration-1"),
    (_add("draw", kind="figure", function="figures/f.py:draw",
          inputs={"fit": {"best_fit": "calibration-1"}}), "draw draws the best_fit of calibration-1"),
])
def test_a_box_says_why_its_calibrations_cannot_be_one_shared_fit(
        client, fake_runs, tmp_path, change, why):
    work = tmp_path / "w"
    draft = _box_of_two_calibrations(client, work)
    where = os.path.dirname(study_workflow.workflow_path(str(work)))

    def edit(steps, raw):
        change(steps, {**raw, "_dir": where})
    _edit_file(client, work, edit)
    before = _steps(work)
    r = _make(client, draft)
    assert r.status_code == 422 and why in r.json()["detail"], r.text
    assert _steps(work) == before
    layout = client.get("/api/workflow").json()["layout"]
    assert [d["id"] for d in layout["drafts"]] == [draft] and len(layout["links"]) == 2


def test_a_part_is_drawn_only_from_a_calibration_into_its_box(client, fake_runs, tmp_path):
    work = tmp_path / "w"
    draft = _box_of_two_calibrations(client, work)
    for source, target in (("calibration-1", "calibration-2"), ("calibration-1", _draft(client)),
                           (_draft(client), draft)):
        r = _link(client, source, target, "parts")
        assert r.status_code == 422 and "Fit calibrations together" in r.json()["detail"]
    r = client.post("/api/workflow/link/delete", json={
        "source": "calibration-1", "target": draft, "key": "parts"})
    assert r.status_code == 200, r.text
    r = _make(client, draft)
    assert r.status_code == 422 and "two or more" in r.json()["detail"]
    assert _make(client, "new-99").status_code == 422


def _shared_fit_of_two_calibrations(client, work):
    """Two calibrations of the model, written by hand as the two parts of one shared fit step
    in their place: the workflow path, the described workflow and the target names the
    parts fit."""
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    assert _calibrate(client, model_id, work, workflow_target=NEW_STEP)["state"] == "done"
    path = study_workflow.workflow_path(str(work))
    raw = study_workflow.read_raw(path)
    parts = [{"id": f"part-{i}", "model": s["model"], "obs_data": s["obs_data"],
              "params_for_id": s["params_for_id"]} for i, s in enumerate(raw["steps"][:2], 1)]
    raw["steps"] = [{"id": "together", "kind": "shared_fit", "parts": parts}]
    study_workflow._write_raw(path, raw)
    described = client.post("/api/workflow/load", json={"path": path}).json()
    if "shared_fit" not in described["step_kinds"]:
        pytest.skip("this CA has no shared fit step")
    assert not described.get("plan_error"), described.get("plan_error")
    plan = {s["id"]: s for s in described["plan"]["steps"]}
    names = [c["target_parameterisation_name"] or c["target_model_name"]
             for c in plan["together"]["calibrates"]]
    return path, described, names


def test_a_shared_fit_steps_ties_and_optimiser_are_set(client, fake_runs, tmp_path):
    work = tmp_path / "w"
    path, described, names = _shared_fit_of_two_calibrations(client, work)
    assert [p["id"] for p in {s["id"]: s for s in described["plan"]["steps"]}["together"]["parts"]] \
        == ["part-1", "part-2"]
    # its parts are inside it: the only arrow to a part is drawn into a box not made yet
    assert "joint_from" not in described["link_kinds"]
    r = _link(client, "together", "together", "parts")
    assert r.status_code == 422
    assert len(names) >= 2

    r = client.post("/api/workflow/shared_fit", json={
        "step_id": "together", "tie": [names[:2], [" "]], "param_id_method": "CMA-ES",
        "optimiser_options": {"num_calls_to_function": 50, "max_patience": None}})
    assert r.status_code == 200, r.text
    step = _steps(work)["together"]
    # an empty group goes; what is not sent stays as it was
    assert step["tie"] == [names[:2]]
    assert step["settings"] == {"param_id_method": "CMA-ES",
                                "optimiser_options": {"num_calls_to_function": 50}}

    # CA refuses a name no part fits, and the file is unchanged
    r = client.post("/api/workflow/shared_fit", json={"step_id": "together",
                                                      "tie": [[names[0], "nowhere/x"]]})
    assert r.status_code == 422 and "nowhere/x" in r.json()["detail"]
    assert _steps(work)["together"] == step

    # no ties: the key goes
    r = client.post("/api/workflow/shared_fit", json={"step_id": "together", "tie": []})
    assert r.status_code == 200, r.text
    assert "tie" not in _steps(work)["together"]

    r = client.post("/api/workflow/shared_fit", json={"step_id": "missing", "tie": []})
    assert r.status_code == 404


def test_a_shared_fit_parts_inputs_and_settings_are_its_tabs(client, fake_runs, tmp_path):
    """A part's tab (``step/part``) opens with the part's own obs_data and params_for_id, and
    runs with the part's settings over its step's."""
    import main
    work = tmp_path / "w"
    path, _, _ = _shared_fit_of_two_calibrations(client, work)
    assert main._tab_views(path) == ["together/part-1", "together/part-2", "target"]
    raw = study_workflow.read_raw(path)
    step = raw["steps"][0]
    step["settings"] = {"dt": 0.5, "optimiser_options": {"num_calls_to_function": 9}}
    step["parts"][1]["settings"] = {"dt": 0.25}
    study_workflow._write_raw(path, raw)
    folder = Path(path).parent
    for part in step["parts"]:
        assert main.workflow.step_input_paths(f"together/{part['id']}") == {
            "obs_data_path": os.path.normpath(folder / part["obs_data"]),
            "params_for_id_path": os.path.normpath(folder / part["params_for_id"])}
    assert main.workflow.step_settings("together/part-1")["dt"] == 0.5
    two = main.workflow.step_settings("together/part-2")
    assert two["dt"] == 0.25 and two["optimiser_options"]["num_calls_to_function"] == 9


@pytest.mark.parametrize("edited", ["together/part-1", "alone"])
def test_a_file_a_shared_fit_part_reads_is_not_overwritten_for_another(
        client, fake_runs, tmp_path, edited):
    """An edit for a part, or for a step, of a file that another part reads too is written to a
    file of its own; edited again, that file is overwritten."""
    path, _, _ = _shared_fit_of_two_calibrations(client, tmp_path / "w")
    raw = study_workflow.read_raw(path)
    one, two = raw["steps"][0]["parts"]
    shared = Path(path).parent / "both.json"
    shared.write_bytes((shared.parent / one["obs_data"]).read_bytes())
    two["obs_data"] = "both.json"
    if edited == "alone":
        raw["steps"].append({**two, "id": "alone"})
    else:
        one["obs_data"] = "both.json"
    study_workflow._write_raw(path, raw)
    assert client.post("/api/workflow/load", json={"path": path}).status_code == 200
    before = shared.read_bytes()

    own = None
    for value in (998.0, 999.0):
        doc = json.loads(before)
        doc["data_items"][0]["value"] = value
        r = client.post("/api/workflow/step_input", json={
            "step_id": edited, "role": "obs_data", "content": json.dumps(doc)})
        assert r.status_code == 200, r.text
        assert own in (None, r.json()["path"])
        own = r.json()["path"]
        assert json.loads(Path(own).read_text()) == doc
    assert Path(own) != shared and shared.read_bytes() == before
    raw = study_workflow.read_raw(path)
    assert raw["steps"][0]["parts"][1]["obs_data"] == "both.json"


def test_a_model_box_keeps_parameters_chosen_by_hand(client, fake_runs, tmp_path):
    """CA #686: a model box's Choose parameters is a reduction chosen by hand, of the study's
    params_for_id entries ticked (named as CA labels them), with its reason; the file is kept
    beside the workflow, and a calibration can take it with params_for_id_from."""
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    described = client.get("/api/workflow").json()
    if not described.get("manual_reduction"):
        pytest.skip("this CA has no reduction chosen by hand (CA #686)")
    model = _steps(work)["calibration-1"].get("model") or described["workflow"]["target"]
    draft = client.post("/api/workflow/draft", json={"model": model}).json()["draft"]

    r = client.get(f"/api/workflow/reduction_candidates?model_id={model_id}")
    assert r.status_code == 200, r.text
    names = [c["name"] for c in r.json()["candidates"]]
    assert f"{MODULE}/alpha" in names
    alpha = next(c for c in r.json()["candidates"] if c["name"] == f"{MODULE}/alpha")
    assert (alpha["min"], alpha["max"]) == BOUNDS["alpha"]

    choose = {"draft": draft, "model_id": model_id, "parameters": [f"{MODULE}/alpha"]}
    assert client.post("/api/workflow/choose_parameters",
                       json={**choose, "reason": " "}).status_code == 422
    assert client.post("/api/workflow/choose_parameters",
                       json={**choose, "parameters": [], "reason": "x"}).status_code == 422
    r = client.post("/api/workflow/choose_parameters",
                    json={**choose, "parameters": ["no/such"], "reason": "x"})
    assert r.status_code == 422 and "no/such" in r.json()["detail"]   # against CA's labels
    r = client.post("/api/workflow/choose_parameters",
                    json={**choose, "reason": "the data only constrain alpha"})
    assert r.status_code == 200, r.text
    step = _steps(work)[draft]
    assert step["kind"] == "reduction"
    assert step["settings"]["param_reduction_options"] == {
        "method": "manual", "parameters": [f"{MODULE}/alpha"],
        "reason": "the data only constrain alpha"}
    assert (_workflow_dir(work) / step["params_for_id"]).is_file()
    assert r.json()["layout"]["drafts"] == []

    # Calibrate these: a model box on the same model right of it, the arrow already drawn
    assert client.post("/api/workflow/calibrate_reduction",
                       json={"step_id": "calibration-1"}).status_code == 422
    r = client.post("/api/workflow/calibrate_reduction", json={"step_id": draft})
    assert r.status_code == 200, r.text
    box = r.json()["draft"]
    layout = r.json()["layout"]
    assert next(d for d in layout["drafts"] if d["id"] == box)["model"] == model
    assert {"source": draft, "target": box, "key": "params_for_id_from"} in layout["links"]
    # the study takes the kept parameters, so the Calibration tab shows (and runs with) them
    r = client.post("/api/workflow/reduction/adopt", json={"model_id": model_id, "step_id": draft})
    assert r.status_code == 200, r.text
    assert len(r.json()["params"]) == 1 and "alpha" in json.dumps(r.json()["params"])
    # a calibration run makes the box the step taking the kept parameters
    status = _calibrate(client, model_id, work,
                        workflow_target={"mode": "new_step", "draft": box})
    assert status["state"] == "done", status["lines"]
    made = next(s for s in _steps(work).values() if s.get("params_for_id_from") == draft)
    assert "params_for_id" not in made   # CA takes one or the other


def _wait(client, kind, job_id, seconds=420) -> dict:
    deadline = time.time() + seconds
    while time.time() < deadline:
        s = client.get(f"/api/{kind}/{job_id}/status").json()
        if s["state"] != "running":
            return s
        time.sleep(0.5)
    raise AssertionError(f"{kind} did not finish in {seconds} s")


def _three_parameters(client, run, work):
    """Set up the study, then calibrate alpha, beta and delta in three calibration steps.

    ``run(settings)`` runs one calibration. The first makes the workflow; the other two are
    put on the chart first, as new steps, and wired: the beta step fixes the alpha step's
    value, and the delta step fixes both. Each then runs with a params_for_id of its own
    parameter only.
    """
    model_id = _setup(client)
    _params_for(client, model_id, "alpha")
    status = run(model_id, {})
    assert status["state"] == "done", status["lines"]

    beta, delta = _draft(client), _draft(client)
    for source, target in (("calibration-1", beta), ("calibration-1", delta), (beta, delta)):
        assert _link(client, source, target, "fixed_from").status_code == 200

    _params_for(client, model_id, "beta")
    status = run(model_id, {"workflow_target": {"mode": "new_step", "draft": beta}})
    assert status["state"] == "done", status["lines"]
    _params_for(client, model_id, "delta")
    status = run(model_id, {"workflow_target": {"mode": "new_step", "draft": delta}})
    assert status["state"] == "done", status["lines"]

    steps = _steps(work)
    assert list(steps) == ["calibration-1", "calibration-2", "calibration-3"]
    assert [_calibrated(steps[s], work) for s in steps] == [
        [f"{MODULE}/alpha"], [f"{MODULE}/beta"], [f"{MODULE}/delta"]]
    assert steps["calibration-2"]["fixed_from"] == ["calibration-1"]
    assert steps["calibration-3"]["fixed_from"] == ["calibration-1", "calibration-2"]
    described = client.get("/api/workflow").json()
    # one parameter per step: nothing calibrated twice, nothing left waiting
    assert described["problems"] == []
    assert described["layout"]["drafts"] == [] and described["layout"]["links"] == []
    return {**described, "model_id_for_test": model_id}


def test_three_parameters_in_three_calibration_steps(client, fake_runs, tmp_path):
    work = tmp_path / "w"

    def run(model_id, extra):
        return _calibrate(client, model_id, work, **extra)

    model_id = _three_parameters(client, run, work)["model_id_for_test"]
    # changing the beta step from its panel keeps the arrow drawn to it
    _params_for(client, model_id, "beta")
    status = _calibrate(client, model_id, work, num_calls_to_function=9,
                        workflow_target={"mode": "edit", "step": "calibration-2"})
    assert status["state"] == "done", status["lines"]
    step = _steps(work)["calibration-2"]
    assert step["fixed_from"] == ["calibration-1"]
    assert step["settings"]["optimiser_options"]["num_calls_to_function"] == 9


@pytest.mark.integration
def test_three_parameters_in_three_calibration_steps_run_by_ca(
        client, study_workflow_on, tmp_path):
    """The same, run by CA for real: each step fits its one parameter with the earlier
    steps' values fixed, and the target carries all three."""
    pytest.importorskip("libcellml")
    work = tmp_path / "w"

    def run(model_id, extra):
        r = client.post("/api/calibration/run", json={
            "model_id": model_id, "settings": {
                "config_outputs_dir": str(work), "param_id_method": "CMA-ES",
                "num_calls_to_function": 40, **extra}})
        assert r.status_code == 200, r.text
        return _wait(client, "calibration", r.json()["job_id"])

    described = _three_parameters(client, run, work)
    status = described["status"]
    assert status["complete"] is True, status
    run_dir = _study_runs(work)
    for step_id, name in (("calibration-1", "alpha"), ("calibration-2", "beta"),
                          ("calibration-3", "delta")):
        result = json.loads((run_dir / step_id / "step_result.json").read_text())
        assert [c["param"] for c in result["calibrated"]] == [name], result
    third = json.loads((run_dir / "calibration-3" / "step_result.json").read_text())
    fixed = {(f["param"], f["from_step"]) for f in third["fixed"]}
    assert {("alpha", "calibration-1"), ("beta", "calibration-2")} <= fixed, third["fixed"]
    # each fixed value is the best fit of the step that calibrated it
    first = json.loads((run_dir / "calibration-1" / "step_result.json").read_text())
    alpha = next(f["value"] for f in third["fixed"] if f["param"] == "alpha")
    assert alpha == pytest.approx(first["calibrated"][0]["value"])


#: Two calibration pipelines that share no step (#405): alpha then beta, and gamma then delta,
#: the second step of each fixing the first's value.
PIPELINES = (("calibration-1", "calibration-2"), ("calibration-3", "calibration-4"))
PIPELINE_PARAMS = {"calibration-1": "alpha", "calibration-2": "beta",
                   "calibration-3": "gamma", "calibration-4": "delta"}


def _two_pipelines(client, run, work):
    """Set up the study, then calibrate two independent pipelines into one target: alpha, then
    beta with alpha fixed; and, unrelated to them, gamma, then delta with gamma fixed."""
    model_id = _setup(client)
    for first, second in PIPELINES:
        _params_for(client, model_id, PIPELINE_PARAMS[first])
        # the first step of the second pipeline comes from the model, not from a step
        target = {} if first == "calibration-1" else {"workflow_target": {"mode": "new_step"}}
        status = run(model_id, target)
        assert status["state"] == "done", status["lines"]
        draft = _draft(client)
        assert _link(client, first, draft, "fixed_from").status_code == 200
        _params_for(client, model_id, PIPELINE_PARAMS[second])
        status = run(model_id, {"workflow_target": {"mode": "new_step", "draft": draft}})
        assert status["state"] == "done", status["lines"]

    steps = _steps(work)
    assert list(steps) == list(PIPELINE_PARAMS)
    assert {s: _calibrated(steps[s], work) for s in steps} == {
        s: [f"{MODULE}/{p}"] for s, p in PIPELINE_PARAMS.items()}
    assert steps["calibration-2"]["fixed_from"] == ["calibration-1"]
    assert steps["calibration-4"]["fixed_from"] == ["calibration-3"]
    assert not steps["calibration-1"].get("fixed_from") and not steps["calibration-3"].get("fixed_from")
    described = client.get("/api/workflow").json()
    assert described["problems"] == []
    assert described["layout"]["drafts"] == [] and described["layout"]["links"] == []
    return described


@pytest.mark.integration
def test_two_independent_calibration_pipelines_in_one_workflow_run_by_ca(
        client, study_workflow_on, tmp_path):
    """Run by CA (#405): two pipelines in one workflow stay apart in CA's provenance graph,
    the one the Workflow view's run diagram is: every step once, arrows between steps only
    within a pipeline, and each pipeline's values in the target, from the step that set them.
    Staleness keeps them apart too: an edit to one pipeline's step stales only that pipeline."""
    pytest.importorskip("libcellml")
    work = tmp_path / "w"

    def run(model_id, extra):
        r = client.post("/api/calibration/run", json={
            "model_id": model_id, "settings": {
                "config_outputs_dir": str(work), "param_id_method": "CMA-ES",
                "num_calls_to_function": 30, **extra}})
        assert r.status_code == 200, r.text
        return _wait(client, "calibration", r.json()["job_id"])

    described = _two_pipelines(client, run, work)
    assert described["status"]["complete"] is True, described["status"]
    r = client.get("/api/workflow/provenance/provenance_graph.json")
    assert r.status_code == 200, r.text
    graph = r.json()

    ids = [n["id"] for n in graph["nodes"]]
    assert sorted(i for i in ids if i in PIPELINE_PARAMS) == sorted(PIPELINE_PARAMS)
    assert len(ids) == len(set(ids)), ids
    # arrows between steps: each pipeline's own, none across
    pipeline_of = {s: i for i, pipe in enumerate(PIPELINES) for s in pipe}
    between = {(e["from"], e["to"]) for e in graph["edges"]
               if e["from"] in pipeline_of and e["to"] in pipeline_of}
    assert between == {PIPELINES[0], PIPELINES[1]}, graph["edges"]
    # neither pipeline's first step takes from a step: each starts from the model source
    for first, _ in PIPELINES:
        into = {e["from"] for e in graph["edges"] if e["to"] == first}
        assert not into & set(pipeline_of), (first, into)
    # the target holds all four values, each from the step that calibrated it
    target = next(n for n in graph["nodes"] if n["id"] == "__target__")
    # (named as in the target model: <parameter>_<component>)
    values = {p["name"]: p for p in target["parameters"]}
    assert {n: p["from_step"] for n, p in values.items()} == {
        f"{p}_{MODULE}": s for s, p in PIPELINE_PARAMS.items()}, target["parameters"]
    # and each value is that step's best fit
    run_dir = _study_runs(work)
    for step_id, name in PIPELINE_PARAMS.items():
        result = json.loads((run_dir / step_id / "step_result.json").read_text())
        assert [c["param"] for c in result["calibrated"]] == [name], result
        assert values[f"{name}_{MODULE}"]["value"] == pytest.approx(result["calibrated"][0]["value"])
    # the second step of each pipeline fixed its own first step's value, not the other's
    for first, second in PIPELINES:
        fixed = json.loads((run_dir / second / "step_result.json").read_text())["fixed"]
        assert {f["from_step"] for f in fixed} == {first}, fixed

    # staleness, per step: reformatting the workflow file stales nothing; changing one step's
    # settings stales that step and what takes from it, in its own pipeline only
    def stale():
        rows = client.get("/api/workflow").json()["status"]["steps"]
        return {s for s, row in rows.items() if row.get("stale")}

    path = Path(study_workflow.workflow_path(str(work)))
    doc = json.loads(path.read_text())
    path.write_text(json.dumps(doc, indent=4, sort_keys=True))
    assert stale() == set()
    first = next(s for s in doc["steps"] if s["id"] == "calibration-1")
    first["settings"]["optimiser_options"]["num_calls_to_function"] = 31
    path.write_text(json.dumps(doc, indent=1))
    assert stale() == {"calibration-1", "calibration-2"}


@pytest.mark.integration
def test_two_calibrations_of_one_parameter_combined_by_cost_run_by_ca(
        client, study_workflow_on, tmp_path):
    """Run by CA (CA #685): a second calibration of alpha, unrelated to the first, runs, and
    the view says the target cannot take both; a combine box drawn from both is made, and
    re-running the second runs the combine after it, which chooses the lower cost."""
    pytest.importorskip("libcellml")
    import workflow_layout as wl  # noqa: PLC0415
    if "combine" not in wl.step_kinds():
        pytest.skip("this CA has no combine step (CA #685)")
    work = tmp_path / "w"

    def run(model_id, extra):
        r = client.post("/api/calibration/run", json={
            "model_id": model_id, "settings": {
                "config_outputs_dir": str(work), "param_id_method": "CMA-ES",
                "num_calls_to_function": 30, **extra}})
        assert r.status_code == 200, r.text
        return _wait(client, "calibration", r.json()["job_id"])

    model_id = _setup(client)
    _params_for(client, model_id, "alpha")
    assert run(model_id, {})["state"] == "done"
    second = run(model_id, {"workflow_target": {"mode": "new_step"}})
    assert second["state"] == "done", second["lines"]
    assert "combine" in " ".join(client.get("/api/workflow").json()["problems"])
    assert list(_steps(work)) == ["calibration-1", "calibration-2"]

    draft = client.post("/api/workflow/draft", json={"action": "combine"}).json()["draft"]
    for source in ("calibration-1", "calibration-2"):
        assert _link(client, source, draft, "combine_from").status_code == 200
    r = client.post("/api/workflow/combine", json={"draft": draft})
    assert r.status_code == 200, r.text
    assert not r.json().get("plan_error") and r.json()["problems"] == []

    status = run(model_id, {"workflow_target": {"mode": "edit", "step": "calibration-2"}})
    assert status["state"] == "done", status["lines"]
    run_dir = _study_runs(work)
    costs = {s: json.loads((run_dir / s / "step_result.json").read_text())["best_cost"]
             for s in ("calibration-1", "calibration-2")}
    combined = json.loads((run_dir / draft / "step_result.json").read_text())
    assert combined["chosen_from"] == min(costs, key=costs.get)
    assert combined["best_cost"] == pytest.approx(min(costs.values()))
    status = client.get("/api/workflow").json()["status"]["steps"]
    assert status[draft]["chosen_from"] == combined["chosen_from"]


def test_a_path_in_the_workflow_file_uses_forward_slashes(monkeypatch):
    """Paths the editor writes into the workflow are relative and use ``/`` on every OS, so a
    workflow saved on Windows opens elsewhere."""
    import ntpath
    import workflow_layout
    with monkeypatch.context() as m:
        m.setattr(workflow_layout.os, "path", ntpath)
        m.setattr(workflow_layout.os, "sep", "\\")
        rel = workflow_layout._relative(r"C:\w\data\new-1_obs_data.json", r"C:\w")
    assert rel == "data/new-1_obs_data.json"


# -- an output step edited with its own form ------------------------------------------------

def _digest(work, step_id) -> str:
    """The settings digest CA records for ``step_id`` when it runs: a result recorded under
    another one is stale (CA's workflow_status), so an edited step is run again."""
    from ca_imports import ca_from  # noqa: PLC0415
    digest = ca_from("calibration_workflow.runner", "step_settings_digest")
    path = study_workflow.workflow_path(str(work))
    parsed = study_workflow._checked(study_workflow.read_raw(path), path)
    return digest(parsed, parsed.step(step_id))


def _sweep_steps(client, model_id):
    """A simulate step and a sweep step after the target, the simulate step placed."""
    sim = client.post("/api/workflow/draft",
                      json={"on_target": True, "action": "simulate"}).json()["draft"]
    sweep = client.post("/api/workflow/draft",
                        json={"on_target": True, "action": "sweep"}).json()["draft"]
    assert client.post("/api/workflow/sweep",
                       json={"draft": sim, "model_id": model_id}).status_code == 200
    r = client.post("/api/workflow/sweep", json={
        "draft": sweep, "model_id": model_id,
        "parameters": {f"{MODULE}/alpha": {"values": [1.0, 2.0]}}})
    assert r.status_code == 200, r.text
    client.post("/api/workflow/position", json={"node": sim, "col": 3, "row": 1})
    return sim, sweep


def test_a_sweep_step_is_edited_in_place_by_its_form(client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    sim, sweep = _sweep_steps(client, model_id)
    before = [s["id"] for s in workflow_layout.study_workflow.read_raw(
        study_workflow.workflow_path(str(work)))["steps"]]
    old = _steps(work)
    digests = {s: _digest(work, s) for s in old}

    r = client.post("/api/workflow/sweep", json={
        "step_id": sweep, "model_id": model_id, "design": "one_at_a_time",
        "parameters": {f"{MODULE}/alpha": {"values": [3.0]},
                       f"{MODULE}/beta": {"factors": [0.5, 2.0]}}})
    assert r.status_code == 200, r.text
    steps = _steps(work)
    assert list(steps) == before
    assert steps[sweep]["sweep"]["parameters"] == {
        f"{MODULE}/alpha": {"values": [3.0]}, f"{MODULE}/beta": {"factors": [0.5, 2.0]}}
    assert steps[sweep]["sweep"]["design"] == "one_at_a_time"
    # its own obs_data, model and outputs kept; every other step untouched
    assert steps[sweep]["obs_data"] == old[sweep]["obs_data"]
    assert steps[sweep]["on_target"] is True
    assert steps[sweep]["sweep"]["outputs"] == old[sweep]["sweep"]["outputs"]
    assert {k: v for k, v in steps.items() if k != sweep} == \
        {k: v for k, v in old.items() if k != sweep}
    # CA sees the edited step's definition changed (its result is stale), and no other's
    assert {s: _digest(work, s) != digests[s] for s in old} == {s: s == sweep for s in old}


def test_a_sweep_step_keeps_the_groups_its_form_moves_together(client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    _, sweep = _sweep_steps(client, model_id)
    alpha, beta, gamma = (f"{MODULE}/{n}" for n in ("alpha", "beta", "gamma"))
    parameters = {alpha: {"values": [1.0, 2.0]}, beta: {"factors": [0.5, 2.0]},
                  gamma: {"values": [1.0, 2.0, 3.0]}}

    r = client.post("/api/workflow/sweep", json={
        "step_id": sweep, "parameters": parameters, "zip": [[alpha, beta]]})
    assert r.status_code == 200, r.text
    assert _steps(work)[sweep]["sweep"]["zip"] == [[alpha, beta]]

    # CA refuses a group whose parameters take different numbers of values
    r = client.post("/api/workflow/sweep", json={
        "step_id": sweep, "parameters": parameters, "zip": [[alpha, gamma]]})
    assert r.status_code == 422 and "different numbers" in r.json()["detail"]
    assert _steps(work)[sweep]["sweep"]["zip"] == [[alpha, beta]]

    # saved with no group, the step has none
    r = client.post("/api/workflow/sweep", json={"step_id": sweep, "parameters": parameters})
    assert r.status_code == 200, r.text
    assert "zip" not in _steps(work)[sweep]["sweep"]


@pytest.mark.integration
def test_a_zipped_sweep_runs_its_groups_together(client, requires_simulation, tmp_path):
    """A sweep step saved with a group runs it as one axis: each point takes each member's
    i-th value (CA's zip), and the design treats the group as one parameter."""
    import shutil  # noqa: PLC0415

    import numpy as np  # noqa: PLC0415
    from ca_imports import ca_from  # noqa: PLC0415
    from conftest import LV_MODEL_PATH, LV_OBS_DATA_PATH  # noqa: PLC0415

    builder = ca_from("calibration_workflow", "WorkflowBuilder")
    cellml_model = ca_from("calibration_workflow", "cellml_model")
    for f in (LV_MODEL_PATH, LV_OBS_DATA_PATH):
        shutil.copy(f, tmp_path)
    wf = builder("zip", target=cellml_model(str(tmp_path / LV_MODEL_PATH.name)),
                 directory=str(tmp_path / "wf"), settings={"dt": 0.01})
    wf.add_simulate("scan", obs_data=str(tmp_path / LV_OBS_DATA_PATH.name),
                    outputs=[f"{MODULE}/x"])
    r = client.post("/api/workflow/load",
                    json={"path": str(wf.write()), "config_outputs_dir": str(tmp_path / "out")})
    assert r.status_code == 200, r.text
    out = Path(r.json()["output_dir"])
    alpha, beta, gamma = (f"{MODULE}/{n}" for n in ("alpha", "beta", "gamma"))
    r = client.post("/api/workflow/sweep", json={"step_id": "scan", "design": "grid", "parameters": {
        alpha: {"values": [0.5, 1.0, 1.5]}, beta: {"values": [0.1, 0.2, 0.3]},
        gamma: {"values": [1.0, 2.0]}}, "zip": [[alpha, beta]]})
    assert r.status_code == 200, r.text

    job = client.post("/api/workflow/run", json={}).json()["job_id"]
    deadline = time.time() + 240
    while (status := client.get(f"/api/workflow/{job}/status").json())["state"] == "running":
        assert time.time() < deadline, "the workflow did not finish"
        time.sleep(0.2)
    assert status["state"] == "done", status
    data = np.load(out / "scan" / "sweep" / "sweep_results.npz", allow_pickle=True)
    points = {tuple(row) for row in data["points"].tolist()}
    names = list(data["parameters"])
    # 3 zipped points times gamma's 2, never alpha and beta out of step
    assert len(data["points"]) == 6 and not data["failed"].any()
    a, b = names.index(alpha), names.index(beta)
    assert {(p[a], p[b]) for p in points} == {(0.5, 0.1), (1.0, 0.2), (1.5, 0.3)}


def test_a_simulate_step_becomes_a_sweep_and_back_in_place(client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    sim, _ = _sweep_steps(client, model_id)
    # a key its form does not write stays (an arrow into it would too, but CA lets a step on
    # the target take none: it runs on every calibrated value)
    raw_path = study_workflow.workflow_path(str(work))
    raw = study_workflow.read_raw(raw_path)
    next(s for s in raw["steps"] if s["id"] == sim)["description"] = "the protocol"
    study_workflow._write_raw(raw_path, raw)
    old = _steps(work)[sim]
    order = list(_steps(work))

    r = client.post("/api/workflow/sweep", json={
        "step_id": sim, "parameters": {f"{MODULE}/gamma": {"values": [1.0, 2.0]}}})
    assert r.status_code == 200, r.text
    step = _steps(work)[sim]
    assert step["kind"] == "sweep" and "simulate" not in step
    assert step["sweep"]["outputs"] == old["simulate"]["outputs"]
    assert step["obs_data"] == old["obs_data"] and step["description"] == "the protocol"
    assert list(_steps(work)) == order
    assert r.json()["layout"]["positions"][sim] == {"col": 3, "row": 1.0}

    r = client.post("/api/workflow/sweep", json={"step_id": sim})
    assert r.status_code == 200, r.text
    step = _steps(work)[sim]
    assert step["kind"] == "simulate" and "sweep" not in step
    assert step["simulate"] == old["simulate"] and step["description"] == "the protocol"


def test_an_edit_names_one_step_of_a_kind_its_form_makes(client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    sim, _ = _sweep_steps(client, model_id)
    draft = _draft(client)
    before = _steps(work)
    for body in ({"model_id": model_id}, {"draft": draft, "step_id": sim, "model_id": model_id}):
        r = client.post("/api/workflow/sweep", json=body)
        assert r.status_code == 422 and "step_id" in r.json()["detail"], body
    r = client.post("/api/workflow/sweep", json={"step_id": "calibration-1"})
    assert r.status_code == 422 and "calibration step" in r.json()["detail"]
    r = client.post("/api/workflow/sweep", json={"step_id": "nowhere"})
    assert r.status_code == 422 and "no step 'nowhere'" in r.json()["detail"]
    figure = {"function": "figures/standard_figures.py:best_fit",
              "inputs": {"fit": {"kind": "best_fit", "step": "calibration-1"}}}
    for body in ({**figure}, {**figure, "draft": draft, "step_id": sim}):
        r = client.post("/api/workflow/figure_step", json=body)
        assert r.status_code == 422 and "step_id" in r.json()["detail"], body
    r = client.post("/api/workflow/figure_step", json={**figure, "step_id": sim})
    assert r.status_code == 422 and "simulate step" in r.json()["detail"]
    r = client.post("/api/workflow/figure_step", json={**figure, "step_id": "nowhere"})
    assert r.status_code == 422 and "no step 'nowhere'" in r.json()["detail"]
    assert _steps(work) == before


def test_a_figure_step_is_edited_in_place_by_its_form(client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    r = client.post("/api/workflow/draft", json={"action": "figure"})
    if "figure" not in r.json()["step_kinds"]:
        pytest.skip("this CA has no figure step (CA #705)")
    fig = r.json()["draft"]
    sim, _ = _sweep_steps(client, model_id)
    here = _workflow_dir(work)
    (here / "figures").mkdir()
    (here / "figures" / "mine.py").write_text(
        "def draw(fit, out_dir):\n    return []\n\n\ndef main(argv=None):\n    pass\n")
    r = client.post("/api/workflow/figure_step", json={
        "draft": fig, "function": "figures/standard_figures.py:best_fit",
        "inputs": {"fit": {"kind": "best_fit", "step": "calibration-1"}},
        "description": "the fit"})
    assert r.status_code == 200, r.text
    client.post("/api/workflow/position", json={"node": fig, "col": 4, "row": 2})
    order = list(_steps(work))
    others = {k: v for k, v in _steps(work).items() if k != fig}
    digest = _digest(work, fig)

    # CA refuses what it would refuse for a new one, and the step stays as it was
    r = client.post("/api/workflow/figure_step", json={
        "step_id": fig, "function": "figures/standard_figures.py:best_fit",
        "inputs": {"fit": {"kind": "sensitivity", "step": "calibration-1"}}})
    assert r.status_code == 422
    assert _steps(work)[fig]["inputs"] == {"fit": {"best_fit": "calibration-1"}}

    r = client.post("/api/workflow/figure_step", json={
        "step_id": fig, "function": "figures/mine.py:draw",
        "inputs": {"fit": {"kind": "values", "step": "calibration-1"}}})
    assert r.status_code == 200, r.text
    assert _steps(work)[fig] == {"id": fig, "kind": "figure", "function": "figures/mine.py:draw",
                                 "inputs": {"fit": {"values": "calibration-1"}}}
    assert list(_steps(work)) == order
    assert {k: v for k, v in _steps(work).items() if k != fig} == others
    assert r.json()["layout"]["positions"][fig] == {"col": 4, "row": 2.0}
    assert _digest(work, fig) != digest


def _new_workflow(client, model_id, work) -> dict:
    r = client.post("/api/workflow/new", json={"model_id": model_id,
                                               "config_outputs_dir": str(work)})
    assert r.status_code == 200, r.text
    return r.json()


def test_a_new_workflow_takes_boxes_before_any_run_and_its_first_run_makes_a_step(
        client, fake_runs, tmp_path):
    """#512: New workflow, then New step, with nothing run yet. The workflow file is written
    with no steps, its chart takes boxes and arrows, and the run that makes the first box a
    step makes it a workflow CA accepts."""
    work = tmp_path / "w"
    model_id = _setup(client)

    described = _new_workflow(client, model_id, work)
    assert described["loaded"] and described["empty"]
    assert described["workflow"]["steps"] == []
    assert "plan_error" not in described
    listed = client.get("/api/workflow/list", params={"config_outputs_dir": str(work)}).json()
    assert [(w["name"], w["steps"]) for w in listed["workflows"]] == [("study", [])]
    assert listed["open"] == described["path"]
    # the target names the study's model, relative to the workflow file
    target = described["workflow"]["target"]["cellml_model_path"]
    assert not Path(target).is_absolute()
    assert (Path(described["path"]).parent / target).is_file()

    first, second = _draft(client), _draft(client)
    assert client.post("/api/workflow/position",
                       json={"node": second, "col": 2, "row": 0}).status_code == 200
    assert _link(client, first, second, "fixed_from").status_code == 200

    status = _calibrate(client, model_id, work,
                        workflow_target={"mode": "new_step", "draft": first})
    assert status["state"] == "done", status["lines"]
    steps = _steps(work)
    assert list(steps) == ["calibration-1"]
    assert Path(study_workflow.workflow_path(str(work))) == Path(described["path"])
    described = client.get("/api/workflow").json()
    assert "empty" not in described and "plan_error" not in described
    # the arrow waits on the other box until it is a step too
    assert described["layout"]["drafts"] == [{"id": second}]
    assert described["layout"]["links"] == [
        {"source": "calibration-1", "target": second, "key": "fixed_from"}]


def test_a_new_workflows_first_step_can_be_a_sweep_made_from_its_form(
        client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    _new_workflow(client, model_id, work)
    r = client.post("/api/workflow/draft", json={"col": 1, "row": 0, "on_target": True})
    assert r.status_code == 200, r.text
    draft = r.json()["draft"]
    r = client.post("/api/workflow/sweep", json={
        "draft": draft, "model_id": model_id, "outputs": [f"{MODULE}/x"],
        "parameters": {f"{MODULE}/alpha": {"values": [1.0, 2.0]}}, "design": "one_at_a_time"})
    assert r.status_code == 200, r.text
    assert _steps(work)[draft]["kind"] == "sweep"
    assert "empty" not in r.json()


def test_a_new_workflow_needs_a_working_dir(client, fake_runs):
    model_id = _setup(client)
    r = client.post("/api/workflow/new", json={"model_id": model_id})
    assert r.status_code == 422
    assert "working dir" in r.json()["detail"]


def test_a_stage_column_takes_a_name_that_moves_with_a_new_stage_before_it(
        client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"

    r = client.post("/api/workflow/column", json={"col": 0, "name": "  first   fits "})
    assert r.status_code == 200, r.text
    assert r.json()["layout"]["columns"] == {"0": "first fits"}
    assert client.post("/api/workflow/column", json={"col": 2, "name": "later"}).status_code == 200

    # a new stage at column 1: the name of column 2 moves on, column 0's stays
    r = client.post("/api/workflow/column/shift", json={"from_col": 1})
    assert r.json()["layout"]["columns"] == {"0": "first fits", "3": "later"}

    # an empty name gives the column its own back
    r = client.post("/api/workflow/column", json={"col": 0, "name": ""})
    assert r.json()["layout"]["columns"] == {"3": "later"}
    r = client.post("/api/workflow/column", json={"col": 0, "name": "x" * 61})
    assert r.status_code == 422


def _origin_box(described, name):
    return next((b["id"] for b in (described.get("value_origins") or {}).get("boxes") or []
                 if any(v["name"] == name for v in b["values"])), None)


def _with_origins(client):
    described = client.get("/api/workflow").json()
    if not (described.get("value_origins") or {}).get("boxes"):
        pytest.skip("this libcuflynx's plan has no target_values")
    return described


def test_a_value_set_by_hand_in_its_origin_box_gives_a_cellml_target_its_parameters(
        client, fake_runs, tmp_path):
    """#517: the target's values are editable for a CellML target with no parameters file. The
    first edit gives it data/target_parameters.json, and every step on that model names it
    (CA needs one model throughout); a later run's step takes it too."""
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    described = _with_origins(client)
    assert described["value_origins"]["editable"]

    name = f"{MODULE}/delta"
    r = client.post("/api/workflow/value_origin", json={
        "name": name, "origin": "set_by_hand", "reason": "a round number", "value": 0.25})
    assert r.status_code == 200, r.text
    assert "plan_error" not in r.json(), r.json().get("plan_error")
    assert _origin_box(r.json(), name) == "set_by_hand"
    row = next(v for b in r.json()["value_origins"]["boxes"] for v in b["values"] if v["name"] == name)
    assert float(row["value"]) == 0.25
    wf = _workflow(work)
    assert wf["target"]["parameters"] == "data/target_parameters.json"
    for step in wf["steps"]:
        if (step.get("model") or {}).get("cellml_model_path"):
            assert step["model"]["parameters"] == "data/target_parameters.json"

    status = _calibrate(client, model_id, work, workflow_target=NEW_STEP)
    assert status["state"] == "done", status["lines"]
    described = client.get("/api/workflow").json()
    assert "plan_error" not in described, described.get("plan_error")
    assert len([s for s in _workflow(work)["steps"] if (s.get("kind") or "calibration") == "calibration"]) == 2


def test_a_value_is_sent_to_be_calibrated_from_its_origin_box(client, fake_runs, tmp_path):
    """#517: Calibrate it adds the value, with its bounds, to a calibration step's
    params_for_id (a copy of its own), or makes a new calibration step of it."""
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    _with_origins(client)
    name = f"{MODULE}/u_alpha"

    r = client.post("/api/workflow/calibrate_value",
                    json={"name": name, "min": 2.0, "max": 1.0, "step": "calibration-1"})
    assert r.status_code == 422 and "lower bound" in r.json()["detail"]
    r = client.post("/api/workflow/calibrate_value",
                    json={"name": name, "min": 0.1, "max": 2.0, "step": "calibration-1"})
    assert r.status_code == 200, r.text
    assert "plan_error" not in r.json(), r.json().get("plan_error")
    step = _steps(work)["calibration-1"]
    assert step["params_for_id"] == "data/calibration-1_params_for_id.json"
    doc = json.loads((_workflow_dir(work) / step["params_for_id"]).read_text())
    assert {"targets": [name], "min": 0.1, "max": 2.0} in doc["params"]
    assert _origin_box(r.json(), name) == "to_calibrate"
    r = client.post("/api/workflow/calibrate_value",
                    json={"name": name, "min": 0.1, "max": 2.0, "step": "calibration-1"})
    assert r.status_code == 422 and "already calibrates" in r.json()["detail"]

    # a new calibration step on the study's obs_data, with only that value
    other = f"{MODULE}/u_gamma"
    r = client.post("/api/workflow/calibrate_value",
                    json={"name": other, "min": 0.5, "max": 5.0, "model_id": model_id})
    assert r.status_code == 200, r.text
    new = _steps(work)["calibration-2"]
    assert (_workflow_dir(work) / new["obs_data"]).is_file()
    doc = json.loads((_workflow_dir(work) / new["params_for_id"]).read_text())
    assert doc["params"] == [{"targets": [other], "min": 0.5, "max": 5.0}]
    assert _origin_box(r.json(), other) == "to_calibrate"


def test_a_refused_calibrate_it_leaves_no_files_behind(client, fake_runs, tmp_path, monkeypatch):
    """#555: when CA refuses Calibrate it, the params_for_id it wrote is put back as it was,
    and a new step's params_for_id and obs_data copy are removed."""
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    _with_origins(client)
    r = client.post("/api/workflow/calibrate_value", json={
        "name": f"{MODULE}/u_alpha", "min": 0.1, "max": 2.0, "step": "calibration-1"})
    assert r.status_code == 200, r.text
    data = _workflow_dir(work) / "data"
    kept = data / "calibration-1_params_for_id.json"
    old = kept.read_bytes()
    files = sorted(p.name for p in data.iterdir())
    before = _steps(work)

    def refuse(raw, path):
        raise study_workflow.StudyWorkflowError("CA's reason for refusing it")

    monkeypatch.setattr(study_workflow, "_checked", refuse)
    r = client.post("/api/workflow/calibrate_value", json={
        "name": f"{MODULE}/u_beta", "min": 0.1, "max": 2.0, "step": "calibration-1"})
    assert r.status_code == 422 and r.json()["detail"] == "CA's reason for refusing it"
    assert kept.read_bytes() == old
    r = client.post("/api/workflow/calibrate_value", json={
        "name": f"{MODULE}/u_gamma", "min": 0.5, "max": 5.0, "model_id": model_id})
    assert r.status_code == 422
    assert sorted(p.name for p in data.iterdir()) == files
    assert _steps(work) == before


def _plans_counted(monkeypatch):
    """A list that gets one entry each time CA plans the workflow."""
    import workflow_manager

    plans, call = [], workflow_manager._ca_call

    def counted(fn, *args, **kwargs):
        if fn == "plan_workflow":
            plans.append(fn)
        return call(fn, *args, **kwargs)

    monkeypatch.setattr(workflow_manager, "_ca_call", counted)
    return plans


def test_several_values_get_one_origin_in_one_edit(client, fake_runs, tmp_path, monkeypatch):
    """#554: ticked values are recorded as one edit: CA plans the workflow as often for three
    values as for one, and a value it refuses is named, with nothing written."""
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    _with_origins(client)
    plans = _plans_counted(monkeypatch)
    one = {"origin": "set_by_hand", "reason": "a round number"}
    r = client.post("/api/workflow/values", json={"values": [{"name": f"{MODULE}/alpha"}], **one})
    assert r.status_code == 200, r.text
    for_one, plans[:] = len(plans), []
    names = [f"{MODULE}/beta", f"{MODULE}/gamma", f"{MODULE}/delta"]
    r = client.post("/api/workflow/values",
                    json={"values": [{"name": n} for n in names], **one})
    assert r.status_code == 200, r.text
    assert "plan_error" not in r.json(), r.json().get("plan_error")
    assert for_one and len(plans) == for_one
    assert all(_origin_box(r.json(), n) == "set_by_hand" for n in names)

    target = _workflow_dir(work) / _workflow(work)["target"]["parameters"]
    old = target.read_bytes()
    r = client.post("/api/workflow/values", json={
        "values": [{"name": f"{MODULE}/alpha"}, {"name": "no_such/value"}], "origin": "measured"})
    assert r.status_code == 422 and "no_such/value" in r.json()["detail"]
    assert target.read_bytes() == old


def test_several_values_are_calibrated_with_one_check(client, fake_runs, tmp_path, monkeypatch):
    """#554: ticked values sent to be calibrated go into one new step, checked by CA once."""
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    _with_origins(client)
    checks, check = [], study_workflow._checked

    def counted(raw, path):
        checks.append(path)
        return check(raw, path)

    monkeypatch.setattr(study_workflow, "_checked", counted)
    values = [{"name": f"{MODULE}/u_alpha", "min": 0.1, "max": 2.0},
              {"name": f"{MODULE}/u_gamma", "min": 0.5, "max": 5.0}]
    r = client.post("/api/workflow/values",
                    json={"values": values, "calibrate": True, "model_id": model_id})
    assert r.status_code == 200, r.text
    assert len(checks) == 1
    doc = json.loads((_workflow_dir(work) / _steps(work)["calibration-2"]["params_for_id"]).read_text())
    assert doc["params"] == [{"targets": [v["name"]], "min": v["min"], "max": v["max"]} for v in values]
    r = client.post("/api/workflow/values", json={
        "values": [values[0], values[0]], "calibrate": True, "step": "calibration-1"})
    assert r.status_code == 422 and values[0]["name"] in r.json()["detail"]


def test_edit_settings_rewrites_a_set_step_and_a_reduction_in_place(client, fake_runs, tmp_path):
    """#517: a set step's and a reduction's forms edit the step they were opened on."""
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    draft = client.post("/api/workflow/draft", json={"action": "set"}).json()["draft"]
    entry = {"parameter": f"{MODULE}/gamma", "value": 1.5, "reason": "Smith 2001"}
    assert client.post("/api/workflow/set_values",
                       json={"draft": draft, "entries": [entry]}).status_code == 200
    r = client.post("/api/workflow/set_values", json={"step_id": draft, "entries": [
        {**entry, "value": 2.5, "reason": "Smith 2001, Table 3"}]})
    assert r.status_code == 200, r.text
    assert _steps(work)[draft]["set"] == [
        {"parameter": f"{MODULE}/gamma", "value": 2.5, "reason": "Smith 2001, Table 3"}]
    r = client.post("/api/workflow/set_values", json={"step_id": "calibration-1", "entries": [entry]})
    assert r.status_code == 422 and "calibration step" in r.json()["detail"]

    described = client.get("/api/workflow").json()
    if not described.get("manual_reduction"):
        return
    model = _steps(work)["calibration-1"].get("model") or described["workflow"]["target"]
    box = client.post("/api/workflow/draft", json={"model": model}).json()["draft"]
    assert client.post("/api/workflow/choose_parameters", json={
        "draft": box, "model_id": model_id, "parameters": [f"{MODULE}/alpha"],
        "reason": "only alpha"}).status_code == 200
    r = client.get(f"/api/workflow/reduction_candidates?step_id={box}")
    assert r.status_code == 200, r.text
    assert f"{MODULE}/beta" in [c["name"] for c in r.json()["candidates"]]
    r = client.post("/api/workflow/choose_parameters", json={
        "step_id": box, "model_id": model_id,
        "parameters": [f"{MODULE}/alpha", f"{MODULE}/beta"], "reason": "alpha and beta"})
    assert r.status_code == 200, r.text
    assert _steps(work)[box]["settings"]["param_reduction_options"] == {
        "method": "manual", "parameters": [f"{MODULE}/alpha", f"{MODULE}/beta"],
        "reason": "alpha and beta"}
