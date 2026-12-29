"""Setting steps up in the Workflow view without running them (``workflow_target.configure_only``).

A panel's run with ``configure_only`` builds and writes its step exactly as the run would,
and launches nothing: the step runs with the rest of the workflow (Run workflow). A point
the run would take from the previous best fit is the arrow drawn to the box instead.
"""
from __future__ import annotations

import json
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
from conftest import LV_OBS_DATA_PATH, LV_PARAMS_CSV_PATH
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


def test_a_new_step_takes_no_solve_from_the_tabs_settings(client, fake_runs, tmp_path):
    """The dt and solver_info a tab is simulated with live are not written into the step its
    run makes: it runs with the workflow's (Q-0777)."""
    work = tmp_path / "w"
    model_id = _setup(client)
    main.engine.set_model_settings(model_id, dt=0.5, solver_info={"rtol": 1e-5})
    assert _calibrate(client, model_id, work)["state"] == "done"
    settings = _steps(work)["calibration-1"]["settings"]
    assert not {"solver", "solver_info", "dt"} & set(settings)


def test_kept_settings():
    old = {"solver": "CVODE", "dt": 0.5, "DEBUG": True, "debug_sa_options": {"x": 1},
           "cost_funcs_external_path": "gone.py", "note": 3,
           "sa_options": {"method": "sobol", "seed": 1}, "UQ_options": {"method": "mcmc", "a": 1}}
    new = {"dt": 0.1, "sa_options": {"method": "sobol", "num_samples": 8},
           "UQ_options": {"method": "laplace"}}
    assert study_workflow.kept_settings(old, new) == {
        "dt": 0.1, "note": 3, "sa_options": {"method": "sobol", "seed": 1, "num_samples": 8},
        "UQ_options": {"method": "laplace"}}


def _run_only(client, model_id, work, path, edited, configure_only=True, **settings):
    """The Calibration panel's Run only <step>, saying which of its settings the user changed
    (``edited`` None: an older client's, which says nothing of it)."""
    target = {"mode": "edit", "step": "calibration-1", "workflow": str(path),
              "configure_only": configure_only}
    if edited is not None:
        target["edited"] = edited
    return client.post("/api/calibration/run", json={
        "model_id": model_id, "current_params": SLIDERS,
        "settings": {"config_outputs_dir": str(work), "param_id_method": "CMA-ES",
                     "num_calls_to_function": 70, "cost_convergence": 1e-4, "dt": 0.01,
                     **settings, "workflow_target": target}})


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
    main.engine.solver_info = {**main.engine.solver_info, "rtol": 1e-3}
    r = _run_only(client, model_id, work, path, [])
    assert r.status_code == 200, r.text
    assert path.read_bytes() == before


def _own_solver(path):
    """Gives calibration-1 its own solver, solver_info and dt in the workflow file."""
    raw = json.loads(path.read_text())
    step = next(s for s in raw["steps"] if s["id"] == "calibration-1")
    step["settings"].update(solver="CVODE_myokit", solver_info={"rtol": 1e-6}, dt=0.5)
    path.write_text(json.dumps(raw, indent=2) + "\n")


def test_a_run_only_writes_only_what_the_user_changed(client, fake_runs, tmp_path):
    """An edited setting is the step's own, one set back to the workflow's is inherited again,
    and the app's solver settings are never written: the step keeps its own (Q-0777); the file
    keeps its indent."""
    model_id, work, path = _inheriting_step(client, tmp_path)
    _own_solver(path)
    main.engine.solver_info = {**main.engine.solver_info, "rtol": 1e-3}
    r = _run_only(client, model_id, work, path, ["num_calls_to_function"],
                  num_calls_to_function=90)
    assert r.status_code == 200, r.text
    text = path.read_text()
    assert text.startswith('{\n  "')
    step = _steps(work)["calibration-1"]["settings"]
    assert step["optimiser_options"] == {"num_calls_to_function": 90}
    assert (step["solver"], step["solver_info"], step["dt"]) == ("CVODE_myokit", {"rtol": 1e-6}, 0.5)
    assert "notices" not in r.json()

    r = _run_only(client, model_id, work, path, ["cost_convergence"], cost_convergence=1e-12)
    assert r.status_code == 200, r.text
    assert "cost_convergence" not in _steps(work)["calibration-1"]["settings"]["optimiser_options"]


def test_the_apps_solver_settings_are_never_written_into_a_step(client, fake_runs, tmp_path):
    """A new step gets no solver, solver_info or dt from the app's Settings, and a run that
    rewrites a step's settings in full (no ``edited``) keeps the step's own (Q-0777)."""
    main.engine.solver_info = {**main.engine.solver_info, "rtol": 1e-3}
    model_id, work, path = _inheriting_step(client, tmp_path)
    step = _steps(work)["calibration-1"]["settings"]
    assert not {"solver", "solver_info", "dt"} & set(step)
    _own_solver(path)
    r = _run_only(client, model_id, work, path, None, num_calls_to_function=90)
    assert r.status_code == 200, r.text
    step = _steps(work)["calibration-1"]["settings"]
    assert step["optimiser_options"]["num_calls_to_function"] == 90
    assert (step["solver"], step["solver_info"], step["dt"]) == ("CVODE_myokit", {"rtol": 1e-6}, 0.5)


def test_a_default_run_keeps_the_steps_own_solve(client, fake_runs, tmp_path):
    """A panel's ordinary Run (no workflow_target) that changes the last calibration step keeps
    its own solver, solver_info and dt, and writes none of Settings' (Q-0777)."""
    model_id, work, path = _inheriting_step(client, tmp_path)
    _own_solver(path)
    main.engine.solver_info = {**main.engine.solver_info, "MaximumStep": 0.001}
    assert _calibrate(client, model_id, work, num_calls_to_function=60)["state"] == "done"
    step = _steps(work)["calibration-1"]["settings"]
    assert step["optimiser_options"]["num_calls_to_function"] == 60
    assert (step["solver"], step["solver_info"], step["dt"]) == ("CVODE_myokit", {"rtol": 1e-6}, 0.5)


SOLVERS = {"cellml": ["CVODE_myokit"], "casadi_python": ["casadi_integrator"]}


def test_a_new_model_type_drops_a_solver_that_does_not_suit_it(client, fake_runs, tmp_path,
                                                               monkeypatch):
    """A run that changes a step's model_type (Settings' backend) drops the step's own solver
    and solver_info, which belong to the old one, keeps its dt, and says so; and back."""
    model_id, work, path = _inheriting_step(client, tmp_path)
    _own_solver(path)
    monkeypatch.setattr(main, "get_solver_options", lambda: {"solvers_by_format": SOLVERS})
    monkeypatch.setattr(main.engine, "model_type", "casadi_python")
    r = _run_only(client, model_id, work, path, None)
    assert r.status_code == 200, r.text
    step = _steps(work)["calibration-1"]["settings"]
    assert step["model_type"] == "casadi_python"
    assert not {"solver", "solver_info"} & set(step) and step["dt"] == 0.5
    assert r.json()["notices"] == [
        "Step calibration-1 runs as casadi_python now (it ran as cellml), so its own solver "
        "CVODE_myokit and solver options were dropped: they belong to cellml. It runs with "
        "libcuflynx's default solver for casadi_python."]
    # back, with a casadi solver of its own: dropped again
    raw = json.loads(path.read_text())
    own = next(s for s in raw["steps"] if s["id"] == "calibration-1")["settings"]
    own.update(solver="casadi_integrator", solver_info={"method": "cvodes"})
    path.write_text(json.dumps(raw, indent=2) + "\n")
    monkeypatch.setattr(main.engine, "model_type", "cellml")
    r = _run_only(client, model_id, work, path, None)
    step = _steps(work)["calibration-1"]["settings"]
    assert step["model_type"] == "cellml" and not {"solver", "solver_info"} & set(step)
    assert "its own solver casadi_integrator and solver options were dropped" in r.json()["notices"][0]


OPTIONS = {"solvers_by_format": SOLVERS,
           "default_solver_by_format": {"cellml": "CVODE_myokit",
                                        "casadi_python": "casadi_integrator"}}


def _workflow_solver(path, solver="CVODE_myokit"):
    """The workflow's own settings name ``solver`` and a dt for every step."""
    raw = json.loads(path.read_text())
    raw["settings"] = {**raw.get("settings", {}), "solver": solver, "dt": 0.02}
    path.write_text(json.dumps(raw, indent=2) + "\n")


@pytest.mark.parametrize("case", ["new step", "changed step", "changed step with its own solver"])
def test_a_step_its_workflows_solver_cannot_run_gets_the_default_for_its_model_type(
        client, fake_runs, tmp_path, monkeypatch, case):
    """The workflow names CVODE_myokit and the app is on casadi_python: a step this run adds or
    changes gets libcuflynx's default for casadi_python (and nothing else of the solve), or
    CA refuses it; the notice says so."""
    model_id, work, path = _inheriting_step(client, tmp_path)
    if case.endswith("own solver"):
        _own_solver(path)
    _workflow_solver(path)
    monkeypatch.setattr(main, "get_solver_options", lambda: OPTIONS)
    monkeypatch.setattr(main.engine, "model_type", "casadi_python")
    if case == "new step":
        r = _configure(client, "calibration", model_id, work,
                       {"mode": "new_step", "workflow": str(path)},
                       param_id_method="CMA-ES", num_calls_to_function=20)
        step_id = r.json()["configured"][-1]
    else:
        r = _run_only(client, model_id, work, path, None)
        step_id = "calibration-1"
    assert r.status_code == 200, r.text
    step = _steps(work)[step_id]["settings"]
    assert step["model_type"] == "casadi_python" and step["solver"] == "casadi_integrator"
    assert "solver_info" not in step
    assert json.loads(path.read_text())["settings"]["solver"] == "CVODE_myokit"
    given = (f"Step {step_id} runs as casadi_python, which its workflow's solver CVODE_myokit "
             f"cannot run, so the step was given casadi_integrator, the default for "
             f"casadi_python.")
    notices = r.json()["notices"]
    assert notices[-1] == given
    if case.endswith("own solver"):
        assert notices[0].endswith("they belong to cellml.")


def test_a_workflow_solver_that_suits_the_step_is_left_to_it(client, fake_runs, tmp_path,
                                                             monkeypatch):
    """A workflow whose solver suits the step's new model_type: the step gets no solver, and the
    notice of its dropped own solver names the workflow's."""
    model_id, work, path = _inheriting_step(client, tmp_path)
    _own_solver(path)
    _workflow_solver(path, "casadi_integrator")
    monkeypatch.setattr(main, "get_solver_options", lambda: OPTIONS)
    monkeypatch.setattr(main.engine, "model_type", "casadi_python")
    r = _run_only(client, model_id, work, path, None)
    assert r.status_code == 200, r.text
    assert "solver" not in _steps(work)["calibration-1"]["settings"]
    assert r.json()["notices"][0].endswith(
        "they belong to cellml. It runs with its workflow's solver casadi_integrator.")


ALIASES = {"cellml": {"CVODE": "CVODE_myokit"}}


def _workflow_settings(path, **settings):
    raw = json.loads(path.read_text())
    raw["settings"] = {**raw.get("settings", {}), **settings}
    path.write_text(json.dumps(raw, indent=2) + "\n")


def _step_settings(path, **settings):
    raw = json.loads(path.read_text())
    next(s for s in raw["steps"] if s["id"] == "calibration-1")["settings"].update(settings)
    path.write_text(json.dumps(raw, indent=2) + "\n")


def test_a_workflow_solver_info_solver_is_the_one_replaced(client, fake_runs, tmp_path,
                                                           monkeypatch):
    """The workflow names its solver in solver_info, which wins over a step's solver: a new
    step the app's casadi_python cannot run with it gets the default in solver_info.solver too,
    and the notice says the workflow's other solver options still apply (review-backend's
    case a)."""
    model_id, work, path = _inheriting_step(client, tmp_path)
    _workflow_settings(path, solver_info={"solver": "CVODE_myokit", "rtol": 1e-7}, dt=0.02)
    monkeypatch.setattr(main, "get_solver_options", lambda: OPTIONS)
    monkeypatch.setattr(main.engine, "model_type", "casadi_python")
    r = _configure(client, "calibration", model_id, work,
                   {"mode": "new_step", "workflow": str(path)},
                   param_id_method="CMA-ES", num_calls_to_function=20)
    assert r.status_code == 200, r.text
    step_id = r.json()["configured"][-1]
    step = _steps(work)[step_id]["settings"]
    assert step["solver"] == "casadi_integrator"
    assert step["solver_info"] == {"solver": "casadi_integrator"}
    assert r.json()["notices"][-1] == (
        f"Step {step_id} runs as casadi_python, which its workflow's solver_info solver "
        f"CVODE_myokit cannot run, so the step was given casadi_integrator, the default for "
        f"casadi_python. Its workflow's other solver options (rtol) still apply to it.")


@pytest.mark.parametrize("case", ["own solver_info solver", "shorthand"])
def test_a_solver_the_step_can_run_writes_nothing(client, fake_runs, tmp_path, monkeypatch,
                                                  case):
    """The dialog's Save (mode edit, no ``edited``): a step whose own solver_info names its
    solver keeps it under a workflow solver of another backend (review-backend's case b), and
    a workflow's shorthand CVODE is CVODE_myokit on a cellml step: nothing written, no
    notice."""
    model_id, work, path = _inheriting_step(client, tmp_path)
    if case == "shorthand":
        _workflow_settings(path, solver="CVODE")
        model_type = "cellml"
    else:
        _workflow_settings(path, solver="casadi_integrator")
        _step_settings(path, model_type="cellml", solver_info={"solver": "CVODE_myokit"})
        model_type = "cellml"
    monkeypatch.setattr(main, "get_solver_options",
                        lambda: {**OPTIONS, "solver_aliases_by_format": ALIASES})
    monkeypatch.setattr(main.engine, "model_type", model_type)
    before = _steps(work)["calibration-1"]["settings"]
    r = _run_only(client, model_id, work, path, None)
    assert r.status_code == 200, r.text
    step = _steps(work)["calibration-1"]["settings"]
    assert step.get("solver") == before.get("solver")
    assert step.get("solver_info") == before.get("solver_info")
    assert not [n for n in r.json().get("notices", []) if "solver" in n]


def test_a_step_solver_the_workflows_solver_info_overrides_is_replaced(client, fake_runs,
                                                                       tmp_path, monkeypatch):
    """A step's own solver loses to its workflow's solver_info.solver, which casadi_python
    cannot run: the step gets the default in solver and solver_info.solver, and the notice
    names both solvers."""
    model_id, work, path = _inheriting_step(client, tmp_path)
    _workflow_settings(path, solver_info={"solver": "CVODE_myokit"})
    _step_settings(path, model_type="casadi_python", solver="casadi_integrator")
    monkeypatch.setattr(main, "get_solver_options", lambda: OPTIONS)
    monkeypatch.setattr(main.engine, "model_type", "casadi_python")
    r = _run_only(client, model_id, work, path, None)
    assert r.status_code == 200, r.text
    step = _steps(work)["calibration-1"]["settings"]
    assert step["solver"] == "casadi_integrator"
    assert step["solver_info"] == {"solver": "casadi_integrator"}
    assert r.json()["notices"][-1] == (
        "Step calibration-1 runs as casadi_python, which its workflow's solver_info solver "
        "CVODE_myokit (which wins over the step's own solver casadi_integrator) cannot run, so "
        "the step was given casadi_integrator, the default for casadi_python.")


def test_step_solver():
    # solver_info.solver wins over solver, after a one-level merge
    assert study_workflow.step_solver({"solver_info": {"solver": "A"}}, {"solver": "B"}) == ("A", False)
    assert study_workflow.step_solver({"solver": "A"}, {"solver_info": {"solver": "B"}}) == ("B", True)
    assert study_workflow.step_solver({"solver": "A"}, {"solver": "B"}) == ("B", True)
    assert study_workflow.step_solver({"solver": "A"}, {"solver_info": {"rtol": 1}}) == ("A", False)
    assert study_workflow.step_solver({}, {}) == (None, False)
    # a shorthand, for the step's model_type
    assert study_workflow.step_solver({"solver": "CVODE"}, {}, ALIASES) == ("CVODE_myokit", False)
    assert study_workflow.step_solver({"solver": "CVODE"}, {"model_type": "cpp"}, ALIASES) == (
        "CVODE", False)


def test_suited_solver():
    defaults = OPTIONS["default_solver_by_format"]
    wf = {"solver": "CVODE_myokit", "dt": 0.02}
    # the workflow's solver suits the step: nothing written
    assert study_workflow.suited_solver({"model_type": "cellml"}, wf, SOLVERS, defaults)[0] == {
        "model_type": "cellml"}
    # it does not: the default for the step's model_type, only
    out, said = study_workflow.suited_solver({"model_type": "casadi_python"}, wf, SOLVERS, defaults)
    assert out == {"model_type": "casadi_python", "solver": "casadi_integrator"}
    assert "the default for casadi_python" in said
    # the step's own solver, or a workflow with none, or no known solvers: nothing written
    own = {"model_type": "casadi_python", "solver": "casadi_integrator"}
    assert study_workflow.suited_solver(own, wf, SOLVERS, defaults) == (own, "")
    assert study_workflow.suited_solver({"model_type": "casadi_python"}, {}, SOLVERS, defaults)[0] \
        == {"model_type": "casadi_python"}
    assert study_workflow.suited_solver({"model_type": "casadi_python"}, wf)[0] == {
        "model_type": "casadi_python"}


def test_kept_solve():
    old = {"model_type": "cellml", "solver": "CVODE_myokit", "solver_info": {"rtol": 1e-6}, "dt": 0.5}
    # the same model_type: all kept
    assert study_workflow.kept_solve(old, {"model_type": "cellml"}, {}) == (old, "")
    # a solver that suits the new type stays
    assert study_workflow.kept_solve(old, {"model_type": "python"}, {},
                                     {"python": ["CVODE_myokit"]})[0] == {**old, "model_type": "python"}
    # solver options alone, of the old backend, go
    out, said = study_workflow.kept_solve({"solver_info": {"rtol": 1e-6}},
                                          {"model_type": "casadi_python"}, {}, SOLVERS)
    assert out == {"model_type": "casadi_python"} and "its own solver options were dropped" in said
    # nothing of its own: nothing to say
    assert study_workflow.kept_solve({}, {"model_type": "casadi_python"}, {}, SOLVERS) == (
        {"model_type": "casadi_python"}, "")
    # its own solver in solver_info: kept when it suits the new type, else named singly
    own = {"model_type": "casadi_python", "solver_info": {"solver": "casadi_integrator"}}
    assert study_workflow.kept_solve(own, {"model_type": "casadi_python"}, {}, SOLVERS)[0] == {
        **own, "model_type": "casadi_python"}
    out, said = study_workflow.kept_solve(own, {"model_type": "cellml"}, {}, SOLVERS)
    assert out == {"model_type": "cellml"}
    assert said.endswith("its own solver casadi_integrator was dropped: it belongs to casadi_python.")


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


def test_own_settings_keep_the_steps_solver_info():
    new = {"solver_info": {"rtol": 1e-3}}
    assert study_workflow.own_settings(INHERITED, {"solver_info": {"rtol": 1e-6}}, new, []) \
        == {"solver_info": {"rtol": 1e-6}}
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


# -- settings kept for a step that is not the open study (workflow_target.settings_only) ----
def _hidden_study(client):
    """Another study than the step's: an obs_data and params_for_id of other content."""
    obs = json.loads(LV_OBS_DATA_PATH.read_text())
    obs["data_items"][0]["value"] = 12345.0
    model_id = _setup(client, obs)
    rows = LV_PARAMS_CSV_PATH.read_text().splitlines()[:3]
    r = client.post(f"/api/params_for_id/upload?model_id={model_id}",
                    files={"file": ("other.csv", "\n".join(rows) + "\n", "text/csv")})
    assert r.status_code == 200, r.text
    return model_id


def _write_hidden(client, kind, model_id, work, path, step, edited, **settings):
    return _configure(client, kind, model_id, work, {
        "mode": "edit", "step": step, "workflow": str(path), "edited": edited,
        "settings_only": True}, **settings)


def test_settings_of_a_step_not_open_change_only_that_steps_settings(client, fake_runs, tmp_path):
    """Written while another study is open: the step keeps its own obs_data, params_for_id and
    the slider point it starts from, and every other step is as it was."""
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work, start_from="current")["state"] == "done"
    path = work / "workflow" / "study" / "calibration_workflow.json"
    before = {s["id"]: s for s in json.loads(path.read_text())["steps"]}
    assert before["calibration-1"]["start_from"] in before

    r = _write_hidden(client, "calibration", _hidden_study(client), work, path, "calibration-1",
                      ["num_calls_to_function"], param_id_method="CMA-ES",
                      num_calls_to_function=33, start_from="current")
    assert r.status_code == 200, r.text
    after = {s["id"]: s for s in json.loads(path.read_text())["steps"]}
    changed = after["calibration-1"]
    assert changed["settings"]["optimiser_options"]["num_calls_to_function"] == 33
    changed["settings"]["optimiser_options"]["num_calls_to_function"] = \
        before["calibration-1"]["settings"]["optimiser_options"]["num_calls_to_function"]
    assert after == before


def test_settings_of_a_uq_step_not_open_keep_its_inputs_and_point(client, fake_runs, tmp_path):
    _, work, path, uq = _uq_step(client, tmp_path)
    before = {s["id"]: s for s in json.loads(path.read_text())["steps"]}
    r = _write_hidden(client, "uq", _hidden_study(client), work, path, uq["id"], ["num_steps"],
                      method="mcmc", num_steps=77)
    assert r.status_code == 200, r.text
    after = {s["id"]: s for s in json.loads(path.read_text())["steps"]}
    assert after[uq["id"]]["settings"]["UQ_options"].pop("num_steps") == 77
    before[uq["id"]]["settings"]["UQ_options"].pop("num_steps", None)
    assert after == before


def test_a_local_sensitivity_step_not_open_keeps_its_slider_point(client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _configure(client, "sensitivity", model_id, work, {"mode": "new_step"}, method="local",
                      nominal="current", gradient_method="FD").status_code == 200
    path = work / "workflow" / "study" / "calibration_workflow.json"
    before = {s["id"]: s for s in json.loads(path.read_text())["steps"]}
    step = next(i for i, s in before.items() if s.get("kind") == "sensitivity")
    assert before[step]["result_from"] in before
    r = _write_hidden(client, "sensitivity", _hidden_study(client), work, path, step,
                      ["rel_step"], method="local", nominal="current", gradient_method="FD",
                      rel_step=0.05)
    assert r.status_code == 200, r.text
    after = {s["id"]: s for s in json.loads(path.read_text())["steps"]}
    assert after[step]["settings"]["sa_options"].pop("fd_rel_step") == 0.05
    before[step]["settings"]["sa_options"].pop("fd_rel_step")
    assert after == before


def test_the_model_a_step_was_last_loaded_as(client, monkeypatch):
    """Its own tab's or the target's with its inputs, the latest; none once forgotten, and not
    a tab opened without its inputs."""
    monkeypatch.setattr(main.workflow, "path", "/w/wf.json")
    monkeypatch.setattr(main, "_tab_models", {
        ("/w/wf.json", "kir", True, None): "own", ("/w/wf.json", "target", True, "sweep"): "on",
        ("/w/wf.json", "k1", False, None): "bare", ("/w/wf.json", "gone", True, None): "old",
        ("/w/other.json", "k2", True, None): "own"})
    monkeypatch.setattr(main, "_models", {"own": object(), "on": object(), "bare": object()})

    def model(step):
        return client.get("/api/workflow/step/model", params={"step_id": step}).json()["model_id"]
    assert [model(s) for s in ("kir", "sweep", "k1", "gone", "k2")] == ["own", "on", None, None, None]
