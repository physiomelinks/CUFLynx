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
    monkeypatch.setitem(main._models, "m", types.SimpleNamespace(obs_path=None, params_path=None, working_dir=None, step_files=None))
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
        main._models[model_id] = types.SimpleNamespace(obs_path=None, params_path=None, working_dir=None, step_files=None)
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


def _rerun(step="whole_cell"):
    """A step ran again: its result changes, so every tab is built from something new."""
    out = os.path.join(workflow_manager.workflow.output_dir, step)
    os.makedirs(out, exist_ok=True)
    path = os.path.join(out, "step_result.json")
    previous = os.stat(path).st_mtime_ns if os.path.isfile(path) else 0
    with open(path, "w") as f:
        json.dump({"step": step, "at": time.time()}, f)
    os.utime(path, ns=(previous + 10**9, previous + 10**9))


@pytest.fixture
def tabs(open_workflow, monkeypatch):
    _load_stub(monkeypatch)
    monkeypatch.setattr(main, "_tab_models", {}, raising=False)
    monkeypatch.setattr(main, "_superseded", set(), raising=False)
    return open_workflow


def _click(view, inputs_from=""):
    return main.workflow_view(main.WorkflowViewRequest(view=view, inputs_from=inputs_from))["model_id"]


def test_a_tab_rebuilt_after_a_run_forgets_its_old_model_at_the_next_click(tabs):
    """Each tab keeps one model: the one a run replaced is forgotten once a box is clicked
    (T-0417), and until then the box open during the run keeps working."""
    first = _click("target")
    on_target = _click("target", "fig16_sweep")
    _rerun()
    # the warm-up builds the boxes again while the target's box is still open
    rebuilt = main._workflow_view(main.WorkflowViewRequest(view="target"), background=True)
    assert rebuilt["model_id"] != first and first in main._models
    assert main._get_model(first) is main._models[first]  # the open box still answers
    clicked = _click("target", "fig16_sweep")
    assert clicked != on_target
    assert first not in main._models and on_target not in main._models
    assert {rebuilt["model_id"], clicked} <= set(main._models)
    assert not any(v["model_id"] in (first, on_target) for v in main._workflow_view_cache.values())
    # clicking back to a box returns its current model, built once
    assert _click("target") == rebuilt["model_id"]


def test_reruns_leave_one_model_per_tab_after_a_click(tabs):
    built = []
    for _ in range(3):
        built.append(main._workflow_view(main.WorkflowViewRequest(view="target"),
                                         background=True)["model_id"])
        _rerun()
    built += [_click("target"), _click("target", "fig16_sweep")]
    assert [m for m in built if m in main._models] == built[-2:]
    assert not main._superseded


def test_cas_model_of_a_tab_is_kept_once_and_its_old_folder_removed(tabs):
    _click("target")
    (first,) = main._workflow_ca_views.values()
    _rerun()
    _click("target")
    (second,) = main._workflow_ca_views.values()
    assert second[1] != first[1] and second[1].is_dir() and not first[1].exists()
