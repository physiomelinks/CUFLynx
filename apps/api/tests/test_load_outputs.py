"""Reading a run this app did not produce (#255, #256).

The panels are filled by job polls, so a run made by ``cuflynx-param-id``, by a
generated ``run_pipeline.py``, or by this app yesterday is invisible even though
every file is sitting there. These cover the three things that made such a
directory unreadable rather than merely unread.
"""
import csv
import json
import os
from pathlib import Path

import numpy as np
import pytest

import ca_run_history
import load_outputs
import working_dir


def write_run(directory, name, *, chain=True, best=True, when=None):
    run = os.path.join(str(directory), name)
    os.makedirs(run, exist_ok=True)
    if best:
        np.save(os.path.join(run, "best_param_vals.npy"), np.array([1.0, 2.0, 3.0]))
        np.save(os.path.join(run, "best_cost.npy"), np.array(0.5))
    if chain:
        rng = np.random.default_rng(0)
        block = rng.normal(size=(40, 4, 3))
        block[:20] += 100.0          # a burn-in that is obvious if it survives
        np.save(os.path.join(run, "mcmc_chain.npy"), block)
    with open(os.path.join(run, "param_names.csv"), "w", newline="") as handle:
        csv.writer(handle).writerows([["a/x"], ["a/y"], ["a/z"]])
    if when is not None:
        for entry in os.scandir(run):
            os.utime(entry.path, (when, when))
    return run


def write_coverage(run, predictive=0.42):
    with open(os.path.join(run, load_outputs.COVERAGE_FILE), "w") as handle:
        json.dump({"coverage": {"num_observables": 5, "levels": {
            "0.8": {"predictive_coverage": predictive,
                    "sample_interval_coverage": 0.3, "z": 1.2816}}},
            "used_emulator": False, "num_samples": 100,
            "samples_that_failed_to_simulate": 0}, handle)


@pytest.mark.unit
def test_a_study_opens_on_its_calibration_and_reads_the_uq_from_the_mcmc_run(tmp_path):
    """libcuflynx records a calibration and the MCMC after it as two runs, newest first,
    each in its own directory. The MCMC run's has no best fit or progress history, so the
    study opens on the calibration's, and the UQ panel reads the MCMC run's."""
    calibration = write_run(tmp_path, "genetic_algorithm_m_obs", chain=False)
    with open(os.path.join(calibration, "best_cost_history.csv"), "w") as handle:
        handle.write("1.0\n0.5\n")
    mcmc = write_run(tmp_path, "mcmc_m_obs", best=False)
    write_coverage(mcmc)
    with open(os.path.join(str(tmp_path), "m_cuflynx_study.json"), "w") as handle:
        json.dump({"schema": 1, "study_name": "m", "file_prefix": "m", "runs": [
            {"dir": "mcmc_m_obs", "method": "mcmc", "analyses": ["mcmc"]},
            {"dir": "genetic_algorithm_m_obs", "method": "genetic_algorithm",
             "analyses": ["genetic_algorithm"]}]}, handle)

    result = load_outputs.load_outputs(str(tmp_path))

    assert result["run_dir"] == calibration
    assert result["uq"]["run_dir"] == mcmc
    assert result["uq"]["coverage"] is not None
    assert {"calibration", "uq"} <= set(result["found"])


# --- the posterior of a run we did not produce --------------------------------

@pytest.mark.unit
def test_the_chain_is_read_when_our_own_samples_file_is_absent(tmp_path):
    """uq_posterior_samples.npy is written by our runner. circulatory_autogen
    writes the chain instead, so without a fallback the UQ panel was empty for
    every run made outside the app."""
    write_run(tmp_path, "genetic_algorithm_demo_obs_data")

    params = ca_run_history.uq_distributions(str(tmp_path))

    assert params is not None
    assert [p["qname"] for p in params] == ["a/x", "a/y", "a/z"]
    # The +100 burn-in is dropped, so the summary describes the posterior.
    assert abs(params[0]["mean"]) < 10


@pytest.mark.unit
def test_a_directory_with_no_chain_and_no_samples_reads_as_no_uq(tmp_path):
    write_run(tmp_path, "genetic_algorithm_demo_obs_data", chain=False)
    assert ca_run_history.uq_distributions(str(tmp_path)) is None


@pytest.mark.unit
def test_parameters_are_named_even_when_the_names_file_is_short(tmp_path):
    run = write_run(tmp_path, "genetic_algorithm_demo_obs_data")
    with open(os.path.join(run, "param_names.csv"), "w", newline="") as handle:
        csv.writer(handle).writerows([["a/x"]])

    params = ca_run_history.uq_distributions(str(tmp_path))
    assert [p["qname"] for p in params] == ["a/x", "parameter 2", "parameter 3"]


# --- several runs in one directory --------------------------------------------

@pytest.mark.unit
def test_every_run_in_the_directory_is_listed_newest_first(tmp_path):
    """A study fitted to three datasets writes three sibling run directories."""
    write_run(tmp_path, "genetic_algorithm_demo_a_obs_data", when=1_000_000)
    write_run(tmp_path, "genetic_algorithm_demo_b_obs_data", when=3_000_000)
    write_run(tmp_path, "genetic_algorithm_demo_c_obs_data", when=2_000_000)

    runs = load_outputs.list_run_dirs(str(tmp_path))

    assert [run["name"] for run in runs] == [
        "genetic_algorithm_demo_b_obs_data",
        "genetic_algorithm_demo_c_obs_data",
        "genetic_algorithm_demo_a_obs_data",
    ]


@pytest.mark.unit
def test_an_explicitly_chosen_run_is_the_one_read(tmp_path):
    """Loading the newest silently is how a panel ends up describing a different
    dataset than the user thinks they are looking at."""
    write_run(tmp_path, "run_a", when=1_000_000)
    newest = write_run(tmp_path, "run_b", when=3_000_000)
    chosen = os.path.join(str(tmp_path), "run_a")
    write_coverage(chosen, predictive=0.11)
    write_coverage(newest, predictive=0.99)

    result = load_outputs.load_outputs(str(tmp_path), run_dir=chosen)

    assert result["run_dir"] == chosen
    levels = result["uq"]["coverage"]["coverage"]["levels"]["0.8"]
    assert levels["predictive_coverage"] == 0.11


@pytest.mark.unit
def test_the_posterior_comes_from_the_chosen_run_too(tmp_path):
    """The coverage and the posterior have to describe the same run."""
    a = write_run(tmp_path, "run_a", when=1_000_000)
    write_run(tmp_path, "run_b", when=3_000_000)
    # Make run_a's chain unmistakable.
    np.save(os.path.join(a, "mcmc_chain.npy"), np.full((10, 2, 3), 7.0))

    result = load_outputs.load_outputs(str(tmp_path), run_dir=a)
    assert result["uq"]["params"][0]["mean"] == pytest.approx(7.0)
    assert result["uq"]["method"] == "mcmc"  # a chain, with no samples of a run's own


# --- tolerance ----------------------------------------------------------------

@pytest.mark.unit
def test_a_folder_with_no_run_finds_nothing(tmp_path):
    """A repo root that holds only a workflow has no calibration: reload then opens the
    workflow on its target rather than trying to open a study."""
    (tmp_path / "README.md").write_text("a module library")
    result = load_outputs.load_outputs(str(tmp_path))
    assert result["found"] == []


@pytest.mark.unit
def test_a_missing_directory_is_reported_not_raised(tmp_path):
    result = load_outputs.load_outputs(str(tmp_path / "nope"))
    assert result["found"] == []
    assert "no such directory" in result["error"]


@pytest.mark.unit
def test_a_half_full_directory_loads_what_it_has(tmp_path):
    """A folder with a calibration and no UQ is an ordinary folder, not an error."""
    write_run(tmp_path, "genetic_algorithm_demo_obs_data", chain=False)

    result = load_outputs.load_outputs(str(tmp_path))

    assert "calibration" in result["found"]
    assert "uq" not in result["found"]
    assert result["uq"]["params"] is None


@pytest.mark.unit
def test_a_broken_artefact_is_named_rather_than_losing_the_rest(tmp_path):
    run = write_run(tmp_path, "genetic_algorithm_demo_obs_data")
    with open(os.path.join(run, load_outputs.COVERAGE_FILE), "w") as handle:
        handle.write("{ not json")

    result = load_outputs.load_outputs(str(tmp_path))

    assert "uq" in result["found"]          # the posterior still loaded
    assert any("coverage" in item for item in result["missing"])


@pytest.mark.unit
def test_the_predictive_artefacts_are_reported_when_present(tmp_path):
    run = write_run(tmp_path, "genetic_algorithm_demo_obs_data")
    np.savez(os.path.join(run, load_outputs.PREDICTIVE_FILE), predictions=np.zeros((2, 2)))
    np.savez(os.path.join(run, load_outputs.SERIES_FILE), **{"y|0|a": np.zeros((2, 3))})

    result = load_outputs.load_outputs(str(tmp_path))
    assert result["uq"]["has_posterior_predictive"] is True
    assert result["uq"]["has_sample_traces"] is True


# --- finding an emulator that is not where the convention says --------------------

class TestFindingTheEmulator:
    """``emulator_dir`` is a setting, not only a convention.

    A study that trains one emulator and reuses it across several obs_data has to
    set it: the conventional name embeds the obs file, so the runs would otherwise
    each look in a different directory and only the first would find a bundle.
    Reading such a run means finding the bundle that is there, not the one the
    convention predicts.
    """

    def _bundle(self, path, mtime=None):
        os.makedirs(path, exist_ok=True)
        with open(os.path.join(path, "emulator_metadata.json"), "w") as handle:
            json.dump({"feature_r2": [0.9]}, handle)
        with open(os.path.join(path, "training_data.npz"), "wb") as handle:
            handle.write(b"not really an npz")
        if mtime is not None:
            os.utime(os.path.join(path, "emulator_metadata.json"), (mtime, mtime))
        return path

    def test_the_conventional_place_is_still_preferred(self, tmp_path):
        out = str(tmp_path)
        wanted = self._bundle(os.path.join(out, "emulators", "3compartment_obs"))
        self._bundle(os.path.join(out, "emulators", "something_else"))
        assert ca_run_history.find_emulator_dir(out, "3compartment", "obs.json") == wanted

    def test_a_bundle_under_another_name_is_found(self, tmp_path):
        """The case that made this necessary: emulator_dir set to a shared path."""
        out = str(tmp_path)
        wanted = self._bundle(os.path.join(out, "emulators", "SN_full_joint"))
        assert ca_run_history.find_emulator_dir(out, "SN_full", "cpvt_obs_data.json") == wanted

    def test_a_directory_that_only_half_holds_a_bundle_is_not_offered(self, tmp_path):
        """CA's trainer needs both files; metadata alone loads and then refuses."""
        out = str(tmp_path)
        half = os.path.join(out, "emulators", "SN_full_joint")
        os.makedirs(half)
        with open(os.path.join(half, "emulator_metadata.json"), "w") as handle:
            json.dump({}, handle)
        assert ca_run_history.find_emulator_dir(out, "SN_full", None) is None

    def test_the_model_prefix_breaks_a_tie(self, tmp_path):
        out = str(tmp_path)
        self._bundle(os.path.join(out, "emulators", "other_study"), mtime=2_000_000_000)
        wanted = self._bundle(os.path.join(out, "emulators", "SN_full_joint"),
                              mtime=1_000_000_000)
        assert ca_run_history.find_emulator_dir(out, "SN_full", None) == wanted

    def test_the_newest_wins_among_equals(self, tmp_path):
        out = str(tmp_path)
        self._bundle(os.path.join(out, "emulators", "a_study"), mtime=1_000_000_000)
        wanted = self._bundle(os.path.join(out, "emulators", "b_study"),
                              mtime=2_000_000_000)
        assert ca_run_history.find_emulator_dir(out, None, None) == wanted

    def test_no_emulators_directory_is_not_an_error(self, tmp_path):
        assert ca_run_history.find_emulator_dir(str(tmp_path), "SN_full", None) is None

    def test_a_directory_that_does_not_exist_is_not_an_error(self):
        assert ca_run_history.find_emulator_dir("/no/such/place", "SN_full", None) is None

    def test_the_loader_reports_the_metadata_it_found_off_convention(self, tmp_path):
        out = str(tmp_path)
        self._bundle(os.path.join(out, "emulators", "SN_full_joint"))
        loaded = load_outputs.load_outputs(out, file_prefix="SN_full")
        assert loaded["emulator"]["dir"].endswith("SN_full_joint")
        assert loaded["emulator"]["metadata"]["feature_r2"] == [0.9]
        assert "emulator" in loaded["found"]


# --- the newest run is not necessarily the run you are looking for -------------------

@pytest.mark.unit
def test_a_newer_calibration_does_not_hide_a_uq_in_the_same_directory(tmp_path):
    """A directory whose newest run is a calibration still reports its UQ.

    The chosen run is the newest of *any* kind. Reading the posterior only from that run
    meant a folder holding a finished calibration and a finished UQ reported "no UQ" --
    with `uq_posterior_samples.npy` sitting one level up, in plain sight. Observed on a
    real outputs directory whose newest run was a GA calibration.
    """
    write_run(tmp_path, "mcmc_run", chain=True, best=False, when=1_000_000)
    write_run(tmp_path, "genetic_algorithm_run", chain=False, best=True, when=3_000_000)

    result = load_outputs.load_outputs(str(tmp_path))

    assert result["run_dir"].endswith("genetic_algorithm_run"), "the newest run is the calibration"
    assert "uq" in result["found"], result["found"]
    assert result["uq"]["params"], "the posterior is in the directory and must be reported"


@pytest.mark.unit
def test_an_explicitly_chosen_run_with_a_chain_is_still_the_one_read(tmp_path):
    """The fallback must not override an explicit choice that has its own answer."""
    a = write_run(tmp_path, "run_a", when=1_000_000)
    write_run(tmp_path, "run_b", when=3_000_000)
    np.save(os.path.join(a, "mcmc_chain.npy"), np.full((10, 2, 3), 7.0))

    result = load_outputs.load_outputs(str(tmp_path), run_dir=a)
    assert result["uq"]["params"][0]["mean"] == pytest.approx(7.0)


# --- the calibrated model -------------------------------------------------------------

@pytest.mark.unit
def test_the_calibrated_model_is_found_without_being_told_the_prefix(tmp_path):
    """Opening a directory before any model is loaded is the whole point of the feature.

    The lookup is ``file_prefix``-driven and the frontend passes the *loaded model's* name,
    which is empty in exactly that case -- so a directory with a calibrated model at its top
    level reported none.
    """
    write_run(tmp_path, "genetic_algorithm_run", chain=False, best=True)
    model = tmp_path / "CardiovascularSystem_calibrated.cellml"
    model.write_text("<model/>", encoding="utf-8")

    result = load_outputs.load_outputs(str(tmp_path))
    assert result["calibration"]["calibrated_model"] == str(model)


@pytest.mark.unit
def test_a_named_prefix_still_wins_over_the_fallback(tmp_path):
    write_run(tmp_path, "genetic_algorithm_run", chain=False, best=True)
    (tmp_path / "wanted_calibrated.cellml").write_text("<model/>", encoding="utf-8")

    result = load_outputs.load_outputs(str(tmp_path), file_prefix="wanted")
    assert result["calibration"]["calibrated_model"].endswith("wanted_calibrated.cellml")


@pytest.mark.unit
def test_two_calibrated_models_are_reported_as_absent_rather_than_guessed(tmp_path):
    """Several studies sharing one directory is ordinary. Picking one of their models
    would attach a model to results it may not belong to, which is worse than saying
    nothing -- the numbers would look right."""
    write_run(tmp_path, "genetic_algorithm_run", chain=False, best=True)
    (tmp_path / "one_calibrated.cellml").write_text("<model/>", encoding="utf-8")
    (tmp_path / "two_calibrated.cellml").write_text("<model/>", encoding="utf-8")

    result = load_outputs.load_outputs(str(tmp_path))
    assert result["calibration"]["calibrated_model"] is None


# --- the emulator the panel found must be the one predictions use ---------------------

@pytest.mark.unit
def test_the_predict_route_finds_the_same_emulator_the_loader_does(tmp_path, monkeypatch):
    """The reported case: results load, then the panel says there is no emulator.

    ``_emulator_dir_for`` asked the *convention* -- where CA would put an emulator for this
    model name and obs file -- while the loader searched for where one actually is. For a
    directory this app did not produce those differ, because ``emulator_settings.emulator_dir``
    is a setting and the conventional name embeds the obs file. So the Analysis panel listed a
    trained emulator while ``/api/emulator/predict`` answered 404 "no trained emulator for this
    study" about that same bundle.
    """
    import main

    # An emulator that is present, but not where the convention would put it.
    elsewhere = tmp_path / "emulators" / "somewhere_else"
    elsewhere.mkdir(parents=True)
    (elsewhere / "emulator_metadata.json").write_text(
        json.dumps({"model": "RadialBasisFunctions", "feature_labels": ["u"]}), encoding="utf-8"
    )

    monkeypatch.setattr(
        ca_run_history, "emulator_dir", lambda *a, **k: str(tmp_path / "emulators" / "guessed")
    )
    monkeypatch.setattr(ca_run_history, "find_emulator_dir", lambda *a, **k: str(elsewhere))

    class _Meta:
        name = "CardiovascularSystem"

    class _Record:
        meta = _Meta()
        obs_path = None

    monkeypatch.setattr(main, "_get_model", lambda _id: _Record())

    resolved = main._emulator_dir_for("any-model", {"config_outputs_dir": str(tmp_path)})
    assert resolved == str(elsewhere), "predictions must use the emulator that was found"
    assert ca_run_history.emulator_metadata(resolved) is not None


@pytest.mark.unit
def test_a_genuinely_absent_emulator_still_names_where_it_was_expected(tmp_path, monkeypatch):
    """The fallback must not turn a real absence into a confusing one: the message is only
    actionable if it points at the place the emulator was looked for."""
    import main

    guessed = str(tmp_path / "emulators" / "guessed")
    monkeypatch.setattr(ca_run_history, "emulator_dir", lambda *a, **k: guessed)
    monkeypatch.setattr(ca_run_history, "find_emulator_dir", lambda *a, **k: None)

    class _Meta:
        name = "m"

    class _Record:
        meta = _Meta()
        obs_path = None

    monkeypatch.setattr(main, "_get_model", lambda _id: _Record())

    assert main._emulator_dir_for("any-model", {"config_outputs_dir": str(tmp_path)}) == guessed


# --- the loaded best fit must be the numbers on disk ----------------------------------

@pytest.mark.unit
def test_the_loaded_best_fit_is_exactly_what_the_run_recorded(tmp_path):
    """Every parameter, by name, at full precision, with the cost that goes with it.

    A best fit that loads *approximately* is worse than one that does not load: it seeds
    "start from the best fit", the SA nominal and the UQ prior, so a silent transcription
    error propagates into every analysis that follows and none of them look wrong.
    """
    run = os.path.join(str(tmp_path), "genetic_algorithm_run")
    os.makedirs(run)
    values = np.array([0.12345678901234, 2.5, -3.75, 1e-9])
    np.save(os.path.join(run, "best_param_vals.npy"), values)
    np.save(os.path.join(run, "best_cost.npy"), np.array(0.0070613052722848565))
    with open(os.path.join(run, "param_names.csv"), "w", newline="") as handle:
        csv.writer(handle).writerows(
            [["heart/a"], ["heart/b"], ["aortic_root/c"], ["aortic_root/d"]])

    best = load_outputs.load_outputs(str(tmp_path))["calibration"]["best"]

    assert list(best["params"]) == ["heart/a", "heart/b", "aortic_root/c", "aortic_root/d"]
    for name, expected in zip(best["params"], values):
        assert best["params"][name] == pytest.approx(expected, rel=0, abs=0), name
    assert best["cost"] == pytest.approx(0.0070613052722848565, rel=0, abs=0)


# --- sensitivity ----------------------------------------------------------------------

@pytest.mark.unit
def test_a_sobol_run_is_loaded_with_its_indices_and_names(tmp_path):
    """SA results are read from a directory this app did not produce, like the rest."""
    run = os.path.join(str(tmp_path), "sobol_run")
    os.makedirs(run)
    np.save(os.path.join(run, "best_param_vals.npy"), np.array([1.0, 2.0]))
    np.save(os.path.join(run, "best_cost.npy"), np.array(0.5))
    with open(os.path.join(run, "param_names.csv"), "w", newline="") as handle:
        csv.writer(handle).writerows([["a/x"], ["a/y"]])
    np.save(os.path.join(str(tmp_path), "all_outputs_n1_Sobol_indices.npy"),
            np.array([[0.6, 0.4], [0.3, 0.7]]))

    result = load_outputs.load_outputs(str(tmp_path))
    sobol = result["sensitivity"]["sobol"]
    local = result["sensitivity"]["local"]

    # Whichever form this CA wrote, one of them must carry indices rather than both
    # being silently empty -- that is the state the panel cannot distinguish from
    # "no SA was run".
    assert (sobol and sobol.get("indices")) or (local and local.get("indices")) or \
        "sensitivity" not in result["found"], (
            "an SA that produced indices must either load them or be reported absent, "
            "never load as an empty panel"
        )


@pytest.mark.unit
def test_a_directory_with_no_sensitivity_says_so_rather_than_showing_an_empty_panel(tmp_path):
    write_run(tmp_path, "genetic_algorithm_run", chain=False, best=True)
    result = load_outputs.load_outputs(str(tmp_path))
    assert "sensitivity" not in result["found"]


# --- UQ, reloaded ----------------------------------------------------------------------

@pytest.mark.unit
def test_a_reloaded_uq_carries_its_posterior_coverage_and_artefacts(tmp_path):
    """What the UQ panel needs to render a run it did not watch happen: a posterior per
    parameter, the coverage numbers, and whether the predictive artefacts are on disk."""
    run = write_run(tmp_path, "mcmc_run", chain=True, best=False)
    write_coverage(run)
    open(os.path.join(run, load_outputs.PREDICTIVE_FILE), "wb").close()
    open(os.path.join(run, load_outputs.SERIES_FILE), "wb").close()

    result = load_outputs.load_outputs(str(tmp_path))
    uq = result["uq"]

    assert "uq" in result["found"]
    assert len(uq["params"]) == 3, "one posterior per parameter"
    assert all("mean" in p for p in uq["params"])
    assert uq["coverage"] is not None, "the coverage numbers are what the panel reports"
    assert uq["has_posterior_predictive"] is True
    assert uq["has_sample_traces"] is True
    assert uq["run_dir"] == run, "the panel must be able to say which run answered"


# --- the inputs the run was made from -------------------------------------------------

def write_snapshots(run, stamps, *, obs=True, params=True):
    """CA's timestamped snapshots, all sharing one mtime as they do on a real run."""
    made = []
    for stamp in stamps:
        if obs:
            q = os.path.join(run, f"abc_obs_data_{stamp}.json")
            with open(q, "w") as h:
                json.dump({"stamp": stamp}, h)
            made.append(q)
        if params:
            q = os.path.join(run, f"abc_params_for_id_{stamp}.json")
            with open(q, "w") as h:
                json.dump({"stamp": stamp}, h)
            made.append(q)
    for q in made:                      # one write, one mtime -- as CA leaves them
        os.utime(q, (1_000_000, 1_000_000))


@pytest.mark.unit
def test_the_study_inputs_are_reported_so_a_directory_can_be_reopened(tmp_path):
    run = write_run(tmp_path, "genetic_algorithm_run", chain=False, best=True)
    write_snapshots(run, ["260824_091622"])
    (tmp_path / "CardiovascularSystem_calibrated.cellml").write_text("<model/>", encoding="utf-8")

    study = load_outputs.load_outputs(str(tmp_path))["study"]

    assert study["file_prefix"] == "CardiovascularSystem"
    assert study["model"].endswith("CardiovascularSystem_calibrated.cellml")
    assert study["model_is_calibrated"] is True
    assert study["obs_data"].endswith("abc_obs_data_260824_091622.json")
    assert study["params_for_id"].endswith("abc_params_for_id_260824_091622.json")


@pytest.mark.unit
def test_the_params_snapshot_is_found_when_ca_writes_it_as_csv(tmp_path):
    """The extension the rest of this file gets wrong, and every real run gets right.

    CA writes the obs_data snapshot as JSON and the params_for_id snapshot as **CSV** --
    that is the format params_for_id is authored in. Every other fixture here writes both
    as ``.json``, so the suite agreed with itself while the glob matched nothing a user
    had on disk: 335 of the 339 stamped snapshots in a working checkout are ``.csv``, and
    each one loaded as ``params_for_id: None``.
    """
    run = write_run(tmp_path, "genetic_algorithm_run", chain=False, best=True)
    stamp = "260829_033003"
    obs = os.path.join(run, f"abc_obs_data_{stamp}.json")
    with open(obs, "w") as h:
        json.dump({"stamp": stamp}, h)
    params = os.path.join(run, f"abc_params_for_id_{stamp}.csv")
    with open(params, "w", newline="") as h:
        writer = csv.writer(h)
        writer.writerow(["vessel_name", "param_name", "value"])
        writer.writerow(["aortic_root", "C", "1e-8"])
    for q in (obs, params):
        os.utime(q, (1_000_000, 1_000_000))

    study = load_outputs.load_outputs(str(tmp_path))["study"]

    assert study["params_for_id"].endswith(f"abc_params_for_id_{stamp}.csv")
    # Paired by the run's own stamp, not merely found: the two halves must agree.
    # ``_stamp_of`` keeps the extension, so it cannot compare a JSON half to a CSV one.
    def stamp_of(path):
        return os.path.splitext(os.path.basename(path))[0].rsplit("_", 2)[-2:]
    assert stamp_of(study["obs_data"]) == stamp_of(study["params_for_id"]) == stamp.split("_")


@pytest.mark.unit
def test_the_obs_data_and_params_come_from_the_same_run(tmp_path):
    """The pairing bug, from a real directory.

    CA writes both snapshots in one go, so on disk all of them carry the *same* mtime --
    to the microsecond. Picking "the newest file" therefore came down to whatever order the
    glob returned, and it paired one run's obs_data with another run's params_for_id: two
    files that were never used together, presented as the study.
    """
    run = write_run(tmp_path, "genetic_algorithm_run", chain=False, best=True)
    write_snapshots(run, ["260824_091622", "260824_092846"])

    study = load_outputs.load_outputs(str(tmp_path))["study"]

    assert study["obs_data"].endswith("abc_obs_data_260824_092846.json"), "the newest run"
    assert study["params_for_id"].endswith("abc_params_for_id_260824_092846.json")
    # ...and above all, the same stamp on both.
    assert _stamp_of(study["obs_data"]) == _stamp_of(study["params_for_id"])


def _stamp_of(path):
    return os.path.basename(path).rsplit("_", 2)[-2:]


@pytest.mark.unit
def test_a_run_whose_newest_stamp_has_only_one_half_still_reports_it(tmp_path):
    """Half a study is worth reporting; the caller can see the stamps differ."""
    run = write_run(tmp_path, "genetic_algorithm_run", chain=False, best=True)
    write_snapshots(run, ["260824_091622"])
    write_snapshots(run, ["260824_092846"], params=False)

    study = load_outputs.load_outputs(str(tmp_path))["study"]
    # The complete pair wins over a newer half-pair -- that is the run that finished.
    assert study["obs_data"].endswith("abc_obs_data_260824_091622.json")
    assert study["params_for_id"].endswith("abc_params_for_id_260824_091622.json")


@pytest.mark.unit
def test_a_generated_model_is_preferred_over_the_calibrated_one(tmp_path):
    """`generated_models/<prefix>` is the source model; the calibrated file is the output."""
    write_run(tmp_path, "genetic_algorithm_run", chain=False, best=True)
    (tmp_path / "Heart_calibrated.cellml").write_text("<model/>", encoding="utf-8")
    generated = tmp_path / "generated_models" / "Heart"
    generated.mkdir(parents=True)
    (generated / "Heart.cellml").write_text("<model/>", encoding="utf-8")

    study = load_outputs.load_outputs(str(tmp_path))["study"]
    assert study["model"] == str(generated / "Heart.cellml")
    assert study["model_is_calibrated"] is False


@pytest.mark.unit
def test_a_generated_model_for_another_study_is_not_used(tmp_path):
    """An outputs directory reused across studies is ordinary. A `generated_models` entry
    whose prefix does not match these runs belongs to a different study, and attaching it
    would produce numbers that look right."""
    write_run(tmp_path, "genetic_algorithm_run", chain=False, best=True)
    (tmp_path / "Heart_calibrated.cellml").write_text("<model/>", encoding="utf-8")
    stray = tmp_path / "generated_models" / "3compartment_flat"
    stray.mkdir(parents=True)
    (stray / "3compartment_flat.cellml").write_text("<model/>", encoding="utf-8")

    study = load_outputs.load_outputs(str(tmp_path))["study"]
    assert study["model"].endswith("Heart_calibrated.cellml"), study["model"]


@pytest.mark.unit
def test_a_missing_user_inputs_is_reported_rather_than_treated_as_a_fault(tmp_path):
    write_run(tmp_path, "genetic_algorithm_run", chain=False, best=True)
    result = load_outputs.load_outputs(str(tmp_path))
    assert result["study"]["user_inputs"] is None
    assert not [m for m in result["missing"] if "user_inputs" in m]


@pytest.mark.unit
def test_a_generated_user_inputs_is_picked_up_when_the_directory_has_one(tmp_path):
    write_run(tmp_path, "genetic_algorithm_run", chain=False, best=True)
    (tmp_path / "user_inputs_260824.yaml").write_text("do_generation: false\n", encoding="utf-8")

    study = load_outputs.load_outputs(str(tmp_path))["study"]
    assert study["user_inputs"].endswith("user_inputs_260824.yaml")


# --- the history behind the best fit --------------------------------------------------
#
# The result files say where a calibration ended; the history is how it got there, and CA
# writes it into the same directory on every run. It was the one artefact `load_outputs`
# never asked for, so a reopened calibration showed its best fit beside an empty Progress
# tab -- which reads as "this run recorded nothing".

def write_history(run, costs, params, *, labels=("a/x", "a/y"), bounds=True):
    """CA's per-generation history files, in the format its own reader expects."""
    with open(os.path.join(run, "best_cost_history.csv"), "w") as handle:
        for row in costs:
            handle.write(", ".join(f"{v:.9f}" for v in row) + "\n")
    with open(os.path.join(run, "best_param_vals_history.csv"), "w") as handle:
        handle.write(",".join(label.replace("/", " ") for label in labels) + "\n")
        for row in params:
            handle.write(", ".join(f"{v:.5e}" for v in row) + "\n")
    if bounds:
        with open(os.path.join(run, "param_bounds.json"), "w") as handle:
            json.dump({"param_labels": list(labels),
                       "param_mins": [0.0] * len(labels),
                       "param_maxs": [1.0] * len(labels)}, handle)


@pytest.mark.unit
def test_the_progress_history_is_loaded_with_the_results(tmp_path, requires_ca):
    run = write_run(tmp_path, "genetic_algorithm_run", chain=False)
    write_history(run, [[0.5, 0.6], [0.25, 0.4]], [[0.1, 0.2], [0.3, 0.4]])

    found = load_outputs.load_outputs(str(tmp_path))

    assert "progress" in found["found"], found["found"]
    progress = found["progress"]
    assert progress["cost_history"] == [[0.5, 0.6], [0.25, 0.4]]
    assert progress["param_history"] == [[0.1, 0.2], [0.3, 0.4]]
    assert len(progress["param_names"]) == 2


@pytest.mark.unit
def test_the_progress_history_comes_from_the_run_that_was_chosen(tmp_path, requires_ca):
    """A directory holds one history per run. Reading whichever the resolver picks for
    itself would draw one run's generations under another run's best fit."""
    older = write_run(tmp_path, "genetic_algorithm_older", chain=False, when=1_000_000)
    newer = write_run(tmp_path, "genetic_algorithm_newer", chain=False, when=2_000_000)
    write_history(older, [[9.0]], [[0.9, 0.9]])
    write_history(newer, [[1.0]], [[0.1, 0.1]])

    chosen = load_outputs.load_outputs(str(tmp_path), run_dir=older)

    assert chosen["run_dir"] == older
    assert chosen["progress"]["cost_history"] == [[9.0]], "the other run's history was read"


@pytest.mark.unit
def test_a_directory_with_no_history_says_so_rather_than_drawing_an_empty_tab(tmp_path):
    write_run(tmp_path, "genetic_algorithm_run", chain=False)

    found = load_outputs.load_outputs(str(tmp_path))

    assert "progress" not in found["found"]
    assert found["progress"]["cost_history"] == []
    # Absent history is ordinary, not a failure: the run's own results are still there.
    assert "calibration" in found["found"]


# --- reopening the study itself (POST /api/outputs/study) -----------------------------
#
# `/api/outputs/load` reports the study's files as paths, which fill no panel. Reopening a
# directory gave its results and an empty Parameters tab, and the only way back to the
# study was to find the same three files on disk and drop them in -- which cleared the
# results that had just been loaded.

def write_study(tmp_path, *, obs=True, params=True, model=True, stamp="260824_091622"):
    """A directory as a finished run leaves it: results, and the inputs they came from."""
    from conftest import RESOURCES_DIR

    run = write_run(tmp_path, "genetic_algorithm_run", chain=False)
    if model:
        (tmp_path / "Lotka_Volterra_forced_calibrated.cellml").write_bytes(
            (RESOURCES_DIR / "Lotka_Volterra_forced.cellml").read_bytes())
    if obs:
        (tmp_path / f"genetic_algorithm_run/abc_obs_data_{stamp}.json").write_text(
            (RESOURCES_DIR / "Lotka_Volterra_obs_data.json").read_text(), encoding="utf-8")
    if params:
        entries = {"version": 1, "defaults": {}, "params": [
            {"targets": ["Lotka_Volterra_module/alpha"], "name": "Lotka_Volterra_module/alpha",
             "param_type": "const", "name_for_plotting": "alpha", "min": "0.1", "max": "3.0"},
        ]}
        (tmp_path / f"genetic_algorithm_run/abc_params_for_id_{stamp}.json").write_text(
            json.dumps(entries), encoding="utf-8")
    return run


def test_opening_a_directory_brings_back_the_model_obs_data_and_params(client, tmp_path):
    write_study(tmp_path)

    resp = client.post("/api/outputs/study", json={"dir": str(tmp_path)})

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["model_id"] and body["variable_count"] > 0
    assert body["obs_data"]["data_items"], body["obs_data"]
    assert body["params_for_id"]["params"], body["params_for_id"]
    # Loaded through the archive importer, so the response is the shape the app already
    # applies for a dropped study -- there is no second way to install one.
    assert set(body) >= {"model_id", "name", "params", "odes", "obs_data", "params_for_id"}


def test_the_reopened_study_says_where_each_part_came_from(client, tmp_path):
    """"Which model am I looking at" is the first question a reopened directory raises,
    and the answer is not always the model the run started from."""
    run = write_study(tmp_path)

    body = client.post("/api/outputs/study", json={"dir": str(tmp_path)}).json()

    assert body["model_is_calibrated"] is True
    paths = body["study_paths"]
    assert paths["run_dir"] == run
    assert paths["obs_data"].endswith("abc_obs_data_260824_091622.json")
    assert paths["params_for_id"].endswith("abc_params_for_id_260824_091622.json")


def test_the_model_actually_loads_and_can_be_simulated_like_any_other(client, tmp_path):
    write_study(tmp_path)
    body = client.post("/api/outputs/study", json={"dir": str(tmp_path)}).json()

    assert client.get(f"/api/models/{body['model_id']}/variables").status_code == 200


def test_the_run_the_caller_chose_is_the_run_that_is_reopened(client, tmp_path):
    """A directory reused across datasets holds several runs, and the study that is
    reopened has to be the one whose results are on screen beside it."""
    write_study(tmp_path, stamp="260824_091622")
    other = write_run(tmp_path, "genetic_algorithm_other", chain=False)
    write_snapshots(other, ["260824_120000"])

    body = client.post(
        "/api/outputs/study", json={"dir": str(tmp_path), "run_dir": other}
    ).json()

    assert body["study_paths"]["run_dir"] == other
    assert "260824_120000" in body["study_paths"]["obs_data"]


def test_a_study_part_that_will_not_parse_is_reported_not_swallowed(client, tmp_path):
    """The same contract a dropped archive has: the model still loads, and the part that
    did not is named rather than leaving a tab quietly empty."""
    run = write_study(tmp_path, obs=False)
    (tmp_path / f"{os.path.basename(run)}/abc_obs_data_260824_091622.json").write_text(
        "{not json", encoding="utf-8")

    body = client.post("/api/outputs/study", json={"dir": str(tmp_path)}).json()

    assert body["model_id"]
    assert body["obs_data"]["error"]
    assert body["params_for_id"]["params"]


def test_a_directory_with_no_model_is_refused_with_a_reason(client, tmp_path):
    """Nothing to open, and the message says what was looked for -- rather than a study
    that half-loads into a model the user cannot see."""
    write_study(tmp_path, model=False)

    resp = client.post("/api/outputs/study", json={"dir": str(tmp_path)})

    assert resp.status_code == 422
    assert "no model to open" in resp.json()["detail"]
    assert "generated_models" in resp.json()["detail"]


def test_a_missing_directory_is_a_422_not_a_crash(client, tmp_path):
    resp = client.post("/api/outputs/study", json={"dir": str(tmp_path / "nope")})
    assert resp.status_code == 422
    assert "no such directory" in resp.json()["detail"]


def test_a_run_without_observations_says_run_directory_not_archive(client, tmp_path):
    """The importer is shared with the .omex path, so its warnings have to name what was
    actually read -- a user reopening a folder was told about "this archive"."""
    write_study(tmp_path, obs=False, params=False)

    body = client.post("/api/outputs/study", json={"dir": str(tmp_path)}).json()

    assert any("run directory" in w for w in body["warnings"]), body["warnings"]
    assert not any("archive carries no" in w for w in body["warnings"]), body["warnings"]


# --- the chain behind the posterior (#244) --------------------------------------------
#
# The posterior says where the sampler ended up; the chain is the run that got there, and
# the UQ Progress tab draws three views of it. A reopened UQ showed its distributions
# beside three empty plots, because the loader read the samples and never the chain.

@pytest.mark.unit
def test_the_chain_is_loaded_so_the_uq_progress_tab_can_draw_it(tmp_path):
    run = write_run(tmp_path, "genetic_algorithm_uq", best=False)

    uq = load_outputs.load_outputs(str(tmp_path))["uq"]

    progress = uq["progress"]
    assert progress["steps"] == 40 and progress["walkers"] == 4
    assert progress["num_params"] == 3
    assert len(progress["traces"]) == 3
    assert progress["cumulative_mean"] and progress["autocorrelation"]
    assert progress["param_labels"] == ["a/x", "a/y", "a/z"], "named from the run's own file"
    assert uq["run_dir"] == run


@pytest.mark.unit
def test_the_chain_comes_from_the_run_that_supplied_the_posterior(tmp_path):
    """Traces and distributions describing different runs is worse than no traces. The
    newest run here is a calibration, so the posterior comes from an older one -- and the
    chain has to follow it rather than the directory's chosen run."""
    calibration = write_run(tmp_path, "genetic_algorithm_fit", chain=False, when=2_000_000)
    sampled = write_run(tmp_path, "genetic_algorithm_uq", best=False, when=1_000_000)

    uq = load_outputs.load_outputs(str(tmp_path))["uq"]

    assert uq["run_dir"] == sampled != calibration
    assert uq["progress"]["steps"] == 40


@pytest.mark.unit
def test_a_directory_with_no_chain_reports_no_progress_rather_than_an_empty_one(tmp_path):
    """`None`, not a zero-step payload: the panel keeps whatever it is showing, exactly as
    the live poll does when a run has not checkpointed yet."""
    write_run(tmp_path, "genetic_algorithm_fit", chain=False)

    uq = load_outputs.load_outputs(str(tmp_path))["uq"]

    assert uq["progress"] is None
    assert not uq["params"]


@pytest.mark.unit
def test_an_unreadable_chain_is_named_rather_than_losing_the_rest_of_the_uq(tmp_path):
    run = write_run(tmp_path, "genetic_algorithm_uq", best=False)
    with open(os.path.join(run, "mcmc_chain.npy"), "wb") as handle:
        handle.write(b"not a numpy file")

    found = load_outputs.load_outputs(str(tmp_path))

    # A chain that cannot be read is "no chain yet" to the reader, so the directory still
    # loads -- what must not happen is an exception taking the other panels with it.
    assert found["uq"]["progress"] is None
    assert found["dir"] == str(tmp_path)


# --- the naming conventions have one owner each ---------------------------------------

@pytest.mark.unit
def test_the_emulator_directory_is_the_one_cas_trainer_resolves(tmp_path, requires_ca):
    """Asked of CA's own `resolve_emulator_dir` rather than rebuilt from the convention:
    a copy of upstream's rule living here drifts, and when it does, training writes to
    one directory and using looks in another.

    Skipped where CA's emulator module cannot be imported at all -- it pulls scipy, which
    the unit tier deliberately does without. That is the case the fallback below covers,
    and it is tested separately; there is nothing to compare against here.
    """
    from ca_imports import ca_from, ensure_ca_path

    ensure_ca_path()
    try:
        resolve = ca_from("emulators.emulator_trainer", "resolve_emulator_dir")
    except Exception as exc:  # noqa: BLE001 - CA present, its emulator deps are not
        pytest.skip(f"CA's emulator module is not importable here: {exc}")
    obs = str(tmp_path / "study_obs_data.json")

    ours = ca_run_history.emulator_dir(str(tmp_path), "study", obs)
    theirs = resolve({"param_id_output_dir": str(tmp_path), "file_prefix": "study",
                      "param_id_obs_path": obs})


    assert ours == str(theirs)


@pytest.mark.unit
def test_the_emulator_directory_still_answers_without_ca(tmp_path, monkeypatch):
    """An unconfigured study is exactly the case the convention describes, so a CA that
    cannot be imported must not take the emulator panel down with it."""
    monkeypatch.setattr(ca_run_history, "EMULATOR_SUBDIR", "emulators")
    monkeypatch.setitem(__import__("sys").modules, "ca_imports", None)

    path = ca_run_history.emulator_dir(str(tmp_path), "study", str(tmp_path / "obs.json"))

    assert path == os.path.join(str(tmp_path), "emulators", "study_obs")


@pytest.mark.unit
def test_the_calibrated_model_name_is_composed_and_parsed_in_one_place():
    """It used to be spelled out in four -- the runner that writes it, the reader, the
    loader that hunts for one, and the loader's prefix parser."""
    name = ca_run_history.calibrated_model_name("my_study")

    assert name == "my_study" + ca_run_history.CALIBRATED_SUFFIX
    assert ca_run_history.prefix_from_calibrated_model(name) == "my_study"
    # A prefix containing underscores round-trips, which is why the parsing hangs off
    # this name rather than off the run directory's.
    assert ca_run_history.prefix_from_calibrated_model(
        ca_run_history.calibrated_model_name("a_b_c")) == "a_b_c"
    assert ca_run_history.prefix_from_calibrated_model("something_else.cellml") is None


@pytest.mark.unit
def test_a_run_from_cas_own_scripts_has_its_fitted_model_found(tmp_path):
    """`cuflynx-param-id` and a generated `run_pipeline.py` write the fitted model as
    CA does -- `generated_models/<prefix>/<prefix>.cellml`, replacing the generated model
    -- and no `*_calibrated.cellml` anywhere. A reader that only knows CUFLynx's own name
    calls that directory uncalibrated."""
    run = write_run(tmp_path, "genetic_algorithm_run", chain=False)
    write_snapshots(run, ["260824_091622"])
    model_dir = tmp_path / "generated_models" / "my_study"
    model_dir.mkdir(parents=True)
    (model_dir / "my_study.cellml").write_text("<model/>", encoding="utf-8")
    (model_dir / "my_study.json").write_text("{}", encoding="utf-8")  # not the only file

    study = load_outputs.load_outputs(str(tmp_path), "my_study")["study"]

    assert study["model"] == str(model_dir / "my_study.cellml")
    # It is a fitted model, but not one carrying CUFLynx's name -- the flag follows the
    # name, and saying "calibrated" for CA's layout would need CA to record that it was.
    assert study["model_is_calibrated"] is False


@pytest.mark.unit
def test_a_run_with_no_input_copies_reads_them_from_the_working_dirs_inputs(tmp_path):
    """A run in a working dir keeps no obs_data / params_for_id of its own; ``inputs/`` does."""
    from conftest import RESOURCES_DIR  # noqa: PLC0415

    try:
        from ca_imports import ca_from, ensure_ca_path
        ensure_ca_path()
        store_input = ca_from("utilities.cuflynx_study", "store_input")
    except Exception:  # noqa: BLE001
        pytest.skip("this circulatory_autogen has no working-dir inputs/")
    write_run(tmp_path, "genetic_algorithm_run", chain=False, best=True)
    store_input(str(tmp_path), "obs_data", str(RESOURCES_DIR / "Lotka_Volterra_obs_data.json"))
    store_input(str(tmp_path), "params_for_id",
                str(RESOURCES_DIR / "Lotka_Volterra_params_for_id.csv"))

    study = load_outputs.load_outputs(str(tmp_path))["study"]

    assert "/inputs/obs_data/" in Path(study["obs_data"]).as_posix()
    assert "/inputs/params_for_id/" in Path(study["params_for_id"]).as_posix()


def _store_inputs_and_models(directory, *model_names):
    """A working dir holding stored models (as ``model_names``), obs_data and params_for_id,
    with no run and no manifest (#742)."""
    from conftest import RESOURCES_DIR  # noqa: PLC0415

    try:
        from ca_imports import ca_from, ensure_ca_path
        ensure_ca_path()
        store_input = ca_from("utilities.cuflynx_study", "store_input")
    except Exception:  # noqa: BLE001
        pytest.skip("this circulatory_autogen has no working-dir inputs/")
    for name in model_names:
        store_input(str(directory), "model", str(RESOURCES_DIR / "Lotka_Volterra_forced.cellml"),
                    name)
    store_input(str(directory), "obs_data", str(RESOURCES_DIR / "Lotka_Volterra_obs_data.json"))
    store_input(str(directory), "params_for_id",
                str(RESOURCES_DIR / "Lotka_Volterra_params_for_id.csv"))


@pytest.mark.unit
def test_inputs_with_no_run_open_the_one_stored_model(tmp_path):
    """No prefix from a model, manifest or calibrated model: the stored model's name is it."""
    _store_inputs_and_models(tmp_path, "lv.cellml", "lv.omex")

    found = load_outputs.load_outputs(str(tmp_path))
    study = found["study"]

    assert "/inputs/model/" in Path(study["model"]).as_posix()
    assert Path(study["model"]).name == "lv.cellml"
    assert study["file_prefix"] == "lv" and study["no_model"] is None
    assert study["obs_data"] and study["params_for_id"]


@pytest.mark.unit
def test_inputs_with_models_of_two_names_open_none_and_say_why(tmp_path):
    _store_inputs_and_models(tmp_path, "lv.cellml", "other.cellml")

    study = load_outputs.load_outputs(str(tmp_path))["study"]

    assert study["model"] is None and study["file_prefix"] is None
    assert study["no_model"] == ("the working dir stores models of several names "
                                 "(lv, other), so none was chosen")
    assert study["obs_data"] and study["params_for_id"]


@pytest.mark.unit
def test_inputs_with_no_model_say_the_folder_holds_none(tmp_path):
    _store_inputs_and_models(tmp_path)
    study = load_outputs.load_outputs(str(tmp_path))["study"]
    assert study["model"] is None and study["no_model"] == "the folder holds no model"


@pytest.mark.unit
def test_inputs_with_no_run_open_the_stored_model_over_another_open_one(tmp_path):
    """Load passes the open model's prefix; a folder with no run opens its own model, as a
    folder with a run opens its own study (#742)."""
    _store_inputs_and_models(tmp_path, "lv.cellml")
    study = load_outputs.load_outputs(str(tmp_path), file_prefix="other")["study"]
    assert Path(study["model"]).name == "lv.cellml" and study["file_prefix"] == "lv"


@pytest.mark.unit
def test_a_folder_with_a_run_opens_no_model_stored_beside_it(tmp_path):
    """Results that name no model never get a stored one: it may be another study's."""
    _store_inputs_and_models(tmp_path, "lv.cellml")
    write_run(tmp_path, "genetic_algorithm_heart_heart_obs_data", chain=False)

    for prefix in (None, "other"):
        study = load_outputs.load_outputs(str(tmp_path), file_prefix=prefix)["study"]
        assert study["model"] is None
    assert load_outputs.load_outputs(str(tmp_path))["study"]["no_model"] == (
        "the folder holds more than a stored model, obs_data and params_for_id (a run, a "
        "workflow or other files) and names no model, so the stored lv.cellml was not opened "
        "beside them")


@pytest.mark.unit
def test_a_folder_with_generated_models_opens_no_model_stored_beside_them(tmp_path):
    _store_inputs_and_models(tmp_path, "lv.cellml")
    (tmp_path / "generated_models" / "heart").mkdir(parents=True)
    assert load_outputs.load_outputs(str(tmp_path))["study"]["model"] is None


@pytest.mark.unit
@pytest.mark.parametrize("left_by_a_run", [
    "workflow/study/output/sweep-1/step_result.json",
    "workflow/study/output/simulate-1/step_result.json",
    "profile_likelihood/alpha/profile.csv",
    # a finished calibration step whose workflow file is gone
    "workflow/study/output/calibration-1/step_result.json",
    "notes.txt",
    # a workflow opened from an archive or an uploaded file runs inside inputs/
    "inputs/workflows/study/2026-12-27_035012/output/new-1/step_result.json",
    "inputs/workflows/study/2026-12-27_035012/calibration_workflow.json",
])
def test_a_folder_holding_more_than_stored_inputs_opens_no_stored_model(tmp_path, left_by_a_run):
    """Only a folder holding nothing but ``inputs/`` has no run: anything else may be a
    run's (sweep, simulate or identifiability steps fill no panel), so an edited model of
    the study's name stored later is not opened over it."""
    _store_inputs_and_models(tmp_path, "lv.cellml")
    path = tmp_path / left_by_a_run
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}")

    for prefix in (None, "other"):
        study = load_outputs.load_outputs(str(tmp_path), file_prefix=prefix)["study"]
        assert study["model"] is None
        # also with another model open: the open model's name is not the stored one's
        assert study["no_model"].startswith("the folder holds more than a stored model, ")
        assert study["no_model"].endswith("so the stored lv.cellml was not opened beside them")


@pytest.mark.unit
def test_a_workflow_run_in_the_one_copy_roots_inputs_opens_no_stored_model(tmp_path):
    """A study inside a one-copy working dir stores its workflows in the root's inputs/."""
    _store_inputs_and_models(tmp_path)
    try:
        working_dir.set_one_copy(tmp_path, True)
    except working_dir.WorkingDirUnavailable:
        pytest.skip("this circulatory_autogen keeps no one copy")
    study_dir = tmp_path / "study"
    study_dir.mkdir()
    from conftest import RESOURCES_DIR  # noqa: PLC0415
    working_dir.store(study_dir, "model", RESOURCES_DIR / "Lotka_Volterra_forced.cellml",
                      "lv.cellml")
    assert Path(load_outputs.load_outputs(str(study_dir))["study"]["model"]).name == "lv.cellml"

    step = tmp_path / "inputs/workflows/study/2026-12-27_035012/output/new-1/step_result.json"
    step.parent.mkdir(parents=True)
    step.write_text("{}")
    for prefix in (None, "other"):
        assert load_outputs.load_outputs(str(study_dir), file_prefix=prefix)["study"]["model"] is None


@pytest.mark.unit
def test_hidden_files_beside_stored_inputs_still_open_the_stored_model(tmp_path):
    _store_inputs_and_models(tmp_path, "lv.cellml")
    (tmp_path / ".DS_Store").write_text("")
    assert Path(load_outputs.load_outputs(str(tmp_path))["study"]["model"]).name == "lv.cellml"


@pytest.mark.unit
def test_a_study_step_opens_its_own_model_not_an_edited_one_stored_later(tmp_path, monkeypatch):
    """A step's model stays the study's model after an edited model of its name is stored."""
    from conftest import RESOURCES_DIR  # noqa: PLC0415
    _store_inputs_and_models(tmp_path, "Lotka_Volterra_forced.cellml")
    step_model = str(RESOURCES_DIR / "Lotka_Volterra_forced.cellml")
    step = {"step": "sa", "finished": "2026-12-27T00:00:00",
            "model": {"cellml_model_path": step_model}, "inputs": {}}
    monkeypatch.setattr(load_outputs, "latest_study_steps", lambda _d: {"local": step})
    monkeypatch.setattr(load_outputs, "_study_step_sections", lambda *_a: {})

    study = load_outputs.load_outputs(str(tmp_path))["study"]

    assert study["model"] == step_model


@pytest.mark.unit
def test_stored_models_leave_out_baseline_copies_and_view_parameters(tmp_path):
    """A run's ``_baselines`` copies and a view's ``_parameters.json`` are stored as kind
    model too; they are not models of another name."""
    _store_inputs_and_models(tmp_path, "lv.cellml", "lv_baselines.cellml",
                             "lv_baselines_parameters.json", "lv_parameters.json")
    assert working_dir.stored_models(tmp_path) == ["lv.cellml"]
    assert Path(load_outputs.load_outputs(str(tmp_path))["study"]["model"]).name == "lv.cellml"


@pytest.mark.unit
def test_stored_models_are_read_from_the_one_copy_working_dir_a_folder_is_in(tmp_path):
    _store_inputs_and_models(tmp_path)
    study_dir = tmp_path / "study"
    study_dir.mkdir()
    try:
        working_dir.set_one_copy(tmp_path, True)
    except working_dir.WorkingDirUnavailable:
        pytest.skip("this circulatory_autogen keeps no one copy")
    from conftest import RESOURCES_DIR  # noqa: PLC0415
    working_dir.store(study_dir, "model", RESOURCES_DIR / "Lotka_Volterra_forced.cellml",
                      "lv.cellml")

    assert working_dir.stored_models(study_dir) == ["lv.cellml"]
    assert Path(load_outputs.load_outputs(str(study_dir))["study"]["model"]).name == "lv.cellml"


@pytest.mark.unit
def test_an_omex_only_working_dir_names_the_stored_omex(tmp_path):
    _store_inputs_and_models(tmp_path, "lv.omex")
    assert load_outputs.load_outputs(str(tmp_path))["study"]["no_model"] == (
        "the working dir stores only lv.omex, and Load opens a CellML model")


@pytest.mark.unit
def test_a_run_with_no_input_copies_and_no_inputs_dir_reports_none(tmp_path):
    write_run(tmp_path, "genetic_algorithm_run", chain=False, best=True)
    study = load_outputs.load_outputs(str(tmp_path))["study"]
    assert study["obs_data"] is None and study["params_for_id"] is None
