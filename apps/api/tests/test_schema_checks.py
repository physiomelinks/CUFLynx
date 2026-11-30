"""schema_checks.status: whether libcuflynx checks input files against their schemas here."""
import ast
import pathlib
import sys
import types

import pytest

import schema_checks

_SPEC = pathlib.Path(__file__).resolve().parents[3] / "packaging" / "cuflynx.spec"


def _fake_libcuflynx(monkeypatch, problems):
    validation = types.SimpleNamespace(problems=problems)
    schemas = types.SimpleNamespace(OBS_DATA_SCHEMA="obs_data.schema.json")
    monkeypatch.setitem(sys.modules, "libcuflynx.schemas.validation", validation)
    monkeypatch.setitem(sys.modules, "libcuflynx.schemas", schemas)


def test_available_when_the_obs_data_schema_refuses_an_empty_file(monkeypatch):
    _fake_libcuflynx(monkeypatch, lambda name, doc: [("protocol_info", "required", "")])
    assert schema_checks.status() == {"available": True, "reason": None}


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
    status = schema_checks.status()
    assert status["available"] is False
    assert "no schema checks" in status["reason"]


def test_the_installed_libcuflynx_checks_schemas():
    pytest.importorskip("libcuflynx.schemas.validation")
    pytest.importorskip("jsonschema")
    assert schema_checks.status() == {"available": True, "reason": None}


def test_config_reports_it(client):
    assert set(client.get("/api/config").json()["schema_checks"]) == {"available", "reason"}


def test_the_spec_collects_the_data_jsonschema_reads_at_import():
    tree = ast.parse(_SPEC.read_text(encoding="utf-8"))
    loops = [n for n in ast.walk(tree) if isinstance(n, ast.For)
             and isinstance(n.iter, ast.Tuple)
             and "collect_data_files" in ast.unparse(n.body[0])]
    collected = {e.value for n in loops for e in n.iter.elts if isinstance(e, ast.Constant)}
    assert {"jsonschema", "jsonschema_specifications", "rfc3987_syntax"} <= collected
