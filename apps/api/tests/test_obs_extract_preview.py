"""The dialog's Preview: one recording drawn as the config would extract it."""

from __future__ import annotations

import base64

import pytest

from obs_extract import ObsExtractError, preview
from obs_extract.figures import available
from test_obs_extract_build import _config, _corpus

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("requires_scipy")]

CASE = "4AP_200926_001.1.Currentsteps.1.csv"


def _feature(start_s=None, end_s=None):
    return {"operation": "max_in_range", "unit": "milliV", "unit_confirmed": True,
            "operation_kwargs": {}, "range": {"basis": "stimulus_window",
                                              "start_s": start_s, "end_s": end_s}}


def test_the_window_and_ranges_are_reported_in_seconds(tmp_path):
    cfg = _config(_corpus(tmp_path), features=[_feature(0.015, 0.025)], sweep_limit=2)
    out = preview(cfg, CASE)
    # The step runs from sample 100 to 300 at dt = 1e-4 s.
    assert out["window"]["detected"]
    assert out["window"]["t_start"] == pytest.approx(0.01, abs=2e-4)
    assert out["window"]["t_stop"] == pytest.approx(0.03, abs=2e-4)
    assert out["ranges"] == [pytest.approx({"operation": "max_in_range",
                                            "start_s": 0.015, "end_s": 0.025})]
    assert out["sweeps"] == [0, 1]


def test_stored_fractions_are_shown_as_seconds(tmp_path):
    feature = _feature()
    feature["operation_kwargs"] = {"start_frac": 0.5, "end_frac": 1.0}
    out = preview(_config(_corpus(tmp_path), features=[feature]), CASE)
    (r,) = out["ranges"]
    assert r["start_s"] == pytest.approx(0.02, abs=2e-4)
    assert r["end_s"] == pytest.approx(out["window"]["t_stop"])


def test_a_feature_without_a_range_draws_no_lines(tmp_path):
    out = preview(_config(_corpus(tmp_path), features=[_feature()]), CASE)
    assert out["ranges"] == []


def test_the_data_modifiers_are_applied_and_named(tmp_path):
    cfg = _config(_corpus(tmp_path))
    cfg["data_modifiers"] = [{"name": "ljp", "target": "voltage", "modifier": "X - 16.9"}]
    out = preview(cfg, CASE)
    assert any("ljp" in n for n in out["notes"])


@pytest.mark.skipif(not available(), reason="matplotlib is not installed")
def test_a_png_is_returned(tmp_path):
    out = preview(_config(_corpus(tmp_path), features=[_feature(0.015, 0.025)]), CASE)
    assert base64.b64decode(out["png"]).startswith(b"\x89PNG")


def test_an_unknown_case_is_refused(tmp_path):
    with pytest.raises(ObsExtractError, match="no dataset named"):
        preview(_config(_corpus(tmp_path)), "nope.csv")


def test_a_modifier_reading_a_missing_channel_is_refused(tmp_path):
    cfg = _config(_corpus(tmp_path))
    cfg["data_modifiers"] = [{"name": "rs", "target": "voltage",
                              "modifier": "X - 0.01 * I_ref"}]
    with pytest.raises(ObsExtractError):
        preview(cfg, CASE)
