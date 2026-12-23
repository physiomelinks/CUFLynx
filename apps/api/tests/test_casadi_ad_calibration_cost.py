"""A CasADi AD calibration reports the cost a forward run gives at its best fit.

Up to libcuflynx 0.9.2 the AD cost was wrong, with no warning, when one
params_for_id row sets several parameters (CA #961) and when ``params_to_change``
sets a state (CA #962; on this model it shows with two different start values). The live cost comes from a plain forward simulation, so
the two agree only when the calibration scored the model it reports.
"""

import json
import math
import sys

import pytest
from conftest import LV_MODEL_PATH
from test_calibration_cost_parity import _wait_for

MODULE = "Lotka_Volterra_module"
SIM_TIME = 1.0
DT = 0.01
GROUPED = [f"{MODULE}/beta", f"{MODULE}/delta"]


def _row(targets, low, high):
    return {"targets": targets, "param_type": "const", "min": low, "max": high}


def _obs_data(params_to_change):
    experiments = max((len(v) for v in params_to_change.values()), default=1)
    return {
        "protocol_info": {
            "pre_times": [0.0] * experiments,
            "sim_times": [[SIM_TIME]] * experiments,
            "params_to_change": params_to_change,
        },
        "data_items": [
            {
                "data_item_name": f"{name}_mean_{experiment}",
                "trace_name_for_plotting": name,
                "data_type": "constant",
                "operation": "mean",
                "operands": [f"{MODULE}/{name}"],
                "unit": "dimensionless",
                "weight": 1.0,
                "value": value,
                "std": 1.0,
                "experiment_idx": experiment,
                "subexperiment_idx": 0,
            }
            for experiment in range(experiments)
            for name, value in (("x", 18.0), ("y", 16.0))
        ],
    }


@pytest.mark.integration
@pytest.mark.parametrize(
    ("rows", "params_to_change"),
    [
        pytest.param(
            [_row(GROUPED, 0.05, 0.6), _row([f"{MODULE}/gamma"], 1.0, 6.0)],
            {},
            id="grouped-row",
        ),
        pytest.param(
            [_row([f"{MODULE}/beta"], 0.05, 0.6), _row([f"{MODULE}/gamma"], 1.0, 6.0)],
            {f"{MODULE}/x": [[12.0], [6.0]]},
            id="state-in-params_to_change",
        ),
    ],
)
def test_ad_calibration_cost_matches_a_forward_run(
    client, requires_casadi, tmp_path, rows, params_to_change
):
    def post(url, **kwargs):
        resp = client.post(url, **kwargs)
        assert resp.status_code == 200, resp.text
        return resp.json()

    model_id = post(
        "/api/models/upload",
        files={"file": (LV_MODEL_PATH.name, LV_MODEL_PATH.read_bytes(), "application/xml")},
    )["model_id"]
    post(f"/api/obs_data/upload?model_id={model_id}", json=_obs_data(params_to_change))
    post(
        f"/api/params_for_id/upload?model_id={model_id}",
        files={
            "file": ("params_for_id.json", json.dumps({"params": rows}).encode(), "application/json")
        },
    )
    post(
        "/api/config",
        json={
            "generated_model_format": "casadi_python",
            "solver": "casadi_integrator",
            "solver_info": {"method": "semi_implicit_euler", "dt": DT},
        },
    )

    job_id = post(
        "/api/calibration/run",
        json={
            "model_id": model_id,
            "settings": {
                "param_id_method": "sp_minimize",
                "gradient_method": "AD",
                "num_cores": 1,
                "dt": DT,
                "python_path": sys.executable,
                "config_outputs_dir": str(tmp_path / "outputs"),
            },
        },
    )["job_id"]
    status, lines = _wait_for(client, job_id)
    assert status["state"] == "done", f"error={status.get('error')}; log tail: {lines[-15:]}"
    best = status["best_params"]
    for row in rows:
        assert len({best[name] for name in row["targets"]}) == 1

    live = post(
        "/api/protocol/run",
        json={"model_id": model_id, "params": best},
    )["cost"]["cost"]
    assert math.isclose(live, status["cost"], rel_tol=1e-6, abs_tol=1e-9), (
        f"the calibration reported {status['cost']}, a forward run at its best fit costs {live}"
    )
