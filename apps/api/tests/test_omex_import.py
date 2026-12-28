"""Load a whole COMBINE archive in one drop (issue #149).

An archive is the study, not any one of its files, so it is accepted on every
import box rather than making the user unzip it and drop three files in order.
"""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import omex_import
import pytest
from conftest import RESOURCES_DIR

EXAMPLE = RESOURCES_DIR / "3compartment.omex"

MANIFEST = """<?xml version="1.0"?>
<omexManifest xmlns="http://identifiers.org/combine.specifications/omex-manifest">
  <content location="./a.cellml" format="cellml"/>
  <content location="./b.cellml" format="cellml" master="true"/>
</omexManifest>
"""


def _zip(members: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Recognition
# ---------------------------------------------------------------------------
def test_recognises_the_extension_and_the_content():
    assert omex_import.is_omex_filename("study.omex")
    assert omex_import.is_omex_filename("STUDY.OMEX")
    assert not omex_import.is_omex_filename("model.cellml")
    # Archives get handed around as .zip too, so content decides.
    assert omex_import.looks_like_omex(_zip({"m.cellml": "<model/>"}))


def test_a_zip_with_no_model_is_not_an_archive_we_handle():
    assert not omex_import.looks_like_omex(_zip({"notes.txt": "hello"}))


def test_non_zip_input_is_rejected_cleanly():
    assert not omex_import.looks_like_omex(b"<?xml version='1.0'?><model/>")
    assert not omex_import.looks_like_omex(b"")


# ---------------------------------------------------------------------------
# Unpacking
# ---------------------------------------------------------------------------
def test_classifies_the_parts_by_name():
    data = _zip(
        {
            "m.cellml": "<model/>",
            "study_obs_data.json": "{}",
            "study_params_for_id.csv": "a,b\n",
            "module_config.json": "{}",
        }
    )
    parts = omex_import.unpack(data)
    assert list(parts["cellml"]) == ["m.cellml"]
    assert parts["obs"][0] == "study_obs_data.json"
    assert parts["params"][0] == "study_params_for_id.csv"
    assert parts["module_config"][0] == "module_config.json"


def test_module_config_is_never_mistaken_for_obs_data():
    """Both are JSON; loading PhLynx's editor state as observations would be
    nonsense."""
    parts = omex_import.unpack(_zip({"m.cellml": "<model/>", "module_config.json": "{}"}))
    assert parts["obs"] is None
    assert parts["module_config"][0] == "module_config.json"


# A PhLynx OMEX as their exporter writes it (services/compress.js): SED-ML is
# the master, the CellML is `model.cellml`, and `simulation.json` rides along as
# plain `application/json` -- exactly the format a real obs_data carries.
PHLYNX_MANIFEST = """<?xml version="1.0" encoding="UTF-8"?>
<omexManifest xmlns="http://identifiers.org/combine.specifications/omex-manifest">
  <content location="." format="http://identifiers.org/combine.specifications/omex"/>
  <content location="./manifest.xml" format="http://identifiers.org/combine.specifications/omex-manifest"/>
  <content location="./document.sedml" format="http://identifiers.org/combine.specifications/sed-ml" master="true"/>
  <content location="./model.cellml" format="http://identifiers.org/combine.specifications/cellml"/>
  <content location="./simulation.json" format="http://purl.org/NET/mediatypes/application/json"/>
  <content location="./flow.json" format="application/x.vnd.phlynx-flow+json"/>
  <content location="./changes.json" format="application/x.vnd.phlynx-changes+json"/>
</omexManifest>
"""


def _phlynx_archive(**extra) -> bytes:
    members = {
        "manifest.xml": PHLYNX_MANIFEST,
        "model.cellml": "<model/>",
        "document.sedml": "<sedML/>",
        "simulation.json": json.dumps({"plots": [], "settings": {}}),
        "flow.json": json.dumps({"id": "phlynx-flow", "nodes": []}),
        "changes.json": json.dumps({"id": "phlynx-changes", "version": "1.0.0", "modified": True}),
    }
    members.update(extra)
    return _zip(members)


def test_a_phlynx_archive_has_no_obs_data_rather_than_a_broken_one():
    """`_classify` used to take *any* leftover .json as observations, so a PhLynx
    archive imported as a parse-error banner: `simulation.json` is declared with
    the same `application/json` a real obs_data carries, and `flow.json` /
    `changes.json` were not known at all (#287/#290)."""
    parts = omex_import.unpack(_phlynx_archive())
    assert parts["obs"] is None
    assert list(parts["cellml"]) == ["model.cellml"]
    # Nothing was dropped on the way in -- an archive that cannot be re-emitted
    # verbatim is one PhLynx's own state does not survive.
    assert set(parts["members"]) == {
        "manifest.xml",
        "model.cellml",
        "document.sedml",
        "simulation.json",
        "flow.json",
        "changes.json",
    }


def test_phlynx_state_is_recognised_after_it_is_renamed():
    """The format specifier is the contract; the filename is not.

    PhLynx flattened its workspace format (phlynx#542) and now writes
    `flow-snapshot.json` where it wrote `flow.json`. Matching on the name stopped
    recognising it, with two consequences: the layout was no longer kept beside
    the model, and an unrecognised JSON falls through to the observations pool --
    so both state files were then reported as candidates "passed over" for an
    obs_data neither ever claimed to be.
    """
    renamed = PHLYNX_MANIFEST.replace("flow.json", "flow-snapshot.json")
    members = {
        "manifest.xml": renamed,
        "model.cellml": "<model/>",
        "document.sedml": "<sedML/>",
        "simulation.json": json.dumps({"plots": []}),
        "flow-snapshot.json": json.dumps({"nodes": []}),
        "changes.json": json.dumps({"modified": True}),
    }
    parts = omex_import.unpack(_zip(members))
    assert parts["roles"]["module_config"] == ["flow-snapshot.json", "changes.json"]
    assert [n for n, _ in parts["phlynx_state"]] == ["flow-snapshot.json", "changes.json"]
    # And therefore out of the obs pool entirely.
    assert [s["name"] for s in parts["obs_skipped"]] == ["simulation.json"]


def test_every_phlynx_state_member_is_carried_not_just_the_first():
    """PhLynx used to keep its state in one file and now keeps it in two, so
    "the first one found" silently drops half of it."""
    parts = omex_import.unpack(_phlynx_archive())
    assert len(parts["phlynx_state"]) == 2
    assert parts["module_config"][0] == parts["phlynx_state"][0][0]


def test_a_real_obs_data_beside_phlynx_state_is_still_found():
    """The exclusion is of declared non-observations, not of every JSON."""
    obs = json.dumps({"protocol_info": {"sim_times": [1.0]}, "data_items": []})
    parts = omex_import.unpack(_phlynx_archive(**{"study_obs_data.json": obs}))
    assert parts["obs"][0] == "study_obs_data.json"


def test_an_unnamed_obs_data_is_recognised_by_its_contents():
    """With no manifest and no `obs` in the name, the document's own shape is
    what separates observations from a companion file."""
    parts = omex_import.unpack(
        _zip(
            {
                "m.cellml": "<model/>",
                "simulation.json": json.dumps({"plots": []}),
                "measurements.json": json.dumps({"data_items": [{"variable": "a/b"}]}),
            }
        )
    )
    assert parts["obs"][0] == "measurements.json"


def test_a_params_for_id_json_is_params_not_obs_data():
    """CUFLynx stores params_for_id as JSON (`_save_params_file`), so an archive
    it writes has to be readable by it -- a params member falling through to the
    obs_data pool means the study comes back without its parameters."""
    parts = omex_import.unpack(
        _zip(
            {
                "m.cellml": "<model/>",
                "study_params_for_id.json": json.dumps({"parameters": []}),
                "study_obs_data.json": json.dumps([{"variable": "a/b"}]),
            }
        )
    )
    assert parts["params"][0] == "study_params_for_id.json"
    assert parts["obs"][0] == "study_obs_data.json"


PARAMETERS_JSON = json.dumps({"schema_version": 1, "a": {"C": {"value": 1}}})


@pytest.mark.parametrize("parameters_name", ["m_parameters.csv", "m_parameters.json"])
def test_a_models_parameters_are_never_its_params_for_id(parameters_name):
    """A module-array model's values (``<prefix>_parameters.json``, or the CSV
    PhLynx writes) beside its params_for_id: each is picked by its name, never by
    which came first or by "param" in the name."""
    parts = omex_import.unpack(_zip({
        "m.cellml": "<model/>",
        parameters_name: PARAMETERS_JSON,
        "m_params_for_id.json": json.dumps({"params": []}),
    }))
    assert parts["params"][0] == "m_params_for_id.json"
    assert parts["roles"]["parameters"] == [parameters_name]


def test_without_a_params_for_id_a_parameters_file_is_not_taken_for_one():
    parts = omex_import.unpack(_zip({
        "m.cellml": "<model/>", "m_parameters.json": PARAMETERS_JSON, "other.csv": "a,b\n"}))
    assert parts["params"] is None
    assert parts["obs_skipped"] == []


def test_a_params_for_id_json_wins_over_its_csv():
    """The JSON is the form CA reads; a CSV beside it is the older copy."""
    parts = omex_import.unpack(_zip({
        "m.cellml": "<model/>",
        "m_params_for_id.csv": "vessel_name,param_name\n",
        "m_params_for_id.json": json.dumps({"params": []}),
    }))
    assert parts["params"][0] == "m_params_for_id.json"


def test_the_manifest_is_returned_parsed():
    parts = omex_import.unpack(_phlynx_archive())
    entries = parts["manifest"]["entries"]
    flow = [e for e in entries if e["location"].endswith("flow.json")][0]
    assert flow["format"] == "application/x.vnd.phlynx-flow+json"
    assert [e for e in entries if e["master"]][0]["location"].endswith("document.sedml")


def test_a_phlynx_archive_imports_through_the_route_without_an_error(client):
    """The user-visible half of the classify fix: no obs_data, no banner."""
    model = (RESOURCES_DIR / "Lotka_Volterra_forced.cellml").read_bytes()
    data = _phlynx_archive(**{"model.cellml": model})
    resp = client.post(
        "/api/omex/upload", files={"file": ("phlynx.omex", data, "application/zip")}
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["obs_data"] is None
    assert body["params_for_id"] is None


def test_the_manifest_picks_the_master_model():
    """Which CellML is the main model is the one thing file names cannot say."""
    parts = omex_import.unpack(
        _zip({"manifest.xml": MANIFEST, "a.cellml": "<a/>", "b.cellml": "<b/>"})
    )
    assert parts["master"] == "b.cellml"
    assert list(parts["cellml"])[0] == "b.cellml"


def test_every_cellml_is_kept_for_a_non_flattened_model():
    """A model that imports sisters needs them all; the upload path flattens."""
    parts = omex_import.unpack(_zip({"main.cellml": "<a/>", "units.cellml": "<b/>"}))
    assert set(parts["cellml"]) == {"main.cellml", "units.cellml"}


def test_a_missing_or_broken_manifest_is_not_fatal():
    """Archives in the wild have wrong manifests; the contents are identifiable."""
    parts = omex_import.unpack(_zip({"manifest.xml": "not xml", "m.cellml": "<m/>"}))
    assert list(parts["cellml"]) == ["m.cellml"]


def test_an_archive_with_no_model_is_rejected_with_a_reason():
    with pytest.raises(omex_import.OmexImportError, match="no .cellml"):
        omex_import.unpack(_zip({"obs_data.json": "{}"}))


def test_an_empty_or_corrupt_archive_is_rejected():
    with pytest.raises(omex_import.OmexImportError, match="empty"):
        omex_import.unpack(_zip({}))
    with pytest.raises(omex_import.OmexImportError, match="readable"):
        omex_import.unpack(b"not a zip")


# ---------------------------------------------------------------------------
# module_config
# ---------------------------------------------------------------------------
def test_module_config_is_kept_beside_the_outputs(tmp_path):
    saved = omex_import.save_module_config(b'{"version": 1}', str(tmp_path))
    assert saved and Path(saved).name == "module_config.json"
    assert json.loads(Path(saved).read_text())["version"] == 1


def test_a_corrupt_module_config_is_not_written(tmp_path):
    """Writing a broken file under a name PhLynx will read is worse than none."""
    assert omex_import.save_module_config(b"{not json", str(tmp_path)) is None
    assert not (tmp_path / "module_config.json").exists()


def test_no_output_dir_means_no_copy(tmp_path):
    assert omex_import.save_module_config(b"{}", None) is None


# ---------------------------------------------------------------------------
# Through the route, with the real example archive
# ---------------------------------------------------------------------------
def test_the_example_archive_exists():
    """The issue asks for a 3compartment example to test with."""
    assert EXAMPLE.is_file(), "resources/3compartment.omex is missing"


def test_one_drop_loads_model_obs_and_params(client, tmp_path):
    with open(EXAMPLE, "rb") as fh:
        resp = client.post(
            "/api/omex/upload",
            params={"output_dir": str(tmp_path)},
            files={"file": (EXAMPLE.name, fh, "application/zip")},
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["model_id"] and body["variable_count"] > 0
    assert body["model_filename"] == "3compartment_flat.cellml"
    assert len(body["obs_data"]["data_items"]) == 6
    assert len(body["params_for_id"]["params"]) == 4
    # PhLynx's state kept, so the archive round-trips through the editor.
    assert Path(body["module_config_path"]).is_file()


def test_module_config_lands_beside_the_model_not_among_the_outputs(client, tmp_path):
    """It is the model's editor state, not a result, so it goes into
    ``generated_models/<prefix>/`` -- the layout the export bundle uses and CA
    resolves a model path against. It used to sit at the top of the outputs
    directory, among files the user had asked a calibration to produce."""
    with open(EXAMPLE, "rb") as fh:
        resp = client.post(
            "/api/omex/upload",
            params={"output_dir": str(tmp_path)},
            files={"file": (EXAMPLE.name, fh, "application/zip")},
        )
    assert resp.status_code == 200, resp.text
    saved = Path(resp.json()["module_config_path"])
    assert saved.name == "module_config.json"
    assert saved.parent.parent == tmp_path / "inputs" / "generated_models" / "3compartment_flat"
    assert saved.is_file()
    assert not (tmp_path / "module_config.json").exists()


def test_the_loaded_model_behaves_like_any_other(client, tmp_path):
    with open(EXAMPLE, "rb") as fh:
        body = client.post(
            "/api/omex/upload", files={"file": (EXAMPLE.name, fh, "application/zip")}
        ).json()
    assert client.get(f"/api/models/{body['model_id']}/variables").status_code == 200


def test_an_archive_with_only_a_model_still_loads(client):
    """Refusing it would be worse than loading what is there."""
    data = _zip({"m.cellml": (RESOURCES_DIR / "Lotka_Volterra_forced.cellml").read_bytes()})
    resp = client.post("/api/omex/upload", files={"file": ("m.omex", data, "application/zip")})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["model_id"]
    assert body["obs_data"] is None and body["params_for_id"] is None


def test_a_bad_part_is_reported_without_losing_the_model(client):
    data = _zip(
        {
            "m.cellml": (RESOURCES_DIR / "Lotka_Volterra_forced.cellml").read_bytes(),
            "obs_data.json": "{not json",
        }
    )
    resp = client.post("/api/omex/upload", files={"file": ("m.omex", data, "application/zip")})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["model_id"]  # the model still landed
    assert body["obs_data"]["error"]


def test_a_non_archive_is_a_422_not_a_crash(client):
    resp = client.post(
        "/api/omex/upload", files={"file": ("x.omex", b"not a zip", "application/zip")}
    )
    assert resp.status_code == 422
    assert "readable" in resp.json()["detail"]


# ---------------------------------------------------------------------------
# An archive whose model is a Myokit .mmt (#27 + #149)
# ---------------------------------------------------------------------------
MMT_EXAMPLE = RESOURCES_DIR / "br-1977.omex"


def test_the_myokit_example_archive_exists():
    assert MMT_EXAMPLE.is_file(), "resources/br-1977.omex is missing"


def test_the_myokit_archive_holds_a_model_and_a_params_file():
    """No obs_data in it, deliberately: the protocol comes from the .mmt itself,
    which is the case this archive exists to cover."""
    with zipfile.ZipFile(MMT_EXAMPLE) as zf:
        names = sorted(Path(n).name for n in zf.namelist())
    assert names == ["br-1977.mmt", "br-1977_params_for_id.csv", "manifest.xml"]


def test_an_mmt_is_recognised_as_an_archives_model():
    data = _zip({"manifest.xml": MANIFEST, "model.mmt": b"[[model]]\n"})
    assert omex_import.looks_like_omex(data)
    assert omex_import.unpack(data)["master"] == "model.mmt"


def test_a_cellml_wins_when_an_archive_carries_both():
    """An archive shipping both has presumably already been converted, and the
    CellML is the copy its author chose to ship."""
    data = _zip({"model.mmt": b"[[model]]\n", "model.cellml": b"<model/>"})
    assert omex_import.unpack(data)["master"] == "model.cellml"


def test_an_archive_with_neither_says_what_it_wanted():
    data = _zip({"notes.txt": b"hello"})
    with pytest.raises(omex_import.OmexImportError, match=r"\.cellml or \.mmt"):
        omex_import.unpack(data)


@pytest.mark.integration
def test_the_myokit_archive_loads_model_and_params_in_one_drop(
    client, requires_simulation, requires_myokit_parser, tmp_path
):
    with open(MMT_EXAMPLE, "rb") as fh:
        resp = client.post(
            "/api/omex/upload",
            params={"output_dir": str(tmp_path)},
            files={"file": (MMT_EXAMPLE.name, fh, "application/zip")},
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()

    # Converted on the way in, so the rest of the app sees CellML as usual.
    assert body["converted_from"] == "br-1977.mmt"
    assert body["model_filename"] == "br-1977.cellml"
    assert len(body["odes"]) == 8  # Beeler-Reuter: m, h, j, d, f, x1, Cai, V
    assert [p["qname"] for p in body["params_for_id"]["params"]] == ["ina/gNaBar"]


@pytest.mark.integration
def test_the_archives_protocol_comes_from_the_mmt(
    client, requires_simulation, requires_myokit_parser
):
    """The archive carries no obs_data. Without this the study would load unpaced
    -- a model and a parameter to fit, and nothing driving it."""
    with open(MMT_EXAMPLE, "rb") as fh:
        body = client.post(
            "/api/omex/upload", files={"file": (MMT_EXAMPLE.name, fh, "application/zip")}
        ).json()

    obs = body["obs_data"]
    assert obs is not None and obs.get("derived_from_mmt") is True
    assert obs["filename"] == "br-1977_obs_data.json"
    protocol = obs["protocol_info"]
    assert protocol["experiment_labels"] == ["pacing, period 1000"]
    # No data_items: what to measure is not in a .mmt.
    assert obs["data_items"] == []

    # As a declared pacing shape, not as sub-experiments holding levels: the
    # archive has to produce what a dropped .mmt produces, and an expansion
    # would still run correctly while losing the period the .mmt stated.
    assert protocol["sim_times"] == [[2000.0]]
    assert protocol["params_to_change"] == {"engine/pace": [["engine_pace"]]}
    assert protocol["protocol_shapes"]["engine_pace"]["events"] == [
        {"level": 1.0, "start": 100.0, "length": 2.0, "period": 1000.0, "multiplier": 0}
    ]


@pytest.mark.integration
def test_the_archive_and_the_bare_mmt_give_the_same_protocol(
    client, requires_simulation, requires_myokit_parser
):
    """Two routes into the same conversion, so they must not drift apart. The
    archive path is easy to leave behind: it has its own upload route, and this
    is the assertion that notices."""
    with open(MMT_EXAMPLE, "rb") as fh:
        from_archive = client.post(
            "/api/omex/upload", files={"file": (MMT_EXAMPLE.name, fh, "application/zip")}
        ).json()["obs_data"]["protocol_info"]

    with open(RESOURCES_DIR / "br-1977.mmt", "rb") as fh:
        from_file = client.post(
            "/api/models/upload", files={"file": ("br-1977.mmt", fh, "text/plain")}
        ).json()["protocol_obs_data"]["obs_data"]["protocol_info"]

    assert from_archive == from_file


@pytest.mark.integration
def test_an_obs_data_in_the_archive_beats_the_mmts_own_protocol(
    client, requires_simulation, requires_myokit_parser
):
    """The author's file is the author's intent; a derived protocol must not
    displace one they shipped."""
    mine = {
        "protocol_info": {
            "pre_times": [0.0],
            "sim_times": [[500.0]],
            "params_to_change": {"engine/pace": [[0.0]]},
            "experiment_labels": ["mine"],
        },
        "data_items": [],
    }
    with zipfile.ZipFile(MMT_EXAMPLE) as src:
        members = {n: src.read(n) for n in src.namelist()}
    members["br-1977_obs_data.json"] = json.dumps(mine).encode()

    resp = client.post(
        "/api/omex/upload", files={"file": ("mixed.omex", _zip(members), "application/zip")}
    )
    assert resp.status_code == 200, resp.text
    obs = resp.json()["obs_data"]
    assert obs.get("derived_from_mmt") is not True
    assert obs["protocol_info"]["experiment_labels"] == ["mine"]


@pytest.mark.integration
def test_the_whole_archive_simulates_as_dropped(
    client, requires_simulation, requires_myokit_parser
):
    """The point of the archive: drop it, and the study runs. Two stimuli in the
    .mmt's protocol, so two action potentials."""
    with open(MMT_EXAMPLE, "rb") as fh:
        body = client.post(
            "/api/omex/upload", files={"file": (MMT_EXAMPLE.name, fh, "application/zip")}
        ).json()

    resp = client.post(
        "/api/protocol/run",
        json={"model_id": body["model_id"], "params": {}, "outputs": ["membrane/V"]},
    )
    assert resp.status_code == 200, resp.text
    exp = resp.json()["experiments"][0]
    v = exp["outputs"]["membrane/V"]
    assert exp["time"][-1] == pytest.approx(2000, abs=1)
    assert sum(1 for a, b in zip(v, v[1:]) if a <= 0 < b) == 2


@pytest.mark.integration
def test_the_calibration_parameter_from_the_archive_moves_the_model(
    client, requires_simulation, requires_myokit_parser
):
    """params_for_id and the protocol have to reach the same model: a parameter
    loaded against a model the protocol does not drive would look fine and fit
    nothing."""
    with open(MMT_EXAMPLE, "rb") as fh:
        body = client.post(
            "/api/omex/upload", files={"file": (MMT_EXAMPLE.name, fh, "application/zip")}
        ).json()
    model_id = body["model_id"]

    def peak(gna):
        r = client.post(
            "/api/protocol/run",
            json={
                "model_id": model_id,
                "params": {"ina/gNaBar": gna},
                "outputs": ["membrane/V"],
            },
        )
        assert r.status_code == 200, r.text
        return max(r.json()["experiments"][0]["outputs"]["membrane/V"])

    assert peak(1.0) != pytest.approx(peak(8.0), abs=1e-3)


# ---------------------------------------------------------------------------
# Nothing loads quietly
#
# Every way an import can come up short of a whole study, and the sentence the
# user gets for it. The failure that prompted these: a pre-#466 obs_data in the
# archive was read, rejected by CA, and reported as a clause on the end of a
# blue "Loaded 3compartment.omex" -- so the study looked loaded and the
# observations tab was simply empty. An empty tab must never be the only thing
# that says something went wrong.
# ---------------------------------------------------------------------------
def _model_bytes() -> bytes:
    return (RESOURCES_DIR / "Lotka_Volterra_forced.cellml").read_bytes()


def _example_obs_data() -> dict:
    """The shipped example's obs_data, read out of the archive it travels in."""
    with zipfile.ZipFile(EXAMPLE) as zf:
        name = next(n for n in zf.namelist() if n.endswith("_obs_data.json"))
        return json.loads(zf.read(name))


def _upload(client, members: dict, **params):
    return client.post(
        "/api/omex/upload",
        params=params,
        files={"file": ("study.omex", _zip(members), "application/zip")},
    )


def test_a_json_that_could_have_been_the_obs_data_is_named_with_the_reason(client):
    """The quiet case: a member that is neither named `obs` nor shaped like an
    obs_data is passed over by the sniff, and used to leave no trace at all."""
    resp = _upload(client, {"m.cellml": _model_bytes(),
                            "measurements.json": json.dumps({"readings": [1, 2, 3]})})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["model_id"]  # the model still landed
    warning = " ".join(body["warnings"])
    assert "measurements.json" in warning
    assert "data_items" in warning and "protocol_info" in warning


def test_an_unparseable_json_beside_the_model_is_reported_not_ignored(client):
    resp = _upload(client, {"m.cellml": _model_bytes(), "study.json": "{not json"})
    assert resp.status_code == 200, resp.text
    warning = " ".join(resp.json()["warnings"])
    assert "study.json" in warning and "not valid JSON" in warning


def test_an_empty_json_member_says_it_is_empty(client):
    resp = _upload(client, {"m.cellml": _model_bytes(), "study.json": ""})
    assert resp.status_code == 200, resp.text
    assert "empty" in " ".join(resp.json()["warnings"])


def test_an_archive_carrying_no_observations_at_all_loads_quietly(client):
    """Neither an obs_data nor a params_for_id is required to drop a study in.

    This used to spend a sentence saying the archive had none, which is true of
    every model-only archive and of every PhLynx project export -- so it was a
    banner that fired on the ordinary case. The tabs being empty already says
    it. What still gets said is the case below: a member that *might* have been
    the observations and could not be read."""
    resp = _upload(client, {"m.cellml": _model_bytes()})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["obs_data"] is None
    assert body["params_for_id"] is None
    assert body["warnings"] == []


def test_a_member_the_manifest_accounts_for_is_not_reported(client):
    """The producer listed it and said what it is, so it is their business.

    A PhLynx archive carries three such members -- the flow snapshot, the changes
    log and the simulation settings -- and naming all three on every import,
    under a heading about missing observations, is how a banner becomes
    something people click past. A member nothing explains is still reported;
    see `test_a_json_that_could_have_been_the_obs_data_is_named_with_the_reason`.
    """
    model = (RESOURCES_DIR / "Lotka_Volterra_forced.cellml").read_bytes()
    resp = client.post(
        "/api/omex/upload",
        files={"file": ("phlynx.omex", _phlynx_archive(**{"model.cellml": model}),
                        "application/zip")},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["warnings"] == []

def test_a_rejected_obs_data_is_a_failure_not_a_quiet_omission(client, requires_ca):
    """The shape of the bug this section exists for: the member was found and
    read, and the study still has to come back saying it was not loaded.

    A typo'd key is CA's to catch, so this needs one. The structural refusals
    below are CUFLynx's own and hold with no CA at all."""
    obs = json.dumps({"protocol_info": {"pre_times": [0.0], "sim_times": [[1.0]]},
                      "data_items": [{"data_item_name": "x", "opperation": "max"}]})
    resp = _upload(client, {"m.cellml": _model_bytes(), "obs_data.json": obs})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["obs_data"]["error"]
    assert body["obs_data"]["filename"] == "obs_data.json"
    # Not half-loaded: nothing claims there are data_items when there are none.
    assert "data_items" not in body["obs_data"]


def test_an_obs_data_out_of_range_of_its_protocol_names_the_item(client):
    """A structural refusal from CUFLynx's own checks, which name the index --
    those messages must survive the archive path, not be flattened into "bad"."""
    obs = json.dumps(
        {
            "protocol_info": {"pre_times": [0.0], "sim_times": [[1.0]]},
            "data_items": [{"data_item_name": "x", "experiment_idx": 4}],
        }
    )
    resp = _upload(client, {"m.cellml": _model_bytes(), "obs_data.json": obs})
    body = resp.json()
    assert "experiment_idx 4 out of range" in body["obs_data"]["error"]
    assert "data_items[0]" in body["obs_data"]["error"]


def test_a_series_without_its_obs_dt_is_refused_with_the_missing_key(client):
    obs = json.dumps(
        {
            "protocol_info": {"pre_times": [0.0], "sim_times": [[1.0]]},
            "data_items": [{"data_item_name": "x", "data_type": "series"}],
        }
    )
    resp = _upload(client, {"m.cellml": _model_bytes(), "obs_data.json": obs})
    assert "obs_dt is required" in resp.json()["obs_data"]["error"]


def test_a_params_for_id_that_cannot_be_read_is_reported_beside_a_loaded_obs(client):
    """One bad part does not take the others down, and does not hide either."""
    obs = json.dumps({"protocol_info": {"pre_times": [0.0], "sim_times": [[1.0]]},
                      "data_items": []})
    resp = _upload(
        client,
        {"m.cellml": _model_bytes(), "obs_data.json": obs, "params_for_id.csv": "not,a,params\n"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["params_for_id"]["error"]
    assert body["obs_data"].get("error") is None
    assert body["obs_data"]["n_data_items"] == 0


def test_phlynx_state_that_could_not_be_kept_is_reported(client, tmp_path):
    """It is the study's layout in the sibling editor, and losing it silently
    means the archive stops round-tripping with no one the wiser (#149)."""
    resp = _upload(
        client,
        {"m.cellml": _model_bytes(), "module_config.json": "{not json"},
        output_dir=str(tmp_path),
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["module_config_path"] is None
    assert "module_config.json" in " ".join(body["warnings"])


def test_no_outputs_directory_is_not_reported_as_a_loss(client):
    """The copy beside the model is a convenience: the archive itself is kept
    whole and `omex_export` re-emits PhLynx's members verbatim, so nothing is
    actually lost. Warning here would put a banner on every import until an
    outputs directory is set -- which is how the real one stops being read."""
    resp = _upload(client, {"m.cellml": _model_bytes(), "module_config.json": "{}"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["module_config_path"] is None
    assert not any("module_config" in w for w in body["warnings"]), body["warnings"]


def test_a_study_that_loaded_whole_warns_about_nothing(client, tmp_path, requires_ca):
    """The other half of the contract: warnings that cry wolf get ignored, so a
    complete archive has to come back with an empty list.

    Needs CA, because without one the honest answer is not silence -- it is the
    "nobody checked this" warning that this whole change exists to produce."""
    with open(EXAMPLE, "rb") as fh:
        resp = client.post(
            "/api/omex/upload",
            params={"output_dir": str(tmp_path)},
            files={"file": (EXAMPLE.name, fh, "application/zip")},
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["obs_data"]["data_items"] and body["params_for_id"]["params"]
    assert body["warnings"] == []


def test_the_reasons_are_carried_out_of_unpack_for_every_passed_over_member():
    """Reported per member, so an archive with two candidates does not have one
    of them silently stand for both."""
    parts = omex_import.unpack(
        _zip(
            {
                "m.cellml": "<model/>",
                "a.json": "{not json",
                "b.json": json.dumps({"settings": {}}),
            }
        )
    )
    assert parts["obs"] is None
    by_name = {s["name"]: s["reason"] for s in parts["obs_skipped"]}
    assert set(by_name) == {"a.json", "b.json"}
    assert "not valid JSON" in by_name["a.json"]
    assert "data_items" in by_name["b.json"]


def test_a_found_obs_data_leaves_the_other_members_unremarked():
    """With observations in hand a leftover `simulation.json` is simply not
    observations -- reporting it would train the user to ignore the banner."""
    obs = json.dumps({"protocol_info": {"sim_times": [1.0]}, "data_items": []})
    parts = omex_import.unpack(_phlynx_archive(**{"study_obs_data.json": obs}))
    assert parts["obs_skipped"] == []


# ---------------------------------------------------------------------------
# An obs_data in the old vocabulary (`variable` / `name_for_plotting`) is
# refused by CA's schema, by name.
# ---------------------------------------------------------------------------
def _legacy_obs() -> str:
    return json.dumps(
        {
            "protocol_info": {"pre_times": [0.0], "sim_times": [[1.0]], "params_to_change": {}},
            "data_items": [
                {
                    "variable": "pressure aortic root",
                    "name_for_plotting": "u_{AR}",
                    "data_type": "constant",
                    "operation": op,
                    "operands": ["aortic_root/u"],
                    "unit": "J_per_m3",
                    "weight": 1.0,
                    "value": 1.0,
                    "std": 0.1,
                    "cost_type": "gaussian_MLE",
                }
                for op in ("mean", "max", "min")
            ],
        }
    )


def test_an_archive_in_the_old_vocabulary_gets_cas_refusal(client, requires_ca):
    resp = _upload(client, {"m.cellml": _model_bytes(), "obs_data.json": _legacy_obs()})
    assert resp.status_code == 200, resp.text
    error = resp.json()["obs_data"]["error"]
    # CA's own complaint, unparaphrased, so it matches what a run would say.
    assert "variable" in error and "cuflynx-upgrade obs-data" in error


def test_an_mmt_archive_whose_protocol_filled_the_slot_is_not_told_it_has_none(
    client, requires_simulation, requires_myokit_parser
):
    """The .mmt's own `[[protocol]]` becomes the study's obs_data when the
    archive carries none (#27). The slot is what matters, not where it was
    filled from -- so the "no obs_data" sentence has to be decided after that."""
    with open(MMT_EXAMPLE, "rb") as fh:
        resp = client.post(
            "/api/omex/upload", files={"file": (MMT_EXAMPLE.name, fh, "application/zip")}
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["obs_data"] and body["obs_data"].get("derived_from_mmt")
    assert not any("carries no obs_data" in w for w in body["warnings"]), body["warnings"]


# ---------------------------------------------------------------------------
# obs_data: by name, then "obs_data_name", then data_items / protocol_info;
# params_for_id: by name only. Nothing found means nothing loaded.
# ---------------------------------------------------------------------------
OBS_OBJECT = json.dumps({"protocol_info": {}, "data_items": []})


def _members(**files) -> dict:
    return {"model.cellml": "<model/>", **files}


def test_a_library_instance_with_no_data_loads_no_obs_data_and_no_params():
    """A module library's instance archive with only parameters: its module config
    (a bare list), verification config and model parameters are none of them the
    study's observations or its parameters to identify."""
    parts = omex_import.unpack(_zip(_members(**{
        "heart_vp_modules_config.json": json.dumps([{"module_type": "heart", "module_subtype": "vp"}]),
        "heart_vp_verification_config.json": json.dumps({"sim_time": 1.0, "validation": {}}),
        "default_parameters.csv": "variable_name,units,value\nT,second,1\n",
        "heart_vp_default_model_parameters.csv": "variable_name,units,value\nT,second,1\n",
    })))
    assert parts["obs"] is None
    assert parts["params"] is None


def test_obs_data_is_found_by_its_name():
    for name in ("obs_data.json", "inst_obs_data.json"):
        parts = omex_import.unpack(_zip(_members(**{name: "[]", "other.json": OBS_OBJECT})))
        assert parts["obs"][0] == name


def test_a_validation_obs_data_is_never_the_obs_data():
    """Held-out data is what checks a calibration, so it is never what the calibration
    fits: not by its name, and not by its contents when nothing else turned up."""
    parts = omex_import.unpack(_zip(_members(**{
        "inst_validation_obs_data.json": OBS_OBJECT,
        "inst_parameters.csv": "a,b\n",
    })))
    assert parts["obs"] is None
    skipped = {s["name"]: s for s in parts["obs_skipped"]}
    assert "held-out" in skipped["inst_validation_obs_data.json"]["reason"]
    assert not skipped["inst_validation_obs_data.json"]["identified"]   # worth telling the user
    parts = omex_import.unpack(_zip(_members(**{
        "inst_validation_obs_data.json": OBS_OBJECT,
        "inst_obs_data.json": OBS_OBJECT,
    })))
    assert parts["obs"][0] == "inst_obs_data.json"


def test_names_may_join_with_a_hyphen():
    parts = omex_import.unpack(_zip(_members(**{
        "LV-obs_data.json": OBS_OBJECT,
        "LV-params_for_id.csv": "vessel_name,param_name\nv,p\n",
    })))
    assert parts["obs"][0] == "LV-obs_data.json"
    assert parts["params"][0] == "LV-params_for_id.csv"


def test_the_library_instance_warning_names_only_what_could_be_observations():
    """The module config is positively not observations and is not mentioned; the
    verification config could have been, so it is named with what it has instead, and
    the sentence states the rule actually used."""
    import main
    parts = omex_import.unpack(_zip(_members(**{
        "heart_vp_modules_config.json": json.dumps([{"module_type": "heart", "module_subtype": "vp"}]),
        "heart_vp_verification_config.json": json.dumps({"sim_time": 1.0, "validation": {}}),
    })))
    (warning,) = main._no_obs_data_warning(parts, "archive")
    assert "heart_vp_modules_config.json" not in warning
    assert "heart_vp_verification_config.json (it is a JSON object with none of" in warning
    assert "'sim_time'" in warning
    assert "()" not in warning
    assert "'obs' in its name" not in warning
    assert "obs_data.json or <name>_obs_data.json" in warning


def test_an_unnamed_list_says_why_it_was_passed_over():
    assert "only taken as the obs_data under an obs_data name" in omex_import.why_not_obs_data(b'[{"a": 1}]')
    assert omex_import.obs_verdict(b'[{"module_type": "heart"}]') == (
        "it is a module config (a list of module entries), not observations", True)


def test_obs_data_name_comes_before_data_items():
    parts = omex_import.unpack(_zip(_members(**{
        "a.json": OBS_OBJECT,
        "b.json": json.dumps({"obs_data_name": "b", "data_items": []}),
    })))
    assert parts["obs"][0] == "b.json"


def test_a_bare_list_is_only_obs_data_by_name():
    parts = omex_import.unpack(_zip(_members(**{"items.json": json.dumps([{"data_item_name": "a"}])})))
    assert parts["obs"] is None


def test_params_for_id_is_found_by_its_name_only():
    parts = omex_import.unpack(_zip(_members(**{
        "inst_parameters.csv": "a,b\n",
        "params.csv": "a,b\n",
        "inst_params_for_id.csv": "vessel_name,param_name\nv,p\n",
    })))
    assert parts["params"][0] == "inst_params_for_id.csv"
    parts = omex_import.unpack(_zip(_members(**{"params.csv": "a,b\n", "fit_params.csv": "a,b\n"})))
    assert parts["params"] is None


def test_an_obs_data_with_only_validation_data_is_found_by_its_prediction_items():
    held_out = json.dumps({"prediction_items": [
        {"data_item_name": "x_validation", "operands": ["mod/x"], "unit": "dimensionless",
         "data_type": "series", "value": [1.0, 2.0], "std": [0.1, 0.1], "obs_dt": 1.0}]})
    parts = omex_import.unpack(_zip(_members(**{
        "held_out.json": held_out,
        "notes.json": json.dumps({"comment": "not observations"}),
    })))
    assert parts["obs"][0] == "held_out.json"


# ---------------------------------------------------------------------------
# A modular archive (PhLynx #1050, CUFLynx #407)
# ---------------------------------------------------------------------------
#: PhLynx's own modular export, from its ``modularOmex.integration.test.js``:
#: ``document.sedml`` is the manifest's master and runs ``model.cellml``, which
#: imports ``decay.cellml`` and ``units/ticks.cellml``; ``decay.cellml`` imports
#: the units file too.
MODULAR = RESOURCES_DIR / "phlynx_modular_decay.omex"


def test_a_sedml_master_leads_to_the_model_it_runs():
    parts = omex_import.unpack(MODULAR.read_bytes())
    assert parts["master"] == "model.cellml"
    assert parts["roles"]["cellml"][0] == "model.cellml"
    # Keyed by archive path, so the units file keeps its folder.
    assert set(parts["cellml"]) == {"model.cellml", "decay.cellml", "units/ticks.cellml"}


def test_without_a_manifest_master_the_import_root_is_the_model():
    data = _zip(
        {
            "units/u.cellml": "<model/>",
            "a_module.cellml": '<model><import xlink:href="units/u.cellml"/></model>',
            "main.cellml": '<model><import xlink:href="a_module.cellml"/></model>',
        }
    )
    assert omex_import.unpack(data)["master"] == "main.cellml"


def test_a_phlynx_modular_archive_loads(client, tmp_path, requires_simulation):
    with open(MODULAR, "rb") as fh:
        resp = client.post(
            "/api/omex/upload",
            params={"output_dir": str(tmp_path)},
            files={"file": (MODULAR.name, fh, "application/zip")},
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["model_filename"] == "model.cellml"
    variables = client.get(f"/api/models/{body['model_id']}/variables").json()
    assert variables["odes"] == ["decay_1/x", "decay_2/x"]
    assert variables["initial_values"] == {
        "instance_parameters/decay_1_x_init": 2.0,
        "instance_parameters/decay_1_k": 0.5,
        "instance_parameters/decay_2_x_init": 2.0,
        "instance_parameters/decay_2_k": 0.5,
    }



# ---------------------------------------------------------------------------
# A params_for_id naming variables the model no longer has (#525)
# ---------------------------------------------------------------------------
_LV = "Lotka_Volterra_module"


def _lv_params_with(*extra: dict) -> str:
    rows = [{"targets": [f"{_LV}/{p}"], "min": 0.01, "max": 5} for p in ("alpha", "beta")]
    return json.dumps({"version": 1, "params": rows + list(extra)})


def test_a_reimported_params_for_id_loses_the_variables_the_model_no_longer_has(client, tmp_path):
    """K_C was merged away in PhLynx; the archive's params_for_id still names it, and
    CA refuses a params_for_id naming a variable the model lacks, selected or not."""
    params = _lv_params_with(
        {"targets": [f"{_LV}/K_C"], "min": 0.1, "max": 1},
        {"name": "rates", "targets": [f"{_LV}/delta", f"{_LV}/K_old"], "min": 0.01, "max": 2},
    )
    resp = _upload(client, {"m.cellml": _model_bytes(), "params_for_id.json": params},
                   output_dir=str(tmp_path))
    assert resp.status_code == 200, resp.text
    body = resp.json()

    loaded = body["params_for_id"]["params"]
    assert [p["qnames"] for p in loaded] == [
        [f"{_LV}/alpha"], [f"{_LV}/beta"], [f"{_LV}/delta"]]
    warning = next(w for w in body["warnings"] if "K_C" in w)
    assert f"{_LV}/K_old" in warning
    # The slot says the note is about this file, so a replaced params_for_id takes it away (#821).
    assert body["params_for_id"]["warnings"] == [warning]

    # The stored file, the one every run hands CA, has lost them too.
    stored = json.loads(next((tmp_path / "inputs" / "params_for_id").rglob("*.json")).read_text())
    named = " ".join(t for e in stored["params"] for t in e["targets"])
    assert "K_C" not in named and "K_old" not in named


def test_a_params_for_id_the_model_fully_has_loads_without_a_warning(client):
    resp = _upload(client, {"m.cellml": _model_bytes(), "params_for_id.json": _lv_params_with()})
    body = resp.json()
    assert len(body["params_for_id"]["params"]) == 2
    assert not [w for w in body["warnings"] if "no variable" in w]
