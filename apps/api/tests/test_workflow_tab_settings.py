"""A workflow tab runs live as its step's runs do: with the func files its workflow names
(not the working dir's) and its step's output step and solver settings (T-0311)."""
import json
import threading
from types import SimpleNamespace

import pytest

import engine as engine_mod
import main
import obs_series
import user_funcs
import workflow_manager
from conftest import LV_MODEL_PATH, upload_model


@pytest.fixture
def open_workflow(tmp_path, monkeypatch):
    """A workflow naming an operation funcs file, and a step naming its own cost funcs."""
    (tmp_path / "funcs").mkdir()
    for name in ("ops.py", "step_ops.py", "cost.py"):
        (tmp_path / "funcs" / name).write_text("")
    wf = tmp_path / "wf_calibration_workflow.json"
    wf.write_text(json.dumps({
        "workflow_name": "wf", "target": {"module_array": "a.json"},
        "settings": {"operation_funcs_external_path": "funcs/ops.py",
                     "solver_info": {"solver": "CVODE_myokit", "rtol": 1e-8}},
        "steps": [{"id": "kinetics", "settings": {
                      "dt": 1e-6, "solver_info": {"solver": "CVODE_myokit", "MaximumStep": 1e-6}}},
                  {"id": "own", "settings": {"operation_funcs_external_path": "funcs/step_ops.py",
                                             "cost_funcs_external_path": "funcs/cost.py"}}]}))
    manager = workflow_manager.workflow
    monkeypatch.setattr(manager, "path", str(wf))
    monkeypatch.setattr(type(manager), "loaded", property(lambda self: True))
    return tmp_path / "funcs"


def test_func_paths_are_the_workflows_with_the_steps_on_top(open_workflow):
    paths = workflow_manager.workflow.func_paths
    assert paths("kinetics") == {"operation": str(open_workflow / "ops.py")}
    assert paths("target") == {"operation": str(open_workflow / "ops.py")}
    assert paths("own") == {"operation": str(open_workflow / "step_ops.py"),
                            "cost": str(open_workflow / "cost.py")}


def test_external_path_answers_from_named_func_paths(open_workflow):
    named = user_funcs.FuncPaths(operation=str(open_workflow / "ops.py"),
                                 cost=str(open_workflow / "gone.py"))
    assert user_funcs.external_path("operation", named) == str(open_workflow / "ops.py")
    assert user_funcs.external_path("cost", named) is None      # not a file
    assert user_funcs.external_path("modifier", named) is None   # not named


def test_step_settings_merge_the_steps_over_the_workflows_one_level_deep(open_workflow):
    settings = workflow_manager.workflow.step_settings("kinetics")
    assert settings["dt"] == 1e-6
    assert settings["solver_info"] == {"solver": "CVODE_myokit", "rtol": 1e-8, "MaximumStep": 1e-6}
    assert "dt" not in workflow_manager.workflow.step_settings("target")


def test_a_tab_carries_its_workflows_func_paths(open_workflow, monkeypatch):
    record = main._ModelRecord("m", LV_MODEL_PATH, None)
    monkeypatch.setitem(main._models, "m", record)
    monkeypatch.setattr(main.engine, "model_settings", {})
    monkeypatch.setattr(main, "_workflow_view_models", {})
    monkeypatch.setattr(workflow_manager.workflow, "view_models", {})
    monkeypatch.setattr(workflow_manager.workflow, "view",
                        lambda name, work_dir: {"view": name, "kind": "step"})
    monkeypatch.setattr(main, "_load_cellml_view", lambda view, prefix: {"model_id": "m"})
    main._generate_view(main.WorkflowViewRequest(view="kinetics"), None)
    assert record.func_paths == {"operation": str(open_workflow / "ops.py")}
    assert main._funcs_source(record, "/w") == record.func_paths
    record.func_paths = None
    assert main._funcs_source(record, "/w") == "/w"   # a study: its working dir's


def test_a_tabs_live_run_plots_with_its_workflows_funcs(client, fake_helper, monkeypatch, tmp_path):
    asked = []
    monkeypatch.setattr(obs_series, "get_operation_funcs",
                        lambda output_dir=None: asked.append(output_dir) or {})
    model_id = upload_model(client, LV_MODEL_PATH)["model_id"]
    obs = {"protocol_info": {"pre_times": [0.0], "sim_times": [[5]], "params_to_change": {}},
           "data_items": [{"data_item_name": "x", "data_type": "constant", "operation": "max",
                           "operands": ["Lotka_Volterra_module/x"], "value": 1.0, "std": 0.1,
                           "experiment_idx": 0, "unit": "dimensionless"}]}
    assert client.post("/api/obs_data/upload",
                       json={"model_id": model_id, "obs_data": obs}).status_code == 200
    named = user_funcs.FuncPaths(operation=str(tmp_path / "ops.py"))
    main._models[model_id].func_paths = named
    resp = client.post("/api/simulate", json={"model_id": model_id, "params": {}, "sim_time": 5,
                                              "outputs": ["Lotka_Volterra_module/x"],
                                              "config_outputs_dir": str(tmp_path)})
    assert resp.status_code == 200, resp.text
    assert asked == [named]


def test_a_tab_runs_with_its_steps_output_step_and_solver_settings(open_workflow, monkeypatch):
    """The kinetics step is calibrated at dt 1e-6 s over a 5 ms protocol: at the app's
    0.01 s its live run had one sample, so no model line and no cost (T-0311)."""
    monkeypatch.setitem(main._models, "m", main._ModelRecord("m", LV_MODEL_PATH, None))
    monkeypatch.setattr(main.engine, "model_settings", {})
    monkeypatch.setattr(main.engine, "solver", "CVODE_myokit")
    main._adopt_step_settings("m", "kinetics")
    assert main.engine.dt_for("m") == 1e-6
    assert main.engine.solver_info_for("m")["MaximumStep"] == 1e-6
    assert main.engine.solver_info_for("m")["rtol"] == 1e-8
    assert main.engine.dt_for("other") == main.engine.dt         # other models: the app's
    # a step for another solver: its solver_info means nothing to the app's
    monkeypatch.setattr(main.engine, "solver", "BE_batched_c")
    monkeypatch.setattr(main.engine, "_solver_info", {})
    main._adopt_step_settings("m", "kinetics")
    assert main.engine.dt_for("m") == 1e-6
    assert main.engine.solver_info_for("m") == {}


def test_model_settings_drop_only_that_models_builds():
    eng = engine_mod.SimulationEngine()
    keys = {model: (model, "cellml", "CVODE_myokit") for model in ("a", "b")}
    for key in keys.values():
        eng._helpers[key] = eng._runners[key] = object()
        eng._drop_if_model_changed(key, LV_MODEL_PATH)               # built at these settings
    eng.set_model_settings("a", dt=1e-6, solver_info={"MaximumStep": 1e-6})
    for key in keys.values():                                        # each run's lookup
        eng._drop_if_model_changed(key, LV_MODEL_PATH)
    assert keys["a"] not in eng._helpers and keys["a"] not in eng._runners
    assert keys["b"] in eng._helpers and keys["b"] in eng._runners
    assert eng.dt_for("a") == 1e-6 and eng.dt_for("b") == eng.dt
    eng._helpers[keys["a"]] = object()
    eng._drop_if_model_changed(keys["a"], LV_MODEL_PATH)             # same settings: kept
    assert keys["a"] in eng._helpers
    eng.set_model_settings("a")                                       # back to the app's
    assert eng.dt_for("a") == eng.dt and "a" not in eng.model_settings
    eng._drop_if_model_changed(keys["a"], LV_MODEL_PATH)
    assert keys["a"] not in eng._helpers


def test_a_tab_opens_while_a_solve_holds_the_engine(open_workflow, monkeypatch):
    """#818: a live run holds the engine for its whole solve; opening a tab with settings
    of its own must not wait for it, or every other Workflow tab waits behind this one."""
    record = main._ModelRecord("m", LV_MODEL_PATH, None)
    monkeypatch.setitem(main._models, "m", record)
    monkeypatch.setattr(main.engine, "model_settings", {})
    monkeypatch.setattr(main.engine, "solver", "CVODE_myokit")
    monkeypatch.setattr(main, "_workflow_view_models", {})
    monkeypatch.setattr(workflow_manager.workflow, "view_models", {})
    monkeypatch.setattr(workflow_manager.workflow, "view",
                        lambda name, work_dir: {"view": name, "kind": "step"})
    monkeypatch.setattr(main, "_load_cellml_view", lambda view, prefix: {"model_id": "m"})
    opened = threading.Event()

    def open_tab():
        main._generate_view(main.WorkflowViewRequest(view="kinetics"), None)
        opened.set()

    with main.engine._lock:                                           # the solve
        threading.Thread(target=open_tab, daemon=True).start()
        assert opened.wait(5), "the tab waited for the running solve"
    assert main.engine.dt_for("m") == 1e-6


def test_a_model_with_its_own_dt_is_built_and_run_with_it(fake_helper, monkeypatch):
    built = []
    monkeypatch.setattr(engine_mod.engine, "helper_factory",
                        lambda **kw: built.append(kw["dt"]) or fake_helper)
    monkeypatch.setattr(engine_mod.engine, "model_settings", {})
    monkeypatch.setattr(engine_mod.engine, "_worker_call", lambda *a, **k: None)
    times = []
    monkeypatch.setattr(fake_helper, "update_times", lambda *a, **k: times.append(a), raising=False)
    engine_mod.engine.set_model_settings("tab", dt=1e-6)
    engine_mod.engine.simulate(model_id="tab", model_path=str(LV_MODEL_PATH), params={},
                               sim_time=1e-4, pre_time=0.0, outputs=[])
    assert built == [1e-6]
    assert times[-1][0] == 1e-6


def _tab_with_warm_up(monkeypatch, pre_times):
    record = main._ModelRecord("m", LV_MODEL_PATH, None)
    record.obs_data = SimpleNamespace(protocol_info={"pre_times": pre_times, "sim_times": [[1]]})
    monkeypatch.setitem(main._models, "m", record)
    monkeypatch.setattr(main.engine, "model_settings", {})
    monkeypatch.setattr(main.engine, "solver", "CVODE_myokit")
    monkeypatch.setattr(main.engine, "_solver_info", {"MaximumStep": 1e-3})


def test_a_tab_says_when_its_warm_up_is_millions_of_steps(monkeypatch):
    """#735, Q-0775: a 1e6 s warm-up at the 1e-3 step cap is a billion steps."""
    _tab_with_warm_up(monkeypatch, [600_000.0, 400_000.0])
    warning = main._warmup_warning("m")
    assert "1,000,000,000 solver steps at MaximumStep 0.001" in warning
    assert warning == ("Slow plots: the protocol's warm-up of 1e+06 s takes about 1,000,000,000 "
                       "solver steps at MaximumStep 0.001 (Settings → Max step). A larger step "
                       "is faster but can step over a short stimulus.")

    main.engine.set_model_settings("m", solver_info={"MaximumStep": 1e-2})
    warning = main._warmup_warning("m")
    assert "MaximumStep 0.01 (this step's solver_info)" in warning
    assert "Settings" not in warning


def test_an_offline_warm_up_counts(monkeypatch):
    """The first live run spends the offline warm-up too: 1e6 s at 1e-3 says so."""
    _tab_with_warm_up(monkeypatch, [0.0])
    main._models["m"].obs_data.protocol_info["offline_pre_time"] = 1e6
    warning = main._warmup_warning("m")
    assert warning.startswith("Slow plots: the protocol's offline warm-up of 1e+06 s takes about "
                              "1,000,000,000 solver steps")
    main._models["m"].obs_data.protocol_info["pre_times"] = [500.0]
    assert "warm-up of 500 s and offline warm-up of 1e+06 s take" in main._warmup_warning("m")


def test_a_short_warm_up_or_no_cap_says_nothing(monkeypatch):
    _tab_with_warm_up(monkeypatch, [500.0])   # 500,000 steps: under a million
    assert main._warmup_warning("m") is None
    _tab_with_warm_up(monkeypatch, [0.0])
    assert main._warmup_warning("m") is None
    _tab_with_warm_up(monkeypatch, [1e6])
    monkeypatch.setattr(main.engine, "run_solver_info", lambda solver, model_id=None: {})
    assert main._warmup_warning("m") is None
    main._models["m"].obs_data = None
    assert main._warmup_warning("m") is None


def test_the_tab_route_returns_the_warning_each_time(monkeypatch):
    """Not from the cached view: Settings' Max step may change between two opens."""
    monkeypatch.setattr(main, "_workflow_view", lambda req: {"model_id": "m"})
    monkeypatch.setattr(main, "_drop_superseded", lambda model_id: None)
    monkeypatch.setattr(main, "_warmup_warning", lambda model_id: f"slow {model_id}")
    assert main.workflow_view(main.WorkflowViewRequest(view="kinetics"))["warmup_warning"] == "slow m"


def test_the_warning_route_follows_a_max_step_change(monkeypatch):
    """A page asks again after Settings change: the answer follows Max step both ways."""
    _tab_with_warm_up(monkeypatch, [1e6])
    assert "MaximumStep 0.001" in main.get_warmup_warning("m")["warmup_warning"]
    monkeypatch.setattr(main.engine, "_solver_info", {"MaximumStep": 1.0})
    assert main.get_warmup_warning("m") == {"warmup_warning": None}
    monkeypatch.setattr(main.engine, "_solver_info", {"MaximumStep": 1e-3})
    assert main.get_warmup_warning("m")["warmup_warning"] is not None
