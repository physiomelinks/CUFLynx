"""Where Send to PhLynx goes with the PhLynx URL setting blank (Q-0791): the public PhLynx
only in a released app, staging.phlynx.com in every test and dev build, so a test rig never
sends a study to the public site."""
import json
import os
import pathlib
import subprocess
import sys

import pytest
import yaml

import main
import runtime_paths

_REPO = pathlib.Path(__file__).resolve().parents[3]


@pytest.fixture
def frozen(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    return tmp_path


def test_a_source_run_defaults_to_staging(client):
    assert runtime_paths.is_release_build() is False
    assert client.get("/api/config").json()["phlynx_default_url"] == "https://staging.phlynx.com"


def test_a_frozen_test_build_defaults_to_staging(client, frozen):
    assert client.get("/api/config").json()["phlynx_default_url"] == "https://staging.phlynx.com"


def test_a_released_app_defaults_to_phlynx_com(client, frozen):
    (frozen / runtime_paths.RELEASE_MARKER).write_text("released")
    assert runtime_paths.is_release_build() is True
    assert client.get("/api/config").json()["phlynx_default_url"] == "https://www.phlynx.com"


@pytest.mark.parametrize("release", [False, True])
def test_a_saved_address_is_kept_beside_the_default(client, frozen, release):
    if release:
        (frozen / runtime_paths.RELEASE_MARKER).write_text("released")
    r = client.post("/api/config", json={"phlynx_url": "http://localhost:5174/"})
    assert r.status_code == 200, r.text
    config = client.get("/api/config").json()
    assert config["phlynx_url"] == "http://localhost:5174"
    assert config["phlynx_default_url"] == main.phlynx_default_url()
    client.post("/api/config", json={"phlynx_url": ""})


def _workflow() -> dict:
    return yaml.safe_load((_REPO / ".github/workflows/release.yml").read_text())


@pytest.mark.parametrize("ref,site,ok", [
    ("refs/tags/v0.9.0", "https://www.phlynx.com", True),
    ("refs/tags/v0.9.0", "https://staging.phlynx.com", False),
    ("refs/heads/main", "https://staging.phlynx.com", True),
    ("refs/heads/main", "https://www.phlynx.com", False),
    ("refs/tags/nightly", "https://staging.phlynx.com", True)])
def test_the_smoke_test_checks_where_the_built_app_sends_studies(tmp_path, ref, site, ok):
    """release.yml's own check of the running app's /api/config, run here on a made-up answer."""
    step = next(s for s in _workflow()["jobs"]["build"]["steps"]
                if s.get("name") == "Smoke-test the executable (real simulation)")
    check = step["run"].split("python - <<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
    (tmp_path / "config.json").write_text(json.dumps({
        "packaged": True, "phlynx_default_url": site, "schema_checks": {"available": True},
        "pinned_module_library": {"downloaded": True, "tag": "v1"}}))
    ran = subprocess.run([sys.executable, "-c", check], cwd=tmp_path, capture_output=True,
                         text=True, env={**os.environ, "GITHUB_REF": ref})
    assert (ran.returncode == 0) is ok, ran.stderr
    assert ok or "Send to PhLynx goes to" in ran.stderr


def test_only_a_released_build_is_published():
    """Another tag's build is not marked released, so it is not published either."""
    jobs = _workflow()["jobs"]
    assert jobs["release"]["if"] == "startsWith(github.ref, 'refs/tags/v')"
    notes = next(s for s in jobs["notes"]["steps"] if s.get("name") == "Write the release notes")
    assert '"${GITHUB_REF}" == refs/tags/v*' in notes["run"]


def test_only_a_tag_build_is_marked_released():
    """release.yml sets CUFLYNX_RELEASE_BUILD for a v* tag only, and the spec bundles the
    marker runtime_paths looks for only then."""
    step = next(s for s in _workflow()["jobs"]["build"]["steps"]
                if s.get("name") == "Build the app and its download")
    assert step["env"]["CUFLYNX_RELEASE_BUILD"] == \
        "${{ startsWith(github.ref, 'refs/tags/v') && '1' || '' }}"
    spec = (_REPO / "packaging/cuflynx.spec").read_text()
    assert 'os.environ.get("CUFLYNX_RELEASE_BUILD") == "1"' in spec
    assert f'"build" / "{runtime_paths.RELEASE_MARKER}"' in spec
