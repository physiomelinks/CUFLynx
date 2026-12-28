"""A workflow step's tab reads and writes the step's own files (#695)."""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import shutil
import sys
import threading
import time
from pathlib import Path

import load_outputs
import pytest
import run_requests
import step_inputs
import tab_drops
import working_dir
from conftest import LV_MODEL_PATH
from test_study_workflow import _calibrate, _run, _setup, _steps, fake_runs  # noqa: F401
from test_workflow_view import described  # noqa: F401


def test_an_edited_copy_is_put_back_as_the_target_names_it():
    edited = {"data_items": [{"operands": ["mod/V", "mod__gate/m", "mod_module/S_eq", "mod__gate_module/h",
                                             "time", "globals/T", "model/x", "mod_other/x"]}],
              "protocol_info": {"params_to_change": {"mod/I": [[1.0]]}}}
    assert step_inputs.to_step(edited, edited, {}, "cell__kir") == {
        "data_items": [{"operands": ["cell__kir/V", "cell__kir__gate/m", "cell__kir/S_eq", "cell__kir__gate/h",
                                     "time", "globals/T", "model/x", "mod_other/x"]}],
        "protocol_info": {"params_to_change": {"cell__kir/I": [[1.0]]}}}


def test_a_factor_stays_a_factor_unless_its_values_were_edited():
    own = {"protocol_info": {"params_to_change": {"a/I": [[1.0]]},
                             "params_to_change_factors": {"a/g": [[2.0]], "a/h": [[3.0]]}}}
    shown = {"protocol_info": {"params_to_change": {"a/I": [[1.0]], "a/g": [[20.0]], "a/h": [[6.0]]}}}
    edited = {"protocol_info": {"params_to_change": {"a/I": [[5.0]], "a/g": [[20.0]], "a/h": [[7.0]]}}}
    assert step_inputs.to_step(edited, shown, own, None) == {
        "protocol_info": {"params_to_change": {"a/I": [[5.0]], "a/h": [[7.0]]},
                          "params_to_change_factors": {"a/g": [[2.0]]}}}


@pytest.fixture
def tab(client, fake_runs, described, tmp_path):  # noqa: F811
    """A step of the study workflow, naming files of its own, opened as the study."""
    work = tmp_path / "w"
    model_id = _setup(client)
    assert _calibrate(client, model_id, work)["state"] == "done"
    step_dir = work / "workflow" / "study" / "output" / "calibration-1"
    (step_dir / "step_result.json").write_text(json.dumps({
        "step": "calibration-1", "kind": "calibration", "status": "done",
        "calibrated": [], "fixed": [], "finished": "2026-11-18T12:00:00",
        "param_id_output_dir": str(step_dir / "param_id" / "CMA-ES_case")}))
    file = work / "workflow" / "study" / "calibration_workflow.json"
    raw = json.loads(file.read_text())
    step = raw["steps"][0]
    for role in step_inputs.ATTRS:
        own = file.parent / f"mine_{role}.json"
        own.write_bytes((file.parent / step[role]).read_bytes())
        step[role] = own.name
    file.write_text(json.dumps(raw))
    return Tab(client, work, file)


class _Clock:
    """The clock of the stored versions, run records and file times, with each :meth:`tick`
    a second later at once: a time ``t`` (now, or a file's mtime) reads as ``t`` plus every tick
    made before ``t``, so the order of everything stays the order it was done in."""

    def __init__(self):
        self.ticks: list[tuple[float, float]] = []

    def at(self, t: float) -> float:
        return t + sum(added for when, added in self.ticks if when <= t)

    def tick(self, seconds: float = 1.1):
        self.ticks.append((time.time(), seconds))
        time.sleep(0.02)                        # a file written after it has a later mtime

    def now(self) -> datetime.datetime:
        return datetime.datetime.fromtimestamp(self.at(time.time()))


@pytest.fixture
def clock(monkeypatch):
    """Stands in for waiting between steps: stored versions are dated to the second."""
    clock = _Clock()
    real_datetime, real_getmtime = datetime.datetime, os.path.getmtime

    class Datetime(real_datetime):
        @classmethod
        def now(cls, tz=None):
            return clock.now() if tz is None else real_datetime.now(tz)

    study = sys.modules[working_dir._ca("read_index").__module__]
    monkeypatch.setattr(study, "datetime", Datetime)
    monkeypatch.setattr(run_requests, "now", lambda: clock.now().isoformat())
    monkeypatch.setattr(os.path, "getmtime", lambda path: clock.at(real_getmtime(path)))
    return clock


class Tab:
    def __init__(self, client, work, file):
        self.client, self.work, self.file = client, work, file
        self.before = self.stored()
        self.open()

    def open(self, view="calibration-1", work=None):
        r = self.client.post("/api/workflow/view", json={
            "view": view, "config_outputs_dir": str(work or self.work)})
        assert r.status_code == 200, r.text
        self.reply, self.id = r.json(), r.json()["model_id"]
        return self.reply

    def stored(self):
        return sorted(p for p in (self.work / "inputs").rglob("*")
                      if p.is_file() and p.name != tab_drops.FILE)

    def own(self, role):
        return json.loads((self.file.parent / f"mine_{role}.json").read_text())

    def obs(self):
        return self.client.get("/api/obs_data/document", params={"model_id": self.id}).json()["document"]

    def save_obs(self, doc, **params):
        r = self.client.post("/api/obs_data/upload", json={"model_id": self.id, "obs_data": doc},
                             params={"filename": "x_261223.json", "working_dir": str(self.work),
                                     "for_step": True, **params})
        assert r.status_code == 200, r.text
        return r.json()

    def save_params(self, doc, **params):
        r = self.client.post(
            "/api/params_for_id/upload", data={"model_id": self.id},
            files={"file": ("p.json", json.dumps(doc), "application/json")},
            params={"filename": "p_261223.json", "working_dir": str(self.work), **params})
        assert r.status_code == 200, r.text
        return r.json()

    def run(self, step=None, **settings):
        """A calibration run from the tab; ``step``: the step whose tab it is, as the app sends
        it (``workflow_target`` ``edit``), else the workflow's default."""
        if step:
            settings["workflow_target"] = {"mode": "edit", "step": step}
        status = _run(self.client, "calibration", {"model_id": self.id, "settings": {
            "config_outputs_dir": str(self.work), "param_id_method": "CMA-ES",
            "num_calls_to_function": 33, **settings}})
        assert status["state"] == "done", status


def test_an_edit_in_the_tab_is_the_steps_file(tab):
    doc = tab.obs()
    assert doc == tab.own("obs_data")
    doc["data_items"][0]["value"] = 12.5
    saved = tab.save_obs(doc)
    assert saved["saved_path"] == str(tab.file.parent / "mine_obs_data.json")
    assert saved["filename"] == "mine_obs_data.json"
    assert tab.own("obs_data")["data_items"][0]["value"] == 12.5
    params = tab.own("params_for_id")
    params["params"][0]["max"] = 77.0
    assert tab.save_params(params, for_step=True)["filename"] == "mine_params_for_id.json"
    assert tab.own("params_for_id")["params"][0]["max"] == 77.0
    assert tab.stored() == tab.before


def test_a_run_from_the_tab_names_the_steps_files_and_stores_no_copy(tab):
    tab.run()
    step = _steps(tab.work)["calibration-1"]
    for role in step_inputs.ATTRS:
        assert (tab.file.parent / step[role]).resolve() == tab.file.parent / f"mine_{role}.json"
    assert tab.stored() == tab.before       # nor the generated model


def test_the_tab_opened_again_shows_the_edit(tab):
    doc = tab.obs()
    doc["data_items"][0]["value"] = 12.5
    tab.save_obs(doc)
    assert tab.open()["obs_data"]["data_items"][0]["value"] == 12.5


def test_an_edit_of_a_file_another_step_reads_is_the_steps_alone(tab):
    raw = json.loads(tab.file.read_text())
    raw["steps"].append({**raw["steps"][0], "id": "calibration-2"})
    tab.file.write_text(json.dumps(raw))
    tab.open()
    doc = tab.obs()
    doc["data_items"][0]["value"] = 12.5
    assert tab.save_obs(doc)["filename"] == "calibration-1_obs_data.json"
    assert tab.own("obs_data")["data_items"][0]["value"] != 12.5
    steps = json.loads(tab.file.read_text())["steps"]
    assert [s["obs_data"] for s in steps] == ["calibration-1_obs_data.json", "mine_obs_data.json"]
    assert tab.obs() == doc


def _rename(tab, old, new):
    r = tab.client.post("/api/workflow/step/rename", json={"step": old, "to": new})
    assert r.status_code == 200, r.text


def test_a_save_after_the_open_step_was_renamed_is_the_steps(tab):
    _rename(tab, "calibration-1", "human")
    doc = tab.obs()
    doc["data_items"][0]["value"] = 12.5
    assert tab.save_obs(doc)["filename"] == "mine_obs_data.json"
    assert tab.own("obs_data")["data_items"][0]["value"] == 12.5


def test_renaming_a_step_renames_its_parts_tabs_and_no_other_steps(tab):
    import main

    files = main._models[tab.id].step_files
    for step, renamed in (("fit/left", "both/left"), ("fit", "both"), ("fit-2", "fit-2")):
        files["step"] = step
        main._rename_open_step(files["workflow"], "fit", "both")
        assert files["step"] == renamed


def test_picking_an_input_names_the_steps_open_tabs_and_they_reopen_on_it(tab):
    picked = tab.own("params_for_id")
    picked["params"][0]["max"] = 777.0

    def pick(step):
        r = tab.client.post("/api/workflow/step_input", json={
            "step_id": step, "role": "params_for_id", "content": json.dumps(picked)})
        assert r.status_code == 200, r.text
        return r.json()["open_in"]

    raw = json.loads(tab.file.read_text())
    raw["steps"].append({**raw["steps"][0], "id": "calibration-2"})
    tab.file.write_text(json.dumps(raw))
    assert pick("calibration-2") == []
    assert tab.id in pick("calibration-1")
    assert tab.open()["params_for_id"]["params"][0]["max"] == 777.0


def _save_target(tab, role="obs_data"):
    r = tab.client.get("/api/workflow/step_input/save", params={"model_id": tab.id, "role": role})
    assert r.status_code == 200, r.text
    return r.json()


def test_the_editor_is_told_the_file_a_save_writes(tab):
    own = str(tab.file.parent / "mine_obs_data.json")
    assert _save_target(tab) == {"step": "calibration-1", "path": own, "mode": "overwrite"}
    assert tab.save_obs(tab.obs())["saved_path"] == own

    raw = json.loads(tab.file.read_text())
    raw["steps"].append({**raw["steps"][0], "id": "calibration-2"})
    tab.file.write_text(json.dumps(raw))
    told = _save_target(tab)
    assert told["mode"] == "new"
    assert not (tab.file.parent / "calibration-1_obs_data.json").exists()     # asking writes nothing
    assert tab.save_obs(tab.obs())["saved_path"] == told["path"]


def test_the_editor_is_told_a_stored_workflow_gets_a_new_version(tab, monkeypatch):

    monkeypatch.setattr(working_dir, "stored_version", lambda path: (tab.work, "workflows", tab.file.parent))
    assert _save_target(tab)["mode"] == "version"
    monkeypatch.setattr(working_dir, "one_copy", lambda root: str(root))
    assert _save_target(tab)["mode"] == "overwrite"


def test_a_study_that_is_no_steps_tab_has_no_step_file(tab):
    import main

    main._models[tab.id].step_files = None
    assert _save_target(tab) == {"step": None}


def test_the_targets_tab_has_the_files_of_the_step_on_it(tab):
    """CA gives the target's tab the inputs of a step on the target, and names that step."""
    import main

    r = tab.client.post("/api/workflow/view", json={
        "view": "target", "config_outputs_dir": str(tab.work)})
    assert r.status_code == 200, r.text
    assert r.json()["workflow_view"]["step_id"] == "calibration-1"
    record = main._models[r.json()["model_id"]]
    assert record.step_files["step"] == "calibration-1"
    assert record.obs_path == tab.file.parent / "mine_obs_data.json"


def test_the_targets_tab_opened_again_shows_an_edit_of_the_step_on_it(tab):
    def value():
        r = tab.client.post("/api/workflow/view", json={
            "view": "target", "config_outputs_dir": str(tab.work)})
        assert r.status_code == 200, r.text
        return r.json()["obs_data"]["data_items"][0]["value"]

    assert value() != 12.5
    doc = tab.obs()  # the step's tab
    doc["data_items"][0]["value"] = 12.5
    tab.save_obs(doc)
    assert value() == 12.5


def test_a_subset_uploaded_for_another_box_leaves_the_steps_file(tab):
    import main

    full = tab.own("params_for_id")
    tab.save_params({**full, "params": full["params"][:1]})
    record = main._models[tab.id]
    assert record.params_path != tab.file.parent / "mine_params_for_id.json"
    assert tab.own("params_for_id") == full
    tab.save_params(full)                   # the full one loaded back
    assert record.params_path == tab.file.parent / "mine_params_for_id.json"


@pytest.mark.integration
def test_a_direct_run_keeps_the_generated_model_with_its_results(tab, monkeypatch, requires_simulation):
    import study_workflow

    monkeypatch.setattr(study_workflow, "enabled", lambda: False)
    tab.run()
    new = [p for p in tab.stored() if p not in tab.before and p.name != "index.json"]
    assert [p.suffix for p in new] == [".cellml"]


@pytest.mark.parametrize("role", list(step_inputs.ATTRS))
def test_a_step_shown_a_renamed_copy_is_written_with_the_targets_names(tab, role):
    """A single instance's tab names its vessel `mod`; its file and its runs name the target's."""
    import main

    record = main._models[tab.id]
    vessel = "Lotka_Volterra_module"
    copies = {}
    for r in step_inputs.ATTRS:
        path = tab.work.parent / f"copy_{r}.json"
        path.write_text(json.dumps(tab.own(r)).replace(f"{vessel}/", "mod/"))
        setattr(record, step_inputs.ATTRS[r], path)
        copies[f"{r}_path"] = str(path)
    main._open_on_step_files(record, {**copies, "place": vessel}, "calibration-1")
    entry = record.step_files["inputs"][role]
    edited = step_inputs.read(entry["path"])
    items = edited["params" if role == "params_for_id" else "data_items"]
    items[0]["edited"] = "mod/alpha"
    main._save_to_step(record, role, json.dumps(edited))
    assert "mod/" not in json.dumps(tab.own(role))
    assert tab.own(role)["params" if role == "params_for_id" else "data_items"][0]["edited"] == f"{vessel}/alpha"
    assert step_inputs.read(getattr(record, step_inputs.ATTRS[role])) == edited
    attr = step_inputs.ATTRS[role]
    config = {attr: str(getattr(record, attr))}
    main._give_step_files(record, config)
    assert config[attr] == str(tab.file.parent / f"mine_{role}.json")


def _ran(tab, preparing=None, during=None, sha=True, record=True, from_tab=False):
    """A run of the step on its own files (from the Workflow view; ``from_tab``: from the open
    model, which gives the step the study's inputs), recorded as a real run records it: when it was
    asked for (``run_requests``, left out without ``record``), when it started and finished,
    and the digests (none without ``sha``) of the files it ran from. ``preparing`` is called
    after it was asked for and before it started, ``during`` after its start."""
    asked = run_requests.now()
    time.sleep(0.01)
    if preparing:
        preparing()
        time.sleep(0.01)
    started = run_requests.now()
    if from_tab:
        tab.run()
    if during:
        time.sleep(0.01)
        during()
        time.sleep(0.01)
    record_file = tab.work / "workflow" / "study" / "output" / "calibration-1" / "step_result.json"
    record_file.write_text(json.dumps({
        "step": "calibration-1", "kind": "calibration", "status": "done",
        "calibrated": [], "fixed": [], "started": started,
        "finished": run_requests.now(),
        "model": {"cellml_model_path": str(LV_MODEL_PATH)},
        "inputs": {role: {"path": str(tab.file.parent / f"mine_{role}.json"), **({"sha256": hashlib.sha256(
            (tab.file.parent / f"mine_{role}.json").read_bytes()).hexdigest()} if sha else {})}
            for role in step_inputs.ATTRS},
        "param_id_output_dir": str(record_file.parent / "param_id" / "CMA-ES_case")}))
    if record:
        run_requests.record(str(record_file.parent.parent), "calibration-1", asked, started)
    time.sleep(0.01)


def _not_ran(tab):
    """A run that leaves the step's files and result as they were: it failed or was cancelled,
    or this step did not run in it."""
    time.sleep(0.01)


def _edit(tab, max_, value, **where):
    """Save params_for_id with ``max_`` and obs_data with ``value`` from the open model: to the
    step's files in its tab, to inputs/ with ``for_step=False``."""
    doc = tab.obs()
    doc["data_items"][0]["value"] = value
    tab.save_obs(doc, **where)
    params = tab.own("params_for_id")
    params["params"][0]["max"] = max_
    tab.save_params(params, **{"for_step": True, **where})


def _reopen(tab, file_prefix=None):
    """The folder opened again as the study: ``(max, value, warnings)``. ``file_prefix``: the
    name of the model open when the page asks (a step's tab gives the step's)."""
    r = tab.client.post("/api/working-dir/study",
                        json={"dir": str(tab.work), "file_prefix": file_prefix})
    assert r.status_code == 200, r.text
    tab.id = r.json()["model_id"]
    return r.json()["params_for_id"]["params"][0]["max"], tab.obs()["data_items"][0]["value"], \
        [w for w in r.json().get("warnings") or [] if "the later saved by its file time" in w]


def test_the_folder_reopened_after_a_run_from_the_tab_opens_the_steps_edit(tab):
    """Older copies in inputs/ never win over the step's own files: neither when the folder
    is reopened nor in a run from the reopened study."""
    _edit(tab, 7.0, 21.0)
    _ran(tab, from_tab=True)
    assert _reopen(tab) == (7.0, 21.0, [])
    tab.run()
    assert tab.own("params_for_id")["params"][0]["max"] == 7.0
    assert tab.own("obs_data")["data_items"][0]["value"] == 21.0


def _study(tab, value=33.0, max_=5.0):
    return lambda: _edit(tab, max_, value, for_step=False)


def _tab(tab, value=21.0, max_=7.0):
    return lambda: _edit(tab, max_, value)


STEP, STUDY, START = (7.0, 21.0), (5.0, 33.0), None

#: (case, the steps after a first run of the step, (max, value) opened). The input saved or
#: run last opens; a run counts from when it was asked for, only if it ran this step and
#: finished.
CASES = [
    ("study save, then run", lambda t: [_study(t)(), _ran(t)], START),
    # a run from the tab gives the step the study's inputs: they are the step's files then
    ("study save, then a run from the tab", lambda t: [_study(t)(), _ran(t, from_tab=True)], STUDY),
    ("run, then study save", lambda t: [_ran(t), _study(t)()], STUDY),
    ("study save while the run prepares", lambda t: [_ran(t, preparing=_study(t))], STUDY),
    ("study save while the run solves", lambda t: [_ran(t, during=_study(t))], STUDY),
    ("run, then tab save", lambda t: [_ran(t), _tab(t)()], STEP),
    ("study save, tab save, then run", lambda t: [_study(t)(), _tab(t)(), _ran(t)], STEP),
    ("study edit undone after the run",
     lambda t: [_study(t)(), _ran(t), _study(t, 34.0, 6.0)(), _study(t)()], STUDY),
    ("study save, then a failed or cancelled run", lambda t: [_study(t)(), _not_ran(t)], STUDY),
    ("study save, then a run of other steps", lambda t: [_study(t)(), _not_ran(t)], STUDY),
]


@pytest.mark.parametrize("steps, opened", [c[1:] for c in CASES], ids=[c[0] for c in CASES])
def test_the_input_saved_or_run_last_opens_with_no_note(tab, steps, opened):
    _ran(tab)
    start = (tab.own("params_for_id")["params"][0]["max"],
             tab.own("obs_data")["data_items"][0]["value"])
    steps(tab)
    assert _reopen(tab) == (*(opened or start), [])


def test_only_the_input_saved_after_the_run_opens_from_the_study(tab):
    _ran(tab)
    doc = tab.obs()
    doc["data_items"][0]["value"] = 33.0
    tab.save_obs(doc, for_step=False)
    max_, value, warned = _reopen(tab)
    assert (max_, value, warned) == (tab.own("params_for_id")["params"][0]["max"], 33.0, [])


@pytest.mark.parametrize("last", ["tab", "study"])
def test_when_both_changed_after_the_run_the_one_saved_last_opens_and_is_named(tab, last):
    _ran(tab)
    edits = [_tab(tab), _study(tab)]
    for edit in (edits if last == "study" else edits[::-1]):
        time.sleep(0.01)
        edit()
        tab.open()
    max_, value, warned = _reopen(tab)
    assert (max_, value) == (STEP if last == "tab" else STUDY)
    own = str(tab.file.parent / "mine_obs_data.json")
    assert len(warned) == 2 and own in warned[0]
    assert (f"opened {own}" in warned[0]) == (last == "tab")


def _start(tab):
    return (tab.own("params_for_id")["params"][0]["max"],
            tab.own("obs_data")["data_items"][0]["value"])


@pytest.mark.parametrize("reopened", [False, True], ids=["", "reopened before the tab save"])
def test_reopening_again_and_again_opens_the_tab_save_with_no_note(tab, reopened):
    """A reopen stores the inputs it opens without counting as a save, so the tab's edit
    after the run opens every time, with no note."""
    _ran(tab)
    if reopened:
        _reopen(tab)
        tab.open()
    _tab(tab)()
    assert _reopen(tab) == (*STEP, [])
    assert _reopen(tab) == (*STEP, [])


def test_the_runs_values_saved_back_in_the_study_after_a_tab_save_open(tab):
    """A save is a save even of a content inputs/ holds already (here the run's, stored by a
    reopen): it opens over the tab's edit before it."""
    _ran(tab)
    start = _start(tab)
    _reopen(tab)
    tab.open()
    _tab(tab)()
    time.sleep(0.01)
    _study(tab, value=start[1], max_=start[0])()
    assert _reopen(tab)[:2] == start


def test_the_study_copy_kept_again_after_a_tab_save_does_not_hide_it(tab):
    """CUFLynx keeping an inputs/ copy it already holds (another window's study bound to the
    working dir again, as a run or a reopen binds it) is no save: the tab's edit opens."""
    import main  # noqa: PLC0415

    _ran(tab)
    _reopen(tab)
    window = main._models[tab.id]
    tab.open()
    _tab(tab)()
    time.sleep(0.01)
    main._bind_working_dir(window, str(tab.work))
    assert _reopen(tab) == (*STEP, [])


@pytest.mark.parametrize("runs", [True, False], ids=["window 1 runs", "no run"])
def test_a_run_from_a_window_holding_an_older_input_opens_that_input(tab, runs):
    """Window 1 holds V1, window 2 saves V2, then window 1 runs on V1 from the Calibration tab:
    V1 opens, as the input run last, though its stored copy was not stamped again. With no
    run, V2 opens, the input saved last."""
    _ran(tab)
    v1 = _start(tab)
    _reopen(tab)
    window1 = tab.id
    _reopen(tab)
    time.sleep(0.01)
    _study(tab)()
    tab.id = window1
    if runs:
        _ran(tab, from_tab=True)
    assert v1 != STUDY and _reopen(tab) == (*(v1 if runs else STUDY), [])


def test_a_stored_copy_holding_the_steps_bytes_opens_the_steps_file_with_no_note(
        tmp_path, monkeypatch):
    """Even stored after the step's file was saved (a reopen storing the step's content)."""
    own, stored = tmp_path / "own.json", tmp_path / "stored.json"
    own.write_text("{}")
    stored.write_text("{}")
    monkeypatch.setattr(load_outputs.working_dir, "stored_at",
                        lambda path: "2999-01-01T00:00:00" if path == str(stored) else "")
    notes = []
    assert load_outputs.saved_last("obs_data", str(own), str(stored), {"step": "s"}, notes) \
        == str(own)
    assert notes == []


def test_a_run_with_no_record_counts_from_when_it_started(tab):
    """A run made before the record, or by another program: CA's ``started`` stands in, so a
    save while it prepared counts as before it."""
    _ran(tab)
    _ran(tab, preparing=_study(tab), record=False)
    max_, value, warned = _reopen(tab)
    assert (max_, value) != STUDY and warned == []


@pytest.mark.parametrize("content", ["{not json", "[]", '{"calibration-1": "x"}'])
def test_a_corrupt_record_counts_the_run_from_when_it_started(tab, content):
    _ran(tab)
    _study(tab)()
    _ran(tab)
    (tab.work / "workflow" / "study" / "output" / run_requests.FILE).write_text(content)
    assert _reopen(tab)[:2] != STUDY


def test_a_moved_working_dir_keeps_when_the_run_was_asked_for(tab, tmp_path):
    import shutil  # noqa: PLC0415

    _ran(tab)
    _ran(tab, preparing=_study(tab))
    moved = tmp_path / "moved"
    shutil.copytree(tab.work, moved, symlinks=True)
    shutil.rmtree(tab.work)
    tab.work, tab.file = moved, moved / tab.file.relative_to(tab.work)
    assert _reopen(tab) == (*STUDY, [])


def test_with_no_digest_recorded_the_note_says_only_what_is_known(tab):
    _ran(tab, sha=False)
    _ran(tab, sha=False, during=_study(tab))
    max_, value, warned = _reopen(tab)
    own = str(tab.file.parent / "mine_obs_data.json")
    assert (max_, value) == STUDY
    assert len(warned) == 2 and warned[0].endswith(f"not {own}")
    assert not any("changed" in w for w in warned)


@pytest.mark.parametrize("own_at, opened", [("12:00:02", "stored"), ("12:00:04", "own")])
def test_with_both_files_in_stored_versions_the_later_stored_opens(monkeypatch, own_at, opened):
    """A file in a stored version is never written in place: index.json's times decide, with
    no note, as does the run when it was asked for later."""
    times = {"own": f"2026-12-27T{own_at}", "stored": "2026-12-27T12:00:03"}
    monkeypatch.setattr(load_outputs.working_dir, "stored_at", lambda path: times[path])
    step = {"step": "s", "status": "done", "started": "2026-12-27T12:00:01",
            "finished": "2026-12-27T12:00:09",
            "inputs": {"obs_data": {"sha256": "x"}}}
    notes = []
    assert load_outputs.saved_last("obs_data", "own", "stored", step, notes) == opened
    assert notes == []


def _drop_params(tab, max_):
    """A params_for_id dropped into the tab's Imports: an upload with no editor's save."""
    params = tab.own("params_for_id")
    params["params"][0]["max"] = max_
    r = tab.client.post("/api/params_for_id/upload", data={"model_id": tab.id},
                        files={"file": ("dropped.json", json.dumps(params), "application/json")})
    assert r.status_code == 200, r.text
    return r.json()


def _tab_max(reply):
    return reply["params_for_id"]["params"][0]["max"]


def test_a_drop_on_the_tab_is_stored_and_the_reply_says_where(tab):
    """#800: a file dropped on a step's tab is stored in the working dir as the tab's, and the
    step's own file is left as it is."""
    own = tab.own("params_for_id")
    reply = _drop_params(tab, 5.0)
    stored = tab.work / "inputs" / "params_for_id"
    [kept] = [p for p in stored.rglob("calibration-1_*_params_for_id.json")]
    assert json.loads(kept.read_text())["params"][0]["max"] == 5.0
    assert reply["dropped"] == str(kept)
    assert reply["step_file"] == str(tab.file.parent / "mine_params_for_id.json")
    folder = kept.parent.relative_to(tab.work)
    assert reply["stored_note"] == (f"Stored in {folder}{os.sep}. Step calibration-1's tab opens it next "
                                    "time; the workflow's own file is unchanged.")
    assert tab.own("params_for_id") == own


def test_a_drop_of_the_steps_own_file_stores_nothing_and_says_nothing(tab):
    reply = _drop_params(tab, tab.own("params_for_id")["params"][0]["max"])
    assert "stored_note" not in reply
    assert tab.stored() == tab.before


def test_the_tab_opened_again_opens_the_drop_until_the_step_runs(tab):
    """The drop opens on the tab again, also after Reopen, and is named in the reply; a run of
    the step after it opens the step's file again."""
    _ran(tab)
    stored = _drop_params(tab, 5.0)["dropped"]
    reply = tab.open()
    assert _tab_max(reply) == 5.0
    assert (f"step calibration-1: opened the params_for_id dropped on its tab, {stored}; the "
            f"workflow's file {tab.file.parent / 'mine_params_for_id.json'} is unchanged"
            in reply["warnings"])
    _reopen(tab)
    assert _tab_max(tab.open()) == 5.0
    _ran(tab)
    assert _tab_max(tab.open()) == tab.own("params_for_id")["params"][0]["max"]


def test_a_drop_on_another_steps_tab_is_not_the_reopened_studys(tmp_path):
    """Reopen opens the shown step's inputs: a file dropped on another step's tab is that tab's
    (the study's own stored one, if any, is kept)."""

    work = tmp_path / "w"
    wf = tmp_path / "wf.json"
    wf.write_text(json.dumps({"steps": [{"id": "fit"}, {"id": "kir"}]}))
    src = tmp_path / "src"
    src.mkdir()
    def store(name, text):
        (src / name).write_text(text)
        time.sleep(0.01)
        return str(working_dir.store(work, "params_for_id", src / name))
    study = store("m_params_for_id.json", "{}")
    kir = store("kir_params_for_id.json", '{"a": 1}')
    tab_drops.record(work, str(wf), "kir", "params_for_id", kir)
    part = store("kir__p_params_for_id.json", '{"a": 2}')
    tab_drops.record(work, str(wf), "kir/p", "params_for_id", part)
    for other in (kir, part):
        assert load_outputs._study_input(other, "params_for_id", str(wf), "fit", str(work)) == study
    assert load_outputs._study_input(kir, "params_for_id", str(wf), "kir", str(work)) == kir


def test_save_to_step_after_a_drop_writes_the_steps_file_and_it_opens(tab):
    """After a drop opened on the tab, the editor's Save to step still writes the step's own
    file, and the tab opens that file again (it is now saved after the drop)."""
    _drop_params(tab, 5.0)
    assert _tab_max(tab.open()) == 5.0
    params = tab.own("params_for_id")
    params["params"][0]["max"] = 9.0
    saved = tab.save_params(params, for_step=True)
    assert saved["filename"] == "mine_params_for_id.json"
    assert tab.own("params_for_id")["params"][0]["max"] == 9.0
    reply = tab.open()
    assert _tab_max(reply) == 9.0
    assert not any("dropped on its tab" in w for w in reply["warnings"])


def _drop_obs(tab, value):
    """An obs_data dropped into the tab's Imports."""
    doc = tab.own("obs_data")
    doc["data_items"][0]["value"] = value
    r = tab.client.post("/api/obs_data/upload", json={"model_id": tab.id, "obs_data": doc})
    assert r.status_code == 200, r.text
    return r.json()


def _tab_value(reply):
    return reply["obs_data"]["data_items"][0]["value"]


def test_dropping_the_steps_own_file_back_undoes_a_drop(tab):
    _ran(tab)
    own_max, own_value = (tab.own("params_for_id")["params"][0]["max"],
                          tab.own("obs_data")["data_items"][0]["value"])
    assert _drop_params(tab, 5.0)["dropped"]
    assert _drop_obs(tab, 12.0)["dropped"]
    reply = tab.open()
    assert (_tab_max(reply), _tab_value(reply)) == (5.0, 12.0)
    assert reply["params_for_id"]["dropped"] and reply["obs_data"]["dropped"]
    assert "dropped" not in _drop_params(tab, own_max)
    assert "dropped" not in _drop_obs(tab, own_value)
    reply = tab.open()
    assert (_tab_max(reply), _tab_value(reply)) == (own_max, own_value)
    assert "dropped" not in reply["params_for_id"] and "dropped" not in reply["obs_data"]
    assert _reopen(tab)[:2] == (own_max, own_value)


@pytest.mark.parametrize("role", ["params_for_id", "obs_data"])
def test_dropping_back_after_a_reopen_undoes_a_drop(tab, role, clock):
    """#800: the study reopened on a drop keeps a copy of it under the study's name; once the
    step's own file is dropped back, the next reopen opens that, not the copy."""
    _ran(tab)
    drop, opened, at = ((_drop_params, 0, ("params", "max")) if role == "params_for_id"
                        else (_drop_obs, 1, ("data_items", "value")))
    own = tab.own(role)[at[0]][0][at[1]]
    drop(tab, 5.0)
    clock.tick()
    assert _reopen(tab)[opened] == 5.0
    tab.open()
    clock.tick()
    assert "dropped" not in drop(tab, own)
    assert _reopen(tab)[opened] == own



def _add_step(tab, step):
    raw = json.loads(tab.file.read_text())
    raw["steps"].append({**raw["steps"][0], "id": step})
    tab.file.write_text(json.dumps(raw))


@pytest.mark.parametrize("one_copy", [False, True])
def test_the_studys_own_file_equal_to_a_drop_opens_on_every_reopen(tab, one_copy):
    """#800: a file loaded as the study's own with the content of another step's drop is the
    study's on each reopen, not a drop's from the second on."""
    _add_step(tab, "kir")
    _ran(tab)
    if one_copy:                                # one file per name there
        working_dir.set_one_copy(tab.work, True)
    tab.open("kir")
    _drop_params(tab, 5.0)
    _reopen(tab)
    _drop_params(tab, 5.0)                      # on the reopened study: the study's own
    assert [_reopen(tab)[0] for _ in range(3)] == [5.0, 5.0, 5.0]


@pytest.mark.parametrize("one_copy", [False, True])
def test_a_new_own_file_after_a_reopen_on_a_drop_is_the_studys(tab, one_copy):
    """#800: the study reopened on the shown step's drop keeps a copy of it under the study's
    name; a file loaded as the study's own after that opens on the next reopens."""
    _ran(tab)
    if one_copy:                                # the copy and the study's own share a name
        working_dir.set_one_copy(tab.work, True)
    tab.open()
    _drop_params(tab, 5.0)
    assert _reopen(tab)[0] == 5.0
    _drop_params(tab, 22.0)
    assert [_reopen(tab)[0] for _ in range(2)] == [22.0, 22.0]


#: The study's name (its model's), which a step may also have.
STUDY_NAME = "Lotka_Volterra_forced"
#: Which input Reopen (``/api/working-dir/study``) opens, after ``actions`` in the working dir
#: of a study whose shown step is S = calibration-1, with a second step kir (the PR's table,
#: #800). An action: ``("own", n)`` a file loaded as the reopened study's own; ``("drop", step,
#: n)`` one dropped on ``step``'s tab; ``("back", step)`` the step's own file dropped back on it;
#: ``("open", step)`` its tab opened; ``("reopen",)``; ``("delete", step)``; ``("ran",)`` S run;
#: ``("forget",)`` the drops' record removed, as in a folder from before drops were recorded.
#: None: S's own file in the workflow.
REOPEN_RULE = [
    ([], None),
    ([("own", 22.0)], 22.0),
    ([("drop", "calibration-1", 5.0)], 5.0),
    ([("drop", "calibration-1", 5.0), ("back", "calibration-1")], None),
    ([("own", 22.0), ("drop", "calibration-1", 5.0), ("reopen",), ("back", "calibration-1")],
     22.0),
    ([("drop", "kir", 5.0)], None),
    ([("own", 22.0), ("drop", "kir", 5.0)], 22.0),
    ([("own", 22.0), ("drop", "kir", 5.0), ("reopen",), ("delete", "kir")], 22.0),
    ([("own", 5.0), ("drop", "kir", 5.0)], 5.0),
    ([("drop", "calibration-1", 5.0), ("own", 22.0)], 22.0),
    ([("drop", "calibration-1", 5.0), ("own", 22.0), ("drop", "calibration-1", 5.0)], 5.0),
    ([("drop", "calibration-1", 5.0), ("ran",)], None),
    ([("own", 22.0), ("ran",)], None),
    ([("own", 5.0), ("drop", STUDY_NAME, 5.0), ("drop", STUDY_NAME, 9.0), ("open", STUDY_NAME)], 5.0),
    ([("drop", "kir", 5.0), ("forget",)], 5.0),   # as main: an unrecorded drop is the newest
]
#: The same for the workflow's Target tab, which opens the inputs of S, the step on it, as S's
#: tab does: the study's own file is not the step's.
TARGET_RULE = [
    ([], None),
    ([("own", 22.0)], None),
    ([("drop", "calibration-1", 5.0)], 5.0),
    ([("drop", "calibration-1", 5.0), ("back", "calibration-1")], None),
    ([("drop", "kir", 5.0)], None),
    ([("drop", "calibration-1", 5.0), ("ran",)], None),
]
ROLES = {"params_for_id": (_drop_params, lambda doc: doc["params"][0]["max"], 0, _tab_max),
         "obs_data": (_drop_obs, lambda doc: doc["data_items"][0]["value"], 1, _tab_value)}


def _act(tab, role, actions, clock):
    """Do ``actions`` (see REOPEN_RULE) on ``role``; the name of the model open after the last."""
    drop, value, _, _ = ROLES[role]
    own = value(tab.own(role))
    prefix = None
    for action in actions:
        clock.tick()
        if action[0] in ("own", "reopen"):
            _reopen(tab, prefix)
            prefix = None
            if action[0] == "own":
                drop(tab, action[1])
        elif action[0] == "ran":
            _ran(tab)
        elif action[0] == "delete":
            r = tab.client.post("/api/workflow/step/delete", json={"step": action[1], "confirm": True})
            assert r.status_code == 200, r.text
        elif action[0] == "forget":
            (tab.work / "inputs" / tab_drops.FILE).unlink()
        else:
            tab.open(action[1])
            prefix = action[1]
            if action[0] != "open":
                drop(tab, action[2] if action[0] == "drop" else own)
    clock.tick()
    return own, prefix


def _studys_files(tab):
    """The bytes of every stored file in ``inputs/`` that is no drop: the user's."""
    return {p: p.read_bytes() for p in (tab.work / "inputs").rglob("*.json")
            if p.name != tab_drops.FILE and "index" not in p.name
            and not tab_drops.is_drop(tab.work, p)}


def _rule_tab(tab, one_copy):
    _add_step(tab, "kir")
    _add_step(tab, STUDY_NAME)
    _ran(tab)
    if one_copy:
        working_dir.set_one_copy(tab.work, True)


@pytest.mark.parametrize("one_copy", [False, True])
@pytest.mark.parametrize("role", list(ROLES))
@pytest.mark.parametrize("actions,opens", REOPEN_RULE)
def test_which_file_reopen_opens(tab, clock, actions, opens, role, one_copy):
    """#800: each row of the rule, on two Reopens in a row; no Reopen changes or removes a file
    the user loaded."""
    _rule_tab(tab, one_copy)
    own, prefix = _act(tab, role, actions, clock)
    want = own if opens is None else opens
    at = ROLES[role][2]
    before = _studys_files(tab)
    assert [_reopen(tab, prefix)[at], _reopen(tab)[at]] == [want, want]
    after = _studys_files(tab)
    assert {p: after.get(p) for p in before} == before


@pytest.mark.parametrize("one_copy", [False, True])
@pytest.mark.parametrize("role", list(ROLES))
@pytest.mark.parametrize("actions,opens", TARGET_RULE)
def test_which_file_the_target_tab_opens(tab, clock, actions, opens, role, one_copy):
    _rule_tab(tab, one_copy)
    own, _ = _act(tab, role, actions, clock)
    assert ROLES[role][3](tab.open("target")) == (own if opens is None else opens)


@pytest.mark.parametrize("one_copy", [False, True])
def test_an_own_file_bound_later_equal_to_an_undone_drop_opens(tab, client, clock, one_copy):
    """#800: a file loaded before the study had a working dir, stored when it gets one, with
    the content of a drop undone there, is the study's."""
    import main  # noqa: PLC0415

    _ran(tab)
    if one_copy:
        working_dir.set_one_copy(tab.work, True)
    own = tab.own("params_for_id")["params"][0]["max"]
    _drop_params(tab, 5.0)
    _drop_params(tab, own)
    clock.tick()
    tab.id = _setup(client)
    _drop_params(tab, 5.0)
    main._bind_working_dir(main._models[tab.id], str(tab.work))
    clock.tick()
    assert [_reopen(tab)[0] for _ in range(2)] == [5.0, 5.0]


def test_the_steps_file_in_inputs_dropped_back_is_no_drop(tmp_path):
    """#800: a step whose own file is a stored version in ``inputs/``: dropped back (the upload
    then gives that file), the reply names no drop and no stored note."""
    import main  # noqa: PLC0415

    own = working_dir.store(tmp_path, "params_for_id", b"{}", name="m_params_for_id.json")
    record = type("Record", (), {"working_dir": str(tmp_path), "step_files": {
        "step": "s", "inputs": {"params_for_id": {"own": str(own), "path": own}}}})()
    assert main._drop_note(record, "params_for_id", own) == {}
    other = working_dir.store(tmp_path, "params_for_id", b"[]", name="d_params_for_id.json")
    assert main._drop_note(record, "params_for_id", other)["dropped"] == str(other)


def _other_workflow(tab, max_):
    """A second workflow in the same working dir, with a step of the same id whose own
    params_for_id has ``max_``."""
    other = tab.file.parent.parent / "other"
    shutil.copytree(tab.file.parent, other, ignore=shutil.ignore_patterns("output"))
    params = json.loads((other / "mine_params_for_id.json").read_text())
    params["params"][0]["max"] = max_
    (other / "mine_params_for_id.json").write_text(json.dumps(params))
    return other / tab.file.name


def _load(tab, file):
    r = tab.client.post("/api/workflow/load", json={"path": str(file), "config_outputs_dir": str(tab.work)})
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("one_copy", [False, True])
def test_a_step_of_the_same_id_in_another_workflow_opens_its_own_drop(tab, one_copy):
    if one_copy:                                # one file per name there (#800)
        working_dir.set_one_copy(tab.work, True)
    own = tab.own("params_for_id")["params"][0]["max"]
    other = _other_workflow(tab, 44.0)
    _drop_params(tab, 5.0)
    _load(tab, other)
    assert _tab_max(tab.open()) == 44.0
    _drop_params(tab, 55.0)
    assert _tab_max(tab.open()) == 55.0
    _load(tab, tab.file)
    assert _tab_max(tab.open()) == 5.0
    _load(tab, other)
    assert _tab_max(tab.open()) == 55.0
    _load(tab, tab.file)
    tab.open()
    _drop_params(tab, own)
    assert _tab_max(tab.open()) == own


def test_a_renamed_step_keeps_its_drop_and_no_other_takes_it(tab):
    _ran(tab)
    own = tab.own("params_for_id")["params"][0]["max"]
    _drop_params(tab, 5.0)
    _rename(tab, "calibration-1", "human")
    assert _tab_max(tab.open("human")) == 5.0
    assert _reopen(tab)[0] == own       # the run recorded calibration-1, which has no drop
    raw = json.loads(tab.file.read_text())
    raw["steps"].append({**raw["steps"][0], "id": "calibration-1"})
    tab.file.write_text(json.dumps(raw))
    assert _tab_max(tab.open()) == own


@pytest.mark.parametrize("one_copy", [False, True])
def test_a_new_step_given_a_renamed_steps_id_keeps_its_drop_apart(tab, one_copy):
    if one_copy:                                # one file per name there (#800)
        working_dir.set_one_copy(tab.work, True)
    _drop_params(tab, 5.0)
    _rename(tab, "calibration-1", "human")
    raw = json.loads(tab.file.read_text())
    raw["steps"].append({**raw["steps"][0], "id": "calibration-1"})
    tab.file.write_text(json.dumps(raw))
    tab.open()
    _drop_params(tab, 6.0)
    assert _tab_max(tab.open()) == 6.0
    assert _tab_max(tab.open("human")) == 5.0


def test_drops_recorded_at_once_are_all_kept(tmp_path):
    """#800: views, renames and uploads record drops from different threads."""
    def drop(i):
        tab_drops.record(tmp_path, str(tmp_path / "wf.json"), f"s{i}", "obs_data",
                         tmp_path / f"s{i}.json")
    threads = [threading.Thread(target=drop, args=(i,)) for i in range(16)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(json.loads((tmp_path / "inputs" / tab_drops.FILE).read_text())["files"]) == 16


def test_a_drop_after_a_rename_with_the_tab_open_is_the_renamed_steps(tab):
    _rename(tab, "calibration-1", "human")
    reply = _drop_params(tab, 5.0)
    assert "Step human's tab" in reply["stored_note"]
    assert _tab_max(tab.open("human")) == 5.0


@pytest.mark.parametrize("change", ["rename", "delete"])
def test_another_steps_drop_is_not_the_study_after_a_rename_or_delete(tab, change):
    """Reopen shows calibration-1: a drop on calibration-2, renamed or deleted, is not its;
    and a step named calibration-2 again opens its own file."""
    _ran(tab)
    own = tab.own("params_for_id")["params"][0]["max"]
    raw = json.loads(tab.file.read_text())
    raw["steps"].append({**raw["steps"][0], "id": "calibration-2"})
    tab.file.write_text(json.dumps(raw))
    tab.open("calibration-2")
    _drop_params(tab, 5.0)
    if change == "rename":
        _rename(tab, "calibration-2", "human")
        assert _tab_max(tab.open("human")) == 5.0
    else:
        r = tab.client.post("/api/workflow/step/delete", json={"step": "calibration-2", "confirm": True})
        assert r.status_code == 200, r.text
    assert _reopen(tab)[0] == own
    raw = json.loads(tab.file.read_text())
    raw["steps"].append({**raw["steps"][0], "id": "calibration-2"})
    tab.file.write_text(json.dumps(raw))
    assert _tab_max(tab.open("calibration-2")) == own


def test_a_drop_on_a_part_is_not_the_study_shown_as_the_whole_fit(tmp_path):

    work, wf = tmp_path / "w", tmp_path / "wf.json"
    wf.write_text(json.dumps({"steps": [{"id": "fit"}]}))
    (tmp_path / "fit__p_params_for_id.json").write_text("{}")
    part = str(working_dir.store(work, "params_for_id", tmp_path / "fit__p_params_for_id.json"))
    tab_drops.record(work, str(wf), "fit/p", "params_for_id", part)
    assert load_outputs._study_input(part, "params_for_id", str(wf), "fit", str(work)) is None


def test_a_tab_opened_under_another_working_dir_opens_and_stores_there(tab, tmp_path):
    own = tab.own("params_for_id")["params"][0]["max"]
    _drop_params(tab, 5.0)
    other = tmp_path / "w2"
    other.mkdir()
    assert _tab_max(tab.open(work=other)) == own
    reply = _drop_params(tab, 9.0)
    assert reply["dropped"].startswith(str(other / "inputs"))
    assert _tab_max(tab.open(work=other)) == 9.0
    assert _tab_max(tab.open()) == 5.0



def _drop_params_csv(tab, max_):
    """A params_for_id CSV dropped into the tab's Imports (converted on upload)."""
    rows = (LV_MODEL_PATH.parent / "Lotka_Volterra_params_for_id.csv").read_text().splitlines()
    first = rows[1].split(", ")
    first[3] = str(max_)
    text = "\n".join([rows[0], ", ".join(first), *rows[2:]])
    r = tab.client.post("/api/params_for_id/upload", data={"model_id": tab.id},
                        files={"file": ("dropped.csv", text, "text/csv")})
    assert r.status_code == 200, r.text
    return r.json()


DROPS = {"params_for_id json": (_drop_params, _tab_max, 5.0),
         "params_for_id csv": (_drop_params_csv, _tab_max, 5.0),
         "obs_data": (_drop_obs, _tab_value, 12.0)}


@pytest.mark.parametrize("one_copy", [False, True])
@pytest.mark.parametrize("step", ["calibration-1", "kir"])
@pytest.mark.parametrize("dropped", list(DROPS))
def test_a_drop_run_from_its_tab_opens_on_the_tab_and_the_target(tab, clock, dropped, step,
                                                                  one_copy):
    """A drop is stored under a name ending in its role (the hash before it), which is how a
    run's and an archive's files are told apart: after a run from the tab, which gives the step
    the dropped file, the tab and the Target tab open it."""
    _add_step(tab, "kir")
    _ran(tab)
    if one_copy:
        working_dir.set_one_copy(tab.work, True)
    drop, value, want = DROPS[dropped]
    role = dropped.split()[0]
    clock.tick()
    tab.open(step)
    stored = Path(drop(tab, want)["dropped"])
    assert stored.name.endswith(f"_{role}.json") and stored.name.startswith(f"{step}_")
    clock.tick()
    assert tab.open(step)[role]["dropped"] == str(stored)      # Imports label it "dropped"
    clock.tick()
    tab.run(step)                                   # the app runs the tab's step (#824)
    for result in tab.work.rglob("step_result.json"):     # as CA writes it: the fake run does not
        raw = json.loads(result.read_text())
        result.write_text(json.dumps({"calibrated": [], "fixed": [], **raw}))
    clock.tick()
    assert [value(tab.open(view)) for view in (step, "target")] == [want, want]
    # the step now names the drop and runs it; no file is said to be both the drop and the
    # workflow's, and the label goes: Run uses it
    [named] = [x[role] for x in json.loads(tab.file.read_text())["steps"] if x["id"] == step]
    assert (tab.file.parent / named).resolve() == stored.resolve()
    opened = tab.open(step)
    warnings = opened["warnings"]
    assert f"step {step}: runs the {role} dropped on its tab, {stored}" in warnings
    assert "dropped" not in opened[role]
    assert not any(f"{stored}; the workflow's file" in w for w in warnings)


def test_a_save_and_run_from_a_steps_tab_change_that_step_not_the_last_of_its_kind(tab, clock):
    """#824: with kir, on its own files, the workflow's last calibration step, a Save in
    calibration-1's obs_data editor and a run from its tab (the app sends ``edit``) change
    calibration-1 only: kir's entry and files stay as they were."""
    raw = json.loads(tab.file.read_text())
    kir = {**raw["steps"][0], "id": "kir"}
    for role in step_inputs.ATTRS:
        own = tab.file.parent / f"kir_{role}.json"
        own.write_bytes((tab.file.parent / kir[role]).read_bytes())
        kir[role] = own.name
    raw["steps"].append(kir)
    tab.file.write_text(json.dumps(raw))
    kir_files = {p: p.read_bytes() for p in tab.file.parent.glob("kir_*.json")}
    clock.tick()
    tab.open("calibration-1")
    doc = tab.obs()
    doc["data_items"][0]["value"] = 12.5
    assert tab.save_obs(doc)["filename"] == "mine_obs_data.json"
    clock.tick()
    tab.run("calibration-1")
    steps = _steps(tab.work)
    assert steps["kir"] == kir
    assert {p: p.read_bytes() for p in kir_files} == kir_files
    assert steps["calibration-1"]["obs_data"] == "mine_obs_data.json"
    assert tab.own("obs_data")["data_items"][0]["value"] == 12.5


def test_a_drop_is_named_by_its_kind_whatever_the_study_is_called():
    import main  # noqa: PLC0415

    name = main._drop_name(Path("cell_params_for_id_fit_obs_data.json"), b"{}", "obs_data")
    assert name == f"cell_params_for_id_fit_{hashlib.sha256(b'{}').hexdigest()[:8]}_obs_data.json"


def test_a_bare_list_obs_data_is_refused_so_never_dropped(tab):
    r = tab.client.post("/api/obs_data/upload", json={
        "model_id": tab.id, "obs_data": tab.own("obs_data")["data_items"]})
    assert r.status_code == 422 and "bare list" in r.text, r.text


@pytest.mark.parametrize("step", ["calibration-1", "kir"])
def test_a_drop_on_a_tab_opened_in_a_folder_of_a_one_copy_working_dir_is_no_study_file(
        tab, clock, step):
    """The record of a drop is kept where the file is stored, the one-copy working dir, also
    when the tab was opened with a folder inside it: Reopen of the working dir follows the rule
    (the shown step's drop, another step's never) and leaves the study's own file on disk."""
    _add_step(tab, "kir")
    _ran(tab)
    working_dir.set_one_copy(tab.work, True)
    sub = tab.work / "sub"
    sub.mkdir()
    clock.tick()
    _reopen(tab)
    _drop_params(tab, 22.0)
    clock.tick()
    assert _reopen(tab)[0] == 22.0
    before = _studys_files(tab)
    tab.open(step, work=sub)
    assert _drop_params(tab, 5.0)["dropped"]
    assert (tab.work / "inputs" / tab_drops.FILE).is_file()
    assert not (sub / "inputs" / tab_drops.FILE).exists()
    clock.tick()
    want = 5.0 if step == "calibration-1" else 22.0
    assert [_reopen(tab)[0] for _ in range(2)] == [want, want]
    after = _studys_files(tab)
    assert {p: after.get(p) for p in before} == before
