"""A library model's parameter set written from its calibration workflow's run (Q-0783).

A workflow in a model's ``parameterisations/<set>/`` folder is that set's workflow: the workflow
description says whether the set is its result for its inputs now (libcuflynx's
``default_set_stale``), and ``POST /api/workflow/parameter_set`` writes a run as the set
(``write_default_set``). A libcuflynx without the writer offers neither.
"""

import json
import sys
from pathlib import Path

import pytest

import workflow_manager as workflow_mod
from conftest import ca_module_spellings
from test_calibration_workflow import WORKFLOW, _fake_ca, library, workflow_file  # noqa: F401 (fixtures)

STALE = ["the parameter set default has no default_calibration.json: it was not written by the workflow"]


def _ca_module():
    return next(sys.modules[s] for s in ca_module_spellings("calibration_workflow") if s in sys.modules)


def _with_default_set(monkeypatch, calls, stale=STALE, refuse=None):
    """The fake CA of test_calibration_workflow plus libcuflynx's default-set functions."""
    _fake_ca(monkeypatch, calls)
    mod = _ca_module()
    state = {"stale": list(stale)}

    def default_set_paths(path, parameterisation="default"):
        folder = Path(path).parent
        return (str(folder / f"{parameterisation}_parameters.json"),
                str(folder / f"{parameterisation}_calibration.json"))

    def default_set_stale(path, parameterisation="default", extra_input_dirs=None):
        calls.append(("stale", path, parameterisation))
        if isinstance(state["stale"], Exception):
            raise state["stale"]
        return state["stale"]

    def write_default_set(path, run_dir, parameterisation="default", module_library_dirs=None,
                          extra_input_dirs=None):
        calls.append(("write_default_set", path, run_dir, parameterisation, list(module_library_dirs or [])))
        if refuse:
            raise refuse if isinstance(refuse, Exception) else ValueError(refuse)
        state["stale"] = []
        return default_set_paths(path, parameterisation)[0]

    def read_calibration_record(path):
        return json.loads(Path(path).read_text())

    for fn in (default_set_paths, default_set_stale, write_default_set, read_calibration_record):
        monkeypatch.setattr(mod, fn.__name__, fn, raising=False)
    return state


@pytest.fixture
def set_workflow(tmp_path):
    """A workflow in a library model's parameterisations/default/ folder."""
    path = tmp_path / "models" / "cell" / "parameterisations" / "default" / "cell_calibration_workflow.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(WORKFLOW))
    return path


def _open(client, path, tmp_path):
    r = client.post("/api/workflow/load", json={"path": str(path), "config_outputs_dir": str(tmp_path / "wd")})
    assert r.status_code == 200, r.text
    return r.json()


def test_a_workflow_in_a_parameter_set_folder_says_whether_the_set_is_its_result(
        client, monkeypatch, set_workflow, tmp_path):
    calls = []
    _with_default_set(monkeypatch, calls)
    body = _open(client, set_workflow, tmp_path)
    assert body["parameter_set"] == {
        "parameterisation": "default", "stale": STALE,
        "parameters": str(set_workflow.parent / "default_parameters.json"),
        "replaces": [], "summary_only": False}
    assert ("stale", str(set_workflow), "default") in calls


def test_the_set_is_named_by_its_folder(client, monkeypatch, tmp_path):
    path = tmp_path / "cell" / "parameterisations" / "rat" / "cell_calibration_workflow.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(WORKFLOW))
    _with_default_set(monkeypatch, [])
    assert _open(client, path, tmp_path)["parameter_set"]["parameterisation"] == "rat"


def test_any_other_workflow_has_no_parameter_set(client, monkeypatch, workflow_file, tmp_path):
    calls = []
    _with_default_set(monkeypatch, calls)
    assert "parameter_set" not in _open(client, workflow_file, tmp_path)
    assert not [c for c in calls if c[0] == "stale"]


def test_a_libcuflynx_without_the_writer_offers_no_parameter_set(
        client, monkeypatch, set_workflow, tmp_path):
    _fake_ca(monkeypatch)        # no default_set_* in this libcuflynx
    assert "parameter_set" not in _open(client, set_workflow, tmp_path)
    r = client.post("/api/workflow/parameter_set")
    assert r.status_code == 422 and "no default-set writer" in r.json()["detail"]


def test_a_record_libcuflynx_cannot_read_is_the_reason(client, monkeypatch, set_workflow, tmp_path):
    state = _with_default_set(monkeypatch, [])
    state["stale"] = ValueError("default_calibration.json: 'date' is a required property")
    assert _open(client, set_workflow, tmp_path)["parameter_set"]["stale"] == [
        "default_calibration.json: 'date' is a required property"]


def test_saving_writes_the_run_as_the_set_with_the_libraries(
        client, monkeypatch, set_workflow, library, tmp_path):
    calls = []
    _with_default_set(monkeypatch, calls)
    body = _open(client, set_workflow, tmp_path)
    r = client.post("/api/workflow/parameter_set")
    assert r.status_code == 200, r.text
    assert ("write_default_set", str(set_workflow), body["output_dir"], "default", [str(library)]) in calls
    # described again: the set is now the workflow's result
    assert r.json()["parameter_set"]["stale"] == []


def test_saving_over_a_set_asks_first_and_replaces_only_when_told(
        client, monkeypatch, set_workflow, tmp_path):
    calls = []
    _with_default_set(monkeypatch, calls)
    folder = set_workflow.parent
    (folder / "default_parameters.json").write_text("{}")
    (folder / "default_calibration.json").write_text(json.dumps({"date": "2026-01-01"}))
    body = _open(client, set_workflow, tmp_path)
    assert body["parameter_set"]["replaces"] == [
        str(folder / "default_parameters.json"), str(folder / "default_calibration.json")]
    # a calibration summary written by hand records no inputs: saving loses it
    assert body["parameter_set"]["summary_only"] is True
    r = client.post("/api/workflow/parameter_set")
    assert r.status_code == 409
    assert "default_parameters.json and default_calibration.json" in r.json()["detail"]
    assert not [c for c in calls if c[0] == "write_default_set"]
    r = client.post("/api/workflow/parameter_set", json={"replace": True})
    assert r.status_code == 200, r.text
    assert [c for c in calls if c[0] == "write_default_set"]


def test_a_record_the_workflow_wrote_is_not_a_summary(client, monkeypatch, set_workflow, tmp_path):
    _with_default_set(monkeypatch, [])
    (set_workflow.parent / "default_calibration.json").write_text(json.dumps({"inputs": {}}))
    found = _open(client, set_workflow, tmp_path)["parameter_set"]
    assert found["replaces"] == [str(set_workflow.parent / "default_calibration.json")]
    assert found["summary_only"] is False


def test_libcuflynx_refusing_an_incomplete_run_is_shown_verbatim(
        client, monkeypatch, set_workflow, tmp_path):
    why = 'workflow "demo": steps rest have no current result'
    _with_default_set(monkeypatch, [], refuse=why)
    _open(client, set_workflow, tmp_path)
    r = client.post("/api/workflow/parameter_set")
    assert r.status_code == 422 and why in r.json()["detail"]


def test_a_file_the_save_cannot_write_is_named(client, monkeypatch, set_workflow, tmp_path):
    record = str(set_workflow.parent / "default_calibration.json")
    _with_default_set(monkeypatch, [], refuse=PermissionError(
        13, "cannot be written, so the parameter set was not saved (neither file changed)", record))
    _open(client, set_workflow, tmp_path)
    r = client.post("/api/workflow/parameter_set")
    assert r.status_code == 422
    assert r.json()["detail"] == f"{record}: cannot be written, so the parameter set was not saved (neither file changed)"


def test_saving_waits_for_a_running_workflow(client, monkeypatch, set_workflow, tmp_path):
    _with_default_set(monkeypatch, [])
    _open(client, set_workflow, tmp_path)
    monkeypatch.setattr(workflow_mod.WorkflowManager, "busy", property(lambda self: True))
    r = client.post("/api/workflow/parameter_set")
    assert r.status_code == 409 and "running" in r.json()["detail"]


def test_the_real_libcuflynx_reports_a_set_it_did_not_write(set_workflow):
    """Through libcuflynx's own default_set (CA #1135), where the configured libcuflynx has it."""
    try:
        workflow_mod.ca_workflow("write_default_set")
    except workflow_mod.WorkflowUnavailable:
        pytest.skip("this libcuflynx has no default-set writer (CA #1135)")
    found = workflow_mod.model_parameter_set(str(set_workflow))
    assert found["parameterisation"] == "default"
    assert found["stale"] == ["the parameter set default has no default_calibration.json: it was not written by the workflow"]


def test_moving_a_box_on_the_chart_leaves_the_set_current(set_workflow):
    """The chart's layout file, written beside the workflow, is none of the inputs a set's
    record compares (libcuflynx's workflow_inputs, CA #1135)."""
    import workflow_layout  # noqa: PLC0415
    try:
        inputs = workflow_mod.ca_workflow("workflow_inputs")
    except workflow_mod.WorkflowUnavailable:
        pytest.skip("this libcuflynx has no default-set writer (CA #1135)")
    before = inputs(str(set_workflow))
    workflow_layout.set_position(str(set_workflow), "fit_a", 2, 1.0)
    assert Path(workflow_layout.layout_path(str(set_workflow))).is_file()
    assert inputs(str(set_workflow)) == before
