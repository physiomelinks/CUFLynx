"""The study workflow end to end: real runs through the analysis routes on the
Lotka-Volterra fixture, each one a step of ``<W>/workflow/study/calibration_workflow.json``.

Small budgets, so the whole file runs in a few minutes: a short GA, 16 Sobol samples, a
local analysis by finite differences, a Laplace approximation and a 12-step MCMC chain.
"""

from __future__ import annotations

import json
import math
import time
from pathlib import Path

import pytest

import study_workflow
from conftest import (
    LV_MODEL_PATH,
    LV_OBS_DATA_PATH,
    LV_PARAMS_CSV_PATH,
    upload_model,
)

pytestmark = pytest.mark.integration


def _study_runs(work) -> Path:
    """The working dir's study workflow run directory, where CA writes its steps."""
    return Path(study_workflow.run_dir(study_workflow.workflow_path(str(work)), "study", str(work)))


LV = "Lotka_Volterra_module"
QNAMES = [f"{LV}/{p}" for p in ("alpha", "beta", "delta", "gamma")]


def _well_posed_obs() -> dict:
    """The mean x and y over 2 s at the model's own values, beta = 0.2 and gamma = 3.

    libcuflynx refuses a Laplace approximation where the cost is not a minimum. With these
    two observables the cost curves upwards everywhere within 25% of those values, so the
    approximation exists wherever the short, unseeded GA stops."""
    obs = json.loads(LV_OBS_DATA_PATH.read_text())
    obs["protocol_info"]["sim_times"] = [[2]]
    for item, var, value in zip(obs["data_items"], "xy", (16.73, 23.48)):
        item.update(data_item_name=f"{var}_mean", trace_name_for_plotting=f"{var}_{{mean}}",
                    operation="mean", value=value, std=0.05 * value)
    return obs


WELL_POSED_PARAMS = f"""vessel_name, param_name, min, max, name_for_plotting, prior
{LV}, beta, 0.15, 0.25, \\beta, uniform
{LV}, gamma, 2.25, 3.75, \\gamma, uniform
"""


def _setup(client, work: Path, obs: dict | None = None, params_csv: str | None = None) -> str:
    model_id = upload_model(client, LV_MODEL_PATH)["model_id"]
    obs = obs or json.loads(LV_OBS_DATA_PATH.read_text())
    r = client.post("/api/obs_data/upload", json={"model_id": model_id, "obs_data": obs})
    assert r.status_code == 200, r.text
    r = client.post(f"/api/params_for_id/upload?model_id={model_id}", files={"file": (
        LV_PARAMS_CSV_PATH.name, params_csv or LV_PARAMS_CSV_PATH.read_text(), "text/csv")})
    assert r.status_code == 200, r.text
    return model_id


def _wait(client, kind: str, job_id: str, timeout: float = 300) -> tuple[dict, list]:
    offset, lines = 0, []
    deadline = time.time() + timeout
    while time.time() < deadline:
        s = client.get(f"/api/{kind}/{job_id}/status?offset={offset}").json()
        lines += s["lines"]
        offset = s["next_offset"]
        if s["state"] != "running":
            return s, lines
        time.sleep(0.2)
    raise AssertionError(f"{kind} did not finish:\n" + "\n".join(lines[-60:]))


def _run(client, kind: str, payload: dict) -> tuple[dict, list]:
    r = client.post(f"/api/{kind}/run", json=payload)
    assert r.status_code == 200, r.text
    status, lines = _wait(client, kind, r.json()["job_id"])
    assert status["state"] == "done", "\n".join(lines[-80:])
    if kind in ("calibration", "uq"):
        # the live progress reads the step's run directory
        status["progress"] = client.get(f"/api/{kind}/{status['job_id']}/progress").json()
    return status, lines


def _steps(work: Path) -> list[dict]:
    raw = json.loads((work / "workflow" / "study" / "calibration_workflow.json").read_text())
    return raw["steps"]


def test_every_run_is_a_step_of_one_study_workflow(client, requires_simulation,
                                                   study_workflow_on, tmp_path):
    work = tmp_path / "study"
    model_id = _setup(client, work, _well_posed_obs(), WELL_POSED_PARAMS)
    qnames = [f"{LV}/beta", f"{LV}/gamma"]
    common = {"config_outputs_dir": str(work), "dt": 0.01}
    sliders = {q: v for q, v in zip(qnames, (0.22, 2.7))}

    # 1. a calibration from the slider values: a set step, then the calibration from it
    cal, lines = _run(client, "calibration", {
        "model_id": model_id, "current_params": sliders,
        "settings": {**common, "param_id_method": "genetic_algorithm", "start_from": "current",
                     "num_calls_to_function": 30, "DEBUG": True}})
    assert set(cal["best_params"]) == set(qnames)
    assert all(math.isfinite(v) for v in cal["best_params"].values())
    assert cal["study_step"]["step"] == "calibration-1"
    assert cal["percent_error"] and cal["error_labels"], "\n".join(lines[-40:])
    assert cal["calibrated_model_path"] and Path(cal["calibrated_model_path"]).is_file()
    assert cal["progress"]["cost_history"], cal["progress"]

    # 2. Sobol
    sobol, lines = _run(client, "sensitivity", {
        "model_id": model_id,
        "settings": {**common, "method": "sobol", "num_samples": 16}})
    assert sobol["indices"] and sobol["param_names"], "\n".join(lines[-40:])

    # 3. local sensitivity at the sliders
    local, lines = _run(client, "sensitivity", {
        "model_id": model_id, "current_params": sliders,
        "settings": {**common, "method": "local", "nominal": "current",
                     "gradient_method": "FD"}})
    assert local["indices"] and local["nominal"] == pytest.approx(list(sliders.values()))
    # libcuflynx's signed d ln Y / d ln p, on the Sobol heatmap's axes
    assert local["output_names"] == sobol["output_names"]
    assert local["param_names"] == sobol["param_names"]
    values = [v for row in local["indices"]["local"].values() for v in row.values()]
    assert any(v is not None and v < 0 for v in values), local["indices"]

    # 4. Laplace at the calibration's best fit
    laplace, lines = _run(client, "uq", {
        "model_id": model_id, "settings": {**common, "method": "laplace"}})
    assert laplace["method"] == "laplace" and laplace["params"], "\n".join(lines[-40:])

    # 5. a short MCMC chain at the same best fit
    mcmc, lines = _run(client, "uq", {
        "model_id": model_id,
        "settings": {**common, "method": "mcmc", "num_steps": 12, "num_walkers": 8}})
    assert mcmc["method"] == "mcmc" and mcmc["params"], "\n".join(lines[-40:])
    assert mcmc["progress"]["steps"] == 12, mcmc["progress"]
    # the uq step's posterior predictive check: its coverage and band
    assert (mcmc["coverage"] or {}).get("coverage", {}).get("levels"), "\n".join(lines[-40:])
    band = client.get(f"/api/uq/{mcmc['job_id']}/posterior-predictive").json()
    assert band["available"] and band["labels"], band

    # the calibrated values beside the CellML target, written by CA
    target = (work / "workflow" / "study" / json.loads(
        (work / "workflow" / "study" / "calibration_workflow.json").read_text())["target"][
        "cellml_model_path"]).resolve()
    assert (target.parent / f"{target.stem}_calibrated_parameters.json").is_file()
    assert (target.parent / f"{target.stem}_calibrated.cellml").is_file()

    # reopening the working dir fills every panel from the latest step of its kind
    found = client.get("/api/working-dir/load", params={"dir": str(work)}).json()
    assert found["study_steps"] == {"calibration": "calibration-1", "sobol": "sobol-1",
                                    "local": "local-sa-1", "uq": "mcmc-1"}, found["missing"]
    assert found["calibration"]["best"]["params"] == pytest.approx(cal["best_params"])
    assert found["sensitivity"]["local"]["output_names"] == sobol["output_names"]
    assert found["uq"]["method"] == "mcmc" and found["uq"]["posterior_predictive"]["available"]

    steps = _steps(work)
    assert [s["id"] for s in steps] == ["sliders-1", "calibration-1", "sobol-1", "sliders-2",
                                        "local-sa-1", "laplace-1", "mcmc-1"]
    by_id = {s["id"]: s for s in steps}
    assert by_id["sliders-1"]["kind"] == "set"
    assert {e["reason"] for e in by_id["sliders-1"]["set"]} == {"slider values in CUFLynx"}
    assert by_id["calibration-1"]["start_from"] == "sliders-1"
    assert by_id["local-sa-1"]["result_from"] == "sliders-2"
    assert by_id["laplace-1"]["result_from"] == "calibration-1"
    assert by_id["mcmc-1"]["result_from"] == "calibration-1"

    run = _study_runs(work)
    svg = (run / "provenance.svg").read_text()
    assert "sliders-1" in svg and "calibration-1" in svg
    # the calibrated values are in the diagram
    beta = cal["best_params"][f"{LV}/beta"]
    assert f"{beta:.3g}" in svg or f"{beta:.4g}" in svg

    # the Workflow tab has the study workflow open, with every step done
    described = client.get("/api/workflow").json()
    assert described["loaded"] and described["path"] == str(
        work / "workflow" / "study" / "calibration_workflow.json")
    assert described["provenance"].get("svg")
    state = described["status"]["steps"]
    assert {s for s, st in state.items() if st["status"] == "done" and not st["stale"]} == {
        s["id"] for s in steps}


def test_a_reduction_from_the_identifiability_tab_is_a_reduction_step(
        client, requires_simulation, study_workflow_on, tmp_path):
    """Sobol first, then a reduction of it: a Sobol step and a reduction step that CA runs
    through the workflow; reducing that Sobol step again changes the reduction step."""
    if not hasattr(study_workflow_on._ca("WorkflowBuilder")[0], "add_reduction"):
        pytest.skip("this libcuflynx's workflows have no reduction step")
    work = tmp_path / "study"
    model_id = _setup(client, work)
    common = {"config_outputs_dir": str(work), "dt": 0.01, "num_samples": 8,
              "sample_type": "saltelli"}

    first, lines = _run(client, "param_reduction", {"model_id": model_id, "settings": {
        **common, "source": "sobol_first",
        "param_reduction_options": {"method": "sobol", "n_params": 2}}})
    steps = {s["id"]: s for s in _steps(work)}
    assert steps["reduction-1"]["kind"] == "reduction"
    assert steps["reduction-1"]["sensitivity_from"] == "sobol-1"
    step_dir = _study_runs(work) / "reduction-1"
    assert first["reduction"]["report_dir"] == str(step_dir), "\n".join(lines[-40:])
    assert len(first["reduction"]["selected"]) == 2
    assert (step_dir / "reduction-1_params_for_id.json").is_file()
    assert first["param_names"] == QNAMES

    sobol_dir = _study_runs(work) / "sobol-1" / "sensitivity"
    again, lines = _run(client, "param_reduction", {"model_id": model_id, "settings": {
        **common, "source": "existing",
        "param_reduction_options": {"method": "sobol", "n_params": 1,
                                    "sensitivity_dir": str(sobol_dir)}}})
    assert [s["id"] for s in _steps(work)] == ["sobol-1", "reduction-1"]
    assert len(again["reduction"]["selected"]) == 1, "\n".join(lines[-40:])


def _heat1d_dir() -> Path | None:
    """CA's external-model example (``funcs_user/example_model_external``), or None."""
    import os

    root = os.environ.get("CIRCULATORY_AUTOGEN_SRC")
    found = Path(root, "funcs_user", "example_model_external") if root else None
    return found if found and (found / "heat1d_model.py").is_file() else None


def test_an_external_python_calibration_is_a_step_with_an_external_target(
        client, requires_simulation, study_workflow_on, tmp_path):
    heat = _heat1d_dir()
    if heat is None:
        pytest.skip("CA's heat1d example is not in the configured CA dir")
    work = tmp_path / "heat"
    model = heat / "heat1d_model.py"
    r = client.post("/api/models/upload",
                    files={"file": (model.name, model.read_bytes(), "text/x-python")})
    assert r.status_code == 200, r.text
    model_id = r.json()["model_id"]
    r = client.post("/api/config", json={"generated_model_format": "external_python",
                                         "solver": "external", "solver_info": {"dt": 0.005}})
    assert r.status_code == 200, r.text
    obs = json.loads((heat / "heat1d_obs_data.json").read_text())
    r = client.post("/api/obs_data/upload", json={"model_id": model_id, "obs_data": obs})
    assert r.status_code == 200, r.text
    params = heat / "heat1d_k_params_for_id.json"
    r = client.post(f"/api/params_for_id/upload?model_id={model_id}",
                    files={"file": (params.name, params.read_bytes(), "application/json")})
    assert r.status_code == 200, r.text

    cal, lines = _run(client, "calibration", {
        "model_id": model_id,
        "settings": {"config_outputs_dir": str(work), "dt": 0.005,
                     "param_id_method": "CMA-ES", "num_calls_to_function": 40}})
    assert 0.05 <= cal["best_params"]["heat/k"] <= 1.0
    (step,) = _steps(work)
    assert step["id"] == "calibration-1"
    raw = json.loads((work / "workflow" / "study" / "calibration_workflow.json").read_text())
    assert "external_model_path" in raw["target"] and step["model"] == raw["target"]
    assert (_study_runs(work) / "provenance.svg").is_file()


@pytest.mark.parametrize("kind, settings, params, added", [
    ("uq", {"method": "mcmc", "num_steps": 12, "num_walkers": 8, "run_calibration_first": True},
     None, ["calibration-2", "mcmc-1"]),
    ("sensitivity", {"method": "local", "nominal": "best_fit", "gradient_method": "FD",
                     "run_calibration_first": True}, None, ["calibration-2", "local-sa-1"]),
    ("calibration", {"param_id_method": "genetic_algorithm", "start_from": "current"},
     {f"{LV}/beta": 0.22, f"{LV}/gamma": 2.7}, ["sliders-1", "calibration-2"]),
], ids=["uq", "local-sa", "calibration-from-sliders"])
def test_a_run_of_two_new_steps_finishes_beside_an_earlier_calibration(
        client, requires_simulation, study_workflow_on, tmp_path, kind, settings, params, added):
    """A calibration made first (or a set step) gives the target the parameters that
    calibration-1 already gives it: the run finishes in one press (#849)."""
    work = tmp_path / "study"
    model_id = _setup(client, work, _well_posed_obs(), WELL_POSED_PARAMS)
    common = {"config_outputs_dir": str(work), "dt": 0.01, "num_calls_to_function": 30,
              "DEBUG": True}
    _run(client, "calibration", {"model_id": model_id, "settings": {
        **common, "param_id_method": "genetic_algorithm"}})
    _run(client, kind, {"model_id": model_id, **({"current_params": params} if params else {}),
                        "settings": {**common, **settings,
                                     "workflow_target": {"mode": "new_step"}}})
    assert [s["id"] for s in _steps(work)] == ["calibration-1", *added]
    run = work / "workflow" / "study" / "output"
    for step in added:
        assert json.loads((run / step / "step_result.json").read_text())["status"] == "done"
