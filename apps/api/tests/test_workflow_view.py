"""The Workflow view: which step a panel's run is, independent workflows of one working dir,
and deleting and reordering a workflow's steps (``study_workflow``, ``/api/workflow/...``).

A panel's run changes the workflow's latest step of its kind unless the user chose a new
step (or a new workflow) in the Workflow view, or has a step of another kind open (then only
one that starts from it); a run that changes a step runs it and the
steps that take from it.
"""

from __future__ import annotations

import json

import pytest

import study_workflow
from test_study_workflow import (  # noqa: F401  (fake_runs is a fixture)
    NEW_STEP,
    _calibrate,
    _reduce,
    _run,
    _setup,
    _steps,
    _steps_profile,
    _workflow,
    _workflow_dir,
    fake_runs,
)


# -- which step a run is --------------------------------------------------------------------

def test_running_the_calibration_again_changes_its_step(client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work, start_from="current")["state"] == "done"
    status = _calibrate(client, model_id, work, start_from="current", num_calls_to_function=70)
    assert status["state"] == "done", status["lines"]

    steps = _steps(work)
    # the one calibration, changed; its new start point above it, the unused old one gone
    assert list(steps) == ["sliders-2", "calibration-1"]
    assert steps["calibration-1"]["start_from"] == "sliders-2"
    assert steps["calibration-1"]["settings"]["optimiser_options"]["num_calls_to_function"] == 70
    config = fake_runs()[-1]
    assert config["run_steps"] == ["sliders-2", "calibration-1"]
    assert config["only"] is None and config["from_step"] is None
    assert any("changes step calibration-1" in line for line in status["lines"])


def test_a_new_calibration_has_to_be_asked_for(client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    assert _calibrate(client, model_id, work, workflow_target=NEW_STEP)["state"] == "done"
    assert list(_steps(work)) == ["calibration-1", "calibration-2"]
    # the default then changes the latest of them
    assert _calibrate(client, model_id, work, num_calls_to_function=9)["state"] == "done"
    steps = _steps(work)
    assert list(steps) == ["calibration-1", "calibration-2"]
    assert steps["calibration-2"]["settings"]["optimiser_options"]["num_calls_to_function"] == 9


SOBOL = {"method": "sobol", "num_samples": 32}
MCMC = {"method": "mcmc", "num_steps": 20, "num_walkers": 8}


def _from_step(client, kind, model_id, work, settings, step="calibration-1") -> dict:
    """A run of another kind from ``step``'s tab, as the page sends it."""
    return _run(client, kind, {"model_id": model_id, "settings": {
        "config_outputs_dir": str(work), **settings,
        "workflow_target": {"mode": "from_step", "step": step}}})


def test_a_uq_run_from_a_steps_tab_leaves_another_steps_uq_alone(client, fake_runs, tmp_path):
    """#826: mcmc-1 is calibration-1's; run from calibration-2's tab, UQ adds a step, and run
    again it changes the one it added."""
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    _from_step(client, "uq", model_id, work, MCMC)
    before = _steps(work)["mcmc-1"]
    assert before["result_from"] == "calibration-1"
    assert _calibrate(client, model_id, work, workflow_target=NEW_STEP)["state"] == "done"

    _from_step(client, "uq", model_id, work, MCMC, step="calibration-2")
    steps = _steps(work)
    assert steps["mcmc-1"] == before
    assert steps["mcmc-2"]["result_from"] == "calibration-2"
    _from_step(client, "uq", model_id, work, {**MCMC, "num_steps": 30}, step="calibration-2")
    steps = _steps(work)
    assert list(steps) == ["calibration-1", "mcmc-1", "calibration-2", "mcmc-2"]
    assert steps["mcmc-1"] == before
    assert steps["mcmc-2"]["settings"]["UQ_options"]["num_steps"] == 30


def test_a_sobol_run_from_a_steps_tab_changes_only_one_on_the_same_files(
        client, fake_runs, tmp_path):
    """A Sobol step names no step it starts from: its files say whose it is."""
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    for _ in range(2):
        _from_step(client, "sensitivity", model_id, work, SOBOL)
        assert list(_steps(work)) == ["calibration-1", "sobol-1"]

    path = _workflow_dir(work) / "calibration_workflow.json"
    raw = json.loads(path.read_text())
    own = json.loads((path.parent / raw["steps"][1]["obs_data"]).read_text())
    own["data_items"][0]["value"] = 123.0
    (path.parent / "own_obs_data.json").write_text(json.dumps(own))
    raw["steps"][1]["obs_data"] = "own_obs_data.json"
    path.write_text(json.dumps(raw))
    _from_step(client, "sensitivity", model_id, work, SOBOL)
    steps = _steps(work)
    assert list(steps) == ["calibration-1", "sobol-1", "sobol-2"]
    assert steps["sobol-1"]["obs_data"] == "own_obs_data.json"


def test_a_calibration_from_an_analysis_tab_leaves_the_one_above_it(client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    _from_step(client, "sensitivity", model_id, work, SOBOL)
    before = _steps(work)["calibration-1"]
    for _ in range(2):
        _calibrate(client, model_id, work, num_calls_to_function=70,
                   workflow_target={"mode": "from_step", "step": "sobol-1"})
        steps = _steps(work)
        assert list(steps) == ["calibration-1", "sobol-1", "calibration-2"]
        assert steps["calibration-1"] == before


def test_a_laplace_run_from_a_profile_steps_tab_changes_the_one_it_added(
        client, fake_runs, tmp_path, monkeypatch):
    """On one tab in the app: both take their point from the calibration, not from each other."""
    _steps_profile(monkeypatch, True)
    work = tmp_path / "w"
    model_id = _setup(client)
    laplace = {"method": "laplace", "ia_options": {"method": "laplace"}}
    profile = {"method": "laplace", "ia_options": {"method": "profile_likelihood", "num_points": 3}}
    assert _calibrate(client, model_id, work)["state"] == "done"
    _from_step(client, "uq", model_id, work, laplace)
    before = _steps(work)["laplace-1"]
    assert _calibrate(client, model_id, work, workflow_target=NEW_STEP)["state"] == "done"
    _from_step(client, "uq", model_id, work, profile, step="calibration-2")
    assert _steps(work)["profile-likelihood-1"]["result_from"] == "calibration-2"
    for _ in range(2):
        _from_step(client, "uq", model_id, work, laplace, step="profile-likelihood-1")
        steps = _steps(work)
        assert list(steps) == ["calibration-1", "laplace-1", "calibration-2",
                               "profile-likelihood-1", "laplace-2"]
        assert steps["laplace-1"] == before
        assert steps["laplace-2"]["result_from"] == "calibration-2"


@pytest.mark.parametrize("ia, label", [
    ({"method": "laplace"}, "laplace"),
    ({"method": "profile_likelihood", "num_points": 3}, "profile-likelihood")])
def test_an_identifiability_run_from_a_reductions_tab_leaves_the_one_above_alone(
        client, fake_runs, tmp_path, monkeypatch, ia, label):
    """The one tab with the Run of another kind (Reduce and Run): a reduction gives no point,
    so the step its Run added is the one below it on this run's files."""
    _steps_profile(monkeypatch, True)
    work = tmp_path / "w"
    model_id = _setup(client)
    options = {"method": "laplace", "ia_options": ia}
    assert _calibrate(client, model_id, work)["state"] == "done"
    _from_step(client, "uq", model_id, work, options)
    before = _steps(work)[f"{label}-1"]
    _reduce(client, model_id, work)
    expected = [*_steps(work), f"{label}-2"]

    def marked() -> str | None:
        """The step the chart marks as the one the next Run from reduction-1's tab changes."""
        got = client.get("/api/workflow/step/next", params={
            "step_id": "reduction-1", "model_id": model_id,
            "flavour": "laplace" if label == "laplace" else "identifiability"})
        assert got.status_code == 200, got.text
        return got.json()["step"]

    for marks in (None, f"{label}-2"):
        assert marked() == marks
        _from_step(client, "uq", model_id, work, options, step="reduction-1")
        steps = _steps(work)
        assert list(steps) == expected
        assert steps[f"{label}-1"] == before
        assert steps[f"{label}-2"]["result_from"] == "calibration-1"
        # on the reduction's model, its Sobol step's, not the workflow's target by default
        assert steps[f"{label}-2"]["model"] == steps["sobol-1"]["model"]


def test_a_uq_run_that_calibrates_first_adds_its_two_steps_once(client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    for _ in range(2):
        _from_step(client, "uq", model_id, work, {**MCMC, "run_calibration_first": True})
        assert list(_steps(work)) == ["calibration-1", "calibration-2", "mcmc-1"]


def test_a_calibration_from_its_start_points_tab_changes_that_calibration(
        client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work, start_from="current")["state"] == "done"
    assert list(_steps(work)) == ["sliders-1", "calibration-1"]
    _calibrate(client, model_id, work, num_calls_to_function=70,
               workflow_target={"mode": "from_step", "step": "sliders-1"})
    steps = _steps(work)
    assert [i for i in steps if i.startswith("calibration")] == ["calibration-1"]
    assert steps["calibration-1"]["settings"]["optimiser_options"]["num_calls_to_function"] == 70


def test_a_run_from_a_step_the_workflow_lacks_is_refused(client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    r = client.post("/api/sensitivity/run", json={"model_id": model_id, "settings": {
        "config_outputs_dir": str(work), **SOBOL,
        "workflow_target": {"mode": "from_step", "step": "gone"}}})
    assert r.status_code == 422 and "has no step 'gone'" in r.json()["detail"]


def test_two_calibrations_of_one_parameter_are_a_problem_the_view_shows(
        client, fake_runs, tmp_path):
    """Two steps calibrating the same parameter of the target, neither taking from the
    other. CA finds it (its message names the parameter and the steps): a CA with the
    combine step (CA #685) runs either step alone and refuses a run that merges the target
    until a combine step joins them (its plan's target_overlap); an older CA warns that the
    later replaces the earlier. The view shows CA's message either way, and CUFLynx does
    not check it again."""
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    assert client.get("/api/workflow").json()["problems"] == []
    assert _calibrate(client, model_id, work, workflow_target=NEW_STEP)["state"] == "done"
    described = client.get("/api/workflow").json()
    assert not described.get("plan_error")
    assert len(described["problems"]) == 1
    message = described["problems"][0]
    assert "calibration-1" in message and "calibration-2" in message
    if "combine" in described["step_kinds"]:
        # CA's warning carries the plan's target_overlap, so the view shows it once
        assert described["plan"]["target_overlap"] in message


def test_changing_a_calibration_reruns_the_steps_that_take_from_it(
        client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    _run(client, "sensitivity", {"model_id": model_id, "settings": {
        "config_outputs_dir": str(work), "method": "sobol", "num_samples": 32}})
    _run(client, "uq", {"model_id": model_id, "settings": {
        "config_outputs_dir": str(work), "method": "mcmc", "num_steps": 20, "num_walkers": 8}})
    assert _steps(work)["mcmc-1"]["result_from"] == "calibration-1"

    assert _calibrate(client, model_id, work)["state"] == "done"
    # the sobol step does not take from the calibration, so it does not run again
    assert fake_runs()[-1]["run_steps"] == ["calibration-1", "mcmc-1"]


def test_a_calibration_changed_to_start_from_its_own_best_fit(client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    assert _calibrate(client, model_id, work, start_from="best_fit")["state"] == "done"

    steps = _steps(work)
    assert list(steps) == ["best-fit-1", "calibration-1"]
    assert steps["calibration-1"]["start_from"] == "best-fit-1"
    assert "best fit of step calibration-1 before this run changed it" in \
        steps["best-fit-1"]["set"][0]["reason"]


def test_a_calibration_made_first_says_for_which_step_and_is_changed_with_it(
        client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    uq = {"config_outputs_dir": str(work), "method": "mcmc", "num_steps": 20,
          "num_walkers": 8, "run_calibration_first": True}
    _run(client, "uq", {"model_id": model_id, "settings": uq})
    steps = _steps(work)
    assert steps["calibration-1"]["description"] == "calibrated first for step mcmc-1"
    _run(client, "uq", {"model_id": model_id, "settings": {**uq, "num_calls_to_function": 9}})
    # the same two steps, changed: no second calibration left behind
    assert list(_steps(work)) == ["calibration-1", "mcmc-1"]


def test_changing_a_step_never_replaces_the_users_own_calibration(client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    uq = {"config_outputs_dir": str(work), "method": "mcmc", "num_steps": 20, "num_walkers": 8}
    _run(client, "uq", {"model_id": model_id, "settings": uq})
    assert _steps(work)["mcmc-1"]["result_from"] == "calibration-1"
    # now with a fresh calibration first: a new one, the user's calibration-1 untouched
    _run(client, "uq", {"model_id": model_id, "settings": {**uq, "run_calibration_first": True}})
    steps = _steps(work)
    assert steps["mcmc-1"]["result_from"] == "calibration-2"
    assert "description" not in steps["calibration-1"]
    assert steps["calibration-1"]["settings"]["param_id_method"] == "CMA-ES"


def test_a_chosen_step_of_another_kind_is_refused(client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    r = client.post("/api/sensitivity/run", json={"model_id": model_id, "settings": {
        "config_outputs_dir": str(work), "method": "sobol",
        "workflow_target": {"mode": "edit", "step": "calibration-1"}}})
    assert r.status_code == 422
    assert "calibration step" in r.json()["detail"]
    assert list(_steps(work)) == ["calibration-1"]


def test_the_workflow_target_never_reaches_cas_options(client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    _run(client, "sensitivity", {"model_id": model_id, "settings": {
        "config_outputs_dir": str(work), "method": "sobol", "workflow_target": NEW_STEP}})
    assert "workflow_target" not in _steps(work)["sobol-1"]["settings"]["sa_options"]


FAKE_EMULATION_RUNNER = """
import json, sys
from pathlib import Path
cfg = json.loads(Path(sys.argv[1]).read_text())
step = cfg["study_step"]
d = Path(step["step_dir"])
bundle = d / "emulator"
bundle.mkdir(parents=True, exist_ok=True)
(bundle / "emulator_metadata.json").write_text(json.dumps({"model": "RBF", "features": []}))
(bundle / "training_data.npz").write_bytes(b"")   # CA saves the design beside it
(d / "step_result.json").write_text(json.dumps({
    "step": step["step"], "kind": "emulation", "status": "done", "emulator_dir": str(bundle)}))
print(cfg["markers"]["done"], flush=True)
"""


def test_training_a_surrogate_is_an_emulation_step_and_its_emulator_is_found(
        client, study_workflow_on, tmp_path):
    import emulator as emulator_mod

    script = tmp_path / "fake_emulation_runner.py"
    script.write_text(FAKE_EMULATION_RUNNER)
    emulator_mod.emulator.study_runner_path = str(script)
    work = tmp_path / "w"
    model_id = _setup(client)
    r = client.post("/api/emulator/train", json={"model_id": model_id, "settings": {
        "config_outputs_dir": str(work), "num_train_samples": 16}})
    assert r.status_code == 200, r.text
    job = r.json()["job_id"]
    import time
    for _ in range(300):
        s = client.get(f"/api/emulator/{job}/status").json()
        if s["state"] != "running":
            break
        time.sleep(0.05)
    assert s["state"] == "done", s
    (step,) = _steps(work).values()
    assert step["id"] == "surrogate-1" and step["kind"] == "emulation"
    assert step["settings"]["emulator_settings"]["num_train_samples"] == 16
    assert "emulator_dir" not in step["settings"]["emulator_settings"]
    # the Surrogate tab reads the step's emulator
    bundle = str(work / "workflow" / "study" / "output" / "surrogate-1" / "emulator")
    info = client.get("/api/emulator/info", params={
        "model_id": model_id, "config_outputs_dir": str(work)}).json()
    assert info["emulator_dir"] == bundle
    assert bundle in [row["dir"] for row in info["choices"]]


# -- independent workflows ------------------------------------------------------------------

def test_a_new_workflow_is_its_own_directory_and_both_are_listed(client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    status = _calibrate(client, model_id, work, workflow_target={"mode": "new_workflow"})
    assert status["state"] == "done"

    assert _workflow_dir(work) == work / "workflow" / "study-2"
    assert [s["id"] for s in _workflow(work)["steps"]] == ["calibration-1"]
    assert fake_runs()[-1]["workflow_output_dir"] == str(work / "workflow" / "study-2" / "output")
    listed = client.get("/api/workflow/list", params={"config_outputs_dir": str(work)}).json()
    assert [w["name"] for w in listed["workflows"]] == ["study-2", "study"]
    assert listed["workflows"][1]["steps"] == [{"id": "calibration-1", "kind": "calibration"}]

    # a run naming the first workflow goes to it, and changes its calibration
    first = str(work / "workflow" / "study" / "calibration_workflow.json")
    assert _calibrate(client, model_id, work, workflow_target={"workflow": first})[
        "state"] == "done"
    assert fake_runs()[-1]["workflow"] == first


def test_an_older_single_file_workflow_is_still_listed(tmp_path):
    (tmp_path / "workflow").mkdir()
    (tmp_path / "workflow" / "calibration_workflow.json").write_text(json.dumps(
        {"workflow_name": "study", "steps": [{"id": "calibration-1"}]}))
    (tmp_path / "workflow" / "calibration_workflow_old.json").write_text(json.dumps(
        {"workflow_name": "old", "steps": []}))
    names = {w["name"] for w in study_workflow.list_workflows(str(tmp_path))}
    assert names == {"study", "old"}
    path = str(tmp_path / "workflow" / "calibration_workflow.json")
    assert study_workflow.working_dir_of(path) == str(tmp_path)
    assert study_workflow.working_dir_of(str(tmp_path / "elsewhere.json")) is None


# -- deleting and moving steps --------------------------------------------------------------

def _raw(*steps):
    return {"workflow_name": "w", "steps": list(steps)}


def test_deleting_a_step_leaves_what_took_values_from_it_on_the_models_own(
        study_workflow_on):
    """Only the clicked step goes: the steps taking values from it stay, without those
    values, and nothing is reconnected to a step further up."""
    raw = _raw({"id": "sliders-1", "kind": "set", "set": []},
               {"id": "calibration-1", "start_from": "sliders-1"},
               {"id": "mcmc-1", "kind": "uq", "result_from": "calibration-1"},
               {"id": "calibration-2", "fixed_from": ["calibration-1", "sliders-1"]})
    plan = study_workflow.delete_plan(raw, "calibration-1")
    assert plan == {"deleted": ["calibration-1"], "dropped": [
        {"step": "mcmc-1", "key": "result_from", "from": "calibration-1"},
        {"step": "calibration-2", "key": "fixed_from", "from": "calibration-1"}]}


def test_a_step_that_cannot_be_without_its_source_goes_too(study_workflow_on):
    raw = _raw({"id": "calibration-1"},
               {"id": "sobol-1", "kind": "sensitivity", "result_from": "calibration-1"},
               {"id": "reduce-1", "kind": "reduction", "sensitivity_from": "sobol-1"},
               {"id": "calibration-2", "params_for_id_from": "reduce-1"},
               {"id": "laplace-1", "kind": "uq", "result_from": "calibration-2"})
    plan = study_workflow.delete_plan(raw, "sobol-1")
    # a reduction reads its sensitivity step, a calibration its reduction's parameters; the
    # uq step only takes values and stays
    assert plan["deleted"] == ["sobol-1", "reduce-1", "calibration-2"]
    assert plan["dropped"] == [{"step": "laplace-1", "key": "result_from",
                                "from": "calibration-2"}]


def test_a_figure_goes_with_any_step_it_reads(study_workflow_on):
    """Its function takes exactly its inputs, so it cannot be drawn without one of them."""
    raw = _raw({"id": "calibration-1"}, {"id": "calibration-2"},
               {"id": "fits", "kind": "figure", "function": "f.py:draw", "inputs": {
                   "a": {"best_fit": "calibration-1"}, "b": {"values": "calibration-1"},
                   "c": {"best_fit": "calibration-2"}}})
    assert study_workflow.delete_plan(raw, "calibration-1") == {
        "deleted": ["calibration-1", "fits"], "dropped": []}
    assert study_workflow.delete_plan(raw, "fits") == {"deleted": ["fits"], "dropped": []}
    assert study_workflow.descendants(raw, "calibration-2") == {"fits"}


def test_a_combine_step_goes_only_with_its_last_input(study_workflow_on):
    raw = _raw({"id": "calibration-1"}, {"id": "calibration-2"},
               {"id": "best-1", "kind": "combine",
                "combine_from": ["calibration-1", "calibration-2"]})
    assert study_workflow.delete_plan(raw, "calibration-1") == {
        "deleted": ["calibration-1"],
        "dropped": [{"step": "best-1", "key": "combine_from", "from": "calibration-1"}]}
    raw["steps"][2]["combine_from"] = ["calibration-1"]
    assert study_workflow.delete_plan(raw, "calibration-1")["deleted"] == [
        "calibration-1", "best-1"]


def test_delete_waits_for_confirm_when_values_revert(study_workflow_on, tmp_path, monkeypatch):
    """A set entry scaling the deleted step's value scales the model's own instead."""
    path = tmp_path / "calibration_workflow.json"
    path.write_text(json.dumps(_raw(
        {"id": "calibration-1"},
        {"id": "sliders-1", "kind": "set", "set": [
            {"parameter": "p", "scale": 2, "of": "calibration-1", "reason": "r"}]})))
    checked = []
    monkeypatch.setattr(study_workflow, "_checked", lambda raw, _p: checked.append(raw))
    result = study_workflow.delete_step(str(path), "calibration-1")
    assert result["applied"] is False and not checked
    assert [s["id"] for s in json.loads(path.read_text())["steps"]] == [
        "calibration-1", "sliders-1"]
    assert study_workflow.delete_step(str(path), "calibration-1", confirm=True)["applied"]
    assert json.loads(path.read_text())["steps"] == [{"id": "sliders-1", "kind": "set", "set": [
        {"parameter": "p", "scale": 2, "of": "inherited", "reason": "r"}]}]


def test_a_move_above_a_step_it_takes_from_is_refused(tmp_path):
    path = tmp_path / "calibration_workflow.json"
    path.write_text(json.dumps(_raw({"id": "calibration-1"},
                                    {"id": "mcmc-1", "kind": "uq",
                                     "result_from": "calibration-1"})))
    with pytest.raises(study_workflow.StudyWorkflowError, match="takes from"):
        study_workflow.move_step(str(path), "mcmc-1", 0)
    assert [s["id"] for s in json.loads(path.read_text())["steps"]] == [
        "calibration-1", "mcmc-1"]


def test_references_reads_every_key():
    step = {"id": "x", "result_from": "a", "fixed_from": ["b", {"step": "c"}],
            "priors_from": [{"step": "d", "kind": "mvnormal"}],
            "set": [{"parameter": "p", "scale": 2, "of": "e"}]}
    assert study_workflow.references(step) == [
        ("result_from", "a"), ("fixed_from", "b"), ("fixed_from", "c"), ("priors_from", "d"),
        ("scale_from", "e")]


@pytest.fixture
def described(monkeypatch):
    """Describing the workflow plans it, and CA reads a CellML target's constants with
    libCellML (the integration tier has it)."""
    pytest.importorskip("libcellml")


def test_a_run_from_a_step_opened_as_the_study_changes_that_step(
        client, fake_runs, described, tmp_path):
    """A block clicked in the workflow loads the step as the study (a packed copy of its model);
    a run from it names the workflow's own target, so it changes the step in the same
    workflow rather than starting study-2 for a model it has not seen."""
    import workflow_manager

    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    # the fake runner records only status; CA's view also reads the step's values
    step_dir = work / "workflow" / "study" / "output" / "calibration-1"
    (step_dir / "step_result.json").write_text(json.dumps({
        "step": "calibration-1", "kind": "calibration", "status": "done",
        "calibrated": [], "fixed": [], "finished": "2026-11-18T12:00:00",
        "param_id_output_dir": str(step_dir / "param_id" / "CMA-ES_case")}))
    r = client.post("/api/workflow/view", json={"view": "calibration-1",
                                                "config_outputs_dir": str(work)})
    assert r.status_code == 200, r.text
    opened = r.json()["model_id"]
    assert opened != model_id
    status = _run(client, "calibration", {"model_id": opened, "settings": {
        "config_outputs_dir": str(work), "param_id_method": "CMA-ES",
        "num_calls_to_function": 33}})
    assert status["state"] == "done", status
    listed = client.get("/api/workflow/list", params={"config_outputs_dir": str(work)}).json()
    assert [w["name"] for w in listed["workflows"]] == ["study"]
    steps = _steps(work)
    assert list(steps) == ["calibration-1"]
    assert steps["calibration-1"]["settings"]["optimiser_options"]["num_calls_to_function"] == 33
    assert workflow_manager.workflow.loaded


def test_a_step_whose_obs_data_is_not_json_names_the_file(
        client, fake_runs, described, tmp_path):
    """Opening a step, or the editor's variables for it, whose obs_data is cut short names the
    file and the step, not only Python's parse error (#783)."""
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    folder = work / "workflow" / "study"
    # the fake runner records only status; CA's view also reads the step's values
    (folder / "output" / "calibration-1" / "step_result.json").write_text(json.dumps({
        "step": "calibration-1", "kind": "calibration", "status": "done",
        "calibrated": [], "fixed": [], "finished": "2026-11-18T12:00:00"}))
    named = json.loads((folder / "calibration_workflow.json").read_text())["steps"][0]["obs_data"]
    (folder / named).write_text("{\n")
    detail = f'step "calibration-1": its obs_data {named} is not valid JSON: Expecting property'
    r = client.post("/api/workflow/view", json={"view": "calibration-1",
                                                "config_outputs_dir": str(work)})
    assert r.status_code == 422 and r.json()["detail"].startswith(detail), r.text
    r = client.get("/api/workflow/step_variables", params={"step_id": "calibration-1"})
    assert r.status_code == 422 and r.json()["detail"].startswith(detail), r.text


def test_the_target_view_names_a_step_obs_data_that_is_not_json(
        client, fake_runs, described, tmp_path):
    """circulatory_autogen reads the steps' obs_data to build the target view: "target" is
    no step, so the error still names the broken file and its step (#783)."""
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    folder = work / "workflow" / "study"
    (folder / "output" / "calibration-1" / "step_result.json").write_text(json.dumps({
        "step": "calibration-1", "kind": "calibration", "status": "done",
        "calibrated": [], "fixed": [], "finished": "2026-11-18T12:00:00"}))
    named = json.loads((folder / "calibration_workflow.json").read_text())["steps"][0]["obs_data"]
    (folder / named).write_text("{\n")
    r = client.post("/api/workflow/view", json={"view": "target",
                                                "config_outputs_dir": str(work)})
    detail = f'step "calibration-1": its obs_data {named} is not valid JSON: Expecting property'
    assert r.status_code == 422 and r.json()["detail"].startswith(detail), r.text


def test_a_view_opened_for_a_new_step_has_its_model_only(
        client, fake_runs, described, tmp_path):
    """A model box's Calibrate opens a step's model as the study without that step's
    obs_data and params_for_id: a new step brings its own."""
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    step_dir = work / "workflow" / "study" / "output" / "calibration-1"
    (step_dir / "step_result.json").write_text(json.dumps({
        "step": "calibration-1", "kind": "calibration", "status": "done",
        "calibrated": [], "fixed": [], "finished": "2026-11-18T12:00:00",
        "param_id_output_dir": str(step_dir / "param_id" / "CMA-ES_case")}))
    whole = client.post("/api/workflow/view", json={"view": "calibration-1",
                                                    "config_outputs_dir": str(work)}).json()
    assert whole["obs_data"] and whole["params_for_id"]
    r = client.post("/api/workflow/view", json={"view": "calibration-1", "inputs": False,
                                                "config_outputs_dir": str(work)})
    assert r.status_code == 200, r.text
    assert r.json()["model_id"] and not r.json()["obs_data"] and not r.json()["params_for_id"]


def test_a_step_opened_as_the_study_keeps_its_file_names_and_is_named_by_its_model(tmp_path):
    import main

    obs = tmp_path / "krapivinsky1998_obs_data.json"
    obs.write_text("{}")
    params = tmp_path / "krapivinsky1998_params_for_id.json"
    params.write_text("{}")
    view = {"obs_data_path": str(obs), "params_for_id_path": str(params),
            "model": {"module_type": "i_K1", "version": "v1", "parameterisation": "krapivinsky1998"}}
    (o, p) = main._view_inputs(view, "kir")
    assert o[0] == "krapivinsky1998_obs_data.json" and p[0] == "krapivinsky1998_params_for_id.json"
    assert main._view_model_name(view, "kir") == "kir: i_K1 · krapivinsky1998"
    # a name that does not say which file it is gets the step's prefix, as the importer
    # tells an archive's files apart by name
    data = tmp_path / "targets.json"
    data.write_text("{}")
    (o, _) = main._view_inputs({"obs_data_path": str(data)}, "kir")
    assert o[0] == "kir_obs_data.json"
    assert main._view_model_name({"model": {"cellml_model_path": "../m/LV.cellml"}}, "c-1") == "c-1: LV.cellml"


def test_renaming_a_step_renames_its_references_and_keeps_its_results(
        client, fake_runs, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work, start_from="current")["state"] == "done"
    _run(client, "uq", {"model_id": model_id, "settings": {
        "config_outputs_dir": str(work), "method": "mcmc", "num_steps": 20, "num_walkers": 8}})
    path = str(_workflow_dir(work) / "calibration_workflow.json")
    run = work / "workflow" / "study" / "output"
    assert (run / "calibration-1" / "step_result.json").is_file()

    study_workflow.rename_step(path, "calibration-1", "fit_lv", str(run))
    steps = _steps(work)
    assert list(steps) == ["sliders-1", "fit_lv", "mcmc-1"]
    assert steps["mcmc-1"]["result_from"] == "fit_lv"       # the reference follows
    assert steps["fit_lv"]["start_from"] == "sliders-1"
    # CA finds a step's results by its id: the folder moves with it
    assert (run / "fit_lv" / "step_result.json").is_file()
    assert not (run / "calibration-1").exists()

    # a figure's inputs follow too: CA refuses a figure reading a step the workflow lacks
    with open(path) as f:
        raw = json.load(f)
    (_workflow_dir(work) / "fig.py").write_text("def draw(fit, out_dir):\n    pass\n")
    raw["steps"].append({"id": "fig", "kind": "figure", "function": "fig.py:draw",
                         "inputs": {"fit": {"values": "fit_lv"}}})
    with open(path, "w") as f:
        json.dump(raw, f)
    study_workflow.rename_step(path, "fit_lv", "fit", str(run))
    assert _steps(work)["fig"]["inputs"] == {"fit": {"values": "fit"}}
    study_workflow.rename_step(path, "fit", "fit_lv", str(run))

    for bad, why in (("mcmc-1", "already called"), ("MCMC-1", "already called"),
                     ("has space", "cannot name a step"), ("", "cannot name a step")):
        with pytest.raises(study_workflow.StudyWorkflowError, match=why):
            study_workflow.rename_step(path, "fit_lv", bad, str(run))
    assert list(_steps(work)) == ["sliders-1", "fit_lv", "mcmc-1", "fig"]


def test_the_delete_route_asks_before_values_revert_and_moves_reorder(
        client, fake_runs, described, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    _run(client, "sensitivity", {"model_id": model_id, "settings": {
        "config_outputs_dir": str(work), "method": "sobol", "num_samples": 32}})
    _run(client, "uq", {"model_id": model_id, "settings": {
        "config_outputs_dir": str(work), "method": "mcmc", "num_steps": 20, "num_walkers": 8}})

    r = client.post("/api/workflow/step/delete", json={"step": "calibration-1"})
    assert r.status_code == 200, r.text
    assert r.json()["applied"] is False
    assert r.json()["deleted"] == ["calibration-1"]
    # the uq step stays, without the values; the fake run recorded none to name
    assert r.json()["dropped"] == [{"step": "mcmc-1", "key": "result_from",
                                    "from": "calibration-1", "parameters": []}]
    assert list(_steps(work)) == ["calibration-1", "sobol-1", "mcmc-1"]

    r = client.post("/api/workflow/step/move", json={"step": "sobol-1", "index": 2})
    assert r.status_code == 200, r.text
    assert list(_steps(work)) == ["calibration-1", "mcmc-1", "sobol-1"]
    r = client.post("/api/workflow/step/move", json={"step": "mcmc-1", "index": 0})
    assert r.status_code == 422 and "takes from" in r.json()["detail"]

    r = client.post("/api/workflow/step/delete", json={"step": "calibration-1",
                                                      "confirm": True})
    assert r.status_code == 200 and r.json()["applied"] is True
    assert list(_steps(work)) == ["mcmc-1", "sobol-1"]
    assert "result_from" not in _steps(work)["mcmc-1"]
    assert [s["id"] for s in r.json()["workflow"]["workflow"]["steps"]] == ["mcmc-1", "sobol-1"]
    # the results stay where CA wrote them
    assert (work / "workflow" / "study" / "output" / "calibration-1").is_dir()


def test_a_pasted_step_goes_right_below_with_its_own_data_files(tmp_path, monkeypatch):
    import workflow_layout  # noqa: PLC0415

    monkeypatch.setattr(study_workflow, "_checked", lambda raw, _p: None)  # CA's parse
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "fit_obs_data.json").write_text('{"data_items": []}')
    (tmp_path / "shared_params.json").write_text("[]")
    path = tmp_path / "calibration_workflow.json"
    path.write_text(json.dumps(_raw(
        {"id": "fit", "model": "m.cellml", "obs_data": "data/fit_obs_data.json",
         "params_for_id": "shared_params.json", "start_from": "sliders-1"},
        {"id": "mcmc-1", "kind": "uq", "result_from": "fit"},
        {"id": "fit-copy"})))

    new = study_workflow.copy_step(str(path), "fit")
    workflow_layout.place_below(str(path), "fit", new)

    assert new == "fit-copy2"
    steps = json.loads(path.read_text())["steps"]
    assert [s["id"] for s in steps] == ["fit", "fit-copy2", "mcmc-1", "fit-copy"]
    pasted = steps[1]
    # the same model and sources; its own copies of the data files
    assert pasted["model"] == "m.cellml" and pasted["start_from"] == "sliders-1"
    assert pasted["obs_data"] == "data/fit-copy2_obs_data.json"
    assert pasted["params_for_id"] == "data/fit-copy2_shared_params.json"
    assert (tmp_path / pasted["obs_data"]).read_text() == '{"data_items": []}'
    assert (tmp_path / "data" / "fit_obs_data.json").is_file()
    # what took from the original still does
    assert steps[2]["result_from"] == "fit"
    # the original's column, between its row (0) and the next box's (2)
    assert workflow_layout.read(str(path))["positions"]["fit-copy2"] == {"col": 0, "row": 1.0}


def test_the_copy_route_pastes_a_step_ca_accepts(client, fake_runs, described, tmp_path):
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    r = client.post("/api/workflow/step/copy", json={"step": "calibration-1"})
    assert r.status_code == 200, r.text
    assert r.json()["copied"] == "calibration-1-copy"
    assert list(_steps(work)) == ["calibration-1", "calibration-1-copy"]
    assert [s["id"] for s in r.json()["workflow"]["steps"]] == [
        "calibration-1", "calibration-1-copy"]
    r = client.post("/api/workflow/step/copy", json={"step": "nope"})
    assert r.status_code == 422


def test_a_steps_view_reads_its_results_where_the_run_is_now(tmp_path, monkeypatch):
    # CA's view copies the step's result and param_id_output_dir as recorded when it ran
    import main  # noqa: PLC0415

    then, now = tmp_path / "then" / "cal-1", tmp_path / "now" / "cal-1"
    case = then / "param_id" / "GA_cal-1_obs"
    view = {"view": "cal-1", "param_id_output_dir": str(case),
            "result": {"step": "cal-1", "kind": "calibration",
                       "param_id_output_dir": str(case),
                       "calibrated_model": str(then / "cal-1_calibrated.cellml")}}
    monkeypatch.setattr(main.workflow, "output_dir", str(tmp_path / "now"))
    out = main._rebased_view(view)
    assert out["param_id_output_dir"] == str(now / "param_id" / "GA_cal-1_obs")
    assert out["result"]["calibrated_model"] == str(now / "cal-1_calibrated.cellml")
    # read where it ran, or with no result, the view is CA's as it came
    monkeypatch.setattr(main.workflow, "output_dir", str(tmp_path / "then"))
    assert main._rebased_view(view) is view
    assert main._rebased_view({"view": "target"}) == {"view": "target"}
