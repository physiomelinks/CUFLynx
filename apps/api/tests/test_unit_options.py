"""The units a plot can show a variable in, with factors from the model's own units (#136)."""
import pytest

from conftest import BG_MODEL_PATH, LV_MODEL_PATH, upload_model

pytest.importorskip("libcellml")

import unit_options  # noqa: E402


def _factors(options, unit):
    return {o["unit"]: o["factor"] for o in options[unit]}


def test_factors_convert_from_the_models_unit_by_its_definition():
    # the BG model defines kPa, mM and kPa_per_s itself; `second` is a standard unit
    options = unit_options.unit_options(BG_MODEL_PATH, ["kPa", "mM", "kPa_per_s", "second"])
    kpa = _factors(options, "kPa")
    # 1 kPa = 7.50062 mmHg = 1000 Pa: the factor multiplies a value in the model's unit
    assert kpa["mmHg"] == pytest.approx(7.500616827)
    assert kpa["Pa"] == pytest.approx(1000)
    assert "kPa" not in kpa  # the model's own unit is the converter's reset, not an option
    assert "mL" not in kpa  # only units of the same dimension
    mm = _factors(options, "mM")
    assert mm["µM"] == pytest.approx(1000)
    assert mm["mol/m³"] == pytest.approx(1)
    assert _factors(options, "second")["min"] == pytest.approx(1 / 60)
    assert _factors(options, "second")["ms"] == pytest.approx(1000)
    # a compound unit with no common equivalent offers nothing
    assert "kPa_per_s" not in options


def test_a_model_that_is_not_cellml_offers_nothing(tmp_path):
    py = tmp_path / "model.py"
    py.write_text("def rhs(t, y):\n    return y\n")
    assert unit_options.unit_options(py, ["mmHg"]) == {}


def test_the_route_answers_for_an_uploaded_model(client):
    model_id = upload_model(client, BG_MODEL_PATH)["model_id"]
    body = client.get(f"/api/models/{model_id}/unit_options").json()
    assert _factors(body["options"], "kPa")["mmHg"] == pytest.approx(7.500616827)
    # Lotka-Volterra is dimensionless apart from time
    model_id = upload_model(client, LV_MODEL_PATH)["model_id"]
    body = client.get(f"/api/models/{model_id}/unit_options").json()
    assert set(body["options"]) == {"second"}
