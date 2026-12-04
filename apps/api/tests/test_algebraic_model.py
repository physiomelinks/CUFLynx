"""A CellML model with no variable of integration (#505): it loads, simulates and calibrates.

``data/systemic_resistance.cellml`` is libcuflynx's derivation fixture: one component,
``R = (MAP - CVP) / Q``, no ``<diff/>`` and no ``time``. libcuflynx's Myokit helper gives the
solver's copy a time and returns R at every output time, so a constant data item on R is
scored like any other, and a calibration of MAP fits it.
"""

import math
import sys
import time
from pathlib import Path

import numpy as np
import pytest

from conftest import upload_model

MODEL = Path(__file__).resolve().parent / "data" / "systemic_resistance.cellml"
TARGET_R = 11400.0
OBS_DATA = {
    "protocol_info": {"pre_times": [0.0], "sim_times": [[1.0]]},
    "data_items": [{
        "data_item_name": "systemic resistance",
        "data_type": "constant",
        "operation": "mean",
        "operands": ["derivation/R"],
        "unit": "J_s_per_m6",
        "weight": 1.0,
        "value": TARGET_R,
        "std": 100.0,
        "cost_type": "gaussian_MLE",
    }],
}
PARAMS_CSV = (
    "vessel_name,param_name,param_type,min,max,name_for_plotting\n"
    "derivation,MAP,const,5000,20000,MAP\n"
)


@pytest.fixture
def requires_no_voi_support(requires_simulation):
    """libcuflynx's Myokit helper runs a model with no variable of integration from CA #765."""
    from ca_imports import ca_import

    if not hasattr(ca_import("solver_wrappers.myokit_helper"), "add_time_if_missing"):
        pytest.skip("this libcuflynx cannot run a model with no variable of integration")


def _upload_study(client):
    model_id = upload_model(client, MODEL)["model_id"]
    resp = client.post(f"/api/obs_data/upload?model_id={model_id}", json=OBS_DATA)
    assert resp.status_code == 200, resp.text
    resp = client.post(
        f"/api/params_for_id/upload?model_id={model_id}",
        files={"file": ("params_for_id.csv", PARAMS_CSV.encode(), "text/csv")},
    )
    assert resp.status_code == 200, resp.text
    return model_id


def _simulate(client, model_id, map_value):
    resp = client.post("/api/simulate", json={
        "model_id": model_id,
        "params": {"derivation/MAP": map_value},
        "outputs": ["derivation/R"],
        "sim_time": 1.0,
        "pre_time": 0.0,
    })
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_upload_lists_the_parameters_of_a_model_with_no_odes(client):
    meta = upload_model(client, MODEL)
    assert meta["odes"] == []
    assert {"derivation/MAP", "derivation/CVP", "derivation/Q"} <= set(meta["params"])


@pytest.mark.integration
def test_simulate_scores_a_constant_data_item_on_an_algebraic_model(client, requires_no_voi_support):
    model_id = _upload_study(client)

    body = _simulate(client, model_id, TARGET_R)
    time_axis = np.asarray(body["time"])
    resistance = np.asarray(body["outputs"]["derivation/R"])
    assert time_axis.size > 1 and resistance.shape == time_axis.shape
    assert resistance == pytest.approx(TARGET_R)
    assert body["cost"]["cost"] == pytest.approx(0.0, abs=1e-9)

    off = _simulate(client, model_id, TARGET_R + 200.0)
    assert np.asarray(off["outputs"]["derivation/R"]) == pytest.approx(TARGET_R + 200.0)
    assert off["cost"]["cost"] > 0.0


@pytest.mark.integration
def test_calibration_fits_an_algebraic_model(client, requires_no_voi_support, tmp_path):
    model_id = _upload_study(client)
    resp = client.post("/api/calibration/run", json={
        "model_id": model_id,
        "settings": {
            "param_id_method": "genetic_algorithm",
            "num_calls_to_function": 100,
            "DEBUG": True,
            "num_cores": 1,
            "sim_time": 1.0,
            "pre_time": 0.0,
            "python_path": sys.executable,
            "config_outputs_dir": str(tmp_path / "outputs"),
        },
    })
    assert resp.status_code == 200, resp.text
    job_id = resp.json()["job_id"]

    deadline, offset, lines = time.monotonic() + 240, 0, []
    while time.monotonic() < deadline:
        status = client.get(f"/api/calibration/{job_id}/status?offset={offset}").json()
        offset, lines = status["next_offset"], lines + status["lines"]
        if status["state"] in ("done", "error", "cancelled"):
            break
        time.sleep(1.0)
    assert status["state"] == "done", f"error={status.get('error')}; log tail: {lines[-15:]}"

    best_map = status["best_params"]["derivation/MAP"]
    assert best_map == pytest.approx(TARGET_R, rel=0.05)
    live = _simulate(client, model_id, best_map)["cost"]["cost"]
    assert math.isclose(live, status["cost"], rel_tol=1e-6, abs_tol=1e-9)
