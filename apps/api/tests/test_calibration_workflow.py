"""Calibration workflows in the GUI (calibration_workflow.py + the /api/workflow routes).

Everything about a workflow is CA's (libcuflynx.calibration_workflow); CUFLynx keeps
which one is open, runs it as a subprocess and loads its tabs as studies. The unit tier
injects a fake CA module and a fake runner; the integration tier runs CA's own fixture
library (libcuflynx.external_testing.workflow_library) for real.
"""

import base64
import io
import json
import os
import subprocess
import sys
import time
import types
import zipfile
from pathlib import Path

import pytest

import workflow_manager as workflow_mod
import main
import omex_import
import settings_store
import study_workflow
import working_dir
from conftest import (LV_MODEL_PATH, LV_OBS_DATA_PATH, LV_PARAMS_CSV_PATH, ca_model_name,
                      set_ca_module)

WORKFLOW = {
    "workflow_name": "demo",
    "target": {"module_type": "twin", "version": "v1", "parameterisation": "split"},
    "steps": [
        {"id": "fit_a", "model": {"module_type": "lin_a", "version": "v1", "parameterisation": "fit_a"},
         "obs_data": "fit_a_obs_data.json", "params_for_id": "fit_a_params_for_id.json"},
        {"id": "rest", "model": "chain_module_array.csv",
         "obs_data": "rest_obs_data.json", "params_for_id": "rest_params_for_id.json",
         "fixed_from": ["fit_a"]},
    ],
}


class UnsetParametersError(ValueError):
    """Shaped as CA's (libcuflynx.calibration_workflow.UnsetParametersError)."""

    def __init__(self, step_id, names):
        self.step_id, self.names = step_id, list(names)
        super().__init__(f'step "{step_id}": {len(names)} parameter(s) have no value: '
                         f'{", ".join(names)}.')


def _fake_ca(monkeypatch, calls=None, plan_error=None, refuse=None, model_error=None,
             incomplete=None, status_error=None):
    """A stand-in for libcuflynx.calibration_workflow, recording what it was asked. Its status
    raises ``status_error``, as CA's does when it cannot read a step's input."""
    calls = calls if calls is not None else []
    mod = types.ModuleType("calibration_workflow")

    class FakeWorkflowError(ValueError):
        pass

    def load_workflow(path, module_library_dirs=None):
        calls.append(("load", path, list(module_library_dirs or [])))
        if refuse:
            raise FakeWorkflowError(refuse)
        raw = json.loads(Path(path).read_text())
        # like CA's parse: each step's file made absolute against the workflow's folder
        folder = os.path.dirname(os.path.abspath(path))
        steps = [types.SimpleNamespace(**{k: os.path.normpath(os.path.join(folder, s[k]))
                                          for k in ("model", "obs_data", "params_for_id")
                                          if isinstance(s.get(k), str)})
                 for s in raw.get("steps") or []]
        return types.SimpleNamespace(name=raw["workflow_name"], steps=steps, raw=raw)

    def plan_workflow(path, module_library_dirs=None):
        calls.append(("plan", path, list(module_library_dirs or [])))
        if plan_error:
            raise FakeWorkflowError(plan_error)
        return {"workflow_name": "demo", "steps": [{"id": "fit_a"}, {"id": "rest"}],
                "target": json.loads(Path(path).read_text())["target"],
                "target_values": [
                    {"name": "A/p", "value": 1.0, "units": "", "origin": "measured",
                     "data_reference": "smith2001", "reason": "", "calibrated_by": ["fit_a"]},
                    {"name": "C/k", "value": 2.0, "units": "", "origin": None,
                     "data_reference": "", "reason": "", "calibrated_by": []}]}

    def workflow_status(path, output_dir, module_library_dirs=None):
        calls.append(("status", path, output_dir))
        if status_error:
            raise status_error
        return {"steps": {"fit_a": {"status": "done", "stale": False},
                          "rest": {"status": "not_run", "stale": False}}, "complete": False}

    def workflow_model(path, view, output_dir, work_dir, module_library_dirs=None):
        calls.append(("model", view, output_dir))
        if isinstance(model_error, BaseException):
            raise model_error
        if model_error:
            model_error()
        return {"view": view, "kind": "step", "model": WORKFLOW["steps"][0]["model"],
                "step_id": view, "place": "A",
                "model_path": str(LV_MODEL_PATH), "obs_data_path": str(LV_OBS_DATA_PATH),
                "params_for_id_path": str(LV_PARAMS_CSV_PATH),
                "fixed": [{"model_name": "p_mod_A", "value": 2.0, "from_step": "fit_a"}],
                "calibrated": [], "waiting_for": [], "stale": [], "param_id_output_dir": None}

    def pack_workflow(path, dest_dir, module_library_dirs=None):
        os.makedirs(dest_dir, exist_ok=True)
        Path(dest_dir, "calibration_workflow.json").write_text(Path(path).read_text())
        return {"files": ["calibration_workflow.json"]}

    def write_calibrated_parameters_to(path, output_dir, dest, module_library_dirs=None):
        calls.append(("calibrated", output_dir, dest))
        if incomplete:
            raise FakeWorkflowError(incomplete)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        # nested JSON, as CA writes it (utilities/parameters_file.py)
        Path(dest).write_text(json.dumps({"schema_version": 1, "global": {
            "R": {"value": 8.314, "units": "J_per_mol_K", "data_reference": "given"}},
            "C": {"x": {"value": 2.5, "units": "m", "data_reference": "calibrated"}},
            "heart": {"lv": {"E": {"value": "3e8", "units": "Pa", "data_reference": "d"}}}}))
        return dest

    for fn in (load_workflow, plan_workflow, workflow_status, workflow_model, pack_workflow,
               write_calibrated_parameters_to):
        setattr(mod, fn.__name__, fn)
    set_ca_module(monkeypatch, "calibration_workflow", mod)
    return calls


@pytest.fixture
def workflow_file(tmp_path):
    path = tmp_path / "study" / "workflow.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(WORKFLOW))
    return path


@pytest.fixture
def library(tmp_path, client):
    directory = tmp_path / "library"
    directory.mkdir()
    r = client.post("/api/config", json={"module_library_dirs": [str(directory)]})
    assert r.status_code == 200, r.text
    return directory


# ---------------------------------------------------------------------------
# settings
# ---------------------------------------------------------------------------
def test_module_library_dirs_are_a_persisted_setting(client, tmp_path):
    assert client.get("/api/config").json()["module_library_dirs"] == []
    r = client.post("/api/config", json={"module_library_dirs": [str(tmp_path), " "]})
    assert r.status_code == 200, r.text
    assert r.json()["module_library_dirs"] == [str(tmp_path)]
    assert settings_store.load()["module_library_dirs"] == [str(tmp_path)]
    # a payload that does not mention it leaves it alone
    assert client.post("/api/config", json={}).json()["module_library_dirs"] == [str(tmp_path)]
    r = client.post("/api/config", json={"module_library_dirs": [str(tmp_path / "nope")]})
    assert r.status_code == 422 and "not a directory" in r.json()["detail"]


# ---------------------------------------------------------------------------
# opening a workflow
# ---------------------------------------------------------------------------
def test_opening_a_workflow_asks_ca_with_the_configured_libraries(
        client, monkeypatch, workflow_file, library, tmp_path):
    calls = _fake_ca(monkeypatch)
    outputs = tmp_path / "outputs"
    r = client.post("/api/workflow/load",
                    json={"path": str(workflow_file), "config_outputs_dir": str(outputs)})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["loaded"] and body["workflow"]["workflow_name"] == "demo"
    # a workflow from outside the working dir runs into a folder of its own in the working
    # dir's workflow/ (#812)
    run = Path(body["output_dir"])
    assert run.name == "output" and run.parent.parent == outputs / "workflow"
    assert run.parent.name.startswith("demo-")
    assert [s["id"] for s in body["plan"]["steps"]] == ["fit_a", "rest"]
    assert ("load", str(workflow_file), [str(library)]) in calls
    # nothing has run there yet, so there is no status to ask CA for
    assert "status" not in body
    # but every value of the target is in a box by its origin, from CA's plan
    assert [b["id"] for b in body["value_origins"]["boxes"]] == ["measured", "unrecorded"]
    assert client.get("/api/workflow").json()["path"] == str(workflow_file)


def test_an_input_file_that_cannot_be_read_is_named_with_its_reason(
        client, monkeypatch, workflow_file, tmp_path):
    """CA's status reads each step's inputs; one that cannot be read is a 422 naming the file
    and why (#799), on opening the workflow and on reloading the Workflow view."""
    obs = str(workflow_file.parent / "fit_a_obs_data.json")
    load = {"path": str(workflow_file), "config_outputs_dir": str(tmp_path / "outputs")}
    _fake_ca(monkeypatch)
    opened = client.post("/api/workflow/load", json=load)
    assert opened.status_code == 200, opened.text
    Path(opened.json()["output_dir"]).mkdir(parents=True)   # a run directory: CA's status is asked
    _fake_ca(monkeypatch, status_error=PermissionError(13, "Permission denied", obs))
    for r in (client.get("/api/workflow"), client.post("/api/workflow/load", json=load)):
        assert r.status_code == 422, r.text
        assert r.json()["detail"] == f"{obs}: Permission denied"


def test_a_workflow_file_that_cannot_be_read_is_named_with_its_reason(
        client, monkeypatch, workflow_file, tmp_path):
    """The open workflow's file becoming unreadable is a 422 naming it, on a tab, on the
    target's modules and on a step's input."""
    _fake_ca(monkeypatch)
    opened = client.post("/api/workflow/load", json={
        "path": str(workflow_file), "config_outputs_dir": str(tmp_path / "outputs")})
    assert opened.status_code == 200, opened.text

    def unreadable(*args, **kwargs):
        raise PermissionError(13, "Permission denied", str(workflow_file))

    monkeypatch.setattr(workflow_mod, "_ca_call", unreadable)     # CA reads the file too
    monkeypatch.setattr(workflow_mod, "open", unreadable, raising=False)
    outputs = str(tmp_path / "outputs")
    for r in (client.get("/api/workflow/target_modules"),
              client.post("/api/workflow/view",
                          json={"view": "fit_a", "config_outputs_dir": outputs}),
              client.get("/api/workflow/step_input",
                         params={"step_id": "fit_a", "role": "obs_data"})):
        assert r.status_code == 422, r.text
        assert f"{workflow_file}: Permission denied" in r.json()["detail"]


def test_an_error_with_no_text_is_named_by_its_type():
    assert workflow_mod.os_error_message(PermissionError()) == "PermissionError"


def test_an_edit_that_is_saved_says_so_when_the_workflow_cannot_be_read_back(
        client, monkeypatch, workflow_file, tmp_path):
    obs = str(workflow_file.parent / "fit_a_obs_data.json")
    _fake_ca(monkeypatch)
    opened = client.post("/api/workflow/load", json={
        "path": str(workflow_file), "config_outputs_dir": str(tmp_path / "outputs")})
    Path(opened.json()["output_dir"]).mkdir(parents=True)
    _fake_ca(monkeypatch, status_error=PermissionError(13, "Permission denied", obs))
    monkeypatch.setattr(study_workflow, "_checked", lambda raw, path: None)
    r = client.post("/api/workflow/description", json={"description": "First fit."})
    assert json.loads(workflow_file.read_text())["description"] == "First fit."
    assert r.status_code == 422
    assert r.json()["detail"] == (
        f"The change is saved, but the workflow cannot be shown again. {obs}: Permission denied")


def test_a_workflow_ca_cannot_resolve_still_shows_what_it_says(
        client, monkeypatch, workflow_file):
    _fake_ca(monkeypatch, plan_error='no module lin_a version v1 in the module library')
    body = client.post("/api/workflow/load", json={"path": str(workflow_file)}).json()
    assert body["workflow"]["steps"][0]["id"] == "fit_a"
    assert "no module lin_a" in body["plan_error"] and "plan" not in body


def test_ca_refusals_reach_the_user_verbatim(client, monkeypatch, workflow_file):
    """A workflow CA refuses (C-0012: one written before figure steps, with
    external_figures) still opens, its steps shown and CA's reason as plan_error, which
    stops a run; a file that is no workflow is not opened."""
    why = 'step "rest" takes values from unknown step "nope".'
    _fake_ca(monkeypatch, refuse=why, plan_error=why)
    r = client.post("/api/workflow/load", json={"path": str(workflow_file)})
    assert r.status_code == 200, r.text
    assert r.json()["plan_error"] == why
    assert [s["id"] for s in r.json()["workflow"]["steps"]] == ["fit_a", "rest"]
    not_a_workflow = workflow_file.parent / "obs_data.json"
    not_a_workflow.write_text(json.dumps({"protocol_info": {}, "data_items": []}))
    r = client.post("/api/workflow/load", json={"path": str(not_a_workflow)})
    assert r.status_code == 422 and r.json()["detail"] == why


def test_an_older_ca_without_workflows_is_named(client, monkeypatch, workflow_file):
    set_ca_module(monkeypatch, "calibration_workflow", None)
    r = client.post("/api/workflow/load", json={"path": str(workflow_file)})
    assert r.status_code == 501
    assert "calibration_workflow" in r.json()["detail"]


def test_a_workflow_can_be_uploaded(client, monkeypatch):
    calls = _fake_ca(monkeypatch)
    r = client.post("/api/workflow/upload",
                    files={"file": ("calibration_workflow.json", json.dumps(WORKFLOW),
                                    "application/json")})
    assert r.status_code == 200, r.text
    path = r.json()["path"]
    assert path.startswith(str(main.UPLOAD_DIR)) and json.loads(Path(path).read_text()) == WORKFLOW
    assert calls[0][0] == "load"
    r = client.post("/api/workflow/upload", files={"file": ("x.json", "{nope", "application/json")})
    assert r.status_code == 422


def test_an_uploaded_workflow_naming_files_by_relative_path_says_to_open_it_with_browse(
        client, monkeypatch, tmp_path):
    _fake_ca(monkeypatch)
    absolute = tmp_path / "rest_obs_data.json"
    absolute.write_text("{}")
    fit_a, rest = WORKFLOW["steps"]
    uploaded = {**WORKFLOW, "steps": [fit_a, {**rest, "obs_data": str(absolute)}]}
    r = client.post("/api/workflow/upload",
                    files={"file": ("calibration_workflow.json", json.dumps(uploaded),
                                    "application/json")})
    assert r.status_code == 200, r.text
    assert r.json()["upload_hint"] == (
        "This workflow names its files relative to its own folder, which an upload does not "
        "carry, so these are not found: chain_module_array.csv, fit_a_obs_data.json, "
        "fit_a_params_for_id.json, rest_params_for_id.json. Open it with Browse (the folder "
        "icon next to Open), or upload an OMEX that packs its files.")
    stored = r.json()["path"]

    # a file given to a step in the app is no longer named
    r = client.post("/api/workflow/step_input",
                    json={"step_id": "fit_a", "role": "obs_data", "content": "{}"})
    assert r.status_code == 200, r.text
    hint = client.get("/api/workflow").json()["upload_hint"]
    assert "fit_a_obs_data.json" not in hint and "fit_a_params_for_id.json" in hint

    # opened by its path, a workflow says nothing of uploads
    r = client.post("/api/workflow/load", json={"path": stored})
    assert r.status_code == 200, r.text
    assert "upload_hint" not in r.json()


@pytest.mark.parametrize("named", [["../../../../..", "modules"], "../../../../.."])
def test_an_uploaded_workflow_s_relative_library_folders_are_named_not_searched(
        client, monkeypatch, tmp_path, named):
    """A module library folder an upload names relative to its own folder would be the folder
    a "../" climbs to from the uploads folder (the home folder): it is taken out of the kept
    copy, so CA never searches it, and named; absolute ones stay, as do "~" ones, which CA
    expands from the home folder, an absolute one padded with spaces, which CA strips, and a
    blank one, left for CA to read as it would without CUFLynx (#770)."""
    calls = _fake_ca(monkeypatch)
    absolute = str(tmp_path / "lib")
    kept_libraries = ["~/lib", f" {absolute} ", ""]
    libraries = named + kept_libraries if isinstance(named, list) else named
    steps = [{**s, **{k: str(tmp_path / s[k]) for k in ("model", "obs_data", "params_for_id")
                      if isinstance(s.get(k), str)}} for s in WORKFLOW["steps"]]
    for s in steps:
        for k in ("obs_data", "params_for_id"):
            Path(s[k]).write_text("{}")
    uploaded = {**WORKFLOW, "module_library_dirs": libraries, "steps": steps}
    r = client.post("/api/workflow/upload",
                    files={"file": ("calibration_workflow.json", json.dumps(uploaded),
                                    "application/json")})
    assert r.status_code == 200, r.text
    kept = json.loads(Path(r.json()["path"]).read_text())
    assert kept["module_library_dirs"] == (kept_libraries if isinstance(named, list) else [])
    assert kept["steps"] == steps
    assert calls[0] == ("load", r.json()["path"], [])
    dropped = ", ".join(named) if isinstance(named, list) else named
    assert r.json()["upload_hint"] == (
        f"Its module library folders, named relative to its own folder, are not searched "
        f"({dropped}): library modules come from the libraries set in Settings. Open it with "
        "Browse (the folder icon next to Open), or upload an OMEX that packs its files.")
    assert client.get("/api/workflow").json()["upload_hint"] == r.json()["upload_hint"]
    r = client.post("/api/workflow/load", json={"path": r.json()["path"]})
    assert "upload_hint" not in r.json()


def test_a_file_given_for_a_step_naming_one_outside_the_upload_goes_beside_it(
        client, monkeypatch, tmp_path):
    """An uploaded workflow is a stored version: a step's "../" file is not overwritten
    outside it (from the scratch copy that climbs to anywhere), but written beside the
    workflow and named by the step, and the hint stops naming it."""
    _fake_ca(monkeypatch)
    work = tmp_path / "work"
    fit_a, rest = WORKFLOW["steps"]
    outside = "../../../../../lin_a/fit_a/fit_a_obs_data.json"
    uploaded = {**WORKFLOW, "steps": [{**fit_a, "obs_data": outside}, rest]}
    r = client.post(f"/api/workflow/upload?config_outputs_dir={work}",
                    files={"file": ("calibration_workflow.json", json.dumps(uploaded),
                                    "application/json")})
    assert r.status_code == 200, r.text
    assert os.path.normpath(outside) in r.json()["upload_hint"]

    r = client.post("/api/workflow/step_input",
                    json={"step_id": "fit_a", "role": "obs_data", "content": '{"a": 1}'})
    assert r.status_code == 200, r.text
    described = client.get("/api/workflow").json()
    folder = Path(described["path"]).parent
    assert working_dir.is_inside(work, folder)
    assert (folder / "fit_a_obs_data.json").read_text() == '{"a": 1}'
    step = described["workflow"]["steps"][0]
    assert step["obs_data"] == "fit_a_obs_data.json"
    assert os.path.normpath(outside) not in described["upload_hint"]


def test_a_relative_file_climbing_past_the_root_is_still_named(monkeypatch, tmp_path):
    """From a shallow folder, CA resolves a long "../" path to one that looks absolute; it is
    still a file named relative to the workflow, and is named."""
    _fake_ca(monkeypatch)
    # far past the root, more "../" than the temp dir CUFLynx copies into is deep (CI's /tmp)
    climb = "../" * (3 * str(tmp_path).count(os.sep) + 10) + "lib/fit_a_obs_data.json"
    climb = os.path.normpath(climb)
    fit_a, rest = WORKFLOW["steps"]
    path = tmp_path / "calibration_workflow.json"
    path.write_text(json.dumps({**WORKFLOW, "steps": [{**fit_a, "obs_data": climb}, rest]}))
    named = workflow_mod.missing_relative_files(str(path), [])
    assert climb in named  # as written, not as it resolves from this folder


def test_an_uploaded_workflow_naming_its_files_by_absolute_path_has_no_hint(
        client, monkeypatch, tmp_path):
    _fake_ca(monkeypatch)
    steps = [{**s, **{k: str(tmp_path / s[k]) for k in ("model", "obs_data", "params_for_id")
                      if isinstance(s.get(k), str)}} for s in WORKFLOW["steps"]]
    for s in steps:
        for k in ("obs_data", "params_for_id"):
            Path(s[k]).write_text("{}")
    r = client.post("/api/workflow/upload",
                    files={"file": ("calibration_workflow.json",
                                    json.dumps({**WORKFLOW, "steps": steps}), "application/json")})
    assert r.status_code == 200, r.text
    assert "upload_hint" not in r.json()


def test_a_run_directory_reopens_its_workflow_and_results(
        client, monkeypatch, workflow_file, tmp_path):
    calls = _fake_ca(monkeypatch)
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "calibration_workflow.json").write_text(json.dumps(WORKFLOW))
    (run_dir / "workflow_result.json").write_text(json.dumps({"workflow_file": str(workflow_file)}))
    body = client.post("/api/workflow/load", json={"run_dir": str(run_dir)}).json()
    # the original file (its relative library dirs mean something there), this run's results
    assert body["path"] == str(workflow_file) and body["output_dir"] == str(run_dir)
    assert body["status"]["steps"]["fit_a"]["status"] == "done"
    assert ("status", str(workflow_file), str(run_dir)) in calls
    r = client.post("/api/workflow/load", json={"run_dir": str(tmp_path)})
    assert r.status_code == 422 and "not a calibration workflow run" in r.json()["detail"]
    found = client.get("/api/outputs/load", params={"dir": str(run_dir)}).json()
    assert found["workflow_run"] is True


def test_a_tab_loads_as_a_study(client, monkeypatch, workflow_file, tmp_path):
    calls = _fake_ca(monkeypatch)
    client.post("/api/workflow/load",
                json={"path": str(workflow_file), "config_outputs_dir": str(tmp_path)})
    r = client.post("/api/workflow/view", json={"view": "fit_a"})
    assert r.status_code == 200, r.text
    body = r.json()
    # the same response a dropped archive gives, named after the step
    assert body["model_id"] and body["model_filename"] == "fit_a.cellml"
    assert body["obs_data"] and not body["obs_data"].get("error")
    assert body["params_for_id"] and not body["params_for_id"].get("error")
    view = body["workflow_view"]
    assert view["view"] == "fit_a" and view["fixed"][0]["from_step"] == "fit_a"
    assert ("model", "fit_a", str(tmp_path / "study" / "output")) in calls


def test_clicking_back_to_a_tab_reuses_its_study_until_a_result_changes(
        client, monkeypatch, workflow_file, tmp_path):
    """Generating a step's model takes CA seconds (a Myokit compile to validate it), and a
    new study recompiles the live simulation: a tab opened again with nothing changed is
    the study it was. A step result written since makes it a new one."""
    calls = _fake_ca(monkeypatch)
    client.post("/api/workflow/load",
                json={"path": str(workflow_file), "config_outputs_dir": str(tmp_path)})
    run_dir = tmp_path / "study" / "output"
    run_dir.mkdir(parents=True, exist_ok=True)
    made = lambda: sum(1 for c in calls if c[:2] == ("model", "fit_a"))  # noqa: E731
    first = client.post("/api/workflow/view", json={"view": "fit_a"}).json()
    again = client.post("/api/workflow/view", json={"view": "fit_a"}).json()
    assert made() == 1 and again["model_id"] == first["model_id"]
    (run_dir / "fit_a").mkdir(exist_ok=True)
    (run_dir / "fit_a" / "step_result.json").write_text('{"status": "done"}')
    rerun = client.post("/api/workflow/view", json={"view": "fit_a"}).json()
    assert made() == 2 and rerun["model_id"] != first["model_id"]
    # the workflow file edited: also a new one
    workflow_file.write_text(workflow_file.read_text() + "\n")
    client.post("/api/workflow/view", json={"view": "fit_a"})
    assert made() == 3


@pytest.mark.parametrize("takes_validate", [True, False])
def test_a_tab_skips_cas_validation_run_where_ca_can(monkeypatch, tmp_path, takes_validate):
    """CA #693: workflow_model(validate=False) skips the trial compile a tab does not need
    (the live simulation compiles the model next); a CA without the keyword gets none."""
    import workflow_manager as wm  # noqa: PLC0415

    seen = {}
    if takes_validate:
        def workflow_model(path, view, output_dir, work_dir, module_library_dirs=None,
                           validate=True):
            seen.update(validate=validate)
            return {}
    else:
        def workflow_model(path, view, output_dir, work_dir, module_library_dirs=None):
            seen.update(validate="not asked")
            return {}
    monkeypatch.setattr(wm, "ca_workflow", lambda name: workflow_model)
    manager = wm.WorkflowManager()
    manager.path, manager.output_dir = str(tmp_path / "w.json"), str(tmp_path / "run")
    manager.view("fit_a", str(tmp_path / "work"))
    assert seen["validate"] == (False if takes_validate else "not asked")


def test_a_workflow_opened_builds_its_tabs_in_the_background(
        client, monkeypatch, workflow_file, tmp_path):
    """Once a workflow is open, every box's study is built in the background, so a click
    finds it ready; a step with no model of its own is not built."""
    import main  # noqa: PLC0415

    calls = _fake_ca(monkeypatch)
    (tmp_path / "study" / "output").mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("CUFLYNX_WARM_VIEWS", "1")
    client.post("/api/workflow/load",
                json={"path": str(workflow_file), "config_outputs_dir": str(tmp_path)})
    main._warm_thread.join(timeout=60)
    built = sorted({c[1] for c in calls if c[0] == "model"})
    assert "fit_a" in built and "target" in built
    # a click on a built box generates nothing more
    before = len([c for c in calls if c[0] == "model"])
    client.post("/api/workflow/view", json={"view": "fit_a"})
    assert len([c for c in calls if c[0] == "model"]) == before


def test_a_workflow_never_run_keeps_its_built_tabs(client, monkeypatch, workflow_file, tmp_path):
    """No run directory yet: a box is still built once, not on every click (nor thrown
    away by the background build)."""
    calls = _fake_ca(monkeypatch)
    client.post("/api/workflow/load",
                json={"path": str(workflow_file), "config_outputs_dir": str(tmp_path)})
    assert not (tmp_path / "study" / "output").exists()
    for _ in range(2):
        assert client.post("/api/workflow/view", json={"view": "fit_a"}).status_code == 200
    assert _models_built(calls) == ["fit_a"]


def _models_built(calls):
    return [c[1] for c in calls if c[0] == "model"]


@pytest.fixture
def slow_warm_up(client, monkeypatch, workflow_file, tmp_path):
    """A workflow whose boxes take longer to build than the warm-up may spend unasked."""
    import main  # noqa: PLC0415

    calls = _fake_ca(monkeypatch)
    (tmp_path / "study" / "output").mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("CUFLYNX_WARM_VIEWS", "1")
    monkeypatch.setattr(main, "WARM_BUDGET_S", 0.0)
    monkeypatch.setattr(main, "_warm", {})
    r = client.post("/api/workflow/load",
                    json={"path": str(workflow_file), "config_outputs_dir": str(tmp_path)})
    assert r.json()["warm_up"]["state"] == "building"
    main._warm_thread.join(timeout=60)
    return calls


def test_a_slow_workflow_builds_one_box_and_asks_about_the_rest(client, slow_warm_up):
    import main  # noqa: PLC0415

    assert _models_built(slow_warm_up) == ["fit_a"]
    status = client.get("/api/workflow/warm-up").json()["warm_up"]
    assert status["state"] == "paused"
    assert status["left"] == ["rest", "target"]
    assert status["predicted_s"] == round(2 * status["seconds_per_box"], 1)
    # describing the workflow again does not start building again
    assert client.get("/api/workflow").json()["warm_up"]["state"] == "paused"
    if main._warm_thread.is_alive():
        main._warm_thread.join(timeout=60)
    assert _models_built(slow_warm_up) == ["fit_a"]


def test_build_all_builds_every_box_however_long(client, slow_warm_up):
    import main  # noqa: PLC0415

    r = client.post("/api/workflow/warm-up", json={"everything": True})
    assert r.status_code == 200, r.text
    main._warm_thread.join(timeout=60)
    assert _models_built(slow_warm_up) == ["fit_a", "rest", "target"]
    status = client.get("/api/workflow/warm-up").json()["warm_up"]
    assert status["state"] == "done" and status["left"] == []


def test_build_none_leaves_each_box_to_its_click(client, slow_warm_up):
    r = client.post("/api/workflow/warm-up", json={"everything": False})
    assert r.json()["warm_up"]["state"] == "declined"
    client.post("/api/workflow/view", json={"view": "rest"})
    status = client.get("/api/workflow/warm-up").json()["warm_up"]
    assert status["left"] == ["target"]
    assert _models_built(slow_warm_up) == ["fit_a", "rest"]


def test_a_tab_with_unset_parameters_names_the_step_and_them(
        client, monkeypatch, workflow_file, tmp_path):
    _fake_ca(monkeypatch, model_error=UnsetParametersError("sel", ["C/x", "C/y"]))
    client.post("/api/workflow/load",
                json={"path": str(workflow_file), "config_outputs_dir": str(tmp_path)})
    r = client.post("/api/workflow/view", json={"view": "sel"})
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    # CA's message verbatim, and what the protocol editor opens on
    assert detail["message"].startswith('step "sel": 2 parameter(s) have no value')
    assert detail["unset_parameters"] == {"step_id": "sel", "names": ["C/x", "C/y"]}


def test_any_other_refusal_stays_a_plain_message(client, monkeypatch, workflow_file, tmp_path):
    _fake_ca(monkeypatch, model_error=ValueError("no such step"))
    client.post("/api/workflow/load",
                json={"path": str(workflow_file), "config_outputs_dir": str(tmp_path)})
    r = client.post("/api/workflow/view", json={"view": "sel"})
    assert r.status_code == 422 and r.json()["detail"] == "no such step"


def _ca_parser_exits():
    """CA's ModelParsers on a units mismatch: print the reason, then exit()."""
    print("")
    print("ERROR: units of m3 in the parameters file does not \n"
          "match with units of dimensionless in module_config.json file \n"
          "for param Delta_q, exiting \n")
    exit()


def test_ca_exiting_while_it_builds_a_tab_is_that_tab_s_error(
        client, monkeypatch, workflow_file, tmp_path):
    """CA's parsers exit() on a bad model: the tab says why, and the app keeps running."""
    _fake_ca(monkeypatch, model_error=_ca_parser_exits)
    client.post("/api/workflow/load",
                json={"path": str(workflow_file), "config_outputs_dir": str(tmp_path)})
    r = client.post("/api/workflow/view", json={"view": "fit_a"})
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == (
        "ERROR: units of m3 in the parameters file does not match with units of "
        "dimensionless in module_config.json file for param Delta_q, exiting")
    assert client.get("/api/health").status_code == 200


def test_ca_exiting_without_a_word_is_still_named():
    import workflow_manager as wm  # noqa: PLC0415

    assert "without saying why" in wm.exit_reason("Running...\n")


# ---------------------------------------------------------------------------
# a step's inputs
# ---------------------------------------------------------------------------
STEP_WORKFLOW = {
    "workflow_name": "sel",
    "target": {"module_array": "whole_module_array.json", "parameters": "whole_parameters.json"},
    "steps": [
        {"id": "left", "model": {"select": ["C"]}, "obs_data": "inputs/left_obs_data.json",
         "params_for_id": "left_params_for_id.json"},
        {"id": "right", "model": {"select": ["D", "E"]}},
        {"id": "rank", "kind": "reduction", "sensitivity_from": "left"},
        {"id": "kept", "model": {"select": ["D"]}, "params_for_id_from": "rank"},
    ],
}


@pytest.fixture
def step_workflow(client, monkeypatch, tmp_path):
    _fake_ca(monkeypatch)
    directory = tmp_path / "wf"
    (directory / "inputs").mkdir(parents=True)
    path = directory / "calibration_workflow.json"
    path.write_text(json.dumps({**STEP_WORKFLOW, "workflow_name": "demo"}))
    (directory / "inputs" / "left_obs_data.json").write_text('{"protocol_info": {}}')
    r = client.post("/api/workflow/load",
                    json={"path": str(path), "config_outputs_dir": str(tmp_path / "out")})
    assert r.status_code == 200, r.text
    return path


def test_a_steps_input_path_uses_this_os_separators(monkeypatch, tmp_path):
    """A workflow file names its inputs with ``/``; the path handed back is normalised
    (Windows' normpath stands in here, turning ``/`` into ``\\``)."""
    import workflow_manager

    manager = workflow_manager.WorkflowManager()
    manager.path = str(tmp_path / "wf" / "calibration_workflow.json")
    monkeypatch.setattr(os.path, "normpath", lambda p: p.replace("/", "\\"))
    assert "/" not in manager._resolve("inputs/left_obs_data.json")


def test_a_step_s_own_obs_data_is_read_and_overwritten(client, step_workflow):
    r = client.get("/api/workflow/step_input", params={"step_id": "left", "role": "obs_data"})
    assert r.status_code == 200, r.text
    own = step_workflow.parent / "inputs" / "left_obs_data.json"
    assert r.json() == {"path": str(own), "content": '{"protocol_info": {}}'}
    edited = json.dumps({"protocol_info": {"params_to_change": {"C/x": [[1.0]]}}})
    r = client.post("/api/workflow/step_input",
                    json={"step_id": "left", "role": "obs_data", "content": edited})
    assert r.status_code == 200, r.text
    assert r.json()["path"] == str(own) and own.read_text() == edited
    # re-planned: the workflow is described again
    assert r.json()["workflow"]["loaded"] is True
    # the workflow file is untouched: it already named the file
    assert json.loads(step_workflow.read_text())["steps"][0]["obs_data"] == "inputs/left_obs_data.json"


def test_a_step_s_variables_are_its_own_model_s_whichever_tab_is_open(
        client, step_workflow, monkeypatch):
    """The editor of a step's obs_data offers that step's variables: a selection of one
    instance in the target's names, a step on the target the target's."""
    asked = []
    named = {"A": "placed"}
    monkeypatch.setattr(main.step_variables, "named_at",
                        lambda variables, place: {**variables, "at": named[place]})
    build = main._workflow_view
    monkeypatch.setattr(main, "_workflow_view",
                        lambda req, **kw: asked.append((req.view, req.inputs_from)) or build(req, **kw))
    raw = json.loads(step_workflow.read_text())
    raw["steps"] += [{"id": "module", "model": {"module_type": "m", "version": "v"}},
                     {"id": "sweep", "kind": "sensitivity", "on_target": True}]
    step_workflow.write_text(json.dumps(raw))

    def variables(step_id):
        r = client.get("/api/workflow/step_variables", params={"step_id": step_id})
        assert r.status_code == 200, r.text
        return r.json()

    left = variables("left")
    assert left["at"] == "placed" and "Lotka_Volterra_module/alpha" in left["all_names"]
    # a library module's own obs_data names its model's variables as they are
    assert "at" not in variables("module") and "at" not in variables("sweep")
    assert asked == [("left", ""), ("module", ""), ("target", "sweep")]
    r = client.get("/api/workflow/step_variables", params={"step_id": "nope"})
    assert r.status_code == 422 and 'no step "nope"' in r.json()["detail"]


def test_a_step_edit_of_a_workflow_stored_in_the_working_dir_is_a_new_version(
        client, monkeypatch, tmp_path):
    """An uploaded workflow is a version in inputs/workflows/<wf>/<stamp>/; editing a step's
    obs_data stores the edited folder as a new version and leaves the first as it was."""
    _fake_ca(monkeypatch)
    work = tmp_path / "W"
    r = client.post("/api/workflow/upload", params={"config_outputs_dir": str(work)},
                    files={"file": ("demo.json", json.dumps({**STEP_WORKFLOW,
                                                             "workflow_name": "demo"}),
                                    "application/json")})
    assert r.status_code == 200, r.text
    first = Path(r.json()["path"])
    assert first.parent.parent == work / "inputs" / "workflows" / "demo"
    before = sorted(p.relative_to(first.parent) for p in first.parent.rglob("*"))

    edited = json.dumps({"protocol_info": {"params_to_change": {"C/x": [[1.0]]}}})
    r = client.post("/api/workflow/step_input",
                    json={"step_id": "left", "role": "obs_data", "content": edited})
    assert r.status_code == 200, r.text
    written = Path(r.json()["path"])
    assert written.read_text() == edited
    second = Path(r.json()["workflow"]["path"])
    assert second.parent != first.parent and second.parent.parent == first.parent.parent
    assert written == second.parent / "inputs" / "left_obs_data.json"
    assert sorted(p.relative_to(first.parent) for p in first.parent.rglob("*")) == before
    assert not (first.parent / "inputs" / "left_obs_data.json").exists()


def test_a_step_without_an_input_is_given_one_beside_the_workflow(client, step_workflow):
    r = client.get("/api/workflow/step_input", params={"step_id": "right", "role": "obs_data"})
    assert r.json() == {"path": None, "content": None}
    (step_workflow.parent / "right_params_for_id.json").write_text("someone else's\n")
    r = client.post("/api/workflow/step_input",
                    json={"step_id": "right", "role": "params_for_id", "content": PARAMS_DOC})
    assert r.status_code == 200, r.text
    # a file already there is never taken over
    assert Path(r.json()["path"]).name == "right_params_for_id_2.json"
    assert (step_workflow.parent / "right_params_for_id.json").read_text() == "someone else's\n"
    assert Path(r.json()["path"]).read_text() == PARAMS_DOC
    steps = json.loads(step_workflow.read_text())["steps"]
    assert steps[1]["params_for_id"] == "right_params_for_id_2.json"
    assert steps[0] == STEP_WORKFLOW["steps"][0]


PARAMS_DOC = json.dumps({"version": 1, "params": [{"targets": ["D/x"], "min": 1, "max": 2}]})


def _shared_workflow(client, monkeypatch, tmp_path, left_params, right_params):
    _fake_ca(monkeypatch)
    directory = tmp_path / "wf"
    directory.mkdir(parents=True, exist_ok=True)
    steps = [{**STEP_WORKFLOW["steps"][0], "params_for_id": left_params},
             {**STEP_WORKFLOW["steps"][1], "params_for_id": right_params},
             *STEP_WORKFLOW["steps"][2:]]
    path = directory / "calibration_workflow.json"
    path.write_text(json.dumps({**STEP_WORKFLOW, "workflow_name": "demo", "steps": steps}))
    r = client.post("/api/workflow/load",
                    json={"path": str(path), "config_outputs_dir": str(tmp_path / "out")})
    assert r.status_code == 200, r.text
    return path


def test_a_file_two_steps_share_is_not_overwritten_for_one(client, monkeypatch, tmp_path):
    """Steps set up from the same params_for_id name one file: an edit given to one step is a
    file of its own, and the other keeps the shared file as it was."""
    shared = tmp_path / "wf" / "inputs" / "shared_params_for_id.json"
    shared.parent.mkdir(parents=True)
    shared.write_text("the shared one\n")
    path = _shared_workflow(client, monkeypatch, tmp_path, "inputs/shared_params_for_id.json",
                            "inputs/shared_params_for_id.json")
    r = client.post("/api/workflow/step_input",
                    json={"step_id": "left", "role": "params_for_id", "content": PARAMS_DOC})
    assert r.status_code == 200, r.text
    assert Path(r.json()["path"]) == path.parent / "left_params_for_id.json"
    assert Path(r.json()["path"]).read_text() == PARAMS_DOC
    assert shared.read_text() == "the shared one\n"
    steps = {s["id"]: s for s in json.loads(path.read_text())["steps"]}
    assert steps["left"]["params_for_id"] == "left_params_for_id.json"
    assert steps["right"]["params_for_id"] == "inputs/shared_params_for_id.json"
    # the step's own file now: edited again, it is overwritten in place
    r = client.post("/api/workflow/step_input",
                    json={"step_id": "left", "role": "params_for_id", "content": PARAMS_DOC})
    assert Path(r.json()["path"]) == path.parent / "left_params_for_id.json"


def test_a_stored_input_outside_the_workflow_is_not_overwritten(client, monkeypatch, tmp_path):
    """A study workflow's steps name the study's stored inputs (../../inputs/<kind>/<stamp>/):
    a step's edit is a file of its own beside the workflow, the stored version unchanged."""
    stored = tmp_path / "inputs" / "params_for_id" / "stamp" / "p.json"
    stored.parent.mkdir(parents=True)
    stored.write_text("stored\n")
    path = _shared_workflow(client, monkeypatch, tmp_path,
                            "../inputs/params_for_id/stamp/p.json", None)
    r = client.post("/api/workflow/step_input",
                    json={"step_id": "left", "role": "params_for_id", "content": PARAMS_DOC})
    assert r.status_code == 200, r.text
    assert Path(r.json()["path"]) == path.parent / "left_params_for_id.json"
    assert stored.read_text() == "stored\n"
PARAMS_CSV = "vessel_name,param_name,min,max\nheart__lv D,x,1,2.5e-3\n"


def test_a_params_for_id_csv_is_written_as_the_json_ca_reads(client, step_workflow):
    """CA refuses a params_for_id CSV, so a picked CSV is written as
    ``cuflynx-upgrade params-for-id`` converts it."""
    r = client.post("/api/workflow/step_input",
                    json={"step_id": "right", "role": "params_for_id", "content": PARAMS_CSV})
    assert r.status_code == 200, r.text
    path = Path(r.json()["path"])
    assert path.name == "right_params_for_id.json"
    assert json.loads(path.read_text()) == {"version": 1, "params": [
        {"targets": ["heart/lv/x", "D/x"], "min": 1, "max": 2.5e-3}]}
    assert json.loads(step_workflow.read_text())["steps"][1]["params_for_id"] == (
        "right_params_for_id.json")


def test_a_step_naming_a_params_for_id_csv_is_pointed_at_its_json(client, step_workflow):
    raw = json.loads(step_workflow.read_text())
    raw["steps"][0]["params_for_id"] = "inputs/left_params_for_id.csv"
    step_workflow.write_text(json.dumps(raw))
    old = step_workflow.parent / "inputs" / "left_params_for_id.csv"
    old.write_text(PARAMS_CSV)
    r = client.post("/api/workflow/step_input",
                    json={"step_id": "left", "role": "params_for_id", "content": PARAMS_CSV})
    assert r.status_code == 200, r.text
    assert Path(r.json()["path"]) == step_workflow.parent / "inputs" / "left_params_for_id.json"
    assert json.loads(step_workflow.read_text())["steps"][0]["params_for_id"] == (
        "inputs/left_params_for_id.json")
    assert old.read_text() == PARAMS_CSV   # the user's CSV is left as it was


@pytest.mark.parametrize("step_id, role, content, words", [
    ("rank", "obs_data", "{}", "is a reduction"),
    ("kept", "params_for_id", "a\n", 'fits what step "rank" kept'),
    ("right", "params_for_id", "a,b\n", "neither JSON nor a params_for_id CSV"),
    ("right", "params_for_id", "{not json", "neither JSON nor a params_for_id CSV"),
    ("nope", "obs_data", "{}", 'no step "nope"'),
    ("left", "parameters", "{}", "obs_data or params_for_id"),
    ("left", "obs_data", "{not json", "not JSON"),
])
def test_inputs_a_step_cannot_take_are_refused(client, step_workflow, step_id, role, content,
                                               words):
    before = step_workflow.read_text()
    r = client.post("/api/workflow/step_input",
                    json={"step_id": step_id, "role": role, "content": content})
    assert r.status_code == 422 and words in r.json()["detail"], r.text
    assert step_workflow.read_text() == before


def _send_from_a_step_tab(client, step_workflow):
    view = client.post("/api/workflow/view", json={"view": "left"})
    assert view.status_code == 200, view.text
    r = client.post("/api/phlynx/send",
                    json={"model_id": view.json()["model_id"], "source": "as_imported"})
    assert r.status_code == 200, r.text
    return r.json()


def test_a_completed_workflow_sends_its_target_back_with_the_merged_values(
        client, step_workflow):
    (step_workflow.parent / "whole_module_array.json").write_text('[{"name": "C"}]')
    body = _send_from_a_step_tab(client, step_workflow)
    assert body["workflow_values"] == {"sent": ["whole_module_array.json",
                                                "whole_parameters.csv",
                                                "whole_parameters.json"]}
    members = _members(body)
    assert members["whole_module_array.json"] == b'[{"name": "C"}]'
    # CA's nested JSON as the CSV PhLynx reads: <instance>/<variable>, a global by its name
    assert members["whole_parameters.csv"].decode() == (
        "variable_name,units,value,data_reference\n"
        "R,J_per_mol_K,8.314,given\n"
        "C/x,m,2.5,calibrated\n"
        "heart/lv/E,Pa,3e8,d\n")
    # the study manifest names them as the files the flat model was generated from, which
    # PhLynx opens the study at, with the packed workflow's module libraries (Q-0263)
    manifest = json.loads(next(v for k, v in members.items() if k.endswith("_cuflynx_study.json")))
    packed = json.loads(members["workflow/calibration_workflow.json"])
    assert manifest["system"] == {
        "module_array": "whole_module_array.json", "parameters": "whole_parameters.json",
        **({"module_library_dirs": [f"workflow/{d}" for d in packed["module_library_dirs"]]}
           if packed.get("module_library_dirs") else {})}
    # CA generates the system under its array's prefix (it reads <file_prefix>_module_array.*)
    assert manifest["file_prefix"] == "whole"
    assert json.loads(members["whole_parameters.json"])["C"]["x"]["value"] == 2.5


def test_a_sent_system_never_carries_use_builtin_modules():
    """libcuflynx 0.9.0 drops built-in modules and the key (Q-0397): a workflow written for an
    older CA sends only its module sources, so CA reads the study without refusing it."""
    from workflow_manager import sent_system

    packed = json.dumps({"module_library_dirs": "lib", "external_modules_dir": "ext",
                         "use_builtin_modules": False}).encode()
    assert sent_system(packed, "a_module_array.json", "a_parameters.json", "workflow/") == {
        "module_array": "a_module_array.json", "parameters": "a_parameters.json",
        "module_library_dirs": ["workflow/lib"], "external_modules_dir": "workflow/ext"}


def test_the_chosen_values_are_set_over_the_merged_ones(client, step_workflow):
    (step_workflow.parent / "whole_module_array.json").write_text('[{"name": "C"}]')
    view = client.post("/api/workflow/view", json={"view": "left"})
    assert view.status_code == 200, view.text
    r = client.post("/api/phlynx/send", json={
        "model_id": view.json()["model_id"], "source": "current",
        "values": {"parameters/x_C": 4.0, "parameters_global/R": 8.314, "main/k": 1.0}})
    assert r.status_code == 200, r.text
    assert r.json()["workflow_values"]["unmatched"] == ["main/k"]
    doc = json.loads(_members(r.json())["whole_parameters.json"])
    assert doc["C"]["x"] == {"value": 4.0, "units": "m", "data_reference": "calibrated",
                             "origin": "set_by_hand", "reason": "chosen in CUFLynx when sent"}
    # unchanged, so not marked
    assert doc["global"]["R"] == {"value": 8.314, "units": "J_per_mol_K", "data_reference": "given"}


def test_an_incomplete_workflow_says_why_it_sent_no_values(client, monkeypatch, step_workflow):
    _fake_ca(monkeypatch, incomplete="steps ['right'] have no current result")
    body = _send_from_a_step_tab(client, step_workflow)
    assert body["workflow_values"] == {"sent": [],
                                       "reason": "steps ['right'] have no current result"}
    members = _members(body)
    assert "whole_parameters.csv" not in members
    manifest = json.loads(next(v for k, v in members.items() if k.endswith("_cuflynx_study.json")))
    assert "system" not in manifest


def _members(send_body):
    import base64
    with zipfile.ZipFile(io.BytesIO(base64.b64decode(send_body["base64"]))) as zf:
        return {n: zf.read(n) for n in zf.namelist()}


# ---------------------------------------------------------------------------
# archives
# ---------------------------------------------------------------------------
def test_an_archive_with_selection_steps_names_them(client):
    data = _archive({
        "model.cellml": LV_MODEL_PATH.read_bytes(),
        "calibration_workflow.json": json.dumps(STEP_WORKFLOW),
    })
    r = client.post("/api/omex/upload", files={"file": ("s.omex", data, "application/zip")})
    assert r.status_code == 200, r.text
    assert r.json()["calibration_workflow"]["select_steps"] == ["left", "right", "kept"]
    data = _archive({"model.cellml": LV_MODEL_PATH.read_bytes(),
                     "calibration_workflow.json": json.dumps(WORKFLOW)})
    r = client.post("/api/omex/upload", files={"file": ("s.omex", data, "application/zip")})
    assert r.json()["calibration_workflow"]["select_steps"] == []

def _archive(members):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, blob in members.items():
            zf.writestr(name, blob)
    return buf.getvalue()


def test_an_archive_s_workflow_is_offered_and_never_taken_for_obs_data(client):
    data = _archive({
        "model.cellml": LV_MODEL_PATH.read_bytes(),
        "calibration_workflow.json": json.dumps(WORKFLOW),
    })
    parts = omex_import.unpack(data)
    assert parts["calibration_workflow"][0] == "calibration_workflow.json"
    assert parts["obs"] is None
    r = client.post("/api/omex/upload", files={"file": ("s.omex", data, "application/zip")})
    assert r.status_code == 200, r.text
    offered = r.json()["calibration_workflow"]
    assert offered["filename"] == "calibration_workflow.json"
    assert json.loads(Path(offered["path"]).read_text()) == WORKFLOW
    # and with a real obs_data beside it, that one is the obs_data
    data = _archive({
        "model.cellml": LV_MODEL_PATH.read_bytes(),
        "soma_calibration_workflow.json": json.dumps(WORKFLOW),
        "rest_obs_data.json": LV_OBS_DATA_PATH.read_bytes(),
    })
    parts = omex_import.unpack(data)
    assert parts["obs"][0] == "rest_obs_data.json"
    assert parts["calibration_workflow"][0] == "soma_calibration_workflow.json"


# ---------------------------------------------------------------------------
# running (fake runner)
# ---------------------------------------------------------------------------
FAKE_RUNNER = r"""
import json, sys
from pathlib import Path
cfg = json.loads(Path(sys.argv[1]).read_text())
E = "__WORKFLOW_EVENT__"
def ev(**k): print(E + json.dumps(k), flush=True)
ev(event="workflow_started", order=["fit_a", "rest"], running=["fit_a", "rest"])
ev(event="step_started", step="fit_a", index=0, total=2)
print("calibrating fit_a ...", flush=True)
ev(event="step_finished", step="fit_a", index=0, total=2, best_cost=0.1, duration_s=1.0)
ev(event="step_started", step="rest", index=1, total=2)
if cfg.get("only") == "rest":
    ev(event="step_failed", step="rest", index=1, total=2, error="the data said no")
    print("__WORKFLOW_FAILED__ step rest: the data said no", flush=True)
    sys.exit(1)
ev(event="step_finished", step="rest", index=1, total=2, best_cost=0.2, duration_s=1.0)
ev(event="workflow_finished", complete=True)
import os
Path(cfg["output_dir"], "seen_config.json").write_text(json.dumps({**cfg, "cwd": os.getcwd()}))
print("__WORKFLOW_DONE__", flush=True)
"""

SLOW_RUNNER = r"""
import json, time
print("__WORKFLOW_EVENT__" + json.dumps({"event": "step_started", "step": "fit_a"}), flush=True)
time.sleep(30)
"""


def _install_runner(tmp_path, src):
    path = tmp_path / "fake_workflow_runner.py"
    path.write_text(src)
    workflow_mod.workflow.runner_path = str(path)


def _wait(client, job_id, timeout=15):
    deadline = time.time() + timeout
    while time.time() < deadline:
        s = client.get(f"/api/workflow/{job_id}/status").json()
        if s["state"] != "running":
            return s
        time.sleep(0.05)
    raise AssertionError("the workflow did not finish")


@pytest.fixture
def opened(client, monkeypatch, workflow_file, tmp_path, library):
    _fake_ca(monkeypatch)
    body = client.post("/api/workflow/load",
                       json={"path": str(workflow_file),
                             "config_outputs_dir": str(tmp_path / "outputs")}).json()
    return body


def test_a_run_reports_each_step(client, opened, tmp_path, library):
    _install_runner(tmp_path, FAKE_RUNNER)
    r = client.post("/api/workflow/run", json={"from_step": "fit_a"})
    assert r.status_code == 200, r.text
    status = _wait(client, r.json()["job_id"])
    assert status["state"] == "done", status
    assert status["step_states"] == {"fit_a": "done", "rest": "done"}
    assert [e["event"] for e in status["events"]][-1] == "workflow_finished"
    seen = json.loads(Path(opened["output_dir"], "seen_config.json").read_text())
    assert seen["workflow"] == opened["path"] and seen["from_step"] == "fit_a"
    assert seen["module_library_dirs"] == [str(library)]
    # never the server's current directory, which a live Myokit compile moves into a
    # temporary build directory and then deletes
    assert seen["cwd"] == opened["output_dir"]
    # the runner's config went to a temp dir, not the run directory
    assert sorted(os.listdir(opened["output_dir"])) == ["seen_config.json"]


def test_a_failed_step_is_reported(client, opened, tmp_path):
    _install_runner(tmp_path, FAKE_RUNNER)
    job = client.post("/api/workflow/run", json={"only": "rest"}).json()["job_id"]
    status = _wait(client, job)
    assert status["state"] == "error"
    assert status["step_states"]["rest"] == "failed"
    assert "the data said no" in status["error"]


UNSET_RUNNER = r"""
import json
E = "__WORKFLOW_EVENT__"
print(E + json.dumps({"event": "step_started", "step": "fit_a"}), flush=True)
print(E + json.dumps({"event": "step_failed", "step": "fit_a", "error": "no value"}), flush=True)
print(E + json.dumps({"event": "unset_parameters", "step": "fit_a", "names": ["C/x"]}), flush=True)
print("__WORKFLOW_FAILED__ step fit_a: no value", flush=True)
raise SystemExit(1)
"""


def test_a_run_stopped_by_unset_parameters_names_them(client, opened, tmp_path):
    _install_runner(tmp_path, UNSET_RUNNER)
    status = _wait(client, client.post("/api/workflow/run", json={}).json()["job_id"])
    assert status["state"] == "error" and status["step_states"]["fit_a"] == "failed"
    assert status["unset_parameters"] == {"step_id": "fit_a", "names": ["C/x"]}
    assert client.get("/api/workflow").json()["job"]["unset_parameters"] == {
        "step_id": "fit_a", "names": ["C/x"]}


def test_the_runner_reports_ca_s_unset_parameters(monkeypatch, tmp_path, capsys):
    import workflow_runner

    def refuse(config):
        raise UnsetParametersError("left", ["C/x"])

    monkeypatch.setattr(workflow_runner, "run", refuse)
    config = tmp_path / "config.json"
    config.write_text("{}")
    assert workflow_runner.main(["runner", str(config)]) == 1
    lines = capsys.readouterr().out.splitlines()
    event = next(json.loads(ln[len(workflow_runner.EVENT_MARKER):]) for ln in lines
                 if ln.startswith(workflow_runner.EVENT_MARKER))
    assert event == {"event": "unset_parameters", "step": "left", "names": ["C/x"]}
    assert any(ln.startswith(workflow_runner.FAIL_MARKER) for ln in lines)
    # any other error is only the failure line
    assert workflow_runner.unset_parameters(ValueError("x")) is None


def _truncated_input(tmp_path):
    """A workflow whose step "fit" names a truncated obs_data, a shared fit step "both" whose
    part "b" names a truncated params_for_id, and CA's parse error for the first."""
    folder = tmp_path / "wf"
    (folder / "inputs").mkdir(parents=True)
    (folder / "inputs" / "obs.json").write_text("{\n")
    (folder / "inputs" / "params.json").write_text('\ufeff{"params": [', encoding="utf-8")
    (folder / "inputs" / "good.json").write_text("{}")
    path = folder / "calibration_workflow.json"
    path.write_text(json.dumps({"steps": [
        {"id": "first", "obs_data": "inputs/good.json"},
        {"id": "fit", "obs_data": "inputs/obs.json"},
        {"id": "both", "parts": [{"id": "b", "params_for_id": "inputs/params.json"}]}]}))
    try:
        json.loads("{\n")
    except json.JSONDecodeError as exc:
        return str(path), exc


def test_a_json_error_names_the_step_input_it_is_in(tmp_path):
    """CA reads a step's obs_data or params_for_id with a bare json.load: the error names the
    file (as the workflow names it) and the step; any other error is passed on (#783)."""
    import workflow_runner

    path, exc = _truncated_input(tmp_path)
    reason = workflow_runner.error_reason(exc, path)
    assert reason == (f'step "fit": its obs_data inputs/obs.json is not valid JSON: {exc}')
    try:
        json.loads('{"params": [')
    except json.JSONDecodeError as in_part:
        assert workflow_runner.error_reason(in_part, path).startswith(
            'step "both/b": its params_for_id inputs/params.json is not valid JSON: ')
    try:
        json.loads("[1,")
    except json.JSONDecodeError as elsewhere:  # no step input has this text
        assert workflow_runner.error_reason(elsewhere, path) == str(elsewhere)
    assert workflow_runner.error_reason(exc, None) == str(exc)
    assert workflow_runner.error_reason(ValueError("x"), path) == "x"


def test_a_ca_call_and_a_run_name_the_step_input_that_is_not_json(
        monkeypatch, tmp_path, capsys):
    import workflow_manager
    import workflow_runner

    path, exc = _truncated_input(tmp_path)

    def read(*args, **kwargs):
        raise exc

    monkeypatch.setattr(workflow_manager, "ca_workflow", lambda name: read)
    with pytest.raises(workflow_manager.WorkflowError, match=r"its obs_data inputs/obs.json"):
        workflow_manager._ca_call("workflow_model", path, "fit")
    monkeypatch.setattr(workflow_runner, "run", read)
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"workflow": path}))
    assert workflow_runner.main(["runner", str(config)]) == 1
    assert (f'{workflow_runner.FAIL_MARKER} step "fit": its obs_data inputs/obs.json is not '
            f'valid JSON: {exc}') in capsys.readouterr().out.splitlines()


def test_a_run_s_failed_step_names_the_step_input_that_is_not_json(
        monkeypatch, tmp_path, capsys):
    """CA's step_failed event, emitted while it handles the step's error, names the file too:
    the run's error is taken from it."""
    import workflow_runner

    path, exc = _truncated_input(tmp_path)

    def run_workflow(workflow, progress, **kwargs):
        for error in (exc, ValueError("other")):
            try:
                raise error
            except Exception as handled:
                progress({"event": "step_failed", "step": "fit", "error": str(handled)})
        progress({"event": "step_failed", "step": "fit", "error": "outside"})

    monkeypatch.setattr(workflow_runner, "ensure_ca_path", lambda: None)
    monkeypatch.setattr(workflow_runner, "ca_from", lambda *a: run_workflow)
    workflow_runner.run({"workflow": path, "output_dir": str(tmp_path), "only": "fit"})
    errors = [json.loads(ln[len(workflow_runner.EVENT_MARKER):])["error"]
              for ln in capsys.readouterr().out.splitlines()]
    assert errors == [f"its obs_data inputs/obs.json is not valid JSON: {exc}",
                      "other", "outside"]


def _two_steps(tmp_path, cal_1: str, cal_2: str, cal_1_text: str, cal_2_text: str) -> str:
    """A workflow of steps cal-1 and cal-2 naming obs_data ``cal_1`` and ``cal_2``."""
    folder = tmp_path / "two"
    folder.mkdir()
    for name, text in ((cal_1, cal_1_text), (cal_2, cal_2_text)):
        (folder / name).write_text(text)
    path = folder / "calibration_workflow.json"
    path.write_text(json.dumps({"steps": [{"id": "cal-1", "obs_data": cal_1},
                                          {"id": "cal-2", "obs_data": cal_2}]}))
    return str(path)


@pytest.mark.parametrize("files", [
    ("obs.json", "obs.json", "{\n", "{\n"),  # one broken file both steps name
    ("obs_a.json", "obs_b.json", "", ""),    # each step its own empty file
], ids=["shared", "both-empty"])
def test_opening_or_running_a_step_names_its_own_file_not_another_step_s(
        monkeypatch, tmp_path, capsys, files):
    """Two steps' broken files can have the same text: opening or running cal-2 names cal-2
    and cal-2's file, never cal-1's."""
    import workflow_manager
    import workflow_runner

    path = _two_steps(tmp_path, *files)
    try:
        json.loads(files[3])
    except json.JSONDecodeError as exc:
        broken = exc
    named = f'its obs_data {files[1]} is not valid JSON: {broken}'

    def read(*args, **kwargs):
        raise broken

    monkeypatch.setattr(workflow_manager, "ca_workflow", lambda name: read)
    with pytest.raises(workflow_manager.WorkflowError) as opened:
        workflow_manager._ca_call("workflow_model", path, "cal-2")
    assert str(opened.value) == f'step "cal-2": {named}'

    def run_workflow(workflow, progress, **kwargs):
        try:
            raise broken
        except Exception as handled:
            progress({"event": "step_failed", "step": "cal-2", "error": str(handled)})
            raise

    monkeypatch.setattr(workflow_runner, "ensure_ca_path", lambda: None)
    monkeypatch.setattr(workflow_runner, "ca_from", lambda *a: run_workflow)
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"workflow": path, "output_dir": str(tmp_path),
                                  "only": "cal-2"}))
    assert workflow_runner.main(["runner", str(config)]) == 1
    lines = capsys.readouterr().out.splitlines()
    event = next(json.loads(ln[len(workflow_runner.EVENT_MARKER):]) for ln in lines
                 if ln.startswith(workflow_runner.EVENT_MARKER))
    assert event["error"] == named
    assert f'{workflow_runner.FAIL_MARKER} step "cal-2": {named}' in lines


def test_a_one_core_run_never_starts_mpi(tmp_path, requires_ca):
    """Starting MPI can abort the process (a network card reporting speed 0), after the run
    has saved its results. The mpi4py here aborts on import, as that one does."""
    (tmp_path / "mpi4py").mkdir()
    (tmp_path / "mpi4py" / "__init__.py").write_text("")
    (tmp_path / "mpi4py" / "MPI.py").write_text("import os\nos._exit(143)\n")
    config = tmp_path / "config.json"
    config.write_text("{}")
    api = Path(main.__file__).parent
    code = ("import sys, ca_imports, workflow_runner\n"
            "ca_imports.ensure_ca_path()\n"
            "workflow_runner.run = lambda config: None\n"
            "sys.exit(workflow_runner.main(['runner', sys.argv[1]]))\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PMI", "OMPI_", "MPI"))}
    env["PYTHONPATH"] = os.pathsep.join(
        filter(None, [str(tmp_path), str(api), env.get("PYTHONPATH")]))
    done = subprocess.run([sys.executable, "-c", code, str(config)], env=env, timeout=120,
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "__WORKFLOW_DONE__" in done.stdout


@pytest.mark.parametrize("overlap", [None, "the target is given alpha by 'a' and 'b'"])
def test_the_runner_writes_the_calibrated_parameters_only_where_ca_merges_the_target(
        monkeypatch, capsys, overlap):
    """CA #685 refuses write_calibrated while two steps that do not take from each other give
    the target one parameter (its plan's target_overlap), but runs a step of it alone; so
    the run goes ahead without the write and says why."""
    import workflow_runner

    calls = []
    fakes = {"plan_workflow": lambda path, module_library_dirs: {"target_overlap": overlap},
             "run_calibration_workflow": lambda path, **kw: calls.append(kw) or {"ok": True}}
    monkeypatch.setattr(workflow_runner, "ensure_ca_path", lambda: None)
    monkeypatch.setattr(workflow_runner, "ca_from", lambda module, name: fakes[name])
    workflow_runner.run({"workflow": "w.json", "output_dir": "out", "only": "b",
                         "write_calibrated": True})
    assert calls[0].get("write_calibrated", False) is (overlap is None)
    out = capsys.readouterr().out
    assert ("not written beside the target" in out) is (overlap is not None)


def test_one_run_at_a_time_and_it_can_be_cancelled(client, opened, tmp_path):
    _install_runner(tmp_path, SLOW_RUNNER)
    job = client.post("/api/workflow/run", json={}).json()["job_id"]
    assert client.post("/api/workflow/run", json={}).status_code == 409
    assert client.post("/api/workflow/close").status_code == 409
    assert client.post(f"/api/workflow/{job}/cancel").json() == {"cancelled": True}
    assert _wait(client, job)["state"] == "cancelled"
    assert client.post("/api/workflow/run", json={"from_step": "a", "only": "b"}).status_code == 422


# A runner slow to stop, with a child of its own (as mpiexec has its ranks): it writes the
# child's pid, and takes a second to go once asked.
STUBBORN_RUNNER = r"""
import json, os, signal, subprocess, sys, time
cfg = json.load(open(sys.argv[1]))
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
open(os.path.join(cfg["output_dir"], "child.pid"), "w").write(str(child.pid))
def slow_exit(*_):
    time.sleep(1.0)
    sys.exit(0)
signal.signal(signal.SIGTERM, slow_exit)
print("__WORKFLOW_EVENT__" + json.dumps({"event": "step_started", "step": "fit_a"}), flush=True)
time.sleep(60)
"""


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # a zombie (exited, not yet reaped by its stopped parent) is gone for this purpose
    try:
        with os.popen(f"ps -o stat= -p {pid}") as ps:
            return not ps.read().strip().startswith("Z")
    except OSError:
        return True


@pytest.mark.skipif(os.name != "posix", reason="process groups are POSIX")
def test_a_cancelled_run_holds_the_workflow_until_it_has_stopped(client, opened, tmp_path):
    """Cancel asks the runner to stop; until it has, another run would run the same steps
    beside it (CA clears a step's directory as it starts it: "[Errno 2] No such file or
    directory"). The runner's whole group stops, so mpiexec's ranks go with it."""
    _install_runner(tmp_path, STUBBORN_RUNNER)
    job = client.post("/api/workflow/run", json={}).json()["job_id"]
    pid_file = Path(opened["output_dir"], "child.pid")
    deadline = time.time() + 10
    while not pid_file.exists() and time.time() < deadline:
        time.sleep(0.05)
    child = int(pid_file.read_text())
    assert client.post(f"/api/workflow/{job}/cancel").json() == {"cancelled": True}
    again = client.post("/api/workflow/run", json={})
    assert again.status_code == 409 and "still stopping" in again.json()["detail"]
    deadline = time.time() + 15
    while workflow_mod.workflow.busy and time.time() < deadline:
        time.sleep(0.1)
    assert not workflow_mod.workflow.busy
    deadline = time.time() + 5
    while _alive(child) and time.time() < deadline:
        time.sleep(0.1)
    assert not _alive(child)


@pytest.mark.skipif(os.name != "posix", reason="process groups are POSIX")
def test_a_workflow_closes_once_its_cancelled_run_has_stopped(client, opened, tmp_path):
    """Exit workflows after Cancel run: the close waits for the runner (here 1 s to go)
    rather than refusing because it has not exited yet."""
    _install_runner(tmp_path, STUBBORN_RUNNER)
    job = client.post("/api/workflow/run", json={}).json()["job_id"]
    pid_file = Path(opened["output_dir"], "child.pid")
    deadline = time.time() + 10
    while not pid_file.exists() and time.time() < deadline:
        time.sleep(0.05)
    assert client.post("/api/workflow/close").status_code == 409
    assert client.post(f"/api/workflow/{job}/cancel").json() == {"cancelled": True}
    assert client.post("/api/workflow/close").json() == {"loaded": False}


def test_a_workflow_waits_for_a_step_a_tab_is_running(client, opened, tmp_path, monkeypatch):
    """A UQ (or sensitivity, emulation, reduction) run from its tab runs the study workflow's
    steps in a runner of its own: the workflow does not run them beside it."""
    import uq as uq_mod

    _install_runner(tmp_path, FAKE_RUNNER)
    running = types.SimpleNamespace(state="running", study_step={"step": "mcmc-1"})
    monkeypatch.setattr(uq_mod.uq, "_job", running)
    r = client.post("/api/workflow/run", json={})
    assert r.status_code == 409 and "mcmc-1" in r.json()["detail"]
    monkeypatch.setattr(uq_mod.uq, "_job", types.SimpleNamespace(state="done", study_step=None))
    assert client.post("/api/workflow/run", json={}).status_code == 200


TWO_FAILURES_RUNNER = r"""
import json, sys
E = "__WORKFLOW_EVENT__"
def ev(**k): print(E + json.dumps(k), flush=True)
ev(event="workflow_started", order=["fit_a", "rest"], running=["fit_a", "rest"])
ev(event="step_started", step="fit_a")
for i in range(3):
    print(f"simulation failed with params [{i}, 2.0]", flush=True)
ev(event="step_failed", step="fit_a", error="the first went wrong")
ev(event="step_started", step="rest")
ev(event="step_failed", step="rest", error="the second went wrong")
print("__WORKFLOW_FAILED__ 2 steps failed", flush=True)
sys.exit(1)
"""

# a load (or MPI) failure before any step started, with and without a FAIL line
BEFORE_ANY_STEP_RUNNER = r"""
import json, sys
from pathlib import Path
cfg = json.loads(Path(sys.argv[1]).read_text())
print("__WORKFLOW_EVENT__" + json.dumps(
    {"event": "workflow_started", "running": ["fit_a", "rest"]}), flush=True)
if cfg.get("from_step"):
    sys.exit(3)
print("__WORKFLOW_FAILED__ cannot resolve the library", flush=True)
sys.exit(1)
"""

QUEUED_RUNNER = r"""
import json, time
E = "__WORKFLOW_EVENT__"
print(E + json.dumps({"event": "workflow_started", "running": ["fit_a", "rest"]}), flush=True)
print(E + json.dumps({"event": "step_started", "step": "fit_a"}), flush=True)
time.sleep(30)
"""


def _forget_job():
    """What a server restart (or a reload after it) leaves: no job in memory."""
    workflow_mod.workflow._job = None


def test_every_failed_step_keeps_its_own_error_and_its_solver_failures(client, opened, tmp_path):
    _install_runner(tmp_path, TWO_FAILURES_RUNNER)
    status = _wait(client, client.post("/api/workflow/run", json={}).json()["job_id"])
    assert status["state"] == "error"
    assert status["step_errors"] == {"fit_a": "the first went wrong",
                                     "rest": "the second went wrong"}
    assert status["step_warnings"] == {"fit_a": "3 simulations failed"}
    job = client.get("/api/workflow").json()["job"]
    assert job["step_errors"]["fit_a"] == "the first went wrong"
    assert job["step_warnings"] == {"fit_a": "3 simulations failed"}


def test_a_failure_before_any_step_started_is_put_on_the_step_about_to_run(
        client, opened, tmp_path):
    _install_runner(tmp_path, BEFORE_ANY_STEP_RUNNER)
    status = _wait(client, client.post("/api/workflow/run", json={"only": "rest"}).json()["job_id"])
    assert status["step_states"]["rest"] == "failed"
    assert status["step_errors"] == {"rest": "cannot resolve the library"}
    # no step named: the first queued one
    status = _wait(client, client.post("/api/workflow/run", json={}).json()["job_id"])
    assert status["step_states"] == {"fit_a": "failed", "rest": "queued"}
    assert status["step_errors"] == {"fit_a": "cannot resolve the library"}
    # a non-zero exit with no FAIL line at all
    status = _wait(client, client.post("/api/workflow/run",
                                       json={"from_step": "rest"}).json()["job_id"])
    assert status["step_errors"] == {"rest": "workflow runner exited with code 3"}


def test_a_cancel_marks_the_steps_still_waiting_cancelled(client, opened, tmp_path):
    _install_runner(tmp_path, QUEUED_RUNNER)
    job = client.post("/api/workflow/run", json={}).json()["job_id"]
    deadline = time.time() + 15
    while client.get(f"/api/workflow/{job}/status").json()["step_states"].get("fit_a") != "running":
        assert time.time() < deadline, "the step never started"
        time.sleep(0.05)
    client.post(f"/api/workflow/{job}/cancel")
    status = _wait(client, job)
    assert status["step_states"] == {"fit_a": "cancelled", "rest": "cancelled"}


def test_a_failure_outlives_the_job_until_the_step_runs_again(client, opened, tmp_path):
    _install_runner(tmp_path, TWO_FAILURES_RUNNER)
    _wait(client, client.post("/api/workflow/run", json={}).json()["job_id"])
    saved = Path(opened["output_dir"], workflow_mod.STEP_STATUS_FILE)
    assert saved.is_file()
    _forget_job()
    described = client.get("/api/workflow").json()
    assert "job" not in described
    rows = described["status"]["steps"]
    # CA has no result for rest: it shows failed, with its message
    assert rows["rest"]["status"] == "failed" and rows["rest"]["error"] == "the second went wrong"
    # CA (the fake) has a result for fit_a: that stays, with the last run's error beside it
    assert rows["fit_a"]["status"] == "done" and rows["fit_a"]["error"] == "the first went wrong"
    assert rows["fit_a"]["warning"] == "3 simulations failed"

    # both steps run again and finish: their entries go, and so does the file
    _install_runner(tmp_path, FAKE_RUNNER)
    assert _wait(client, client.post("/api/workflow/run", json={})
                 .json()["job_id"])["state"] == "done"
    assert not saved.exists()
    _forget_job()
    rows = client.get("/api/workflow").json()["status"]["steps"]
    assert rows["rest"]["status"] == "not_run" and "error" not in rows["rest"]
    assert "error" not in rows["fit_a"] and "warning" not in rows["fit_a"]


# an mpiexec of another MPI than mpi4py's: three singletons each run the step, each as rank
# 0; one finishes it, the others fail on the output dir they race for
SINGLETONS_RUNNER = r"""
import json, sys
E = "__WORKFLOW_EVENT__"
def ev(**k): print(E + json.dumps(k), flush=True)
for _ in range(3):
    ev(event="workflow_started", order=["fit_a", "rest"], running=["fit_a"])
    ev(event="step_started", step="fit_a", kind="calibration")
ev(event="step_failed", step="fit_a", error="Directory not empty")
ev(event="step_finished", step="fit_a", best_cost=0.284, duration_s=1.0)
print("__CALIBRATION_FAILED__ is not a CellML model", flush=True)
print("__WORKFLOW_FAILED__ is not a CellML model", flush=True)
sys.exit(1)
"""

# the step finished and then the MPI teardown failed: still done
TEARDOWN_RUNNER = r"""
import json, sys
E = "__WORKFLOW_EVENT__"
def ev(**k): print(E + json.dumps(k), flush=True)
ev(event="workflow_started", order=["fit_a", "rest"], running=["fit_a"])
ev(event="step_started", step="fit_a", kind="calibration")
ev(event="step_finished", step="fit_a", best_cost=0.1, duration_s=1.0)
ev(event="workflow_finished", complete=False)
print("__WORKFLOW_DONE__", flush=True)
print("OFI poll failed (default nic=en5)", flush=True)
sys.exit(15)
"""


def _runner_lines(src: str) -> list[str]:
    import subprocess

    return subprocess.run([sys.executable, "-c", src], capture_output=True,
                          text=True).stdout.splitlines()


def test_a_step_singletons_both_finished_and_failed_is_failed(client, opened, tmp_path):
    _install_runner(tmp_path, SINGLETONS_RUNNER)
    status = _wait(client, client.post("/api/workflow/run", json={"only": "fit_a"}).json()["job_id"])
    assert status["state"] == "error"
    assert status["step_states"]["fit_a"] == "failed"
    assert status["step_errors"]["fit_a"] == "Directory not empty"


def test_a_step_started_more_often_than_it_ended_in_a_failed_run_is_failed():
    """No step_failed at all: two copies started it, one finished, the run failed."""
    job = workflow_mod.WorkflowJob("j", "/nowhere")
    WM = workflow_mod.WorkflowManager
    for event in ("step_started", "step_started", "step_finished"):
        WM._apply_event(job, {"event": event, "step": "fit_a"})
    assert job.step_states["fit_a"] == "done"
    job.error = "runner exited with code 1"
    WM._fail_steps(job)
    assert job.step_states["fit_a"] == "failed"
    assert job.step_errors["fit_a"] == "runner exited with code 1"


def test_a_step_finished_before_a_teardown_failure_is_done(client, opened, tmp_path):
    _install_runner(tmp_path, TEARDOWN_RUNNER)
    status = _wait(client, client.post("/api/workflow/run", json={"only": "fit_a"}).json()["job_id"])
    assert status["state"] == "done"
    assert status["step_states"]["fit_a"] == "done"


def test_a_panel_run_the_step_failed_shows_it_failed_though_a_copy_wrote_its_result(
        client, opened):
    """The Calibration tab's run of a study step: its box showed a done tick, since one
    singleton wrote step_result.json, while the tab said ERROR."""
    out = Path(opened["output_dir"])
    started = time.time()
    (out / "fit_a").mkdir(parents=True)
    (out / "fit_a" / "step_result.json").write_text("{}")
    step = {"step": "fit_a", "run_dir": str(out), "step_dir": str(out / "fit_a")}
    workflow_mod.record_study_step(step, _runner_lines(SINGLETONS_RUNNER), 1, started)
    row = client.get("/api/workflow").json()["status"]["steps"]["fit_a"]
    assert row["status"] == "failed" and row["error"] == "Directory not empty"

    # a later run of the step that finishes (here before a teardown failure) puts it back
    workflow_mod.record_study_step(step, _runner_lines(TEARDOWN_RUNNER), 15, time.time())
    row = client.get("/api/workflow").json()["status"]["steps"]["fit_a"]
    assert row["status"] == "done" and "error" not in row


def test_an_earlier_runs_result_stays_done_beside_a_later_failure(client, opened):
    """The result CA has is from before the run that failed: done, with the error beside."""
    out = Path(opened["output_dir"])
    (out / "fit_a").mkdir(parents=True)
    (out / "fit_a" / "step_result.json").write_text("{}")
    step = {"step": "fit_a", "run_dir": str(out), "step_dir": str(out / "fit_a")}
    workflow_mod.record_study_step(step, _runner_lines(SINGLETONS_RUNNER), 1, time.time() + 60)
    row = client.get("/api/workflow").json()["status"]["steps"]["fit_a"]
    assert row["status"] == "done" and row["error"] == "Directory not empty"


def test_run_up_to_a_step_runs_it_and_what_it_takes_from(client, opened, tmp_path, monkeypatch):
    import study_workflow

    asked = []
    monkeypatch.setattr(study_workflow, "steps_up_to",
                        lambda path, step: asked.append((path, step)) or ["fit_a", "rest"])
    _install_runner(tmp_path, FAKE_RUNNER)
    status = _wait(client, client.post("/api/workflow/run", json={"to_step": "rest"}).json()["job_id"])
    assert status["state"] == "done", status
    assert asked == [(opened["path"], "rest")]
    seen = json.loads(Path(opened["output_dir"], "seen_config.json").read_text())
    assert seen["run_steps"] == ["fit_a", "rest"] and not seen["only"] and not seen["from_step"]
    # each step's cost and time, for the Progress tab
    assert status["step_info"]["fit_a"]["best_cost"] == 0.1
    assert status["step_info"]["rest"]["duration_s"] == 1.0
    assert client.post("/api/workflow/run",
                       json={"only": "a", "to_step": "b"}).status_code == 422


def test_run_up_to_an_unknown_step_is_refused(client, opened, monkeypatch):
    import study_workflow

    def unknown(path, step):
        raise ValueError(f'no step "{step}"')

    monkeypatch.setattr(study_workflow, "steps_up_to", unknown)
    r = client.post("/api/workflow/run", json={"to_step": "nope"})
    assert r.status_code == 422 and 'no step "nope"' in r.json()["detail"]


def test_a_running_calibration_step_reports_its_progress(tmp_path, monkeypatch):
    """The Progress tab draws the running calibration step from CA's history in its folder;
    any other kind of step, or one with no history yet, has none."""
    job = workflow_mod.WorkflowJob("j", str(tmp_path))
    (tmp_path / "fit_a" / "param_id").mkdir(parents=True)
    history = {"cost_history": [[3.0], [2.0]], "param_names": ["a"], "param_history": [[0.5]]}
    read = []
    monkeypatch.setattr(workflow_mod.ca_run_history, "progress_history",
                        lambda d: read.append(d) or history)
    WM = workflow_mod.WorkflowManager
    WM._apply_event(job, {"event": "step_started", "step": "fit_a", "kind": "calibration"})
    assert WM._step_progress(job) == {"step": "fit_a", **history}
    assert read == [str(tmp_path / "fit_a" / "param_id")]
    WM._apply_event(job, {"event": "step_started", "step": "sobol", "kind": "sensitivity"})
    assert WM._step_progress(job) is None
    history["cost_history"] = []
    WM._apply_event(job, {"event": "step_started", "step": "fit_a", "kind": "calibration"})
    assert WM._step_progress(job) is None


def test_steps_up_to_are_a_step_and_its_sources_in_ca_s_order(tmp_path, requires_ca):
    import study_workflow

    path = tmp_path / "w.json"
    path.write_text(json.dumps({**WORKFLOW, "steps": [
        {"id": "late", "model": "chain_module_array.csv", "obs_data": "o.json",
         "params_for_id": "p.json", "fixed_from": ["rest"]},
        *WORKFLOW["steps"],
        {"id": "other", "model": "chain_module_array.csv", "obs_data": "o.json",
         "params_for_id": "p.json"},
    ]}))
    assert study_workflow.steps_up_to(str(path), "late") == ["fit_a", "rest", "late"]
    assert study_workflow.steps_up_to(str(path), "fit_a") == ["fit_a"]
    with pytest.raises(Exception, match="nope"):
        study_workflow.steps_up_to(str(path), "nope")


def test_running_needs_an_open_workflow(client):
    r = client.post("/api/workflow/run", json={})
    assert r.status_code == 422 and "no workflow is open" in r.json()["detail"]
    assert client.get("/api/workflow").json() == {"loaded": False}


# ---------------------------------------------------------------------------
# integration: CA's own fixture library, for real
# ---------------------------------------------------------------------------
@pytest.mark.integration
def test_a_real_workflow_uploaded_away_from_its_files_names_them(
        client, requires_simulation, tmp_path):
    """CA's own parsed workflow decides which strings are files: every one the fixture keeps
    beside its workflow file is named, and nothing else."""
    try:
        from ca_imports import ca_from

        build = ca_from("external_testing.workflow_library", "build_workflow_library")
    except ImportError:
        pytest.skip("this circulatory_autogen has no calibration workflows (CA #541)")
    paths = build(str(tmp_path / "library"))
    assert client.post("/api/config", json={"module_library_dirs": [paths["modules"]]}
                       ).status_code == 200
    source = Path(paths["chain_rest"])
    r = client.post("/api/workflow/upload",
                    files={"file": ("calibration_workflow.json", source.read_bytes(),
                                    "application/json")})
    assert r.status_code == 200, r.text
    assert "Open it with Browse" in r.json()["upload_hint"]
    named = main.workflow.upload_missing
    assert named and all((source.parent / f).is_file() for f in named)
    raw = json.loads(source.read_text())
    assert {s["obs_data"] for s in raw["steps"] if "obs_data" in s} <= set(named)


@pytest.mark.integration
def test_a_real_uploaded_workflow_climbing_to_its_library_searches_nothing_above_it(
        client, requires_simulation, tmp_path, monkeypatch):
    """CA's chain_rest names its library "../../../../..": uploaded with no working dir,
    that is the folder five levels above the uploads folder, which CA must not walk (#770)."""
    try:
        from ca_imports import ca_from

        build = ca_from("external_testing.workflow_library", "build_workflow_library")
    except ImportError:
        pytest.skip("this circulatory_autogen has no calibration workflows (CA #541)")
    paths = build(str(tmp_path / "library"))
    assert client.post("/api/config", json={"module_library_dirs": [paths["modules"]]}
                       ).status_code == 200
    source = Path(paths["chain_rest"])
    climb = json.loads(source.read_text())["module_library_dirs"]
    assert any(".." in d for d in climb)
    walked, walk = [], os.walk
    monkeypatch.setattr(os, "walk", lambda top, *a, **k: walked.append(
        os.path.abspath(top)) or walk(top, *a, **k))
    r = client.post("/api/workflow/upload",
                    files={"file": ("calibration_workflow.json", source.read_bytes(),
                                    "application/json")})
    assert r.status_code == 200, r.text
    folder = Path(r.json()["path"]).parent
    above = [w for w in walked if folder.is_relative_to(w)]
    assert not above, above
    assert all(d in r.json()["upload_hint"] for d in climb)


@pytest.mark.integration
@pytest.mark.slow
def test_a_real_workflow_runs_and_its_tabs_show_the_fixed_values(
        client, requires_simulation, tmp_path):
    try:
        from ca_imports import ca_from

        build = ca_from("external_testing.workflow_library", "build_workflow_library")
        ca_from("calibration_workflow", "run_calibration_workflow")
    except ImportError:
        if os.environ.get("CUFLYNX_REQUIRE_CA_RUN"):
            raise
        pytest.skip("this circulatory_autogen has no calibration workflows (CA #541)")
    paths = build(str(tmp_path / "library"))
    assert client.post("/api/config", json={"module_library_dirs": [paths["modules"]],
                                            "python_path": sys.executable}).status_code == 200
    body = client.post("/api/workflow/load",
                       json={"path": paths["chain_rest"],
                             "config_outputs_dir": str(tmp_path / "outputs")}).json()
    assert [s["id"] for s in body["plan"]["steps"]] == ["fit_a", "rest"]

    job = client.post("/api/workflow/run", json={}).json()["job_id"]
    status = _wait(client, job, timeout=300)
    assert status["state"] == "done", "\n".join(status["lines"][-40:])
    assert status["step_states"] == {"fit_a": "done", "rest": "done"}

    described = client.get("/api/workflow").json()
    assert described["status"]["complete"]

    r = client.post("/api/workflow/view", json={"view": "rest"})
    assert r.status_code == 200, r.text
    tab = r.json()
    p_a, q_c = ca_model_name("mod/A/p"), ca_model_name("mod/C/q")
    fixed = tab["workflow_view"]["fixed"]
    assert [(f["model_name"], f["from_step"]) for f in fixed] == [(p_a, "fit_a")]
    assert fixed[0]["value"] == pytest.approx(2.0, rel=1e-4)
    assert tab["obs_data"] and not tab["obs_data"].get("error")
    assert tab["workflow_view"]["model"]["module_type"] == "chain"
    target = client.post("/api/workflow/view", json={"view": "target"}).json()
    merged = {c["model_name"]: c["value"] for c in target["workflow_view"]["calibrated"]}
    assert merged[p_a] == pytest.approx(2.0, rel=1e-4)
    assert merged[q_c] == pytest.approx(3.0, rel=1e-4)


@pytest.mark.integration
@pytest.mark.slow
def test_a_workflow_of_module_arrays_runs_from_its_own_files(
        client, requires_simulation, tmp_path):
    """A workflow outside the module library's layout: each step names a module array,
    an obs_data and a params_for_id, relative to the workflow file."""
    try:
        from ca_imports import ca_from

        build = ca_from("external_testing.workflow_library", "build_workflow_library")
        ca_from("calibration_workflow", "run_calibration_workflow")
    except ImportError:
        if os.environ.get("CUFLYNX_REQUIRE_CA_RUN"):
            raise
        pytest.skip("this circulatory_autogen has no calibration workflows (CA #541)")
    paths = build(str(tmp_path / "library"))
    if "chain_array" not in paths:
        if os.environ.get("CUFLYNX_REQUIRE_CA_RUN"):
            raise AssertionError("this circulatory_autogen predates module-array workflows")
        pytest.skip("this circulatory_autogen predates module-array workflows (CA #555)")
    assert client.post("/api/config", json={"python_path": sys.executable}).status_code == 200
    body = client.post("/api/workflow/load",
                       json={"path": paths["chain_array"],
                             "config_outputs_dir": str(tmp_path / "outputs")}).json()
    steps = {s["id"]: s for s in body["plan"]["steps"]}
    assert steps["a-alone"]["model"]["module_array"].endswith("a_only_module_array.json")
    assert steps["chain"]["fixed_from"] == [
        {"from_step": "a-alone", "model_name": "p_A", "in_step": "p_A"}]

    job = client.post("/api/workflow/run", json={}).json()["job_id"]
    status = _wait(client, job, timeout=300)
    assert status["state"] == "done", "\n".join(status["lines"][-40:])

    tab = client.post("/api/workflow/view", json={"view": "chain"}).json()
    fixed = tab["workflow_view"]["fixed"]
    assert [(f["model_name"], f["from_step"]) for f in fixed] == [("p_A", "a-alone")]
    assert tab["workflow_view"]["obs_data_path"].endswith("chain_obs.json")
    target = client.post("/api/workflow/view", json={"view": "target"}).json()
    merged = {c["model_name"]: c["value"] for c in target["workflow_view"]["calibrated"]}
    assert merged["p_A"] == pytest.approx(2.0, rel=1e-4)
    assert merged["q_C"] == pytest.approx(3.0, rel=1e-4)


def _selection_ca():
    """CA #594's fixture builder and constants, or a skip on a CA without selection steps."""
    try:
        from ca_imports import ca_from, ensure_ca_path

        ensure_ca_path()  # the configured CA dir first, as the workflow manager does
        build = ca_from("external_testing.workflow_library", "build_workflow_library")
        ca_from("calibration_workflow", "write_calibrated_parameters_to")
        constants = {name: ca_from("external_testing.workflow_library", name)
                     for name in ("OPTIMISER_SETTINGS", "Y_A", "Y_B", "Z_C", "STD_A", "STD_B")}
    except ImportError:
        if os.environ.get("CUFLYNX_REQUIRE_CA_RUN"):
            raise
        pytest.skip("this circulatory_autogen has no selection steps (CA #594)")
    return build, constants


def _selection_study(client, tmp_path, *, target, step_id, select, items, params,
                     params_to_change=None, setup=None):
    """CA's fixture library with one selection step ``step_id`` on ``target`` (a module array
    in its ``arrays`` directory), loaded in the GUI. ``items`` are ``(name, operand, value,
    std)`` data items, ``params`` ``(vessel, param, min, max)`` entries; ``setup(arrays)`` writes
    any target the library lacks. Returns ``(arrays directory, load response)``."""
    build, constants = _selection_ca()
    paths = build(str(tmp_path / "library"))
    arrays = Path(paths["arrays"])
    (arrays / "data").mkdir(exist_ok=True)
    if setup:
        setup(arrays)
    obs = {"protocol_info": {"pre_times": [0.0], "sim_times": [[1.0]],
                             "params_to_change": params_to_change or {}},
           "data_items": [{"data_item_name": name, "data_type": "constant",
                           "unit": "dimensionless", "operands": [operand], "operation": "mean",
                           "weight": 1.0, "value": value, "std": std}
                          for name, operand, value, std in items],
           "prediction_items": []}
    (arrays / "data" / "step_obs.json").write_text(json.dumps(obs))
    (arrays / "data" / "step_params.json").write_text(json.dumps({"version": 1, "params": [
        {"targets": ["/".join(v.split("__") + [p])], "min": lo, "max": hi,
         "name_for_plotting": f"{p}_{v}"} for v, p, lo, hi in params]}))
    workflow_path = arrays / "selection_workflow.json"
    workflow_path.write_text(json.dumps({
        "schema_version": 1, "workflow_name": "selection",
        "module_library_dirs": [paths["modules"]], "settings": constants["OPTIMISER_SETTINGS"],
        "target": target,
        "steps": [{"id": step_id, "model": {"select": select},
                   "obs_data": "data/step_obs.json", "params_for_id": "data/step_params.json"}]}))
    assert client.post("/api/config", json={"python_path": sys.executable}).status_code == 200
    r = client.post("/api/workflow/load", json={
        "path": str(workflow_path), "config_outputs_dir": str(tmp_path / "outputs")})
    assert r.status_code == 200, r.text
    return arrays, r.json()


def _calibrate(client):
    job = client.post("/api/workflow/run", json={}).json()["job_id"]
    status = _wait(client, job, timeout=300)
    assert status["state"] == "done", "\n".join(status["lines"][-40:])


def _send_back(client, tmp_path):
    """What a send of the target tab to PhLynx carries back: ``(file names, {name: bytes})``.

    Checks the archive as CA reads it: the study manifest's ``system`` regenerates, through
    CA's ``generation_inputs``, a model with the values of the archive's own flat CellML, and
    the parameters JSON it names holds the rows of the CSV PhLynx reads."""
    target = client.post("/api/workflow/view", json={"view": "target"})
    assert target.status_code == 200, target.text
    sent = client.post("/api/phlynx/send", json={"model_id": target.json()["model_id"],
                                                 "source": "as_imported"})
    assert sent.status_code == 200, sent.text
    names = sent.json()["workflow_values"]["sent"]
    unpacked = tmp_path / "sent"
    with zipfile.ZipFile(io.BytesIO(base64.b64decode(sent.json()["base64"]))) as zf:
        zf.extractall(unpacked)
        files = {name: zf.read(name) for name in names}
    _regenerates_the_sent_model(unpacked, tmp_path / "regenerated")
    csv_name = next(name for name in names if name.endswith("_parameters.csv"))
    json_name = csv_name[:-len(".csv")] + ".json"
    assert json_name in names
    def filled(rows):   # a CSV row has every column, empty where the JSON has no key
        return {name: {k: v for k, v in row.items() if v not in ("", None)}
                for name, row in rows.items()}

    assert filled(_rows(unpacked / json_name)) == filled(
        _parameter_rows(files[csv_name].decode()))
    return names, files


def _cellml_values(path):
    """``{component/variable: initial value}`` of a flat CellML's numeric initial values."""
    import xml.etree.ElementTree as ET

    values = {}
    for component in ET.parse(path).getroot().iter():
        if not component.tag.endswith("}component"):
            continue
        for variable in component:
            value = variable.get("initial_value") if variable.tag.endswith("}variable") else None
            try:
                values[f"{component.get('name')}/{variable.get('name')}"] = float(value)
            except (TypeError, ValueError):
                pass
    return values


def _regenerates_the_sent_model(unpacked, out_dir):
    from ca_imports import ca_from

    read_study, generation_inputs = ca_from(
        "utilities.cuflynx_study", "read_study", "generation_inputs")
    generate = ca_from("scripts.script_generate_with_new_architecture",
                       "generate_with_new_architecture")
    study = read_study(str(unpacked))
    config = generation_inputs(study)
    assert config, f"the sent manifest names no system: {study.get('system')}"
    config.update({"model_type": "cellml", "generated_models_dir": str(out_dir),
                   "DEBUG": False, "write_cuflynx_study": False})
    assert generate(False, config), "CA could not generate the sent study's system"
    prefix = study["file_prefix"]
    regenerated = _cellml_values(out_dir / prefix / f"{prefix}_flat.cellml")
    sent = _cellml_values(unpacked / study["model"])
    assert regenerated.keys() == sent.keys()
    for name, value in sent.items():
        assert regenerated[name] == pytest.approx(value, rel=1e-12), name


def _rows(path):
    from ca_imports import ca_from

    read, rows = ca_from("utilities.parameters_file", "read_parameters_file", "parameter_rows")
    return {r["variable_name"]: r for r in rows(read(str(path)))}


def _parameter_rows(text):
    import csv

    return {r["variable_name"]: r for r in csv.DictReader(io.StringIO(text))}


def _target_rows(arrays, prefix):
    """The target's own ``<prefix>_parameters.json`` as rows named as the send-back's CSV
    names them (CA's ``parameter_rows``)."""
    return _rows(arrays / f"{prefix}_parameters.json")


def _start(arrays, prefix):
    return {name: float(r["value"]) for name, r in _target_rows(arrays, prefix).items()}


def _values(text):
    return {name: float(r["value"]) for name, r in _parameter_rows(text).items()}


def _changed_values(arrays, files):
    """``{variable_name: (before, after)}`` for each parameter the send-back changes against
    the target's own files beside it. The module array must be byte-identical. The
    parameters CSV is every value the target's model uses (CA writes the generated
    ``<prefix>_parameters.json`` with the merged values), so it names every parameter of
    the target's own file and may add the module defaults the model takes; those are never
    marked calibrated. A changed parameter changes only its value and data_reference."""
    changed = {}
    for name, blob in files.items():
        if name.endswith("_parameters.json"):
            continue   # the CSV's rows (_send_back)
        if not name.endswith("_parameters.csv"):
            assert blob == (arrays / name).read_bytes(), f"{name} is sent back changed"
            continue
        old = _target_rows(arrays, name[:-len("_parameters.csv")])
        new = _parameter_rows(blob.decode())
        missing = [key for key in old if key not in new]
        assert not missing, f"{name} leaves out the target's {missing}"
        for key, row in new.items():
            # CA's origin column: empty where nothing set the value
            row = {k: v for k, v in row.items() if not (k == "origin" and not v)}
            if key not in old:
                assert not row["data_reference"].startswith("calibrated by workflow "), (
                    f"{name} marks {key} calibrated, which the target does not set")
                assert row.get("origin") != "calibrated", key
                continue
            if row == old[key]:
                continue
            kept = ("value", "data_reference", "origin")
            assert {k: v for k, v in row.items() if k not in kept} == {
                k: v for k, v in old[key].items() if k not in kept}
            assert row["data_reference"].startswith("calibrated by workflow ")
            assert row.get("origin", "calibrated") == "calibrated", key
            changed[key] = (float(old[key]["value"]), float(row["value"]))
    return changed


SEND_BACK_FIXTURE = Path(__file__).parent / "fixtures" / "phlynx_send_back_parameters.csv"


def _fixture_form(text):
    """The send-back CSV as the committed fixture keeps it: the calibration date written as
    ``YYYY-MM-DD`` and a fitted value to 6 significant figures, so a rerun reproduces it."""
    import csv
    import re

    rows = list(csv.DictReader(io.StringIO(text)))
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    for row in rows:
        short = "%.6g" % float(row["value"])
        row["value"] = row["value"] if float(short) == float(row["value"]) else short
        row["data_reference"] = re.sub(r"\(\d{4}-\d{2}-\d{2}\)", "(YYYY-MM-DD)",
                                       row["data_reference"])
        writer.writerow(row)
    return out.getvalue()


@pytest.mark.integration
@pytest.mark.slow
def test_a_phlynx_selection_asks_for_its_boundary_runs_and_goes_back_calibrated(
        client, requires_simulation, tmp_path):
    """CA #594's fixture: in the chain, C (z = x + k q^2) reads x from A through a boundary.
    C selected alone leaves x unset; given x = Y_A by a protocol, q = sqrt(Z_C - Y_A) = 3.

    The target's parameters are nested JSON (``chain_parameters.json``); what goes back is the
    CSV PhLynx reads, converted from CA's JSON send-back. That CSV is PhLynx's contract fixture
    (``fixtures/phlynx_send_back_parameters.csv``, read by PhLynx's own tests): this test fails
    when it changes, and ``CUFLYNX_REGENERATE_FIXTURES=1`` rewrites it."""
    _, constants = _selection_ca()
    arrays, body = _selection_study(
        client, tmp_path, target="chain_module_array.json", step_id="c-alone", select=["C"],
        items=[("z_c", "C/z", constants["Z_C"], 0.17)], params=[("C", "q", 0.1, 10.0)])
    assert body["plan"]["steps"][0]["selection"]["runs_as"] == "library_module"
    start = _start(arrays, "chain")
    assert start["C/q"] != pytest.approx(3.0, rel=1e-2)   # so the send-back shows a change

    # the boundary C reads from A is open: CA names it, as the target's parameters do
    r = client.post("/api/workflow/view", json={"view": "c-alone"})
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["unset_parameters"] == {"step_id": "c-alone", "names": ["C/x"]}

    # the protocol editor's save: the step's own obs_data, with x set
    own = client.get("/api/workflow/step_input",
                     params={"step_id": "c-alone", "role": "obs_data"}).json()
    document = json.loads(own["content"])
    document["protocol_info"]["params_to_change"]["C/x"] = [[constants["Y_A"]]]
    r = client.post("/api/workflow/step_input",
                    json={"step_id": "c-alone", "role": "obs_data", "content": json.dumps(document)})
    assert r.status_code == 200, r.text
    assert client.post("/api/workflow/view", json={"view": "c-alone"}).status_code == 200

    _calibrate(client)
    names, files = _send_back(client, tmp_path)
    assert names == ["chain_module_array.json", "chain_parameters.csv",
                     "chain_parameters.json"]
    changed = _changed_values(arrays, files)
    assert list(changed) == ["C/q"]
    assert changed["C/q"] == (start["C/q"], pytest.approx(3.0, rel=1e-4))
    # nothing written beside the target, and its own file unchanged
    assert not list(arrays.glob("*_calibrated_parameters.*"))
    assert _start(arrays, "chain") == start

    sent = _fixture_form(files["chain_parameters.csv"].decode())
    if os.environ.get("CUFLYNX_REGENERATE_FIXTURES"):
        SEND_BACK_FIXTURE.parent.mkdir(exist_ok=True)
        SEND_BACK_FIXTURE.write_text(sent)
    assert SEND_BACK_FIXTURE.read_text() == sent, (
        "the CSV sent back to PhLynx changed; PhLynx's tests read the committed copy. "
        "Rerun with CUFLYNX_REGENERATE_FIXTURES=1 and update PhLynx with it.")


def _abc_target(arrays):
    """CA's test_several_instances_run_as_the_array_they_form target: A feeds C, B alone."""
    def record(name, module_type, inp=(), out=()):
        return {"name": name, "module_type": module_type, "module_subtype": "v1",
                "parameterisation": "default", "inp_instances": list(inp),
                "out_instances": list(out)}

    (arrays / "abc_module_array.json").write_text(json.dumps(
        [record("A", "lin_a", out=["C"]), record("C", "lin_c", inp=["A"]),
         record("B", "lin_b")], indent=1))
    leaf = {"units": "dimensionless", "data_reference": "x"}
    (arrays / "abc_parameters.json").write_text(json.dumps({
        "schema_version": 1, "A": {"p": {"value": 1.5, **leaf}},
        "B": {"p": {"value": 2.5, **leaf}}, "C": {"q": {"value": 1.0, **leaf}}}))


@pytest.mark.integration
@pytest.mark.slow
def test_several_selected_instances_go_back_calibrated_and_nothing_else(
        client, requires_simulation, tmp_path):
    """A and B selected from A -> C, B: calibrated as the array they form, y = 2 p^2 for A
    and y = 3 p^2 for B, so p_A = sqrt(Y_A / 2) and p_B = sqrt(Y_B / 3)."""
    _, constants = _selection_ca()
    arrays, body = _selection_study(
        client, tmp_path, target="abc_module_array.json", step_id="ab", select=["A", "B"],
        items=[("y_a", "A/y", constants["Y_A"], constants["STD_A"]),
               ("y_b", "B/y", constants["Y_B"], constants["STD_B"])],
        params=[("A", "p", 0.1, 5.0), ("B", "p", 0.1, 5.0)], setup=_abc_target)
    assert body["plan"]["steps"][0]["selection"] == {"runs_as": "module_array",
                                                     "records": ["A", "B"]}
    start = _start(arrays, "abc")

    _calibrate(client)
    names, files = _send_back(client, tmp_path)
    assert names == ["abc_module_array.json", "abc_parameters.csv",
                     "abc_parameters.json"]
    changed = _changed_values(arrays, files)     # the module array is byte-identical
    assert sorted(changed) == ["A/p", "B/p"]     # C/q keeps the target's value
    expected = {"A/p": (constants["Y_A"] / 2) ** 0.5, "B/p": (constants["Y_B"] / 3) ** 0.5}
    for name, value in expected.items():
        assert changed[name] == (start[name], pytest.approx(value, rel=1e-4))
        assert start[name] != pytest.approx(value, rel=1e-2)
    assert _values(files["abc_parameters.csv"].decode())["C/q"] == start["C/q"]


def _sys_target(arrays):
    """CA's test_a_nested_instance_takes_its_super_instances_values target: one chain, sys."""
    (arrays / "sys_module_array.json").write_text(json.dumps([
        {"name": "sys", "module_type": "chain", "module_subtype": "v1",
         "parameterisation": "default", "inp_instances": [], "out_instances": []}], indent=1))
    (arrays / "sys_parameters.json").write_text(json.dumps({"schema_version": 1, "sys": {
        "C": {"q": {"value": 2.0, "units": "dimensionless", "data_reference": "host"}}}}))


@pytest.mark.integration
@pytest.mark.slow
def test_a_selected_nested_instance_goes_back_into_its_super_instance(
        client, requires_simulation, tmp_path):
    """sys/C selected from a chain instance sys: q = sqrt(Z_C - Y_A) lands on sys/C/q."""
    _, constants = _selection_ca()
    arrays, body = _selection_study(
        client, tmp_path, target="sys_module_array.json", step_id="sys-c", select=["sys/C"],
        items=[("z_c", "sys__C/z", constants["Z_C"], 0.17)],
        params=[("sys__C", "q", 0.1, 10.0)],
        params_to_change={"sys__C/x": [[constants["Y_A"]]]}, setup=_sys_target)
    start = _start(arrays, "sys")

    _calibrate(client)
    names, files = _send_back(client, tmp_path)
    assert names == ["sys_module_array.json", "sys_parameters.csv",
                     "sys_parameters.json"]
    changed = _changed_values(arrays, files)
    assert list(changed) == ["sys/C/q"]
    expected = (constants["Z_C"] - constants["Y_A"]) ** 0.5
    assert changed["sys/C/q"] == (start["sys/C/q"], pytest.approx(expected, rel=1e-4))


def test_the_configured_ca_dir_is_put_on_the_path_before_ca_is_asked(monkeypatch):
    """Found running CUFLynx against a CA worktree from a venv with an editable
    libcuflynx: ca_from imports whatever is importable, so without this the editable
    install answered, the configured CA dir was never consulted, and a CA that has
    workflows was reported as one that does not."""
    order = []
    monkeypatch.setattr(workflow_mod, "ensure_ca_path", lambda: order.append("path"))
    monkeypatch.setattr(workflow_mod, "ca_from",
                        lambda module, name: order.append(("import", module, name)) or object())
    workflow_mod.ca_workflow("load_workflow")
    assert order == ["path", ("import", "calibration_workflow", "load_workflow")]


def test_a_failure_before_any_step_of_a_run_up_to_a_step_is_put_on_its_first_step(
        client, opened, tmp_path, monkeypatch):
    import study_workflow

    monkeypatch.setattr(study_workflow, "steps_up_to", lambda path, step: ["fit_a", "rest"])
    _install_runner(tmp_path, BEFORE_ANY_STEP_RUNNER)
    status = _wait(client, client.post("/api/workflow/run", json={"to_step": "rest"}).json()["job_id"])
    assert status["step_errors"] == {"fit_a": "cannot resolve the library"}


def test_run_whats_left_asks_ca_for_the_steps_not_run(client, opened, tmp_path, monkeypatch):
    """Run what's left: the whole workflow but the steps already run and current (CA's
    stale_only), so steps set up without running run with what they take from."""
    _install_runner(tmp_path, FAKE_RUNNER)
    status = _wait(client, client.post("/api/workflow/run",
                                       json={"stale_only": True}).json()["job_id"])
    assert status["state"] == "done", status
    seen = json.loads(Path(opened["output_dir"], "seen_config.json").read_text())
    assert seen["stale_only"] is True and not seen["only"] and not seen["from_step"]
    assert client.post("/api/workflow/run",
                       json={"stale_only": True, "only": "rest"}).status_code == 422

    import workflow_runner

    calls = []
    monkeypatch.setattr(workflow_runner, "ensure_ca_path", lambda: None)
    monkeypatch.setattr(workflow_runner, "ca_from",
                        lambda *names: (lambda source, **kw: calls.append(kw) or {}))
    workflow_runner.run({"workflow": "w.json", "output_dir": str(tmp_path), "stale_only": True})
    assert calls[-1]["stale_only"] is True
    workflow_runner.run({"workflow": "w.json", "output_dir": str(tmp_path)})
    assert "stale_only" not in calls[-1]


@pytest.mark.parametrize("steps", [None, ["fit_a", "rest"]])
def test_a_run_asks_ca_for_no_calibration_figures(tmp_path, monkeypatch, steps):
    """The app draws the fits, and figures saved by every run fill the working dir. A
    libcuflynx without the option is called without it."""
    import workflow_runner

    calls = []

    def current(source, *, trace_plots=True, **kw):
        calls.append(trace_plots)

    def older(source, *, output_dir, module_library_dirs, progress, only=None, from_step=None):
        calls.append("older")

    monkeypatch.setattr(workflow_runner, "ensure_ca_path", lambda: None)
    config = {"workflow": "w.json", "output_dir": str(tmp_path), "run_steps": steps}
    for engine, expected in ((current, False), (older, "older")):
        calls.clear()
        monkeypatch.setattr(workflow_runner, "ca_from", lambda *names, engine=engine: engine)
        workflow_runner.run(config)
        assert calls == [expected] * len(steps or [None])


def test_target_modules_need_an_open_workflow(client):
    r = client.get("/api/workflow/target_modules")
    assert r.status_code == 422
    assert "no workflow is open" in r.json()["detail"]


@pytest.mark.integration
def test_a_module_array_target_offers_each_module_version_it_uses(
        client, requires_simulation, tmp_path):
    """#632: each version the target's records use, once per parameterisation (its default
    first), named with the instances using it."""
    try:
        from ca_imports import ca_from

        build = ca_from("external_testing.workflow_library", "build_workflow_library")
    except ImportError:
        pytest.skip("this circulatory_autogen has no calibration workflows (CA #541)")
    paths = build(str(tmp_path / "library"))
    assert client.post("/api/config", json={"module_library_dirs": [paths["modules"]]}
                       ).status_code == 200
    r = client.post("/api/workflow/load", json={"path": paths["chain_array"],
                                                "config_outputs_dir": str(tmp_path / "out")})
    assert r.status_code == 200, r.text
    r = client.get("/api/workflow/target_modules")
    assert r.status_code == 200, r.text
    assert r.json()["modules"] == [
        {"model": {"module_type": "lin_a", "version": "v1", "parameterisation": "default"},
         "instances": ["A"]},
        {"model": {"module_type": "lin_a", "version": "v1", "parameterisation": "fit_a"},
         "instances": ["A"]},
        {"model": {"module_type": "lin_c", "version": "v1", "parameterisation": "default"},
         "instances": ["C"]},
    ]


@pytest.mark.integration
def test_a_library_module_no_step_uses_opens_alone_without_inputs(
        client, requires_simulation, tmp_path):
    """#649: a box on a module of the target with no step yet opens that module's model
    alone, as a new step on it runs it, with no obs_data or params_for_id."""
    try:
        from ca_imports import ca_from

        build = ca_from("external_testing.workflow_library", "build_workflow_library")
    except ImportError:
        pytest.skip("this circulatory_autogen has no calibration workflows (CA #541)")
    paths = build(str(tmp_path / "library"))
    assert client.post("/api/config", json={"module_library_dirs": [paths["modules"]]}
                       ).status_code == 200
    r = client.post("/api/workflow/load", json={"path": paths["chain_array"],
                                                "config_outputs_dir": str(tmp_path / "out")})
    assert r.status_code == 200, r.text
    lin_a = {"module_type": "lin_a", "version": "v1", "parameterisation": "fit_a"}
    r = client.post("/api/workflow/view", json={"view": "", "module": lin_a, "inputs": False})
    assert r.status_code == 200, r.text
    tab = r.json()
    assert tab["workflow_view"]["kind"] == "module"
    assert tab["workflow_view"]["model"] == lin_a
    assert tab["workflow_view"]["obs_data_path"] is None
    assert tab["workflow_view"]["params_for_id_path"] is None
    assert tab["name"] == "lin_a · fit_a"
    # one that cannot run alone (lin_c takes x_mod from another module) is refused with CA's reason
    lin_c = {"module_type": "lin_c", "version": "v1", "parameterisation": "default"}
    r = client.post("/api/workflow/view", json={"view": "", "module": lin_c})
    assert r.status_code == 409 and "x_mod" in r.text


def test_a_module_tab_needs_a_whole_library_module(tmp_path):
    """A module's tab is named for its type, version and parameterisation, made safe for a
    file name; a model without all three is refused."""
    import workflow_manager as wm  # noqa: PLC0415

    manager = wm.WorkflowManager()
    name = manager.module_view({"module_type": "Katp_SS", "version": "Katp v2",
                                "parameterisation": "Katp_SS"})
    assert name == "module-Katp_SS-Katp_v2-Katp_SS"
    assert manager.module_views[name] == {"module_type": "Katp_SS", "version": "Katp v2",
                                          "parameterisation": "Katp_SS"}
    with pytest.raises(wm.WorkflowError):
        manager.module_view({"module_type": "Katp_SS"})


def test_a_library_module_steps_inputs_name_its_constants_as_ca_does(tmp_path):
    """#649: a module's generated model names a constant parameters/K_mod (globals
    parameters_global/F); a step on the module names it mod/K (global/F)."""
    import json as _json  # noqa: PLC0415
    import workflow_manager as wm  # noqa: PLC0415

    assert wm.module_step_name("parameters/K__ATP_mod") == "mod/K__ATP"
    assert wm.module_step_name("parameters_global/F") == "global/F"
    assert wm.module_step_name("mod/I_Katp") == "mod/I_Katp"
    params = tmp_path / "p.json"
    params.write_text(_json.dumps({"version": 1, "params": [
        {"name": "parameters/alpha_mod", "targets": ["parameters/alpha_mod"], "min": 0, "max": 1}]}))
    obs = tmp_path / "o.json"
    obs.write_text(_json.dumps({"protocol_info": {"params_to_change": {
        "parameters/ATP_conc_mod": [[1.0]]}}, "data_items": []}))
    new_obs, new_params = wm.module_step_inputs(str(obs), str(params), str(tmp_path / "out"))
    entry = _json.loads(Path(new_params).read_text())["params"][0]
    assert entry["targets"] == ["mod/alpha"] and entry["name"] == "mod/alpha"
    assert _json.loads(Path(new_obs).read_text())["protocol_info"]["params_to_change"] == {
        "mod/ATP_conc": [[1.0]]}
    # the study's own files are left as they were
    assert "parameters/alpha_mod" in params.read_text()
    assert wm.module_step_inputs(None, "None", str(tmp_path / "x")) == (None, "None")


def _scaled_study(client, tmp_path):
    """CA's chain target with one set step scaling the model's own ``C/k`` by 5, whose
    parameters file leaves ``C/q`` to its module, loaded in its working dir:
    ``(working dir, parameters file)``."""
    build, _constants = _selection_ca()
    work = tmp_path / "work"
    paths = build(str(work / "library"))
    arrays = Path(paths["arrays"])
    params = arrays / "chain_parameters.json"
    doc = json.loads(params.read_text())
    del doc["C"]["q"]
    params.write_text(json.dumps(doc))
    path = arrays / "scaled_workflow.json"
    path.write_text(json.dumps({
        "schema_version": 1, "workflow_name": "scaled", "module_library_dirs": [paths["modules"]],
        "target": {"module_array": "chain_module_array.json", "parameters": params.name},
        "steps": [{"id": "scale-k", "kind": "set", "set": [
            {"parameter": "C/k", "scale": 5, "of": "inherited", "reason": "five of them"}]}]}))
    assert client.post("/api/config", json={"python_path": sys.executable}).status_code == 200
    r = client.post("/api/workflow/load",
                    json={"path": str(path), "config_outputs_dir": str(work)})
    assert r.status_code == 200, r.text
    return work, params


def _returned_by_phlynx(omex, edits=None):
    """The archive ``omex`` as PhLynx returns it: the parameters it opened the study at, every
    one written into the packed workflow's target file, with ``edits`` (``{(instance,
    variable): value}``) made there."""
    with zipfile.ZipFile(io.BytesIO(omex)) as zf:
        members = {n: zf.read(n) for n in zf.namelist()}
    manifest = json.loads(next(b for n, b in members.items()
                               if n.endswith("_cuflynx_study.json")))
    target = json.loads(members["workflow/calibration_workflow.json"])["target"]
    packed = f"workflow/{target['parameters']}"
    doc = json.loads(members[(manifest.get("system") or {}).get("parameters", packed)])
    # an instance's variable the file has no value for, at its module's default
    for place, (value, units, reference) in manifest["workflow_origin"].get("parameters", {}).items():
        instance, variable = place.rsplit("/", 1)
        doc.setdefault(instance, {}).setdefault(
            variable, {"value": float(value), "units": units, "data_reference": reference})
    for (instance, variable), value in (edits or {}).items():
        doc[instance][variable]["value"] = value
    members[packed] = json.dumps(doc).encode()
    return _archive(members)


def _import(client, omex, work):
    r = client.post("/api/omex/upload", params={"working_dir": str(work)},
                    files={"file": ("back.omex", omex, "application/zip")})
    assert r.status_code == 200, r.text
    return r.json()["calibration_workflow"]


@pytest.mark.slow
def test_a_scaled_value_is_not_scaled_again_after_phlynx(client, requires_simulation, tmp_path):
    """#708: PhLynx returns the values the workflow's steps set. Update it brings back only
    those changed in PhLynx, so a step scaling the inherited value gives what it gave."""
    work, params = _scaled_study(client, tmp_path)

    def scaled_k():
        _calibrate(client)
        target = client.post("/api/workflow/view", json={"view": "target"})
        assert target.status_code == 200, target.text
        return target.json()["model_id"], {
            c["model_name"]: c["value"] for c in target.json()["workflow_view"]["calibrated"]}["k_C"]

    start = params.read_bytes()
    model_id, first = scaled_k()
    assert first == pytest.approx(5.0)
    sent = client.post("/api/phlynx/send", json={"model_id": model_id, "source": "as_imported"})
    assert sent.status_code == 200, sent.text
    omex = base64.b64decode(sent.json()["base64"])

    offered = _import(client, _returned_by_phlynx(omex), work)
    assert offered["origin"]["changed"] is False
    update = {"archive_workflow": offered["path"], "working_dir": str(work)}
    assert client.post("/api/workflow/update_from_archive", json=update).json()["written"] == []
    assert params.read_bytes() == start
    assert scaled_k()[1] == pytest.approx(first)

    # a value changed in PhLynx is brought back, alone
    offered = _import(client, _returned_by_phlynx(omex, {("A", "p"): 2.5}), work)
    assert offered["origin"]["changed"] is True
    update["archive_workflow"] = offered["path"]
    assert client.post("/api/workflow/update_from_archive",
                       json=update).json()["written"] == [str(params)]
    after = {n: float(r["value"]) for n, r in _rows(params).items()}
    assert after == {"A/p": 2.5, "C/k": 1.0}
    assert scaled_k()[1] == pytest.approx(first)

    # one changed there that a step scales is named, not written: the step would scale it again
    offered = _import(client, _returned_by_phlynx(omex, {("A", "p"): 2.5, ("C", "k"): 6}), work)
    assert offered["origin"]["changed"] is False
    (held,) = offered["origin"]["held"]
    assert (held["name"], float(held["value"]), held["steps"]) == ("C/k", 6.0, ["scale-k"])
    assert {n: float(r["value"]) for n, r in _rows(params).items()} == after


@pytest.mark.slow
def test_an_exported_workflow_records_the_defaults_phlynx_fills_in(
        client, requires_simulation, tmp_path):
    """With no values from a run, PhLynx opens the target's own, completed with its modules'
    defaults: returned unedited, they are not written into the parameters file."""
    work, params = _scaled_study(client, tmp_path)
    start = params.read_bytes()
    r = client.get("/api/workflow/export.omex", params={"output_dir": str(work)})
    assert r.status_code == 200, r.text
    back = _returned_by_phlynx(r.content)
    with zipfile.ZipFile(io.BytesIO(back)) as zf:
        assert "q" in json.loads(zf.read("workflow/" + json.loads(zf.read(
            "workflow/calibration_workflow.json"))["target"]["parameters"]))["C"]
    assert _import(client, back, work)["origin"]["changed"] is False
    assert params.read_bytes() == start
