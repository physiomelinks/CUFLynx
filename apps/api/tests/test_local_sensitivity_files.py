"""A direct local sensitivity run writes libcuflynx's signed and relative files (#746)."""

import csv
import json
import math

import pytest

import ca_run_history
import model_codegen
import sensitivity_runner

# dx/dt = -theta x, x(0) = 2, z = x - 3 (negative throughout)
MODEL = """<?xml version="1.0" encoding="UTF-8"?>
<model xmlns="http://www.cellml.org/cellml/2.0#" name="decay">
  <component name="environment">
    <variable name="time" units="second" interface="public"/>
  </component>
  <component name="decay">
    <variable name="t" units="second" interface="public"/>
    <variable name="theta" units="dimensionless" initial_value="1"/>
    <variable name="x" units="dimensionless" initial_value="2.0" interface="public"/>
    <variable name="z" units="dimensionless" interface="public"/>
    <math xmlns="http://www.w3.org/1998/Math/MathML" xmlns:cellml="http://www.cellml.org/cellml/2.0#">
      <apply><eq/>
        <apply><diff/><bvar><ci>t</ci></bvar><ci>x</ci></apply>
        <apply><minus/><apply><times/><ci>theta</ci><ci>x</ci></apply></apply>
      </apply>
      <apply><eq/><ci>z</ci>
        <apply><minus/><ci>x</ci><cn cellml:units="dimensionless">3</cn></apply>
      </apply>
    </math>
  </component>
  <connection component_1="environment" component_2="decay">
    <map_variables variable_1="time" variable_2="t"/>
  </connection>
</model>
"""


def _item(variable):
    return {"data_item_name": variable, "data_type": "constant", "operation": "min",
            "operands": [f"decay/{variable}"], "unit": "dimensionless", "experiment_idx": 0,
            "subexperiment_idx": 0, "weight": 1.0, "value": 1.0, "std": 0.1,
            "plot_type": "horizontal"}


def _read(path):
    with open(path, newline="") as fh:
        rows = list(csv.reader(fh))
    return {row[0]: float(row[1]) for row in rows[1:]}


@pytest.mark.integration
def test_the_signed_and_relative_files_have_libcuflynxs_meanings(requires_simulation, tmp_path):
    """At theta = 1, t = 1: x = 2/e, dx/dtheta = dz/dtheta = -x. Signed (p / Y) dY/dp is
    -1 for x and -x / z > 0 for z; libcuflynx's relative |p| dY/dp / |Y| is -x / |z| < 0."""
    model = tmp_path / "decay.cellml"
    model.write_text(MODEL)
    (tmp_path / "obs.json").write_text(json.dumps({
        "protocol_info": {"pre_times": [0.0], "sim_times": [[1.0]]},
        "data_items": [_item("x"), _item("z")]}))
    (tmp_path / "params.json").write_text(json.dumps({"version": 1, "params": [
        {"name": "theta", "targets": ["decay/theta"], "min": 0.2, "max": 5.0}]}))
    out = tmp_path / "out"
    out.mkdir()

    sensitivity_runner.run({
        "model_path": str(model_codegen.resolve_model_path(str(model), "cellml")),
        "params_path": str(tmp_path / "params.json"), "obs_path": str(tmp_path / "obs.json"),
        "output_dir": str(out), "file_prefix": "decay", "model_type": "cellml",
        "solver": "CVODE_myokit",
        "solver_info": {"solver": "CVODE_myokit", "rtol": 1e-10, "atol": 1e-12},
        "current_params": {"decay/theta": 1.0},
        "settings": {"method": "local", "gradient_method": "FD", "nominal": "current",
                     "rel_step": 1e-4, "dt": 0.01}})

    x = 2 * math.exp(-1)
    signed = next(out.rglob(ca_run_history.LOCAL_SA_FILES["signed"]))
    relative = signed.with_name(ca_run_history.LOCAL_SA_FILES["relative"])
    by_row = lambda values: [v for k, v in sorted(values.items())]  # noqa: E731
    assert by_row(_read(signed)) == pytest.approx([-1.0, -x / (x - 3)], rel=1e-3)
    assert by_row(_read(relative)) == pytest.approx([-1.0, -x / abs(x - 3)], rel=1e-3)
    # Reopened, the result shows the signed values the heatmap showed.
    local = ca_run_history.local_sensitivity(str(signed.parent))["indices"]["local"]
    assert by_row({k: next(iter(v.values())) for k, v in local.items()}) == pytest.approx(
        [-1.0, -x / (x - 3)], rel=1e-3)
