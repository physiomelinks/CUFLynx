"""Local sensitivity when the model fails at one parameter's stepped value (#745)."""

import json

import pytest

import model_codegen
import sensitivity_runner

# dx/dt = -theta x - sqrt(kappa - 1): at kappa = 1 the model runs, one step below it
# the right-hand side is NaN and the solver fails.
MODEL = """<?xml version="1.0" encoding="UTF-8"?>
<model xmlns="http://www.cellml.org/cellml/2.0#" name="decay">
  <component name="environment">
    <variable name="time" units="second" interface="public"/>
  </component>
  <component name="decay">
    <variable name="t" units="second" interface="public"/>
    <variable name="theta" units="dimensionless" initial_value="1"/>
    <variable name="kappa" units="dimensionless" initial_value="1"/>
    <variable name="x" units="dimensionless" initial_value="2.0" interface="public"/>
    <math xmlns="http://www.w3.org/1998/Math/MathML" xmlns:cellml="http://www.cellml.org/cellml/2.0#">
      <apply><eq/>
        <apply><diff/><bvar><ci>t</ci></bvar><ci>x</ci></apply>
        <apply><minus/>
          <apply><minus/><apply><times/><ci>theta</ci><ci>x</ci></apply></apply>
          <apply><root/>
            <apply><minus/><ci>kappa</ci><cn cellml:units="dimensionless">1</cn></apply>
          </apply>
        </apply>
      </apply>
    </math>
  </component>
  <connection component_1="environment" component_2="decay">
    <map_variables variable_1="time" variable_2="t"/>
  </connection>
</model>
"""


@pytest.mark.integration
def test_a_parameter_whose_stepped_run_fails_is_empty_and_named(
        requires_simulation, tmp_path, capfd):
    model = tmp_path / "decay.cellml"
    model.write_text(MODEL)
    (tmp_path / "obs.json").write_text(json.dumps({
        "protocol_info": {"pre_times": [0.0], "sim_times": [[1.0]]},
        "data_items": [{"data_item_name": "x_min", "data_type": "constant",
                        "operation": "min", "operands": ["decay/x"],
                        "unit": "dimensionless", "experiment_idx": 0,
                        "subexperiment_idx": 0, "weight": 1.0, "value": 1.0,
                        "std": 0.1, "plot_type": "horizontal"}]}))
    (tmp_path / "params.json").write_text(json.dumps({"version": 1, "params": [
        {"name": "theta", "targets": ["decay/theta"], "min": 0.2, "max": 5.0},
        {"name": "kappa", "targets": ["decay/kappa"], "min": 0.5, "max": 2.0}]}))
    out = tmp_path / "out"
    out.mkdir()
    solver_info = {"solver": "CVODE_myokit", "rtol": 1e-8, "atol": 1e-10}

    payload = sensitivity_runner.run({
        "model_path": str(model_codegen.resolve_model_path(str(model), "cellml")),
        "params_path": str(tmp_path / "params.json"),
        "obs_path": str(tmp_path / "obs.json"),
        "output_dir": str(out), "file_prefix": "decay", "model_type": "cellml",
        "solver": "CVODE_myokit", "solver_info": solver_info,
        "current_params": {"decay/theta": 1.0, "decay/kappa": 1.0},
        "settings": {"method": "local", "gradient_method": "FD", "nominal": "current",
                     "dt": 0.01}})

    row = payload["indices"]["local"][payload["output_names"][0]]
    assert row["decay/kappa"] is None
    assert row["decay/theta"] is not None
    assert "no value for decay/kappa" in capfd.readouterr().out
