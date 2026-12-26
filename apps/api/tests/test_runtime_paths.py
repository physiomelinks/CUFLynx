"""Tests for frozen-bundle (PyInstaller) path + interpreter resolution.

The desktop build freezes the API into a single executable. The failure these
tests guard against is subtle and severe: in a frozen app ``sys.executable`` is
the *bundle*, so the old ``subprocess.Popen([sys.executable, runner.py, ...])``
would relaunch the whole GUI instead of running a calibration — recursively.
"""

from __future__ import annotations

import os
import sys

import pytest

import calibration as calibration_mod
import compiler_check
import runtime_paths
import sensitivity as sensitivity_mod
import uq as uq_mod


@pytest.fixture
def frozen(monkeypatch, tmp_path):
    """Make runtime_paths believe it's running inside a PyInstaller bundle."""
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    monkeypatch.delenv("CUFLYNX_PYTHON", raising=False)
    return tmp_path


# ---------------------------------------------------------------------------
# is_frozen / resource_path / frontend_dist
# ---------------------------------------------------------------------------
def test_not_frozen_when_running_from_source():
    assert runtime_paths.is_frozen() is False


def test_frozen_detected(frozen):
    assert runtime_paths.is_frozen() is True


def test_resource_path_resolves_into_the_bundle_when_frozen(frozen):
    assert runtime_paths.resource_path("calibration_runner.py") == (
        frozen / "calibration_runner.py"
    )


def test_resource_path_resolves_next_to_the_api_from_source():
    # From source the runner sits beside the module that spawns it.
    assert runtime_paths.resource_path("calibration_runner.py").is_file()


def test_runner_path_is_in_a_subdir_when_frozen(frozen):
    """Runners must NOT be at the bundle root: that dir holds the app's numpy, and
    the external interpreter would import it (via sys.path[0]) instead of its own.
    A 'runners' subdir keeps the bundle's packages off the runner's path."""
    p = runtime_paths.runner_path("sensitivity_runner.py")
    assert p == frozen / "runners" / "sensitivity_runner.py"
    assert p.parent != frozen  # the whole point: not the bundle root


def test_runner_path_resolves_beside_the_api_from_source():
    assert runtime_paths.runner_path("calibration_runner.py").is_file()


def test_frontend_dist_points_into_the_bundle_when_frozen(frozen):
    assert runtime_paths.frontend_dist() == frozen / "web" / "dist"


def test_frontend_dist_points_at_the_web_app_from_source():
    assert runtime_paths.frontend_dist().name == "dist"
    assert runtime_paths.frontend_dist().parent.name == "web"


# ---------------------------------------------------------------------------
# default_python — the core hazard
# ---------------------------------------------------------------------------
def test_default_python_is_the_serving_interpreter_from_source(monkeypatch):
    monkeypatch.delenv("CUFLYNX_PYTHON", raising=False)
    assert runtime_paths.default_python() == sys.executable


def test_default_python_is_none_when_frozen(frozen):
    """The bundle must never be offered as an interpreter: running it would
    relaunch the desktop app instead of the runner script."""
    assert runtime_paths.default_python() is None


def test_cuflynx_python_env_var_overrides(monkeypatch, frozen):
    monkeypatch.setenv("CUFLYNX_PYTHON", "/opt/ca-venv/bin/python")
    assert runtime_paths.default_python() == "/opt/ca-venv/bin/python"


def test_candidate_pythons_never_include_the_frozen_bundle(frozen, monkeypatch):
    """sys.executable (the bundle) must not leak into the interpreter picker."""
    monkeypatch.setattr(sys, "executable", "/nonexistent/CUFLynx.AppImage")
    assert "/nonexistent/CUFLynx.AppImage" not in calibration_mod._candidate_python_paths()


# ---------------------------------------------------------------------------
# With no external interpreter, the managers fall back to running the runner in
# the current interpreter (from source) or re-invoking the bundle (frozen).
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "manager_cls",
    [
        calibration_mod.CalibrationManager,
        sensitivity_mod.SensitivityManager,
        uq_mod.UQManager,
    ],
)
def test_build_command_without_an_interpreter_uses_the_serving_python_from_source(manager_cls):
    """From source, no external interpreter -> run the runner with sys.executable
    (not an error, and never a None in the argv)."""
    manager = manager_cls()
    manager.python = None
    cmd = manager.build_command({}, "/tmp/config.json")
    assert cmd[0] == sys.executable
    assert None not in cmd
    assert cmd[-1] == "/tmp/config.json"


@pytest.mark.parametrize(
    "manager_cls",
    [
        calibration_mod.CalibrationManager,
        sensitivity_mod.SensitivityManager,
        uq_mod.UQManager,
    ],
)
def test_build_command_reinvokes_the_bundle_when_frozen(manager_cls, frozen):
    """Frozen with no external interpreter -> re-invoke the exe in runner mode, so
    the analysis runs in the bundle's own Python (which carries CA's deps)."""
    manager = manager_cls()
    manager.python = None
    cmd = manager.build_command({}, "/tmp/config.json")
    assert cmd[0] == sys.executable  # the bundle
    assert runtime_paths.RUNNER_MODE_FLAG in cmd
    assert cmd[-1] == "/tmp/config.json"


@pytest.mark.parametrize(
    "manager_cls",
    [
        calibration_mod.CalibrationManager,
        sensitivity_mod.SensitivityManager,
        uq_mod.UQManager,
    ],
)
def test_build_command_uses_the_configured_interpreter(manager_cls):
    manager = manager_cls()
    manager.python = None
    cmd = manager.build_command({"python": "/opt/ca-venv/bin/python"}, "/tmp/config.json")
    assert cmd[0] == "/opt/ca-venv/bin/python"
    assert cmd[1] == "-u"
    assert cmd[-1] == "/tmp/config.json"


# ---------------------------------------------------------------------------
# Compiler detection (surfaced by GET /api/config so the UI can warn up front)
# ---------------------------------------------------------------------------
def test_compiler_status_is_quiet_when_a_compiler_is_present(monkeypatch):
    monkeypatch.setattr(compiler_check, "has_cpp_compiler", lambda: True)
    status = compiler_check.compiler_status()
    assert status["present"] is True
    assert status["hint"] == ""
    assert status["affects"] == ""
    assert status["alternatives"] == []


def test_missing_compiler_names_what_breaks_and_what_still_works(monkeypatch):
    """A missing compiler is a limitation, not a fatal error: only the Myokit
    backend JIT-compiles, so the UI must be able to point at the alternatives."""
    monkeypatch.setattr(compiler_check, "has_cpp_compiler", lambda: False)
    status = compiler_check.compiler_status()

    assert status["present"] is False
    assert status["hint"]  # a per-OS install instruction
    assert "CVODE_myokit" in status["affects"]

    # The compiler-free backends, exactly as named in CA's solver schema.
    formats = {a["generated_model_format"] for a in status["alternatives"]}
    solvers = {a["solver"] for a in status["alternatives"]}
    assert formats == {"python", "casadi_python"}
    assert solvers == {"solve_ivp", "casadi_integrator"}
    assert all(a["label"] for a in status["alternatives"])


def test_config_route_exposes_compiler_status_and_packaged_flag(client):
    body = client.get("/api/config").json()
    assert {"present", "hint", "affects", "alternatives", "unavailable_solvers"} == set(
        body["cpp_compiler"]
    )
    assert body["packaged"] is False  # tests run from source, never frozen


# ---------------------------------------------------------------------------
# subprocess_env — the runner must NOT inherit the bundle's loader paths
# ---------------------------------------------------------------------------
def test_subprocess_env_is_untouched_when_not_frozen(monkeypatch):
    monkeypatch.setenv("LD_LIBRARY_PATH", "/whatever")
    assert runtime_paths.subprocess_env().get("LD_LIBRARY_PATH") == "/whatever"


def test_subprocess_env_restores_pyinstaller_originals(frozen, monkeypatch):
    """Frozen, LD_LIBRARY_PATH points at the bundle; PyInstaller saved the
    caller's value in LD_LIBRARY_PATH_ORIG. The runner must get the original,
    or its own numpy/OpenBLAS loads the bundle's libs and imports blow up."""
    monkeypatch.setenv("LD_LIBRARY_PATH", "/tmp/_MEIxxxx")  # bundle path
    monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", "/usr/lib/original")
    env = runtime_paths.subprocess_env()
    assert env["LD_LIBRARY_PATH"] == "/usr/lib/original"


def test_subprocess_env_drops_bundle_loader_path_when_no_original(frozen, monkeypatch):
    """If the caller had no LD_LIBRARY_PATH, PyInstaller sets no _ORIG — the
    bundle value must be removed entirely, not left pointing at the bundle."""
    monkeypatch.setenv("LD_LIBRARY_PATH", "/tmp/_MEIxxxx")
    monkeypatch.delenv("LD_LIBRARY_PATH_ORIG", raising=False)
    assert "LD_LIBRARY_PATH" not in runtime_paths.subprocess_env()


def test_pythons_route_default_is_null_when_packaged(client, frozen, monkeypatch):
    """In the packaged app the client must force an explicit interpreter pick."""
    monkeypatch.setattr(calibration_mod, "list_python_interpreters", lambda refresh=False: [])
    assert client.get("/api/calibration/pythons").json()["default"] is None


# ---------------------------------------------------------------------------
# Per-user cache, and the runner's environment
# ---------------------------------------------------------------------------
def test_user_cache_base_per_platform():
    env = {"XDG_CACHE_HOME": "", "LOCALAPPDATA": r"C:\Users\me\AppData\Local"}
    from pathlib import Path

    assert runtime_paths.user_cache_base("linux", {}, "/home/me") == Path("/home/me/.cache")
    # XDG_CACHE_HOME wins on Linux when set.
    assert runtime_paths.user_cache_base(
        "linux", {"XDG_CACHE_HOME": "/xdg"}, "/home/me") == Path("/xdg")
    assert runtime_paths.user_cache_base("darwin", {}, "/Users/me") == Path(
        "/Users/me/Library/Caches")
    assert runtime_paths.user_cache_base("win32", env, r"C:\Users\me") == Path(
        r"C:\Users\me\AppData\Local")


def test_user_cache_base_is_none_without_a_home():
    assert runtime_paths.user_cache_base("linux", {}, "") is None


def test_runner_launch_env_leaves_the_temp_folder_alone(frozen, monkeypatch):
    """The app is a folder build: nothing unpacks at launch, so a runner (the bundle
    itself or an external Python) keeps the user's temp folder, where Myokit compiles."""
    monkeypatch.setenv("TMPDIR", "/users/own/tmp")
    for python in (None, "/opt/ca-venv/bin/python"):
        env = runtime_paths.runner_launch_env(python)
        assert env["TMPDIR"] == "/users/own/tmp"
        assert env.get("TMP") == os.environ.get("TMP")
        assert env.get("TEMP") == os.environ.get("TEMP")


# --- launching the bundle as its own analysis runner (multi-core) --------------------
#
# `mpiexec -n N <bundle> --_cuflynx-run-analysis ...` makes each rank a child of mpiexec
# while it inherits this process's `_PYI_*` variables through it. PyInstaller 6.x's
# bootloader validates those against the parent it was actually given, does not find the
# bundle there, and kills the rank before Python starts:
#
#   [PYI-NNNN:ERROR] Security validation failure: parent process has different executable!
#
# Reported from the -full bundle training an emulator on 2 cores: exit code 255, no
# traceback, because nothing Python-side ever ran.

def test_the_bundles_own_ranks_do_not_inherit_its_pyinstaller_parent_state(monkeypatch):
    import runtime_paths

    monkeypatch.setattr(runtime_paths, "is_frozen", lambda: True)
    for var in runtime_paths._PYI_STATE_VARS:
        monkeypatch.setenv(var, "inherited-from-this-process")

    env = runtime_paths.runner_launch_env(None)

    for var in runtime_paths._PYI_STATE_VARS:
        assert var not in env, f"{var} would reach the rank and fail its bootloader check"
    assert env[runtime_paths._PYI_RESET_VAR] == "1"


def test_an_external_interpreter_is_left_alone(monkeypatch):
    """It is not a frozen application and has no bootloader to confuse; the reset would
    be noise in its environment."""
    import runtime_paths

    monkeypatch.setattr(runtime_paths, "is_frozen", lambda: True)
    monkeypatch.setenv("_PYI_PARENT_PROCESS_LEVEL", "1")

    env = runtime_paths.runner_launch_env("/usr/bin/python3")

    assert runtime_paths._PYI_RESET_VAR not in env


def test_running_from_source_needs_no_reset(monkeypatch):
    import runtime_paths

    monkeypatch.setattr(runtime_paths, "is_frozen", lambda: False)
    env = runtime_paths.runner_launch_env(None)
    assert runtime_paths._PYI_RESET_VAR not in env


# --- UCX on a network card reporting speed 0 (#714) ------------------------------------

@pytest.mark.parametrize("python", [None, "/opt/ca-venv/bin/python"])
def test_linux_runners_keep_ucx_to_shared_memory(monkeypatch, python):
    """UCX's tcp transport aborts MPI_Init on a card reporting link speed 0; every run
    the app starts is on one machine, so shared memory is all MPI needs."""
    monkeypatch.setattr(runtime_paths.sys, "platform", "linux")
    monkeypatch.delenv("UCX_TLS", raising=False)
    assert runtime_paths.runner_launch_env(python)["UCX_TLS"] == "self,sm"


def test_a_users_own_ucx_tls_is_kept(monkeypatch):
    monkeypatch.setattr(runtime_paths.sys, "platform", "linux")
    monkeypatch.setenv("UCX_TLS", "rc,sm,self")
    assert runtime_paths.runner_launch_env(None)["UCX_TLS"] == "rc,sm,self"


@pytest.mark.parametrize("platform", ["darwin", "win32"])
def test_ucx_tls_is_set_only_on_linux(monkeypatch, platform):
    monkeypatch.setattr(runtime_paths.sys, "platform", platform)
    monkeypatch.delenv("UCX_TLS", raising=False)
    assert "UCX_TLS" not in runtime_paths.runner_launch_env(None)
