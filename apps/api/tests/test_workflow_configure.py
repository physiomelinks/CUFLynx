"""Setting steps up in the Workflow view without running them (``workflow_target.configure_only``).

A panel's run with ``configure_only`` builds and writes its step exactly as the run would,
and launches nothing: the step runs with the rest of the workflow (Run workflow). A point
the run would take from the previous best fit is the arrow drawn to the box instead.
"""
from __future__ import annotations

import json
import os
import time

import pytest

import main
import study_workflow
from test_study_workflow import (  # noqa: F401  (fake_runs is a fixture)
    SLIDERS,
    _calibrate,
    _run,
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


def test_a_step_is_set_up_again_in_its_own_workflow_on_its_own_model(
        client, fake_runs, tmp_path):
    """#606: a step whose model is not the study's (a library module, a module array's
    target, a copy elsewhere) is set up again in the workflow and step the dialog names,
    keeping its own model, not matched to a workflow by the study's model."""
    import json
    import shutil

    from conftest import LV_MODEL_PATH
    from test_study_workflow import _workflow_dir

    work = tmp_path / "w"
    model_id = _setup(client)
    _new_workflow(client, model_id, work)
    assert _configure(client, "calibration", model_id, work, _box(_draft(client)),
                      **CALIBRATION).status_code == 200
    folder = _workflow_dir(work)
    path = folder / "calibration_workflow.json"
    shutil.copy(LV_MODEL_PATH, folder / "elsewhere.cellml")
    raw = json.loads(path.read_text())
    own = {"cellml_model_path": "elsewhere.cellml"}
    raw["target"] = own
    raw["steps"][0]["model"] = own
    path.write_text(json.dumps(raw))

    r = _configure(client, "calibration", model_id, work,
                   {"mode": "edit", "step": "calibration-1", "workflow": str(path)},
                   param_id_method="CMA-ES", num_calls_to_function=99)
    assert r.status_code == 200, r.text
    step = _steps(work)["calibration-1"]
    assert step["settings"]["optimiser_options"]["num_calls_to_function"] == 99
    assert step["model"] == own
    listed = client.get("/api/workflow/list", params={"config_outputs_dir": str(work)}).json()
    assert [w["name"] for w in listed["workflows"]] == ["study"]
    assert fake_runs() == []


def test_a_step_set_up_again_keeps_its_own_funcs(client, fake_runs, tmp_path):
    """A step changed from its tab keeps the operation funcs file it names, not the working
    dir's latest one, which may be another step's (#616)."""
    import json  # noqa: PLC0415

    work = tmp_path / "w"
    model_id = _setup(client)
    _new_workflow(client, model_id, work)
    assert _configure(client, "calibration", model_id, work, _box(_draft(client)),
                      **CALIBRATION).status_code == 200
    path = work / "workflow" / "study" / "calibration_workflow.json"
    (path.parent / "own_funcs.py").write_text("def own(x, series_output=False):\n    return x\n")
    raw = json.loads(path.read_text())
    step = next(s for s in raw["steps"] if s["id"] == "calibration-1")
    step.setdefault("settings", {})["operation_funcs_external_path"] = "own_funcs.py"
    path.write_text(json.dumps(raw, indent=2))

    r = _configure(client, "calibration", model_id, work, {"mode": "edit", "step": "calibration-1"},
                   **CALIBRATION)
    assert r.status_code == 200, r.text
    assert _steps(work)["calibration-1"]["settings"]["operation_funcs_external_path"] == "own_funcs.py"


def _committed_step(work):
    """A calibration step whose file sets what the Calibration panel does not show."""
    path = work / "workflow" / "study" / "calibration_workflow.json"
    raw = json.loads(path.read_text())
    step = next(s for s in raw["steps"] if s["id"] == "calibration-1")
    step["settings"]["optimiser_options"].update(seed=1, cost_type="gaussian_MLE",
                                                 max_patience=30)
    path.write_text(json.dumps(raw))
    return path


@pytest.mark.parametrize("configure_only", [True, False])
def test_a_run_of_an_open_step_keeps_the_settings_its_panel_does_not_show(
        client, fake_runs, tmp_path, configure_only):
    """Run only <step>: the step's cost type and seed decide what is fitted, so a run that
    dropped them would fit something else."""
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    path = _committed_step(work)
    settings = {"config_outputs_dir": str(work), "param_id_method": "CMA-ES",
                "num_calls_to_function": 70, "max_patience": None, "DEBUG": True,
                "workflow_target": {"mode": "edit", "step": "calibration-1",
                                    "workflow": str(path), "configure_only": configure_only}}
    payload = {"model_id": model_id, "current_params": SLIDERS, "settings": settings}
    if configure_only:
        r = client.post("/api/calibration/run", json=payload)
        assert r.status_code == 200, r.text
    else:
        assert _run(client, "calibration", payload)["state"] == "done"

    now = _steps(work)["calibration-1"]["settings"]
    # the panel's value, the step's own that it does not show, and one the user emptied
    assert now["optimiser_options"] == {"num_calls_to_function": 70, "seed": 1,
                                        "cost_type": "gaussian_MLE"}
    assert now["debug_optimiser_options"] == now["optimiser_options"]


@pytest.mark.parametrize("kind, block, settings", [
    ("sensitivity", "sa_options", {"method": "sobol", "num_samples": 8}),
    ("sensitivity", "sa_options", {"method": "local", "nominal": "model", "rel_step": 0.01}),
    ("emulator", "emulator_settings", {}),
])
def test_a_box_unticked_in_an_open_step_is_turned_off(client, fake_runs, tmp_path, kind, block,
                                                      settings):
    """The runners write ``include_prediction_items`` only when it is on: off, the step's own
    must not be kept in its place, while an option the panel does not show is."""
    work = tmp_path / "w"
    model_id = _setup(client)
    _new_workflow(client, model_id, work)
    assert _configure(client, kind, model_id, work, _box(_draft(client)),
                      include_prediction_items=True, **settings).status_code == 200
    (step,) = _steps(work)
    path = work / "workflow" / "study" / "calibration_workflow.json"
    raw = json.loads(path.read_text())
    raw["steps"][0]["settings"][block]["own"] = 3
    path.write_text(json.dumps(raw))
    assert _steps(work)[step]["settings"][block]["include_prediction_items"] is True

    r = _configure(client, kind, model_id, work,
                   {"mode": "edit", "step": step, "workflow": str(path)},
                   include_prediction_items=False, **settings)
    assert r.status_code == 200, r.text
    now = _steps(work)[step]["settings"][block]
    assert "include_prediction_items" not in now
    assert now["own"] == 3


def test_a_uq_step_keeps_its_own_cost(client, fake_runs, tmp_path):
    """The UQ panel does not show the cost, which decides the likelihood sampled: the step's
    own stays, in its options and on the obs_data it is given."""
    work = tmp_path / "w"
    model_id = _setup(client)
    _new_workflow(client, model_id, work)
    assert _configure(client, "calibration", model_id, work, _box(_draft(client)),
                      **CALIBRATION).status_code == 200
    box = _draft(client)
    _link(client, "calibration-1", box, "result_from")
    assert _configure(client, "uq", model_id, work, _box(box), method="mcmc",
                      num_steps=10).status_code == 200
    path = work / "workflow" / "study" / "calibration_workflow.json"
    raw = json.loads(path.read_text())
    uq = next(s for s in raw["steps"] if s.get("kind") == "uq")
    uq["settings"]["UQ_options"].update(cost_type="gaussian_MLE_robust", cost_convergence=0.01)
    path.write_text(json.dumps(raw))

    r = _configure(client, "uq", model_id, work,
                   {"mode": "edit", "step": uq["id"], "workflow": str(path)},
                   method="mcmc", num_steps=20)
    assert r.status_code == 200, r.text
    now = _steps(work)[uq["id"]]
    options = now["settings"]["UQ_options"]
    assert (options["num_steps"], options["cost_type"], options["cost_convergence"]) == (
        20, "gaussian_MLE_robust", 0.01)
    obs = json.loads((path.parent / now["obs_data"]).read_text())
    assert {i["cost_type"] for i in obs["data_items"]} == {"gaussian_MLE_robust"}


def test_a_run_from_a_step_tab_solves_as_the_tab_does(client, fake_runs, tmp_path):
    """The tab is simulated with its step's dt and solver_info: so is its run."""
    work = tmp_path / "w"
    model_id = _setup(client)
    main.engine.set_model_settings(model_id, dt=0.5, solver_info={"rtol": 1e-5})
    assert _calibrate(client, model_id, work)["state"] == "done"
    settings = _steps(work)["calibration-1"]["settings"]
    assert settings["dt"] == 0.5
    assert settings["solver_info"]["rtol"] == 1e-5


def test_kept_settings():
    old = {"solver": "CVODE", "dt": 0.5, "DEBUG": True, "debug_sa_options": {"x": 1},
           "cost_funcs_external_path": "gone.py", "note": 3,
           "sa_options": {"method": "sobol", "seed": 1}, "UQ_options": {"method": "mcmc", "a": 1}}
    new = {"dt": 0.1, "sa_options": {"method": "sobol", "num_samples": 8},
           "UQ_options": {"method": "laplace"}}
    assert study_workflow.kept_settings(old, new) == {
        "dt": 0.1, "note": 3, "sa_options": {"method": "sobol", "seed": 1, "num_samples": 8},
        "UQ_options": {"method": "laplace"}}


def _run_only(client, model_id, work, path, edited, app_solver=False, configure_only=True,
              **settings):
    """The Calibration panel's Run only <step>, saying which of its settings the user changed."""
    return client.post("/api/calibration/run", json={
        "model_id": model_id, "current_params": SLIDERS,
        "settings": {"config_outputs_dir": str(work), "param_id_method": "CMA-ES",
                     "num_calls_to_function": 70, "cost_convergence": 1e-4, "dt": 0.01,
                     **settings,
                     "workflow_target": {"mode": "edit", "step": "calibration-1",
                                         "workflow": str(path),
                                         "configure_only": configure_only,
                                         "edited": edited, "app_solver": app_solver}}})


def _inheriting_step(client, tmp_path):
    """A calibration step that inherits cost_convergence from its workflow, in a file indented
    by 2 spaces."""
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    path = work / "workflow" / "study" / "calibration_workflow.json"
    raw = json.loads(path.read_text())
    raw.setdefault("settings", {})["optimiser_options"] = {"cost_convergence": 1e-12}
    step = next(s for s in raw["steps"] if s["id"] == "calibration-1")
    step["settings"]["optimiser_options"] = {"num_calls_to_function": 70}
    path.write_text(json.dumps(raw, indent=2) + "\n")
    return model_id, work, path


def _windows_style(path):
    """The workflow file with a BOM, CRLF line endings and a µ written as itself."""
    raw = json.loads(path.read_text())
    raw["description"] = "concentrations in µM"
    text = json.dumps(raw, indent=2, ensure_ascii=False).replace("\n", "\r\n")
    path.write_bytes(("\ufeff" + text + "\r\n").encode("utf-8"))


def test_an_unchanged_run_only_leaves_a_windows_style_file_as_it_was(client, fake_runs, tmp_path):
    model_id, work, path = _inheriting_step(client, tmp_path)
    _windows_style(path)
    before = path.read_bytes()
    r = _run_only(client, model_id, work, path, [])
    assert r.status_code == 200, r.text
    assert path.read_bytes() == before


def test_an_edited_run_only_keeps_the_files_style(client, fake_runs, tmp_path):
    model_id, work, path = _inheriting_step(client, tmp_path)
    _windows_style(path)
    r = _run_only(client, model_id, work, path, ["num_calls_to_function"],
                  num_calls_to_function=90)
    assert r.status_code == 200, r.text
    data = path.read_bytes()
    assert data.startswith(b"\xef\xbb\xbf{\r\n  ")
    assert b"\n" not in data.replace(b"\r\n", b"")
    assert "µM" in data.decode("utf-8-sig")
    step = next(s for s in study_workflow.read_raw(str(path))["steps"] if s["id"] == "calibration-1")
    assert step["settings"]["optimiser_options"] == {"num_calls_to_function": 90}


def test_an_unchanged_run_only_leaves_the_workflow_file_as_it_was(client, fake_runs, tmp_path):
    """Run only <step> with nothing changed in the panel writes none of the panel's defaults
    (cost_convergence 1e-4 over the workflow's 1e-12) nor the app's solver settings into the
    step, and leaves the file byte for byte, indent included (T-2224)."""
    model_id, work, path = _inheriting_step(client, tmp_path)
    before = path.read_bytes()
    main.engine.solver_info = {**main.engine.solver_info}
    r = _run_only(client, model_id, work, path, [], app_solver=True)
    assert r.status_code == 200, r.text
    assert path.read_bytes() == before


def test_a_run_only_writes_only_what_the_user_changed(client, fake_runs, tmp_path):
    """An edited setting is the step's own, one set back to the workflow's is inherited again,
    and the app's solver setting the user chose is written; the file keeps its indent."""
    model_id, work, path = _inheriting_step(client, tmp_path)
    solver_before = _steps(work)["calibration-1"]["settings"]["solver_info"]
    main.engine.solver_info = {**main.engine.solver_info, "rtol": 1e-3}
    r = _run_only(client, model_id, work, path, ["num_calls_to_function"], app_solver=True,
                  num_calls_to_function=90)
    assert r.status_code == 200, r.text
    text = path.read_text()
    assert text.startswith('{\n  "')
    step = _steps(work)["calibration-1"]["settings"]
    assert step["optimiser_options"] == {"num_calls_to_function": 90}
    assert step["solver_info"] == {**solver_before, "rtol": 1e-3}

    r = _run_only(client, model_id, work, path, ["cost_convergence"], cost_convergence=1e-12)
    assert r.status_code == 200, r.text
    assert "cost_convergence" not in _steps(work)["calibration-1"]["settings"]["optimiser_options"]


def test_the_apps_solver_settings_skip_a_step_on_another_solver(client, fake_runs, tmp_path):
    """Settings' solver options belong to their solver: a step on another one keeps its
    solver_info (which that solver might refuse); the user is told, and the run's log says so
    (T-2224)."""
    model_id, work, path = _inheriting_step(client, tmp_path)
    raw = json.loads(path.read_text())
    step = next(s for s in raw["steps"] if s["id"] == "calibration-1")
    step["settings"]["solver"] = "casadi_integrator"
    path.write_text(json.dumps(raw, indent=2) + "\n")
    before, runs = path.read_bytes(), len(fake_runs())
    main.engine.solver_info = {**main.engine.solver_info, "rtol": 1e-3}
    # a Run only sets the step up first: that answer tells the user
    r = _run_only(client, model_id, work, path, [], app_solver=True)
    assert r.status_code == 200, r.text
    assert r.json()["notices"] == [
        f"Step calibration-1 runs with solver casadi_integrator, so the solver settings chosen "
        f"in Settings (for {main.engine.solver}) are not written to it."]
    assert "notices" not in _run_only(client, model_id, work, path, []).json()
    assert path.read_bytes() == before
    r = _run_only(client, model_id, work, path, [], app_solver=True, configure_only=False)
    assert r.status_code == 200, r.text
    assert path.read_bytes() == before
    deadline = time.time() + 60
    while len(fake_runs()) == runs and time.time() < deadline:
        time.sleep(0.05)
    log = " ".join(fake_runs()[-1]["log_preamble"])
    assert "runs with solver casadi_integrator" in log
    assert f"(for {main.engine.solver})" in log


def _uq_step(client, tmp_path):
    """A workflow with a calibration and an MCMC step at its best fit, whose cost type is the
    workflow's (``gaussian_MLE_robust``), as is that of every item of its obs_data."""
    work = tmp_path / "w"
    model_id = _setup(client)
    _new_workflow(client, model_id, work)
    assert _configure(client, "calibration", model_id, work, _box(_draft(client)),
                      **CALIBRATION).status_code == 200
    box = _draft(client)
    _link(client, "calibration-1", box, "result_from")
    assert _configure(client, "uq", model_id, work, _box(box), method="mcmc",
                      num_steps=10).status_code == 200
    path = work / "workflow" / "study" / "calibration_workflow.json"
    raw = json.loads(path.read_text())
    raw.setdefault("settings", {})["UQ_options"] = {"method": "mcmc",
                                                     "cost_type": "gaussian_MLE_robust"}
    uq = next(s for s in raw["steps"] if s.get("kind") == "uq")
    uq["settings"]["UQ_options"].pop("cost_type", None)
    path.write_text(json.dumps(raw, indent=2) + "\n")
    obs_path = path.parent / uq["obs_data"]
    obs = json.loads(obs_path.read_text())
    for item in obs["data_items"]:
        item["cost_type"] = "gaussian_MLE_robust"
    obs_path.write_text(json.dumps(obs))
    return model_id, work, path, uq


def _run_only_uq(client, model_id, work, path, uq, edited, **settings):
    return _configure(client, "uq", model_id, work,
                      {"mode": "edit", "step": uq["id"], "workflow": str(path),
                       "edited": edited}, method="mcmc", num_steps=10, **settings)


def test_an_unchanged_run_only_of_a_uq_step_keeps_its_workflows_cost(client, fake_runs, tmp_path):
    """The UQ panel does not show the cost type: the step's, inherited from the workflow,
    stays, and so does its obs_data, which already names it (T-2224)."""
    model_id, work, path, uq = _uq_step(client, tmp_path)
    before = path.read_bytes()
    r = _run_only_uq(client, model_id, work, path, uq, [])
    assert r.status_code == 200, r.text
    assert path.read_bytes() == before


def test_an_unchanged_run_only_keeps_a_uq_obs_data_without_cost_types(client, fake_runs, tmp_path):
    """Items without a cost type get the step's from libcuflynx: the obs_data stays."""
    model_id, work, path, uq = _uq_step(client, tmp_path)
    obs_path = path.parent / uq["obs_data"]
    obs = json.loads(obs_path.read_text())
    for item in obs["data_items"]:
        item.pop("cost_type")
    obs_path.write_text(json.dumps(obs))
    before = path.read_bytes()
    r = _run_only_uq(client, model_id, work, path, uq, [])
    assert r.status_code == 200, r.text
    assert path.read_bytes() == before


def test_kept_obs_data():
    new = {"data_items": [{"variable": "x", "cost_type": "gaussian_MLE"},
                          {"variable": "y", "cost_type": "gaussian_MLE"}]}
    old = {"data_items": [{"variable": "x"}, {"variable": "y", "cost_type": "gaussian_MLE"}]}
    assert study_workflow.kept_obs_data(old, new, {})
    # the items take the first cost type the step's options name
    assert not study_workflow.kept_obs_data(old, new, {"UQ_options": {"cost_type": "MSE"}})
    robust = {"UQ_options": {"cost_type": "gaussian_MLE_robust"}}
    assert not study_workflow.kept_obs_data(old, new, robust)
    assert study_workflow.kept_obs_data(old, new, {"DEBUG": True, **robust,
                                                   "debug_UQ_options": {"cost_type": "gaussian_MLE"}})
    # an item of another cost type, or another item, is another obs_data
    assert not study_workflow.kept_obs_data({"data_items": [{"variable": "x", "cost_type": "MSE"},
                                                            {"variable": "y"}]}, new, {})
    assert not study_workflow.kept_obs_data({"data_items": [{"variable": "x"}]}, new, {})


def test_the_apps_chosen_solver_settings_are_those_off_cas_defaults():
    from engine import default_solver_info
    defaults = default_solver_info(main.engine.solver)
    main.engine.solver_info = {**defaults, "rtol": 1e-3}
    assert main._chosen_solver_info() == {"rtol": 1e-3}


INHERITED = {"optimiser_options": {"cost_convergence": 1e-12, "num_calls_to_function": 6400},
             "solver_info": {"rtol": 1e-8}, "dt": 0.01}


@pytest.mark.parametrize("own, new, edited, expected", [
    # nothing edited: none of the panel's values are written
    ({"optimiser_options": {"num_calls_to_function": 6000}},
     {"optimiser_options": {"num_calls_to_function": 6000, "cost_convergence": 1e-4},
      "dt": 0.1, "sim_time": 5, "solver_info": {"MaximumStep": 0.001}},
     [], {"optimiser_options": {"num_calls_to_function": 6000}}),
    # an edited option in a block the step has not got yet
    ({}, {"sa_options": {"method": "sobol", "num_samples": 64, "seed": 1}}, ["num_samples"],
     {"sa_options": {"num_samples": 64}}),
    ({"UQ_options": {"method": "mcmc"}}, {"UQ_options": {"method": "mcmc", "num_steps": 20,
                                                          "num_walkers": 8}},
     ["num_steps"], {"UQ_options": {"method": "mcmc", "num_steps": 20}}),
    ({}, {"emulator_settings": {"num_train": 50, "kernel": "rbf"}}, ["kernel"],
     {"emulator_settings": {"kernel": "rbf"}}),
    # top-level settings
    ({}, {"dt": 0.1, "sim_time": 5}, ["sim_time"], {"sim_time": 5}),
    ({"dt": 0.1}, {"dt": 0.01}, ["dt"], {}),
    # set back to the workflow's: inherited again, and the block it emptied goes
    ({"optimiser_options": {"num_calls_to_function": 6000}},
     {"optimiser_options": {"num_calls_to_function": 6400}}, ["num_calls_to_function"], {}),
    # one the user cleared is removed
    ({"optimiser_options": {"num_calls_to_function": 6000, "max_patience": 9}},
     {"optimiser_options": {"num_calls_to_function": 6000}}, ["max_patience"],
     {"optimiser_options": {"num_calls_to_function": 6000}}),
    # the debug_ copy follows its block
    ({"DEBUG": True, "optimiser_options": {"seed": 1}, "debug_optimiser_options": {"seed": 1}},
     {"DEBUG": True, "optimiser_options": {"seed": 2}, "debug_optimiser_options": {"seed": 2}},
     ["seed"], {"DEBUG": True, "optimiser_options": {"seed": 2},
                "debug_optimiser_options": {"seed": 2}}),
    # a block's option named with its block is changed there only
    ({"ia_options": {"method": "Laplace", "own": 1}},
     {"ia_options": {"method": "Laplace", "sub_method": "b", "gradient_source": "fd"},
      "optimiser_options": {"sub_method": "c"}},
     ["ia_options.sub_method"], {"ia_options": {"method": "Laplace", "own": 1, "sub_method": "b"}}),
])
def test_own_settings(own, new, edited, expected):
    assert study_workflow.own_settings(INHERITED, own, new, edited) == expected


DEBUG_INHERITED = {**INHERITED, "DEBUG": True,
                   "debug_optimiser_options": {"num_calls_to_function": 24}}
DEBUG_RUN = {"DEBUG": True, "optimiser_options": {"num_calls_to_function": 60},
             "debug_optimiser_options": {"num_calls_to_function": 60}}


@pytest.mark.parametrize("inherited, own, new, edited, expected", [
    # DEBUG and its options in the workflow: the edited budget goes where DEBUG reads it
    (DEBUG_INHERITED, {}, DEBUG_RUN, ["num_calls_to_function"],
     {"optimiser_options": {"num_calls_to_function": 60},
      "debug_optimiser_options": {"num_calls_to_function": 60}}),
    # nothing edited: the step's own debug options stay, DEBUG its own or the workflow's
    (INHERITED, {"DEBUG": True, "debug_optimiser_options": {"num_calls_to_function": 5}},
     {**DEBUG_RUN, "optimiser_options": {"num_calls_to_function": 70},
      "debug_optimiser_options": {"num_calls_to_function": 70}}, [],
     {"DEBUG": True, "debug_optimiser_options": {"num_calls_to_function": 5}}),
    (DEBUG_INHERITED, {"debug_optimiser_options": {"num_calls_to_function": 5}}, DEBUG_RUN, [],
     {"debug_optimiser_options": {"num_calls_to_function": 5}}),
    # a run that writes no debug_ copy (a UQ step's): its block's edits go there too
    ({**INHERITED, "DEBUG": True, "debug_UQ_options": {"method": "mcmc", "num_steps": 10}}, {},
     {"DEBUG": True, "UQ_options": {"method": "mcmc", "num_steps": 25}}, ["num_steps"],
     {"UQ_options": {"num_steps": 25}, "debug_UQ_options": {"num_steps": 25}}),
    # no debug options to put the budget in: the block's own is what DEBUG runs
    ({**INHERITED, "DEBUG": True}, {}, DEBUG_RUN, ["num_calls_to_function"],
     {"optimiser_options": {"num_calls_to_function": 60}}),
])
def test_own_settings_under_debug(inherited, own, new, edited, expected):
    assert study_workflow.own_settings(inherited, own, new, edited) == expected


def test_own_settings_write_the_apps_solver_settings_only_where_they_differ():
    new = {"solver_info": {"rtol": 1e-8, "atol": 1e-6, "MaximumStep": 0.001}}
    assert study_workflow.own_settings(INHERITED, {}, new, [], {"rtol": 1e-8, "atol": 1e-6}) \
        == {"solver_info": {"atol": 1e-6}}
    assert study_workflow.own_settings(INHERITED, {}, new, []) == {}


def test_a_workflow_file_keeps_its_indent(tmp_path):
    assert study_workflow.file_indent('{\n  "a": 1\n}') == 2
    assert study_workflow.file_indent('{\n\t"a": 1\n}') == "\t"
    assert study_workflow.file_indent('{"a": 1}') == 1
    path = tmp_path / "w.json"
    path.write_text('{\n    "a": 1\n}\n')
    study_workflow._write_raw(str(path), {"a": 2})
    assert path.read_text() == '{\n    "a": 2\n}\n'


def test_a_workflow_file_keeps_its_line_endings_bom_and_characters(tmp_path):
    path = tmp_path / "w.json"
    path.write_bytes('\ufeff{\r\n  "unit": "µM"\r\n}\r\n'.encode("utf-8"))
    assert study_workflow.file_style(path.read_bytes()) == {
        "indent": 2, "newline": "\r\n", "bom": "\ufeff", "ascii": False}
    study_workflow._write_raw(str(path), {"unit": "µM", "a": 1})
    assert path.read_bytes() == '\ufeff{\r\n  "unit": "µM",\r\n  "a": 1\r\n}\r\n'.encode()
    # a file that escapes its characters, or a new one, goes on escaping them
    assert study_workflow.file_style(b'{"unit": "\\u00b5M"}')["ascii"] is True
    assert study_workflow.file_style(b"") == {"indent": 1, "newline": "\n", "bom": "",
                                               "ascii": True}


def test_files_of_the_same_json_are_the_same_content(tmp_path):
    (tmp_path / "a.json").write_text('{"x": [1, 2]}')
    (tmp_path / "b.json").write_text('{\n "x": [1, 2]\n}')
    (tmp_path / "c.json").write_text('{"x": [1]}')
    assert study_workflow.same_file_content(str(tmp_path), "a.json", "b.json")
    assert not study_workflow.same_file_content(str(tmp_path), "a.json", "c.json")
    assert not study_workflow.same_file_content(str(tmp_path), "a.json", "gone.json")


@pytest.mark.skipif(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
                    reason="needs POSIX permissions and a non-root user")
@pytest.mark.parametrize("style", ["cuflynx", "windows", "link"])
def test_run_only_on_a_read_only_workflow_runs_only_when_it_leaves_the_file_as_it_was(
        client, fake_runs, tmp_path, style):
    """A read-only workflow file runs a step that changes nothing in it, also in another
    style or opened through a symbolic link, and is never written to (same inode, times and
    bytes; the link stays a link); a run that would change it is refused with a message
    naming it, and nothing is left behind (#813)."""
    model_id, work, path = _inheriting_step(client, tmp_path)
    if style == "windows":
        _windows_style(path)
    real = path
    if style == "link":
        real = path.with_name("kept_workflow.json")
        path.rename(real)
        path.symlink_to(real.name)
    before, files = path.read_bytes(), sorted(p.name for p in path.parent.rglob("*"))
    real.chmod(0o444)

    def untouched():
        now = os.stat(real)
        return (path.read_bytes() == before and now.st_mode & 0o777 == 0o444
                and path.is_symlink() == (style == "link")
                and (now.st_ino, now.st_mtime_ns, now.st_ctime_ns) == (
                    stat.st_ino, stat.st_mtime_ns, stat.st_ctime_ns))

    stat = os.stat(real)
    try:
        r = _run_only(client, model_id, work, path, ["num_calls_to_function"],
                      num_calls_to_function=90)
        assert r.status_code == 422, r.text
        assert "read-only" in r.json()["detail"] and str(path) in r.json()["detail"]
        assert untouched()
        assert sorted(p.name for p in path.parent.rglob("*")) == files

        r = _run_only(client, model_id, work, path, [])
        assert r.status_code == 200, r.text
        assert untouched()
    finally:
        real.chmod(0o644)


@pytest.mark.skipif(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
                    reason="needs POSIX permissions and a non-root user")
@pytest.mark.parametrize("edited", [["num_calls_to_function"], []])
def test_run_only_on_a_read_only_workflow_in_a_read_only_folder_is_refused(
        client, fake_runs, tmp_path, edited):
    """A read-only workflow file in a read-only folder, where nothing can be written beside
    it, refuses a run with a message naming the folder, changed or not (#813)."""
    model_id, work, path = _inheriting_step(client, tmp_path)
    before, files = path.read_bytes(), sorted(p.name for p in path.parent.rglob("*"))
    path.chmod(0o444)
    path.parent.chmod(0o555)
    try:
        r = _run_only(client, model_id, work, path, edited, num_calls_to_function=90)
        assert r.status_code == 422, r.text
        detail = r.json()["detail"]
        assert "read-only" in detail and f"folder {path.parent}" in detail
        assert path.read_bytes() == before and path.stat().st_mode & 0o777 == 0o444
        assert sorted(p.name for p in path.parent.rglob("*")) == files
    finally:
        path.parent.chmod(0o755)
        path.chmod(0o644)
