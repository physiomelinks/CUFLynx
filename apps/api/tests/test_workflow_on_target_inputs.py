"""A step run on the target opens as the target's model with the step's own obs_data and
params_for_id (`inputs_from`): such a step has no model of its own (T-0259)."""
import json
import os
import threading
import time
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
        os.makedirs(work_dir, exist_ok=True)  # where CA writes the model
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


def _load_stub(monkeypatch):
    loaded = []

    def load(view, prefix):
        loaded.append(view)
        model_id = f"m{len(loaded)}"
        main._models[model_id] = types.SimpleNamespace()
        return {"model_id": model_id}

    monkeypatch.setattr(main, "_load_cellml_view", load)
    monkeypatch.setattr(main, "_workflow_view_models", {})
    monkeypatch.setattr(main, "_workflow_view_cache", {})
    monkeypatch.setattr(main, "_workflow_ca_views", {})
    monkeypatch.setattr(workflow_manager.workflow, "view_models", {})
    return loaded


def test_steps_on_the_target_share_the_targets_model_from_ca(open_workflow, monkeypatch):
    """CA builds the target once: a click on another box run on the target only takes that
    step's obs_data, so its Imports change at once (T-0322)."""
    loaded = _load_stub(monkeypatch)
    for inputs_from in ("", "fig16_sweep", "whole_cell"):
        main._workflow_view(main.WorkflowViewRequest(view="target", inputs_from=inputs_from))
    assert open_workflow["views"] == ["target"]
    assert [os.path.basename(v["obs_data_path"]) for v in loaded] == [
        "target_obs_data.json", "fig16_obs_data.json", "target_obs_data.json"]


def test_a_step_on_the_target_does_not_wait_for_the_box_being_built(open_workflow, monkeypatch):
    """Once CA's model of the target is kept, a box run on the target loads only its inputs
    and takes no turn behind the warm-up's box (T-0322)."""
    loaded = _load_stub(monkeypatch)
    main._workflow_view(main.WorkflowViewRequest(view="target"))
    answered = []
    with main._view_lock:              # the warm-up building another box
        click = threading.Thread(target=lambda: answered.append(main._workflow_view(
            main.WorkflowViewRequest(view="target", inputs_from="fig16_sweep"))))
        click.start()
        click.join(5)
        assert answered, "the click waited for the box being built"
    assert loaded[-1]["obs_data_path"].endswith("fig16_obs_data.json")
    assert open_workflow["views"] == ["target"]


def test_a_click_goes_before_the_warm_ups_next_box(open_workflow, monkeypatch):
    """The background build of every box takes the lock a click needs, one box at a time:
    while a click waits, it starts no other box (T-0322)."""
    _load_stub(monkeypatch)
    order = []
    started = threading.Event()

    def view(name, work_dir):
        order.append(name)
        if name == "slow":
            started.set()
            time.sleep(0.3)
        return {"view": name, "kind": "step", "model": {"module_array": "a.json"},
                "obs_data_path": None, "params_for_id_path": None}

    monkeypatch.setattr(workflow_manager.workflow, "view", view)
    monkeypatch.setattr(main, "_view_key", lambda req: ("w", req.view, req.inputs, req.inputs_from))
    monkeypatch.setattr(main, "_tab_views", lambda path: ["slow", "next"])
    monkeypatch.setenv("CUFLYNX_WARM_VIEWS", "1")
    monkeypatch.setattr(main, "_warm", {})
    monkeypatch.setattr(main, "WARM_BUDGET_S", 1e9)
    main._warm_views()
    started.wait(5)
    main._workflow_view(main.WorkflowViewRequest(view="clicked"))
    main._warm_thread.join(5)
    assert order == ["slow", "clicked", "next"]
    assert main._clicks_waiting == 0
