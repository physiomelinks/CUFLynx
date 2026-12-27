"""Local sensitivities of data in several experiments and sub-experiments (#741)."""

import json
import math

import pytest

import model_codegen
import sensitivity_runner

# dx/dt = -theta c1 x, x(0) = 2, z = x - 1
MODEL = """<?xml version="1.0" encoding="UTF-8"?>
<model xmlns="http://www.cellml.org/cellml/2.0#" name="decay">
  <component name="environment">
    <variable name="time" units="second" interface="public"/>
  </component>
  <component name="decay">
    <variable name="t" units="second" interface="public"/>
    <variable name="theta" units="dimensionless" initial_value="1"/>
    <variable name="c1" units="dimensionless" initial_value="0.5"/>
    <variable name="x" units="dimensionless" initial_value="2.0" interface="public"/>
    <variable name="z" units="dimensionless" interface="public"/>
    <math xmlns="http://www.w3.org/1998/Math/MathML" xmlns:cellml="http://www.cellml.org/cellml/2.0#">
      <apply><eq/>
        <apply><diff/><bvar><ci>t</ci></bvar><ci>x</ci></apply>
        <apply><minus/><apply><times/><ci>theta</ci><ci>c1</ci><ci>x</ci></apply></apply>
      </apply>
      <apply><eq/><ci>z</ci>
        <apply><minus/><ci>x</ci><cn cellml:units="dimensionless">1</cn></apply>
      </apply>
    </math>
  </component>
  <connection component_1="environment" component_2="decay">
    <map_variables variable_1="time" variable_2="t"/>
  </connection>
</model>
"""
SIM_TIMES = [[1.0, 0.5], [2.0], [1.5]]
C1 = [[0.4, 0.6], [0.8], [0.3]]
ITEMS = [("x", 0, 0), ("x", 0, 1), ("x", 1, 0), ("z", 0, 0), ("z", 1, 0)]
# Experiment 2 has no data item, so the cost never simulates it.
PREDICTIONS = [*ITEMS, ("x", 2, 0)]


def _exact(variable, exp, sub):
    """d ln(item) / d ln(theta) at theta = 1, for the minimum over the sub-experiment."""
    decay = sum(c * t for c, t in zip(C1[exp][: sub + 1], SIM_TIMES[exp][: sub + 1]))
    x = 2 * math.exp(-decay)
    return -decay * x / (x if variable == "x" else x - 1)


def _item(name, variable, exp, sub, **data):
    return {"data_item_name": name, "data_type": "constant", "operation": "min",
            "operands": [f"decay/{variable}"], "unit": "dimensionless",
            "experiment_idx": exp, "subexperiment_idx": sub, **data}


@pytest.mark.integration
@pytest.mark.parametrize("gradient, model_type, solver_info", [
    ("FD", "cellml", {"solver": "CVODE_myokit", "rtol": 1e-10, "atol": 1e-12}),
    ("AD", "casadi_python", {"solver": "casadi_integrator", "method": "cvodes"}),
])
def test_each_item_is_relative_to_its_own_sub_experiment(
        requires_simulation, requires_casadi, tmp_path, gradient, model_type, solver_info):
    """Data items and prediction items, against the exact solution."""
    model = tmp_path / "decay.cellml"
    model.write_text(MODEL)
    (tmp_path / "obs.json").write_text(json.dumps({
        "protocol_info": {"pre_times": [0.0, 0.0, 0.0], "sim_times": SIM_TIMES,
                          "params_to_change": {"decay/c1": C1}},
        "data_items": [_item(f"{v}{e}{s}", v, e, s, weight=1.0, value=1.0, std=0.1,
                             plot_type="horizontal") for v, e, s in ITEMS],
        "prediction_items": [_item(f"pred_{v}{e}{s}", v, e, s) for v, e, s in PREDICTIONS]}))
    (tmp_path / "params.json").write_text(json.dumps({"version": 1, "params": [
        {"name": "theta", "targets": ["decay/theta"], "min": 0.2, "max": 5.0}]}))
    out = tmp_path / "out"
    out.mkdir()

    payload = sensitivity_runner.run({
        "model_path": str(model_codegen.resolve_model_path(str(model), model_type)),
        "params_path": str(tmp_path / "params.json"),
        "obs_path": str(tmp_path / "obs.json"),
        "output_dir": str(out), "file_prefix": "decay", "model_type": model_type,
        "solver": solver_info["solver"], "solver_info": solver_info,
        "current_params": {"decay/theta": 1.0},
        "settings": {"method": "local", "gradient_method": gradient, "nominal": "current",
                     "include_prediction_items": True, "dt": 0.01}})

    assert payload["gradient_method"] == gradient
    assert payload["prediction_outputs"] == [f"pred_{v}{e}{s}" for v, e, s in PREDICTIONS]
    rows = payload["indices"]["local"]
    got = {name: next(iter(rows[name].values())) for name in payload["output_names"]}
    expected = [_exact(*item) for item in ITEMS + PREDICTIONS]
    assert list(got.values()) == pytest.approx(expected, rel=1e-3), got
