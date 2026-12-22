"""Add from dataset with general channels: named CSV columns, command groups.

A recording that is not patch clamp (a flow driving a pressure, a dose driving a
concentration) is read with every column under its own name, one channel is
bound as the command (a parameter the protocol drives), and the others as
measurements. The regression these tests guard is the silent swap: items whose
values are the stimulus instead of the response.
"""

from __future__ import annotations

import numpy as np
import pytest

from obs_extract import (
    ModelBinding,
    ObsExtractError,
    build_obs_data,
    config as C,
    discover,
    open_recording,
    preview,
    suggest_channels,
)
from obs_extract.binding import validate
from obs_extract_fixtures import step, write_csv

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("requires_scipy")]

VARIABLES = {
    "params": ["vessel/inflow", "vessel/R"],
    "odes": ["vessel/pressure"],
    "algebraic": ["vessel/outflow"],
    "all_names": ["vessel/inflow", "vessel/R", "vessel/pressure", "vessel/outflow"],
    "units": {},
}
HEADER = ["time_s", "inflow_mL_per_s", "pressure_mmHg"]
KEY = "flow|Steps"


def _max_in_range(x, start_frac=0.0, end_frac=1.0, series_output=False):
    n = len(x)
    return float(np.max(x[int(n * start_frac):max(int(n * end_frac), 1)]))


def _corpus(root, n=400):
    """Three sweeps: inflow steps of 1, 2, 3 mL/s; pressure plateaus 50, 100, 150."""
    (root / "flow").mkdir(exist_ok=True)
    sweeps = [[step(n, 0.0, 1.0 * k, lo=100, hi=300),
               step(n, 10.0, 50.0 * k, lo=100, hi=300)] for k in (1, 2, 3)]
    write_csv(root / "flow" / "200926_001.1.Steps.1.csv", sweeps, dt=1e-3,
              header=HEADER)
    return root


def _config(root, **binding):
    cfg = C.new_config("flow", str(root))
    cfg = C.merge_scan(cfg, discover(str(root)))
    cfg["subprotocols"][KEY] = C.default_subprotocol("command")
    cfg["subprotocols"][KEY].update(
        used=True, command_channel="inflow_mL_per_s",
        features=[{"operation": "max_in_range", "unit": "mmHg", "unit_confirmed": True,
                   "operation_kwargs": {}, "std": {"mode": "absolute", "value": 1.0}}])
    for d in cfg["datasets"]:
        d["used"] = True
    cfg["model_binding"].update(
        commands={"inflow_mL_per_s": "vessel/inflow"},
        measured={"pressure_mmHg": "vessel/pressure"},
        **binding)
    return cfg


def _build(cfg):
    return build_obs_data(cfg, operation_funcs={"max_in_range": _max_in_range},
                          variables=VARIABLES)


# --- reading ---------------------------------------------------------------
def test_a_headered_csv_keeps_every_column_by_name_with_its_unit(tmp_path, requires_myokit):
    rec = open_recording(str(_corpus(tmp_path) / "flow" / "200926_001.1.Steps.1.csv"))
    assert [(c.name, c.unit) for c in rec.channels] == [
        ("inflow_mL_per_s", "mL/s"), ("pressure_mmHg", "mmHg")]
    t, signals = rec.sweep(2)
    assert signals["pressure_mmHg"].max() == pytest.approx(150.0)
    assert signals["inflow_mL_per_s"].max() == pytest.approx(3.0)


def test_a_headerless_csv_is_positional_and_says_so(tmp_path):
    path = write_csv(tmp_path / "a.csv", [[step(50, -70, -60), step(50, 0, 5)]])
    rec = open_recording(path)
    assert [c.name for c in rec.channels] == ["Vm", "Im"]
    assert {c.role_source for c in rec.channels} == {"position"}
    assert any("positionally" in w for w in rec.warnings)


def test_the_channels_option_renames_a_headerless_file(tmp_path):
    """The swap button's lever: the same file read the other way round."""
    path = write_csv(tmp_path / "a.csv", [[step(50, 0, 5), step(50, -70, -60)]])
    rec = open_recording(path, channels=["Im", "Vm"])
    assert [c.name for c in rec.channels] == ["Im", "Vm"]
    assert "position" not in {c.role_source for c in rec.channels}
    _, signals = rec.sweep(0)
    assert signals["Vm"].min() == pytest.approx(-70.0)


# --- binding ---------------------------------------------------------------
def test_channels_are_suggested_by_leaf_name():
    got = suggest_channels(VARIABLES, ["inflow", "pressure_mmHg", "temperature"])
    assert got == {"commands": {"inflow": "vessel/inflow"},
                   "measured": {"pressure_mmHg": "vessel/pressure"}}


def test_a_channel_bound_both_ways_is_refused():
    binding = ModelBinding.from_dict({"commands": {"inflow": "vessel/inflow"},
                                      "measured": {"inflow": "vessel/outflow"}})
    with pytest.raises(ObsExtractError, match="both as a command"):
        validate(binding, VARIABLES)


def test_a_command_bound_to_a_state_is_refused():
    binding = ModelBinding.from_dict({"commands": {"inflow": "vessel/pressure"},
                                      "measured": {"pressure": "vessel/pressure"}})
    with pytest.raises(ObsExtractError, match="not a parameter"):
        validate(binding, VARIABLES, stimulus_kinds=["command"])


def test_a_command_group_needs_a_measured_channel():
    binding = ModelBinding.from_dict({"commands": {"inflow": "vessel/inflow"}})
    with pytest.raises(ObsExtractError, match="no measured channel"):
        validate(binding, VARIABLES, stimulus_kinds=["command"])


# --- building --------------------------------------------------------------
def test_items_are_the_measured_values_not_the_stimulus(tmp_path):
    """The silent-swap regression: each item is the pressure plateau, never the inflow."""
    doc, outcome = _build(_config(_corpus(tmp_path)))
    assert outcome.n_experiments == 3
    values = sorted(item["value"] for item in doc["data_items"])
    assert values == pytest.approx([50.0, 100.0, 150.0])
    assert {item["operands"][0] for item in doc["data_items"]} == {"vessel/pressure"}
    assert all("pressure" in item["data_item_name"] for item in doc["data_items"])


def test_the_command_channel_drives_its_parameter(tmp_path):
    doc, _ = _build(_config(_corpus(tmp_path)))
    info = doc["protocol_info"]
    assert "vessel/inflow" in info["params_to_change"]
    traces = doc.get("protocol_traces") or info.get("protocol_traces") or {}
    peaks = sorted(float(np.max(tr.get("values", tr.get("y", [0]))))
                   for tr in (traces.values() if isinstance(traces, dict) else traces))
    assert peaks == pytest.approx([1.0, 2.0, 3.0], abs=0.05)


def test_a_command_channel_bound_to_nothing_is_refused(tmp_path):
    cfg = _config(_corpus(tmp_path))
    cfg["model_binding"]["commands"] = {}
    with pytest.raises(ObsExtractError):
        _build(cfg)


def test_a_command_group_previews(tmp_path):
    cfg = _config(_corpus(tmp_path))
    out = preview(cfg, cfg["datasets"][0]["case_name"])
    assert out["window"]["detected"]
    assert out["window"]["t_start"] == pytest.approx(0.1, abs=0.01)


# --- around the build ------------------------------------------------------
def test_the_scan_suggests_channel_bindings_from_the_model(
        client, tmp_path, monkeypatch, requires_myokit):
    import types

    import main

    meta = types.SimpleNamespace(
        params=VARIABLES["params"], odes=VARIABLES["odes"],
        algebraic=VARIABLES["algebraic"], all_names=VARIABLES["all_names"],
        aliases={}, units={})
    monkeypatch.setattr(main, "_get_model", lambda _id: types.SimpleNamespace(meta=meta))
    body = client.post("/api/obs_extract/scan", json={
        "root": str(_corpus(tmp_path)), "model_id": "m"}).json()
    assert body["suggested_channels"] == {
        "commands": {"inflow_mL_per_s": "vessel/inflow"},
        "measured": {"pressure_mmHg": "vessel/pressure"}}


def test_the_figure_draws_a_panel_per_channel(tmp_path):
    from obs_extract.figures import MAX_PANELS, available, sweep_figure

    if not available():
        pytest.skip("matplotlib is not installed")
    cols = ["time_s", "a", "b", "c", "d", "e"]
    path = write_csv(tmp_path / "x.csv", [[step(50, 0, k) for k in range(5)]],
                     header=cols)
    fig = sweep_figure(open_recording(path), [0])
    assert len(fig.axes) == MAX_PANELS == 4


def test_the_report_records_the_channel_bindings(tmp_path):
    from obs_extract.build import Outcome
    from obs_extract.report import write_report

    cfg = _config(_corpus(tmp_path))
    text = open(write_report(cfg, Outcome(), str(tmp_path / "r")).tex_path).read()
    assert "Command channel inflow\\_mL\\_per\\_s" in text
    assert "Measured channel pressure\\_mmHg" in text
