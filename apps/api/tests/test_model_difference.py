"""Two models compared by what they compute, not by their text: how PhLynx returns a model
(constants in another component, states started from a named constant, units redefined)
must read as unchanged, and an edit as an edit."""

import json

import pytest

import workflow_manager
import workflow_origin as wo
from model_difference import Maths, difference

HEAD = ('<model xmlns="http://www.cellml.org/cellml/2.0#" '
        'xmlns:cellml="http://www.cellml.org/cellml/2.0#" name="m">')
MATHS = '<math xmlns="http://www.w3.org/1998/Math/MathML">'
#: dv/dt = -k * v / tau, with k in the module's own units
DECAY = (MATHS + '<apply><eq/><apply><diff/><bvar><ci>t</ci></bvar><ci>v</ci></apply>'
         '<apply><times/><apply><minus/><ci>k</ci></apply><ci>v</ci></apply></apply></math>')


def _model(k="2", v="5", maths=DECAY, unused="1"):
    """A flat model: its constant in ``parameters``, its state's start value a number."""
    return f"""{HEAD}
  <units name="per_s"><unit units="second" exponent="-1"/></units>
  <component name="parameters">
    <variable name="k_decay" units="per_s" initial_value="{k}" interface="public"/>
    <variable name="spare" units="per_s" initial_value="{unused}"/></component>
  <component name="cell">
    <variable name="t" units="second"/>
    <variable name="k" units="per_s" interface="public"/>
    <variable name="v" units="dimensionless" initial_value="{v}"/>{maths}</component>
  <connection component_1="parameters" component_2="cell">
    <map_variables variable_1="k_decay" variable_2="k"/></connection></model>"""


def _rewritten(k="2", v="5.0", maths=DECAY):
    """The same model as PhLynx writes it: other components and order, the start value a
    named constant, the unit defined another way, the unused constant gone."""
    return f"""{HEAD}
  <component name="cell">
    <variable name="t" units="second" interface="public"/>
    <variable name="v_init" units="dimensionless" interface="public" initial_value="{v}"/>
    <variable name="v" units="dimensionless" initial_value="v_init"/>
    <variable name="k" units="rate" interface="public"/>{maths}</component>
  <component name="environment"><variable name="time" units="second" interface="public"/></component>
  <component name="instance_parameters">
    <variable name="k_decay" units="rate" initial_value="{k}" interface="public"/></component>
  <units name="ms"><unit units="second" prefix="milli"/></units>
  <units name="rate"><unit units="ms" exponent="-1" multiplier="0.001"/></units>
  <connection component_1="cell" component_2="environment">
    <map_variables variable_1="t" variable_2="time"/></connection>
  <connection component_1="cell" component_2="instance_parameters">
    <map_variables variable_1="k" variable_2="k_decay"/></connection></model>"""


def test_a_rewritten_model_is_the_same_model():
    assert difference(Maths(_rewritten()), Maths(_model())) is None


def test_an_edited_value_is_named_in_the_workflow_models_units():
    found = difference(Maths(_rewritten(k="4")), Maths(_model()))
    assert found == {"equations": False, "values": [
        {"name": "parameters/k_decay", "study": 4.0, "other": 2.0, "units": "per_s"}]}


def test_an_edited_start_value_is_a_value_not_an_equation():
    found = difference(Maths(_rewritten(v="6")), Maths(_model()))
    assert not found["equations"]
    assert [(v["name"], v["study"], v["other"]) for v in found["values"]] == [("cell/v", 6.0, 5.0)]


def test_an_edited_equation_is_said_with_no_value():
    edited = DECAY.replace("<times/>", "<divide/>")
    assert difference(Maths(_rewritten(maths=edited)), Maths(_model())) == {
        "equations": True, "values": []}


def test_a_value_no_equation_uses_and_one_left_out_are_not_differences():
    study = Maths(_model(k="4", unused="9"))
    assert difference(study, Maths(_model()), {"parameters/k_decay"}) is None
    assert difference(Maths(_model(unused="9")), Maths(_model())) is None


def test_values_given_beside_the_model_replace_its_own():
    assert difference(Maths(_model(k="4")), Maths(_model(), {"parameters/k_decay": 4.0})) is None
    assert difference(Maths(_model()), Maths(_model(), {"parameters/k_decay": 4.0}))["values"]


# -- a study and the workflow it came with -----------------------------------

@pytest.fixture
def archive(tmp_path):
    """``(study model, workflow)`` as an archive with a CellML target is unpacked."""
    pytest.importorskip("libcellml")
    workflow = tmp_path / "wf" / "calibration_workflow.json"
    (workflow.parent / "inputs").mkdir(parents=True)
    (workflow.parent / "inputs" / "target.cellml").write_text(_model())
    workflow.write_text(json.dumps({"target": {"cellml_model_path": "inputs/target.cellml"},
                                    "steps": [{"id": "fit"}]}))
    study = tmp_path / "study.cellml"
    study.write_text(_rewritten(k="4"))
    return study, workflow


@pytest.fixture
def plan(monkeypatch):
    """What CA's plan says of the target's values."""
    rows = []
    real = workflow_manager._ca_call
    monkeypatch.setattr(workflow_manager, "_ca_call", lambda name, *a, **k: (
        {"target_values": rows} if name == "plan_workflow" else real(name, *a, **k)))
    return rows


def test_a_study_edited_apart_from_its_workflow_is_reported(archive, plan):
    study, workflow = archive
    assert wo.model_differs(str(study), str(workflow)) == {
        "file": "target.cellml", "equations": False, "values": [
            {"name": "parameters/k_decay", "study": 4.0, "other": 2.0, "units": "per_s"}]}
    study.write_text(_rewritten())
    assert wo.model_differs(str(study), str(workflow)) is None


def test_a_value_a_step_gives_is_not_reported(archive, plan):
    study, workflow = archive
    plan.append({"name": "parameters/k_decay", "calibrated_by": ["fit"]})
    assert wo.model_differs(str(study), str(workflow)) is None


def test_a_target_value_a_step_scales_is_reported(archive, plan):
    """The run multiplies the target's own value, so an edit to it changes the run."""
    study, workflow = archive
    plan.append({"name": "parameters/k_decay", "set_by": ["scale"]})
    raw = json.loads(workflow.read_text())
    entry = {"parameter": "parameters/k_decay", "scale": 2, "of": "inherited", "reason": "r"}
    raw["steps"] = [{"id": "scale", "kind": "set", "set": [entry]}]
    workflow.write_text(json.dumps(raw))
    assert wo.model_differs(str(study), str(workflow))["values"][0]["study"] == 4.0
    raw["steps"][0]["set"] = [{"parameter": "parameters/k_decay", "value": 3, "reason": "r"}]
    workflow.write_text(json.dumps(raw))
    assert wo.model_differs(str(study), str(workflow)) is None


def test_only_a_model_with_imports_is_flattened(archive, plan, monkeypatch):
    """libCellML takes minutes to flatten a flat model of a few MB."""
    study, workflow = archive
    flattened = []
    monkeypatch.setattr("cellml_flatten.flatten_cellml",
                        lambda path: flattened.append(path) or _model(k="3"))
    assert wo.model_differs(str(study), str(workflow))["values"][0]["other"] == 2.0
    assert flattened == []
    target = workflow.parent / "inputs" / "target.cellml"
    target.write_text(f'{HEAD}<import xmlns:xlink="http://www.w3.org/1999/xlink" '
                      'xlink:href="part.cellml"/></model>')
    assert wo.model_differs(str(study), str(workflow))["values"][0]["other"] == 3.0
    assert flattened == [str(target)]


@pytest.mark.parametrize("steps, unit", [
    (["fit"], 'exponent="-1"'),
    ([{"id": "fit"}], 'exponent="-1" multiplier="0"'),
    ([{"id": "fit"}], 'exponent="-1" prefix="400"'),
])
def test_an_odd_archive_gives_no_notice_and_no_error(archive, plan, steps, unit):
    study, workflow = archive
    raw = json.loads(workflow.read_text())
    workflow.write_text(json.dumps({**raw, "steps": steps}))
    target = workflow.parent / "inputs" / "target.cellml"
    target.write_text(_model().replace('exponent="-1"', unit))
    assert wo.model_differs(str(study), str(workflow)) is None


def test_the_step_the_study_is_of_is_compared_by_its_own_model(archive, plan):
    study, workflow = archive
    raw = json.loads(workflow.read_text())
    (workflow.parent / "inputs" / "step.cellml").write_text(_model(k="4"))
    raw["steps"] = [{"id": "own", "model": {"cellml_model_path": "inputs/step.cellml"}},
                    {"id": "module", "model": {"module_type": "k", "version": "v1"}}]
    workflow.write_text(json.dumps(raw))
    assert wo.model_differs(str(study), str(workflow), "own") is None
    assert wo.model_differs(str(study), str(workflow), "module") is None   # no file to compare
    assert wo.model_differs(str(study), str(workflow), "target")["file"] == "target.cellml"


def test_a_targets_parameters_file_is_part_of_its_model(archive, plan):
    study, workflow = archive
    raw = json.loads(workflow.read_text())
    raw["target"]["parameters"] = "inputs/values.json"
    workflow.write_text(json.dumps(raw))
    values = workflow.parent / "inputs" / "values.json"
    values.write_text(json.dumps({"schema_version": 1, "parameters": {"k_decay": {"value": 4, "units": "per_s"}}}))
    assert wo.model_differs(str(study), str(workflow)) is None
    values.write_text(json.dumps({"schema_version": 1, "parameters": {"k_decay": {"value": 3, "units": "per_s"}}}))
    assert wo.model_differs(str(study), str(workflow))["values"][0]["other"] == 3.0


def test_a_workflow_that_cannot_be_read_reports_nothing(archive):
    study, workflow = archive
    (workflow.parent / "inputs" / "target.cellml").write_text("not a model")
    assert wo.model_differs(str(study), str(workflow)) is None
    workflow.write_text("[]")
    assert wo.model_differs(str(study), str(workflow)) is None
