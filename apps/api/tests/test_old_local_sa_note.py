"""A reopened local sensitivity result from before the fix of #741 says it can be wrong
(#747): a workflow step from a libcuflynx before 0.9.3, or a direct run that the study
manifest does not record with a CUFLynx since 0.8.0 (or with AD and an older libcuflynx).
A result whose rows are all in experiment 0's first sub-experiment was right, so says nothing:
before the fix every item was divided by its value there."""

from __future__ import annotations

import csv
import json
import types
from pathlib import Path

import ca_run_history
import load_outputs
import sensitivity_runner
from conftest import set_ca_module

LV = "Lotka_Volterra_module"
QNAMES = [f"{LV}/{p}" for p in ("alpha", "beta")]
STEP_SEVERAL = ["x (Exp0, Sub0)", "x (Exp0, Sub1)", "x (Exp1, Sub0)"]
STEP_ONE = ["x (Exp0, Sub0)", "y (Exp0, Sub0)"]
STEP_ONE_LATER = ["x (Exp0, Sub1)", "y (Exp0, Sub1)"]
DIRECT_SEVERAL = ["x^{0,0} [min]", "x^{0,1} [min]", "z^{1,0} [min]"]
DIRECT_ONE = ["x^{0,0} [min]", "z^{0,0} [min]"]
DIRECT_ONE_LATER = ["x^{1,0} [min]", "z^{1,0} [min]"]
BEFORE_RELEASE = "2026-12-20T10:00:00"
AFTER_RELEASE = "2026-12-27T10:00:00"


def _csv(path: Path, rows: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        csv.writer(fh).writerows([["output", *QNAMES], *[[r, 0.5, -0.5] for r in rows]])


def _step(run: Path, rows: list, finished: str, run_libcuflynx: str | None = None,
          with_step_dir: bool = True, settings: dict | None = None) -> dict:
    step_dir = run / "local-sa-1"
    signed = step_dir / "sensitivity" / ca_run_history.LOCAL_SIGNED_FILE
    _csv(signed, rows)
    # libcuflynx before 0.9.0 writes no step_dir
    (step_dir / "step_result.json").write_text(json.dumps({
        **({"step_dir": str(step_dir)} if with_step_dir else {}),
        "step": "local-sa-1", "status": "done",
        "settings": {"sa_options": {"method": "local", "gradient_method": "FD"}}
        if settings is None else settings,
        "finished": finished, "kind": "sensitivity", "method": "local",
        "sensitivity_dir": str(signed.parent), "local_sensitivity_signed": str(signed)}))
    if run_libcuflynx:
        (run / ca_run_history.WORKFLOW_RESULT_FILE).write_text(
            json.dumps({"libcuflynx_version": run_libcuflynx}))
    return ca_run_history.step_result(str(step_dir))


def _step_note(result: dict) -> bool:
    return load_outputs.step_outputs(result)["sensitivity"]["local"]["may_be_wrong"]


# -- workflow steps -------------------------------------------------------------------------

def test_an_old_step_with_several_subexperiments_can_be_wrong(tmp_path):
    assert _step_note(_step(tmp_path, STEP_SEVERAL, BEFORE_RELEASE, "0.9.2"))


def test_a_step_finished_before_the_release_can_be_wrong_whatever_ran_last(tmp_path):
    # the latest run's libcuflynx is not the one an earlier step ran with
    assert _step_note(_step(tmp_path, STEP_SEVERAL, BEFORE_RELEASE, "0.9.3"))


def test_a_step_whose_run_used_an_older_libcuflynx_can_be_wrong(tmp_path):
    assert _step_note(_step(tmp_path, STEP_SEVERAL, AFTER_RELEASE, "0.9.2"))


def test_a_step_from_a_libcuflynx_without_step_dir_finds_its_run(tmp_path):
    # libcuflynx 0.8.0 names no step_dir: the run is the folder above sensitivity_dir's step
    assert _step_note(_step(tmp_path, STEP_SEVERAL, AFTER_RELEASE, "0.8.0", with_step_dir=False))


def test_a_new_step_says_nothing(tmp_path):
    assert not _step_note(_step(tmp_path, STEP_SEVERAL, AFTER_RELEASE, "0.9.3"))
    assert not _step_note(_step(tmp_path, STEP_SEVERAL, AFTER_RELEASE, "0.10.0"))


def test_an_old_step_all_in_a_later_subexperiment_can_be_wrong(tmp_path):
    # divided by the items' values in experiment 0's first sub-experiment, not their own
    assert _step_note(_step(tmp_path, STEP_ONE_LATER, BEFORE_RELEASE, "0.9.2"))


def test_an_old_step_in_the_first_subexperiment_says_nothing(tmp_path):
    assert not _step_note(_step(tmp_path, STEP_ONE, BEFORE_RELEASE, "0.9.2"))


def test_an_old_ad_step_in_the_first_subexperiment_can_be_wrong(tmp_path):
    # CasADi gave every row the protocol's last sub-experiment's values (CA #970)
    ad = {"sa_options": {"method": "local", "gradient_method": "AD"}}
    assert _step_note(_step(tmp_path, STEP_ONE, BEFORE_RELEASE, settings=ad))


def test_an_old_step_on_casadi_with_no_method_in_the_first_subexperiment_can_be_wrong(tmp_path):
    auto = {"sa_options": {"method": "local"}, "solver_info": {"solver": "casadi_python"}}
    assert _step_note(_step(tmp_path, STEP_ONE, BEFORE_RELEASE, settings=auto))


def test_an_old_step_recording_no_settings_in_the_first_subexperiment_can_be_wrong(tmp_path):
    assert _step_note(_step(tmp_path, STEP_ONE, BEFORE_RELEASE, settings="none"))


def test_an_old_step_whose_labels_name_no_subexperiment_can_be_wrong(tmp_path):
    assert _step_note(_step(tmp_path, ["x_{max} (max)", "y_{max} (max)"], BEFORE_RELEASE))


# -- direct runs ----------------------------------------------------------------------------

def _direct(work: Path, rows: list, entry: dict | None = None) -> bool:
    """A direct run's result in ``work``, declared in the manifest by ``entry``, reopened."""
    sens = work / "sensitivity"
    _csv(sens / "local_sensitivity_relative.csv", rows)
    if entry is not None:
        (work / "LV_cuflynx_study.json").write_text(json.dumps({
            "schema": 1, "file_prefix": "LV",
            "sensitivity": [{"dir": "sensitivity", "method": "local", **entry}]}))
    return load_outputs.load_outputs(str(work))["sensitivity"]["local"]["may_be_wrong"]


def test_a_direct_result_nothing_records_can_be_wrong(tmp_path):
    assert _direct(tmp_path, DIRECT_SEVERAL)


def test_a_direct_result_recorded_without_a_version_can_be_wrong(tmp_path):
    # a Sobol run's entry for the same folder, or one from before the record
    assert _direct(tmp_path, DIRECT_SEVERAL, {})


def test_a_direct_result_from_an_older_cuflynx_can_be_wrong(tmp_path):
    assert _direct(tmp_path, DIRECT_SEVERAL, {"cuflynx_version": "0.7.1",
                                              "libcuflynx_version": "0.9.3"})


def test_a_direct_ad_result_from_an_older_libcuflynx_can_be_wrong(tmp_path):
    assert _direct(tmp_path, DIRECT_SEVERAL, {"cuflynx_version": "0.8.1",
                                              "gradient_method": "AD",
                                              "libcuflynx_version": "0.9.2"})


def test_a_new_direct_result_says_nothing(tmp_path):
    assert not _direct(tmp_path, DIRECT_SEVERAL, {"cuflynx_version": "0.8.1",
                                                  "gradient_method": "FD",
                                                  "libcuflynx_version": "0.9.2"})


def test_an_old_direct_result_all_in_another_experiment_can_be_wrong(tmp_path):
    assert _direct(tmp_path, DIRECT_ONE_LATER)


def test_an_old_fd_direct_result_in_the_first_subexperiment_says_nothing(tmp_path):
    assert not _direct(tmp_path, DIRECT_ONE, {"cuflynx_version": "0.7.1",
                                              "gradient_method": "FD"})


def test_an_old_direct_result_of_unknown_method_in_the_first_subexperiment_can_be_wrong(
        tmp_path):
    # nothing says it was not AD, whose rows in (0, 0) were wrong too (CA #970)
    assert _direct(tmp_path, DIRECT_ONE)


def test_an_old_ad_direct_result_in_the_first_subexperiment_can_be_wrong(tmp_path):
    assert _direct(tmp_path, DIRECT_ONE, {"cuflynx_version": "0.8.1",
                                          "gradient_method": "AD",
                                          "libcuflynx_version": "0.9.2"})


def test_the_direct_runner_records_its_versions_in_the_study_manifest(monkeypatch):
    calls = []
    set_ca_module(monkeypatch, "utilities.cuflynx_study",
                  types.SimpleNamespace(update_study=lambda *a: calls.append(a)))
    sa = types.SimpleNamespace(_study_inp={"param_id_output_dir": "/w"})
    sensitivity_runner._record_local_run(sa, "/w/sensitivity", "0.8.1", "AD")
    [(inp, section, entry)] = calls
    assert inp == {"param_id_output_dir": "/w"} and section == "sensitivity"
    assert entry["dir"] == "/w/sensitivity" and entry["method"] == "local"
    assert entry["cuflynx_version"] == "0.8.1" and entry["gradient_method"] == "AD"
    assert "libcuflynx_version" in entry


def test_a_recorded_direct_result_reopens_without_the_note(tmp_path, requires_ca):
    """libcuflynx's own manifest writer puts the entry where reopening finds it."""
    from ca_imports import ca_from  # noqa: PLC0415

    study = ca_from("utilities.cuflynx_study", "study_inputs")(
        param_id_output_dir=str(tmp_path), file_prefix="LV")
    sens = tmp_path / "sensitivity"
    _csv(sens / "local_sensitivity_relative.csv", DIRECT_SEVERAL)
    assert load_outputs.load_outputs(str(tmp_path))["sensitivity"]["local"]["may_be_wrong"]
    sensitivity_runner._record_local_run(types.SimpleNamespace(_study_inp=study),
                                         str(sens), "0.8.1", "FD")
    found = load_outputs.load_outputs(str(tmp_path))["sensitivity"]["local"]
    assert found["may_be_wrong"] is False
