"""The units a plot can show a variable in, with factors from the model's own units (#136)."""
import hashlib
from pathlib import Path

import pytest

from conftest import BG_MODEL_PATH, LV_MODEL_PATH, upload_model

pytest.importorskip("libcellml")

import unit_options  # noqa: E402

UCUM_DIR = Path(unit_options.__file__).with_name("ucum")
MMHG_PER_KPA = 1 / 0.133322  # UCUM: 1 m[Hg] = 133.3220 kPa


def _factors(options, unit):
    return {o["unit"]: o["factor"] for o in options[unit]}


def test_factors_convert_from_the_models_unit_by_its_definition():
    # the BG model defines kPa, mM and kPa_per_s itself; `second` is a standard unit
    options = unit_options.unit_options(BG_MODEL_PATH, ["kPa", "mM", "kPa_per_s", "second"])
    kpa = _factors(options, "kPa")
    # the factor multiplies a value in the model's unit
    assert kpa["mmHg"] == pytest.approx(MMHG_PER_KPA)
    assert kpa["Pa"] == pytest.approx(1000)
    assert kpa["cmH₂O"] == pytest.approx(1000 / 98.0665)
    assert "kPa" not in kpa  # the model's own unit is the converter's reset, not an option
    assert "mL" not in kpa  # only units of the same dimension
    mm = _factors(options, "mM")
    assert mm["μmol/L"] == pytest.approx(1000)
    assert mm["mol/m³"] == pytest.approx(1)
    assert _factors(options, "second")["min"] == pytest.approx(1 / 60)
    assert _factors(options, "second")["ms"] == pytest.approx(1000)
    # a compound unit with no common equivalent offers nothing
    assert "kPa_per_s" not in options


def test_each_option_carries_its_ucum_code_and_name_and_they_run_small_to_large():
    options = unit_options.unit_options(BG_MODEL_PATH, ["kPa"])["kPa"]
    mmhg = next(o for o in options if o["unit"] == "mmHg")
    assert (mmhg["ucum"], mmhg["name"]) == ("mm[Hg]", "millimeter of mercury")
    factors = [o["factor"] for o in options]
    assert factors == sorted(factors, reverse=True)


def test_the_table_is_read_and_only_units_of_a_quantity_are_offered():
    table = unit_options.common_table(UCUM_DIR / unit_options.TABLE)
    assert ("mm[Hg]", "millimeter of mercury") in table
    offered = {u["ucum"]: u for u in unit_options.offered_units()}
    for code in ("10.L/min", "24.h", "[IU]/L", "Cel", "%", "mL/min/{1.73_m2}"):
        assert code not in offered  # numbers, arbitrary or non-linear units, counts, annotations
    assert offered["mL/min"]["symbol"] == "mL/min"
    assert offered["cm[H2O]"]["symbol"] == "cmH₂O"
    assert offered["/min"]["symbol"] == "1/min"
    # a unit UCUM gives no print symbol reads without its brackets and qualifier
    assert (offered["[gal_us]"]["symbol"], offered["[gal_us]"]["name"]) == ("gal", "gallon (US)")
    assert not [u["symbol"] for u in offered.values() if "[" in u["symbol"]]


def test_the_extra_units_are_only_what_the_table_lacks_and_get_ucum_names():
    table = {code for code, _ in unit_options.common_table(UCUM_DIR / unit_options.TABLE)}
    assert not table & set(unit_options.EXTRA_UNITS)
    offered = {u["ucum"]: u for u in unit_options.offered_units()}
    assert set(unit_options.EXTRA_UNITS) <= set(offered)
    assert offered["mm[Hg].s/mL"]["symbol"] == "mmHg·s/mL"
    assert offered["mm[Hg].s/mL"]["name"] == "millimeter of mercury column second per milliliter"
    assert offered["m3"]["name"] == "cubic meter"


@pytest.mark.parametrize("name, blob", [
    # git blob ids of ucum-org/ucum's files (commit e6660c57): the license allows only unchanged copies
    ("ucum-essence.xml", "ec61d23ce68da34bf10726daef7b33d70bbc1b4f"),
    ("TableOfExampleUcumCodesForElectronicMessaging.xlsx", "fba8556520be854999e7662fb669c9022b502af9"),
    ("LICENSE.md", "c31769a87daecbae90c0b3556651105383423931"),
])
def test_the_ucum_files_are_shipped_unchanged(name, blob):
    data = (UCUM_DIR / name).read_bytes()
    assert hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest() == blob


def test_the_packaging_spec_collects_the_ucum_files():
    spec = (Path(__file__).resolve().parents[3] / "packaging" / "cuflynx.spec").read_text(encoding="utf-8")
    assert 'datas.append((str(API_DIR / "ucum"), "ucum"))' in spec


def test_a_model_that_is_not_cellml_offers_nothing(tmp_path):
    py = tmp_path / "model.py"
    py.write_text("def rhs(t, y):\n    return y\n")
    assert unit_options.unit_options(py, ["mmHg"]) == {}


def test_the_route_answers_for_an_uploaded_model(client):
    model_id = upload_model(client, BG_MODEL_PATH)["model_id"]
    body = client.get(f"/api/models/{model_id}/unit_options").json()
    assert _factors(body["options"], "kPa")["mmHg"] == pytest.approx(MMHG_PER_KPA)
    # Lotka-Volterra is dimensionless apart from time
    model_id = upload_model(client, LV_MODEL_PATH)["model_id"]
    body = client.get(f"/api/models/{model_id}/unit_options").json()
    assert set(body["options"]) == {"second"}
