"""Shared pytest fixtures for the CUFLynx backend tests."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

# Make the app package importable (apps/api on sys.path).
API_DIR = Path(__file__).resolve().parents[1]
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

# Point the settings store at a throwaway dir *before* importing main, which
# restores persisted settings at import time. Otherwise the suite would inherit
# (and overwrite) the developer's real ~/.config/cuflynx/config.json — e.g. their
# saved ca_dir would leak in and change which CA the tests resolve.
os.environ["CUFLYNX_CONFIG_DIR"] = tempfile.mkdtemp(prefix="cuflynx-test-config-")
# The analysis routes' own tests run them on their direct runners; the study-workflow
# tests (test_study_workflow*.py) turn it back on with the ``study_workflow_on`` fixture.
os.environ["CUFLYNX_STUDY_WORKFLOW"] = "0"
# No background warm-up of a workflow's tabs: tests count CA calls, and a thread would
# outlive them. test_calibration_workflow turns it on where it is the subject.
os.environ["CUFLYNX_WARM_VIEWS"] = "0"

import calibration as calibration_mod  # noqa: E402
import emulator as emulator_mod  # noqa: E402
import rom as rom_mod  # noqa: E402
import engine as engine_mod  # noqa: E402
import main  # noqa: E402
import model_codegen as model_codegen_mod  # noqa: E402
import sensitivity as sensitivity_mod  # noqa: E402
import solver_options as solver_options_mod  # noqa: E402
import uq as uq_mod  # noqa: E402
import workflow_manager as workflow_mod  # noqa: E402
from obs_extract import job as obs_extract_job_mod  # noqa: E402

# Repo-root resources (apps/api/tests -> parents[3] == repo root).
RESOURCES_DIR = Path(__file__).resolve().parents[3] / "resources"
BG_MODEL_PATH = RESOURCES_DIR / "BG_MWC_Huang-Peskin_SS.cellml"
LV_MODEL_PATH = RESOURCES_DIR / "Lotka_Volterra_forced.cellml"
LV_OBS_DATA_PATH = RESOURCES_DIR / "Lotka_Volterra_obs_data.json"
LV_PARAMS_CSV_PATH = RESOURCES_DIR / "Lotka_Volterra_params_for_id.csv"
SN_MODEL_PATH = RESOURCES_DIR / "SN_simple_flat.cellml"
SN_OBS_DATA_PATH = RESOURCES_DIR / "SN_simple_obs_data.json"
SN_PARAMS_CSV_PATH = RESOURCES_DIR / "SN_simple_params_for_id.csv"


def stored_input(work, kind: str, name: str) -> Path:
    """The version of ``name`` stored last in ``<work>/inputs/<kind>/<stamp>/``; fails when
    there is none (``working_dir.latest``)."""
    import working_dir

    found = working_dir.latest(work, kind, name)
    assert found is not None, f"no {kind} {name} stored in {work}"
    return found


def params_for_id_json(csv_path, directory) -> Path:
    """A params_for_id CSV from ``resources/`` as the JSON the app stores and CA reads
    (``cuflynx-upgrade params-for-id``'s form), written into ``directory``: a runner is
    handed what an upload leaves, and CA refuses the CSV."""
    import params_json

    out = Path(directory) / (Path(csv_path).stem + ".json")
    out.write_text(params_json.csv_to_file_text(Path(csv_path).read_bytes()), encoding="utf-8")
    return out


def all_mmt_fixtures():
    """Every .mmt under resources/: the two at the top plus the third-party set.

    rglob rather than a fixed list, so a model dropped in later is covered by the
    parametrised sweeps without anyone remembering to extend them. Shared so the
    import tests and the protocol tests cannot drift onto different model sets.
    """
    return sorted(RESOURCES_DIR.rglob("*.mmt"))


def all_easyml_fixtures():
    """Every EasyML .model under resources/.

    Same rglob rule as the .mmt sweep and for the same reason. The set is
    smaller on purpose: openCARP's own model library is under the openCARP
    Academic Public License and is not redistributable from here, and a Myokit
    *export* of one of the third-party .mmt files next door would be a
    derivative work of a file this repository only aggregates. So what is here
    is written for this repository -- see resources/hodgkin_huxley_1952.model.
    """
    return sorted(RESOURCES_DIR.rglob("*.model"))


# ---------------------------------------------------------------------------
# Simulation-dependency gating
# ---------------------------------------------------------------------------
def ca_module_spellings(name: str) -> tuple[str, str]:
    """Both spellings of a circulatory_autogen module (CA #437).

    CA moved its modules under a ``libcuflynx.`` namespace and CUFLynx resolves
    either (:mod:`ca_imports`), preferring the namespaced one. A test that
    injected a fake under only the flat name would therefore be *ignored* the
    moment the developer's CA directory is a namespaced checkout — the resolver
    would find the real module first — so tests name both.
    """
    return (name, f"libcuflynx.{name}")


def set_ca_module(monkeypatch, name: str, value) -> None:
    """Register ``value`` as CA module ``name`` in both layouts, for the test only.

    ``value=None`` is the idiom for "make importing this raise ImportError".
    """
    for spelling in ca_module_spellings(name):
        monkeypatch.setitem(sys.modules, spelling, value)


def ca_model_name(path_name: str) -> str:
    """The model's name CA gives the parameter ``path_name`` (``<vessel>/<variable>``).

    ``mod/A/p`` is ``p_mod_A`` where CA joins a submodule's levels with ``_`` and
    ``p_mod__A`` where it joins them with ``__`` (CA #582), so a test that expects a
    hoisted name asks CA rather than spelling one. A CA without
    ``utilities.parameter_names`` joins with ``_``.
    """
    from ca_imports import ca_from, ensure_ca_path

    try:
        ensure_ca_path()
        return ca_from("utilities.parameter_names", "model_name")(path_name)
    except ImportError:
        *path, variable = path_name.split("/")
        return f"{variable}_{'_'.join(path)}"


def running_against_installed_ca_only() -> bool:
    """True when CA comes from an installed package with no checkout configured.

    The arrangement `.github/workflows/integration.yml` runs in, and the one a user who
    ran `pip install` and configured nothing is in. Every other CI job checks CA out and
    points CIRCULATORY_AUTOGEN_SRC at it, so this is False there.

    Used to scope `xfail` markers to failures that only manifest in this arrangement, so
    a test that legitimately passes against a checkout is not marked broken everywhere.
    """
    return not Path(engine_mod._circulatory_autogen_src()).is_dir()


def _simulation_deps_available() -> bool:
    """Whether a real CellML simulation can run here.

    "A CA *directory* exists" used to be the whole question, because a sibling checkout
    on PYTHONPATH was the only way CUFLynx ever found circulatory_autogen. Since CA #452
    it is not: ``apps/api/pyproject.toml`` depends on ``libcuflynx>=0.4.0``, the frozen
    app bundles one, and a user who pip-installed it and configured no directory is a
    supported -- indeed the default -- arrangement.

    Requiring the directory made the whole integration tier unreachable in exactly that
    arrangement: every test skipped, and pytest exits 0 when everything skips, so a job
    running the tier against an installed package would pass having run none of it. That
    is precisely what `.github/workflows/integration.yml` exists to do, so this has to
    accept both.

    ``installed_package_available()`` rather than a bare import, deliberately: it is the
    same distinction ``ca_imports`` draws for the app itself. ``ensure_ca_path`` inserts a
    configured checkout's ``src`` permanently, so "libcuflynx is importable" stays true
    for the life of the process after any directory has been used -- and would report CA
    present when the setting has since been cleared.
    """
    src = Path(engine_mod._circulatory_autogen_src())
    if not src.is_dir():
        from ca_imports import installed_package_available

        if not installed_package_available():
            return False
    try:
        import libcellml  # noqa: F401
        import myokit  # noqa: F401
    except ImportError:
        return False
    return True


@pytest.fixture(scope="session")
def simulation_deps_available() -> bool:
    return _simulation_deps_available()


@pytest.fixture
def requires_simulation(simulation_deps_available: bool):
    if not simulation_deps_available:
        pytest.skip("myokit / libcellml / circulatory_autogen not available")


@pytest.fixture
def study_workflow_on(monkeypatch):
    """Analysis runs are study-workflow steps, as in the app; skips on a libcuflynx
    without the workflow features they need (``study_workflow.unavailable_reason``)."""
    import study_workflow

    monkeypatch.setenv("CUFLYNX_STUDY_WORKFLOW", "1")
    reason = study_workflow.unavailable_reason()
    if reason:
        pytest.skip(f"no study workflow here: {reason}")
    return study_workflow


@pytest.fixture
def requires_ca():
    """For assertions about CA's *schema* verdict on an obs_data document.

    Lighter than ``requires_simulation``: CA's parser needs neither Myokit nor
    libCellML, only a reachable circulatory_autogen. Without one the validation
    degrades to CUFLynx's structural checks, so these assertions do not apply.
    """
    import obs_data as obs_mod

    if obs_mod._ca_parser() is None:
        pytest.skip("circulatory_autogen not importable; schema validation degrades")


@pytest.fixture
def requires_ca_operations():
    """For assertions about CA's *operation registry*, not just its parser.

    Heavier than ``requires_ca``, and the difference matters: CA's parser imports
    with numpy alone, but ``operation_funcs_user`` does ``from scipy.signal import
    find_peaks`` at module level. On an install without scipy -- the backend unit
    CI tier is one -- the parser loads, ``requires_ca`` passes, and the registry
    that merges user funcs never does, so the options fall back to a built-in list
    that can never contain an installed operation. That made a correct feature look
    broken on every platform in that tier.
    """
    import obs_options

    obs_options.reset_cache()
    if obs_options.get_operation_funcs() is None:
        pytest.skip("circulatory_autogen's operation registry is not importable "
                    "here (scipy missing?); user operations cannot be merged")


@pytest.fixture
def requires_easyml():
    """For the EasyML reader, which is circulatory_autogen's alone.

    There is no local fallback -- a second reader of a format this implicit would
    not agree with the first for long -- so without CA these tests have nothing
    to exercise. The tests about the *no-CA* behaviour itself force CA away and
    always run.

    Myokit is checked too, and separately from ``requires_simulation``: the
    reader builds a ``myokit.Model``, so the unit tier -- which installs neither
    Myokit nor libCellML -- cannot run these even with CA present. libCellML is
    *not* required, because reading an EasyML file never touches it.
    """
    import easyml_import

    if easyml_import._ca_parser("parsers.EasyMLParsers") is None:
        pytest.skip("libcuflynx.parsers.EasyMLParsers not importable")
    pytest.importorskip("myokit")


@pytest.fixture
def requires_obs_data_helpers():
    """For ``fill_protocol_info``, which lives in CA's obs_data helpers (CA #496).

    A different CA module from the readers, and a different vintage: it moved
    there after the .mmt reader did. Needs no Myokit -- putting a key in an
    obs_data document is not a simulation -- so this asks only for the module.
    """
    import mmt_protocol

    if mmt_protocol._ca_fill_protocol_info() is None:
        pytest.skip("libcuflynx.utilities.obs_data_helpers has no fill_protocol_info")


@pytest.fixture
def requires_myokit_parser():
    """Likewise for the Myokit reader, which moved into circulatory_autogen."""
    import myokit_import

    if myokit_import._ca_parser() is None:
        pytest.skip("libcuflynx.parsers.MyokitParsers not importable")
    pytest.importorskip("myokit")


@pytest.fixture
def requires_casadi(requires_simulation):
    """For the casadi_python backend (generated model + CasADi AD)."""
    try:
        import casadi  # noqa: F401
    except ImportError:
        pytest.skip("casadi not available")


def _params_csv_converter_available() -> bool:
    """Whether CA's params_for_id CSV converter is importable.

    The CSV -> JSON conversion is CA's alone (no local fallback), so tests
    about *CSV semantics* have nothing to exercise without it. Tests about the
    no-CA behavior itself force CA away and always run.
    """
    try:
        from ca_imports import ca_from, ensure_ca_path

        ensure_ca_path()
        ObsAndParamDataParser = ca_from(
            "parsers.PrimitiveParsers", "ObsAndParamDataParser")

        return hasattr(ObsAndParamDataParser, "params_for_id_csv_to_json")
    except Exception:  # noqa: BLE001
        return False


@pytest.fixture
def requires_params_csv():
    if not _params_csv_converter_available():
        pytest.skip("circulatory_autogen's params_for_id CSV converter not available")


# ---------------------------------------------------------------------------
# App + state isolation
# ---------------------------------------------------------------------------
def _reset_backend_solver():
    """Restore the engine's backend-solver selection to defaults."""
    engine_mod.engine.model_type = engine_mod.DEFAULT_MODEL_TYPE
    engine_mod.engine.solver = engine_mod.DEFAULT_SOLVER
    import os

    for var in ("CUFLYNX_MODEL_TYPE", "CUFLYNX_SOLVER", "CUFLYNX_SOLVER_INFO"):
        os.environ.pop(var, None)
    solver_options_mod.reset_cache()
    model_codegen_mod.reset_cache()
    # After the cache drop, so a test that repointed the CA directory doesn't
    # leave the next one seeded from the previous CA's schema. Reset to unseeded
    # rather than to a value: the seed is CA's to state (#200), and re-reading it
    # here would only be a second place for it to be stale.
    engine_mod.engine._solver_info = None


def _analysis_pythons() -> tuple:
    """Every place the chosen interpreter is stored.

    engine.worker_python belongs here: live simulation is set from the same
    choice as the three analysis managers (#167), so a test that changes the
    interpreter would otherwise leave the *engine* pointed at it and send every
    later test's simulate through a worker.

    So does the emulator manager, which was added after this list and left out
    of it. ``test_config`` configures ``/venv/bin/python`` -- a path chosen
    because it does not exist -- and every emulator test after it in the same
    session then tried to train with that, failing on a missing interpreter or
    on ranks that died at once. CI never saw it: it runs the unit and
    integration tiers as separate sessions, and the test that sets the
    interpreter is in one while the tests that spawn it are in the other.
    """
    return (
        calibration_mod.calibration.python,
        sensitivity_mod.sensitivity.python,
        sensitivity_mod.param_reduction.python,
        uq_mod.uq.python,
        emulator_mod.emulator.python,
        rom_mod.rom.python,
        engine_mod.engine.worker_python,
    )


def _set_analysis_pythons(pythons: tuple) -> None:
    (
        calibration_mod.calibration.python,
        sensitivity_mod.sensitivity.python,
        sensitivity_mod.param_reduction.python,
        uq_mod.uq.python,
        emulator_mod.emulator.python,
        rom_mod.rom.python,
        engine_mod.engine.worker_python,
    ) = pythons


@pytest.fixture(autouse=True)
def reset_app_state():
    """Reset the model registry and engine caches/factories between tests."""
    import os

    _ca_src_before = os.environ.get("CIRCULATORY_AUTOGEN_SRC")
    # The job managers are module-level singletons, so a test that repoints their
    # interpreter (directly, or via POST /api/config) would otherwise leak a bogus
    # python into every later test — which spawns runners with it.
    _pythons_before = _analysis_pythons()
    # The global analysis seed is module-level state on main; reset it so a test
    # that sets it via POST /api/config can't leak into the next test's run configs.
    main._analysis_seed = None
    main._num_cores = 1
    main._models.clear()
    engine_mod.engine.reset()
    engine_mod.engine.helper_factory = engine_mod._default_helper_factory
    engine_mod.engine.runner_factory = engine_mod._default_runner_factory
    _reset_backend_solver()
    calibration_mod.calibration.reset()
    calibration_mod.calibration.runner_path = calibration_mod.RUNNER_PATH
    # which MPI each launcher and mpi4py is, as a test stubbed it, is no later test's
    calibration_mod._mpi_probes.clear()
    calibration_mod._launch_mismatch.clear()
    # sensitivity was the one manager not restored here, so a unit test's fake
    # runner (test_sensitivity_run._install_runner) leaked into every later
    # test: the "real Myokit" integration run spawned the leftover fake and
    # passed in 0.1s on its canned indices.
    sensitivity_mod.sensitivity.reset()
    sensitivity_mod.sensitivity.runner_path = sensitivity_mod.RUNNER_PATH
    sensitivity_mod.param_reduction.reset()
    sensitivity_mod.param_reduction.runner_path = sensitivity_mod.RUNNER_PATH
    uq_mod.uq.reset()
    uq_mod.uq.runner_path = uq_mod.RUNNER_PATH
    workflow_mod.workflow.reset()
    workflow_mod.workflow.runner_path = workflow_mod.RUNNER_PATH
    main._module_library_dirs = []
    # obs_extract's manager is the same kind of module-level singleton, and it
    # holds a worker *thread* rather than a subprocess -- so a test that left one
    # running would block the next test's start() on "an extraction is already
    # running".
    obs_extract_job_mod.obs_extract_jobs.reset()
    rom_mod.rom.reset()
    rom_mod.rom.runner_path = rom_mod.RUNNER_PATH
    yield
    main._models.clear()
    engine_mod.engine.reset()
    engine_mod.engine.helper_factory = engine_mod._default_helper_factory
    engine_mod.engine.runner_factory = engine_mod._default_runner_factory
    _reset_backend_solver()
    calibration_mod.calibration.reset()
    calibration_mod.calibration.runner_path = calibration_mod.RUNNER_PATH
    sensitivity_mod.sensitivity.reset()
    sensitivity_mod.sensitivity.runner_path = sensitivity_mod.RUNNER_PATH
    sensitivity_mod.param_reduction.reset()
    sensitivity_mod.param_reduction.runner_path = sensitivity_mod.RUNNER_PATH
    uq_mod.uq.reset()
    uq_mod.uq.runner_path = uq_mod.RUNNER_PATH
    workflow_mod.workflow.reset()
    workflow_mod.workflow.runner_path = workflow_mod.RUNNER_PATH
    main._module_library_dirs = []
    obs_extract_job_mod.obs_extract_jobs.reset()
    for manager in (calibration_mod.calibration, sensitivity_mod.sensitivity, uq_mod.uq):
        manager.study_runner_path = calibration_mod.WORKFLOW_RUNNER_PATH
    main._study_unavailable_said = None
    os.environ["CUFLYNX_STUDY_WORKFLOW"] = "0"
    rom_mod.rom.reset()
    rom_mod.rom.runner_path = rom_mod.RUNNER_PATH
    _set_analysis_pythons(_pythons_before)
    main._analysis_seed = None
    main._num_cores = 1
    # Restore CIRCULATORY_AUTOGEN_SRC so a /api/config test doesn't leak.
    if _ca_src_before is None:
        os.environ.pop("CIRCULATORY_AUTOGEN_SRC", None)
    else:
        os.environ["CIRCULATORY_AUTOGEN_SRC"] = _ca_src_before


@pytest.fixture
def requires_wcp_reader():
    """Skip when nothing here can read a WCP file.

    The backend unit tier installs a minimal dependency set on purpose -- no
    myokit, no neo -- so the WCP reader has nothing to run on there. Skipping is
    the same call the simulation and CA fixtures make: the tier proves what it
    can, and the reader is covered by the tiers that install its dependencies.
    """
    try:
        import neo  # noqa: F401,PLC0415

        return
    except ImportError:
        pass
    try:
        import myokit.formats.wcp  # noqa: F401,PLC0415
    except ImportError:
        pytest.skip("no WCP reader here (neither neo nor myokit is installed)")


@pytest.fixture
def requires_scipy():
    """Skip when scipy is absent.

    scipy is a declared core dependency, but the backend unit tier installs a
    thinner set than the declaration, and smoothing a clamp command trace
    genuinely needs it. The tiers that install the real dependency set cover
    these.
    """
    try:
        import scipy  # noqa: F401,PLC0415
    except ImportError:
        pytest.skip("scipy is not installed")


@pytest.fixture
def requires_myokit():
    """Skip when myokit is absent -- ABF reading and unit parsing need it."""
    try:
        import myokit  # noqa: F401,PLC0415
    except ImportError:
        pytest.skip("myokit is not installed")


@pytest.fixture
def client() -> TestClient:
    return TestClient(main.app, base_url="http://localhost")


# ---------------------------------------------------------------------------
# Fakes for the unit tier (no Myokit)
# ---------------------------------------------------------------------------
class FakeHelper:
    """Records set_param_vals and returns fixed-length arrays."""

    def __init__(self, n: int = 5, **_kwargs):
        self.n = n
        self.set_param_calls: list[tuple] = []
        self.reset_called = False

    def reset_and_clear(self):
        self.reset_called = True

    def update_times(self, *_args, **_kwargs):
        pass

    def set_param_vals(self, names, vals):
        self.set_param_calls.append((list(names), list(vals)))

    def run(self):
        return True

    def get_time(self, include_pre_time=False):
        return [float(i) for i in range(self.n)]

    def get_results(self, variables, flatten=False):
        series = [float(i) * 2.0 for i in range(self.n)]
        return [series]


@pytest.fixture
def fake_helper():
    """Install a FakeHelper factory on the engine and return the live instance."""
    helper = FakeHelper()
    engine_mod.engine.helper_factory = lambda **kwargs: helper
    return helper


def upload_model(client: TestClient, path: Path) -> dict:
    """Helper: upload a CellML file and return the JSON metadata response."""
    with open(path, "rb") as fh:
        resp = client.post(
            "/api/models/upload",
            files={"file": (path.name, fh, "application/xml")},
        )
    assert resp.status_code == 200, resp.text
    return resp.json()


def upload_bundle(client: TestClient, paths):
    """Helper: upload a multi-file CellML bundle (main + sisters) via the ``files``
    field, returning the raw response so error cases can assert on it too."""
    files = [("files", (p.name, p.read_bytes(), "application/xml")) for p in paths]
    return client.post("/api/models/upload", files=files)


#: What a finished calibration leaves behind, in circulatory_autogen's own
#: formats -- which is what the managers read (#210), so it is what a fake runner
#: has to produce.
#:
#: Held as source because three of the fakes are executed as a *subprocess* and
#: cannot import anything of ours, while two run in-process and want the
#: function. Defining the function from this same text keeps one copy: five test
#: modules were each hand-rolling it, four with their own copy of the reason.
WRITE_CA_RESULTS_SRC = '''
import csv
import numpy as np
from pathlib import Path


def write_ca_results(out_dir, param_names=(["a/x"],), values=(1.0,), cost=0.0):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    np.save(str(out / "best_param_vals.npy"), np.array(values, dtype=float))
    np.save(str(out / "best_cost.npy"), np.array([cost], dtype=float))
    with open(out / "param_names.csv", "w", newline="") as fh:
        csv.writer(fh).writerows(param_names)
'''

exec(WRITE_CA_RESULTS_SRC, globals())  # noqa: S102 - one definition, two uses


@pytest.fixture
def recorded_commands(monkeypatch):
    """Record the argv each manager builds, so a run can be checked for being parallel.

    Without this the integration arms below assert only that the analysis *finished*,
    which a silently-serial run does just as well. Not hypothetical: the first draft of
    these tests posted their settings flat instead of under ``settings``, so the endpoint
    ignored ``num_cores`` entirely -- the "parallel" arm ran on one core and passed.
    Closing the loop on the argv is what makes the arm mean what it says.
    """
    seen = []

    def spy(manager):
        original = manager.build_command

        def wrapper(config, config_path):
            cmd = original(config, config_path)
            seen.append(cmd)
            return cmd

        monkeypatch.setattr(manager, "build_command", wrapper, raising=False)

    from test_run_matrix import MANAGERS  # noqa: PLC0415 - the table lives with its tests

    for _, manager in MANAGERS:
        spy(manager)
    return seen


# ---------------------------------------------------------------------------
# CI shards: `pytest --ci-shard SUITE:GROUP[,GROUP...]` (tests/ci_shards.json)
# ---------------------------------------------------------------------------
# The same mechanism as circulatory_autogen's tests/conftest.py, so one reading
# serves both repos. Checked by tests/test_ci_shards.py.
CI_SHARDS_FILE = Path(__file__).resolve().parent / "ci_shards.json"


def pytest_addoption(parser):
    parser.addoption(
        "--ci-shard", default=None, metavar="SUITE:GROUP[,GROUP...]",
        help="keep only the tests of these groups of tests/ci_shards.json; SUITE:rest is "
             "every collected test no group of SUITE names. Used by CI to split long jobs.")


def load_ci_shards(path=CI_SHARDS_FILE) -> dict:
    """The suites of ``tests/ci_shards.json``: {suite: {group: [entry, ...]}}."""
    import json  # noqa: PLC0415

    with open(path) as fh:
        return {suite: groups for suite, groups in json.load(fh).items()
                if not suite.startswith("_")}


def ci_shard_entry_matches(entry: str, nodeid: str) -> bool:
    """``tests/x.py`` matches every test in the file; ``tests/x.py::name`` matches the test
    function ``name`` and each of its parametrizations, and nothing that only starts with it."""
    if "::" not in entry:
        return nodeid.split("::", 1)[0] == entry
    return nodeid == entry or nodeid.startswith(entry + "[")


def ci_shard_group_of(groups: dict, nodeid: str) -> str:
    """The group of one suite that ``nodeid`` belongs to; ``rest`` when none names it."""
    for name, entries in groups.items():
        if any(ci_shard_entry_matches(e, nodeid) for e in entries):
            return name
    return "rest"


def select_ci_shard(config, items, shards=None) -> None:
    """Deselect every test outside ``--ci-shard SUITE:GROUP[,GROUP...]``.

    Deselected rather than skipped, so a shard's junit counts only its own tests.
    """
    spec = config.getoption("--ci-shard")
    if not spec:
        return
    suite, _, wanted = spec.partition(":")
    if shards is None:
        shards = load_ci_shards()
    if suite not in shards or not wanted:
        raise pytest.UsageError(
            f"--ci-shard {spec!r}: expected SUITE:GROUP[,GROUP...] with SUITE one of "
            f"{sorted(shards)}")
    groups = shards[suite]
    wanted = wanted.split(",")
    unknown = [g for g in wanted if g != "rest" and g not in groups]
    if unknown:
        raise pytest.UsageError(
            f"--ci-shard {spec!r}: no group {unknown} in suite {suite!r}; "
            f"groups are {sorted(groups)} and 'rest'")

    kept, deselected = [], []
    for item in items:
        (kept if ci_shard_group_of(groups, item.nodeid) in wanted else deselected).append(item)
    if deselected:
        items[:] = kept
        config.hook.pytest_deselected(items=deselected)


# A test that takes one of these needs a simulator the unit tier does not install, so it can
# only run in the integration tier, which selects `-m integration`. Marking it here means no
# test can skip in the unit tier and run in no CI job for want of the mark.
SIMULATOR_FIXTURES = frozenset({
    "requires_simulation", "requires_myokit", "requires_myokit_parser", "requires_casadi",
    "requires_easyml", "requires_wcp_reader"})


def mark_simulator_tests(items) -> None:
    """Give the `integration` mark to every test that takes a SIMULATOR_FIXTURES fixture."""
    for item in items:
        if SIMULATOR_FIXTURES.intersection(getattr(item, "fixturenames", ())):
            item.add_marker(pytest.mark.integration)


# A conftest hook runs before pytest's own, which applies `-m`, so the marks are on in time
# (test_simulator_marks checks it).
def pytest_collection_modifyitems(config, items):
    mark_simulator_tests(items)
    select_ci_shard(config, items)
