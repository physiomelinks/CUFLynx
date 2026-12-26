"""A config becomes an obs_data document.

This is where the schema has to be right. The two things most worth pinning are
the **clamp conventions** -- current clamp carries a settling sub-experiment that
voltage clamp does not, and the stimulus is measured in a different
sub-experiment as a result -- and the **shape of params_to_change**, which CA
indexes positionally and which is therefore the one place this pipeline can
corrupt a run silently.

The corpus is CSV: what is under test is the obs_data a config produces, not
the format it was read from, and CSV needs no reader dependency.
"""

from __future__ import annotations

import numpy as np
import pytest

from obs_extract import ObsExtractError, build_obs_data, config as C, discover
from obs_extract_fixtures import ramp, step, write_csv

# Every extraction here builds a clamp command trace, which needs scipy.
pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("requires_scipy")]


def _ops():
    """Stand-ins with CA's signatures, so these tests need no CA."""

    def max_in_range(x, start_frac=0.0, end_frac=1.0, series_output=False):
        n = len(x)
        return float(np.max(x[int(n * start_frac):max(int(n * end_frac), 1)]))

    def first_time(t, V, series_output=False, spike_min_thresh=-10):
        return float(t[0])

    def always_nan(x):
        return float("nan")

    def explodes(x):
        raise RuntimeError("boom")

    return {"max_in_range": max_in_range, "first_time": first_time,
            "always_nan": always_nan, "explodes": explodes}


VARIABLES = {
    "params": ["soma/set_V", "soma/V_set", "soma/I_in", "soma/alpha"],
    "odes": ["soma/V"],
    "algebraic": ["soma/I_tot"],
    "all_names": ["soma/set_V", "soma/V_set", "soma/I_in", "soma/alpha",
                  "soma/V", "soma/I_tot"],
    "units": {},
}


def _corpus(root, n_sweeps=3, n=400):
    (root / "4AP").mkdir(exist_ok=True)
    sweeps = []
    for s in range(n_sweeps):
        im = step(n, 0.0, 20.0 * (s + 1), lo=100, hi=300)
        vm = step(n, -70.0, -70.0 + 8.0 * (s + 1), lo=100, hi=300)
        sweeps.append([vm, im])
    write_csv(root / "4AP" / "200926_001.1.Currentsteps.1.csv", sweeps, dt=1e-4)
    return root


def _config(root, *, stimulus="current", features=None, **group):
    cfg = C.new_config("demo", str(root))
    cfg = C.merge_scan(cfg, discover(str(root)))
    key = "4AP|Currentsteps"
    cfg["subprotocols"][key] = C.default_subprotocol(stimulus)
    cfg["subprotocols"][key].update(
        used=True,
        features=features if features is not None else [{
            "operation": "max_in_range", "unit": "milliV", "unit_confirmed": True,
            "operation_kwargs": {}, "std": {"mode": "absolute", "value": 4.0},
            "name_suffix": "vmax"}],
        **group)
    for d in cfg["datasets"]:
        d["used"] = True
    cfg["model_binding"].update(
        current_command_param="soma/I_in", voltage_command_param="soma/V_set",
        measured_voltage_variable="soma/V", measured_current_variable="soma/I_tot")
    cfg["model_binding"]["clamp_mode_param"] = {
        "qname": "soma/set_V", "voltage_value": 1.0, "current_value": 0.0}
    return cfg


def _build(cfg, **kw):
    return build_obs_data(cfg, operation_funcs=_ops(), variables=VARIABLES, **kw)


# ---------------------------------------------------------------------------
def test_one_sweep_becomes_one_experiment(tmp_path):
    doc, outcome = _build(_config(_corpus(tmp_path)))
    assert outcome.n_experiments == 3
    assert len(doc["protocol_info"]["sim_times"]) == 3
    assert len(doc["data_items"]) == 3
    assert outcome.datasets_used == 1


def test_a_sweep_limit_is_honoured(tmp_path):
    doc, outcome = _build(_config(_corpus(tmp_path), sweep_limit=2))
    assert outcome.n_experiments == 2


def test_current_clamp_carries_a_settling_subexperiment(tmp_path):
    """pre_times 1.0 **and** a 1.0 s settle inside sim_times -- the settle is a
    sub-experiment as well as a pre-time, which is why the stimulus is index 1."""
    doc, _ = _build(_config(_corpus(tmp_path), stimulus="current"))
    info = doc["protocol_info"]
    assert info["pre_times"] == [1.0, 1.0, 1.0]
    assert all(len(s) == 2 and s[0] == 1.0 for s in info["sim_times"])
    assert all(item["subexperiment_idx"] == 1 for item in doc["data_items"])


@pytest.mark.parametrize("stimulus, start", [("current", 1.0), ("voltage", 0.0)])
def test_a_feature_that_is_a_time_is_on_the_model_s_clock(tmp_path, stimulus, start):
    """libcuflynx's time runs on from one sub-experiment to the next, after the warm-up, and
    the stimulus sub-experiment starts at the window (0.01 s into these sweeps)."""
    doc, _ = _build(_config(_corpus(tmp_path), stimulus=stimulus, features=[{
        "operation": "first_time", "unit": "second", "unit_confirmed": True,
        "operation_kwargs": {}, "name_suffix": "t"}]))
    assert [item["value"] for item in doc["data_items"]] == pytest.approx([start] * 3)


def test_voltage_clamp_has_one_subexperiment_and_no_pre_time(tmp_path):
    """A voltage clamp pins the membrane from the first sample, so there is
    nothing to settle."""
    cfg = _config(_corpus(tmp_path), stimulus="voltage", features=[{
        "operation": "max_in_range", "unit": "picoA", "unit_confirmed": True,
        "operation_kwargs": {}, "name_suffix": "imax"}])
    doc, _ = _build(cfg)
    info = doc["protocol_info"]
    assert info["pre_times"] == [0.0, 0.0, 0.0]
    assert all(len(s) == 1 for s in info["sim_times"])
    assert all(item["subexperiment_idx"] == 0 for item in doc["data_items"])


def test_the_command_trace_is_registered_and_pointed_at(tmp_path):
    doc, _ = _build(_config(_corpus(tmp_path)))
    info = doc["protocol_info"]
    traces = info["protocol_traces"]
    assert len(traces) == 3
    row = info["params_to_change"]["soma/I_in"][0]
    assert row[0] == 0.0, "no stimulus during the settle"
    assert row[1] in traces, "the stimulus sub-experiment names a trace"
    assert set(traces[row[1]]) == {"t", "values"}
    assert len(traces[row[1]]["t"]) == len(traces[row[1]]["values"])


def test_the_clamp_mode_switch_is_set_for_the_direction(tmp_path):
    current, _ = _build(_config(_corpus(tmp_path), stimulus="current"))
    assert current["protocol_info"]["params_to_change"]["soma/set_V"][0] == [0.0, 0.0]

    cfg = _config(_corpus(tmp_path), stimulus="voltage", features=[{
        "operation": "max_in_range", "unit": "picoA", "unit_confirmed": True,
        "operation_kwargs": {}}])
    voltage, _ = _build(cfg)
    assert voltage["protocol_info"]["params_to_change"]["soma/set_V"][0] == [1.0]


def test_the_unused_command_is_pinned_to_zero(tmp_path):
    """Under current clamp the voltage command must not be left to whatever the
    model's default is."""
    doc, _ = _build(_config(_corpus(tmp_path)))
    assert doc["protocol_info"]["params_to_change"]["soma/V_set"][0] == [0.0, 0.0]


def test_a_modulated_parameter_is_applied_only_during_the_stimulus(tmp_path):
    cfg = _config(_corpus(tmp_path), modulated_parameter="soma/alpha",
                  param_pre_value=1.0, param_stim_value=0.5)
    doc, _ = _build(cfg)
    assert doc["protocol_info"]["params_to_change"]["soma/alpha"][0] == [1.0, 0.5]


def test_a_sweep_named_twice_counts_once_and_one_that_is_missing_is_reported(tmp_path):
    cfg = _config(_corpus(tmp_path))
    cfg["datasets"][0]["sweep_indices"] = [2, 2, 7]
    doc, outcome = _build(cfg)
    assert outcome.sweeps_used == len(doc["protocol_info"]["sim_times"]) == 1
    assert [s["sweep"] for s in outcome.skipped] == [7]


def test_auto_means_leave_the_models_own_value_alone(tmp_path):
    cfg = _config(_corpus(tmp_path), modulated_parameter="soma/alpha",
                  param_stim_value=0.5)
    doc, outcome = build_obs_data(cfg, operation_funcs=_ops(), variables={
        **VARIABLES, "initial_values": {"soma/alpha": 0.02}})
    assert doc["protocol_info"]["params_to_change"]["soma/alpha"][0] == [0.02, 0.5]
    assert not any("own value" in w for w in outcome.warnings)


def test_auto_finds_the_value_under_a_connected_name(tmp_path):
    cfg = _config(_corpus(tmp_path), modulated_parameter="soma/alpha")
    doc, _ = build_obs_data(cfg, operation_funcs=_ops(), variables={
        **VARIABLES, "aliases": {"soma/alpha": "parameters/alpha_soma"},
        "initial_values": {"parameters/alpha_soma": 0.02}})
    assert doc["protocol_info"]["params_to_change"]["soma/alpha"][0] == [0.02, 0.02]


def test_auto_without_a_known_value_is_one_and_says_so(tmp_path):
    cfg = _config(_corpus(tmp_path), modulated_parameter="soma/alpha")
    doc, outcome = _build(cfg)
    assert doc["protocol_info"]["params_to_change"]["soma/alpha"][0] == [1.0, 1.0]
    assert any("soma/alpha" in w and "1.0" in w for w in outcome.warnings)


def test_recordings_that_do_not_set_a_parameter_keep_the_models_value():
    from obs_extract.build import Outcome, _finalise_params_to_change
    doc = {"protocol_info": {"sim_times": [[1, 1], [1, 1]],
                             "params_to_change": {"soma/g": {0: [0.3, 0.3]},
                                                  "soma/I_in": {0: [0.0, "trace"]}}}}
    outcome = Outcome()
    _finalise_params_to_change(doc, outcome, {"initial_values": {"soma/g": 0.02}})
    assert doc["protocol_info"]["params_to_change"] == {
        "soma/g": [[0.3, 0.3], [0.02, 0.02]], "soma/I_in": [[0.0, "trace"], [0.0, 0.0]]}
    assert outcome.warnings == [
        "soma/g is fixed at 0.02 where the recordings do not set it, "
        "so calibrating it has no effect there."]


def test_a_recording_made_in_a_drug_holds_the_parameter_there_throughout(tmp_path):
    """Equal pre and stimulus values, which is not the same as ``auto``.

    ``auto`` leaves the model's own value in place; a recording made in a drug
    needs the drug's value before the step as well as during it, since the cell
    was in the drug the whole time. Other groups keep the model's value, so
    baseline and drug recordings calibrate the other parameters together; this
    one is fixed in both.
    """
    cfg = _config(_corpus(tmp_path), modulated_parameter="soma/alpha",
                  param_pre_value=0.3, param_stim_value=0.3)
    doc, outcome = _build(cfg)
    assert doc["protocol_info"]["params_to_change"]["soma/alpha"][0] == [0.3, 0.3]
    assert not any("is fixed at" in w for w in outcome.warnings)


def test_params_to_change_is_dense_and_rectangular(tmp_path):
    """CA indexes it positionally; a ragged row is the one silent corruption."""
    doc, _ = _build(_config(_corpus(tmp_path)))
    info = doc["protocol_info"]
    n_exp = len(info["sim_times"])
    for key, rows in info["params_to_change"].items():
        assert len(rows) == n_exp, key
        for exp, row in enumerate(rows):
            assert len(row) == len(info["sim_times"][exp]), f"{key}[{exp}]"


# ---------------------------------------------------------------------------
def test_data_item_names_are_unique(tmp_path):
    doc, _ = _build(_config(_corpus(tmp_path)))
    names = [i["data_item_name"] for i in doc["data_items"]]
    assert len(names) == len(set(names))


def test_two_features_with_the_same_name_are_disambiguated(tmp_path):
    """CA reports a duplicate as a name collision, which names the consequence
    rather than the cause; better to never produce one."""
    feature = {"operation": "max_in_range", "unit": "milliV",
               "unit_confirmed": True, "operation_kwargs": {}, "name_suffix": "same"}
    doc, _ = _build(_config(_corpus(tmp_path), features=[dict(feature), dict(feature)]))
    names = [i["data_item_name"] for i in doc["data_items"]]
    assert len(names) == len(set(names))
    assert any(n.endswith("_2") for n in names)


def test_no_legacy_vocabulary_is_emitted(tmp_path):
    """``variable`` and ``name_for_plotting`` are migrated by CA with a
    deprecation warning, and the migration then trips #466's uniqueness rule --
    reported as a duplicate name, which is nowhere near the cause."""
    doc, _ = _build(_config(_corpus(tmp_path)))
    for item in doc["data_items"]:
        assert "variable" not in item
        assert "name_for_plotting" not in item
        assert item["data_item_name"]
        assert item["trace_name_for_plotting"]


def test_every_item_records_where_it_came_from(tmp_path):
    """In ``data_reference``, the key libcuflynx reads; it reads ``source`` only with a
    warning that the key has been replaced (CA #618)."""
    doc, _ = _build(_config(_corpus(tmp_path)))
    for item in doc["data_items"]:
        assert "source" not in item
        assert "sweep" in item["data_reference"]
        assert "Currentsteps" in item["data_reference"]
        assert "csv" in item["data_reference"]


def test_a_series_item_records_where_it_came_from(tmp_path):
    """The recorded sweep's own item carries its origin in ``data_reference`` too."""
    cfg = _config(_corpus(tmp_path), features=[{"operation": "series", "unit": "milliV",
                                                 "unit_confirmed": True}])
    doc, _ = _build(cfg, output_dir=str(tmp_path / "out"))
    series = [i for i in doc["data_items"] if i["data_type"] == "series"]
    assert series
    for item in series:
        assert "source" not in item
        assert "Currentsteps" in item["data_reference"]


def test_provenance_reaches_the_items(tmp_path):
    cfg = _config(_corpus(tmp_path))
    cfg["provenance"] = {"source_text": "Harvey Davis full dataset",
                         "species": "Rat", "location": "Stellate Ganglion"}
    doc, _ = _build(cfg)
    item = doc["data_items"][0]
    assert item["species"] == "Rat"
    assert item["location"] == "Stellate Ganglion"
    assert item["data_reference"].startswith("Harvey Davis full dataset")


def test_extraction_emits_no_prediction_items(tmp_path):
    """A calibration extraction invents no prediction -- the CLI hardcodes one
    per experiment. Only a validation recording becomes a prediction_item."""
    doc, _ = _build(_config(_corpus(tmp_path)))
    assert doc["prediction_items"] == []


def test_the_data_modifier_reaches_the_extracted_value(tmp_path):
    """The step is to -62 mV; with the LJP applied the observable must read
    -78.9, not -62."""
    plain, _ = _build(_config(_corpus(tmp_path, n_sweeps=1)))
    assert plain["data_items"][0]["value"] == pytest.approx(-62.0, abs=0.1)

    cfg = _config(_corpus(tmp_path, n_sweeps=1))
    cfg["data_modifiers"] = [
        {"name": "ljp", "target": "voltage", "modifier": "X - 16.9"}]
    shifted, _ = _build(cfg)
    assert shifted["data_items"][0]["value"] == pytest.approx(-78.9, abs=0.1)


@pytest.mark.parametrize(
    "spec,expected",
    [({"mode": "absolute", "value": 4.0}, 4.0),
     ({"mode": "fraction", "value": 0.1}, 6.2),
     (None, 6.2)],
)
def test_std_modes(tmp_path, spec, expected):
    feature = {"operation": "max_in_range", "unit": "milliV",
               "unit_confirmed": True, "operation_kwargs": {}}
    if spec is not None:
        feature["std"] = spec
    doc, _ = _build(_config(_corpus(tmp_path, n_sweeps=1), features=[feature]))
    assert doc["data_items"][0]["std"] == pytest.approx(expected, abs=0.05)


def test_an_unknown_std_mode_is_refused(tmp_path):
    feature = {"operation": "max_in_range", "unit": "milliV",
               "unit_confirmed": True, "std": {"mode": "vibes"}}
    with pytest.raises(ObsExtractError, match="unknown std mode"):
        _build(_config(_corpus(tmp_path), features=[feature]))


# ---------------------------------------------------------------------------
def test_a_feature_returning_nan_is_skipped_not_fatal(tmp_path):
    """An operation with nothing to return for a silent sweep is ordinary."""
    features = [
        {"operation": "always_nan", "unit": "milliV", "unit_confirmed": True},
        {"operation": "max_in_range", "unit": "milliV", "unit_confirmed": True,
         "name_suffix": "vmax"},
    ]
    doc, outcome = _build(_config(_corpus(tmp_path, n_sweeps=1), features=features))
    assert len(doc["data_items"]) == 1
    assert doc["data_items"][0]["operation"] == "max_in_range"


def test_an_operation_that_raises_is_recorded_and_skipped(tmp_path):
    features = [
        {"operation": "explodes", "unit": "milliV", "unit_confirmed": True},
        {"operation": "max_in_range", "unit": "milliV", "unit_confirmed": True},
    ]
    doc, outcome = _build(_config(_corpus(tmp_path, n_sweeps=1), features=features))
    assert len(doc["data_items"]) == 1
    assert any("boom" in s["reason"] for s in outcome.skipped)


def test_an_unknown_operation_is_recorded_and_skipped(tmp_path):
    features = [
        {"operation": "not_a_real_op", "unit": "milliV", "unit_confirmed": True},
        {"operation": "max_in_range", "unit": "milliV", "unit_confirmed": True},
    ]
    _, outcome = _build(_config(_corpus(tmp_path, n_sweeps=1), features=features))
    assert any("not_a_real_op" in s["reason"] for s in outcome.skipped)


def test_a_group_that_is_not_used_contributes_nothing(tmp_path):
    cfg = _config(_corpus(tmp_path))
    cfg["subprotocols"]["4AP|Currentsteps"]["used"] = False
    with pytest.raises(ObsExtractError, match="no data items"):
        _build(cfg)


def test_no_used_datasets_is_a_clear_error(tmp_path):
    cfg = _config(_corpus(tmp_path))
    for d in cfg["datasets"]:
        d["used"] = False
    with pytest.raises(ObsExtractError, match="nothing to extract"):
        _build(cfg)


def test_an_unreadable_file_is_skipped_with_its_reason(tmp_path):
    root = _corpus(tmp_path)
    (root / "4AP" / "broken.1.Currentsteps.1.csv").write_bytes(b"nope")
    cfg = _config(root)
    doc, outcome = _build(cfg)
    assert outcome.n_experiments == 3, "the good file still contributed"
    assert any("broken" in s["case_name"] for s in outcome.skipped)


def test_cancellation_is_reported_as_cancellation(tmp_path):
    """Not as "nothing was extractable" -- that sends the user looking for a
    fault in a config that was fine."""
    cfg = _config(_corpus(tmp_path))
    with pytest.raises(ObsExtractError, match="cancelled before any data item"):
        _build(cfg, cancelled=lambda: True)


def test_cancellation_part_way_keeps_what_was_already_extracted(tmp_path):
    """A thread cannot be terminated, so cancellation is cooperative: it is
    checked between sweeps and the work already done is not thrown away."""
    cfg = _config(_corpus(tmp_path, n_sweeps=3))
    calls = {"n": 0}

    def after_two_sweeps():
        # Checked once per dataset then once per sweep, so the 4th call is the
        # start of the third sweep.
        calls["n"] += 1
        return calls["n"] > 3

    doc, outcome = _build(cfg, cancelled=after_two_sweeps)
    assert 0 < outcome.n_experiments < 3
    assert doc["data_items"]
    assert any("cancelled part-way" in w for w in outcome.warnings), (
        "a partial result must be labelled as one")


def test_a_missing_binding_for_a_used_kind_is_refused(tmp_path):
    cfg = _config(_corpus(tmp_path))
    cfg["model_binding"]["current_command_param"] = None
    with pytest.raises(ObsExtractError, match="current_command_param"):
        _build(cfg)


def test_the_document_is_validated_by_cuflynx_before_it_is_returned(tmp_path):
    """So a bad extraction fails here, with the config on screen, rather than at
    the editor's Save."""
    import obs_data

    doc, _ = _build(_config(_corpus(tmp_path)))
    parsed = obs_data.parse_obs_data(doc)
    assert parsed.n_experiments == 3
    assert len(parsed.data_items) == 3


def test_an_undetected_stimulus_is_warned_about(tmp_path):
    """Every fractional range then means a fraction of the whole sweep, which is
    a different measurement than the one that was drawn."""
    root = tmp_path
    (root / "4AP").mkdir(exist_ok=True)
    n = 200
    write_csv(root / "4AP" / "flat.1.Currentsteps.1.csv",
              [[ramp(n, -70, -70), np.zeros(n)]], dt=1e-4)
    cfg = _config(root)
    _, outcome = _build(cfg)
    assert any("no stimulus was detected" in w for w in outcome.warnings)


def test_an_unreachable_ca_registry_is_named_as_the_cause(tmp_path):
    """Otherwise every feature is skipped for the same reason and the user is
    sent to inspect a feature list that is fine."""
    with pytest.raises(ObsExtractError, match="operation registry is unavailable"):
        build_obs_data(_config(_corpus(tmp_path)), operation_funcs=None,
                       variables=VARIABLES)


# ---------------------------------------------------------------------------
# A modifier reading another channel: the series-resistance correction.

RS_MV_PER_PA = 0.01112  # 11.12 MOhm


def _rs_corpus(root, n_sweeps=2, n=400):
    """Voltage clamp whose "Vm" channel is the command plus I*Rs, as on the
    Wistar .wcp recordings: steps of 20 mV carrying 1000 pA per step."""
    (root / "4AP").mkdir(exist_ok=True)
    sweeps = []
    for s in range(n_sweeps):
        im = step(n, 0.0, 1000.0 * (s + 1), lo=100, hi=300)
        command = step(n, -70.0, -70.0 + 20.0 * (s + 1), lo=100, hi=300)
        sweeps.append([command + RS_MV_PER_PA * im, im])
    write_csv(root / "4AP" / "200926_001.1.Currentsteps.1.csv", sweeps, dt=1e-4)
    return root


def _vc_config(root):
    return _config(root, stimulus="voltage", features=[{
        "operation": "max_in_range", "unit": "picoA", "unit_confirmed": True,
        "operation_kwargs": {}, "name_suffix": "imax"}])


def _command_peaks(doc):
    return [max(tr["values"]) for tr in doc["protocol_info"]["protocol_traces"].values()]


def test_the_series_resistance_correction_reaches_the_clamp_command(tmp_path):
    """Uncorrected, the fed command overshoots by Rs*I (11.1 and 22.2 mV here);
    with ``X - 0.01112 * current`` it is the command that was applied."""
    root = _rs_corpus(tmp_path)
    plain, _ = _build(_vc_config(root))
    assert _command_peaks(plain) == pytest.approx([-50.0 + 11.12, -30.0 + 22.24], abs=0.5)

    cfg = _vc_config(root)
    cfg["data_modifiers"] = [{"name": "series_resistance", "target": "voltage",
                              "modifier": f"X - {RS_MV_PER_PA} * current"}]
    corrected, _ = _build(cfg)
    assert _command_peaks(corrected) == pytest.approx([-50.0, -30.0], abs=0.5)


def test_a_modifier_reading_a_missing_channel_skips_the_dataset_by_name(tmp_path):
    cfg = _vc_config(_rs_corpus(tmp_path))
    cfg["data_modifiers"] = [{"name": "series_resistance", "target": "voltage",
                              "modifier": "X - 0.01112 * I_ref"}]
    lines = []
    with pytest.raises(ObsExtractError, match="no data items"):
        _build(cfg, log=lines.append)
    assert any("[skip]" in line and "series_resistance" in line and "'I_ref'" in line
               for line in lines)


# ---------------------------------------------------------------------------
# study_role: validation recordings are held out, as prediction_items.

def test_a_validation_group_is_held_out_as_prediction_items(tmp_path):
    doc, outcome = _build(_config(_corpus(tmp_path), study_role="validation"))
    assert doc["data_items"] == []
    assert len(doc["prediction_items"]) == 3
    assert outcome.n_prediction_items == 3 and outcome.n_data_items == 0
    assert len(doc["protocol_info"]["sim_times"]) == 3, "still simulated, to be compared"
    for k, item in enumerate(doc["prediction_items"]):
        assert item["data_type"] == "constant"
        assert item["value"] == pytest.approx(-70.0 + 8.0 * (k + 1), abs=0.1)
        assert item["std"] == 4.0
        assert item["operation"] == "max_in_range"
        assert item["experiment_idx"] == k and item["subexperiment_idx"] == 1
        assert not {"weight", "cost_type", "plot_type", "source"} & set(item), \
            "never scored, and outside the prediction_item schema"
        assert "Currentsteps" in item["data_reference"], "names its origin, as a data_item does"
    assert any("nothing to calibrate against" in w for w in outcome.warnings)


def test_a_dataset_role_overrides_its_groups(tmp_path):
    root = _corpus(tmp_path)
    write_csv(root / "4AP" / "200926_002.1.Currentsteps.1.csv",
              [[step(400, -70.0, -50.0, lo=100, hi=300),
                step(400, 0.0, 20.0, lo=100, hi=300)]], dt=1e-4)
    cfg = _config(root)
    assert len(cfg["datasets"]) == 2
    held = cfg["datasets"][1]
    held["study_role"] = "validation"
    doc, _ = _build(cfg)

    held_case = held["case_name"].replace("_", "-")  # as the trace label writes it
    assert all(held_case not in i["trace_name_for_plotting"] for i in doc["data_items"])
    assert doc["prediction_items"]
    assert all(held_case in i["trace_name_for_plotting"] for i in doc["prediction_items"])
    names = [i["data_item_name"] for i in doc["data_items"] + doc["prediction_items"]]
    assert len(names) == len(set(names)), "unique across both lists, as CA requires"


def test_a_validation_series_is_inline_with_obs_dt(tmp_path):
    """A prediction_item has no value_path, so the held-out trace is inline,
    decimated to the clamp output rate (10 kHz -> 1 kHz here)."""
    cfg = _config(_corpus(tmp_path, n_sweeps=1), study_role="validation", features=[
        {"operation": "series", "unit": "milliV", "unit_confirmed": True,
         "std": {"mode": "absolute", "value": 2.0}}])
    doc, _ = _build(cfg)
    (item,) = doc["prediction_items"]
    assert item["data_type"] == "series"
    assert item["obs_dt"] == pytest.approx(1e-3)
    assert item["std"] == 2.0
    assert isinstance(item["value"], list) and len(item["value"]) >= 10
    assert "value_path" not in item and "weight" not in item
    assert "Currentsteps" in item["data_reference"]


def test_calibration_is_unchanged_by_the_role(tmp_path):
    doc, _ = _build(_config(_corpus(tmp_path), study_role="calibration"))
    assert len(doc["data_items"]) == 3 and doc["prediction_items"] == []
    assert all("weight" in i for i in doc["data_items"])


# ---------------------------------------------------------------------------
# command_median_s: the amplifier's own transient at a voltage-clamp step edge.
#
# On the Wistar Kv-90 files Vm0 jumps to +244 mV for 4-5 samples (~0.5 ms at
# 9.8 kHz) at each edge while Im0 is only 4.6 nA, so I*Rs does not describe it
# and the fed command ranged -172..+150 mV. A 1 ms median removes it.

from obs_extract.preprocess import median_window_samples, running_median  # noqa: E402


def _spiky_step(n=400, lo=100, hi=300, base=-70.0, level=20.0, spike=244.0, width=5):
    clean = step(n, base, level, lo=lo, hi=hi)
    spiky = clean.copy()
    spiky[lo:lo + width] = spike
    spiky[hi:hi + width] = -spike
    return clean, spiky


def test_a_running_median_turns_an_edge_spike_back_into_a_clean_step():
    clean, spiky = _spiky_step()
    assert np.array_equal(running_median(spiky, 11), clean)


def test_a_running_median_of_one_sample_is_the_identity():
    _, spiky = _spiky_step()
    assert np.array_equal(running_median(spiky, 1), spiky)


def test_edges_are_padded_by_repetition():
    x = np.array([5.0, 0.0, 0.0, 0.0, 9.0])
    assert running_median(x, 3).tolist() == [5.0, 0.0, 0.0, 0.0, 9.0]
    assert running_median(x, 3).shape == x.shape


@pytest.mark.parametrize("rate_hz,expected", [(9800.0, 11), (21500.0, 23), (10000.0, 11)])
def test_the_median_width_is_an_odd_sample_count(rate_hz, expected):
    n = median_window_samples(1e-3, rate_hz)
    assert n == expected and n % 2 == 1


def test_an_even_window_is_refused():
    with pytest.raises(ObsExtractError, match="odd"):
        running_median(np.zeros(5), 4)


def _spiky_vc_config(root, **group):
    (root / "4AP").mkdir(exist_ok=True)
    sweeps = []
    for s in range(2):
        _, vm = _spiky_step(level=-70.0 + 20.0 * (s + 1))
        sweeps.append([vm, step(400, 0.0, 100.0 * (s + 1), lo=100, hi=300)])
    write_csv(root / "4AP" / "200926_001.1.Currentsteps.1.csv", sweeps, dt=1e-4)
    return _config(root, stimulus="voltage", features=[{
        "operation": "max_in_range", "unit": "picoA", "unit_confirmed": True,
        "operation_kwargs": {}, "name_suffix": "imax"}], **group)


def _command_range(doc):
    values = [v for tr in doc["protocol_info"]["protocol_traces"].values()
              for v in tr["values"]]
    return min(values), max(values)


def test_the_command_median_removes_the_edge_transient_from_the_fed_command(tmp_path):
    off, _ = _build(_spiky_vc_config(tmp_path))
    lo, hi = _command_range(off)
    assert hi > 60.0 or lo < -120.0, "the transient reaches the command when off"

    on, outcome = _build(_spiky_vc_config(tmp_path, command_median_s=1e-3))
    lo, hi = _command_range(on)
    # The traces span the stimulus windows: steps to -50 and -30 mV.
    assert lo == pytest.approx(-50.0, abs=1.0)
    assert hi == pytest.approx(-30.0, abs=1.0)
    assert any("median-filtered over 11 samples" in n for n in outcome.notes)


def test_the_command_median_off_leaves_the_trace_unchanged(tmp_path):
    absent, _ = _build(_spiky_vc_config(tmp_path))
    null, _ = _build(_spiky_vc_config(tmp_path, command_median_s=None))
    assert absent["protocol_info"]["protocol_traces"] == null["protocol_info"]["protocol_traces"]


def test_the_command_median_is_only_for_a_voltage_command(tmp_path):
    """A current-clamp group ignores it: its command is a current step."""
    a, _ = _build(_config(_corpus(tmp_path)))
    b, _ = _build(_config(_corpus(tmp_path), command_median_s=1e-3))
    assert a["protocol_info"]["protocol_traces"] == b["protocol_info"]["protocol_traces"]


def test_every_trace_label_is_one_ca_can_plot(tmp_path):
    """CA's plot labels take one underscore at most; Wistar file names have several."""
    root = tmp_path
    (root / "4AP").mkdir()
    write_csv(root / "4AP" / "4AP_200926_005.1.Currentsteps.1.csv",
              [[step(400, -70.0, -50.0, lo=100, hi=300),
                step(400, 0.0, 20.0, lo=100, hi=300)]], dt=1e-4)
    cfg = _config(root, features=[
        {"operation": "series", "unit": "milliV", "unit_confirmed": True},
        {"operation": "max_in_range", "unit": "milliV", "unit_confirmed": True,
         "operation_kwargs": {}, "std": {"mode": "absolute", "value": 4.0}}])
    doc, _ = _build(cfg, output_dir=str(tmp_path / "out"))
    labels = [i["trace_name_for_plotting"] for i in doc["data_items"]]
    assert len(labels) == 2
    assert all(label.count("_") <= 1 for label in labels), labels
    assert labels[0].endswith("4AP-200926-005.1.Currentsteps.1.csv sw0")
