"""Where Send to PhLynx goes with the PhLynx URL setting blank (Q-0791): the public PhLynx
only in a released app, staging.phlynx.com in every test and dev build, so a test rig never
sends a study to the public site."""
import pathlib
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


def test_only_a_tag_build_is_marked_released():
    """release.yml sets CUFLYNX_RELEASE_BUILD for a v* tag only, and the spec bundles the
    marker runtime_paths looks for only then."""
    workflow = yaml.safe_load((_REPO / ".github/workflows/release.yml").read_text())
    step = next(s for s in workflow["jobs"]["build"]["steps"]
                if s.get("name") == "Build the app and its download")
    assert step["env"]["CUFLYNX_RELEASE_BUILD"] == \
        "${{ startsWith(github.ref, 'refs/tags/v') && '1' || '' }}"
    spec = (_REPO / "packaging/cuflynx.spec").read_text()
    assert 'os.environ.get("CUFLYNX_RELEASE_BUILD") == "1"' in spec
    assert f'"build" / "{runtime_paths.RELEASE_MARKER}"' in spec


def _allowed(client, origin: str) -> str | None:
    """The origin the server lets a page of ``origin`` read /api/health as, if any."""
    return client.get("/api/health", headers={"Origin": origin}).headers.get(
        "access-control-allow-origin")


def test_a_test_build_lets_staging_phlynx_reach_cuflynx(client):
    """A page on staging PhLynx reads /api/health of a dev or test build, as PhLynx does to find
    a running CUFLynx; www.phlynx.com still does too."""
    assert _allowed(client, "https://staging.phlynx.com") == "https://staging.phlynx.com"
    assert _allowed(client, "https://www.phlynx.com") == "https://www.phlynx.com"
    assert _allowed(client, "https://example.com") is None


def test_a_frozen_test_build_allows_staging_phlynx(frozen):
    assert "https://staging.phlynx.com" in main.allowed_origins()


def test_a_released_app_refuses_staging_phlynx(frozen):
    (frozen / runtime_paths.RELEASE_MARKER).write_text("released")
    origins = main.allowed_origins()
    assert "https://staging.phlynx.com" not in origins
    assert {"https://www.phlynx.com", "https://phlynx.com"} <= set(origins)


def test_only_a_v_tag_publishes_and_the_smoke_test_checks_the_default():
    """The publish job runs on the same refs as the release marker, and every platform's smoke
    test checks that the built app's PhLynx default (and staging's access) matches its ref."""
    workflow = yaml.safe_load((_REPO / ".github/workflows/release.yml").read_text())
    assert workflow["jobs"]["release"]["if"] == "startsWith(github.ref, 'refs/tags/v')"
    smoke = next(s for s in workflow["jobs"]["build"]["steps"]
                 if "phlynx_default_url" in s.get("run", ""))
    assert "if" not in smoke, "the smoke test runs on every platform"
    for expected in ("https://www.phlynx.com", "https://staging.phlynx.com", "refs/tags/v",
                     "access-control-allow-origin"):
        assert expected in smoke["run"]
