"""schema_checks.status: whether libcuflynx checks input files against their schemas here."""
import ast
import pathlib
import sys
import types

import pytest

import schema_checks

_SPEC = pathlib.Path(__file__).resolve().parents[3] / "packaging" / "cuflynx.spec"


_PIN = {"tag": "v0.1.0", "commit": "f71da7f95c7c0cf78210af2c1917b55a2ab9b2f0"}


def _fake_libcuflynx(monkeypatch, problems, **pinned):
    validation = types.SimpleNamespace(problems=problems)
    schemas = types.SimpleNamespace(OBS_DATA_SCHEMA="obs_data.schema.json", **pinned)
    monkeypatch.setitem(sys.modules, "libcuflynx.schemas.validation", validation)
    monkeypatch.setitem(sys.modules, "libcuflynx.schemas", schemas)


def test_available_when_the_obs_data_schema_refuses_an_empty_file(monkeypatch):
    _fake_libcuflynx(monkeypatch, lambda name, doc: [("protocol_info", "required", "")])
    assert schema_checks.status() == {"available": True, "reason": None, "physiome_schemas": None}


def test_the_physiome_schemas_pin_is_libcuflynxs(monkeypatch):
    _fake_libcuflynx(monkeypatch, lambda name, doc: [("x", "y", "")], PHYSIOME_SCHEMAS=dict(_PIN))
    assert schema_checks.status()["physiome_schemas"] == _PIN


@pytest.mark.parametrize("pinned", [{}, {"PHYSIOME_SCHEMAS": None}, {"PHYSIOME_SCHEMAS": {"commit": "f71da7f"}}])
def test_a_libcuflynx_without_a_pin_reports_none(monkeypatch, pinned):
    _fake_libcuflynx(monkeypatch, lambda name, doc: [("x", "y", "")], **pinned)
    assert schema_checks.pin() is None


def test_the_bundle_missing_a_data_file_of_jsonschema_is_reported(monkeypatch):
    # what the 0.8.0 check build did: jsonschema bundled, rfc3987_syntax's grammar not
    _fake_libcuflynx(monkeypatch, lambda name, doc: [("x", "y", "")])

    class Missing:
        def find_spec(self, name, path=None, target=None):
            if name == "jsonschema":
                raise FileNotFoundError("/tmp/_MEI1/rfc3987_syntax/syntax_rfc3987.lark")
            return None

    monkeypatch.delitem(sys.modules, "jsonschema", raising=False)
    monkeypatch.setattr(sys, "meta_path", [Missing(), *sys.meta_path])
    status = schema_checks.status()
    assert status["available"] is False
    assert "syntax_rfc3987.lark" in status["reason"]


def test_a_check_that_finds_nothing_is_not_taken_for_working(monkeypatch):
    _fake_libcuflynx(monkeypatch, lambda name, doc: [])
    assert schema_checks.status()["available"] is False


def test_a_libcuflynx_without_schema_checks_says_so(monkeypatch):
    monkeypatch.setitem(sys.modules, "libcuflynx.schemas.validation", None)
    monkeypatch.setitem(sys.modules, "libcuflynx.schemas", None)
    status = schema_checks.status()
    assert status["available"] is False
    assert "no schema checks" in status["reason"]
    assert status["physiome_schemas"] is None


def test_the_installed_libcuflynx_checks_schemas():
    pytest.importorskip("libcuflynx.schemas.validation")
    pytest.importorskip("jsonschema")
    status = schema_checks.status()
    assert (status["available"], status["reason"]) == (True, None)
    # a libcuflynx that pins physiome_schemas names a tag and commit
    assert status["physiome_schemas"] is None or (
        status["physiome_schemas"]["tag"] and status["physiome_schemas"]["commit"])


def test_config_reports_it(client):
    assert set(client.get("/api/config").json()["schema_checks"]) == {"available", "reason", "physiome_schemas"}


def test_the_spec_collects_the_data_jsonschema_reads_at_import():
    tree = ast.parse(_SPEC.read_text(encoding="utf-8"))
    loops = [n for n in ast.walk(tree) if isinstance(n, ast.For)
             and isinstance(n.iter, ast.Tuple)
             and "collect_data_files" in ast.unparse(n.body[0])]
    collected = {e.value for n in loops for e in n.iter.elts if isinstance(e, ast.Constant)}
    assert {"jsonschema", "jsonschema_specifications", "rfc3987_syntax"} <= collected
