"""Flattening a non-flattened / CellML 1.1 multi-file model to CellML 2.0.

Fixture: ``resources/3compartment_unflattened/`` -- the main ``3compartment.cellml``
(CellML 1.1, imports parameters/modules/units) plus its sister files. Flattening
it must reproduce the self-contained CellML 2.0 model that ``3compartment_flat.cellml``
already is.
"""

import os
import tempfile
from pathlib import Path

import pytest

import cellml_flatten as cf
import cellml_meta
from conftest import RESOURCES_DIR, upload_bundle

UNFLAT_DIR = RESOURCES_DIR / "3compartment_unflattened"
FLAT_FIXTURE = RESOURCES_DIR / "3compartment_flat.cellml"
MAIN = UNFLAT_DIR / "3compartment.cellml"


def _bundle() -> dict:
    return {p.name: p.read_bytes() for p in UNFLAT_DIR.glob("*.cellml")}


def test_pick_main_cellml_selects_the_import_root():
    """The main model imports its sisters but is imported by none, so it is the
    root of the import graph."""
    assert cf.pick_main_cellml(_bundle()) == "3compartment.cellml"
    # A single file is trivially its own main.
    assert cf.pick_main_cellml({"only.cellml": b"<model/>"}) == "only.cellml"


def test_an_href_is_relative_to_the_file_that_holds_it():
    """``units/u.cellml`` imported from ``model/main.cellml`` is
    ``model/units/u.cellml``, not a top-level ``u.cellml``."""
    bundle = {
        "model/main.cellml": b'<model><import xlink:href="units/u.cellml"/></model>',
        "model/units/u.cellml": b"<model/>",
        "u.cellml": b"<model/>",
    }
    assert cf.imported_hrefs(bundle["model/main.cellml"], "model/main.cellml") == {
        "model/units/u.cellml"
    }
    assert cf.pick_main_cellml(bundle) == "model/main.cellml"


def test_a_bundle_path_outside_the_bundle_is_refused():
    with pytest.raises(cf.CellMLFlattenError, match="outside the bundle"):
        cf.flatten_bundle({"../escape.cellml": b"<model/>"}, "../escape.cellml")


def test_flatten_produces_self_contained_cellml_2_0(requires_simulation):
    flat = cf.flatten_cellml(str(MAIN))
    assert "cellml/2.0" in flat  # libCellML's Printer always emits 2.0
    assert "xlink:href" not in flat  # no imports left -> self-contained
    assert "CardiovascularSystem" in flat


def test_flattened_metadata_matches_the_reference_flat_model(requires_simulation):
    """The flattened output must be equivalent to the hand-checked flat fixture:
    same states/params, so it drives the pipeline identically."""
    flat_meta = cellml_meta.parse_cellml(cf.flatten_cellml(str(MAIN)).encode())
    ref_meta = cellml_meta.parse_cellml(FLAT_FIXTURE.read_bytes())
    assert flat_meta.name == ref_meta.name == "CardiovascularSystem"
    assert flat_meta.variable_count == ref_meta.variable_count
    assert sorted(flat_meta.odes) == sorted(ref_meta.odes)
    assert sorted(flat_meta.params) == sorted(ref_meta.params)


def test_flatten_clears_the_ids_two_imported_files_share(requires_simulation, tmp_path):
    """#635: modules annotated alike (PhLynx gives each file's variables b4da55, b4da56, …)
    flatten to one model that Myokit can read, with no duplicated id."""
    module = """<?xml version="1.0" encoding="UTF-8"?>
<model xmlns="http://www.cellml.org/cellml/2.0#" name="{name}_modules">
  <component name="{name}">
    <variable name="x" units="dimensionless" initial_value="1" interface="public" id="b4da55"/>
  </component>
</model>
"""
    main = """<?xml version="1.0" encoding="UTF-8"?>
<model xmlns="http://www.cellml.org/cellml/2.0#" xmlns:xlink="http://www.w3.org/1999/xlink" name="main">
  <import xlink:href="a.cellml"><component component_ref="a" name="a"/></import>
  <import xlink:href="b.cellml"><component component_ref="b" name="b"/></import>
</model>
"""
    for name in ("a", "b"):
        (tmp_path / f"{name}.cellml").write_text(module.format(name=name))
    (tmp_path / "main.cellml").write_text(main)
    flat = cf.flatten_cellml(str(tmp_path / "main.cellml"))
    assert 'id="' not in flat
    from myokit.formats.cellml import CellMLImporter

    flat_path = tmp_path / "flat.cellml"
    flat_path.write_text(flat)
    assert CellMLImporter().model(str(flat_path)).has_variable("a.x")


def test_flatten_reports_missing_sister_files(requires_simulation):
    """Uploading the main model without its sisters is a clear error, not a crash
    or a silently-broken model."""
    with tempfile.TemporaryDirectory() as td:
        (Path(td) / MAIN.name).write_bytes(MAIN.read_bytes())
        with pytest.raises(cf.CellMLFlattenError):
            cf.flatten_cellml(str(Path(td) / MAIN.name), td)


# --- through the upload endpoint ---


def test_upload_unflattened_bundle_flattens_and_registers(client, requires_simulation):
    """Dragging the non-flattened model + sisters uploads a single flattened,
    self-contained CellML 2.0 model usable by the standard pipeline."""
    resp = upload_bundle(client, sorted(UNFLAT_DIR.glob("*.cellml")))
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["name"] == "CardiovascularSystem"
    # 456 variables in 171 connected sets, each listed once (#355).
    assert data["variable_count"] == 171
    assert len(data["odes"]) == 27
    variables = client.get(f"/api/models/{data['model_id']}/variables").json()
    assert len(variables["all_names"]) + len(variables["aliases"]) == 456
    assert variables["aliases"]["aortic_root/u"] == "aortic_root_module/u"
    assert variables["aliases"]["heart/rho"] == "parameters_global/rho"
    # what was persisted is the flattened, self-contained CellML 2.0.
    import main
    saved = (Path(main.UPLOAD_DIR) / f"{data['model_id']}.cellml").read_text()
    assert "cellml/2.0" in saved and "xlink:href" not in saved


def test_upload_lone_importing_file_names_its_missing_sisters(client):
    """A main model picked without its sisters is refused with the files it imports
    named, so the user knows what else to pick (#214)."""
    resp = upload_bundle(client, [MAIN])  # main only, no sisters
    assert resp.status_code == 422
    detail = resp.json()["detail"]
    sisters = ["3compartment_modules.cellml", "3compartment_parameters.cellml",
               "3compartment_units.cellml"]
    assert detail["missing_imports"] == sisters
    assert all(s in detail["message"] for s in sisters)
    assert "folder" in detail["message"]


def test_upload_single_flat_file_still_saved_as_is(client):
    """Back-compat: a self-contained single file is not routed through flattening."""
    before = FLAT_FIXTURE.read_bytes()
    resp = client.post(
        "/api/models/upload",
        files={"file": (FLAT_FIXTURE.name, before, "application/xml")},
    )
    assert resp.status_code == 200
    import main
    saved = (Path(main.UPLOAD_DIR) / f"{resp.json()['model_id']}.cellml").read_bytes()
    assert saved == before  # byte-for-byte, no re-serialisation
