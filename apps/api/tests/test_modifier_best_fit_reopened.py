"""A scale modifier's best fit on a finished step opened again (#729).

The opened step's model holds the fitted values, so the fitted theta applies to the
calibration's own baselines, never to those values.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

import pytest

import main
import calibration as calibration_mod
from conftest import LV_MODEL_PATH, LV_OBS_DATA_PATH, upload_model
from params_for_id import parse_params_for_id

ALPHA, GAMMA = "Lotka_Volterra_module/alpha", "Lotka_Volterra_module/gamma"
BASELINES = {ALPHA: 5.0, GAMMA: 3.0}
PARAMS = {"version": 1, "params": [
    # a range without 1: the theta is only inside it about the calibration's own baselines
    {"name": "growth_scale", "modifies": [ALPHA, GAMMA], "modifier": "scale",
     "min": 0.1, "max": 0.9}]}


def _run(client, kind, model_id, work, current_params=None, **settings) -> dict:
    sent = {"current_params": current_params} if current_params else {}
    r = client.post(f"/api/{kind}/run", json={"model_id": model_id, **sent, "settings": {
        "config_outputs_dir": str(work), "working_dir": str(work), "num_cores": 1,
        "dt": 0.01, **settings}})
    assert r.status_code == 200, r.text
    deadline = time.time() + 240
    while time.time() < deadline:
        s = client.get(f"/api/{kind}/{r.json()['job_id']}/status?offset=0").json()
        if s["state"] != "running":
            assert s["state"] == "done", "\n".join(s.get("lines") or [])
            return s
        time.sleep(0.2)
    raise AssertionError(f"{kind} did not finish")


def _load(client, params=PARAMS) -> tuple[str, dict]:
    model_id = upload_model(client, LV_MODEL_PATH)["model_id"]
    obs = json.loads(LV_OBS_DATA_PATH.read_text())
    obs["data_items"][0]["value"], obs["data_items"][1]["value"] = 20, 25
    r = client.post("/api/obs_data/upload", json={"model_id": model_id, "obs_data": obs})
    assert r.status_code == 200, r.text
    r = client.post(f"/api/params_for_id/upload?model_id={model_id}",
                    files={"file": ("lv_params_for_id.json", json.dumps(params))})
    assert r.status_code == 200, r.text
    return model_id, r.json()["params"][0]


@pytest.fixture
def finished(client, requires_simulation, study_workflow_on, tmp_path):
    """A finished calibration step in a working dir, in a new session: ``(work, theta)``."""
    model_id, _ = _load(client)
    status = _run(client, "calibration", model_id, tmp_path,
                  param_id_method="genetic_algorithm", num_calls_to_function=40, DEBUG=True)
    theta = status["best_params"][ALPHA]
    assert theta < 0.9
    calibration_mod.calibration.reset()
    return tmp_path, theta


def _view(client, view) -> dict:
    r = client.post("/api/workflow/view", json={"view": view})
    assert r.status_code == 200, r.text
    return r.json()


def _initial(path: str, name: str) -> float:
    text = Path(path).read_text()
    tag = next(t for t in re.findall(r"<variable\b[^>]*>", text)
               if f'name="{name}"' in t and "initial_value" in t)
    return float(re.search(r'initial_value="([^"]+)"', tag).group(1))


@pytest.mark.parametrize("view", ["calibration-1", "target"])
def test_the_slider_of_an_opened_step_is_at_the_fitted_theta(client, finished, view):
    _, theta = finished
    opened = _view(client, view)
    slider = opened["params_for_id"]["params"][0]
    assert slider["baselines"] == pytest.approx(BASELINES)
    assert slider["initial_value"] == pytest.approx(theta)
    # the model shown is the fitted one, which that slider reproduces
    record = main._get_model(opened["model_id"])
    for target, (a, b) in slider["affine"].items():
        assert a * theta + b == pytest.approx(record.meta.initial_values[target])
    # every run is given the baselines the theta applies to
    path = main._run_model_file(record)
    assert _initial(path, "alpha") == pytest.approx(5.0)
    assert _initial(path, "gamma") == pytest.approx(3.0)
    assert main._previous_best_fit(record, {})[ALPHA] == pytest.approx(theta)


def test_editing_the_opened_steps_parameters_keeps_its_baselines(client, finished):
    _, theta = finished
    model_id = _view(client, "calibration-1")["model_id"]
    wider = {"version": 1, "params": [{**PARAMS["params"][0], "max": 5.0}]}

    def upload(doc):
        r = client.post(f"/api/params_for_id/upload?model_id={model_id}",
                        files={"file": ("p.json", json.dumps(doc))})
        return r.json()["params"][0]

    assert upload(wider)["initial_value"] == pytest.approx(theta)
    # without the modifier the parameter is the opened model's own
    plain = {"version": 1, "params": [
        {"name": "alpha", "targets": [ALPHA], "min": 0.1, "max": 10}]}
    assert upload(plain)["initial_value"] == pytest.approx(5.0 * theta)
    record = main._get_model(model_id)
    assert main._run_model_file(record) == main._model_file(record)


def test_local_sensitivity_at_the_best_fit_is_at_the_fitted_point(client, finished, tmp_path):
    work, theta = finished
    settings = {"method": "local", "gradient_method": "FD", "nominal": "best_fit"}
    reopened = _run(client, "sensitivity", _view(client, "calibration-1")["model_id"], work,
                    **settings)
    # the original model, which the theta was fitted on
    original_id, slider = _load(client)
    assert slider["initial_value"] == 1.0
    original = _run(client, "sensitivity", original_id, work, **settings)
    assert reopened["nominal"] == pytest.approx([theta]) == original["nominal"]
    assert json.dumps(reopened["indices"], sort_keys=True) == \
        json.dumps(original["indices"], sort_keys=True)


def test_a_calibration_from_the_best_fit_of_an_opened_step(client, finished):
    work, theta = finished
    opened = _view(client, "calibration-1")
    status = _run(client, "calibration", opened["model_id"], work, start_from="best_fit",
                  param_id_method="genetic_algorithm", num_calls_to_function=40, DEBUG=True)
    # fitted about the same baselines: the same optimum, in the entry's own range
    assert status["modifiers"][0]["baselines"] == pytest.approx([5.0, 3.0])
    assert status["best_params"][ALPHA] == pytest.approx(theta, rel=0.2)


RUN = {"operation": "scale", "theta": 0.5, "baselines": {ALPHA: 5.0, GAMMA: 3.0},
       "inputs": {}, "values": {ALPHA: 2.5, GAMMA: 1.5}}


@pytest.mark.parametrize("values, start, baselines", [
    ({ALPHA: 2.5, GAMMA: 1.5}, 0.5, {ALPHA: 5.0, GAMMA: 3.0}),   # the calibrated model
    ({ALPHA: 5.0, GAMMA: 3.0}, 1.0, {ALPHA: 5.0, GAMMA: 3.0}),   # the original
    ({ALPHA: 2.5, GAMMA: 4.0}, 1.0, {ALPHA: 2.5, GAMMA: 4.0}),   # another model
])
def test_a_runs_baselines_are_used_only_when_the_model_holds_its_fit(values, start, baselines):
    entry = parse_params_for_id(PARAMS, values, modifier_runs=[RUN])[0]
    assert (entry.initial_value, entry.baselines) == (start, baselines)
    assert entry.run_values == (baselines if start == 0.5 else {})


def test_the_latest_fit_wins_when_it_ended_where_it_started():
    # a second fit about the first one's values, ended at a factor of exactly 1
    second = {**RUN, "theta": 1.0, "baselines": RUN["values"]}
    entry = parse_params_for_id(PARAMS, RUN["values"], modifier_runs=[second, RUN])[0]
    assert (entry.initial_value, entry.baselines) == (1.0, RUN["values"])


@pytest.mark.parametrize("params", ["scale", "remainder"])
def test_a_direct_gradient_calibration_starts_at_the_chosen_point(
        client, requires_simulation, study_workflow_on, monkeypatch, tmp_path, params):
    doc = {"scale": {"version": 1, "params": [
        *PARAMS["params"], {"name": "beta", "targets": ["Lotka_Volterra_module/beta"],
                            "min": 0.01, "max": 1.0}]}, "remainder": REMAINDER}[params]
    model_id, _ = _load(client, doc)
    _run(client, "calibration", model_id, tmp_path, param_id_method="genetic_algorithm",
         num_calls_to_function=40, DEBUG=True)
    calibration_mod.calibration.reset()
    opened = _view(client, "calibration-1")
    fitted = [p["initial_value"] for p in opened["params_for_id"]["params"]]
    monkeypatch.setenv("CUFLYNX_STUDY_WORKFLOW", "0")

    def start(**settings) -> list[float]:
        lines = _run(client, "calibration", opened["model_id"], tmp_path / "direct", DEBUG=True,
                     param_id_method="sp_minimize", gradient_method="FD",
                     num_calls_to_function=2, **settings)["lines"]
        printed = next(line for line in lines if line.startswith("init params"))
        return [float(x) for x in re.findall(r"[-+.\de]+", printed.partition(":")[2])]

    # the opened model's values, though the run's model is at the baselines
    assert start(start_from="model") == pytest.approx(fitted, rel=1e-5)
    current = {p["qname"]: p["initial_value"] * 0.95 for p in opened["params_for_id"]["params"]}
    assert start(start_from="current", current_params=current) == \
        pytest.approx([v * 0.95 for v in fitted], rel=1e-5)


# alpha is what is left of a fitted total once gamma, fitted too, is taken off it
REMAINDER = {"version": 1, "params": [
    {"name": "total", "modifies": [ALPHA], "modifier": "remainder",
     "inputs": {"subtract": [GAMMA]}, "min": 4.0, "max": 12.0},
    {"name": "gamma", "targets": [GAMMA], "min": 1.0, "max": 2.5}]}
REMAINDER_RUN = {"operation": "remainder", "theta": 6.0, "baselines": {ALPHA: 5.0},
                 "inputs": {GAMMA: 3.0}, "values": {ALPHA: 3.0}}


@pytest.mark.parametrize("workflow", [True, False], ids=["workflow", "direct"])
def test_a_modifier_whose_input_is_fitted_too(client, requires_simulation, study_workflow_on,
                                              tmp_path, workflow):
    model_id, slider = _load(client, REMAINDER)
    assert (slider["initial_value"], slider["warning"]) == (8.0, None)
    status = _run(client, "calibration", model_id, tmp_path, param_id_method="genetic_algorithm",
                  num_calls_to_function=40, DEBUG=True)
    theta, gamma = status["best_params"][ALPHA], status["best_params"][GAMMA]
    assert gamma < 3.0
    calibration_mod.calibration.reset()
    record = main._get_model(_view(client, "calibration-1")["model_id"])
    if not workflow:  # the run's own directory, read as a study's direct run
        record.modifier_runs = main.load_outputs._direct_modifier_runs(
            str(next(tmp_path.rglob("param_modifiers.json")).parent.parent))
    entry = main._param_entries(record, record.params_path.read_bytes())[0]
    assert record.meta.initial_values[ALPHA] == pytest.approx(theta - 3.0)
    assert entry.initial_value == pytest.approx(theta)
    assert entry.warning is None
    # the run is given the input it was fitted about, not the fitted one
    path = main._run_model_file(record)
    assert _initial(path, "alpha") == pytest.approx(5.0)
    assert _initial(path, "gamma") == pytest.approx(3.0)


@pytest.mark.parametrize("values, params, warned", [
    ({ALPHA: 5.0, GAMMA: 3.0}, REMAINDER["params"], False),       # the original, never fitted
    ({ALPHA: 7.0, GAMMA: 1.0}, REMAINDER["params"], False),       # another model
    ({ALPHA: 3.0, GAMMA: 2.0}, REMAINDER["params"], False),       # the calibrated model
    ({ALPHA: 3.0, GAMMA: 2.0}, REMAINDER["params"][:1], True),    # its input no longer fitted
])
def test_a_fit_that_cannot_be_matched_is_warned_about(values, params, warned):
    doc = {"version": 1, "params": params}
    entry = parse_params_for_id(doc, values, modifier_runs=[REMAINDER_RUN])[0]
    assert ("a second time" in (entry.warning or "")) == warned
    assert entry.run_values == ({ALPHA: 5.0, GAMMA: 3.0}
                                if values[ALPHA] == 3.0 and not warned else {})
    assert parse_params_for_id(doc, values)[0].warning is None


def test_a_fit_only_partly_in_the_model_is_warned_about():
    # a later step fitted gamma again
    entry = parse_params_for_id(PARAMS, {ALPHA: 2.5, GAMMA: 4.0}, modifier_runs=[RUN])[0]
    assert "a second time" in entry.warning


def test_an_external_models_run_gets_a_values_file_at_the_baselines(client, tmp_path):
    values = tmp_path / "values.json"
    leaf = {"units": "dimensionless", "data_reference": "", "origin": "calibrated"}
    values.write_text(json.dumps({"schema_version": 1, "Lotka_Volterra_module": {
        "alpha": {"value": 2.5, **leaf}, "gamma": {"value": 1.5, **leaf},
        "beta": {"value": 7.0, **leaf}}}))
    from workflow_manager import external_parameter_values, with_parameter_values

    before = values.read_bytes()
    out = tmp_path / "out.json"
    out.write_bytes(with_parameter_values(str(values), BASELINES))
    assert external_parameter_values(str(out)) == {
        **BASELINES, "Lotka_Volterra_module/beta": 7.0}
    assert values.read_bytes() == before
