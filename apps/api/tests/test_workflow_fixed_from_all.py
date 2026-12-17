"""``"fixed_from": "all"`` (CA #856): a step fixes every earlier step whose values reach the
target. CUFLynx reads it as those steps' arrows and keeps it as ``"all"`` when it writes."""
from __future__ import annotations

import json

import pytest

import study_workflow
import workflow_layout
from test_study_workflow import (  # noqa: F401  (fake_runs is a fixture)
    NEW_STEP,
    _calibrate,
    _setup,
    _steps,
    _workflow_dir,
    fake_runs,
)
from test_workflow_editor import _link

ALL = study_workflow.FIXED_FROM_ALL


def _steps_list():
    """a, a point, b, a non-value step, the "all" step, and one after it."""
    return [
        {"id": "a"},
        {"id": "pt", "kind": "set", "point": True},
        {"id": "b", "kind": "set"},
        {"id": "red", "kind": "reduction"},
        {"id": "t", "fixed_from": ALL},
        {"id": "later"},
    ]


def test_all_names_every_earlier_value_step_but_points_and_combined_inputs():
    steps = _steps_list()
    assert study_workflow.fixed_from_all(steps, "t") == ["a", "b"]
    assert study_workflow.fixed_from_all(steps, "a") == []
    # a combine step's values replace its inputs'
    combined = steps[:3] + [{"id": "c", "kind": "combine", "combine_from": ["a", "b"]}] + steps[4:]
    assert study_workflow.fixed_from_all(combined, "t") == ["c"]


def test_all_is_read_as_its_steps_and_never_as_a_step_called_all():
    steps = _steps_list()
    t = steps[4]
    assert study_workflow.references(t, steps=steps) == [("fixed_from", "a"), ("fixed_from", "b")]
    assert study_workflow.references(t) == []
    assert study_workflow.descendants({"steps": steps}, "a") == {"t"}
    assert study_workflow._order_problem(steps) is None


def test_renaming_or_deleting_a_step_leaves_all_as_all():
    step = {"id": "t", "fixed_from": ALL}
    study_workflow._replace_ref(step, "fixed_from", "a", "z")
    study_workflow._replace_ref(step, "fixed_from", "a", None)
    assert step["fixed_from"] == ALL


def test_an_arrow_drawn_into_an_all_step_keeps_all_or_lists_its_steps(monkeypatch):
    monkeypatch.setattr(workflow_layout, "fixed_parameters_supported", lambda: True)
    raw = {"steps": _steps_list()}

    def fixed(source, options):
        out = workflow_layout._with_link(raw, source, "t", "fixed_from", options)
        return next(s for s in out["steps"] if s["id"] == "t")["fixed_from"]

    # every value of a step "all" names is already fixed
    assert fixed("a", None) == ALL
    # only some of them: "all" becomes the list it names, that entry narrowed
    assert fixed("a", {"parameters": ["m/x"]}) == ["b", {"step": "a", "parameters": ["m/x"]}]
    # the tick box: off lists the steps, on writes "all"
    assert fixed("a", {"all": False}) == ["b", "a"]
    raw["steps"][4]["fixed_from"] = ["a"]
    assert fixed("b", {"all": True}) == ALL


def test_the_workflow_says_whether_this_ca_takes_all(client, fake_runs, tmp_path, monkeypatch):
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    monkeypatch.setattr(workflow_layout, "fixed_all_supported", lambda: False)
    assert client.get("/api/workflow").json()["fixed_all"] is False
    monkeypatch.setattr(workflow_layout, "fixed_all_supported", lambda: True)
    assert client.get("/api/workflow").json()["fixed_all"] is True


def test_all_is_kept_through_a_rerun_and_listed_when_one_arrow_goes(
        client, fake_runs, tmp_path):
    """With a CA that takes "all": the tick box writes it, a panel run of that step keeps it,
    removing one of its arrows lists the rest, and deleting the only step it names drops it."""
    if not workflow_layout.fixed_all_supported():
        pytest.skip('this circulatory_autogen does not take "fixed_from": "all" (CA #856)')
    work = tmp_path / "w"
    model_id = _setup(client)
    for _ in range(3):
        target = {} if not _steps_or_none(work) else {"workflow_target": NEW_STEP}
        assert _calibrate(client, model_id, work, **target)["state"] == "done"
    assert list(_steps(work)) == ["calibration-1", "calibration-2", "calibration-3"]

    r = _link(client, "calibration-1", "calibration-3", "fixed_from", options={"all": True})
    assert r.status_code == 200, r.text
    assert _steps(work)["calibration-3"]["fixed_from"] == ALL
    described = client.get("/api/workflow").json()
    assert described["fixed_all"] is True

    status = _calibrate(client, model_id, work,
                        workflow_target={"mode": "edit", "step": "calibration-3"})
    assert status["state"] == "done", status["lines"]
    assert _steps(work)["calibration-3"]["fixed_from"] == ALL

    r = client.post("/api/workflow/link/delete", json={
        "source": "calibration-1", "target": "calibration-3", "key": "fixed_from"})
    assert r.status_code == 200, r.text
    assert _steps(work)["calibration-3"]["fixed_from"] == ["calibration-2"]

    raw = json.loads((_workflow_dir(work) / study_workflow.WORKFLOW_FILE_NAME).read_text())
    raw["steps"] = [s for s in raw["steps"] if s["id"] != "calibration-1"]
    raw["steps"][-1]["fixed_from"] = ALL
    (_workflow_dir(work) / study_workflow.WORKFLOW_FILE_NAME).write_text(json.dumps(raw))
    r = client.post("/api/workflow/step/delete", json={"step": "calibration-2", "confirm": True})
    assert r.status_code == 200, r.text
    assert "fixed_from" not in _steps(work)["calibration-3"]


def _steps_or_none(work):
    try:
        return _steps(work)
    except (OSError, ValueError):
        return None
