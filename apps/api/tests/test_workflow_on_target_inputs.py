"""A step run on the target opens as the target's model with the step's own obs_data and
params_for_id (`inputs_from`): such a step has no model of its own (T-0259)."""
import json
import types

import pytest

import main
import workflow_manager


@pytest.fixture
def open_workflow(tmp_path, monkeypatch):
    """A workflow file with a sweep on the target naming its own inputs, opened in the
    manager; CA's view is a stub answering the target's inputs."""
    protocols = tmp_path / "protocols"
    protocols.mkdir()
    for name in ("fig16_obs_data.json", "target_obs_data.json"):
        (protocols / name).write_text("{}")
    wf = tmp_path / "enterocyte_calibration_workflow.json"
    wf.write_text(json.dumps({"workflow_name": "enterocyte", "target": {"module_array": "a.json"},
                              "steps": [{"id": "whole_cell", "obs_data": "protocols/target_obs_data.json"},
                                        {"id": "fig16_sweep", "kind": "sweep", "on_target": True,
                                         "obs_data": "protocols/fig16_obs_data.json"}]}))
    manager = workflow_manager.workflow
    monkeypatch.setattr(manager, "path", str(wf))
    monkeypatch.setattr(manager, "output_dir", str(tmp_path / "run"))
    monkeypatch.setattr(type(manager), "loaded", property(lambda self: True))
    views = []

    def view(name, work_dir):
        views.append(name)
        return {"view": name, "kind": "target", "model": {"module_array": "a.json"},
                "obs_data_path": str(protocols / "target_obs_data.json"), "params_for_id_path": None}

    monkeypatch.setattr(manager, "view", view)
    return {"protocols": protocols, "views": views}


def test_a_step_names_its_inputs_relative_to_the_workflow(open_workflow):
    paths = workflow_manager.workflow.step_input_paths("fig16_sweep")
    assert paths == {"obs_data_path": str(open_workflow["protocols"] / "fig16_obs_data.json"),
                     "params_for_id_path": None}
    with pytest.raises(workflow_manager.WorkflowError, match="no step"):
        workflow_manager.workflow.step_input_paths("nope")


def test_the_target_view_takes_a_step_on_the_targets_inputs(open_workflow, monkeypatch):
    loaded = []
    monkeypatch.setattr(main, "_load_cellml_view",
                        lambda view, prefix: loaded.append(view) or {"model_id": "m"})
    monkeypatch.setitem(main._models, "m", types.SimpleNamespace())
    monkeypatch.setattr(main, "_workflow_view_models", {})
    monkeypatch.setattr(workflow_manager.workflow, "view_models", {})
    result = main._generate_view(main.WorkflowViewRequest(view="target", inputs_from="fig16_sweep"), None)
    assert open_workflow["views"] == ["target"]             # the target's model
    assert loaded[-1]["obs_data_path"].endswith("fig16_obs_data.json")
    assert result["workflow_view"]["obs_data_path"].endswith("fig16_obs_data.json")
    # without it, the target's own
    main._generate_view(main.WorkflowViewRequest(view="target"), None)
    assert loaded[-1]["obs_data_path"].endswith("target_obs_data.json")
