"""Setting steps up in the Workflow view without running them (``workflow_target.configure_only``).

A panel's run with ``configure_only`` builds and writes its step exactly as the run would,
and launches nothing: the step runs with the rest of the workflow (Run workflow). A point
the run would take from the previous best fit is the arrow drawn to the box instead.
"""
from __future__ import annotations

import pytest

from test_study_workflow import (  # noqa: F401  (fake_runs is a fixture)
    SLIDERS,
    _calibrate,
    _setup,
    _steps,
    fake_runs,
)
from test_workflow_editor import _draft, _link, _new_workflow


#: Each panel's run route.
ROUTES = {"calibration": "/api/calibration/run", "sensitivity": "/api/sensitivity/run",
          "uq": "/api/uq/run", "emulator": "/api/emulator/train"}


def _configure(client, kind, model_id, work, target, **settings):
    return client.post(ROUTES[kind], json={
        "model_id": model_id, "current_params": SLIDERS,
        "settings": {"config_outputs_dir": str(work),
                     "workflow_target": {**target, "configure_only": True}, **settings}})


def _box(draft):
    return {"mode": "new_step", "draft": draft}


CALIBRATION = {"param_id_method": "CMA-ES", "num_calls_to_function": 50}


def test_a_calibration_box_is_set_up_without_running(client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    _new_workflow(client, model_id, work)
    box = _draft(client)
    assert client.post("/api/workflow/position",
                       json={"node": box, "col": 1, "row": 0}).status_code == 200

    r = _configure(client, "calibration", model_id, work, _box(box), **CALIBRATION)
    assert r.status_code == 200, r.text
    assert r.json() == {"configured": ["calibration-1"]}
    assert fake_runs() == []                       # nothing ran
    step = _steps(work)["calibration-1"]
    assert step["obs_data"] and step["params_for_id"]
    assert step["settings"]["param_id_method"] == "CMA-ES"
    described = client.get("/api/workflow").json()
    assert described["layout"]["drafts"] == []     # the box is the step now, where it was
    assert described["layout"]["positions"]["calibration-1"] == {"col": 1, "row": 0.0}
    assert not described.get("plan_error") and described["problems"] == []


def test_every_kind_of_step_is_set_up_without_running(client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    _new_workflow(client, model_id, work)
    cal = _draft(client)
    assert _configure(client, "calibration", model_id, work, _box(cal),
                      **CALIBRATION).status_code == 200
    sobol = _draft(client)
    r = _configure(client, "sensitivity", model_id, work, _box(sobol), method="sobol",
                   num_samples=8)
    assert r.status_code == 200, r.text
    emu = _draft(client)
    r = _configure(client, "emulator", model_id, work, _box(emu))
    assert r.status_code == 200, r.text
    # UQ at the calibration's best fit: the arrow drawn to its box
    uq = _draft(client)
    assert _link(client, "calibration-1", uq, "result_from").status_code == 200
    r = _configure(client, "uq", model_id, work, _box(uq), method="mcmc", num_steps=10)
    assert r.status_code == 200, r.text
    assert fake_runs() == []
    steps = _steps(work)
    kinds = {s.get("kind", "calibration") for s in steps.values()}
    assert {"calibration", "sensitivity", "uq"} <= kinds
    made_uq = next(s for s in steps.values() if s.get("kind") == "uq")
    assert made_uq["result_from"] == "calibration-1"


def test_a_best_fit_point_is_an_arrow_when_set_up(client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    _new_workflow(client, model_id, work)
    first = _draft(client)
    assert _configure(client, "calibration", model_id, work, _box(first),
                      **CALIBRATION).status_code == 200
    second = _draft(client)
    r = _configure(client, "calibration", model_id, work, _box(second), start_from="best_fit",
                   **CALIBRATION)
    assert r.status_code == 422 and "draw an arrow" in r.json()["detail"]
    assert second in [d["id"] for d in client.get("/api/workflow").json()["layout"]["drafts"]]
    assert _link(client, "calibration-1", second, "start_from").status_code == 200
    r = _configure(client, "calibration", model_id, work, _box(second), start_from="best_fit",
                   **CALIBRATION)
    assert r.status_code == 200, r.text
    assert _steps(work)["calibration-2"]["start_from"] == "calibration-1"
    # UQ the same: refused with no arrow, though no calibration has run
    uq = _draft(client)
    r = _configure(client, "uq", model_id, work, _box(uq), method="mcmc")
    assert r.status_code == 422 and "draw an arrow" in r.json()["detail"]
    assert fake_runs() == []


def test_a_step_set_up_again_keeps_its_arrows(client, fake_runs, tmp_path):
    """The Configure dialog on an existing step rewrites it in place, nothing run: its drawn
    point stays, and an orange box's parameters stay the ones it fits."""
    work = tmp_path / "w"
    model_id = _setup(client)
    _new_workflow(client, model_id, work)
    first = _draft(client)
    assert _configure(client, "calibration", model_id, work, _box(first),
                      **CALIBRATION).status_code == 200
    described = client.get("/api/workflow").json()
    if not described.get("manual_reduction"):
        pytest.skip("this CA has no reduction chosen by hand (CA #686)")
    model = described["workflow"]["target"]
    keep = client.post("/api/workflow/draft", json={"model": model}).json()["draft"]
    r = client.post("/api/workflow/choose_parameters", json={
        "draft": keep, "model_id": model_id, "parameters": ["Lotka_Volterra_module/alpha"],
        "reason": "alpha only"})
    assert r.status_code == 200, r.text
    second = _draft(client)
    assert _link(client, "calibration-1", second, "start_from").status_code == 200
    assert _link(client, keep, second, "params_for_id_from").status_code == 200
    assert _configure(client, "calibration", model_id, work, _box(second), start_from="best_fit",
                      **CALIBRATION).status_code == 200
    made = next(s for s in _steps(work).values() if s.get("params_for_id_from") == keep)
    assert "params_for_id" not in made

    r = _configure(client, "calibration", model_id, work, {"mode": "edit", "step": made["id"]},
                   start_from="best_fit", param_id_method="CMA-ES", num_calls_to_function=99)
    assert r.status_code == 200, r.text
    again = _steps(work)[made["id"]]
    assert again["settings"]["optimiser_options"]["num_calls_to_function"] == 99
    assert again["start_from"] == "calibration-1"
    assert again["params_for_id_from"] == keep and "params_for_id" not in again
    assert fake_runs() == []


def test_a_run_from_a_panel_still_runs(client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    status = _calibrate(client, model_id, work)
    assert status["state"] == "done", status["lines"]
    assert len(fake_runs()) == 1


def test_a_step_of_a_module_array_workflow_opened_as_the_study_is_changed(
        client, fake_runs, tmp_path):
    """A step of a workflow whose target is a module array, opened as the study (a box
    opened in the chart, /api/workflow/view), is changed by its panel's run in that
    workflow: the run's model is the workflow's target, not the step's packed CellML, which
    no workflow is of (that run started a new workflow "study" with no such step)."""
    import json

    import main
    import study_workflow

    work = tmp_path / "w"
    folder = work / "workflow" / "arr"
    folder.mkdir(parents=True)
    for name in ("m_module_array.csv", "m_parameters.json", "obs.json", "p.json"):
        (work / name).write_text("{}")
    target = {"module_array": "../../m_module_array.csv", "parameters": "../../m_parameters.json"}
    path = folder / "calibration_workflow.json"
    path.write_text(json.dumps({"schema_version": 1, "workflow_name": "arr", "target": target,
        "steps": [{"id": "ga_fit", "model": target, "obs_data": "../../obs.json",
                   "params_for_id": "../../p.json", "settings": {
                       "param_id_method": "CMA-ES",
                       "optimiser_options": {"num_calls_to_function": 112}}}]}))
    model_id = _setup(client)
    main._models[model_id].study_model = study_workflow.resolved_model(target, str(folder))

    r = _configure(client, "calibration", model_id, work,
                   {"mode": "edit", "step": "ga_fit", "workflow": str(path)},
                   **{**CALIBRATION, "num_calls_to_function": 20})
    assert r.status_code == 200, r.text
    assert r.json() == {"configured": ["ga_fit"]}
    assert [w["name"] for w in study_workflow.list_workflows(str(work))] == ["arr"]
    (step,) = json.loads(path.read_text())["steps"]
    assert step["settings"]["optimiser_options"]["num_calls_to_function"] == 20
    assert study_workflow._model_file(step["model"], str(folder)) == str(work / "m_module_array.csv")


def test_a_step_opened_as_the_study_runs_on_the_workflows_own_target(tmp_path):
    import json

    import main

    folder = tmp_path / "workflow" / "x"
    folder.mkdir(parents=True)
    path = folder / "calibration_workflow.json"

    def own(target):
        path.write_text(json.dumps({"workflow_name": "x", "target": target, "steps": []}))
        return main._own_target(str(path))

    assert own({"cellml_model_path": "../../m.cellml"}) == (str(tmp_path / "m.cellml"), None)
    assert own({"module_array": "../../a.csv", "parameters": "../../p.json"}) == (
        None, {"module_array": str(tmp_path / "a.csv"), "parameters": str(tmp_path / "p.json")})
    assert own({"module_type": "i_K1", "version": "v1"}) == (None, None)
