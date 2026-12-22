"""Tests for the calibration job manager + endpoints.

Unit tests inject a fake runner script (no Myokit). The integration test runs a
short real genetic-algorithm calibration on the 3compartment model.
"""

import json
import math
import os
import sys
import time

import pytest

import calibration as calibration_mod
from pathlib import Path

from conftest import (
    WRITE_CA_RESULTS_SRC,
    LV_MODEL_PATH,
    LV_OBS_DATA_PATH,
    LV_PARAMS_CSV_PATH,
    RESOURCES_DIR,
    params_for_id_json,
    set_ca_module,
    upload_model,
)

C3_MODEL_PATH = RESOURCES_DIR / "3compartment_flat.cellml"
C3_OBS_DATA_PATH = RESOURCES_DIR / "3compartment_obs_data.json"
C3_PARAMS_CSV_PATH = RESOURCES_DIR / "3compartment_params_for_id.csv"


FAKE_RUNNER = """
import json, sys
from pathlib import Path
""" + WRITE_CA_RESULTS_SRC + """
cfg = json.loads(Path(sys.argv[1]).read_text())
print("starting fake calibration", flush=True)
print("generation 0 cost: 1.0", flush=True)
write_ca_results(cfg["output_dir"], [["a/x"], ["a/y"]], [1.5, 2.0], 0.25)
print("best cost: 0.25", flush=True)
print("__CALIBRATION_DONE__", flush=True)
"""

SLOW_RUNNER = """
import sys, time
print("starting slow", flush=True)
time.sleep(30)
"""

# Writes history CSVs into a <case_type> subdir (like circulatory_autogen) before
# finishing, so the progress endpoint has something to parse.
HISTORY_RUNNER = """
import json, os, sys
from pathlib import Path
""" + WRITE_CA_RESULTS_SRC + """
cfg = json.loads(Path(sys.argv[1]).read_text())
sub = Path(cfg["output_dir"], "genetic_algorithm_model_obs")
sub.mkdir(parents=True, exist_ok=True)
(sub / "best_cost_history.csv").write_text(
    "1.0, 2.0, 3.0\\n0.5, 0.7, 0.9\\n")
(sub / "best_param_vals_history.csv").write_text(
    "a x,a y\\n0.10, 0.20\\n0.30, 0.40\\n")
write_ca_results(str(sub), [["a/x"]], [1.5], 0.5)
print("__CALIBRATION_DONE__", flush=True)
"""


def _install_runner(tmp_path, src) -> str:
    path = tmp_path / "fake_runner.py"
    path.write_text(src)
    calibration_mod.calibration.runner_path = str(path)
    return str(path)


def _setup_model_obs_params(client, model_path, obs_path, params_path) -> str:
    """Upload model + obs_data + params_for_id and return model_id."""
    model_id = upload_model(client, model_path)["model_id"]
    obs = json.loads(obs_path.read_text())
    r = client.post(
        "/api/obs_data/upload", json={"model_id": model_id, "obs_data": obs}
    )
    assert r.status_code == 200, r.text
    with open(params_path, "rb") as fh:
        r = client.post(
            f"/api/params_for_id/upload?model_id={model_id}",
            files={"file": (params_path.name, fh, "text/csv")},
        )
    assert r.status_code == 200, r.text
    return model_id


def _wait(client, job_id, timeout=15):
    offset = 0
    lines: list[str] = []
    deadline = time.time() + timeout
    while time.time() < deadline:
        s = client.get(f"/api/calibration/{job_id}/status?offset={offset}").json()
        lines += s["lines"]
        offset = s["next_offset"]
        if s["state"] != "running":
            return s, lines
        time.sleep(0.05)
    raise AssertionError(f"calibration did not finish; lines:\n" + "\n".join(lines))


# ---------------------------------------------------------------------------
# Unit tier (fake runner)
# ---------------------------------------------------------------------------
def test_calibration_defaults(client):
    body = client.get("/api/calibration/defaults").json()
    # param_id_method is CA's default (test_optimiser_budget covers both ways).
    assert body["param_id_method"] in {m["value"] for m in body["methods"]}
    # methods are introspected from CA's PARAM_ID_METHODS schema (fallback list
    # when CA lacks it): a list of {value, label, gradient_based, ...}.
    methods = body["methods"]
    assert any(m["value"] == "CMA-ES" for m in methods)
    assert all({"value", "label", "gradient_based"} <= set(m) for m in methods)
    # Cores are the global setting (/api/config), not a panel default.
    assert "num_cores" not in body
    # pre_time / sim_time come from obs_data protocol_info (#13)
    assert "pre_time" not in body and "sim_time" not in body


def _force_mpiexec(monkeypatch, present: bool):
    """Pin mpiexec discovery so build_command tests don't depend on the host
    actually having (or lacking) an MPI runtime."""
    path = "/usr/bin/mpiexec" if present else None
    monkeypatch.setattr(
        calibration_mod.shutil,
        "which",
        lambda name, *a, **k: path if name == "mpiexec" else None,
    )


# The fake environment has to look executable to shutil.which, and that is
# platform-specific. On Windows which() only ever considers candidates carrying a
# PATHEXT extension (it builds `[cmd + ext for ext in PATHEXT]`), so an
# extension-less "mpiexec" file is invisible there — and a real Windows venv puts
# its executables in Scripts/, not bin/. Building the fixture the POSIX way made
# this test fail on windows-latest for a reason that has nothing to do with the
# behaviour under test.
_EXE = ".exe" if sys.platform == "win32" else ""
_BINDIR = "Scripts" if sys.platform == "win32" else "bin"


def _fake_env(tmp_path, name, *, with_mpiexec, symlink_python=False):
    """A fake interpreter environment: <name>/<bindir>/python, optionally with its
    own mpiexec beside it (as `pip install mpi4py mpich` produces).

    ``symlink_python`` reproduces a real venv, where ``bin/python`` is a symlink
    to the interpreter the venv was created from rather than a regular file. That
    detail is load-bearing: resolving the symlink walks out of the environment.
    """
    bindir = tmp_path / name / _BINDIR
    bindir.mkdir(parents=True)
    python = bindir / f"python{_EXE}"
    if symlink_python:
        # the "base" interpreter the venv was created from, in a different dir
        base_bin = tmp_path / f"{name}_base" / _BINDIR
        base_bin.mkdir(parents=True)
        base = base_bin / f"python{_EXE}"
        base.write_text("#!/bin/sh\n")
        base.chmod(0o755)
        python.symlink_to(base)
    else:
        python.write_text("#!/bin/sh\n")
        python.chmod(0o755)
    if with_mpiexec:
        mpi = bindir / f"mpiexec{_EXE}"
        mpi.write_text("#!/bin/sh\n")
        mpi.chmod(0o755)
    return str(python)


def _own_mpiexec(tmp_path, name):
    """The launcher _fake_env put inside that environment."""
    return str(tmp_path / name / _BINDIR / f"mpiexec{_EXE}")


def test_resolve_mpiexec_prefers_the_interpreters_own_launcher(tmp_path):
    """The launcher must come from the selected interpreter's environment, not
    PATH. Mixing them is what aborts every rank with 'unsupported PMI version
    PMIx' (a system Open MPI mpiexec launching a venv's MPICH-linked mpi4py).

    No mocking: the venv's mpiexec is a real file, so this fails against the old
    `shutil.which("mpiexec")` behaviour, which would return the system one.
    """
    python = _fake_env(tmp_path, "venv", with_mpiexec=True)
    own = _own_mpiexec(tmp_path, "venv")
    found = calibration_mod.resolve_mpiexec(python)
    assert found is not None, "the interpreter's own launcher should have been found"
    # samefile, not string equality: resolve_mpiexec derives the directory via
    # Path.resolve(), which on Windows may normalise case or expand an 8.3 short
    # path, so the strings can differ while naming the same file.
    assert os.path.samefile(found, own)
    # And it is genuinely different from whatever PATH would have given us.
    on_path = calibration_mod.shutil.which("mpiexec")
    assert on_path is None or not os.path.samefile(found, on_path)


@pytest.mark.skipif(sys.platform == "win32", reason="venvs on Windows copy python.exe, not symlink it")
def test_resolve_mpiexec_finds_a_venvs_own_launcher_through_the_python_symlink(tmp_path):
    """Regression: a real venv's bin/python is a SYMLINK to the interpreter it was
    created from, so Path(exe).resolve() walks out of the venv:

        <venv>/bin/python -> <base>/bin/python

    Searching only the resolved directory found the *base* environment (in
    practice /usr/bin, i.e. the system Open MPI launcher) while the venv's own
    mpiexec sat unused beside the symlink -- the exact launcher/runtime mismatch
    this function exists to prevent. `pip install mpi4py mpich` into a venv is the
    documented fix path, so this made that path a no-op on Linux and macOS.

    The earlier tests missed it because the fixture wrote bin/python as a regular
    file, which makes .resolve() a no-op.
    """
    python = _fake_env(tmp_path, "venv", with_mpiexec=True, symlink_python=True)
    own = _own_mpiexec(tmp_path, "venv")
    found = calibration_mod.resolve_mpiexec(python)
    assert found is not None, "the venv's own launcher should have been found"
    assert os.path.samefile(found, own), (
        f"resolved to {found!r} instead of the venv's own {own!r} — "
        "the python symlink was followed out of the environment"
    )


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX symlink semantics")
def test_resolve_mpiexec_uses_the_symlink_target_dir_when_the_link_dir_has_none(tmp_path):
    """A symlink that lives outside the environment it points into (e.g.
    ~/bin/mypython -> <venv>/bin/python) must still find the target's launcher, so
    the resolved directory is searched second rather than dropped."""
    python = _fake_env(tmp_path, "venv2", with_mpiexec=True)
    link_dir = tmp_path / "elsewhere"
    link_dir.mkdir()
    link = link_dir / f"mypython{_EXE}"
    link.symlink_to(python)
    found = calibration_mod.resolve_mpiexec(str(link))
    assert found is not None
    assert os.path.samefile(found, _own_mpiexec(tmp_path, "venv2"))


def test_resolve_mpiexec_falls_back_to_path(tmp_path):
    """When the interpreter's env ships no launcher, fall back to PATH — this
    preserves the previous behaviour rather than regressing to no-MPI."""
    python = _fake_env(tmp_path, "bare", with_mpiexec=False)
    real = calibration_mod.shutil.which("mpiexec")
    assert calibration_mod.resolve_mpiexec(python) == real


def test_resolve_mpiexec_returns_none_when_nothing_found(tmp_path, monkeypatch):
    python = _fake_env(tmp_path, "none", with_mpiexec=False)
    monkeypatch.setattr(calibration_mod.shutil, "which", lambda name, *a, **k: None)
    assert calibration_mod.resolve_mpiexec(python) is None


def test_resolve_mpiexec_prefers_the_bundled_launcher_when_frozen(tmp_path, monkeypatch):
    """Packaged app, no external interpreter: prefer the MPICH Hydra launcher
    bundled beside the app over a PATH mpiexec, so the launcher matches the
    bundle's MPICH runtime (a PATH Open MPI launcher would abort every rank with
    'unsupported PMI version PMIx'). The bundled launcher lives at
    <_MEIPASS>/mpi/bin/mpiexec.hydra (see packaging/cuflynx.spec)."""
    meipass = tmp_path / "_MEIPASS"
    launcher = meipass / "mpi" / "bin" / f"mpiexec.hydra{_EXE}"
    launcher.parent.mkdir(parents=True)
    launcher.write_text("#!/bin/sh\n")
    launcher.chmod(0o755)
    monkeypatch.setattr(calibration_mod.shutil, "which", lambda name, *a, **k: "/usr/bin/mpiexec")

    import runtime_paths as rp
    monkeypatch.setattr(rp.sys, "frozen", True, raising=False)
    monkeypatch.setattr(rp.sys, "_MEIPASS", str(meipass), raising=False)

    # None => packaged default. Must pick the bundled launcher, not the PATH one.
    assert calibration_mod.resolve_mpiexec(None) == str(launcher)


def test_resolve_mpiexec_frozen_without_a_bundled_launcher_falls_back_to_path(tmp_path, monkeypatch):
    """A frozen platform build with no bundled launcher (macOS Intel / Windows have
    no MPICH wheel) must still fall back to PATH rather than break."""
    meipass = tmp_path / "_MEIPASS"
    meipass.mkdir()  # no mpi/bin/ inside
    monkeypatch.setattr(calibration_mod.shutil, "which", lambda name, *a, **k: "/usr/bin/mpiexec")
    import runtime_paths as rp
    monkeypatch.setattr(rp.sys, "frozen", True, raising=False)
    monkeypatch.setattr(rp.sys, "_MEIPASS", str(meipass), raising=False)
    assert calibration_mod.resolve_mpiexec(None) == "/usr/bin/mpiexec"


@pytest.mark.parametrize("python", [None, "", "   "])
def test_resolve_mpiexec_tolerates_a_missing_interpreter(python, monkeypatch):
    """Regression: default_python() returns None in the packaged app ("no external
    interpreter -- run in the bundle"), and that None flows straight into
    resolve_mpiexec. `os.sep in None` raised TypeError, so any num_cores>1
    sensitivity/calibration/UQ run failed with an HTTP 500 instead of falling back.

    With no interpreter there is no environment to resolve a launcher from, so the
    correct answer is PATH -- the pre-existing behaviour."""
    monkeypatch.setattr(
        calibration_mod.shutil, "which",
        lambda name, *a, **k: "/usr/bin/mpiexec" if name == "mpiexec" else None,
    )
    assert calibration_mod.resolve_mpiexec(python) == "/usr/bin/mpiexec"


@pytest.mark.parametrize(
    "module_name", ["calibration", "sensitivity", "uq"],
)
def test_build_command_with_no_interpreter_does_not_raise(module_name, monkeypatch):
    """All three managers share the launcher lookup, so all three regressed
    together. Drives build_command (not just the helper) with the packaged-app
    state -- no configured interpreter, num_cores>1 -- and asserts it returns a
    command rather than raising, which is what surfaced as the 500."""
    import importlib

    mod = importlib.import_module(module_name)
    monkeypatch.setattr(
        calibration_mod.shutil, "which",
        lambda name, *a, **k: "/usr/bin/mpiexec" if name == "mpiexec" else None,
    )
    manager = next(
        obj for obj in vars(mod).values()
        if hasattr(obj, "build_command") and hasattr(obj, "python")
    )
    monkeypatch.setattr(manager, "python", None)  # packaged app: no external default
    cmd = manager.build_command({"num_cores": 2}, "/tmp/cfg.json")
    assert isinstance(cmd, list) and cmd
    assert cmd[0] == "/usr/bin/mpiexec" and cmd[1:3] == ["-n", "2"]


def test_build_command_single_vs_mpiexec(monkeypatch):
    _force_mpiexec(monkeypatch, present=True)
    mgr = calibration_mod.CalibrationManager()
    single = mgr.build_command({"num_cores": 1}, "/tmp/c.json")
    assert "mpiexec" not in single[0]
    assert single[-2:] == [mgr.runner_path, "/tmp/c.json"]

    parallel = mgr.build_command({"num_cores": 4}, "/tmp/c.json")
    assert "mpiexec" in parallel[0]
    assert parallel[1] == "-n" and parallel[2] == "4"
    assert parallel[-2:] == [mgr.runner_path, "/tmp/c.json"]


def test_build_command_uses_selected_python(monkeypatch):
    _force_mpiexec(monkeypatch, present=True)
    mgr = calibration_mod.CalibrationManager()
    cmd = mgr.build_command({"num_cores": 1, "python": "/custom/py"}, "/tmp/c.json")
    assert cmd[0] == "/custom/py"
    mpi = mgr.build_command({"num_cores": 2, "python": "/custom/py"}, "/tmp/c.json")
    assert "mpiexec" in mpi[0]
    assert "/custom/py" in mpi


def test_build_command_falls_back_to_single_core_without_mpiexec(monkeypatch):
    """num_cores>1 with no mpiexec must yield a single-core command (no mpiexec),
    not a command that launches a non-existent 'mpiexec' (-> 500)."""
    _force_mpiexec(monkeypatch, present=False)
    mgr = calibration_mod.CalibrationManager()
    cmd = mgr.build_command({"num_cores": 4}, "/tmp/c.json")
    assert "mpiexec" not in " ".join(cmd)
    assert "-n" not in cmd
    assert cmd[-2:] == [mgr.runner_path, "/tmp/c.json"]


def test_calibration_pythons_lists_interpreters(client):
    body = client.get("/api/calibration/pythons").json()
    assert "default" in body
    assert isinstance(body["pythons"], list)
    for p in body["pythons"]:
        assert {"path", "version", "ready", "missing", "mpi", "mpiexec"} <= set(p)
        assert isinstance(p["mpi"], bool)
        assert p["mpiexec"] is None or isinstance(p["mpiexec"], str)


def _stub_probe_subprocess(monkeypatch, *, missing="", runtime_mpi="", launcher_mpi="", libcellml="0.7.2"):
    """Make _probe_python's subprocess calls answer without a real interpreter.

    Answers by what is being asked rather than by call order: the probe grew a
    pair of MPI questions, and a fixed sequence of canned replies simply ran out
    -- which surfaced as the probe returning None rather than as anything about
    MPI.
    """

    class _R:
        def __init__(self, stdout="", returncode=0):
            self.returncode = returncode
            self.stdout = stdout
            self.stderr = ""

    def fake_run(cmd, *a, **k):
        joined = " ".join(str(c) for c in cmd)
        if "version_info" in joined:
            return _R("3.11.4")
        if "find_spec" in joined:
            return _R(missing)
        if "versionString" in joined:
            return _R(libcellml)
        if "Get_library_version" in joined:
            return _R(runtime_mpi)
        if "--version" in joined:
            return _R(launcher_mpi)
        return _R("")

    monkeypatch.setattr(calibration_mod.subprocess, "run", fake_run)


def test_probe_python_flags_a_libcellml_older_than_ca_needs(tmp_path, monkeypatch):
    """A fenicsx env with libCellML 0.6.3 passed the import check and then failed deep
    in a BE_batched_c build (#603): the probe reports the version and the minimum."""
    _stub_probe_subprocess(monkeypatch, libcellml="0.6.3")
    monkeypatch.setattr(calibration_mod, "min_libcellml_version", lambda: "0.7.2")
    info = calibration_mod._probe_python(_fake_env(tmp_path, "venv", with_mpiexec=False))
    assert info["libcellml_version"] == "0.6.3"
    assert info["libcellml_min"] == "0.7.2"
    assert info["libcellml_too_old"] is True


def test_probe_python_accepts_a_new_enough_libcellml(tmp_path, monkeypatch):
    _stub_probe_subprocess(monkeypatch, libcellml="0.7.10")
    monkeypatch.setattr(calibration_mod, "min_libcellml_version", lambda: "0.7.2")
    info = calibration_mod._probe_python(_fake_env(tmp_path, "venv", with_mpiexec=False))
    assert info["libcellml_version"] == "0.7.10"
    assert info["libcellml_too_old"] is False


def test_the_libcellml_minimum_comes_from_ca(monkeypatch):
    import ca_imports
    monkeypatch.setattr(ca_imports, "ca_from", lambda module, name: "0.7.2")
    assert calibration_mod.min_libcellml_version() == "0.7.2"

    def missing(*_):
        raise ImportError("older CA")

    monkeypatch.setattr(ca_imports, "ca_from", missing)
    assert calibration_mod.min_libcellml_version() is None
    # An unknown version or minimum never flags.
    assert calibration_mod.libcellml_too_old("0.6.3", None) is False
    assert calibration_mod.libcellml_too_old(None, "0.7.2") is False


def test_probe_python_reports_the_interpreters_own_mpi_launcher(tmp_path, monkeypatch):
    """The picker has to say which interpreter enables multi-core, so the probe
    must report the launcher living in that interpreter's own environment."""
    _stub_probe_subprocess(monkeypatch)
    python = _fake_env(tmp_path, "venv", with_mpiexec=True)
    info = calibration_mod._probe_python(python)
    assert info["mpi"] is True
    assert os.path.samefile(info["mpiexec"], _own_mpiexec(tmp_path, "venv"))


def test_probe_python_claims_mpi_for_a_matching_path_launcher(tmp_path, monkeypatch):
    """A PATH launcher used to be dismissed as saying nothing about *this*
    interpreter. It says everything, when its MPI is the one this interpreter's
    mpi4py is bound to -- which is the ordinary Linux case: apt-installed Open
    MPI, pip-installed mpi4py, no launcher inside the venv at all. That
    combination runs multi-core and was being reported as having no MPI.
    """
    _stub_probe_subprocess(
        monkeypatch, runtime_mpi="Open MPI v4.1.2", launcher_mpi="mpiexec (OpenRTE) 4.1.2"
    )
    python = _fake_env(tmp_path, "plain", with_mpiexec=False)
    monkeypatch.setattr(
        calibration_mod.shutil,
        "which",
        # path=<bindir> is the interpreter-relative lookup: nothing there.
        lambda name, *a, path=None, **k: (
            "/usr/bin/mpiexec" if name == "mpiexec" and path is None else None
        ),
    )
    info = calibration_mod._probe_python(python)
    assert info["mpi"] is True
    assert info["mpiexec"] == "/usr/bin/mpiexec"


def test_probe_python_does_not_claim_mpi_for_a_launcher_from_a_different_mpi(
    tmp_path, monkeypatch
):
    """The hazard that made the old location rule look right: an Open MPI
    launcher starting ranks whose mpi4py bound MPICH aborts every one of them at
    MPI_Init. The launcher is still reported so the UI can name it."""
    _stub_probe_subprocess(
        monkeypatch, runtime_mpi="MPICH Version: 4.0.2", launcher_mpi="mpiexec (OpenRTE) 4.1.2"
    )
    python = _fake_env(tmp_path, "plain", with_mpiexec=False)
    monkeypatch.setattr(
        calibration_mod.shutil,
        "which",
        lambda name, *a, path=None, **k: (
            "/usr/bin/mpiexec" if name == "mpiexec" and path is None else None
        ),
    )
    info = calibration_mod._probe_python(python)
    assert info["mpi"] is False
    assert info["mpiexec"] == "/usr/bin/mpiexec"


def test_probe_python_reports_no_mpi_without_mpi4py(tmp_path, monkeypatch):
    """A launcher beside the interpreter is not multi-core if nothing can use
    it. This used to tick."""
    _stub_probe_subprocess(monkeypatch, missing="mpi4py")
    python = _fake_env(tmp_path, "venv", with_mpiexec=True)
    info = calibration_mod._probe_python(python)
    assert info["mpi"] is False


def test_probe_python_reports_no_mpi_when_no_launcher_exists(tmp_path, monkeypatch):
    _stub_probe_subprocess(monkeypatch)
    python = _fake_env(tmp_path, "plain", with_mpiexec=False)
    monkeypatch.setattr(calibration_mod.shutil, "which", lambda name, *a, **k: None)
    info = calibration_mod._probe_python(python)
    assert info["mpi"] is False
    assert info["mpiexec"] is None


def test_calibration_pythons_passes_mpi_fields_through(client, monkeypatch):
    """The endpoint must carry the probe's MPI fields to the client (the picker
    label/tooltip is built from them)."""
    import main as main_mod

    monkeypatch.setattr(
        main_mod,
        "list_python_interpreters",
        lambda refresh=False: [
            {
                "path": "/venv/bin/python",
                "version": "3.11.4",
                "ready": True,
                "missing": [],
                "mpi": True,
                "mpiexec": "/venv/bin/mpiexec",
            }
        ],
    )
    p = client.get("/api/calibration/pythons").json()["pythons"][0]
    assert p["mpi"] is True
    assert p["mpiexec"] == "/venv/bin/mpiexec"


def test_calibration_invalid_python_returns_422(client, tmp_path):
    _install_runner(tmp_path, FAKE_RUNNER)
    model_id = _setup_model_obs_params(
        client, LV_MODEL_PATH, LV_OBS_DATA_PATH, LV_PARAMS_CSV_PATH
    )
    resp = client.post(
        "/api/calibration/run",
        json={"model_id": model_id, "settings": {"python_path": "/no/such/python"}},
    )
    assert resp.status_code == 422


def test_calibration_streams_and_completes(client, tmp_path):
    _install_runner(tmp_path, FAKE_RUNNER)
    model_id = _setup_model_obs_params(
        client, LV_MODEL_PATH, LV_OBS_DATA_PATH, LV_PARAMS_CSV_PATH
    )
    resp = client.post("/api/calibration/run", json={"model_id": model_id, "settings": {"working_dir": str(tmp_path), "working_dir": str(tmp_path)}})
    assert resp.status_code == 200, resp.text
    job_id = resp.json()["job_id"]

    status, lines = _wait(client, job_id)
    assert status["state"] == "done", lines
    assert status["best_params"] == {"a/x": 1.5, "a/y": 2.0}
    assert status["cost"] == 0.25
    assert any("generation 0 cost" in ln for ln in lines)


# Echoes the config's global seed back through results.json so the test can assert
# it was threaded frontend -> /api/config -> run config -> runner.
SEED_ECHO_RUNNER = """
import json, sys
from pathlib import Path
""" + WRITE_CA_RESULTS_SRC + """
cfg = json.loads(Path(sys.argv[1]).read_text())
# The seed is echoed back as a parameter *value*, so the assertion can read it
# out of the results the manager reconstructs from CA's files.
seed = cfg.get("seed")
write_ca_results(
    cfg["output_dir"], [["seed_seen"]], [-1.0 if seed is None else float(seed)], 0.0
)
print("__CALIBRATION_DONE__", flush=True)
"""


def test_calibration_config_carries_global_seed(client, tmp_path):
    """The seed set in Settings (POST /api/config) is injected into the run config
    so the runner (and thence CA) can make the run reproducible."""
    _install_runner(tmp_path, SEED_ECHO_RUNNER)
    model_id = _setup_model_obs_params(
        client, LV_MODEL_PATH, LV_OBS_DATA_PATH, LV_PARAMS_CSV_PATH
    )
    client.post("/api/config", json={"seed": 314})
    resp = client.post("/api/calibration/run", json={"model_id": model_id, "settings": {"working_dir": str(tmp_path), "working_dir": str(tmp_path)}})
    assert resp.status_code == 200, resp.text
    status, _ = _wait(client, resp.json()["job_id"])
    assert status["state"] == "done"
    assert status["best_params"]["seed_seen"] == 314.0


def test_calibration_config_omits_seed_by_default(client, tmp_path):
    """With no seed set, the run config carries seed=None (non-deterministic)."""
    _install_runner(tmp_path, SEED_ECHO_RUNNER)
    model_id = _setup_model_obs_params(
        client, LV_MODEL_PATH, LV_OBS_DATA_PATH, LV_PARAMS_CSV_PATH
    )
    resp = client.post("/api/calibration/run", json={"model_id": model_id, "settings": {"working_dir": str(tmp_path), "working_dir": str(tmp_path)}})
    assert resp.status_code == 200, resp.text
    status, _ = _wait(client, resp.json()["job_id"])
    assert status["state"] == "done"
    # -1 is the fake runner's stand-in for "no seed": CA's best_param_vals.npy
    # is a float array and cannot carry a null.
    assert status["best_params"]["seed_seen"] == -1.0


def test_calibration_requires_obs_and_params_422(client, tmp_path):
    _install_runner(tmp_path, FAKE_RUNNER)
    model_id = upload_model(client, LV_MODEL_PATH)["model_id"]  # no obs/params
    resp = client.post("/api/calibration/run", json={"model_id": model_id, "settings": {}})
    assert resp.status_code == 422


def test_calibration_unknown_model_404(client):
    resp = client.post("/api/calibration/run", json={"model_id": "nope", "settings": {}})
    assert resp.status_code == 404


def test_calibration_busy_returns_409(client, tmp_path):
    _install_runner(tmp_path, SLOW_RUNNER)
    model_id = _setup_model_obs_params(
        client, LV_MODEL_PATH, LV_OBS_DATA_PATH, LV_PARAMS_CSV_PATH
    )
    r1 = client.post("/api/calibration/run", json={"model_id": model_id, "settings": {"working_dir": str(tmp_path), "working_dir": str(tmp_path)}})
    assert r1.status_code == 200
    r2 = client.post("/api/calibration/run", json={"model_id": model_id, "settings": {"working_dir": str(tmp_path), "working_dir": str(tmp_path)}})
    assert r2.status_code == 409
    # cancel the running job
    job_id = r1.json()["job_id"]
    assert client.post(f"/api/calibration/{job_id}/cancel").json()["cancelled"] is True


def test_calibration_status_unknown_job_404(client):
    assert client.get("/api/calibration/nope/status").status_code == 404


def test_calibration_progress_endpoint(client, tmp_path):
    _install_runner(tmp_path, HISTORY_RUNNER)
    model_id = _setup_model_obs_params(
        client, LV_MODEL_PATH, LV_OBS_DATA_PATH, LV_PARAMS_CSV_PATH
    )
    resp = client.post("/api/calibration/run", json={"model_id": model_id, "settings": {"working_dir": str(tmp_path), "working_dir": str(tmp_path)}})
    job_id = resp.json()["job_id"]
    _wait(client, job_id)

    prog = client.get(f"/api/calibration/{job_id}/progress").json()
    assert prog["param_names"] == ["a x", "a y"]
    assert [row[0] for row in prog["cost_history"]] == [1.0, 0.5]
    assert prog["param_history"] == [[0.10, 0.20], [0.30, 0.40]]


def test_run_clears_stale_progress_history_from_a_reused_outputs_dir(client, tmp_path):
    """End-to-end regression for the reported bug: a second calibration into a
    reused (user-configured) outputs dir must not show the first run's stale
    plots. start() clears the history before launching, so a poll right after
    the run starts reads no leftover data."""
    outdir = tmp_path / "outputs"
    stale = outdir / "genetic_algorithm_model_run1"
    stale.mkdir(parents=True)
    (stale / "best_cost_history.csv").write_text("9.9\n8.8\n7.7\n")

    _install_runner(tmp_path, SLOW_RUNNER)  # launches but writes no history
    model_id = _setup_model_obs_params(
        client, LV_MODEL_PATH, LV_OBS_DATA_PATH, LV_PARAMS_CSV_PATH
    )
    resp = client.post(
        "/api/calibration/run",
        json={"model_id": model_id, "settings": {"config_outputs_dir": str(outdir)}},
    )
    assert resp.status_code == 200
    try:
        # The stale history is gone the moment the run starts.
        assert calibration_mod.ca_run_history.progress_history(str(outdir))["cost_history"] == []
        assert client.get(f"/api/calibration/{resp.json()['job_id']}/progress").json()[
            "cost_history"
        ] == []
    finally:
        client.post(f"/api/calibration/{resp.json()['job_id']}/cancel")


def test_calibration_progress_unknown_job_404(client):
    assert client.get("/api/calibration/nope/progress").status_code == 404


def test_calibration_honors_config_outputs_dir(client, tmp_path):
    _install_runner(tmp_path, FAKE_RUNNER)
    out = tmp_path / "my_outputs"
    model_id = _setup_model_obs_params(
        client, LV_MODEL_PATH, LV_OBS_DATA_PATH, LV_PARAMS_CSV_PATH
    )
    resp = client.post(
        "/api/calibration/run",
        json={"model_id": model_id, "settings": {"config_outputs_dir": str(out)}},
    )
    assert resp.status_code == 200, resp.text
    status, _ = _wait(client, resp.json()["job_id"])
    assert status["state"] == "done"
    # CA's own outputs landed in the configured dir (proves it was used), and
    # no CUFLynx-shaped summary sits beside them (#210).
    assert (out / "best_param_vals.npy").exists()
    assert not (out / "results.json").exists()


def test_the_run_config_never_lands_in_the_outputs_dir(client, tmp_path):
    """``calib_config.json`` is argv[1] for the runner and nothing else.

    Nothing reads it back, so it is plumbing, not a study file — the outputs
    directory should hold what the run produced, not how it was launched. It
    goes to a temp dir that is removed once the process exits.
    """
    _install_runner(tmp_path, FAKE_RUNNER)
    out = tmp_path / "my_outputs"
    model_id = _setup_model_obs_params(
        client, LV_MODEL_PATH, LV_OBS_DATA_PATH, LV_PARAMS_CSV_PATH
    )
    resp = client.post(
        "/api/calibration/run",
        json={"model_id": model_id, "settings": {"config_outputs_dir": str(out)}},
    )
    assert resp.status_code == 200, resp.text
    status, _ = _wait(client, resp.json()["job_id"])
    assert status["state"] == "done"
    assert not (out / "calib_config.json").exists()
    # And it is cleaned up rather than left in the temp dir forever.
    job = calibration_mod.calibration._job
    assert job.config_path and not os.path.exists(job.config_path)


def test_the_run_config_is_readable_while_the_runner_starts(tmp_path):
    """It must outlive the spawn: every MPI rank reads it at startup.

    Guards the obvious wrong fix — a NamedTemporaryFile deleted on close, which
    works single-process and fails under ``mpiexec -n N`` for ranks that have
    not read it yet.
    """
    path = calibration_mod.write_run_config({"output_dir": str(tmp_path)}, "calib_config.json")
    try:
        assert os.path.isfile(path)
        assert json.loads(Path(path).read_text())["output_dir"] == str(tmp_path)
    finally:
        calibration_mod.clear_run_config(path)
    assert not os.path.exists(path)
    assert not os.path.isdir(os.path.dirname(path))


def test_calibration_config_outputs_dir_must_be_absolute(client, tmp_path):
    _install_runner(tmp_path, FAKE_RUNNER)
    model_id = _setup_model_obs_params(
        client, LV_MODEL_PATH, LV_OBS_DATA_PATH, LV_PARAMS_CSV_PATH
    )
    resp = client.post(
        "/api/calibration/run",
        json={"model_id": model_id, "settings": {"config_outputs_dir": "relative/dir"}},
    )
    assert resp.status_code == 422


# ---------------------------------------------------------------------------
# Integration tier (real Myokit — short GA on 3compartment)
# ---------------------------------------------------------------------------
@pytest.mark.integration
def test_calibration_3compartment_genetic_algorithm(client, requires_simulation, tmp_path):
    model_id = _setup_model_obs_params(
        client, C3_MODEL_PATH, C3_OBS_DATA_PATH, C3_PARAMS_CSV_PATH
    )
    # No pre_time / sim_time: timing comes from the obs_data protocol_info (#13).
    settings = {
        "param_id_method": "genetic_algorithm",
        "num_calls_to_function": 30,
        "DEBUG": True,  # small population for a fast interactive-scale run
        "dt": 0.01,
    }
    resp = client.post(
        "/api/calibration/run", json={"model_id": model_id, "settings": {**settings, "working_dir": str(tmp_path)}}
    )
    assert resp.status_code == 200, resp.text
    job_id = resp.json()["job_id"]

    status, lines = _wait(client, job_id, timeout=600)
    assert status["state"] == "done", "\n".join(lines)

    best = status["best_params"]
    assert set(best) == {
        "global/q_lv_init",
        "aortic_root/C",
        "global/E_lv_A",
        "global/E_lv_B",
    }
    assert all(math.isfinite(v) for v in best.values())
    assert status["cost"] is not None and math.isfinite(status["cost"])


@pytest.mark.integration
def test_calibration_saves_calibrated_model_that_reloads_with_best_fit(
    client, requires_simulation
, tmp_path):
    """#114 end-to-end: after a real calibration, the saved calibrated CellML has the
    best-fit values baked in, and re-uploading it (a "new window") reloads slider
    initial values equal to the best fit — the exact scenario that was broken."""
    from cellml_meta import parse_cellml
    from params_for_id import parse_params_for_id

    model_id = _setup_model_obs_params(
        client, C3_MODEL_PATH, C3_OBS_DATA_PATH, C3_PARAMS_CSV_PATH
    )
    settings = {
        "param_id_method": "genetic_algorithm",
        "num_calls_to_function": 30,
        "DEBUG": True,
        "dt": 0.01,
    }
    resp = client.post(
        "/api/calibration/run", json={"model_id": model_id, "settings": {**settings, "working_dir": str(tmp_path)}}
    )
    assert resp.status_code == 200, resp.text
    status, lines = _wait(client, resp.json()["job_id"], timeout=600)
    assert status["state"] == "done", "\n".join(lines)
    best = status["best_params"]

    # 1. The calibrated CellML was saved on finish.
    cal_path = status["calibrated_model_path"]
    assert cal_path and Path(cal_path).is_file(), "calibrated model was not saved:\n" + "\n".join(lines[-40:])

    # 2. Its parameter values equal the best fit (values baked into the model).
    meta = parse_cellml(Path(cal_path).read_bytes())
    csv = C3_PARAMS_CSV_PATH.read_bytes()
    in_saved = {e.qname: e.initial_value for e in parse_params_for_id(csv, meta.initial_values)}
    for name, val in best.items():
        assert in_saved[name] == pytest.approx(val, rel=1e-6), name

    # 3. "Load in a new window": upload the calibrated model + params fresh, and the
    #    slider initial values come back as the best fit (was the range midpoint).
    with open(cal_path, "rb") as fh:
        r = client.post(
            "/api/models/upload",
            files={"file": ("model_calibrated.cellml", fh, "application/xml")},
        )
    assert r.status_code == 200, r.text
    new_id = r.json()["model_id"]
    with open(C3_PARAMS_CSV_PATH, "rb") as fh:
        r = client.post(
            f"/api/params_for_id/upload?model_id={new_id}",
            files={"file": (C3_PARAMS_CSV_PATH.name, fh, "text/csv")},
        )
    assert r.status_code == 200, r.text
    reloaded = {p["qname"]: p["initial_value"] for p in r.json()["params"]}
    for name, val in best.items():
        assert reloaded[name] is not None
        assert reloaded[name] == pytest.approx(val, rel=1e-6), name


# --- issues #65 / #83: gradient descent can start from a chosen point ---
def test_apply_start_point_overrides_param_init():
    """_apply_start_point replaces CA's param_init (the sp_minimize x0, seeded from
    the model defaults) with the supplied {qname: value} map, in param_id_info order,
    in the [value] shape CA reads x0 from. Params absent from the map keep their
    model-default init."""
    import calibration_runner

    class _Pid:
        param_id_info = {"param_names": [["a/x"], ["b/y"], ["c/z"]]}
        param_init = [[1.0], [2.0], [3.0]]  # model defaults

    class _CVS:
        param_id = _Pid()

    cvs = _CVS()
    calibration_runner._apply_start_point(cvs, {"a/x": 5.0, "c/z": 9.0}, "previous best fit")
    # a/x and c/z start from the supplied map; b/y (not supplied) keeps its default.
    assert cvs.param_id.param_init == [[5.0], [2.0], [9.0]]


def test_apply_start_point_is_best_effort():
    """A malformed param_id must not raise (a start-point tweak can't abort a run)."""
    import calibration_runner

    class _Broken:
        param_id = object()  # no param_id_info -> AttributeError inside

    # Should swallow the error, not propagate.
    calibration_runner._apply_start_point(_Broken(), {"a/x": 1.0}, "current parameter values")


def test_best_fit_start_without_a_prior_fit_returns_422(client):
    """start_from='best_fit' with no completed calibration for the model is a clear
    422 (there is nothing to continue from) rather than a silent model-default run."""
    model_id = _setup_model_obs_params(
        client, LV_MODEL_PATH, LV_OBS_DATA_PATH, LV_PARAMS_CSV_PATH
    )
    resp = client.post(
        "/api/calibration/run",
        json={"model_id": model_id, "settings": {"start_from": "best_fit"}},
    )
    assert resp.status_code == 422
    assert "best fit" in resp.json()["detail"].lower()


def test_best_fit_start_supplies_last_completed_best_params(client, monkeypatch, tmp_path):
    """start_from='best_fit' feeds the runner config the last completed calibration's
    best fit (from calibration.last_completed_best_params), so a stopped run can be
    continued (#83)."""
    model_id = _setup_model_obs_params(
        client, LV_MODEL_PATH, LV_OBS_DATA_PATH, LV_PARAMS_CSV_PATH
    )
    best = {"Lotka_Volterra_module/alpha": 1.25, "Lotka_Volterra_module/beta": 0.5}
    monkeypatch.setattr(
        calibration_mod.calibration, "last_completed_best_params", lambda mid: best
    )
    captured: dict = {}

    def _fake_start(config):
        captured["config"] = config
        return "job-xyz"

    monkeypatch.setattr(calibration_mod.calibration, "start", _fake_start)

    resp = client.post(
        "/api/calibration/run",
        json={"model_id": model_id, "settings": {"working_dir": str(tmp_path), "start_from": "best_fit"}},
    )
    assert resp.status_code == 200, resp.text
    assert captured["config"]["best_fit_params"] == best


@pytest.mark.parametrize("override, used", [(None, 3), (2, 2)], ids=["global", "override"])
def test_calibration_cores_are_the_global_unless_the_panel_overrides(
        client, monkeypatch, tmp_path, override, used):
    """A run with no Cores override (num_cores null) uses the top bar's Cores."""
    model_id = _setup_model_obs_params(
        client, LV_MODEL_PATH, LV_OBS_DATA_PATH, LV_PARAMS_CSV_PATH
    )
    client.post("/api/config", json={"num_cores": 3})
    captured: dict = {}
    monkeypatch.setattr(calibration_mod.calibration, "start",
                        lambda config: captured.setdefault("config", config) and "job-xyz")
    resp = client.post(
        "/api/calibration/run",
        json={"model_id": model_id,
              "settings": {"working_dir": str(tmp_path), "num_cores": override}},
    )
    assert resp.status_code == 200, resp.text
    assert captured["config"]["num_cores"] == used


@pytest.mark.integration
def test_sp_minimize_starts_from_current_param_values(tmp_path, requires_simulation, capsys):
    """End-to-end (#65): with start_from_current, an sp_minimize run overrides the
    x0 (param_init) with the supplied current slider values before descending — the
    runner logs that it started from the current values for all params."""
    import calibration_runner
    import model_codegen

    # In-bounds values distinct from the model defaults (see the params_for_id CSV).
    current = {
        "global/q_lv_init": 800e-6,
        "aortic_root/C": 2e-8,
        "global/E_lv_A": 3e8,
        "global/E_lv_B": 2e7,
    }
    config = {
        "model_path": model_codegen.resolve_model_path(str(C3_MODEL_PATH), "cellml"),
        "model_type": "cellml",
        "solver": "CVODE_myokit",
        "solver_info": {"solver": "CVODE_myokit", "method": "CVODE"},
        "obs_path": str(C3_OBS_DATA_PATH),
        "params_path": str(params_for_id_json(C3_PARAMS_CSV_PATH, tmp_path)),
        "output_dir": str(tmp_path / "out"),
        "file_prefix": "3compartment",
        "current_params": current,
        "settings": {
            "param_id_method": "sp_minimize",
            # cellml gradient descent needs an analytic gradient (Myokit FSA);
            # the start-point override itself is independent of the gradient source.
            "gradient_method": "FSA",
            "start_from": "current",
            # Stop almost immediately so the test stays fast; the override happens
            # before the first evaluation regardless of the budget.
            "cost_convergence": 1e12,
            "num_calls_to_function": 5,
            "dt": 0.01,
        },
    }
    result = calibration_runner.run(config)
    out = capsys.readouterr().out
    assert "Starting gradient descent from current parameter values" in out
    assert "4/4 params overridden" in out
    assert isinstance(result.get("params"), dict)


# --- #83: a calibration stopped early can still be continued from ---
def test_read_interrupted_best_params_maps_npy_to_qnames(tmp_path):
    """CA saves the actual best-so-far to best_param_vals.npy incrementally, so a
    cancelled run's best is recoverable and mapped to {qname: value} via the CSV."""
    import numpy as np

    sub = tmp_path / "genetic_algorithm_model_obs"
    sub.mkdir()
    np.save(sub / "best_param_vals.npy", np.array([1.5, 2.5e-8, 3e8]))
    csv = tmp_path / "params.csv"
    csv.write_text(
        "vessel_name, param_name, param_type, min, max, name_for_plotting\n"
        "global, q_lv_init, const, 200e-6, 1500e-6, q\n"
        "aortic_root, C, const, 1e-9, 5e-8, C\n"
        "global, E_lv_A, const, 1e8, 5e8, E\n"
    )
    out = calibration_mod._read_interrupted_best_params(str(tmp_path), str(csv))
    assert out == {"global/q_lv_init": 1.5, "aortic_root/C": 2.5e-8, "global/E_lv_A": 3e8}


def test_read_interrupted_best_params_none_on_mismatch_or_absent(tmp_path):
    import numpy as np

    # No params_path / no npy -> None (never a misaligned guess).
    assert calibration_mod._read_interrupted_best_params(str(tmp_path), None) is None
    csv = tmp_path / "p.csv"
    csv.write_text("vessel_name, param_name, param_type, min, max, name_for_plotting\n"
                   "g, a, const, 0, 1, a\n")
    assert calibration_mod._read_interrupted_best_params(str(tmp_path), str(csv)) is None
    # Count mismatch (e.g. tied params) -> None, not a misaligned dict.
    sub = tmp_path / "sp_minimize_model_obs"
    sub.mkdir()
    np.save(sub / "best_param_vals.npy", np.array([1.0, 2.0]))  # 2 values, 1 row
    assert calibration_mod._read_interrupted_best_params(str(tmp_path), str(csv)) is None


def test_cancelled_run_best_is_captured_and_reusable(tmp_path):
    """End-to-end (#83): finalising a cancelled job recovers its best-so-far, and
    last_completed_best_params then returns it so a new run can continue from it."""
    import numpy as np

    out = tmp_path / "out"
    sub = out / "genetic_algorithm_m_obs"
    sub.mkdir(parents=True)
    np.save(sub / "best_param_vals.npy", np.array([1.5, 2.0]))
    csv = tmp_path / "p.csv"
    csv.write_text("vessel_name, param_name, param_type, min, max, name_for_plotting\n"
                   "global, a, const, 0, 10, a\n"
                   "aortic, b, const, 0, 10, b\n")

    mgr = calibration_mod.CalibrationManager()
    job = calibration_mod.CalibrationJob("j1", str(out), model_id="m", params_path=str(csv))
    job.state = "cancelled"  # user stopped it partway
    mgr._job = job
    mgr._finalize(job, code=-15)  # subprocess terminated

    assert job.state == "cancelled"  # still cancelled...
    assert job.best_params == {"global/a": 1.5, "aortic/b": 2.0}  # ...but best recovered
    assert mgr.last_completed_best_params("m") == {"global/a": 1.5, "aortic/b": 2.0}
    assert mgr.last_completed_best_params("other-model") is None


def test_a_stopped_workflow_steps_best_keeps_the_users_own_modifier(tmp_path):
    """The step's results are in its own dir, the user's modifier functions in the working dir."""
    pytest.importorskip("libcuflynx")
    import numpy as np
    import user_funcs

    user_funcs.save_user_func("modifier", None, user_funcs._MODIFIER_TEMPLATES["basic"],
                              base_dir=str(tmp_path))
    step = tmp_path / "workflow" / "study" / "output" / "calibration-1" / "param_id"
    run = step / "genetic_algorithm_m_obs"
    run.mkdir(parents=True)
    np.save(run / "best_param_vals.npy", np.array([0.5]))
    (run / "param_modifiers.json").write_text(json.dumps([
        {"name": "o", "index": 0, "modifier": "my_modifier", "targets": ["a/C"],
         "baselines": [4.0]}]))
    params = tmp_path / "params.json"
    params.write_text(json.dumps({"params": [
        {"name": "o", "modifies": ["a/C"], "modifier": "my_modifier", "min": -1.0, "max": 1.0}]}))

    job = calibration_mod.CalibrationJob("j1", str(step), model_id="m", params_path=str(params))
    job.config = {"output_dir": str(tmp_path)}
    job.state = "cancelled"
    calibration_mod.CalibrationManager()._finalize(job, code=-15)

    assert job.best_params == {"a/C": 0.5}
    assert [(m["targets"], m["theta"]) for m in job.modifiers] == [(["a/C"], 0.5)]


# ---------------------------------------------------------------------------
# Download of the saved calibrated model (issue #114)
# ---------------------------------------------------------------------------
def test_download_calibrated_model_404_for_unknown_job(client):
    assert client.get("/api/calibration/nope/calibrated_model").status_code == 404


def test_download_calibrated_model_404_when_none_saved(client, monkeypatch):
    monkeypatch.setattr(
        calibration_mod.calibration, "status",
        lambda job_id, offset=0: {"state": "done", "calibrated_model_path": None},
    )
    assert client.get("/api/calibration/j1/calibrated_model").status_code == 404


def test_download_calibrated_model_returns_the_saved_file(client, monkeypatch, tmp_path):
    model = tmp_path / "m_calibrated.cellml"
    model.write_text('<?xml version="1.0"?><model xmlns="http://www.cellml.org/cellml/1.1#"/>')
    monkeypatch.setattr(
        calibration_mod.calibration, "status",
        lambda job_id, offset=0: {"state": "done", "calibrated_model_path": str(model)},
    )
    resp = client.get("/api/calibration/j1/calibrated_model")
    assert resp.status_code == 200, resp.text
    assert resp.content == model.read_bytes()
    assert "m_calibrated.cellml" in resp.headers.get("content-disposition", "")


# A venv's bin/python is a symlink to the interpreter it was built from, so
# de-duplicating by resolved binary collapsed every venv onto its base and hid it
# from the picker entirely -- no version, no readiness, no MPI status.
def test_two_environments_sharing_a_binary_are_listed_separately(monkeypatch):
    import calibration as calib_mod

    probed = {
        "/venv/bin/python": {"path": "/venv/bin/python", "version": "3.10.6", "prefix": "/venv",
                             "ready": True, "missing": [], "mpi": True, "mpiexec": "/venv/bin/mpiexec"},
        "/usr/bin/python3": {"path": "/usr/bin/python3", "version": "3.10.6", "prefix": "/usr",
                             "ready": True, "missing": [], "mpi": False, "mpiexec": None},
    }
    monkeypatch.setattr(calib_mod, "_probe_python", lambda p: probed.get(p))
    monkeypatch.setattr(calib_mod, "_candidate_python_paths", lambda: ["/usr/bin/python3"])
    monkeypatch.setattr(calib_mod.calibration, "python", "/venv/bin/python")
    calib_mod.reset_python_cache()

    paths = [p["path"] for p in calib_mod.list_python_interpreters(refresh=True)]
    assert paths == ["/venv/bin/python", "/usr/bin/python3"]


def test_the_configured_interpreter_is_probed_even_if_undiscovered(monkeypatch):
    """A browsed venv appeared as a bare "Custom" entry because nothing had
    looked at it."""
    import calibration as calib_mod

    info = {"path": "/elsewhere/python", "version": "3.12.1", "prefix": "/elsewhere",
            "ready": True, "missing": [], "mpi": True, "mpiexec": "/elsewhere/bin/mpiexec"}
    monkeypatch.setattr(calib_mod, "_probe_python", lambda p: info if p == "/elsewhere/python" else None)
    monkeypatch.setattr(calib_mod, "_candidate_python_paths", lambda: [])
    monkeypatch.setattr(calib_mod.calibration, "python", "/elsewhere/python")
    calib_mod.reset_python_cache()

    listed = calib_mod.list_python_interpreters(refresh=True)
    assert [p["path"] for p in listed] == ["/elsewhere/python"]
    assert listed[0]["mpi"] is True


def test_one_environment_is_not_listed_twice(monkeypatch):
    """The configured interpreter is prepended, so it must not also appear from
    discovery."""
    import calibration as calib_mod

    info = {"path": "/usr/bin/python3", "version": "3.10.6", "prefix": "/usr",
            "ready": True, "missing": [], "mpi": False, "mpiexec": None}
    monkeypatch.setattr(calib_mod, "_probe_python", lambda p: dict(info, path=p))
    monkeypatch.setattr(calib_mod, "_candidate_python_paths", lambda: ["/usr/bin/python3"])
    monkeypatch.setattr(calib_mod.calibration, "python", "/usr/bin/python3")
    calib_mod.reset_python_cache()
    assert len(calib_mod.list_python_interpreters(refresh=True)) == 1

# ---------------------------------------------------------------------------
# The MPI tick: does picking this interpreter actually enable multi-core?
# ---------------------------------------------------------------------------
def _mpi_families(monkeypatch, runtime: str, launcher: str) -> None:
    """Pretend the interpreter's mpi4py and the launcher report these MPIs."""
    monkeypatch.setattr(calibration_mod, "_runtime_family", lambda _p: runtime)
    monkeypatch.setattr(calibration_mod, "_launcher_family", lambda _l: launcher)


def test_a_venv_using_the_system_mpi_is_reported_as_having_mpi(tmp_path, monkeypatch):
    """The bug. The commonest Linux arrangement there is -- a venv whose mpi4py
    was built against the system MPI, with no launcher of its own -- runs
    multi-core perfectly and was reported as having none, because the old test
    asked where the launcher lived rather than which MPI it was.
    """
    python = _fake_env(tmp_path, "venv", with_mpiexec=False)
    system = tmp_path / "sysbin"
    system.mkdir()
    launcher = system / "mpiexec"
    launcher.write_text("#!/bin/sh\n")
    launcher.chmod(0o755)
    monkeypatch.setattr(calibration_mod.shutil, "which", lambda n, path=None: str(launcher))
    _mpi_families(monkeypatch, runtime="openmpi", launcher="openmpi")

    has_mpi, found = calibration_mod._interpreter_mpi(python)
    assert has_mpi is True
    assert os.path.samefile(found, launcher)


def test_a_mismatched_launcher_and_runtime_is_not_reported_as_mpi(tmp_path, monkeypatch):
    """The hazard the old location test was protecting against, and which the
    new one detects directly: a system Open MPI launcher starting ranks whose
    mpi4py bound MPICH aborts every one of them at MPI_Init."""
    python = _fake_env(tmp_path, "venv", with_mpiexec=False)
    launcher = tmp_path / "mpiexec"
    launcher.write_text("#!/bin/sh\n")
    launcher.chmod(0o755)
    monkeypatch.setattr(calibration_mod.shutil, "which", lambda n, path=None: str(launcher))
    _mpi_families(monkeypatch, runtime="mpich", launcher="openmpi")

    has_mpi, _found = calibration_mod._interpreter_mpi(python)
    assert has_mpi is False


def test_an_interpreter_without_mpi4py_has_no_mpi(tmp_path, monkeypatch):
    """Whatever launchers are lying around. Previously a bare environment that
    happened to ship an mpiexec would tick while being unable to run a single
    rank."""
    python = _fake_env(tmp_path, "venv", with_mpiexec=True)
    has_mpi, _found = calibration_mod._interpreter_mpi(python, has_mpi4py=False)
    assert has_mpi is False


def test_an_unreadable_pair_falls_back_to_the_location_test(tmp_path, monkeypatch):
    """When neither side will say which MPI it is, the old proxy is still a
    reasonable guess -- and it was the whole answer before."""
    python = _fake_env(tmp_path, "venv", with_mpiexec=True)
    _mpi_families(monkeypatch, runtime="", launcher="")
    has_mpi, _found = calibration_mod._interpreter_mpi(python)
    assert has_mpi is True, "a launcher in the interpreter's own bindir should still count"


def test_no_launcher_at_all_is_not_mpi(tmp_path, monkeypatch):
    python = _fake_env(tmp_path, "venv", with_mpiexec=False)
    monkeypatch.setattr(calibration_mod.shutil, "which", lambda n, path=None: None)
    assert calibration_mod._interpreter_mpi(python) == (False, None)


# ---------------------------------------------------------------------------
# The launcher a run uses is of the MPI the interpreter's mpi4py is bound to
# ---------------------------------------------------------------------------
_MPICH_BIN = "/conda/envs/fenicsx/bin"
_OPENMPI_BIN = "/opt/homebrew/bin"


def _path_launchers(monkeypatch, families: dict[str, str]):
    """PATH holds ``families``' dirs in order, each with an ``mpiexec`` of that
    family; the interpreter's own env has none and mpi4py records no mpicc."""
    monkeypatch.setenv("PATH", os.pathsep.join(families))
    launchers = {os.path.join(d, "mpiexec"): fam for d, fam in families.items()}
    first = next(iter(launchers))

    def which(name, *a, path=None, **k):
        if name != "mpiexec":
            return None
        if path is None:
            return first
        hit = os.path.join(path, "mpiexec")
        return hit if hit in launchers else None

    monkeypatch.setattr(calibration_mod.shutil, "which", which)
    monkeypatch.setattr(calibration_mod, "_launcher_family", lambda l: launchers.get(l, ""))
    monkeypatch.setattr(calibration_mod, "_mpi4py_compiler_dir", lambda _p: "")


def test_the_launcher_skips_a_path_mpich_for_an_open_mpi_mpi4py(tmp_path, monkeypatch):
    """The bug: a conda env's MPICH first on PATH, Homebrew's Open MPI after it, an
    Open MPI mpi4py. MPICH's mpiexec started six singletons, each running the whole
    calibration step and racing the others on its output dir."""
    python = _fake_env(tmp_path, "venv", with_mpiexec=False)
    _path_launchers(monkeypatch, {_MPICH_BIN: "mpich", _OPENMPI_BIN: "openmpi"})
    monkeypatch.setattr(calibration_mod, "_runtime_family", lambda _p: "openmpi")

    assert calibration_mod.resolve_mpiexec(python) == os.path.join(_OPENMPI_BIN, "mpiexec")
    cmd = calibration_mod.calibration.build_command({"num_cores": 6, "python": python},
                                                    "/tmp/cfg.json")
    assert cmd[:3] == [os.path.join(_OPENMPI_BIN, "mpiexec"), "-n", "6"]


def test_the_launcher_beside_mpi4pys_compiler_comes_before_path(tmp_path, monkeypatch):
    python = _fake_env(tmp_path, "venv", with_mpiexec=False)
    _path_launchers(monkeypatch, {_MPICH_BIN: "mpich", _OPENMPI_BIN: "openmpi"})
    monkeypatch.setattr(calibration_mod, "_runtime_family", lambda _p: "openmpi")
    monkeypatch.setattr(calibration_mod, "_mpi4py_compiler_dir", lambda _p: _OPENMPI_BIN)
    calls = []
    family = calibration_mod._launcher_family
    monkeypatch.setattr(calibration_mod, "_launcher_family",
                        lambda l: calls.append(l) or family(l))

    assert calibration_mod.resolve_mpiexec(python) == os.path.join(_OPENMPI_BIN, "mpiexec")
    assert calls == [os.path.join(_OPENMPI_BIN, "mpiexec")], "PATH's MPICH was not asked"


def test_no_launcher_of_the_runtimes_mpi_runs_on_one_core_and_says_why(
    tmp_path, monkeypatch, capsys
):
    """Launching the mismatched one is never the answer: one core, with a warning
    that names the mismatch."""
    python = _fake_env(tmp_path, "venv", with_mpiexec=False)
    _path_launchers(monkeypatch, {_MPICH_BIN: "mpich"})
    monkeypatch.setattr(calibration_mod, "_runtime_family", lambda _p: "openmpi")

    assert calibration_mod.resolve_mpiexec(python) is None
    import importlib

    for module_name, attr in (("calibration", "calibration"), ("sensitivity", "sensitivity"),
                              ("uq", "uq"), ("emulator", "emulator"),
                              ("workflow_manager", "workflow")):
        manager = getattr(importlib.import_module(module_name), attr)
        cmd = manager.build_command({"num_cores": 6, "python": python}, "/tmp/cfg.json")
        assert cmd[0] == python, f"{module_name} launched {cmd[0]}"
        err = capsys.readouterr().err
        assert "uses openmpi and no openmpi launcher" in err
        assert os.path.join(_MPICH_BIN, "mpiexec") + " (mpich)" in err
    # the picker names what it found, without a tick
    assert calibration_mod._interpreter_mpi(python) == (False, os.path.join(_MPICH_BIN, "mpiexec"))


def test_the_packaged_app_still_takes_the_bundled_launcher(tmp_path, monkeypatch):
    """No external interpreter: the bundle's MPICH launcher, unprobed."""
    meipass = tmp_path / "_MEIPASS"
    launcher = meipass / "mpi" / "bin" / f"mpiexec.hydra{_EXE}"
    launcher.parent.mkdir(parents=True)
    launcher.write_text("#!/bin/sh\n")
    launcher.chmod(0o755)
    _path_launchers(monkeypatch, {_OPENMPI_BIN: "openmpi"})

    def unasked(_p):
        raise AssertionError("the packaged app's launcher is not probed")

    monkeypatch.setattr(calibration_mod, "_runtime_family", unasked)
    import runtime_paths as rp
    monkeypatch.setattr(rp.sys, "frozen", True, raising=False)
    monkeypatch.setattr(rp.sys, "_MEIPASS", str(meipass), raising=False)
    assert calibration_mod.resolve_mpiexec(None) == str(launcher)


def test_the_family_probes_run_once(tmp_path, monkeypatch):
    python = _fake_env(tmp_path, "venv", with_mpiexec=False)
    _path_launchers(monkeypatch, {_MPICH_BIN: "mpich", _OPENMPI_BIN: "openmpi"})
    calls = []
    monkeypatch.setattr(calibration_mod, "_runtime_family",
                        lambda p: calls.append(p) or "openmpi")
    for _ in range(3):
        calibration_mod.resolve_mpiexec(python)
    assert calls == [python]


@pytest.mark.parametrize(
    "banner,family",
    [
        ("Open MPI v4.1.2, package: Debian OpenMPI", "openmpi"),
        ("mpiexec (OpenRTE) 4.1.2", "openmpi"),
        ("HYDRA build details:\n    Version: 4.1", "mpich"),
        ("MPICH Version: 4.0.2", "mpich"),
        ("Intel(R) MPI Library for Linux OS, Version 2021.9", "intelmpi"),
        ("Microsoft MPI Startup Program [Version 10.1.12498.18]", "msmpi"),
        ("some launcher nobody has heard of", ""),
        ("", ""),
    ],
)
def test_version_banners_are_read_as_the_mpi_they_name(banner, family):
    """These are the strings real launchers and runtimes print. `mpiexec
    (OpenRTE)` is the one that matters most here: it is what Open MPI's launcher
    calls itself, and it shares no word with what its own runtime reports."""
    assert calibration_mod._mpi_family(banner) == family


@pytest.mark.integration
def test_the_output_plots_cost_matches_the_calibrations_own(client, requires_simulation, tmp_path):
    """Issue #181, end to end on the model it was reported against.

    After a calibration, "Reset to best fit" puts CA's own best parameters on
    the sliders and reruns. The cost shown beside the output plots is computed
    by us (obs_cost) and the one in the calibration panel comes from CA, so the
    same parameters against the same data must produce the same number. They
    did not: we summed the per-observable costs where CA takes the mean over
    weighted observables, so ours was larger by exactly the observable count.

    This is the check the unit tests cannot make -- they encode our *reading* of
    paramID.get_cost_obs_and_pred_from_params, and this compares against what it
    actually computes.
    """
    model_id = _setup_model_obs_params(
        client, C3_MODEL_PATH, C3_OBS_DATA_PATH, C3_PARAMS_CSV_PATH
    )
    settings = {
        "param_id_method": "genetic_algorithm",
        "num_calls_to_function": 30,
        "DEBUG": True,
        "dt": 0.01,
        # Seeded, so the point being compared is the same one every run. Unseeded, the GA
        # lands somewhere different each time and this became an intermittent failure: the
        # two costs are computed by different paths -- CA's during the search, ours by
        # re-simulating -- and while they agree to well within rel=1e-6 almost everywhere,
        # some points disagree by ~3e-4. Failing there is a real finding about those two
        # paths; failing at random is only noise, and it is what this test kept doing.
        "seed": 0,
    }
    resp = client.post(
        "/api/calibration/run", json={"model_id": model_id, "settings": {**settings, "working_dir": str(tmp_path)}}
    )
    assert resp.status_code == 200, resp.text
    status, lines = _wait(client, resp.json()["job_id"], timeout=600)
    assert status["state"] == "done", "\n".join(lines)

    ca_cost = status["cost"]
    assert ca_cost is not None and math.isfinite(ca_cost)

    # What "Reset to best fit" does: CA's best parameters, rerun through the
    # protocol, scored by us.
    run = client.post(
        "/api/protocol/run", json={"model_id": model_id, "params": status["best_params"]}
    )
    assert run.status_code == 200, run.text
    ours = run.json().get("cost")
    assert ours is not None, "the run reported no cost to compare"
    assert ours["incomplete"] is False, "some observable went unscored; the comparison would be vacuous"
    assert ours["cost"] == pytest.approx(ca_cost, rel=1e-6)


# ---------------------------------------------------------------------------
# gradient_method spellings: the runner and the resolver must agree (#220)
# ---------------------------------------------------------------------------
def _run_calibration_runner(monkeypatch, tmp_path, gradient_method):
    """Drive ``calibration_runner.run`` with CA stubbed out, returning the
    kwargs ``CVS0DParamID`` was constructed with."""
    import types

    import calibration_runner as cr

    captured = {}

    class _FakeParamID:
        def __init__(self, **kwargs):
            captured.update(kwargs)

        def run(self):
            pass

        def get_best_param_vals(self):
            return [1.0]

        def get_param_names(self):
            return [["v/p"]]

    fake_pkg = types.ModuleType("param_id")
    fake_mod = types.ModuleType("param_id.paramID")
    fake_mod.CVS0DParamID = _FakeParamID
    set_ca_module(monkeypatch, "param_id", fake_pkg)
    set_ca_module(monkeypatch, "param_id.paramID", fake_mod)
    monkeypatch.setattr(cr, "_ensure_ca_on_path", lambda: None)
    monkeypatch.setattr(cr, "_generate_error_vectors", lambda *a, **k: {})

    cr.run({
        "model_path": "model.cellml",
        "obs_path": "obs.json",
        "params_path": str(tmp_path / "params.csv"),
        "output_dir": str(tmp_path / "out"),
        "model_type": "cellml",
        "settings": {"method": "genetic_algorithm", "gradient_method": gradient_method},
    })
    return captured


def test_cas_auto_spelling_turns_the_analytic_gradient_on(tmp_path, monkeypatch):
    """CA's 'AUTO' (its schema's default) means "this backend's analytic arm".
    The runner used to test the raw string against ("AD", "FSA"), so 'AUTO'
    landed in the FD bucket and a defaulted gradient calibration was silently
    downgraded to finite differences."""
    captured = _run_calibration_runner(monkeypatch, tmp_path, "AUTO")
    assert captured["do_ad"] is True


def test_fd_still_leaves_the_analytic_gradient_off(tmp_path, monkeypatch):
    captured = _run_calibration_runner(monkeypatch, tmp_path, "FD")
    assert captured["do_ad"] is False


# ---------------------------------------------------------------------------
# Modifier parameters in the calibration result (#208)
# ---------------------------------------------------------------------------
_MOD_INFO = {"modifiers": [{"index": 1, "name": "C_scale", "operation": "scale",
                            "targets": ["a/C", "b/C"], "baselines": [2.0, 4.0],
                            "affine": {"a": [2.0, 4.0], "b": [0.0, 0.0]}}]}


def test_result_modifiers_carry_theta_at_the_anchor():
    import calibration_runner as cr

    out = cr._result_modifiers(_MOD_INFO, [7.0, 1.5])
    assert out == [{
        "name": "C_scale", "anchor": "a/C", "targets": ["a/C", "b/C"],
        "operation": "scale", "baselines": [2.0, 4.0],
        "affine": {"a": [2.0, 4.0], "b": [0.0, 0.0]}, "theta": 1.5,
    }]


# --- the calibrated model under CA #650 ------------------------------------------------

def _runner():
    import calibration_runner
    return calibration_runner


def test_ca_writes_the_calibrated_model_when_it_can(tmp_path):
    """A CA with ``write_calibrated_model`` writes ``<prefix>_calibrated.cellml`` (and the
    manifest's ``model``) itself; CUFLynx reports the path it returns."""
    out = tmp_path / "lv_calibrated.cellml"
    seen = {}

    class Engine:
        def write_calibrated_model(self, cellml_path=None, output_dir=None):
            seen.update(cellml_path=cellml_path, output_dir=output_dir)
            out.write_text("<model/>")
            return str(out)

    got = _runner()._ca_write_calibrated_model(
        Engine(), {"cellml_path": str(LV_MODEL_PATH)}, str(tmp_path))
    assert got == str(out)
    assert seen == {"cellml_path": str(LV_MODEL_PATH), "output_dir": str(tmp_path)}


def test_a_ca_without_the_calibrated_model_writer_says_which_one_is_needed(tmp_path, capsys):
    """No fallback writer: CUFLynx's own was removed (R-0013), users upgrade CA. The run
    log names the version that writes the calibrated model."""
    runner = _runner()
    assert runner._ca_write_calibrated_model(
        object(), {"cellml_path": str(LV_MODEL_PATH)}, str(tmp_path)) is None
    out = capsys.readouterr().out
    assert "ERROR:" in out and "libcuflynx 0.8.0" in out and "#650" in out
    assert not list(tmp_path.iterdir())
    assert not hasattr(runner, "_write_calibrated_cellml")


def test_a_failing_ca_writer_is_reported_and_keeps_the_calibration(tmp_path, capsys):
    class Engine:
        def write_calibrated_model(self, **kwargs):
            raise RuntimeError("boom")

    assert _runner()._ca_write_calibrated_model(
        Engine(), {"cellml_path": str(LV_MODEL_PATH)}, str(tmp_path)) is None
    assert "could not write the calibrated model: boom" in capsys.readouterr().out


def test_a_model_that_is_not_cellml_has_no_calibrated_model(tmp_path, capsys):
    assert _runner()._ca_write_calibrated_model(
        object(), {"cellml_path": "model.py"}, str(tmp_path)) is None
    assert capsys.readouterr().out == ""
