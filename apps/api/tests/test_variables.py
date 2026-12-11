from conftest import BG_MODEL_PATH, LV_MODEL_PATH, upload_model


def test_bg_model_variables_contains_param_and_ode(client):
    model_id = upload_model(client, BG_MODEL_PATH)["model_id"]
    resp = client.get(f"/api/models/{model_id}/variables")
    assert resp.status_code == 200
    body = resp.json()
    assert "main/alpha_o2" in body["params"]
    assert "main/p_o2" in body["odes"]
    assert "main/c_o2" in body["algebraic"]


def test_lv_variables_contains_alpha(client):
    model_id = upload_model(client, LV_MODEL_PATH)["model_id"]
    body = client.get(f"/api/models/{model_id}/variables").json()
    assert "Lotka_Volterra_module/alpha" in body["params"]
    assert "Lotka_Volterra_module/x" in body["odes"]


def test_parse_cellml_extracts_units():
    """Units come from the CellML `units` attribute on each <variable> (#125)."""
    from cellml_meta import parse_cellml

    bg = parse_cellml(BG_MODEL_PATH.read_bytes())
    assert bg.units["main/p_o2"] == "kPa"
    assert bg.units["main/alpha_o2"] == "mM_per_kPa"
    assert bg.units["main/c_o2"] == "mM"
    assert bg.units["main/t"] == "second"

    lv = parse_cellml(LV_MODEL_PATH.read_bytes())
    assert lv.units["Lotka_Volterra_module/x"] == "dimensionless"
    assert lv.units["Lotka_Volterra_module/t"] == "second"
    assert lv.units["environment/time"] == "second"


def test_parse_cellml_omits_variables_without_units():
    from cellml_meta import parse_cellml

    xml = """<?xml version="1.0"?>
    <model xmlns="http://www.cellml.org/cellml/1.1#" name="m">
      <component name="c">
        <variable name="a" units="mmHg" initial_value="1"/>
        <variable name="b" initial_value="2"/>
      </component>
    </model>"""
    m = parse_cellml(xml)
    assert m.units == {"c/a": "mmHg"}
    assert "c/b" in m.all_names
    assert m.as_dict()["units"] == {"c/a": "mmHg"}


CONNECTED = """<?xml version="1.0"?>
<model xmlns="http://www.cellml.org/cellml/1.1#" name="m">
  <component name="environment"><variable name="time" units="second" public_interface="out"/></component>
  <component name="global"><variable name="rho" units="kg" public_interface="in"/></component>
  <component name="parameters"><variable name="rho" units="kg" initial_value="1050" public_interface="out"/></component>
  <component name="vessel">
    <variable name="t" units="second" public_interface="in"/>
    <variable name="rho" units="kg" public_interface="in"/>
    <variable name="u" units="m" public_interface="out"/>
    <math xmlns="http://www.w3.org/1998/Math/MathML"><apply><eq/><ci>u</ci><ci>rho</ci></apply></math>
  </component>
  <component name="root"><variable name="u" units="m" public_interface="in"/></component>
  <connection><map_components component_1="global" component_2="parameters"/>
    <map_variables variable_1="rho" variable_2="rho"/></connection>
  <connection><map_components component_1="vessel" component_2="global"/>
    <map_variables variable_1="rho" variable_2="rho"/></connection>
  <connection><map_components component_1="vessel" component_2="environment"/>
    <map_variables variable_1="t" variable_2="time"/></connection>
  <connection><map_components component_1="root" component_2="vessel"/>
    <map_variables variable_1="u" variable_2="u"/></connection>
</model>"""


def test_parse_cellml_lists_connected_variables_once():
    """#355: each connected set is listed once, under the variable that defines it (the one
    with the initial_value, the computed one or the state), the others as its aliases; the
    time variable, which none defines, under its first name."""
    from cellml_meta import parse_cellml

    m = parse_cellml(CONNECTED)
    assert m.all_names == ["environment/time", "parameters/rho", "vessel/u"]
    assert m.aliases == {
        "global/rho": "parameters/rho", "vessel/t": "environment/time",
        "vessel/rho": "parameters/rho", "root/u": "vessel/u",
    }
    assert m.params == ["parameters/rho"] and m.algebraic == ["vessel/u"]
    assert m.as_dict()["aliases"] == m.aliases
    assert m.variable_count == 3


def test_parse_cellml_reads_cellml2_connections():
    """CellML 2.0 names the components on <connection> itself."""
    from cellml_meta import parse_cellml

    xml = """<?xml version="1.0"?>
    <model xmlns="http://www.cellml.org/cellml/2.0#" name="m">
      <component name="p"><variable name="k" units="dimensionless" initial_value="2" interface="public"/></component>
      <component name="c"><variable name="k" units="dimensionless" interface="public"/></component>
      <connection component_1="c" component_2="p"><map_variables variable_1="k" variable_2="k"/></connection>
    </model>"""
    m = parse_cellml(xml)
    assert m.all_names == ["p/k"]
    assert m.aliases == {"c/k": "p/k"}


def test_variables_endpoint_returns_aliases(client):
    model_id = upload_model(client, LV_MODEL_PATH)["model_id"]
    body = client.get(f"/api/models/{model_id}/variables").json()
    assert body["aliases"]["Lotka_Volterra_module/t"] == "environment/time"
    assert "Lotka_Volterra_module/t" not in body["all_names"]


def test_variables_endpoint_returns_units(client):
    model_id = upload_model(client, BG_MODEL_PATH)["model_id"]
    body = client.get(f"/api/models/{model_id}/variables").json()
    assert body["units"]["main/p_o2"] == "kPa"
    assert body["units"]["main/t"] == "second"


def test_variables_unknown_model_returns_404(client):
    assert client.get("/api/models/does-not-exist/variables").status_code == 404
