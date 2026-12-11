"""A Python derivation for a value of a workflow's target (Q-0337, Q-0379): written beside the
target's parameters file as libcuflynx reads it, refused where a CellML or a module library's
derivation sets the value, and removed again."""
import json

import pytest

import workflow_derivations as wd
import workflow_manager as wm

SOURCE = "def flow_share(inputs, units):\n    return {'Q': inputs['CO'] * inputs['frac']}\n"


def _ca():
    try:
        return wd._ca()
    except wd.DerivationsUnavailable:
        pytest.skip("libcuflynx does not run Python derivations (circulatory_autogen#813)")


def _manager(monkeypatch, tmp_path, params, values=None, target=None):
    plan = {"target": target or {"cellml_model_path": "lv.cellml", "parameters": str(params)},
            "target_parameters": str(params),
            "target_values": values or [
                {"name": "sys/Q", "value": 1.0, "units": "m3_per_s", "origin": None,
                 "derivation": None, "constant_of": None},
                {"name": "sys/CO", "value": 5.0, "units": "m3_per_s", "origin": "measured",
                 "derivation": None, "constant_of": None},
                {"name": "sys/R", "value": 2.0, "units": "J_s_per_m6", "origin": None,
                 "derivation": None, "constant_of": None}]}
    wf = tmp_path / "calibration_workflow.json"
    wf.write_text(json.dumps({"workflow_name": "w", "target": plan["target"], "steps": []}))
    m = wm.WorkflowManager()
    m.path = str(wf)
    monkeypatch.setattr(wm, "_ca_call", lambda name, *a, **k: plan)
    return m


def _params(tmp_path, doc=None):
    path = tmp_path / "lv_parameters.json"
    path.write_text(json.dumps(doc or {"schema_version": 1, "sys": {
        "Q": {"value": "1.0", "units": "m3_per_s", "data_reference": "", "origin": "inherited"},
        "CO": {"value": "5.0", "units": "m3_per_s", "data_reference": "smith2001",
               "origin": "measured"}}}))
    return path


def _derivation(**over):
    return {"name": "Q_T0", "symbol": "Q", "source": SOURCE,
            "inputs": {"CO": {"parameter": "sys/CO"}},
            "fixed_constants": [{"name": "frac", "value": 0.2, "units": "dimensionless",
                                 "origin": "set_by_hand", "reason": "a fifth of the output"}],
            **over}


def test_a_value_set_by_a_python_derivation_is_written_as_libcuflynx_reads_it(
        monkeypatch, tmp_path):
    core, python_method, pf = _ca()
    params = _params(tmp_path)
    m = _manager(monkeypatch, tmp_path, params)
    path = m.set_python_derivation("sys/Q", _derivation())
    assert path == str(tmp_path / "lv_derivations.json")
    entry = json.loads((tmp_path / "lv_derivations.json").read_text())["derivations"][0]
    assert entry == {
        "name": "Q_T0", "inputs": {"CO": {"parameter": "sys/CO"}}, "outputs": {"Q": "sys/Q"},
        "python": "derivations/Q_T0.py:flow_share",
        "fixed_constants": [{"name": "frac", "value": 0.2, "units": "dimensionless",
                             "origin": "set_by_hand", "reason": "a fifth of the output"}]}
    assert (tmp_path / "derivations" / "Q_T0.py").read_text() == SOURCE
    # libcuflynx loads the file and the function, and it computes the value
    (d,) = core.load_derivations(path)
    fn = python_method.derivation_function(d.spec, d.base_dir)
    assert fn({"CO": 5.0, "frac": 0.2}, {}) == {"Q": 1.0}
    leaf = pf.read_parameters_file(str(params))["sys"]["Q"]
    assert leaf["origin"] == "derived" and leaf["derivation"] == "Q_T0"
    assert leaf["value"] == "1.0"
    # the form reads it back
    read = m.python_derivation("Q_T0")
    assert read["source"] == SOURCE and read["function"] == "flow_share"
    assert read["outputs"] == {"Q": "sys/Q"} and read["fixed_constants"][0]["value"] == 0.2


def test_editing_it_replaces_it_and_keeps_its_other_outputs(monkeypatch, tmp_path):
    _ca()
    params = _params(tmp_path)
    (tmp_path / "lv_derivations.json").write_text(json.dumps({"derivations": [
        {"name": "Q_T0", "inputs": {"CO": {"parameter": "sys/CO"}},
         "outputs": {"Q": "sys/Q", "R": "sys/R"}, "python": "k.py:both"}]}))
    (tmp_path / "k.py").write_text("def both(inputs, units):\n    return {'Q': 1, 'R': 2}\n")
    m = _manager(monkeypatch, tmp_path, params)
    m.set_python_derivation("sys/Q", _derivation(
        source="def both(inputs, units):\n    return {'Q': 2, 'R': 3}\n", fixed_constants=[]))
    (entry,) = json.loads((tmp_path / "lv_derivations.json").read_text())["derivations"]
    assert entry["outputs"] == {"Q": "sys/Q", "R": "sys/R"}
    assert entry["python"] == "derivations/Q_T0.py:both"
    assert (tmp_path / "k.py").exists()     # a file it read before is left as it is


def test_a_value_a_cellml_or_library_derivation_sets_is_refused(monkeypatch, tmp_path):
    _ca()
    params = _params(tmp_path)
    (tmp_path / "lv_derivations.json").write_text(json.dumps({"derivations": [
        {"name": "R_T0", "inputs": {"CO": {"parameter": "sys/CO"}}, "outputs": {"R": "sys/R"},
         "cellml": "r.cellml"}]}))
    m = _manager(monkeypatch, tmp_path, params)
    with pytest.raises(wm.WorkflowError, match="CellML derivation R_T0 sets sys/R"):
        m.set_python_derivation("sys/R", _derivation(symbol="R"))
    with pytest.raises(wm.WorkflowError, match="R_T0 is a CellML derivation"):
        m.set_python_derivation("sys/Q", _derivation(name="R_T0"))
    values = [{"name": "sys/Q", "value": 1.0, "units": "m3_per_s", "derivation": "lib_Q"},
              {"name": "sys/CO", "value": 5.0, "units": "m3_per_s", "derivation": None}]
    m = _manager(monkeypatch, tmp_path, params, values=values)
    with pytest.raises(wm.WorkflowError, match="module library"):
        m.set_python_derivation("sys/Q", _derivation())


@pytest.mark.parametrize("over, message", [
    ({"source": "def f(:\n"}, "does not parse"),
    ({"source": "x = 1\n"}, "defines no function"),
    ({"source": "def f(inputs):\n    return {}\n"}, "takes \\(inputs, units\\)"),
    ({"source": "def f(inputs, units):\n    raise ImportError\nimport no_such_module_xyz\n"},
     "cannot load the function"),
    ({"name": "1st"}, "not a derivation name"),
    ({"inputs": {"CO": {"parameter": "sys/nope"}}}, "no parameter 'sys/nope'"),
    ({"inputs": {"CO": {"parameter": "sys/Q"}}}, "is the value it sets"),
    ({"fixed_constants": [{"name": "frac", "value": 0.2, "units": "dimensionless",
                           "origin": "set_by_hand"}]}, "say why"),
    ({"fixed_constants": [{"name": "frac", "value": "a", "units": "dimensionless"}]},
     "not a number"),
    ({"fixed_constants": [{"name": "frac", "value": 0.2}]}, "give its units"),
])
def test_a_derivation_libcuflynx_could_not_run_is_refused_and_nothing_is_written(
        monkeypatch, tmp_path, over, message):
    _ca()
    params = _params(tmp_path)
    before = params.read_text()
    m = _manager(monkeypatch, tmp_path, params)
    with pytest.raises(wm.WorkflowError, match=message):
        m.set_python_derivation("sys/Q", _derivation(**over))
    assert params.read_text() == before
    assert not (tmp_path / "lv_derivations.json").exists()
    assert not (tmp_path / "derivations" / "Q_T0.py").exists()


def test_removing_it_leaves_the_value_with_no_origin(monkeypatch, tmp_path):
    _, _, pf = _ca()
    params = _params(tmp_path)
    m = _manager(monkeypatch, tmp_path, params)
    m.set_python_derivation("sys/Q", _derivation())
    # its fixed constant set by hand in the parameters file, as the origin form writes it
    doc = json.loads(params.read_text())
    doc["derivation_Q_T0"] = {"frac": {"value": "0.3", "units": "dimensionless",
                                       "data_reference": "", "origin": "set_by_hand",
                                       "reason": "x"}}
    params.write_text(json.dumps(doc))
    m.remove_python_derivation("Q_T0")
    assert not (tmp_path / "lv_derivations.json").exists()
    assert not (tmp_path / "derivations" / "Q_T0.py").exists()
    doc = pf.read_parameters_file(str(params))
    assert doc["sys"]["Q"] == {"value": "1.0", "units": "m3_per_s", "data_reference": ""}
    assert "derivation_Q_T0" not in doc
    assert m.python_derivation("Q_T0") is None
    with pytest.raises(wm.WorkflowError, match="no Python derivation"):
        m.remove_python_derivation("Q_T0")


def test_a_module_library_target_writes_beside_its_parameterisation(monkeypatch, tmp_path):
    _, _, pf = _ca()
    params = tmp_path / "pipeline_parameters.json"
    params.write_text(json.dumps({"schema_version": 1,
                                  "k": {"value": "1", "units": "dimensionless",
                                        "data_reference": ""},
                                  "p": {"value": "2", "units": "dimensionless",
                                        "data_reference": ""}}))
    values = [{"name": "k", "value": 1.0, "units": "dimensionless", "derivation": None},
              {"name": "p", "value": 2.0, "units": "dimensionless", "derivation": None}]
    m = _manager(monkeypatch, tmp_path, params, values=values,
                 target={"module_type": "chain", "version": "v1", "parameterisation": "pipeline"})
    m.set_python_derivation("k", _derivation(
        name="from_p", symbol="k", inputs={"p": {"parameter": "p"}}, fixed_constants=[],
        source="def f(inputs, units):\n    return {'k': 2 * inputs['p']}\n"))
    assert (tmp_path / "pipeline_derivations.json").exists()
    leaf = pf.read_parameters_file(str(params), kind=pf.MODULE)["k"]
    assert leaf["derivation"] == "from_p"


def test_a_libcuflynx_without_the_runtime_says_what_is_needed(monkeypatch, tmp_path):
    def no_runtime(name):
        raise wd.CaImportError(name)
    monkeypatch.setattr(wd, "ca_import", no_runtime)
    params = _params(tmp_path)
    m = _manager(monkeypatch, tmp_path, params)
    with pytest.raises(wm.WorkflowUnavailable, match="circulatory_autogen#813"):
        m.set_python_derivation("sys/Q", _derivation())


def test_the_routes_map_refusals_to_http_errors(client, monkeypatch):
    import main

    def refuse(*a, **k):
        raise wm.WorkflowError("the CellML derivation R_T0 sets sys/R")
    monkeypatch.setattr(main.workflow, "set_python_derivation", refuse)
    r = client.post("/api/workflow/python_derivation",
                    json={"output": "sys/R", "derivation": _derivation()})
    assert r.status_code == 422 and "R_T0" in r.json()["detail"]

    def unavailable(*a, **k):
        raise wm.WorkflowUnavailable(wd.NEEDS_RUNTIME)
    monkeypatch.setattr(main.workflow, "remove_python_derivation", unavailable)
    r = client.post("/api/workflow/python_derivation/remove", json={"name": "Q_T0"})
    assert r.status_code == 501
    monkeypatch.setattr(main.workflow, "python_derivation", lambda name: None)
    assert client.get("/api/workflow/python_derivation?name=x").json() == {"derivation": None}
