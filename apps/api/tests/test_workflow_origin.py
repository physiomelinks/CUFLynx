"""A study's workflow sent to PhLynx and back updates the workflow it came from (#640):
the send records where the workflow is and what it packed; the import keeps that beside
the archive's workflow and offers the update; the update writes only what PhLynx changed,
where the origin keeps it, backing up what it replaces."""

import io
import json
import zipfile
from pathlib import Path

import pytest

import omex_export
import workflow_manager
import workflow_origin as wo
from conftest import LV_MODEL_PATH

VERSION = "cell/k/versions/v1"
CONFIG = [{"module_type": "k", "module_subtype": "v1"}]


def _origin(root: Path) -> Path:
    """A working dir holding a workflow whose target and library sit outside its folder,
    as a study's do: ``sys/wf/wf.json``, its target in ``sys/``, its library ``modules/``."""
    wf = root / "sys" / "wf" / "wf.json"
    wf.parent.mkdir(parents=True)
    wf.write_text(json.dumps({
        "workflow_name": "w", "module_library_dirs": ["../../modules"],
        "target": {"module_array": "../arr.json", "parameters": "../params.json"},
        "steps": [{"id": "fit", "model": {"module_type": "k", "version": "v1",
                                          "parameterisation": "fit"}}]}))
    (root / "sys" / "arr.json").write_text("old array")
    (root / "sys" / "params.json").write_text("old params")
    version = root / "modules" / VERSION
    (version / "parameterisations" / "default").mkdir(parents=True)
    (version / "parameterisations" / "fit").mkdir(parents=True)
    (version / "k_v1_modules_config.json").write_text(json.dumps(CONFIG))
    (version / "k_v1_modules.cellml").write_text("old math")
    (version / "parameterisations" / "default" / "default_parameters.json").write_text("old p")
    (version / "parameterisations" / "fit" / "fit_parameters.json").write_text("fit")
    return wf


def _packed(root: Path) -> dict[str, bytes]:
    """The origin as CA packs it: the workflow's paths made the pack's own."""
    version = root / "modules" / VERSION
    pack = {
        "calibration_workflow.json": json.dumps({
            "workflow_name": "w", "module_library_dirs": ["modules"],
            "target": {"module_array": "inputs/_target/arr.json",
                       "parameters": "inputs/_target/params.json"},
            "steps": [{"id": "fit"}]}).encode(),
        "inputs/_target/arr.json": (root / "sys" / "arr.json").read_bytes(),
        "inputs/_target/params.json": (root / "sys" / "params.json").read_bytes(),
    }
    for path in version.rglob("*"):
        if path.is_file():
            pack[f"modules/{VERSION}/{path.relative_to(version).as_posix()}"] = path.read_bytes()
    return pack


def _returned(pack: dict[str, bytes]) -> dict[str, bytes]:
    """The pack as PhLynx sends it back: the target and Kir's math changed, its default set
    changed, Katp added; its fit set as sent."""
    back = dict(pack)
    back["inputs/_target/arr.json"] = b"new array"
    back["inputs/_target/params.json"] = b"new params"
    back[f"modules/{VERSION}/k_v1_modules.cellml"] = b"new math"
    back[f"modules/{VERSION}/parameterisations/default/default_parameters.json"] = b"new p"
    katp = "modules/Katp/versions/Katp/"
    back[f"{katp}Katp_Katp_modules_config.json"] = json.dumps(
        [{"module_type": "Katp", "module_subtype": "Katp"}]).encode()
    back[f"{katp}Katp_Katp_modules.cellml"] = b"katp math"
    return back


def _unpack(files: dict[str, bytes], directory: Path) -> Path:
    for name, blob in files.items():
        (directory / name).parent.mkdir(parents=True, exist_ok=True)
        (directory / name).write_bytes(blob)
    return directory / "calibration_workflow.json"


@pytest.fixture
def sent(tmp_path):
    """``(working dir, origin workflow, archive workflow)``: a study sent and returned, its
    default set edited at the origin since the send too."""
    work = tmp_path / "work"
    origin = _origin(work)
    pack = _packed(work)
    record = wo.record(str(origin), pack)
    (work / "modules" / VERSION / "parameterisations" / "default" /
     "default_parameters.json").write_text("edited here")
    archive = _unpack(_returned(pack), tmp_path / "archive")
    wo.keep(archive.parent, record)
    return work, origin, archive


def test_the_update_writes_what_phlynx_changed_where_the_origin_keeps_it(sent):
    work, origin, archive = sent
    before = origin.read_text()
    report = wo.update(str(archive), working_dir=str(work))
    version = work / "modules" / VERSION
    assert (work / "sys" / "arr.json").read_text() == "new array"
    assert (work / "sys" / "params.json").read_text() == "new params"
    assert (version / "k_v1_modules.cellml").read_text() == "new math"
    # a version the origin lacks goes into its library, as the archive lays it out
    assert (work / "modules" / "Katp" / "versions" / "Katp" /
            "Katp_Katp_modules.cellml").read_text() == "katp math"
    # what PhLynx left as sent is not written; the steps are the origin's
    assert (version / "parameterisations" / "fit" / "fit_parameters.json").read_text() == "fit"
    assert origin.read_text() == before
    assert str(version / "parameterisations" / "fit" / "fit_parameters.json") not in \
        report["written"]
    assert len(report["added"]) == 2
    # changed at the origin since the send, and by PhLynx: written, and named
    default = version / "parameterisations" / "default" / "default_parameters.json"
    assert default.read_text() == "new p"
    assert report["conflicts"] == [str(default)]


def test_the_update_backs_up_each_file_it_replaces(sent):
    work, _origin, archive = sent
    report = wo.update(str(archive), working_dir=str(work))
    backup = Path(report["backup"])
    assert (backup / "sys" / "arr.json").read_text() == "old array"
    assert (backup / "modules" / VERSION / "parameterisations" / "default" /
            "default_parameters.json").read_text() == "edited here"
    assert "BACKUP.md" in {p.name for p in backup.iterdir()}


def test_an_origin_outside_the_working_dir_is_never_updated(sent, tmp_path):
    _work, origin, archive = sent
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    assert wo.origin_in(str(archive), str(elsewhere)) is None
    with pytest.raises(wo.WorkflowOriginError, match="not in the working dir"):
        wo.update(str(archive), working_dir=str(elsewhere))
    assert (origin.parent.parent / "arr.json").read_text() == "old array"


def test_an_archive_without_a_record_updates_nothing(tmp_path):
    archive = _unpack({"calibration_workflow.json": b"{}"}, tmp_path / "a")
    with pytest.raises(wo.WorkflowOriginError, match="does not record"):
        wo.update(str(archive), working_dir=str(tmp_path))


def test_an_import_offers_to_update_the_workflow_it_was_sent_from(client, tmp_path):
    work = tmp_path / "work"
    origin = _origin(work)
    pack = _packed(work)
    blob, _ = omex_export.build_archive(
        cellml_text=LV_MODEL_PATH.read_text(), values={}, workflow_files=_returned(pack),
        study={"study_name": "w", "workflow_origin": wo.record(str(origin), pack)})
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        manifest = json.loads(zf.read("w_cuflynx_study.json"))
    assert manifest["workflow_origin"]["path"] == str(origin)

    r = client.post("/api/omex/upload", params={"working_dir": str(work)},
                    files={"file": ("w.omex", blob, "application/zip")})
    assert r.status_code == 200, r.text
    offered = r.json()["calibration_workflow"]
    assert offered["origin"] == {"path": str(origin), "name": "wf.json", "changed": True, "held": []}

    r = client.post("/api/workflow/update_from_archive",
                    json={"archive_workflow": offered["path"], "working_dir": str(work)})
    assert r.status_code == 200, r.text
    assert (work / "sys" / "arr.json").read_text() == "new array"

    # elsewhere, the archive's workflow is offered as before, with no update
    r = client.post("/api/omex/upload", params={"working_dir": str(tmp_path / "other")},
                    files={"file": ("w.omex", blob, "application/zip")})
    assert "origin" not in r.json()["calibration_workflow"]


def test_an_origin_targeting_a_cellml_file_is_not_offered_for_updating(sent):
    """#665: the update refuses a target that is not a module array and its parameters, so
    the import does not offer it."""
    work, origin, archive = sent
    assert wo.offer(str(archive), str(work))["changed"] is True
    raw = json.loads(origin.read_text())
    raw["target"] = {"cellml": "../model.cellml"}
    origin.write_text(json.dumps(raw))
    assert wo.offer(str(archive), str(work)) is None


def test_an_import_says_when_its_workflow_runs_another_model(client, tmp_path):
    """T-1680: PhLynx returns the study's model edited and the workflow's target as sent; the
    workflow then runs without the edit, so the import says how the two differ."""
    pytest.importorskip("libcellml")
    pack = {"calibration_workflow.json": json.dumps({
        "workflow_name": "w", "target": {"cellml_model_path": "inputs/_target/lv.cellml"},
        "steps": [{"id": "w"}]}).encode(),
        "inputs/_target/lv.cellml": LV_MODEL_PATH.read_bytes()}

    def offered(values):
        blob, _ = omex_export.build_archive(
            cellml_text=LV_MODEL_PATH.read_text(), values=values, workflow_files=pack,
            study={"study_name": "w"})
        r = client.post("/api/omex/upload", params={"working_dir": str(tmp_path / "work")},
                        files={"file": ("w.omex", blob, "application/zip")})
        assert r.status_code == 200, r.text
        return r.json()["calibration_workflow"]

    assert "model_differs" not in offered({})
    differs = offered({"Lotka_Volterra_module/alpha": 9.0})["model_differs"]
    assert (differs["file"], differs["equations"]) == ("lv.cellml", False)
    assert [(v["name"], v["study"]) for v in differs["values"]] == \
        [("Lotka_Volterra_module/alpha", 9.0)]


def test_an_archive_returned_unchanged_is_offered_as_unchanged(tmp_path):
    """#665: an exported archive dropped back changes nothing, so it is not called changed."""
    work = tmp_path / "work"
    origin = _origin(work)
    pack = _packed(work)
    archive = _unpack(pack, tmp_path / "archive")
    wo.keep(archive.parent, wo.record(str(origin), pack))
    assert wo.offer(str(archive), str(work)) == {
        "path": str(origin), "name": "wf.json", "changed": False, "held": []}


# -- the target's parameters, value by value (#708) --------------------------

def _params(**values) -> str:
    """A parameters file of ``C``'s variables, each ``value`` or ``(value, units, reference)``."""
    leaves = {}
    for name, value in values.items():
        value, units, reference = value if isinstance(value, tuple) else (value, "m", "smith")
        leaves[name] = {"value": value, "units": units, "data_reference": reference}
    return json.dumps({"schema_version": 1, "C": leaves})


@pytest.fixture(autouse=True)
def plan(monkeypatch):
    """CA's plan of the origin (these workflows' models are not real ones): the
    ``target_values`` a test puts in it."""
    values = []
    real = workflow_manager._ca_call
    monkeypatch.setattr(workflow_manager, "_ca_call", lambda name, *a, **k: {
        "target_values": values} if name == "plan_workflow" else real(name, *a, **k))
    return values


def _round_trip(tmp_path, own: str, sent: str, returned: str):
    """``(working dir, archive workflow)``: a workflow whose parameters file is ``own``, sent
    with the values ``sent`` and returned with ``returned``."""
    work = tmp_path / "work"
    origin = _origin(work)
    (work / "sys" / "params.json").write_text(own)
    pack = _packed(work)
    values = tmp_path / "sent.json"
    values.write_text(sent)
    record = json.loads(json.dumps(
        wo.record(str(origin), pack, wo.parameter_values(str(values)))))
    archive = _unpack({**pack, "inputs/_target/params.json": returned.encode()},
                      tmp_path / "archive")
    wo.keep(archive.parent, wo.valid(record))
    return work, archive


def test_values_returned_as_sent_are_not_written(tmp_path):
    """The archive carries every value a run set or fitted, which are not the workflow's
    starting values: returned unedited, however PhLynx writes the numbers, nothing changes."""
    work, archive = _round_trip(
        tmp_path, own=_params(x=1), sent=_params(x=5, y=1.2e-8, z=(3, "m", "")),
        returned=_params(x="5.0", y="0.000000012", z=(3, "m", "phlynx")))
    before = (work / "sys" / "params.json").read_bytes()
    assert wo.offer(str(archive), str(work))["changed"] is False
    assert wo.update(str(archive), working_dir=str(work))["written"] == []
    assert (work / "sys" / "params.json").read_bytes() == before


def test_only_what_phlynx_changed_reaches_the_parameters(tmp_path):
    work, archive = _round_trip(
        tmp_path, own=_params(x=1, k=2, cited=7, u=4, own_only=9),
        sent=_params(x=5, k=2, cited=7, u=4, d=6),
        returned=_params(x=5, k=3, cited=(7, "m", "jones"), u=(4, "mm", "smith"), d=8,
                         new=10, unset="EMPTY_MUST_BE_FILLED"))
    assert wo.offer(str(archive), str(work))["changed"] is True
    report = wo.update(str(archive), working_dir=str(work))
    params = work / "sys" / "params.json"
    assert report["written"] == [str(params)]
    hand = {"origin": "set_by_hand", "reason": "changed in PhLynx"}
    assert json.loads(params.read_text())["C"] == {
        "x": {"value": 1, "units": "m", "data_reference": "smith"},   # set by a step: not an edit
        "k": {"value": 3, "units": "m", "data_reference": "smith", **hand},
        "cited": {"value": 7, "units": "m", "data_reference": "jones"},
        "u": {"value": 4, "units": "mm", "data_reference": "smith", **hand},
        "own_only": {"value": 9, "units": "m", "data_reference": "smith"},
        # the file had no such value: the reference of the one sent is not the new one's
        "d": {"value": 8, "units": "m", "data_reference": "", **hand},
        "new": {"value": 10, "units": "m", "data_reference": "smith"}}
    # once updated, the archive has nothing more to give
    assert wo.offer(str(archive), str(work))["changed"] is False


def test_a_changed_value_a_step_gives_is_named_not_written(tmp_path, plan):
    """Written, a scaled value would be scaled again and a fitted or set one replaced by the
    next run. A derivation's output is written: CA keeps a value set by hand over it."""
    plan += [{"name": "C/x", "set_by": ["scale-x"]},
             {"name": "C/f", "calibrated_by": ["fit"], "estimated_by": ["uq"], "set_by": []},
             {"name": "C/same", "set_by": ["scale-x"]},
             {"name": "C/d", "set_by": [], "derivation": "vol"},
             {"name": "C/k"}]
    work, archive = _round_trip(
        tmp_path, own=_params(x=1, f=2, same=1, d=3, k=4), sent=_params(x=5, f=2.2, same=5, d=3, k=4),
        returned=_params(x=6, f=2.5, same=5, d=30, k=40))
    held = [{"name": "C/x", "value": "6", "units": "m", "steps": ["scale-x"]},
            {"name": "C/f", "value": "2.5", "units": "m", "steps": ["fit", "uq"]}]
    offered = wo.offer(str(archive), str(work))
    assert (offered["changed"], offered["held"]) == (True, held)
    assert wo.update(str(archive), working_dir=str(work))["held"] == held
    values = json.loads((work / "sys" / "params.json").read_text())["C"]
    assert {n: v["value"] for n, v in values.items()} == {"x": 1, "f": 2, "same": 1, "d": 30, "k": 40}
    # with only such values left there is nothing to write, and they are still named
    offered = wo.offer(str(archive), str(work))
    assert (offered["changed"], offered["held"]) == (False, held)


def test_an_origin_whose_steps_cannot_be_read_is_not_updated(tmp_path, monkeypatch):
    work, archive = _round_trip(tmp_path, own=_params(x=1), sent=_params(x=5),
                                returned=_params(x=6))

    def refuse(*_a, **_k):
        raise workflow_manager.WorkflowError("no module library")

    monkeypatch.setattr(workflow_manager, "_ca_call", refuse)
    with pytest.raises(wo.WorkflowOriginError, match="^cannot tell which values its steps set"):
        wo.update(str(archive), working_dir=str(work))


def test_a_parameters_file_changed_here_too_keeps_its_other_values(tmp_path):
    work, archive = _round_trip(tmp_path, own=_params(x=1, k=2), sent=_params(x=1, k=2),
                                returned=_params(x=1, k=3))
    params = work / "sys" / "params.json"
    params.write_text(_params(x=11, k=2))
    report = wo.update(str(archive), working_dir=str(work))
    assert report["conflicts"] == [str(params)]
    values = json.loads(params.read_text())["C"]
    assert (values["x"]["value"], values["k"]["value"]) == (11, 3)


def test_unreadable_returned_parameters_are_refused(tmp_path):
    work, archive = _round_trip(tmp_path, own=_params(x=1), sent=_params(x=1), returned="{no")
    assert wo.offer(str(archive), str(work)) is None
    with pytest.raises(wo.WorkflowOriginError, match="cannot read the parameters"):
        wo.update(str(archive), working_dir=str(work))
