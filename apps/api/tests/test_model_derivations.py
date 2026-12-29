"""A model with Python derivations keeps the files they run from wherever CUFLynx copies it
(circulatory_autogen#1036), and is refused without them: it would run with the stored values."""
import base64
import io
import json
import shutil
import zipfile
from pathlib import Path

import pytest

import main
import model_derivations
from ca_imports import CaImportError, ca_from

M = 'xmlns="http://www.w3.org/1998/Math/MathML"'
STORED = 2.0  # cell/tau in the model file; the derivation sets k q = 0.5, or 1 + k q = 1.5


def _variable(name, initial=None, public=False):
    return (f'<variable name="{name}" units="dimensionless"'
            + ("" if initial is None else f' initial_value="{initial}"')
            + (' interface="public"' if public else "") + "/>")


def _rate(state, right):
    return (f"<math {M}><apply><eq/><apply><diff/><bvar><ci>t</ci></bvar><ci>{state}</ci></apply>"
            f"{right}</apply></math>")


def _to(component):
    return (f'<connection component_1="environment" component_2="{component}">'
            '<map_variables variable_1="t" variable_2="t"/></connection>')


#: x' = 1 - x/tau, so x ends at tau; tau is derived from k and q
MODEL = (
    '<?xml version="1.0"?><model xmlns="http://www.cellml.org/cellml/2.0#" name="toy">'
    f'<component name="environment">{_variable("t", public=True)}</component>'
    f'<component name="cell">{_variable("t", public=True)}{_variable("x", 1)}'
    f'{_variable("tau", STORED)}'
    + _rate("x", '<apply><minus/><cn xmlns:cellml="http://www.cellml.org/cellml/2.0#" '
                 'cellml:units="dimensionless">1</cn>'
                 "<apply><divide/><ci>x</ci><ci>tau</ci></apply></apply>")
    + f'</component><component name="drv">{_variable("t", public=True)}{_variable("k", 0.5)}'
    f'{_variable("q", 1)}{_variable("unused", 0)}'
    + _rate("unused", "<apply><times/><ci>k</ci><ci>q</ci></apply>")
    + f'</component><component name="cuflynx_python_derivations">{_variable("tau_of_k", 1)}'
    f'</component>{_to("cell")}{_to("drv")}</model>')

PRODUCT = 'inputs["k"] * inputs["q"]'
SHIFTED = '1 + inputs["k"] * inputs["q"]'


def _files(expression=PRODUCT, prefix="toy"):
    """The generated model's folder, as ``{path: bytes}``."""
    doc = {"derivations": [{
        "name": "tau_of_k", "python": "derivations/tau_of_k/f.py:f",
        "inputs": {"k": "drv/k", "q": "drv/q"}, "outputs": {"tau": "cell/tau"},
        "units": dict.fromkeys(("k", "q", "tau"), "dimensionless")}]}
    return {f"{prefix}.cellml": MODEL.encode(),
            f"{prefix}_python_derivations.json": json.dumps(doc).encode(),
            "derivations/tau_of_k/f.py":
                f"def f(inputs, units):\n    return {{'tau': {expression}}}\n".encode()}


def _write(folder, files):
    for name, blob in files.items():
        path = Path(folder) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(blob)
    return Path(folder) / next(iter(files))


def _upload(client, files, **params):
    return client.post("/api/models/upload", params=params,
                       files=[("files", (name, blob)) for name, blob in files.items()])


def _loaded(response):
    assert response.status_code == 200, response.text
    return response.json()["model_id"]


def _x_end(client, model_id, **params):
    response = client.post("/api/simulate", json={
        "model_id": model_id, "params": {f"drv/{k}": v for k, v in params.items()},
        "sim_time": 40.0, "pre_time": 0, "outputs": ["cell/x"]})
    assert response.status_code == 200, response.text
    return response.json()["outputs"]["cell/x"][-1]


def _x_of(path):
    """``cell/x`` at the end of a run of the model file ``path`` itself."""
    helper = ca_from("solver_wrappers", "get_simulation_helper")(
        model_path=str(path), model_type="cellml", solver="CVODE_myokit", dt=0.1, sim_time=40.0,
        solver_info={"solver": "CVODE_myokit", "rtol": 1e-8, "atol": 1e-8}, pre_time=0.0)
    helper.run()
    return helper.get_results(["cell/x"], flatten=True)[0][-1]


@pytest.fixture
def derivations(requires_simulation):
    try:
        ca_from("derivations.runtime", "copy_python_derivations")
    except CaImportError:
        pytest.skip("libcuflynx does not copy python derivations (circulatory_autogen#1039)")


@pytest.mark.integration
@pytest.mark.parametrize("model_type, solver, info", [
    ("cellml", "CVODE_myokit", {}),
    ("python", "solve_ivp", {"method": "BDF"}),
    ("casadi_python", "casadi_integrator", {"method": "cvodes"})])
def test_an_uploaded_folder_runs_its_python_derivations(
        client, derivations, model_type, solver, info):
    response = client.post("/api/config", json={
        "generated_model_format": model_type, "solver": solver, "solver_info": info})
    assert response.status_code == 200, response.text
    one = _loaded(_upload(client, _files()))
    # another function at the same path of its own folder
    other = _loaded(_upload(client, _files(SHIFTED)))
    assert _x_end(client, one) == pytest.approx(0.5, rel=1e-3)
    assert _x_end(client, other) == pytest.approx(1.5, rel=1e-3)
    assert _x_end(client, one, q=6.0) == pytest.approx(3.0, rel=1e-3)

    main._models.clear()  # as a server restart does
    main.engine.reset()
    assert _x_end(client, one) == pytest.approx(0.5, rel=1e-3)


@pytest.mark.integration
def test_an_archive_keeps_the_files_beside_its_model(client, derivations):
    files = {f"models/a/{name}": blob for name, blob in _files().items()}
    files["toy_obs_data.json"] = b"[]"  # keeps the folder's name in the archive
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, blob in {**files, "models/a/../../../evil.py": b"x"}.items():
            zf.writestr(name, blob)
    model_id = _loaded(client.post("/api/omex/upload",
                                   files={"file": ("toy.omex", buf.getvalue())}))
    assert _x_end(client, model_id) == pytest.approx(0.5, rel=1e-3)
    assert not list(main.UPLOAD_DIR.rglob("evil.py"))
    assert not (main.UPLOAD_DIR.parent / "evil.py").exists()


@pytest.mark.integration
def test_the_derivations_files_are_not_reported_as_unread_observations(client, derivations):
    files = {**_files(), "toy_derivations.json": b'{"derivations": []}'}
    assert _upload(client, files).json()["warnings"] == []


@pytest.mark.integration
@pytest.mark.parametrize("drop, named", [
    (["toy_python_derivations.json", "derivations/tau_of_k/f.py"], "toy_python_derivations.json"),
    (["derivations/tau_of_k/f.py"], "derivations/tau_of_k/f.py")])
def test_a_model_without_its_files_is_refused(client, derivations, drop, named):
    files = {name: blob for name, blob in _files().items() if name not in drop}
    before = set(main.UPLOAD_DIR.iterdir())
    response = _upload(client, files)
    assert response.status_code == 422
    # libcuflynx names the file in the platform's form (derivations\tau_of_k\f.py on Windows).
    assert "tau_of_k" in response.json()["detail"] and str(Path(named)) in response.json()["detail"]
    assert str(main.UPLOAD_DIR.parent) not in response.json()["detail"]
    assert set(main.UPLOAD_DIR.iterdir()) == before


@pytest.mark.integration
def test_the_working_dir_copy_and_a_run_input_made_from_it_run_the_same(
        client, derivations, tmp_path):
    record = main._models[_loaded(_upload(client, _files()))]
    other = main._models[_loaded(_upload(client, _files(SHIFTED)))]
    data = MODEL.replace('name="q" units="dimensionless" initial_value="1"',
                         'name="q" units="dimensionless" initial_value="3"').encode()
    loose = main._keep_run_input(record, data, "baselines.cellml", model=record.path)
    assert _x_of(loose) == pytest.approx(1.5, rel=1e-3)
    for each in (record, other, record):
        main._bind_working_dir(each, str(tmp_path))
    assert tmp_path in record.working_model.parents
    assert _x_of(record.working_model) == pytest.approx(0.5, rel=1e-3)
    assert _x_of(other.working_model) == pytest.approx(1.5, rel=1e-3)
    kept = main._keep_run_input(record, data, "baselines.cellml", model=record.working_model)
    assert _x_of(kept) == pytest.approx(1.5, rel=1e-3)


@pytest.mark.integration
def test_the_generated_model_a_direct_run_keeps_has_its_files(client, derivations, tmp_path):
    record = main._models[_loaded(_upload(client, _files()))]
    record.generated_model = True
    config = {"model_path": str(record.path)}
    main._keep_generated_model(record, str(tmp_path), config)
    assert tmp_path in Path(config["model_path"]).parents
    assert _x_of(config["model_path"]) == pytest.approx(0.5, rel=1e-3)


@pytest.mark.integration
def test_a_workflow_views_flat_model_keeps_its_files(client, derivations, tmp_path):
    files = _files()
    files["toy_flat.cellml"] = files.pop("toy.cellml")
    _write(tmp_path, files)
    view = {"flat_model_path": str(tmp_path / "toy_flat.cellml"), "model_path": "unused"}
    model_id = main._load_cellml_view(view, "step")["model_id"]
    assert _x_end(client, model_id) == pytest.approx(0.5, rel=1e-3)


@pytest.mark.integration
def test_a_reopened_run_keeps_its_files(client, derivations, tmp_path, monkeypatch):
    model = _write(tmp_path / "run", _files())
    monkeypatch.setattr(main.load_outputs, "load_outputs", lambda *a, **k: {
        "study": {"model": str(model)}, "run_dir": str(tmp_path / "run")})
    model_id = _loaded(client.post("/api/working-dir/study", json={"dir": str(tmp_path)}))
    assert _x_end(client, model_id) == pytest.approx(0.5, rel=1e-3)


@pytest.mark.integration
@pytest.mark.parametrize("from_archive", [True, False])
def test_an_exported_archive_carries_the_files(client, derivations, from_archive):
    model_id = _loaded(_upload(client, _files()))
    if not from_archive:
        main._models[model_id].archive_path = None
    sent = client.post("/api/phlynx/send", json={"model_id": model_id, "source": "as_imported"})
    assert sent.status_code == 200, sent.text
    blob = base64.b64decode(sent.json()["base64"])
    names = zipfile.ZipFile(io.BytesIO(blob)).namelist()
    assert sum(name.endswith("_python_derivations.json") for name in names) == 1
    again = _loaded(client.post("/api/omex/upload", files={"file": ("again.omex", blob)}))
    assert _x_end(client, again) == pytest.approx(0.5, rel=1e-3)


@pytest.mark.integration
def test_the_exported_pipelines_model_runs_its_derivations(client, derivations, tmp_path):
    model_id = _loaded(_upload(client, _files()))
    response = client.post("/api/export/pipeline", json={
        "model_id": model_id, "file_prefix": "named",
        "config_outputs_dir": str(tmp_path / "work")})
    assert response.status_code == 200, response.text
    out, files = Path(response.json()["export_dir"]), response.json()["files"]
    assert "generated_models/named/named_python_derivations.json" in files
    assert all((out / name).is_file() for name in files)
    assert _x_of(out / "generated_models/named/named.cellml") == pytest.approx(0.5, rel=1e-3)


def test_a_libcuflynx_that_cannot_copy_them_says_what_is_needed(monkeypatch, tmp_path):
    monkeypatch.setattr(model_derivations, "ca_from",
                        lambda *a: (_ for _ in ()).throw(CaImportError("absent")))
    model = _write(tmp_path / "a", _files())
    with pytest.raises(model_derivations.ModelDerivationsError, match="#1039"):
        model_derivations.copy(model, tmp_path / "b.cellml")
    plain = shutil.copyfile(model, tmp_path / "plain.cellml")
    assert model_derivations.copy(plain, tmp_path / "b.cellml") == []
