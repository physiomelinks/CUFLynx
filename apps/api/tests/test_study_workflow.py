"""Unit tier: each analysis route adds a step to the working dir's study workflow
(``<W>/workflow/calibration_workflow.json``, written by CA's WorkflowBuilder) and runs it
alone through ``workflow_runner.py``.

A fake workflow runner stands in for the run: it records the config it was handed and,
for a calibration step, writes the files CA would, so the next run can start from it.
The real runs are in ``test_study_workflow_integration.py``.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import sys
import time
import zipfile
from pathlib import Path

import pytest

import calibration as calibration_mod
import main
import optimiser_budget
import sensitivity as sensitivity_mod
import study_workflow
import uq as uq_mod
from conftest import (
    LV_MODEL_PATH,
    LV_OBS_DATA_PATH,
    LV_PARAMS_CSV_PATH,
    WRITE_CA_RESULTS_SRC,
    set_ca_module,
    upload_model,
)

LV = "Lotka_Volterra_module"
QNAMES = [f"{LV}/{p}" for p in ("alpha", "beta", "delta", "gamma")]
SLIDERS = dict(zip(QNAMES, (2.0, 0.4, 0.3, 1.5)))

FAKE_WORKFLOW_RUNNER = """
import json, os, sys
from pathlib import Path
""" + WRITE_CA_RESULTS_SRC + """
cfg = json.loads(Path(sys.argv[1]).read_text())
seen = Path(os.environ["SEEN_DIR"])
n = len(list(seen.glob("*.json")))
(seen / f"{n:02d}.json").write_text(json.dumps(cfg))
step = cfg["study_step"]
raw = json.loads(Path(cfg["workflow"]).read_text())
kinds = {s["id"]: s.get("kind", "calibration") for s in raw["steps"]}
for sid in step["steps"]:
    d = Path(step["run_dir"], sid)
    d.mkdir(parents=True, exist_ok=True)
    result = {"step": sid, "status": "done"}
    if kinds[sid] == "calibration":
        write_ca_results(str(d / "param_id" / "CMA-ES_case"),
                         [[q] for q in %(qnames)r], [1.0, 0.5, 0.25, 2.0], 0.1)
    if kinds[sid] == "identifiability":
        # what CA #673 writes for a profile likelihood: one file per parameter, a summary
        pl = d / "param_id" / "profile_likelihood"
        pl.mkdir(parents=True, exist_ok=True)
        (pl / "summary.json").write_text(json.dumps({"parameters": [%(qnames)r[0]]}))
        (pl / "param_0_alpha.json").write_text(json.dumps({
            "param_name": %(qnames)r[0], "best_val": 1.0, "best_cost": 0.1,
            "ci_95": {"lower": 0.8, "upper": 1.2},
            "param_values": [0.8, 1.0, 1.2], "costs": [2.0, 0.1, 2.0]}))
        result["profile_likelihood_dir"] = str(pl) + "/"
    if kinds[sid] == "sensitivity":
        sd = d / "sensitivity"
        sd.mkdir(parents=True, exist_ok=True)
        (sd / "all_outputs_n8_Sobol_indices.csv").write_text(
            "Parameter,S1_x_max,ST_x_max\\n" + "".join(f"{q},0.5,0.6\\n" for q in %(qnames)r))
    if kinds[sid] == "reduction":
        # what CA's reduction step writes: the kept entries and the report, in its step dir
        kept = d / f"{sid}_params_for_id.json"
        kept.write_text(json.dumps({"version": 1, "params": [
            {"targets": [%(qnames)r[0]], "min": 0.1, "max": 7}]}))
        (d / "param_reduction.json").write_text(json.dumps({
            "reduction": {"method": "sobol"}, "reduced_params_for_id": str(kept),
            "selected": [{"parameter": %(qnames)r[0], "score": 0.7}]}))
        result["params_for_id"] = str(kept)
    (d / "step_result.json").write_text(json.dumps(result))
    print("__WORKFLOW_EVENT__" + json.dumps({"event": "step_finished", "step": sid}), flush=True)
print(cfg["markers"]["done"], flush=True)
""" % {"qnames": QNAMES}

DIRECT_RUNNER = """
import json, sys
from pathlib import Path
print("direct runner", flush=True)
print("__CALIBRATION_FAILED__ direct", flush=True)
"""


@pytest.fixture
def fake_runs(study_workflow_on, tmp_path, monkeypatch):
    """Every manager runs the fake workflow runner; returns the configs it was handed."""
    script = tmp_path / "fake_workflow_runner.py"
    script.write_text(FAKE_WORKFLOW_RUNNER)
    seen = tmp_path / "seen"
    seen.mkdir()
    monkeypatch.setenv("SEEN_DIR", str(seen))
    for manager in (calibration_mod.calibration, sensitivity_mod.sensitivity, uq_mod.uq,
                    sensitivity_mod.param_reduction):
        monkeypatch.setattr(manager, "study_runner_path", str(script))

    def configs():
        return [json.loads(p.read_text()) for p in sorted(seen.glob("*.json"))]

    return configs


def _setup(client, obs=None) -> str:
    model_id = upload_model(client, LV_MODEL_PATH)["model_id"]
    obs = obs or json.loads(LV_OBS_DATA_PATH.read_text())
    r = client.post("/api/obs_data/upload", json={"model_id": model_id, "obs_data": obs})
    assert r.status_code == 200, r.text
    with open(LV_PARAMS_CSV_PATH, "rb") as fh:
        r = client.post(f"/api/params_for_id/upload?model_id={model_id}",
                        files={"file": (LV_PARAMS_CSV_PATH.name, fh, "text/csv")})
    assert r.status_code == 200, r.text
    return model_id


def _run(client, kind, payload) -> dict:
    r = client.post(f"/api/{kind}/run", json=payload)
    assert r.status_code == 200, r.text
    job_id = r.json()["job_id"]
    deadline = time.time() + 180  # a first run compiles the model
    while time.time() < deadline:
        s = client.get(f"/api/{kind}/{job_id}/status").json()
        if s["state"] != "running":
            return s
        time.sleep(0.05)
    raise AssertionError(f"{kind} did not finish")


NEW_STEP = {"mode": "new_step"}


def _workflow_dir(work: Path) -> Path:
    return Path(study_workflow.workflow_path(str(work))).parent


def _workflow(work: Path) -> dict:
    return json.loads(Path(study_workflow.workflow_path(str(work))).read_text())


def _steps(work: Path) -> dict:
    return {s["id"]: s for s in _workflow(work)["steps"]}


def _calibrate(client, model_id, work, **settings) -> dict:
    return _run(client, "calibration", {
        "model_id": model_id, "current_params": SLIDERS,
        "settings": {"config_outputs_dir": str(work), "param_id_method": "CMA-ES",
                     "num_calls_to_function": 50, **settings}})


def test_a_calibration_from_the_sliders_is_a_set_step_and_a_calibration(
        client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    status = _calibrate(client, model_id, work, start_from="current")
    assert status["state"] == "done", status["lines"]

    steps = _steps(work)
    assert list(steps) == ["sliders-1", "calibration-1"]
    sliders = steps["sliders-1"]
    assert sliders["kind"] == "set"
    assert {e["parameter"]: e["value"] for e in sliders["set"]} == SLIDERS
    assert {e["reason"] for e in sliders["set"]} == {"slider values in CUFLynx"}
    # only a point to start from: never merged into the target (where the CA has the key)
    assert sliders.get("point") == (True if study_workflow.point_steps() else None)
    cal = steps["calibration-1"]
    assert cal["start_from"] == "sliders-1"
    assert cal["settings"]["param_id_method"] == "CMA-ES"
    assert cal["settings"]["optimiser_options"]["num_calls_to_function"] == 50
    assert "start_from" not in cal["settings"]["optimiser_options"]
    target = _workflow(work)["target"]
    assert "cellml_model_path" in target and cal["model"] == target
    # the step's inputs are the working dir's stored versions
    assert cal["obs_data"].startswith("../../inputs/obs_data/")
    assert cal["params_for_id"].startswith("../../inputs/params_for_id/")

    (config,) = fake_runs()
    # the set step runs first, so the run starts from it rather than running one step
    assert config["only"] is None and config["from_step"] == "sliders-1"
    assert config["workflow_output_dir"] == str(work / "workflow" / "study" / "output")
    # one folder for the workflow and its runs (T-0317): no workflows/ beside workflow/
    assert not (work / "workflows").exists()
    assert config["markers"]["done"] == "__CALIBRATION_DONE__"
    assert status["study_step"]["step"] == "calibration-1"
    assert any("Study workflow: step calibration-1" in line for line in status["lines"])
    # results are read from the step's param_id dir
    assert status["best_params"][f"{LV}/alpha"] == 1.0


def test_a_panel_run_of_a_step_is_recorded_for_the_workflow_view(
        client, fake_runs, tmp_path, monkeypatch):
    """So a step the run failed shows failed there (workflow_manager.record_study_step)."""
    import workflow_manager

    seen = []
    monkeypatch.setattr(workflow_manager, "record_study_step",
                        lambda step, lines, code, started_at: seen.append((step, code)))
    status = _calibrate(client, _setup(client), tmp_path / "w")
    assert status["state"] == "done"
    assert [(step["step"], code) for step, code in seen] == [("calibration-1", 0)]


def test_starting_from_the_best_fit_names_the_calibration_step(client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    assert _calibrate(client, model_id, work, start_from="best_fit",
                      workflow_target=NEW_STEP)["state"] == "done"

    steps = _steps(work)
    assert list(steps) == ["calibration-1", "calibration-2"]
    assert steps["calibration-2"]["start_from"] == "calibration-1"
    assert "start_from" not in steps["calibration-1"]
    assert [c["only"] for c in fake_runs()] == ["calibration-1", "calibration-2"]


def test_the_best_so_far_of_a_stopped_calibration_is_a_set_step(client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    # stopped early: its best-so-far is recovered, but the step has no result to name
    calibration_mod.calibration._job.state = "cancelled"
    assert _calibrate(client, model_id, work, start_from="best_fit",
                      workflow_target=NEW_STEP)["state"] == "done"

    steps = _steps(work)
    assert list(steps) == ["calibration-1", "best-fit-1", "calibration-2"]
    entries = steps["best-fit-1"]["set"]
    assert {e["parameter"]: e["value"] for e in entries} == dict(
        zip(QNAMES, (1.0, 0.5, 0.25, 2.0)))
    assert "calibration-1, which was stopped early" in entries[0]["reason"]
    assert steps["best-fit-1"].get("point") == (True if study_workflow.point_steps() else None)
    assert steps["calibration-2"]["start_from"] == "best-fit-1"


def test_a_sobol_analysis_is_a_sensitivity_step(client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    _run(client, "sensitivity", {"model_id": model_id, "settings": {
        "config_outputs_dir": str(work), "method": "sobol", "num_samples": 32}})

    (step,) = _steps(work).values()
    assert step["id"] == "sobol-1" and step["kind"] == "sensitivity"
    sa = step["settings"]["sa_options"]
    assert sa["method"] == "sobol" and sa["num_samples"] == 32 and "output_dir" not in sa
    assert "result_from" not in step
    (config,) = fake_runs()
    assert config["only"] == "sobol-1"
    assert config["markers"]["done"] == "__SENSITIVITY_DONE__"


def _reduce(client, model_id, work, sensitivity_dir=None, target=None, **options) -> dict:
    options = {"method": "sobol", "n_params": 1, **options}
    if sensitivity_dir is not None:
        options["sensitivity_dir"] = str(sensitivity_dir)
    settings = {"config_outputs_dir": str(work), "param_reduction_options": options,
                "source": "existing" if sensitivity_dir is not None else "sobol_first",
                "num_samples": 8}
    if target:
        settings["workflow_target"] = target
    return _run(client, "param_reduction", {"model_id": model_id, "settings": settings})


def _sobol_step(client, model_id, work) -> Path:
    _run(client, "sensitivity", {"model_id": model_id, "settings": {
        "config_outputs_dir": str(work), "method": "sobol", "num_samples": 8}})
    return work / "workflow" / "study" / "output" / "sobol-1" / "sensitivity"


def test_reducing_a_sobol_step_is_a_reduction_step_of_its_workflow(client, fake_runs, tmp_path):
    """The IA tab's reduction of a Sobol run from the Sensitivity tab was a direct run, so
    the Workflow view never showed it: it is a reduction step taking from that Sobol step."""
    work = tmp_path / "w"
    model_id = _setup(client)
    sobol = _sobol_step(client, model_id, work)

    status = _reduce(client, model_id, work, sobol)

    assert status["state"] == "done", status
    step = _steps(work)["reduction-1"]
    assert step["kind"] == "reduction" and step["sensitivity_from"] == "sobol-1"
    # the paths are the workflow's to choose, not options of the step
    assert step["settings"]["param_reduction_options"] == {"method": "sobol", "n_params": 1}
    config = fake_runs()[-1]
    assert config["only"] == "reduction-1"
    assert config["markers"]["done"] == "__SENSITIVITY_DONE__"
    step_dir = work / "workflow" / "study" / "output" / "reduction-1"
    assert status["reduction"]["report_dir"] == str(step_dir)
    assert status["reduction"]["selected"][0]["parameter"] == QNAMES[0]
    # the indices shown beside it are the Sobol step's
    assert status["param_names"] == QNAMES
    assert status["study_step"]["step"] == "reduction-1"


def test_reducing_the_same_sobol_step_again_changes_its_reduction(client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    sobol = _sobol_step(client, model_id, work)
    _reduce(client, model_id, work, sobol)

    _reduce(client, model_id, work, sobol, n_params=2)
    steps = _steps(work)
    assert [s for s in steps if s.startswith("reduction")] == ["reduction-1"]
    assert steps["reduction-1"]["settings"]["param_reduction_options"]["n_params"] == 2

    _reduce(client, model_id, work, sobol, target=NEW_STEP)
    assert [s for s in _steps(work) if s.startswith("reduction")] == [
        "reduction-1", "reduction-2"]


def test_a_sobol_first_reduction_is_a_sobol_step_and_its_reduction(client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)

    status = _reduce(client, model_id, work)

    assert status["state"] == "done", status
    steps = _steps(work)
    assert steps["sobol-1"]["kind"] == "sensitivity"
    assert steps["sobol-1"]["settings"]["sa_options"]["num_samples"] == 8
    assert "do_param_reduction" not in steps["sobol-1"]["settings"]["sa_options"]
    assert steps["reduction-1"]["sensitivity_from"] == "sobol-1"
    config = fake_runs()[-1]
    assert config["from_step"] == "sobol-1"
    assert config["study_step"]["steps"] == ["sobol-1", "reduction-1"]
    assert status["reduction"]["report_dir"] == str(work / "workflow" / "study" / "output" / "reduction-1")
    assert status["param_names"] == QNAMES

    # a second one is a Sobol run of its own and a reduction of it: nothing is replaced
    _reduce(client, model_id, work)
    assert {"sobol-2", "reduction-2"} <= set(_steps(work))
    assert _steps(work)["reduction-2"]["sensitivity_from"] == "sobol-2"


def test_a_sobol_run_that_is_no_step_is_reduced_directly(client, fake_runs, tmp_path,
                                                          monkeypatch):
    work = tmp_path / "w"
    model_id = _setup(client)
    direct = tmp_path / "sa"
    direct.mkdir()
    started = {}
    monkeypatch.setattr(sensitivity_mod.param_reduction, "start",
                        lambda config: started.update(config) or "job")
    r = client.post("/api/param_reduction/run", json={"model_id": model_id, "settings": {
        "config_outputs_dir": str(work), "source": "existing",
        "param_reduction_options": {"method": "pca", "sensitivity_dir": str(direct)}}})

    assert r.status_code == 200, r.text
    assert started["reduce_only"] and "study_step" not in started
    assert "is not a step of a workflow" in started["log_preamble"][0]
    assert not Path(study_workflow.workflow_path(str(work))).exists()


def test_reduction_options_leave_out_the_paths_and_name_what_ca_does_not_take():
    def add_reduction(self, id, *, sensitivity_from=None, method="pca", n_params=None,
                      description=None):
        pass

    kwargs, left_out = study_workflow.reduction_options(
        {"method": "pca", "n_params": 3, "sensitivity_dir": "/x", "output_dir": "/y",
         "threshold": 0.1, "min_index": None}, add_reduction)
    assert kwargs == {"method": "pca", "n_params": 3}
    assert left_out == ["threshold"]


def test_a_local_analysis_at_the_bounds_midpoint_is_at_a_set_step(client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    _run(client, "sensitivity", {"model_id": model_id, "settings": {
        "config_outputs_dir": str(work), "method": "local", "nominal": "midpoint",
        "gradient_method": "FD", "rel_step": 0.02}})

    steps = _steps(work)
    assert list(steps) == ["nominal-1", "local-sa-1"]
    values = {e["parameter"]: e["value"] for e in steps["nominal-1"]["set"]}
    assert values == pytest.approx({f"{LV}/alpha": 3.55, f"{LV}/beta": 1.005,
                                    f"{LV}/delta": 1.005, f"{LV}/gamma": 5.05})
    assert "midpoint of the params_for_id bounds" in steps["nominal-1"]["set"][0]["reason"]
    assert steps["nominal-1"].get("point") == (True if study_workflow.point_steps() else None)
    local = steps["local-sa-1"]
    assert local["result_from"] == "nominal-1"
    sa = local["settings"]["sa_options"]
    assert sa["method"] == "local" and sa["gradient_method"] == "FD"
    assert sa["fd_rel_step"] == 0.02


def test_a_local_analysis_at_the_sliders_and_after_a_fresh_calibration(
        client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    _run(client, "sensitivity", {"model_id": model_id, "current_params": SLIDERS, "settings": {
        "config_outputs_dir": str(work), "method": "local", "nominal": "current"}})
    _run(client, "sensitivity", {"model_id": model_id, "settings": {
        "config_outputs_dir": str(work), "method": "local", "run_calibration_first": True,
        "num_calls_to_function": 40, "workflow_target": NEW_STEP}})

    steps = _steps(work)
    assert list(steps) == ["sliders-1", "local-sa-1", "calibration-1", "local-sa-2"]
    assert steps["local-sa-1"]["result_from"] == "sliders-1"
    assert steps["local-sa-2"]["result_from"] == "calibration-1"
    opts = steps["calibration-1"]["settings"]["optimiser_options"]
    assert opts["num_calls_to_function"] == 40
    assert [c["from_step"] for c in fake_runs()] == ["sliders-1", "calibration-1"]


@pytest.mark.parametrize("method", ["laplace", "mcmc"])
def test_uq_at_the_best_fit_is_a_uq_step_from_the_calibration(
        client, fake_runs, tmp_path, method):
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    _run(client, "uq", {"model_id": model_id, "settings": {
        "config_outputs_dir": str(work), "method": method, "num_steps": 20,
        "num_walkers": 8, "posterior_predictive_samples": 30}})

    step = _steps(work)[f"{method}-1"]
    # the step's posterior predictive check runs as the panel asked
    assert step["settings"]["UQ_options"]["posterior_predictive_samples"] == 30
    assert step["kind"] == "uq" and step["result_from"] == "calibration-1"
    assert step["settings"]["UQ_options"]["method"] == method
    assert step["settings"]["UQ_options"]["num_steps"] == 20
    if method == "laplace":
        assert step["settings"]["ia_options"] == {"method": "Laplace"}
    # MCMC and Laplace score the obs_data with an MLE cost
    obs = json.loads((_workflow_dir(work) / step["obs_data"]).read_text())
    assert {i["cost_type"] for i in obs["data_items"]} == {"gaussian_MLE"}
    assert fake_runs()[-1]["only"] == f"{method}-1"
    assert fake_runs()[-1]["markers"]["done"] == "__UQ_DONE__"


def test_uq_with_a_fresh_calibration_runs_both_steps(client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    _run(client, "uq", {"model_id": model_id, "settings": {
        "config_outputs_dir": str(work), "method": "mcmc", "run_calibration_first": True}})

    steps = _steps(work)
    assert list(steps) == ["calibration-1", "mcmc-1"]
    assert steps["mcmc-1"]["result_from"] == "calibration-1"
    assert fake_runs()[-1]["from_step"] == "calibration-1"


def test_another_model_in_the_working_dir_starts_a_new_workflow(client, fake_runs, tmp_path):
    from conftest import BG_MODEL_PATH

    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    other = upload_model(client, BG_MODEL_PATH)["model_id"]
    r = client.post("/api/obs_data/upload", json={"model_id": other, "obs_data": {
        "protocol_info": {"pre_times": [0.0], "sim_times": [[1.0]], "params_to_change": {}},
        "data_items": [{"data_item_name": "p", "data_type": "constant", "unit": "dimensionless",
                        "operation": "max", "operands": ["main/p_o2"], "value": 1.0,
                        "std": 0.1, "experiment_idx": 0, "subexperiment_idx": 0}]}})
    assert r.status_code == 200, r.text
    r = client.post(f"/api/params_for_id/upload?model_id={other}", files={"file": (
        "p.csv", b"vessel_name,param_name,min,max\nmain,alpha_o2,0.1,2\n", "text/csv")})
    assert r.status_code == 200, r.text
    assert _calibrate(client, other, work)["state"] in ("done", "error")

    assert _workflow(work)["workflow_name"] == "study-2"
    assert _workflow_dir(work) == work / "workflow" / "study-2"
    old = json.loads((work / "workflow" / "study" / "calibration_workflow.json").read_text())
    assert [s["id"] for s in old["steps"]] == ["calibration-1"]
    assert fake_runs()[-1]["workflow_output_dir"] == str(work / "workflow" / "study-2" / "output")


def test_a_new_step_on_a_library_module_box_stays_in_the_open_workflow(
        client, fake_runs, tmp_path):
    """#649: the study of a box on a library module is the module alone, never the workflow's
    target, so the run keeps the open workflow (keep) rather than one of the study's model,
    and its step is on the box's module."""
    import main  # noqa: PLC0415
    import workflow_layout  # noqa: PLC0415

    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    path = study_workflow.workflow_path(str(work))
    katp = {"module_type": "Katp_SS", "version": "Katp", "parameterisation": "Katp_SS"}
    module_box = workflow_layout.add_draft(path, model=katp)
    plain_box = workflow_layout.add_draft(path)

    assert main._library_draft_model(path, {"mode": "new_step", "draft": module_box}) == katp
    assert main._library_draft_model(path, {"mode": "new_step", "draft": plain_box}) is None
    assert main._library_draft_model(path, {"mode": "edit", "step": "calibration-1"}) is None

    other = {"cellml_model_path": str(tmp_path / "elsewhere.cellml")}
    builder, note = study_workflow.open_workflow(str(work), other, path=path, keep=True)
    assert os.path.abspath(os.fspath(builder.path)) == os.path.abspath(path) and note is None
    # without keep, another model starts a workflow of its own, as before
    builder, note = study_workflow.open_workflow(str(work), other, path=path)
    assert "study-2" in os.fspath(builder.path)


@pytest.mark.integration
def test_the_workflow_opens_in_the_workflow_tab_and_again_with_the_working_dir(
        client, fake_runs, tmp_path):
    # describing the workflow plans it, and CA reads a CellML target's constants with
    # libCellML: the integration tier has it, the unit tier does not
    pytest.importorskip("libcellml")
    import workflow_manager

    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    path = str(work / "workflow" / "study" / "calibration_workflow.json")
    described = client.get("/api/workflow").json()
    assert described["loaded"] and described["path"] == path
    assert described["output_dir"] == str(work / "workflow" / "study" / "output")

    workflow_manager.workflow.reset()       # a new session
    found = client.get("/api/working-dir/load", params={"dir": str(work)}).json()
    assert found["study_workflow"] == {"path": path, "opened": True}
    assert client.get("/api/workflow").json()["path"] == path


def test_a_second_step_waits_for_the_running_one(client, study_workflow_on, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    slow = tmp_path / "slow.py"
    slow.write_text("import time\ntime.sleep(30)\n")
    calibration_mod.calibration.study_runner_path = str(slow)
    r = client.post("/api/calibration/run", json={"model_id": model_id, "settings": {
        "config_outputs_dir": str(work), "param_id_method": "CMA-ES"}})
    assert r.status_code == 200, r.text
    r = client.post("/api/sensitivity/run", json={"model_id": model_id, "settings": {
        "config_outputs_dir": str(work), "method": "sobol"}})
    assert r.status_code == 409
    assert "calibration-1" in r.json()["detail"]
    assert list(_steps(work)) == ["calibration-1"]


def test_a_reopened_working_dirs_calibration_step_is_the_previous_best_fit(
        client, fake_runs, tmp_path):
    """In a new session no calibration has run, but the reopened study workflow has a done
    calibration step: UQ at the best fit is a uq step from it, not a 422."""
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    step_dir = work / "workflow" / "study" / "output" / "calibration-1"
    (step_dir / "step_result.json").write_text(json.dumps({
        "step": "calibration-1", "kind": "calibration", "status": "done",
        "finished": "2026-11-17T10:00:00",
        "param_id_output_dir": str(step_dir / "param_id" / "CMA-ES_case")}))
    calibration_mod.calibration.reset()           # a new session

    # accepted (not a 422 for want of a calibration); the fake runner stores no posterior
    _run(client, "uq", {"model_id": model_id, "settings": {
        "config_outputs_dir": str(work), "method": "mcmc", "num_steps": 20,
        "num_walkers": 8}})
    assert _steps(work)["mcmc-1"]["result_from"] == "calibration-1"
    # the direct runners take the same best fit as values
    record = main._get_model(model_id)
    assert main._previous_best_fit(record, {"config_outputs_dir": str(work)}) == dict(
        zip(QNAMES, [1.0, 0.5, 0.25, 2.0]))


def _sent_initial_values(client, model_id, work) -> dict:
    """The parameter values in the model a best-fit send hands to PhLynx."""
    from cellml_meta import parse_cellml

    r = client.post("/api/phlynx/send", json={
        "model_id": model_id, "source": "best_fit", "working_dir": str(work)})
    assert r.status_code == 200, r.text
    blob = base64.b64decode(r.json()["base64"])
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        name = next(n for n in archive.namelist() if n.endswith(".cellml"))
        return parse_cellml(archive.read(name).decode("utf-8")).initial_values


@pytest.mark.parametrize("reopened", [False, True])
@pytest.mark.parametrize("modifier, affine, beta", [
    (None, None, 0.5),
    ("scale", None, 0.5 * 4.0),
    ("scale", {"a": [4.0], "b": [0.0]}, 0.5 * 4.0),
    ("my_offset", {"a": [1.0], "b": [4.0]}, 0.5 + 4.0),
])
def test_a_workflow_calibrations_best_fit_is_sent_to_phlynx(
        client, fake_runs, tmp_path, reopened, modifier, affine, beta):
    """The working dir's only calibration is a workflow step's, below
    workflow/<name>/output/<step>, and "Last calibration best fit" sends it; a modifier's
    targets get the values the calibration gave them."""
    work = tmp_path / "w"
    model_id = _setup(client)
    offered = lambda: client.get("/api/phlynx/best-fit", params={  # noqa: E731
        "model_id": model_id, "working_dir": str(work)}).json()["available"]
    assert not offered()
    assert _calibrate(client, model_id, work)["state"] == "done"
    step_dir = work / "workflow" / "study" / "output" / "calibration-1"
    case = step_dir / "param_id" / "CMA-ES_case"
    (step_dir / "step_result.json").write_text(json.dumps({
        "step": "calibration-1", "kind": "calibration", "status": "done",
        "finished": "2026-11-17T10:00:00", "param_id_output_dir": str(case)}))
    if modifier:
        mods = [{"name": "k", "index": 1, "targets": [QNAMES[1]], "modifier": modifier,
                 "baselines": [4.0], "affine": affine}]
        (case / "param_modifiers.json").write_text(json.dumps(mods))
        calibration_mod.calibration._job.modifiers = main.ca_run_history.modifiers(str(step_dir))
    if reopened:
        calibration_mod.calibration.reset()

    assert offered()
    sent = _sent_initial_values(client, model_id, work)
    assert [sent[q] for q in QNAMES] == pytest.approx([1.0, beta, 0.25, 2.0])


def test_a_new_working_dir_closes_another_folders_study_workflow(
        client, fake_runs, tmp_path):
    """The workflow bar shows the working dir's study: choosing a folder without one
    leaves no other folder's steps in it."""
    import workflow_manager

    first = tmp_path / "w1"
    model_id = _setup(client)
    assert _calibrate(client, model_id, first)["state"] == "done"
    assert workflow_manager.workflow.path == str(first / "workflow" / "study" / "calibration_workflow.json")

    second = tmp_path / "w2"
    second.mkdir()
    r = client.post("/api/workflow/working-dir", json={"config_outputs_dir": str(second)})
    assert r.status_code == 200, r.text
    assert r.json() == {"loaded": False}
    assert not workflow_manager.workflow.loaded
    # a half-typed relative path is refused, and changes nothing
    r = client.post("/api/workflow/working-dir", json={"config_outputs_dir": "w1"})
    assert r.status_code == 422


@pytest.mark.integration
def test_returning_to_a_working_dir_reopens_its_study_workflow(client, fake_runs, tmp_path):
    pytest.importorskip("libcellml")         # describing the workflow plans it
    import workflow_manager

    first, second = tmp_path / "w1", tmp_path / "w2"
    model_id = _setup(client)
    assert _calibrate(client, model_id, first)["state"] == "done"
    client.post("/api/workflow/working-dir", json={"config_outputs_dir": str(second)})
    r = client.post("/api/workflow/working-dir", json={"config_outputs_dir": str(first)})
    assert r.json()["loaded"] is True
    assert workflow_manager.workflow.path == str(first / "workflow" / "study" / "calibration_workflow.json")


def _open_elsewhere(path, output_dir):
    """A workflow opened as /api/workflow/load opens one (no libCellML needed)."""
    main.workflow.path = str(path)
    main.workflow.output_dir = str(output_dir)


@pytest.fixture
def opened_files(monkeypatch):
    """Record what the routes open as a working dir's study workflow."""
    opened = []

    def fake_open(path, outputs_dir):
        opened.append(path)
        main.workflow.path, main.workflow.output_dir = path, outputs_dir
        return {}

    monkeypatch.setattr(main, "_open_workflow_file", fake_open)
    return opened


def _with_study_workflow(work):
    path = Path(study_workflow.workflow_path(str(work)))
    path.parent.mkdir(parents=True)
    path.write_text("{}")
    return str(path)


def test_reloading_a_working_dir_replaces_a_workflow_that_runs_elsewhere(
        client, opened_files, tmp_path):
    """A workflow reopened from a run directory elsewhere gives way to the reloaded working
    dir's study workflow (Finbar reloaded TEMP_1 and got the enterocyte workflow)."""
    work = tmp_path / "TEMP_1"
    own = _with_study_workflow(work)
    _open_elsewhere(tmp_path / "entero" / "enterocyte_workflow.json", tmp_path / "entero" / "run")

    found = client.get("/api/working-dir/load", params={"dir": str(work)}).json()

    assert found["study_workflow"] == {"path": own, "opened": True}
    assert opened_files == [own]


def test_reloading_keeps_a_workflow_the_user_opened_that_runs_in_the_working_dir(
        client, opened_files, tmp_path):
    work = tmp_path / "TEMP_1"
    own = _with_study_workflow(work)
    library = tmp_path / "library" / "kir_workflow.json"
    _open_elsewhere(library, work / "workflows" / "kir")

    found = client.get("/api/working-dir/load", params={"dir": str(work)}).json()

    assert found["study_workflow"] == {"path": own}
    assert opened_files == []
    assert main.workflow.path == str(library)


def test_changing_working_dir_closes_a_workflow_that_runs_elsewhere(
        client, opened_files, tmp_path):
    work = tmp_path / "TEMP_1"
    own = _with_study_workflow(work)
    _open_elsewhere(tmp_path / "entero" / "enterocyte_workflow.json", tmp_path / "entero" / "run")

    asked = client.post("/api/workflow/working-dir", json={"config_outputs_dir": str(work)})
    assert asked.json()["would_close"]["study_workflow"] == own
    assert opened_files == []
    client.post("/api/workflow/working-dir",
                json={"config_outputs_dir": str(work), "action": "close"})
    assert opened_files == [own]

    # A folder without a study workflow: a user's workflow running in it stays open.
    other = tmp_path / "other"
    other.mkdir()
    _open_elsewhere(tmp_path / "lib" / "w.json", other / "workflows" / "w")
    client.post("/api/workflow/working-dir", json={"config_outputs_dir": str(other)})
    assert main.workflow.path == str(tmp_path / "lib" / "w.json")


def test_a_calibration_steps_tab_is_the_previous_best_fit_in_another_working_dir(
        client, fake_runs, tmp_path):
    """A study opened as a calibration step's tab (Workflow tab) shows that step's best fit,
    so MCMC there starts from it, though this session has not calibrated and the working
    dir it runs in has no calibration of its own."""
    first, second = tmp_path / "w1", tmp_path / "w2"
    model_id = _setup(client)
    assert _calibrate(client, model_id, first)["state"] == "done"
    step_dir = first / "workflow" / "study" / "output" / "calibration-1"
    calibration_mod.calibration.reset()           # a new session
    # what /api/workflow/view records for a calibration step's tab
    main._get_model(model_id).opened_calibration = {
        "results_dir": str(step_dir / "param_id"), "step": "calibration-1",
        "workflow": str(first / "workflow" / "study" / "calibration_workflow.json")}
    best = dict(zip(QNAMES, [1.0, 0.5, 0.25, 2.0]))
    record = main._get_model(model_id)
    assert main._previous_best_fit(record, {"config_outputs_dir": str(second)}) == best

    _run(client, "uq", {"model_id": model_id, "settings": {
        "config_outputs_dir": str(second), "method": "mcmc", "num_steps": 20,
        "num_walkers": 8}})
    steps = _steps(second)
    start = steps[steps["mcmc-1"]["result_from"]]
    assert start["kind"] == "set"
    assert {e["parameter"]: e["value"] for e in start["set"]} == best
    assert "calibration step calibration-1" in start["set"][0]["reason"]


def test_the_target_is_built_after_cas_cellml_model_submodule_is_imported(study_workflow_on):
    """CA's package exports a ``cellml_model`` function and has a ``cellml_model`` submodule;
    importing the submodule (CA's calibrated-CellML writer does, in the server process)
    rebinds the package's name to the module."""
    import importlib

    from ca_imports import resolved_name

    try:
        importlib.import_module(resolved_name("calibration_workflow.cellml_model"))
    except ImportError:
        pytest.skip("this libcuflynx has no calibration_workflow.cellml_model module")
    target = study_workflow.target_model(str(LV_MODEL_PATH), "cellml")
    assert target["cellml_model_path"] == str(LV_MODEL_PATH)


def test_set_steps_are_points_exactly_when_the_ca_schema_has_the_key(
        client, fake_runs, tmp_path, monkeypatch):
    model_id = _setup(client)
    for supported, work in ((True, tmp_path / "with"), (False, tmp_path / "without")):
        monkeypatch.setattr(study_workflow, "point_steps", lambda s=supported: s)
        assert _calibrate(client, model_id, work, start_from="current")["state"] == "done"
        sliders = _steps(work)["sliders-1"]
        assert sliders.get("point") == (True if supported else None)


def test_the_point_probe_reads_the_ca_workflow_schema(monkeypatch):
    import types

    def schema(properties):
        return types.SimpleNamespace(
            CALIBRATION_WORKFLOW_SCHEMA="calibration_workflow",
            load_schema=lambda name: {"$defs": {"step": {"properties": properties}}})

    set_ca_module(monkeypatch, "schemas", schema({"id": {}, "set": {}, "point": {}}))
    assert study_workflow.point_steps() is True
    set_ca_module(monkeypatch, "schemas", schema({"id": {}, "set": {}}))
    assert study_workflow.point_steps() is False
    set_ca_module(monkeypatch, "schemas", None)          # a CA with no schemas package
    assert study_workflow.point_steps() is False


# -- reading a uq step's posterior ------------------------------------------------------

def test_a_stored_distribution_reads_as_the_uq_panels_marginals(tmp_path):
    import numpy as np

    import ca_run_history

    d = tmp_path / "distribution"
    d.mkdir()
    rng = np.random.default_rng(0)
    np.save(d / "samples.npy", np.column_stack([rng.normal(2, 0.1, 500),
                                               rng.normal(5, 1.0, 500)]))
    (d / "distribution.json").write_text(json.dumps({"format_version": 1, "parameters": [
        {"targets": [["A", "p"]], "min": 0, "max": 10, "transform": "logit"},
        {"targets": [["B", "q"], ["C", "q"]], "min": 0, "max": 10, "transform": "logit"}]}))

    p, q = ca_run_history.stored_distribution(str(d))
    assert p["qname"] == "A/p" and q["qname"] == "B/q"
    assert p["mean"] == pytest.approx(2, abs=0.05) and q["std"] == pytest.approx(1, abs=0.1)
    assert sum(p["counts"]) == 500 and len(p["bins"]) == ca_run_history.NUM_BINS + 1
    assert ca_run_history.stored_distribution(str(tmp_path / "missing")) is None


def test_a_laplace_step_result_reads_as_normal_marginals():
    import ca_run_history

    (a, b) = ca_run_history.laplace_marginals([1.0, 3.0], [[0.04, 0.0], [0.0, 1.0]],
                                              ["A/p", "B/q"])
    assert (a["qname"], a["mean"], a["std"]) == ("A/p", 1.0, pytest.approx(0.2))
    assert b["q95"] == pytest.approx(3.0 + 1.6448536, rel=1e-6)
    assert ca_run_history.laplace_marginals([1.0], [[1.0, 0.0], [0.0, 1.0]]) is None


#: What CA stored for Lotka-Volterra's 4 parameters fitted to 2 observables: the inverse
#: Hessian is indefinite, every std NaN, and 1179 of 2000 draws fell outside the bounds.
LV_LAPLACE = {
    "mean": [1.3654835, 0.3988897, 0.6737314, 1.7019225],
    "covariance": [[-34.96, 0.9997, 1.3327, -16.673], [0.9997, -0.02623, -0.03189, 0.5143],
                   [1.3327, -0.03189, -0.04039, 0.6517], [-16.673, 0.5143, 0.6517, -8.2805]],
    "std": [float("nan")] * 4, "samples_outside_bounds": 1179}


def test_an_indefinite_laplace_covariance_reads_as_not_identifiable_never_std_0():
    import ca_run_history

    marginals = ca_run_history.laplace_marginals(
        LV_LAPLACE["mean"], LV_LAPLACE["covariance"], QNAMES, LV_LAPLACE["std"])
    assert [m["qname"] for m in marginals] == QNAMES
    for m, mean in zip(marginals, LV_LAPLACE["mean"]):
        assert m["not_identifiable"] == "not identifiable (covariance not positive definite)"
        assert (m["std"], m["q05"], m["q95"], m["bins"]) == (None, None, None, [])
        assert m["mean"] == m["q50"] == mean
    json.dumps(marginals, allow_nan=False)          # the status payload carries no NaN

    # per parameter: CA's NaN std, or a variance that is not positive, marks that one only
    a, b, c = ca_run_history.laplace_marginals(
        [1.0, 2.0, 3.0], [[0.04, 0, 0], [0, 1.0, 0], [0, 0, -1.0]], ["A/p", "B/q", "C/r"],
        [0.2, float("nan"), float("nan")])
    assert a["std"] == pytest.approx(0.2) and "not_identifiable" not in a
    assert b["std"] is None and c["std"] is None and "not_identifiable" in c
    (d,) = ca_run_history.laplace_marginals([1.0], [[-1.0]], ["D/s"])   # no std from CA
    assert d["std"] is None and d["not_identifiable"]


def test_a_laplace_steps_draws_outside_the_bounds_are_counted(tmp_path):
    import numpy as np

    step_dir, dist = tmp_path / "laplace-1", tmp_path / "laplace-1" / "distribution"
    dist.mkdir(parents=True)
    np.save(dist / "samples.npy", np.zeros((821, 4)))
    result = {"step": "laplace-1", "status": "done", "method": "laplace",
              "parameters": QNAMES, "laplace": LV_LAPLACE, "distribution_dir": str(dist)}
    (step_dir / "step_result.json").write_text(json.dumps(result))
    job = uq_mod.UQJob("j", str(tmp_path))
    job.study_step = {"step_dir": str(step_dir)}

    assert uq_mod.UQManager._study_outside_bounds(job) == {"count": 1179, "of": 2000}
    params = uq_mod.UQManager._study_params(job)
    assert all(p["std"] is None and p["not_identifiable"] for p in params)
    (dist / "samples.npy").unlink()
    assert uq_mod.UQManager._study_outside_bounds(job) == {"count": 1179, "of": None}
    del result["laplace"]["samples_outside_bounds"]
    (step_dir / "step_result.json").write_text(json.dumps(result))
    assert uq_mod.UQManager._study_outside_bounds(job) is None


# -- the direct runners, where a run has no workflow form ---------------------------------

def _direct(tmp_path):
    script = tmp_path / "direct.py"
    script.write_text(DIRECT_RUNNER)
    calibration_mod.calibration.runner_path = str(script)


def test_a_libcuflynx_without_the_workflow_features_keeps_the_direct_runners(
        client, monkeypatch, tmp_path):
    """An older libcuflynx (no CellML workflow model, no uq step): every run is on its direct
    runner as before, and the run log says why once."""
    import study_workflow

    monkeypatch.setenv("CUFLYNX_STUDY_WORKFLOW", "1")
    monkeypatch.setattr(study_workflow, "unavailable_reason",
                        lambda: "this libcuflynx's calibration workflows have no uq step")
    _direct(tmp_path)
    work = tmp_path / "w"
    model_id = _setup(client)
    first = _calibrate(client, model_id, work)
    second = _calibrate(client, model_id, work)

    assert "direct runner" in first["lines"]
    assert not (work / "workflow").exists()
    notes = [ln for ln in first["lines"] if ln.startswith("Study workflow:")]
    assert len(notes) == 1 and "have no uq step" in notes[0]
    assert not [ln for ln in second["lines"] if ln.startswith("Study workflow:")]
    assert first["study_step"] is None


def _held_out_obs() -> dict:
    obs = json.loads(LV_OBS_DATA_PATH.read_text())
    obs["prediction_items"] = [{"data_item_name": "x_final", "data_type": "constant",
                                "operation": "max", "operands": [f"{LV}/x"],
                                "unit": "dimensionless", "experiment_idx": 0,
                                "value": 3.0, "std": 0.1}]
    return obs


def _steps_validate(monkeypatch, validates: bool):
    real = study_workflow.step_records
    monkeypatch.setattr(study_workflow, "step_records", lambda kind, output: (
        validates if (kind, output) == ("calibration", "validation_results")
        else real(kind, output)))


def test_held_out_data_keeps_the_direct_calibration_on_an_older_ca(
        client, study_workflow_on, tmp_path, monkeypatch):
    _steps_validate(monkeypatch, False)
    _direct(tmp_path)
    work = tmp_path / "w"
    model_id = _setup(client, _held_out_obs())
    status = _calibrate(client, model_id, work)

    assert "direct runner" in status["lines"]
    assert any("held-out data" in ln for ln in status["lines"])
    assert not (work / "workflow").exists()


def test_held_out_data_is_a_calibration_step_when_ca_validates_in_steps(
        client, fake_runs, tmp_path, monkeypatch):
    """CA #672: a calibration step validates its best fit against the held-out items, so
    the run is recorded like any other."""
    _steps_validate(monkeypatch, True)
    work = tmp_path / "w"
    model_id = _setup(client, _held_out_obs())
    status = _calibrate(client, model_id, work)

    assert not any("held-out data" in ln for ln in status["lines"]), status["lines"]
    assert "direct runner" not in status["lines"]
    assert "calibration-1" in _steps(work)


CA_CELLML_MODEL_TYPES = ("cellml", "python", "casadi_python", "aadc_python")


@pytest.mark.parametrize("types, recorded", [
    (CA_CELLML_MODEL_TYPES, {"cellml", "python", "casadi_python", "aadc_python"}),
    (("cellml",), {"cellml"}),           # a CA from before it generated other backends
])
def test_the_model_types_recorded_are_those_ca_generates_from_a_cellml(
        study_workflow_on, monkeypatch, types, recorded):
    monkeypatch.setattr(study_workflow, "cellml_model_types", lambda: types)
    for model_type in ("cellml", "python", "casadi_python", "aadc_python", "cpp"):
        reason = study_workflow.direct_reason(model_type)
        assert (reason is None) == (model_type in recorded), (model_type, reason)
    assert study_workflow.direct_reason("external_python") is None
    assert "cpp model type" in study_workflow.direct_reason("cpp")


def test_a_generated_models_workflow_model_is_its_cellml_not_the_py(
        study_workflow_on, monkeypatch):
    """CA generates the step's backend from the CellML, so the target names the CellML even
    though the run itself is handed the generated .py."""
    monkeypatch.setattr(study_workflow, "cellml_model_types", lambda: CA_CELLML_MODEL_TYPES)
    target = main._study_target({"model_type": "python", "model_path": "/gen/LV.py",
                                 "cellml_model_path": str(LV_MODEL_PATH)})
    assert target == study_workflow.target_model(str(LV_MODEL_PATH), "cellml")


@pytest.mark.integration
def test_a_generated_python_model_is_a_workflow_step_from_its_cellml(
        client, fake_runs, tmp_path, monkeypatch):
    # the run generates the Python model with CA's generators, which import scipy: the
    # integration tier has it, the unit tier does not
    pytest.importorskip("scipy")
    import engine as engine_mod

    if "python" not in study_workflow.cellml_model_types():
        pytest.skip("this libcuflynx runs a CellML workflow model as cellml only (CA #671)")
    work = tmp_path / "w"
    model_id = _setup(client)
    engine_mod.engine.model_type = "python"
    status = _calibrate(client, model_id, work)

    assert not any("not recorded" in ln for ln in status["lines"]), status["lines"]
    workflow = _workflow(work)
    assert workflow["target"]["cellml_model_path"].endswith(".cellml")
    step = _steps(work)["calibration-1"]
    assert step["model"]["cellml_model_path"].endswith(".cellml")
    assert step["settings"]["model_type"] == "python"


@pytest.mark.integration
def test_a_generated_python_model_keeps_the_direct_runner_on_an_older_ca(
        client, study_workflow_on, tmp_path, monkeypatch):
    pytest.importorskip("scipy")
    import engine as engine_mod

    monkeypatch.setattr(study_workflow, "cellml_model_types", lambda: ("cellml",))
    _direct(tmp_path)
    work = tmp_path / "w"
    model_id = _setup(client)
    engine_mod.engine.model_type = "python"
    status = _calibrate(client, model_id, work)

    assert "direct runner" in status["lines"]
    assert any("python model type" in ln for ln in status["lines"])
    assert not (work / "workflow").exists()


def test_a_run_writes_the_calibrated_values_when_it_leaves_the_workflow_complete(
        client, fake_runs, tmp_path):
    """The study's target is a CellML model, so a run writes ``<stem>_calibrated_parameters
    .json`` and the calibrated CellML beside it -- unless an earlier step has no done
    result, as CA refuses that write for an incomplete workflow."""
    work = tmp_path / "w"
    model_id = _setup(client)
    _calibrate(client, model_id, work, start_from="current")
    assert fake_runs()[-1]["write_calibrated"] is True

    # an earlier step that failed (or was cancelled) has no done result
    (work / "workflow" / "study" / "output" / "calibration-1" / "step_result.json").write_text(
        json.dumps({"step": "calibration-1", "status": "failed"}))
    _run(client, "sensitivity", {"model_id": model_id, "settings": {
        "config_outputs_dir": str(work), "method": "sobol", "num_samples": 8}})
    assert fake_runs()[-1]["write_calibrated"] is False


def test_the_identifiability_tabs_laplace_options_reach_the_uq_step(client, fake_runs, tmp_path):
    """The Identifiability tab's Laplace runs as a uq step with the tab's ia_options, not a
    bare {"method": "Laplace"}."""
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    _run(client, "uq", {"model_id": model_id, "settings": {
        "config_outputs_dir": str(work), "method": "laplace",
        "ia_options": {"method": "Laplace", "gradient_source": "FD",
                       "sub_method": "numdifftools_finite_diff", "num_points": None}}})

    assert _steps(work)["laplace-1"]["settings"]["ia_options"] == {
        "method": "Laplace", "gradient_source": "FD", "sub_method": "numdifftools_finite_diff"}


DIRECT_UQ_RUNNER = """
print("direct uq runner", flush=True)
print("__UQ_FAILED__ direct", flush=True)
"""


def _steps_profile(monkeypatch, records: bool):
    real = study_workflow.step_records
    monkeypatch.setattr(study_workflow, "step_records", lambda kind, output: (
        records if (kind, output) == ("identifiability", "profile_likelihood_dir")
        else real(kind, output)))


def test_a_profile_likelihood_is_an_identifiability_step(client, fake_runs, tmp_path,
                                                         monkeypatch):
    """CA #673: an identifiability step records its profile likelihood, so the run is a step
    at the calibration's best fit, and the panel reads the profiles CA recorded for it."""
    _steps_profile(monkeypatch, True)
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    ia = {"method": "profile_likelihood", "num_points": 3}
    status = _run(client, "uq", {"model_id": model_id, "settings": {
        "config_outputs_dir": str(work), "method": "laplace", "ia_options": ia}})

    assert status["state"] == "done", status["lines"]
    step = _steps(work)["profile-likelihood-1"]
    assert step["kind"] == "identifiability"
    assert step["settings"]["ia_options"]["method"] == "profile_likelihood"
    assert step["result_from"] == "calibration-1"
    # its re-calibrations run with a budget (the method's own when the panel gave none):
    # CA's GA refuses a step with no optimiser_options.num_calls_to_function
    assert step["settings"]["param_id_method"] == optimiser_budget.default_method()
    assert step["settings"]["optimiser_options"]["num_calls_to_function"] > 0
    assert [p["param_name"] for p in status["profiles"]] == [QNAMES[0]]
    assert status["profiles"][0]["ci_95"] == {"lower": 0.8, "upper": 1.2}


def test_a_profile_likelihood_on_the_emulator_keeps_the_direct_uq_runner(
        client, fake_runs, tmp_path, monkeypatch):
    _steps_profile(monkeypatch, True)
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    script = tmp_path / "direct_uq.py"
    script.write_text(DIRECT_UQ_RUNNER)
    uq_mod.uq.runner_path = str(script)
    monkeypatch.setattr(main, "_emulator_run_config", lambda *a, **k: {"use_emulator": True})
    status = _run(client, "uq", {"model_id": model_id, "settings": {
        "config_outputs_dir": str(work), "method": "laplace",
        "ia_options": {"method": "profile_likelihood", "num_points": 3}}})
    assert "direct uq runner" in status["lines"]
    assert any("emulator" in ln for ln in status["lines"] if ln.startswith("Study workflow:"))


def test_a_profile_likelihood_keeps_the_direct_uq_runner_on_an_older_ca(
        client, fake_runs, tmp_path, monkeypatch):
    """Without CA #673 a profile likelihood is not a step: it runs on the direct runner, whose
    files the UQ panel reads the profiles from, and the run log says why."""
    _steps_profile(monkeypatch, False)
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    script = tmp_path / "direct_uq.py"
    script.write_text(DIRECT_UQ_RUNNER)
    uq_mod.uq.runner_path = str(script)
    status = _run(client, "uq", {"model_id": model_id, "settings": {
        "config_outputs_dir": str(work), "method": "laplace",
        "ia_options": {"method": "profile_likelihood", "num_points": 3}}})

    assert "direct uq runner" in status["lines"]
    assert any("profile likelihood" in ln for ln in status["lines"]
               if ln.startswith("Study workflow:"))
    assert "laplace-1" not in _steps(work)


def test_the_runner_config_names_the_workflow_as_a_str_when_ca_gives_a_path(tmp_path):
    """Newer libcuflynx's WorkflowBuilder.path is a pathlib.Path: the config is JSON (the
    runner's argv[1]) and its workflow is compared with paths read back from it."""
    import json
    from pathlib import Path

    import study_workflow

    class Builder:
        name = "study"
        path = Path(tmp_path) / "workflow" / "calibration_workflow.json"
        steps = ["sobol-1"]

        def to_dict(self):
            return {"steps": []}

        def write(self):
            pass

    plan = study_workflow.Plan(Builder(), str(tmp_path))
    plan.added = ["sobol-1"]
    config = plan.runner_config({})
    json.dumps(config)
    assert config["workflow"] == config["study_step"]["workflow"] == str(Builder.path)
    assert plan.path == str(Builder.path) and plan.write() == str(Builder.path)


# -- which workflows a working dir has, and which one opens ---------------------------------

def _workflow_at(path: Path, name: str) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"workflow_name": name, "steps": [{"id": "fit"}]}))
    return str(path)


def _cam_workflow(repo: Path, model="enterocyte") -> str:
    return _workflow_at(repo / "system_models" / "cellular" / model / "parameterisations"
                        / "uncalibrated" / f"{model}_calibration_workflow.json", model)


def test_a_repo_roots_workflow_is_found_where_cam_keeps_it(tmp_path):
    repo = tmp_path / "repo"
    cam = _cam_workflow(repo)
    assert study_workflow.workflow_files(str(repo)) == [cam]
    assert study_workflow.workflow_path(str(repo)) == cam
    assert study_workflow.working_dir_of(cam) == str(repo)
    # its runs go beside it, in the personalisation's folder, where CA's command writes them
    assert study_workflow.run_dir(cam, "enterocyte", str(repo)) == os.path.join(
        os.path.dirname(cam), "output")
    # the model's own folder as the working dir finds it too
    model_dir = repo / "system_models" / "cellular" / "enterocyte"
    assert study_workflow.workflow_files(str(model_dir)) == [cam]
    assert study_workflow.working_dir_of(cam) == str(repo)


def test_a_workflow_is_found_in_its_personalisations_folder(tmp_path):
    """A personalisation's workflow lives in its own folder: default/, or its name."""
    repo = tmp_path / "repo"
    params = repo / "system_models" / "cellular" / "enterocyte" / "parameterisations"
    default = _workflow_at(params / "default" / "calibration_workflow.json", "enterocyte")
    named = _workflow_at(params / "rabbit_ileum" / "calibration_workflow.json", "rabbit")
    assert sorted(study_workflow.workflow_files(str(repo))) == sorted([default, named])
    assert sorted(study_workflow.workflow_files(str(params.parent))) == sorted([default, named])
    assert study_workflow.working_dir_of(default) == str(repo)


def test_a_fresh_clone_reload_opens_its_cam_workflow_with_no_error(client, opened_files, tmp_path):
    repo = tmp_path / "repo"
    cam = _cam_workflow(repo)
    found = client.get("/api/working-dir/load", params={"dir": str(repo)}).json()
    assert found["study_workflow"] == {"path": cam, "opened": True}
    assert opened_files == [cam]
    assert not found.get("error")


def test_a_reload_with_several_workflows_asks_which_and_remembers_the_answer(
        client, opened_files, tmp_path):
    repo = tmp_path / "repo"
    cam = _cam_workflow(repo)
    own = _workflow_at(repo / "workflow" / "study" / "calibration_workflow.json", "study")
    os.utime(cam, (1, 1))                       # the study workflow is the latest

    found = client.get("/api/working-dir/load", params={"dir": str(repo)}).json()
    assert opened_files == []
    assert found["study_workflow"]["chosen"] == own
    assert {c["path"] for c in found["study_workflow"]["choices"]} == {cam, own}
    assert [c["name"] for c in found["study_workflow"]["choices"]] == ["study", "enterocyte"]

    found = client.get("/api/working-dir/load",
                       params={"dir": str(repo), "workflow": cam}).json()
    assert found["study_workflow"] == {"path": cam, "opened": True}
    assert opened_files == [cam]
    # remembered for the folder: offered first next time, and opened when it is set
    assert study_workflow.workflow_path(str(repo)) == cam
    found = client.get("/api/working-dir/load", params={"dir": str(repo)}).json()
    assert found["study_workflow"]["chosen"] == cam
    main.workflow.reset()
    client.post("/api/workflow/working-dir", json={"config_outputs_dir": str(repo)})
    assert opened_files[-1] == cam


def test_a_workflow_named_that_is_not_the_folders_is_not_remembered(
        client, opened_files, tmp_path):
    repo = tmp_path / "repo"
    _cam_workflow(repo)
    _workflow_at(repo / "workflow" / "study" / "calibration_workflow.json", "study")
    elsewhere = _workflow_at(tmp_path / "other" / "workflow" / "x" / "calibration_workflow.json", "x")
    found = client.get("/api/working-dir/load",
                       params={"dir": str(repo), "workflow": elsewhere}).json()
    assert opened_files == []
    assert len(found["study_workflow"]["choices"]) == 2
    assert study_workflow.chosen_workflow(str(repo)) is None


def test_a_workflow_opened_by_path_is_remembered_for_its_working_dir(
        client, opened_files, tmp_path):
    repo = tmp_path / "repo"
    cam = _cam_workflow(repo)
    _workflow_at(repo / "workflow" / "study" / "calibration_workflow.json", "study")
    os.utime(cam, (1, 1))
    client.post("/api/workflow/load", json={"path": cam, "working_dir": str(repo)})
    assert study_workflow.chosen_workflow(str(repo)) == cam


# -- where a workflow's runs go: one folder with the workflow (T-0317) ----------------------
def test_a_study_workflows_runs_are_in_its_own_folder(tmp_path):
    work = tmp_path / "w"
    path = _workflow_at(work / "workflow" / "study" / "calibration_workflow.json", "study")
    run = work / "workflow" / "study" / "output"
    assert study_workflow.run_dir(path, "study", str(work)) == str(run)
    assert study_workflow.run_dirs(str(work)) == []          # nothing has run yet
    run.mkdir(parents=True)
    assert study_workflow.run_dirs(str(work)) == [str(run)]


def test_an_older_working_dirs_runs_stay_where_they_are(tmp_path):
    """A working dir from before 0.8.0 keeps a workflow's runs in workflows/<name>/: they are
    still used (and reused by the next run), and nothing is moved."""
    work = tmp_path / "w"
    path = _workflow_at(work / "workflow" / "study" / "calibration_workflow.json", "study")
    legacy = work / "workflows" / "study"
    (legacy / "calibration-1").mkdir(parents=True)
    assert study_workflow.run_dir(path, "study", str(work)) == str(legacy)
    assert study_workflow.run_dirs(str(work)) == [str(legacy)]
    # once runs exist in the workflow's own folder, they are the ones used
    new = work / "workflow" / "study" / "output"
    new.mkdir(parents=True)
    assert study_workflow.run_dir(path, "study", str(work)) == str(new)
    assert study_workflow.run_dirs(str(work)) == [str(new), str(legacy)]


def _ran(folder: Path, workflow_file) -> None:
    """``folder`` holds a run of ``workflow_file``, as CA's workflow_result.json records it."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "workflow_result.json").write_text(json.dumps({"workflow_file": str(workflow_file)}))


def test_a_workflow_from_outside_the_working_dir_runs_in_a_folder_of_its_own(tmp_path):
    """Under <W>/workflow/, named for the workflow and keyed by its file, so two outside
    workflows of one name never share runs (#812)."""
    work = tmp_path / "w"
    library = _workflow_at(tmp_path / "lib" / "kir_workflow.json", "kir")
    other = _workflow_at(tmp_path / "lib2" / "kir_workflow.json", "kir")
    run = Path(study_workflow.run_dir(library, "kir", str(work)))
    assert run.name == "output" and run.parent.parent == work / "workflow"
    assert run.parent.name.startswith("kir-")
    assert study_workflow.run_dir(library, "kir", str(work)) == str(run)
    assert study_workflow.run_dir(other, "kir", str(work)) != str(run)
    # it is no workflow of the working dir
    run.mkdir(parents=True)
    (run / "calibration_workflow.json").write_text(Path(library).read_text())
    assert study_workflow.list_workflows(str(work)) == []
    # with no working dir: output/ beside the file
    assert study_workflow.run_dir(library, "kir") == str(tmp_path / "lib" / "output")


@pytest.mark.skipif(sys.platform.startswith("win"), reason="symbolic links need privileges")
def test_a_symbolic_link_changes_no_workflows_run_folder(tmp_path):
    """The working dir's own workflow runs in its own folder when the working dir or the
    file is named through a symbolic link, and an outside workflow keeps one folder by its
    real path or a link's (#812)."""
    work, link = tmp_path / "w", tmp_path / "L"
    own = _workflow_at(work / "workflow" / "study" / "calibration_workflow.json", "study")
    link.symlink_to(work, target_is_directory=True)
    shared = work / "workflow" / "study" / "output"
    _ran(shared, own)
    by_link = str(link / "workflow" / "study" / "calibration_workflow.json")
    for path, folder in ((own, link), (by_link, work), (by_link, link)):
        assert os.path.realpath(study_workflow.run_dir(path, "study", str(folder))) == str(shared)
    outside = _workflow_at(tmp_path / "lib" / "kir_workflow.json", "kir")
    (tmp_path / "lib_link").symlink_to(tmp_path / "lib", target_is_directory=True)
    run = study_workflow.run_dir(outside, "kir", str(work))
    _ran(Path(run), outside)
    assert study_workflow.run_dir(str(tmp_path / "lib_link" / "kir_workflow.json"), "kir",
                                  str(work)) == run


@pytest.mark.skipif(sys.platform.startswith("win"), reason="symbolic links need privileges")
def test_a_study_folder_linked_in_from_another_place_is_the_working_dirs_own(tmp_path):
    """<W>/workflow/study as a symbolic link to a folder elsewhere (another disk) is still
    the working dir's own workflow: its runs stay in its output/ and are listed (#812)."""
    work, disk = tmp_path / "w", tmp_path / "disk" / "study"
    _workflow_at(disk / "calibration_workflow.json", "study")
    (work / "workflow").mkdir(parents=True)
    (work / "workflow" / "study").symlink_to(disk, target_is_directory=True)
    own = str(work / "workflow" / "study" / "calibration_workflow.json")
    shared = work / "workflow" / "study" / "output"
    _ran(shared, own)
    assert study_workflow.run_dir(own, "study", str(work)) == str(shared)
    assert study_workflow.list_workflows(str(work)) != []


def test_a_workflow_on_another_drive_is_outside_the_working_dir(tmp_path, monkeypatch):
    """Paths on two Windows drives have no common path (commonpath raises ValueError): a
    workflow on D: with the working dir on C: is outside it, and its run folder is found."""
    from pathlib import PureWindowsPath as W
    assert not study_workflow._within(W("D:/lib/kir_workflow.json"), W("C:/w"))
    assert study_workflow._within(W("c:/W/workflow/study/calibration_workflow.json"), W("C:/w"))
    assert not study_workflow._within(W("C:/w2/x.json"), W("C:/w"))

    def other_drive(paths):
        raise ValueError("Paths don't have the same drive")
    monkeypatch.setattr(os.path, "commonpath", other_drive)
    work = tmp_path / "w"
    outside = _workflow_at(tmp_path / "lib" / "kir_workflow.json", "kir")
    run = Path(study_workflow.run_dir(outside, "kir", str(work)))
    assert run.parent.parent == work / "workflow" and run.parent.name.startswith("kir-")


def test_an_outside_workflow_never_runs_into_the_working_dirs_workflow_of_its_name(tmp_path):
    """The working dir's workflow "study" keeps <W>/workflow/study/output to itself, also
    when an earlier run of the outside workflow left its results there (#812)."""
    work = tmp_path / "w"
    own = _workflow_at(work / "workflow" / "study" / "calibration_workflow.json", "study")
    outside = _workflow_at(tmp_path / "elsewhere" / "calibration_workflow.json", "study")
    shared = work / "workflow" / "study" / "output"
    _ran(shared, own)
    assert study_workflow.run_dir(own, "study", str(work)) == str(shared)
    assert not Path(study_workflow.run_dir(outside, "study", str(work))).is_relative_to(
        shared.parent)
    _ran(shared, outside)
    assert not Path(study_workflow.run_dir(outside, "study", str(work))).is_relative_to(
        shared.parent)


def test_an_outside_workflow_reopens_only_its_own_runs_in_its_name_folder(tmp_path):
    """Runs an outside workflow made in <W>/workflow/<name>/output before #812 open again
    when they are its own; another file's, or runs that do not say whose, are never written."""
    work = tmp_path / "w"
    library = _workflow_at(tmp_path / "lib" / "kir_workflow.json", "kir")
    shared = work / "workflow" / "kir" / "output"
    shared.mkdir(parents=True)
    assert Path(study_workflow.run_dir(library, "kir", str(work))).parent.name != "kir"
    _ran(shared, tmp_path / "lib2" / "kir_workflow.json")
    assert Path(study_workflow.run_dir(library, "kir", str(work))).parent.name != "kir"
    _ran(shared, library)
    assert study_workflow.run_dir(library, "kir", str(work)) == str(shared)
    # an older working dir's <W>/workflows/<name>/ likewise
    legacy = work / "workflows" / "kir"
    stranger = _workflow_at(tmp_path / "lib3" / "kir_workflow.json", "kir")
    _ran(legacy, library)
    assert study_workflow.run_dir(stranger, "kir", str(work)) != str(legacy)


def test_a_run_from_cas_command_is_still_found(tmp_path):
    """cuflynx-calibration-workflow without --output-dir, run in the workflow's folder,
    writes workflow_output/<name>/ beside the file: the app keeps reading and running there,
    until its own output/ exists."""
    work = tmp_path / "w"
    path = _workflow_at(work / "workflow" / "study" / "calibration_workflow.json", "study")
    ca = work / "workflow" / "study" / "workflow_output" / "study"
    (ca / "calibration-1").mkdir(parents=True)
    assert study_workflow.run_dir(path, "study", str(work)) == str(ca)
    assert study_workflow.run_dir(path, "study") == str(ca)
    assert study_workflow.run_dirs(str(work)) == [str(ca)]
    new = work / "workflow" / "study" / "output"
    new.mkdir()
    assert study_workflow.run_dir(path, "study", str(work)) == str(new)


def test_the_run_folder_names_the_study_once(tmp_path):
    """<W>/workflow/study/output, not workflow/study/workflow_output/study (R-0143)."""
    work = tmp_path / "w"
    path = _workflow_at(work / "workflow" / "study" / "calibration_workflow.json", "study")
    run = study_workflow.run_dir(path, "study", str(work))
    assert os.path.relpath(run, work).split(os.sep) == ["workflow", "study", "output"]


def test_an_emulation_step_keeps_the_quality_the_user_accepts(
        client, fake_runs, tmp_path, monkeypatch):
    """`min_r2` is an emulator setting: libcuflynx saves it in the bundle, and a run on the
    emulator reads it there. Dropping it trained every emulator at the default 0.9, so a run
    on one the user had accepted at a lower R2 was refused. The run's folder, under any of
    its wire names, is no emulator setting."""
    monkeypatch.setattr(main.emulator, "study_runner_path",
                        sensitivity_mod.sensitivity.study_runner_path)
    work = tmp_path / "w"
    model_id = _setup(client)
    r = client.post("/api/emulator/train", json={"model_id": model_id, "settings": {
        "working_dir": str(work), "num_train_samples": 16, "min_r2": 0.5}})
    assert r.status_code == 200, r.text
    deadline = time.time() + 180  # a first run compiles the model
    while client.get(f"/api/emulator/{r.json()['job_id']}/status").json()["state"] == "running":
        assert time.time() < deadline, "emulator training did not finish"
        time.sleep(0.05)

    (step,) = _steps(work).values()
    assert step["kind"] == "emulation"
    emu = step["settings"]["emulator_settings"]
    assert emu["min_r2"] == 0.5 and emu["num_train_samples"] == 16
    assert not {"working_dir", "output_dir", "outputs_dir", "config_outputs_dir"} & set(emu)


def test_a_module_array_models_parameters_path_is_resolved_too(tmp_path):
    """A step run from its tab is on its own model: every file path of it, its parameters
    file's too, is made absolute against the workflow's folder, not left for the run's
    temp folder to resolve (#614)."""
    folder = tmp_path / "workflow" / "study"
    model = {"module_array": "../../modules/m_module_array.json",
             "parameters": "../../modules/m_parameters.json"}
    resolved = study_workflow.resolved_model(model, str(folder))
    assert resolved == {"module_array": str(tmp_path / "modules" / "m_module_array.json"),
                        "parameters": str(tmp_path / "modules" / "m_parameters.json")}


def test_a_new_working_dir_closes_a_workflow_opened_in_another(client, tmp_path):
    """A workflow opened from a folder of the working dir that is not a study workflow's
    (check 28's working-dir/wf/) closes when another working dir is chosen and the user
    says "close", though that one has no study workflow; returning to the one it was opened
    in (a reload) keeps it with nothing asked."""
    work, other = tmp_path / "working-dir", tmp_path / "working-dir-prefix"
    other.mkdir()
    opened = work / "wf" / "calibration_workflow.json"
    _open_elsewhere(opened, work / "wf" / "output")
    main.workflow.opened_in = str(work)

    client.post("/api/workflow/working-dir", json={"config_outputs_dir": str(work)})
    assert main.workflow.path == str(opened)

    _open_elsewhere(opened, tmp_path / "runs")
    main.workflow.opened_in = str(work)
    asked = client.post("/api/workflow/working-dir", json={"config_outputs_dir": str(other)})
    assert asked.json()["would_close"]["to"] == str(other)
    assert main.workflow.loaded
    client.post("/api/workflow/working-dir",
                json={"config_outputs_dir": str(other), "action": "close"})
    assert not main.workflow.loaded


# ---- which calibration "the previous best fit" is (#850) -------------------------------

def _done_calibration(work, step, finished) -> None:
    """Give calibration `step` the step result libcuflynx writes, with the files it was fitted
    to and their hashes."""
    folder, raw = _workflow_dir(work), _steps(work)[step]
    step_dir = folder / "output" / step
    inputs = {key: {"path": str((folder / raw[key]).resolve()),
                    "sha256": hashlib.sha256((folder / raw[key]).read_bytes()).hexdigest()}
              for key in ("obs_data", "params_for_id")}
    (step_dir / "step_result.json").write_text(json.dumps({
        "step": step, "kind": "calibration", "status": "done", "finished": finished,
        "inputs": inputs, "param_id_output_dir": str(step_dir / "param_id" / "CMA-ES_case")}))


def _obs(value) -> dict:
    obs = json.loads(LV_OBS_DATA_PATH.read_text())
    obs["data_items"][0]["value"] = value
    return obs


@pytest.fixture
def two_fits(client, fake_runs, tmp_path):
    """The model loaded with obs_data A and calibrated (calibration-1), then loaded with B and
    calibrated as a new step (calibration-2, the latest): the working dir and both models."""
    work = tmp_path / "w"
    first, second = _setup(client, _obs(1.0)), _setup(client, _obs(2.0))
    assert _calibrate(client, first, work)["state"] == "done"
    _done_calibration(work, "calibration-1", "2026-12-30T10:00:00")
    assert _calibrate(client, second, work, workflow_target=NEW_STEP)["state"] == "done"
    _done_calibration(work, "calibration-2", "2026-12-30T11:00:00")
    return work, first, second


AT_BEST_FIT = [
    ("uq", {"method": "laplace"}),
    ("uq", {"method": "mcmc", "num_steps": 20, "num_walkers": 8}),
    ("uq", {"method": "laplace", "ia_options": {"method": "profile_likelihood"}}),
    ("sensitivity", {"method": "local", "nominal": "best_fit"}),
    ("calibration", {"start_from": "best_fit", "param_id_method": "CMA-ES",
                     "num_calls_to_function": 50, "workflow_target": NEW_STEP}),
]


def _at_best_fit(client, work, model_id, kind, settings) -> tuple[dict, str]:
    """The step the run adds, and its log."""
    before = set(_steps(work))
    done = _run(client, kind, {"model_id": model_id, "settings": {
        "config_outputs_dir": str(work), **settings}})
    (new,) = [s for i, s in _steps(work).items() if i not in before]
    return new, "\n".join(done.get("log") or done.get("lines") or [])


@pytest.mark.parametrize("kind,settings", AT_BEST_FIT)
@pytest.mark.parametrize("session", ["other", "new"])
def test_a_run_at_the_best_fit_takes_the_calibration_of_its_own_data(
        client, two_fits, kind, settings, session):
    """Not the workflow's latest, fitted to another obs_data, whether this session's last
    calibration was the other one or none has run."""
    work, first, _ = two_fits
    if session == "new":
        calibration_mod.calibration.reset()
    step, log = _at_best_fit(client, work, first, kind, settings)
    assert step.get("result_from", step.get("start_from")) == "calibration-1"
    assert "fitted to another" not in log


def test_the_latest_calibration_of_the_same_data_is_taken(client, two_fits):
    work, first, _ = two_fits
    assert _calibrate(client, first, work, workflow_target=NEW_STEP)["state"] == "done"
    _done_calibration(work, "calibration-3", "2026-12-30T12:00:00")
    calibration_mod.calibration.reset()
    step, _ = _at_best_fit(client, work, first, "uq", {"method": "laplace"})
    assert step["result_from"] == "calibration-3"


def test_data_changed_after_this_sessions_calibration_takes_the_one_fitted_to_it(
        client, two_fits):
    """The session's own last calibration was fitted to B; the model then gets A again."""
    work, _, second = two_fits
    client.post("/api/obs_data/upload", json={"model_id": second, "obs_data": _obs(1.0)})
    step, _ = _at_best_fit(client, work, second, "uq", {"method": "laplace"})
    assert step["result_from"] == "calibration-1"


@pytest.mark.parametrize("kind,settings", AT_BEST_FIT)
def test_no_calibration_of_the_runs_data_runs_and_says_so(client, two_fits, kind, settings):
    work, _, _ = two_fits
    third = _setup(client, _obs(3.0))
    step, log = _at_best_fit(client, work, third, kind, settings)
    assert step.get("result_from", step.get("start_from")) == "calibration-2"
    assert ("takes its best fit from calibration step calibration-2, which was fitted to "
            "another obs_data:") in log
    # and beside its result, so a reloaded page and a reopened study still say it
    said = client.get("/api/workflow").json()["status"]["steps"]
    warned = {step for step, row in said.items() if row.get("warning")}
    assert len(warned) == 1 and warned.isdisjoint({"calibration-1", "calibration-2"})
    assert "calibration-2, which was fitted to another obs_data" in said[warned.pop()]["warning"]


def test_fitted_to_reads_the_recorded_file_not_one_edited_since(tmp_path):
    from study_workflow import fitted_to

    fit, same, other = tmp_path / "fit.json", tmp_path / "same.json", tmp_path / "other.json"
    fit.write_text('{"a": 1}')
    same.write_text('{\n "a": 1\n}')
    other.write_text('{"a": 2}')
    sha = hashlib.sha256(fit.read_bytes()).hexdigest()
    folder = str(tmp_path)

    def says(path, run, step=None, sha=sha):
        result = {"inputs": {"obs_data": {"path": path, "sha256": sha}}} if path else None
        return fitted_to(result, step, folder, {"obs_data": [str(run)]})["obs_data"]

    assert says(str(fit), same) is True and says(str(fit), other) is False
    # a study moved since: the recorded path is gone, the step's file is what was fitted
    assert says("/gone/fit.json", same, {"obs_data": "fit.json"}) is True
    # edited in place since the fit: the run on the edited file is not the fit's
    assert says(str(other), other) is False
    # no step result (a calibration stopped early): the step's own file; else unknown
    assert says(None, same, {"obs_data": "fit.json"}) is True
    assert says(None, same) is None


# -- saving writes into the workflow file, never replaces it (#813) -------------------------

def _symlink_or_skip(link: Path, target: Path) -> None:
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("this system cannot make symbolic links")


def test_saving_through_a_symbolic_link_writes_the_file_it_points_to(tmp_path):
    real = tmp_path / "real" / "calibration_workflow.json"
    real.parent.mkdir()
    real.write_text(json.dumps({"workflow_name": "w", "steps": []}))
    link = tmp_path / "calibration_workflow.json"
    _symlink_or_skip(link, real)

    study_workflow._write_raw(str(link), {"workflow_name": "w", "steps": [{"id": "fit"}]})

    assert link.is_symlink()
    assert json.loads(real.read_text())["steps"] == [{"id": "fit"}]
    assert not (tmp_path / "calibration_workflow.json.tmp").exists()


@pytest.mark.skipif(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
                    reason="needs POSIX permissions and a non-root user")
def test_saving_keeps_the_files_permissions_and_refuses_a_read_only_file(tmp_path):
    path = tmp_path / "calibration_workflow.json"
    path.write_text(json.dumps({"workflow_name": "w", "steps": []}))
    path.chmod(0o600)
    study_workflow._write_raw(str(path), {"workflow_name": "w", "steps": [{"id": "fit"}]})
    assert path.stat().st_mode & 0o777 == 0o600

    path.chmod(0o444)
    with pytest.raises(study_workflow.StudyWorkflowError, match="read-only"):
        study_workflow._write_raw(str(path), {"workflow_name": "w", "steps": []})
    assert json.loads(path.read_text())["steps"] == [{"id": "fit"}]
    assert path.stat().st_mode & 0o777 == 0o444


@pytest.mark.skipif(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
                    reason="needs POSIX permissions and a non-root user")
def test_a_run_that_would_change_a_read_only_workflow_puts_everything_back(tmp_path):
    path = tmp_path / "calibration_workflow.json"
    path.write_text("{}")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "kept.json").write_text("old")
    record = tmp_path / ".workflow_builder_files.json"
    record.write_text('{"version": 1, "workflows": {}}')

    class Builder:
        name, steps, directory = "study", [], tmp_path

        def __init__(self):
            self._path = str(path)

        @property
        def path(self):
            return Path(self._path)

        def write(self):
            Path(self._path).write_text('{"steps": []}')
            (tmp_path / "data" / "kept.json").write_text("new")
            (tmp_path / "data" / "fit_obs_data.json").write_text("{}")
            (tmp_path / "study_operation_funcs.py").write_text("")
            record.write_text('{"version": 1, "workflows": {"x": {}}}')

    builder = Builder()
    plan = study_workflow.Plan(builder, str(tmp_path))
    path.chmod(0o444)
    before = path.stat()
    with pytest.raises(study_workflow.StudyWorkflowError, match="read-only"):
        plan.write()
    after = path.stat()
    assert path.read_text() == "{}" and after.st_mode & 0o777 == 0o444
    assert (after.st_ino, after.st_mtime_ns, after.st_ctime_ns) == (
        before.st_ino, before.st_mtime_ns, before.st_ctime_ns)
    assert builder.path == path
    assert sorted(p.name for p in tmp_path.rglob("*")) == [
        ".workflow_builder_files.json", "calibration_workflow.json", "data", "kept.json"]
    assert (tmp_path / "data" / "kept.json").read_text() == "old"
    assert record.read_text() == '{"version": 1, "workflows": {}}'


@pytest.mark.skipif(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
                    reason="needs POSIX permissions and a non-root user")
def test_a_run_that_leaves_a_read_only_workflow_as_it_was_records_its_files_under_its_name(
        tmp_path):
    """The builder writes a temporary file in place of a read-only workflow; what it records
    for that file goes to the workflow's own name, and the temporary file is removed."""
    path = tmp_path / "calibration_workflow.json"
    path.write_text("{}")
    record = tmp_path / ".workflow_builder_files.json"
    record.write_text(json.dumps({"version": 1, "workflows": {
        "calibration_workflow.json": {"data/a.json": "1"}, "other.json": {"x": "2"}}}))

    class Builder:
        name, steps, directory = "study", [], tmp_path

        def __init__(self):
            self._path = str(path)

        @property
        def path(self):
            return Path(self._path)

        def write(self):
            Path(self._path).write_text("{}")
            (tmp_path / "data").mkdir()
            (tmp_path / "data" / "fit_obs_data.json").write_text("{}")
            data = json.loads(record.read_text())
            data["workflows"][os.path.basename(self._path)] = {"data/fit_obs_data.json": "3"}
            record.write_text(json.dumps(data))

    path.chmod(0o444)
    before = path.stat()
    assert study_workflow.Plan(Builder(), str(tmp_path)).write() == str(path)
    after = path.stat()
    assert (after.st_ino, after.st_mtime_ns) == (before.st_ino, before.st_mtime_ns)
    assert json.loads(record.read_text())["workflows"] == {
        "calibration_workflow.json": {"data/a.json": "1", "data/fit_obs_data.json": "3"},
        "other.json": {"x": "2"}}
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        ".workflow_builder_files.json", "calibration_workflow.json", "data"]


@pytest.mark.skipif(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
                    reason="needs POSIX permissions and a non-root user")
def test_a_read_only_file_that_already_holds_the_workflow_is_left_alone(tmp_path):
    path = tmp_path / "calibration_workflow.json"
    raw = {"workflow_name": "w", "steps": []}
    study_workflow._write_raw(str(path), raw)
    path.chmod(0o444)
    study_workflow._write_raw(str(path), raw)
    assert path.stat().st_mode & 0o777 == 0o444


@pytest.mark.skipif(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
                    reason="needs POSIX permissions and a non-root user")
def test_copying_a_step_of_a_read_only_workflow_copies_no_data(tmp_path):
    path = Path(_workflow_at(tmp_path / "calibration_workflow.json", "w"))
    path.chmod(0o444)
    with pytest.raises(study_workflow.StudyWorkflowError, match="read-only"):
        study_workflow.copy_step(str(path), "fit")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["calibration_workflow.json"]


def test_a_model_without_params_for_id_offers_no_best_fit_to_phlynx(client, fake_runs, tmp_path):
    """A model with no params_for_id (a module-array target opened in a workflow tab) in a
    working dir whose study workflow has a done calibration: nothing to send, never a 500."""
    work = tmp_path / "w"
    assert _calibrate(client, _setup(client), work)["state"] == "done"
    step_dir = work / "workflow" / "study" / "output" / "calibration-1"
    (step_dir / "step_result.json").write_text(json.dumps({
        "step": "calibration-1", "kind": "calibration", "status": "done",
        "finished": "2026-11-17T10:00:00",
        "param_id_output_dir": str(step_dir / "param_id" / "CMA-ES_case")}))
    model_id = upload_model(client, LV_MODEL_PATH)["model_id"]
    r = client.get("/api/phlynx/best-fit", params={"model_id": model_id, "output_dir": str(work)})
    assert r.status_code == 200, r.text
    assert r.json() == {"available": False}
    r = client.post("/api/phlynx/send", json={
        "model_id": model_id, "source": "best_fit", "output_dir": str(work)})
    assert r.status_code == 422, r.text
