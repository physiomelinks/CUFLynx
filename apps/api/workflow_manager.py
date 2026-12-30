"""Calibration workflows: CA's ``libcuflynx.calibration_workflow`` in the GUI.

A workflow (a JSON file) is an ordered set of calibrations merged into one target model.
Each step names its model (a CA module array, or a module of a module library), its
obs_data and its params_for_id. **All of it is CA's**: the file format and its checks, how
a step's parameters are named in the target, running the steps, and the run directory.
This module only holds which workflow the session has open, and runs
``workflow_runner.py`` as a subprocess the way the calibration manager runs
its runner.

**Not named ``calibration_workflow``**, deliberately: ``ca_from`` resolves CA's
modules by their flat name as well as ``libcuflynx.<name>``, so an app module
called ``calibration_workflow`` already sitting in ``sys.modules`` would be handed
back as CA's -- and the fake the tests register for CA's would replace this one.

What CA provides, reached through ``ca_from`` (never an import statement):

* ``load_workflow`` / ``plan_workflow`` -- read and check a workflow, and say
  which parameter of each step lands where (no generation);
* ``workflow_status`` -- where each step stands in a run directory;
* ``workflow_model`` -- the model one tab shows, from the results so far;
* ``run_calibration_workflow`` -- the run (in the runner);
* ``load_workflow_run`` -- a run directory read back;
* ``pack_workflow`` -- every file a run needs, in one directory (the OMEX export);
* ``write_calibrated_parameters_to`` -- the target's parameters with a run's merged
  values (nested JSON), sent back to PhLynx as the parameters CSV PhLynx reads
  (``utilities.parameters_file.parameter_rows``).

A CA without them (older than the workflow feature) raises
:class:`WorkflowUnavailable`, which the routes turn into a 501 that says so.

**The run is stored by CA.** ``run_calibration_workflow`` writes the workflow it
ran (``calibration_workflow.json``), each step's results and the merged set into
the run directory, so reopening that directory reopens the workflow -- nothing
CUFLynx-authored is written there (#210), with one exception until CA's ``workflow_status``
knows a failed step: :data:`STEP_STATUS_FILE`, the last run's failed and cancelled steps,
their errors and solver warnings (#465), only while there is any.
"""

from __future__ import annotations

import contextlib
import copy
import json
import warnings
import os
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path

import ca_run_history
import run_requests
from ca_imports import CaImportError, ca_from, ca_import, ensure_ca_path
from calibration import (
    _warn_no_mpiexec,
    calibration,
    clear_run_config,
    finished_before_exiting,
    resolve_mpiexec,
    write_run_config,
)
from runtime_paths import runner_command, runner_launch_env, runner_path
import working_dir
import workflow_derivations

RUNNER_PATH = str(runner_path("workflow_runner.py"))
WORKFLOW_FILE_NAME = "calibration_workflow.json"
TARGET_VIEW = "target"
#: The start of a tab's name for a library module no step uses yet (#649), built alone.
MODULE_VIEW_PREFIX = "module-"
#: The keys of a library module model, in the order its tab's name joins them.
MODULE_KEYS = ("module_type", "version", "parameterisation")
#: The one instance (vessel) CA gives a step on a library module.
MODULE_VESSEL = "mod"


def module_step_name(name: str) -> str:
    """A constant's name in a library module's generated model (``parameters/K_mod``,
    ``parameters_global/F``, CA's hoisting convention) as a step on that module names it in
    its inputs (``mod/K``, ``global/F``); any other name unchanged."""
    if not isinstance(name, str):
        return name
    component, _, variable = name.rpartition("/")
    if component == "parameters_global":
        return f"global/{variable}"
    suffix = f"_{MODULE_VESSEL}"
    if component == "parameters" and variable.endswith(suffix) and len(variable) > len(suffix):
        return f"{MODULE_VESSEL}/{variable[:-len(suffix)]}"
    return name


def module_step_inputs(obs_path: str | None, params_path: str | None,
                       out_dir: str) -> tuple[str | None, str | None]:
    """Copies in ``out_dir`` of a study's obs_data and params_for_id (JSON) with the names its
    library module's generated model gives (``parameters/K_mod``) put as a step on the module
    names them (:func:`module_step_name`): the params_for_id's targets and names, the
    obs_data's ``params_to_change``. A path that is not a file is returned as it is (#649)."""
    def copy_to(path, change):
        if not path or not os.path.isfile(path):
            return path
        with open(path, encoding="utf-8") as handle:
            doc = json.load(handle)
        change(doc)
        os.makedirs(out_dir, exist_ok=True)
        out = os.path.join(out_dir, os.path.basename(path))
        with open(out, "w", encoding="utf-8") as handle:
            json.dump(doc, handle, indent=1)
        return out

    def params(doc):
        for entry in doc.get("params") or [] if isinstance(doc, dict) else []:
            if isinstance(entry.get("targets"), list):
                entry["targets"] = [module_step_name(t) for t in entry["targets"]]
            if "name" in entry:
                entry["name"] = module_step_name(entry["name"])

    def obs(doc):
        info = doc.get("protocol_info") if isinstance(doc, dict) else None
        changes = info.get("params_to_change") if isinstance(info, dict) else None
        if isinstance(changes, dict):
            info["params_to_change"] = {module_step_name(k): v for k, v in changes.items()}

    return copy_to(obs_path, obs), copy_to(params_path, params)
#: The provenance CA writes into a workflow run directory (``reporting.provenance``).
PROVENANCE_FILES = {"svg": "provenance.svg", "graph": "provenance_graph.json"}
#: A step's own input files, and the suffix a new one is named with (``<step><suffix>``).
STEP_INPUTS = {"obs_data": "_obs_data.json", "params_for_id": "_params_for_id.json"}
#: The user func kinds a workflow names a file for (``<kind>_funcs_external_path``).
FUNC_KINDS = ("operation", "cost", "modifier")
#: The columns of the parameters CSV PhLynx reads, in the order PhLynx writes them; any other
#: key of a parameter (a library's ``sourced``) follows.
PHLYNX_PARAMETER_COLUMNS = ("variable_name", "units", "value", "data_reference")
#: The last run's failed and cancelled steps, their errors and solver warnings, kept in the
#: run directory: CA's ``workflow_status`` knows only done and not_run (#465). A later run
#: that finishes the step clears its entry; with nothing left, there is no file.
STEP_STATUS_FILE = "cuflynx_step_status.json"
#: What CA's calibration prints when a simulation fails (it scores that evaluation inf).
SIMULATION_FAILED = "simulation failed"

NEEDS_CA = (
    "Calibration workflows need a circulatory_autogen (libcuflynx) with "
    "libcuflynx.calibration_workflow (physiomelinks/circulatory_autogen#541). "
    "Point Settings -> CA dir at one, or upgrade libcuflynx."
)


def _params_for_id_json(content: str) -> str:
    """A step's params_for_id as the JSON text to write: JSON as given (checked to be
    JSON), a CSV converted as ``cuflynx-upgrade params-for-id`` converts it."""
    import params_json  # noqa: PLC0415

    try:
        if params_json.looks_like_json(content):
            json.loads(content)
            return content
        return params_json.csv_to_file_text(content)
    except (ValueError, params_json.ParamsJsonError) as exc:
        raise WorkflowError(f"the params_for_id is neither JSON nor a params_for_id CSV: "
                            f"{exc}") from exc


def phlynx_parameters_csv(path: str) -> tuple[str, str]:
    """The model parameters file ``path`` (``<prefix>_parameters.json``, nested) as the
    parameters CSV PhLynx reads: ``(<prefix>_parameters.csv, text)``. One row per
    parameter, named ``<instance>/<variable>`` (``heart/lv/E_A``; a global by its name),
    as CA's ``parameter_rows`` names it."""
    import csv  # noqa: PLC0415
    import io  # noqa: PLC0415

    read, rows_of = _ca_from_parameters_file("read_parameters_file", "parameter_rows")
    rows = rows_of(read(path))
    extra = [k for row in rows for k in row if k not in PHLYNX_PARAMETER_COLUMNS]
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=list(PHLYNX_PARAMETER_COLUMNS)
                            + list(dict.fromkeys(extra)), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return os.path.splitext(os.path.basename(path))[0] + ".csv", out.getvalue()


def external_parameter_values(path: str) -> dict[str, float]:
    """``{component/variable: value}`` of an external Python model's values file (CA's
    ``external_parameters_file``, nested JSON as ``utilities.parameters_file`` writes it),
    as CA's external helper reads it. WorkflowError when it cannot be read."""
    read, leaves, separator = _ca_from_parameters_file(
        "read_parameters_file", "leaves", "SEPARATOR")
    try:
        return {separator.join(place): float(leaf["value"])
                for place, leaf in leaves(read(path))}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise WorkflowError(f"cannot read the step's values {path}: {exc}") from exc


def with_parameter_values(path: str, values: dict[str, float]) -> bytes:
    """The external Python model's values file ``path`` with ``values``
    (``{component/variable: value}``) in it, the file itself unchanged."""
    read, leaves, separator, write = _ca_from_parameters_file(
        "read_parameters_file", "leaves", "SEPARATOR", "write_parameters_file")
    try:
        doc = read(path)
        for place, leaf in leaves(doc):
            if separator.join(place) in values:
                leaf["value"] = values[separator.join(place)]
        with tempfile.TemporaryDirectory() as scratch:
            out = os.path.join(scratch, os.path.basename(path))
            write(out, doc)
            return Path(out).read_bytes()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise WorkflowError(f"cannot set the baselines in the step's values {path}: {exc}") from exc


def set_parameter_values(path: str, values: dict[str, float]) -> list[str]:
    """Write ``values`` (``{qname: value}``, as the target's generated model names them:
    ``parameters/C_aortic_root``, ``parameters_global/R``) into the parameters file ``path``
    (nested, CA's ``utilities.parameters_file``), and return the qnames it has no parameter
    for, sorted. A parameter is found by the name the model gives it (CA's
    ``parameter_names.model_name`` of its row) in a component holding parameters; a value
    that changes becomes ``set_by_hand``, since nothing fitted it."""
    if not values:
        return []
    read, rows_of, name_path, get_leaf, write, by_hand = _ca_from_parameters_file(
        "read_parameters_file", "parameter_rows", "name_path", "get_leaf",
        "write_parameters_file", "SET_BY_HAND")
    try:
        model_name, components = ca_from("utilities.parameter_names", "model_name",
                                         "PARAMETER_COMPONENTS")
    except (CaImportError, ImportError) as exc:
        raise WorkflowUnavailable(f"{NEEDS_CA} ({exc})") from exc
    doc = read(path)
    places = {model_name(row["variable_name"]): name_path(row["variable_name"])
              for row in rows_of(doc)}
    unmatched = []
    for qname, value in values.items():
        component, _, variable = qname.rpartition("/")
        leaf = get_leaf(doc, places[variable]) if (
            component in components and variable in places) else None
        if leaf is None:
            unmatched.append(qname)
        elif _number(leaf.get("value")) != float(value):
            leaf.update(value=value, origin=by_hand, reason="chosen in CUFLynx when sent")
    write(path, doc)
    return sorted(unmatched)


def _number(text) -> float | None:
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def sent_system(packed_workflow: bytes, module_array: str, parameters: str,
                pack_dir: str) -> dict:
    """The study manifest's ``system`` for a sent target: its ``module_array`` and
    ``parameters`` (archive members beside the manifest) and the packed workflow's module
    sources, each path made relative to the manifest by putting ``pack_dir`` in front."""
    raw = json.loads(packed_workflow)
    system = {"module_array": module_array, "parameters": parameters}
    dirs = raw.get("module_library_dirs")
    if isinstance(dirs, str):
        dirs = [dirs]
    if dirs:
        system["module_library_dirs"] = [f"{pack_dir}{d}" for d in dirs]
    if isinstance(raw.get("external_modules_dir"), str):
        system["external_modules_dir"] = f"{pack_dir}{raw['external_modules_dir']}"
    return system


def _ca_from_parameters_file(*names):
    try:
        ensure_ca_path()
        return ca_from("utilities.parameters_file", *names)
    except (CaImportError, ImportError) as exc:
        raise WorkflowUnavailable(f"{NEEDS_CA} ({exc})") from exc


class WorkflowUnavailable(RuntimeError):
    """The configured CA has no calibration_workflow module."""


class WorkflowError(ValueError):
    """A workflow CA refused, with CA's own message."""


class UnsetParameters(WorkflowError):
    """A step whose model has parameters nothing gives a value (CA's
    ``UnsetParametersError``): ``step_id``, and ``names`` as the target's parameters
    file names them (``C/x``). A cut boundary condition is the usual one; a protocol in
    the step's obs_data (``params_to_change``) sets it."""

    def __init__(self, message: str, step_id: str, names: list[str]):
        super().__init__(message)
        self.step_id, self.names = step_id, list(names)

    def as_dict(self) -> dict:
        return {"step_id": self.step_id, "names": self.names}


def os_error_message(exc: OSError) -> str:
    """``<file>: <reason>`` for a file that cannot be read or written, or just the reason."""
    reason = exc.strerror or str(exc)
    return f"{exc.filename}: {reason}" if exc.filename else reason


def ca_workflow(name: str):
    """``libcuflynx.calibration_workflow.<name>`` from the configured CA.

    The configured CA dir is put on ``sys.path`` first, as every other CA-backed
    module does: ``ca_from`` imports from whatever is already importable. Without
    it, a venv with an editable libcuflynx (pointing at some other checkout) answers
    instead, and the user's Settings -> CA dir is silently ignored -- and when that
    other checkout predates #541, the error blames the CA dir the user *did* pick.
    """
    ensure_ca_path()
    try:
        return ca_from("calibration_workflow", name)
    except CaImportError as exc:
        raise WorkflowUnavailable(NEEDS_CA) from exc


#: A module library model's parameter sets: ``<model>/parameterisations/<set>/``. A workflow in one
#: of them is that set's calibration workflow, whose run libcuflynx writes as the set.
PARAMETER_SETS = "parameterisations"


def model_parameter_set(path: str) -> dict | None:
    """The parameter set a workflow in a library model's ``parameterisations/<set>/`` folder writes
    (libcuflynx's ``default_set``): ``{parameterisation, parameters, stale}``, ``stale`` being why the
    set is not the workflow's result for its inputs now (``[]`` when it is). None for any other
    workflow, or a libcuflynx without the default-set writer."""
    folder = os.path.dirname(os.path.abspath(path))
    if os.path.basename(os.path.dirname(folder)) != PARAMETER_SETS:
        return None
    try:
        paths, stale = ca_workflow("default_set_paths"), ca_workflow("default_set_stale")
        ca_workflow("write_default_set")
    except WorkflowUnavailable:
        return None
    name = os.path.basename(folder)
    try:
        reasons = stale(path, name)
    except (OSError, ValueError) as exc:   # an unreadable record, or one its schema refuses
        reasons = [str(exc)]
    parameters, record = paths(path, name)
    return {"parameterisation": name, "parameters": parameters, "stale": reasons,
            "replaces": [p for p in (parameters, record) if os.path.isfile(p)],
            "summary_only": os.path.isfile(record) and not _records_inputs(record)}


def _records_inputs(record: str) -> bool:
    """Whether the calibration record ``record`` is one a workflow wrote (it records the inputs);
    False for a hand-written calibration summary, or a record libcuflynx cannot read."""
    try:
        return ca_workflow("read_calibration_record")(record).get("inputs") is not None
    except (OSError, ValueError, WorkflowUnavailable):
        return False


class ParameterSetExists(RuntimeError):
    """Saving would replace a parameter set's files the user has not agreed to replace."""


def upload_hint(missing: list[str], libraries: list[str]) -> str | None:
    """Shown on an uploaded workflow naming files (``missing``) or module library folders
    (``libraries``, taken out of it by :func:`drop_relative_libraries`) relative to its own
    folder; None when it names neither."""
    if not (missing or libraries):
        return None
    hint = []
    if missing:
        hint.append("This workflow names its files relative to its own folder, which an upload "
                    f"does not carry, so these are not found: {', '.join(missing)}.")
    if libraries:
        hint.append("Its module library folders, named relative to its own folder, are not "
                    f"searched ({', '.join(libraries)}): library modules come from the "
                    "libraries set in Settings.")
    hint.append("Open it with Browse (the folder icon next to Open), or upload an OMEX that "
                "packs its files.")
    return " ".join(hint)


def drop_relative_libraries(raw) -> list[str]:
    """Take the module library folders an uploaded workflow ``raw`` names relative to its own
    folder out of it, and return them. In an upload's folder they name nothing, or whatever
    folder a ``../`` climbs to (the home folder, say), which CA would search for modules.
    Relative as CA reads an entry (``resolve_library_entry``): stripped, with ``~`` expanded.
    A blank entry stays as it is: CA reads one of spaces or a tab as the upload's own folder,
    and refuses an empty one, as it would without CUFLynx."""
    dirs = raw.get("module_library_dirs") if isinstance(raw, dict) else None
    if isinstance(dirs, str):
        dirs = [dirs]
    if not isinstance(dirs, list):
        return []
    dropped = [d for d in dirs if isinstance(d, str) and d.strip()
               and not os.path.isabs(os.path.expanduser(d.strip()))]
    if dropped:
        raw["module_library_dirs"] = [d for d in dirs if d not in dropped]
    return dropped


def missing_relative_files(path: str, module_library_dirs: list[str]) -> list[str]:
    """The files the workflow at ``path`` names relative to its own folder that are not
    there, as the workflow names them. Which strings are such files is CA's:
    ``load_workflow`` makes each one absolute against the workflow's folder, so they are
    the strings that differ when the same file is parsed from another folder.
    [] when CA refuses the workflow: the view shows CA's reason."""
    path = os.path.abspath(path)
    try:
        here = list(_strings(_ca_call("load_workflow", path, module_library_dirs)))
        with tempfile.TemporaryDirectory(prefix="cuflynx_workflow_") as elsewhere:
            # deeper than any "../" in the file climbs: from there no path reaches the root,
            # so every relative one differs from ``here`` and reads back as the file wrote it
            with open(path, encoding="utf-8", errors="replace") as f:
                depth = f.read().count("..") + 1
            deeper = os.path.join(elsewhere, *["d"] * depth)
            os.makedirs(deeper)
            copy = shutil.copy(path, deeper)
            there = list(_strings(_ca_call("load_workflow", copy, module_library_dirs)))
    except (WorkflowError, WorkflowUnavailable):
        return []
    return sorted({os.path.relpath(b, deeper) for a, b in zip(here, there)
                   if a != b and os.path.isabs(a) and not os.path.exists(a)})


def _strings(obj, seen: set | None = None):
    """Every string (and path) inside ``obj``, in a fixed order: a CA object's attributes,
    dicts and sequences (not sets, whose order differs between two parses)."""
    if isinstance(obj, (str, os.PathLike)):
        yield os.fspath(obj)
        return
    seen = set() if seen is None else seen
    if id(obj) in seen:
        return
    seen.add(id(obj))
    if isinstance(obj, dict):
        items = obj.values()
    elif isinstance(obj, (list, tuple)):
        items = obj
    elif hasattr(obj, "__dict__"):
        items = vars(obj).values()
    elif hasattr(obj, "__slots__"):
        items = (getattr(obj, s) for s in obj.__slots__ if hasattr(obj, s))
    else:
        return
    for item in items:
        yield from _strings(item, seen)


_WARNINGS_LOCK = threading.Lock()


@contextlib.contextmanager
def _ca_warnings(action: str):
    """``warnings.catch_warnings`` with CA's UserWarnings set to ``action``, for one request at a
    time: it swaps process-wide state, so two at once would record each other's warnings."""
    with _WARNINGS_LOCK, warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter(action, UserWarning)
        yield caught


def _ca_call(name: str, *args, **kwargs):
    """Call a CA workflow function, turning CA's refusal into a WorkflowError.

    CA raises its own ``WorkflowError`` (a ``ValueError``) with the reason in the
    message, e.g. "step "rest" takes fixed values from "fit_a", which it does not
    depend on" -- which is exactly what the user needs to read, so it is passed
    through verbatim rather than wrapped in a CUFLynx sentence. A JSON parse error in a
    step's input file names the file, found through the workflow file (the first argument,
    when it is a path): :func:`workflow_runner.error_reason`.
    """
    from workflow_runner import error_reason, unset_parameters  # noqa: PLC0415

    from engine import _tee_stdout  # noqa: PLC0415

    fn = ca_workflow(name)
    try:
        with _tee_stdout() as printed:
            return fn(*args, **kwargs)
    except (ValueError, FileNotFoundError, KeyError) as exc:
        unset = unset_parameters(exc)
        if unset:
            raise UnsetParameters(str(exc), **unset) from exc
        path = args[0] if args and isinstance(args[0], str) else None
        # workflow_model(path, view, ...) reads that step's files: name only those
        step = args[1] if name == "workflow_model" and len(args) > 1 else None
        raise WorkflowError(error_reason(exc, path, step)) from exc
    except SystemExit as exc:
        # CA's model parsers print the reason and call exit(): in the server that would
        # stop the whole app, so it is the request's error instead
        raise WorkflowError(exit_reason(printed.getvalue())) from exc


def exit_reason(printed: str) -> str:
    """What CA printed before it called ``exit()``: from its last ``ERROR`` on, on one
    line, or a general sentence when it printed none."""
    start = printed.rfind("ERROR")
    if start < 0:
        return "circulatory_autogen stopped while building the model, without saying why"
    reason = " ".join(printed[start:].split())
    return reason[:600] + ("..." if len(reason) > 600 else "")


def _takes(fn, name: str) -> bool:
    """Whether ``fn`` accepts keyword ``name`` (a CA that predates it does not)."""
    import inspect  # noqa: PLC0415

    try:
        return name in inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False


def default_output_dir(path: str, outputs_dir: str, workflow_name: str,
                       fallback_root: str) -> str:
    """Where the workflow file ``path`` runs: with a working dir, ``study_workflow.run_dir``
    (``output/`` beside the file, inside the working dir); with none,
    ``<fallback_root>/workflows/<name>``."""
    import study_workflow  # noqa: PLC0415

    root = outputs_dir.strip() if outputs_dir else ""
    if root:
        return study_workflow.run_dir(path, workflow_name, root)
    return os.path.join(fallback_root, "workflows", workflow_name)


class WorkflowJob:
    def __init__(self, job_id: str, output_dir: str):
        self.id = job_id
        self.output_dir = output_dir
        self.lines: list[str] = []
        self.events: list[dict] = []
        self.state = "running"  # running | done | error | cancelled
        self.error: str | None = None
        self.warning: str | None = None
        self.current_step: str | None = None
        # {"step_id", "names"}: the step that stopped on parameters nothing gives a value
        self.unset_parameters: dict | None = None
        self.step_states: dict[str, str] = {}
        # {step: message} of every step that failed, and {step: count} of the
        # "simulation failed" lines each step printed while it ran
        self.step_errors: dict[str, str] = {}
        self.sim_failures: dict[str, int] = {}
        # the step a failure before any step started is put on (only / from_step)
        self.first_step: str | None = None
        # {step id: {kind, started_at, best_cost, duration_s}}, from CA's step events
        self.step_info: dict[str, dict] = {}
        self.proc: subprocess.Popen | None = None
        self.config_path: str | None = None
        self.started_at = time.time()
        # when the run was asked for, recorded for each step that finishes (run_requests)
        self.asked = run_requests.now()
        self.lock = threading.Lock()


def _provenance_file(output_dir: str | None, key: str) -> str | None:
    """The provenance diagram (``svg``) or graph (``graph``) in the run directory
    ``output_dir``, or None when CA has not written it."""
    name = PROVENANCE_FILES.get(key)
    if not name or not output_dir:
        return None
    path = os.path.join(output_dir, name)
    return path if os.path.isfile(path) else None


def raw_step(raw: dict, view: str) -> dict | None:
    """The step ``view`` of a workflow file's ``raw``, or for ``"step/part"`` that part of
    shared fit step ``step`` (CA's view of it); None when there is none. The dict is ``raw``'s
    own, so a change to it is a change to the file's."""
    step_id, _, part = view.partition("/")
    step = next((s for s in raw.get("steps") or [] if s.get("id") == step_id), None)
    if not part:
        return step
    return next((p for p in (step or {}).get("parts") or []
                 if isinstance(p, dict) and p.get("id") == part), None)


class WorkflowManager:
    """The workflow the session has open, and its one run at a time."""

    def __init__(self):
        self.runner_path = RUNNER_PATH
        self.path: str | None = None
        self.output_dir: str | None = None
        # the working dir the workflow was opened in (None: none was set): it stays open there
        self.opened_in: str | None = None
        self.name: str | None = None
        self.module_library_dirs: list[str] = []
        # model_id -> the tab it was loaded for, so the target's variable mapping can be
        # kept where CA's methods writer looks for it (beside the target's parameters file).
        self.view_models: dict[str, str] = {}
        # a library module's tab (module_view) -> its model {module_type, version, parameterisation}
        self.module_views: dict[str, dict] = {}
        # an uploaded workflow's files named relative to its folder and not there (upload_hint)
        self.upload_missing: list[str] = []
        # its module library folders named relative to its folder, taken out of it on upload
        self.upload_libraries: list[str] = []
        # the copy of a stored version ``_edit`` is writing into, while it does
        self._edit_root: str | None = None
        # the Draw figures form's last Plot: its folder and {name: path} of the files drawn
        # (a TemporaryDirectory, which also goes when Python exits)
        self._preview_dir: tempfile.TemporaryDirectory | None = None
        self._preview_run: str | None = None  # the run directory it was drawn from
        self.preview_files: dict[str, str] = {}
        self._job: WorkflowJob | None = None
        self._lock = threading.Lock()

    @property
    def output_dir(self) -> str | None:
        """The run directory. Setting another one removes the last Plot, drawn from the
        previous; None does not, as an edit reopens the workflow without one first."""
        return self._output_dir

    @output_dir.setter
    def output_dir(self, value: str | None) -> None:
        self._output_dir = value
        if value and os.path.abspath(value) != self._preview_run:
            self.drop_preview()

    def reset(self) -> None:
        with self._lock:
            job = self._job
            self._job = None
            self.path = self.output_dir = self.opened_in = self.name = None
            self.module_library_dirs = []
            self.view_models = {}
            self.module_views = {}
            self.upload_missing = []
            self.upload_libraries = []
        self.drop_preview()
        if job and job.proc and job.proc.poll() is None:
            job.proc.terminate()

    @property
    def busy(self) -> bool:
        """A run is going, or a cancelled one has not exited yet. Cancel only asks the runner
        to stop; a run started before it has gone would run the same steps beside it, and
        CA clears a step's directory when it starts one, so each pulls the other's files
        away ("[Errno 2] No such file or directory")."""
        job = self._job
        if job is None:
            return False
        return job.state == "running" or (job.proc is not None and job.proc.poll() is None)

    # -- loading -------------------------------------------------------------

    def load(self, path: str, output_dir: str, module_library_dirs: list[str]) -> dict:
        """Open the workflow file at ``path``, its run going to ``output_dir``.

        A workflow CA refuses (one written for another libcuflynx, say with
        ``external_figures``) still opens when the file is a workflow, a JSON object with
        ``steps``: the view shows its steps and CA's reason as ``plan_error``, and it cannot
        run until that is fixed. Any other file CA refuses is not opened."""
        if self.busy:
            raise RuntimeError("a workflow is running; cancel it before opening another")
        path = os.path.abspath(path)
        if not os.path.isfile(path):
            raise WorkflowError(f"no workflow file at {path}")
        try:
            name = _ca_call("load_workflow", path, module_library_dirs).name
        except WorkflowError:
            try:
                with open(path) as fh:
                    raw = json.load(fh)
            except (OSError, ValueError):
                raw = None
            if not (isinstance(raw, dict) and isinstance(raw.get("steps"), list)):
                raise
            name = raw.get("workflow_name") or Path(path).stem
        self.path = path
        self.name = name
        self.output_dir = os.path.abspath(output_dir) if output_dir else None
        self.module_library_dirs = list(module_library_dirs)
        self.upload_missing = []
        self.upload_libraries = []
        return {"name": name}

    def load_run(self, run_dir: str, module_library_dirs: list[str]) -> dict:
        """Reopen a workflow run directory: the workflow CA stored there, and its results."""
        run_dir = os.path.abspath(run_dir)
        snapshot = os.path.join(run_dir, WORKFLOW_FILE_NAME)
        if not os.path.isfile(snapshot):
            raise WorkflowError(
                f"{run_dir} is not a calibration workflow run: it has no {WORKFLOW_FILE_NAME}")
        # The snapshot's relative paths (module_library_dirs, each step's files) were
        # relative to the original file, not to the run; the original is named in the result.
        result_path = os.path.join(run_dir, "workflow_result.json")
        original = None
        if os.path.isfile(result_path):
            try:
                with open(result_path) as fh:
                    original = json.load(fh).get("workflow_file")
            except (OSError, ValueError):
                original = None
        source = original if original and os.path.isfile(original) else snapshot
        return self.load(source, run_dir, module_library_dirs)

    @property
    def loaded(self) -> bool:
        return self.path is not None

    def describe(self) -> dict:
        """Everything the workflow bar shows: the file, its plan, each step's state."""
        # read once: Close workflow (reset) may clear them while this runs
        with self._lock:
            path, output_dir, libs = self.path, self.output_dir, self.module_library_dirs
        if path is None:
            return {"loaded": False}
        out: dict = {
            "loaded": True,
            "path": path,
            "output_dir": output_dir,
            "module_library_dirs": libs,
        }
        # an edit of a step's file writes it into the workflow's folder: rechecked each time
        folder = os.path.dirname(path)
        missing = [f for f in self.upload_missing if not os.path.exists(os.path.join(folder, f))]
        hint = upload_hint(missing, self.upload_libraries)
        if hint:
            out["upload_hint"] = hint
        try:
            with open(path) as fh:
                out["workflow"] = json.load(fh)
        except (OSError, ValueError) as exc:
            out["error"] = f"cannot read {path}: {exc}"
            return out
        # the chart as the user arranged it, and what an arrow can be (CA's rules), whether or not CA can plan it
        import workflow_layout  # noqa: PLC0415

        out["layout"] = workflow_layout.read(path)
        try:
            out["link_kinds"] = workflow_layout.link_kinds()
        except (ImportError, AttributeError):
            out["link_kinds"] = {}
        out["fixed_parameters"] = workflow_layout.fixed_parameters_supported()
        out["fixed_all"] = workflow_layout.fixed_all_supported()
        out["step_kinds"] = workflow_layout.step_kinds()
        out["manual_reduction"] = workflow_layout.manual_reduction_supported()
        if out["workflow"].get("steps") == []:
            # a new workflow with only boxes on its chart (#512): nothing for CA to plan or
            # run until a run or a form makes its first step
            out["empty"] = True
            out["problems"] = []
            return out
        try:
            # CA's warnings about the workflow itself (two steps calibrating one parameter of
            # the target, the later replacing the earlier) are shown as problems in the view
            with _ca_warnings("always") as caught:
                out["plan"] = _ca_call("plan_workflow", path, libs)
            problems = [str(w.message) for w in caught if issubclass(w.category, UserWarning)]
            # two steps giving one parameter to the target, neither taking from the other: CA
            # runs one step of it (with a warning) and refuses a run that merges the target
            # until a combine step joins them (CA #685), so the view says so before then
            overlap = (out["plan"] or {}).get("target_overlap")
            if overlap and not any(overlap in p or p in overlap for p in problems):
                problems.append(overlap)
            out["problems"] = list(dict.fromkeys(problems))
        except WorkflowError as exc:
            # A workflow whose library is not configured still shows what it
            # says; it just cannot be resolved or run until the library is set.
            out["plan_error"] = str(exc)
            return out
        if output_dir and os.path.isdir(output_dir):
            try:
                out["status"] = _ca_call("workflow_status", path, output_dir, libs)
                # how long each done step took, and which input a combine step chose, for
                # the Workflow view's boxes (CA's status has the cost and when it finished;
                # its step_result has the rest)
                for step_id, row in (out["status"].get("steps") or {}).items():
                    if isinstance(row, dict) and row.get("status") == "done":
                        step_dir = os.path.join(output_dir, step_id)
                        result = ca_run_history.step_result(step_dir) or {}
                        row.setdefault("duration_s", result.get("duration_s"))
                        if result.get("chosen_from"):
                            row.setdefault("chosen_from", result["chosen_from"])
                        # a figure step's files, relative to its step dir (figure_path)
                        if result.get("kind") == "figure":
                            row["figures"] = ca_run_history.step_figures(step_dir)
                self._merge_step_status(out["status"], output_dir)
            except WorkflowError as exc:
                out["status_error"] = str(exc)
            # what of the run's provenance CA has written: {svg, graph} -> its mtime (ns)
            out["provenance"] = {key: os.stat(file).st_mtime_ns for key in PROVENANCE_FILES
                                 if (file := _provenance_file(output_dir, key))}
        # where the model's values come from, for the Workflow view's chart: every value of the
        # target by its origin, from CA's plan, before any run; else (a libcuflynx whose plan
        # has no target_values) as CA's provenance graph of the run boxes them
        import workflow_edges  # noqa: PLC0415

        out["value_origins"] = (workflow_edges.parameter_origins(out["plan"],
                                                                 out["workflow"].get("steps"))
                                or workflow_edges.value_origins(_provenance_file(output_dir, "graph")))
        if (out["value_origins"] or {}).get("editable"):
            # what an origin can be, for the box's form (libcuflynx's parameters_file.ORIGINS)
            out["value_origins"]["origins"] = list(ca_import("utilities.parameters_file").ORIGINS)
        parameter_set = model_parameter_set(path)
        if parameter_set:
            out["parameter_set"] = parameter_set
        job = self._job
        if job is not None:
            with job.lock:
                out["job"] = {"job_id": job.id, "state": job.state,
                              "current_step": job.current_step,
                              "step_states": dict(job.step_states), "error": job.error,
                              "step_errors": dict(job.step_errors),
                              "step_warnings": self.step_warnings(job),
                              "unset_parameters": job.unset_parameters}
        return out

    def _merge_step_status(self, status: dict, output_dir: str | None) -> None:
        """The last run's failures (:data:`STEP_STATUS_FILE`) on CA's status rows, so they
        outlive the job: a step CA has no result for shows ``failed`` (or ``cancelled``),
        and each carries its ``error`` and solver ``warning``."""
        saved = self._read_step_status(output_dir)
        rows = status.get("steps")
        if not saved or not isinstance(rows, dict):
            return
        states = saved.get("step_states") or {}
        errors = saved.get("step_errors") or {}
        warns = saved.get("step_warnings") or {}
        failed_at = saved.get("failed_at") or {}
        for step, row in rows.items():
            if not isinstance(row, dict):
                continue
            if step in states and (row.get("status") != "done" or self._failed_run_wrote(
                    output_dir, step, failed_at.get(step))):
                row["status"] = states[step]
            if step in errors:
                row["error"] = errors[step]
            if step in warns:
                row["warning"] = warns[step]

    @staticmethod
    def _failed_run_wrote(output_dir: str | None, step: str, since: float | None) -> bool:
        """Whether the result CA has for ``step`` is the run's that failed it (started at
        ``since``) rather than an earlier run's: one copy of the runner can finish a step
        the run failed, as several singletons racing on it do. Then it is not done."""
        if not output_dir or since is None:
            return False
        try:
            written = os.path.getmtime(
                os.path.join(output_dir, step, ca_run_history.STEP_RESULT_FILE))
        except OSError:
            return False
        return written >= since - 1

    def module_view(self, model: dict) -> str:
        """The tab of a library module no step uses yet (a box for a new step on it), which
        :meth:`view` builds alone: its name, ``module-<type>-<version>-<parameterisation>``."""
        if not isinstance(model, dict) or not all(isinstance(model.get(k), str) and model[k]
                                                  for k in MODULE_KEYS):
            raise WorkflowError("a module's tab needs its module_type, version and parameterisation")
        spec = {key: model[key] for key in MODULE_KEYS}
        name = MODULE_VIEW_PREFIX + "-".join(
            "".join(c if c.isalnum() or c in "._" else "_" for c in spec[key]) for key in MODULE_KEYS)
        with self._lock:
            self.module_views[name] = spec
        return name

    def _module_model(self, view: str, model: dict, work_dir: str) -> dict:
        """A library module's tab: the module alone, generated as CA generates a step's library
        model, with the workflow's libraries and settings, and no obs_data or params_for_id."""
        with _ca_warnings("ignore"):
            resolved = _ca_call("resolve_workflow",
                                _ca_call("load_workflow", self.path, self.module_library_dirs))
        settings = self._read_raw().get("settings") or {}
        library_inputs = {**dict(resolved.library_inputs), "validate_generated_model": False}
        extra = {key: settings[key] for key in ("model_type", "solver") if settings.get(key)}
        generated = _ca_call("generate_model", ca_workflow("Target")(**model),
                             os.path.join(work_dir, view), view,
                             library_inputs=library_inputs, **extra)
        return {"view": view, "kind": "module", "model": dict(model), "step_id": None,
                "place": None, "model_path": generated["model_path"],
                "flat_model_path": generated.get("flat_model_path"),
                "parameters_path": generated.get("parameters_path"),
                "obs_data_path": None, "params_for_id_path": None, "fixed": [],
                "calibrated": [], "waiting_for": [], "stale": [], "result": None,
                "param_id_output_dir": None}

    def view(self, view: str, work_dir: str) -> dict:
        """The model, obs_data and params_for_id one tab shows (CA's workflow_model), or a
        library module's alone (:meth:`module_view`)."""
        if not self.loaded:
            raise WorkflowError("no workflow is open")
        if not self.output_dir:
            raise WorkflowError("the workflow has no run directory; set a working dir")
        with self._lock:
            module = self.module_views.get(view)
        if module:
            return self._module_model(view, module, work_dir)
        # a tab's model needs no trial run: the live simulation compiles it straight after,
        # so CA's validation compile (seconds) is skipped where CA can (CA #693)
        extra = {"validate": False} if _takes(ca_workflow("workflow_model"), "validate") else {}
        return _ca_call("workflow_model", self.path, view, output_dir=self.output_dir,
                        work_dir=work_dir, module_library_dirs=self.module_library_dirs,
                        **extra)

    def provenance_path(self, key: str) -> str | None:
        """The run directory's provenance diagram (``svg``) or graph (``graph``), or None
        when CA has not written it (no run yet, or no workflow open)."""
        return _provenance_file(self.output_dir, key)

    def figure_path(self, step_id: str, name: str) -> str | None:
        """A file the figure step ``step_id`` of the open run drew, by the name describe lists
        under its ``figures``, or None. Only those files: the name is never joined to a path
        on its own."""
        if not self.output_dir or not step_id or os.path.basename(step_id) != step_id:
            return None
        step_dir = os.path.join(self.output_dir, step_id)
        if name not in ca_run_history.step_figures(step_dir):
            return None
        return os.path.join(step_dir, *name.split("/"))

    def preview_figure(self, script: str, function: str, inputs: dict,
                       python: str | None = None, timeout: float = 300) -> list[str]:
        """Draw ``function`` of the figure script ``script`` (absolute) from the open run, as a
        figure step would (``workflow_runner.preview_figure``, in the interpreter runs use),
        into a temp folder that replaces the previous Plot's; the names of the files drawn,
        served by ``preview_path``. ``inputs``: ``{parameter: {kind, step}}``."""
        if not self.loaded:
            raise WorkflowError("no workflow is open")
        if not self.output_dir or not os.path.isdir(self.output_dir):
            raise WorkflowError("the workflow has not run yet: run the steps the figure reads, "
                                "then plot")
        from workflow_runner import FAIL_MARKER, FIGURE_MARKER  # noqa: PLC0415

        folder = tempfile.TemporaryDirectory(prefix="cuflynx_figure_preview_",
                                             ignore_cleanup_errors=True)
        out_dir = folder.name
        python = python or calibration.python
        config = {"figure": {"script": script, "function": function, "inputs": inputs,
                             "run_dir": self.output_dir, "out_dir": out_dir}}
        config_path = write_run_config(config, "figure_preview_config.json")
        try:
            done = subprocess.run(
                runner_command(python, self.runner_path, config_path),
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                env=runner_launch_env(python), cwd=self.output_dir, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            folder.cleanup()
            raise WorkflowError(f"the figure took longer than {timeout:.0f} s") from exc
        finally:
            clear_run_config(config_path)
        lines = done.stdout.splitlines()
        drawn = next((json.loads(line[len(FIGURE_MARKER):]) for line in lines
                      if line.startswith(FIGURE_MARKER)), None)
        if drawn is None:
            folder.cleanup()
            reason = next((line[len(FAIL_MARKER):].strip() for line in lines
                           if line.startswith(FAIL_MARKER)), "")
            raise WorkflowError(reason or "\n".join(lines[-15:])
                                or f"the figure script exited with code {done.returncode}")
        self.drop_preview()
        self._preview_dir = folder
        self._preview_run = os.path.abspath(config["figure"]["run_dir"])
        self.preview_files = {os.path.relpath(p, out_dir).replace(os.sep, "/"): p for p in drawn}
        return list(self.preview_files)

    def drop_preview(self) -> None:
        """Remove the last Plot's files."""
        folder, self._preview_dir = self._preview_dir, None
        self.preview_files = {}
        if folder:
            folder.cleanup()

    def preview_path(self, name: str) -> str | None:
        """A file the last Plot drew, by the name ``preview_figure`` returned, or None."""
        return self.preview_files.get(name)

    def pack(self, dest_dir: str) -> dict[str, bytes]:
        """The open workflow as CA packs it: ``{path in the pack: bytes}``, inputs only."""
        if not self.loaded:
            raise WorkflowError("no workflow is open")
        packed = _ca_call("pack_workflow", self.path, dest_dir,
                          module_library_dirs=self.module_library_dirs)
        files = {}
        for relative in packed["files"]:
            with open(os.path.join(dest_dir, relative), "rb") as fh:
                files[relative.replace(os.sep, "/")] = fh.read()
        return files

    def target_model(self, work_dir: str) -> dict:
        """The target as the workflow names it, with no calibrated value (no results)."""
        if not self.loaded:
            raise WorkflowError("no workflow is open")
        return _ca_call("workflow_model", self.path, TARGET_VIEW,
                        output_dir=os.path.join(work_dir, "no_run"),
                        work_dir=os.path.join(work_dir, "model"),
                        module_library_dirs=self.module_library_dirs)

    def sent_parameters(self, returned: dict[str, bytes] | None, work_dir: str,
                        ) -> dict[str, list[str]]:
        """The target's parameters as PhLynx is given them (``workflow_origin.parameter_values``):
        those of the ``returned`` files (:meth:`calibrated_target`), which hold every one, else
        the target's own completed with its modules' defaults, as PhLynx completes them (its
        own alone when it leaves a parameter without a value). {} for a target that is not a
        module array and its parameters."""
        from workflow_origin import parameter_values  # noqa: PLC0415

        target = self._read_raw().get("target")
        own = target.get("parameters") if isinstance(target, dict) else None
        if not isinstance(own, str):
            return {}
        try:
            if returned:
                name = list(returned)[1]   # calibrated_target's order
                os.makedirs(work_dir, exist_ok=True)
                path = os.path.join(work_dir, name)
                with open(path, "wb") as fh:
                    fh.write(returned[name])
                return parameter_values(path)
            values = parameter_values(self._resolve(own))
        except (OSError, ValueError):
            return {}
        try:
            generated = self.target_model(work_dir).get("parameters_path")
            return {**(parameter_values(generated) if generated else {}), **values}
        except (OSError, ValueError):   # a WorkflowError is a ValueError
            return values

    def target_modules(self) -> list[dict]:
        """Each module version the open workflow's module-array target uses, once for each
        parameterisation it has (its default first), as the model of a step that analyses it
        alone (#632): ``{model: {module_type, version, parameterisation}, instances}``, in the
        order the target first uses them. None for any other target; a supermodule's
        submodules are not listed."""
        with self._lock:
            path, libs = self.path, self.module_library_dirs
        if path is None:
            raise WorkflowError("no workflow is open")
        # the view shows CA's warnings about the workflow already (describe's problems)
        with _ca_warnings("ignore"):
            resolved = _ca_call("resolve_workflow", _ca_call("load_workflow", path, libs))
        if getattr(resolved.target, "kind", None) != "array":
            return []
        available = ca_from("utilities.parameterisations", "available_parameterisations")
        instances: dict[tuple, list[str]] = {}
        for record in resolved.target.records:
            instances.setdefault((record["module_type"], record["module_subtype"]), []
                                 ).append(record["name"])
        out = []
        for (module_type, version), names in instances.items():
            entry = (resolved.components or {}).get((module_type, version))
            if not entry or not entry.get("config_path"):
                continue
            default = entry.get("default_parameterisation")
            found = available(entry["config_path"])
            for name in [default] * (default in found) + [n for n in found if n != default]:
                out.append({"model": {"module_type": module_type, "version": version,
                                      "parameterisation": name},
                            "instances": names})
        return out

    # -- a step's inputs -----------------------------------------------------

    def _step(self, raw: dict, step_id: str, role: str) -> dict:
        if role not in STEP_INPUTS:
            raise WorkflowError(f"a step's input is obs_data or params_for_id, not {role!r}")
        step = raw_step(raw, step_id)
        if step is None:
            raise WorkflowError(f'the workflow has no step "{step_id}"')
        if step.get("kind") == "reduction":
            raise WorkflowError(f'step "{step_id}" is a reduction, which takes no {role}')
        if role == "params_for_id" and step.get("params_for_id_from"):
            raise WorkflowError(f'step "{step_id}" fits what step "{step["params_for_id_from"]}" '
                                f'kept, so it takes no params_for_id of its own')
        return step

    def _read_raw(self) -> dict:
        if not self.loaded:
            raise WorkflowError("no workflow is open")
        with open(self.path) as fh:
            return json.load(fh)

    def _resolve(self, path: str) -> str:
        """A path the workflow file names, relative to it; normalised, as a workflow file
        writes ``/`` on every OS."""
        if not os.path.isabs(path):
            path = os.path.join(os.path.dirname(self.path), path)
        return os.path.normpath(path)

    def step_input(self, step_id: str, role: str) -> dict:
        """A step's obs_data or params_for_id as the workflow names it: ``{path, content}``,
        both None when it names none. A selection step's file names the target's instances."""
        step = self._step(self._read_raw(), step_id, role)
        named = step.get(role)
        if not isinstance(named, str) or not named:
            return {"path": None, "content": None}
        path = self._resolve(named)
        try:
            with open(path, encoding="utf-8") as fh:
                return {"path": path, "content": fh.read()}
        except OSError as exc:
            raise WorkflowError(f'step "{step_id}": cannot read its {role} {path}: {exc}') from exc

    def step(self, step_id: str) -> dict:
        """The step ``step_id`` (or ``step/part``) as the workflow file has it."""
        step = raw_step(self._read_raw(), step_id)
        if step is None:
            raise WorkflowError(f'the workflow has no step "{step_id}"')
        return step

    def step_input_paths(self, step_id: str) -> dict:
        """``{obs_data_path, params_for_id_path}`` the step names, resolved; None for one it
        names none of (a step that fits what another kept names no params_for_id). What a step
        run on the target is opened with: the target's model and these (``view``'s keys)."""
        step = self.step(step_id)
        return {f"{role}_path": self._resolve(step[role])
                if isinstance(step.get(role), str) and step[role] else None
                for role in STEP_INPUTS}

    def input_paths(self, view: str) -> list:
        """The obs_data and params_for_id files a tab may show (None for one a step names none
        of): the step's, or every step's for the target, which shows those of a step on it."""
        steps = ([s["id"] for s in self._read_raw().get("steps") or [] if s.get("id")]
                 if view == "target" else [view])
        return [path for step in steps for path in self.step_input_paths(step).values()]

    def step_settings(self, view: str) -> dict:
        """The settings a tab's runs use: the workflow's with the step's on top, one level
        of dict merge (CA's ``step_settings``), and a shared fit part's (``step/part``) over its
        step's; the workflow's alone for the target. Paths as the file writes them."""
        raw = self._read_raw()
        settings = copy.deepcopy(raw.get("settings") or {})
        step_id, _, part = view.partition("/")
        for step in (raw_step(raw, step_id), raw_step(raw, view) if part else None):
            for key, value in ((step or {}).get("settings") or {}).items():
                if isinstance(value, dict) and isinstance(settings.get(key), dict):
                    settings[key] = {**settings[key], **value}
                else:
                    settings[key] = value
        return settings

    def func_paths(self, view: str) -> dict[str, str]:
        """``{kind: path}`` of the user func files a tab's runs use
        (``<kind>_funcs_external_path`` in :meth:`step_settings`), resolved. Kinds as in
        ``user_funcs`` (``operation``, ``cost``, ``modifier``)."""
        settings = self.step_settings(view)
        return {kind: self._resolve(settings[f"{kind}_funcs_external_path"])
                for kind in FUNC_KINDS
                if isinstance(settings.get(f"{kind}_funcs_external_path"), str)
                and settings[f"{kind}_funcs_external_path"]}

    def write_step_input(self, step_id: str, role: str, content: str) -> str:
        """Write a step's obs_data or params_for_id, and return its path.

        The file the step names is overwritten when it is the step's own: beside the workflow
        and named by no other step. CA then marks the step and every step after it stale. A
        step naming none, or one naming a file it shares (with another step, or a stored
        version of the study's inputs under ``inputs/``), gets ``<step>_obs_data.json`` (or
        ``<step>_params_for_id.json``) beside the workflow file, which the workflow file then
        names: the other steps keep theirs. A params_for_id CSV is converted to the JSON CA reads (``cuflynx-upgrade
        params-for-id``'s form), and a step that names a CSV is pointed at a new ``.json``.

        A workflow opened from a version stored in a working dir is edited as ``_edit`` says.
        """
        if self.busy:
            raise RuntimeError("a workflow is running; its inputs change after it")
        return self._edit(lambda: self._write_step_input(step_id, role, content))

    def _edit(self, write) -> str:
        """Run ``write()``, which writes a file of the workflow and returns its path. A workflow
        opened from a version stored in a working dir (``inputs/workflows/<wf>/<stamp>/``) is
        not written in place: its folder is copied, ``write`` runs on the copy (``self.path``
        names the copy meanwhile), the copy is stored as a new version (``working_dir.store``)
        and the workflow opened from there. Returns where the written file then is."""
        stored = working_dir.stored_version(self.path)
        if stored is None:
            return write()
        root, kind, folder = stored
        original = self.path
        relative = os.path.relpath(os.path.realpath(original), folder)
        scratch = tempfile.mkdtemp(prefix="cuflynx_workflow_")
        try:
            shutil.copytree(folder, scratch, dirs_exist_ok=True)
            self.path = os.path.join(scratch, relative)
            self._edit_root = scratch
            written = write()
            self.path = str(working_dir.store(root, kind, scratch, relative))
        except BaseException:
            self.path = original
            raise
        finally:
            self._edit_root = None
            shutil.rmtree(scratch, ignore_errors=True)
        if not working_dir.is_inside(scratch, written):
            return written                  # a file outside the workflow's folder
        new_folder = Path(self.path)
        for _ in Path(relative).parts:
            new_folder = new_folder.parent
        return str(new_folder / os.path.relpath(written, scratch))

    def set_value_origin(self, name: str, origin: str | None, data_reference: str = "",
                         reason: str = "", value: float | None = None) -> str:
        """Record where the target's value ``name`` comes from in the target's parameters file
        (the one CA's ``plan_workflow`` names): its ``origin`` (one of libcuflynx's
        ``parameters_file.ORIGINS``; empty removes it: "origin not recorded"), its
        ``data_reference`` and its ``reason``. A value the file does not set yet (a CellML
        model's constant) is added with the value and units the model gives it. A value given
        an origin other than ``derived`` loses its ``derivation`` (libcuflynx's schema). The next
        ``describe`` puts the value in its origin's box. ``value``: the value itself, set by
        hand or measured (else the one the file or model has). A CellML target with no
        parameters file is given one first (:meth:`_give_target_parameters`). Returns the
        file's path."""
        return self.set_value_origins([name], origin, data_reference, reason, value)

    def set_value_origins(self, names, origin: str | None, data_reference: str = "",
                          reason: str = "", value: float | None = None) -> str:
        """:meth:`set_value_origin` for each of the target's values ``names`` as one edit
        (#554): CA plans the workflow once, and the parameters file is written once, only when
        every value is accepted (an error names its value). Returns the file's path."""
        if self.busy:
            raise RuntimeError("a workflow is running; its inputs change after it")
        return self._edit(lambda: self._write_value_origins(list(names), origin or None,
                                                            data_reference, reason, value))

    def python_derivation(self, name: str) -> dict | None:
        """The target's own Python derivation ``name``, for its form
        (``workflow_derivations.read``); None for a CellML or a module library's one."""
        _, _, path, _, _ = self._target_parameters(give=False)
        return self._derivations(workflow_derivations.read, path, name) if path else None

    def set_python_derivation(self, output: str, derivation: dict) -> str:
        """Set the target's value ``output`` by the Python derivation ``derivation`` (the
        form's; ``workflow_derivations.write``), written beside the target's parameters file.
        Returns the derivations file's path."""
        if self.busy:
            raise RuntimeError("a workflow is running; its inputs change after it")

        def write():
            _, plan, path, kind, row = self._target_parameters(output)
            names = {v.get("name") for v in plan.get("target_values") or []}
            return self._derivations(workflow_derivations.write, path, kind, row, derivation,
                                     names)
        return self._edit(write)

    def remove_python_derivation(self, name: str) -> str:
        """Remove the target's own Python derivation ``name`` (``workflow_derivations.remove``):
        the values it set keep their value, with no origin recorded."""
        if self.busy:
            raise RuntimeError("a workflow is running; its inputs change after it")

        def write():
            _, _, path, kind, _ = self._target_parameters()
            return self._derivations(workflow_derivations.remove, path, kind, name)
        return self._edit(write)

    @staticmethod
    def _derivations(fn, *args):
        try:
            return fn(*args)
        except workflow_derivations.DerivationsUnavailable as exc:
            raise WorkflowUnavailable(str(exc)) from exc
        except workflow_derivations.DerivationEditError as exc:
            raise WorkflowError(str(exc)) from exc

    #: Where a CellML target's own parameters file goes, relative to the workflow file.
    TARGET_PARAMETERS = "data/target_parameters.json"

    def _give_target_parameters(self) -> str:
        """Give a CellML target with no parameters file one (:data:`TARGET_PARAMETERS`, empty:
        the model's own values until one is recorded), so its values' origins, and values set
        by hand, have somewhere to go (#517). CA needs every step on that CellML to name the
        same file, so each one does too. Returns the file's path."""
        import workflow_layout  # noqa: PLC0415

        pf = ca_import("utilities.parameters_file")
        folder = os.path.dirname(os.path.abspath(self.path))
        path = os.path.join(folder, *self.TARGET_PARAMETERS.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if not os.path.isfile(path):
            pf.write_parameters_file(path, pf.new_document())
        with open(self.path, encoding="utf-8-sig") as fh:
            raw = json.load(fh)
        target = raw.get("target") or {}
        cellml = target.get("cellml_model_path")

        def same_file(model):
            return (isinstance(model, dict) and isinstance(model.get("cellml_model_path"), str)
                    and not model.get("parameters")
                    and os.path.normpath(os.path.join(folder, model["cellml_model_path"]))
                    == os.path.normpath(os.path.join(folder, cellml)))

        raw["target"] = {**target, "parameters": self.TARGET_PARAMETERS}
        for step in raw.get("steps") or []:
            if same_file(step.get("model")):
                step["model"] = {**step["model"], "parameters": self.TARGET_PARAMETERS}
        if raw.get("steps"):
            workflow_layout._write_checked(self.path, raw)
        else:
            # a new workflow with no step yet (#512): nothing for CA to check until it has one
            with open(self.path, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(raw, indent=2) + "\n")
        return path

    def _target_parameters(self, name: str | None = None, give: bool = True):
        """The target's parameters file, for an edit: ``(pf, plan, path, kind, row)`` with
        libcuflynx's parameters_file, CA's plan, the file's path, its kind (MODEL or MODULE)
        and the plan's ``target_values`` row ``name`` (None without ``name``). A CellML target
        with no file is given one (``give``; else ``path`` is None). Refused for an external
        Python target and a version stored in a working dir."""
        ensure_ca_path()
        try:
            pf = ca_import("utilities.parameters_file")
        except CaImportError as exc:
            raise WorkflowUnavailable(NEEDS_CA) from exc
        plan = _ca_call("plan_workflow", self.path, self.module_library_dirs)
        row = None
        if name is not None:
            row = next((v for v in plan.get("target_values") or [] if v.get("name") == name),
                       None)
            if row is None:
                raise WorkflowError(f'the target has no parameter "{name}"')
        path = plan.get("target_parameters")
        target = plan.get("target") or {}
        kind = pf.MODULE if "module_type" in target else pf.MODEL
        if not path and target.get("cellml_model_path"):
            if not give:
                return pf, plan, None, kind, row
            path = self._give_target_parameters()
        if not path:
            raise WorkflowError(
                "the target is an external Python model: its values are its class defaults, "
                "with no parameters file to record their origins in"
                if target.get("external_model_path") else
                'the target names no parameters file to record origins in: give its model one '
                '("parameters" beside "cellml_model_path" in the workflow file)')
        if working_dir.stored_version(path) is not None:
            raise WorkflowError(
                f"{path} is a version stored in a working dir, which is never rewritten: store "
                "an edited copy as a new version and point the workflow at that")
        return pf, plan, path, kind, row

    def _write_value_origins(self, names, origin, data_reference, reason, value=None) -> str:
        pf, plan, path, kind, _ = self._target_parameters()
        if origin is not None and origin not in pf.ORIGINS:
            raise WorkflowError(f'"{origin}" is not an origin: one of {", ".join(pf.ORIGINS)}')
        rows = {v.get("name"): v for v in plan.get("target_values") or []}
        doc = pf.read_parameters_file(path, kind=kind) if os.path.isfile(path) else pf.new_document()
        for name in names:
            row = rows.get(name)
            if row is None:
                raise WorkflowError(f'the target has no parameter "{name}"')
            where = pf.name_path(name, kind)
            leaf = dict(pf.get_leaf(doc, where) or {
                "value": row.get("value"), "units": row.get("units") or "", "data_reference": ""})
            leaf["data_reference"] = str(data_reference or "").strip()
            if value is not None:
                try:
                    leaf["value"] = str(float(value))
                except (TypeError, ValueError) as exc:
                    raise WorkflowError(f"{name}: {value!r} is not a number") from exc
            if leaf.get("value") is None:
                # a derivation's obs_data input: each step's obs_data gives its value until the
                # parameters file has one of its own
                raise WorkflowError(f"{name}: each step's obs_data gives its value; give it a "
                                    "value to set it by hand")
            for key, text in (("origin", origin), ("reason", str(reason or "").strip())):
                if text:
                    leaf[key] = text
                else:
                    leaf.pop(key, None)
            if origin != pf.DERIVED:
                # a value a derivation calculates has origin derived (libcuflynx's schema): one
                # set another way no longer names the derivation
                leaf.pop(pf.DERIVATION, None)
                leaf.pop(pf.FIXED_CONSTANTS, None)
            pf.set_leaf(doc, where, leaf)
        pf.write_parameters_file(path, doc)
        return path

    def _write_step_input(self, step_id: str, role: str, content: str) -> str:
        if role == "obs_data":
            try:
                json.loads(content)
            except ValueError as exc:
                raise WorkflowError(f"the obs_data is not JSON: {exc}") from exc
        raw = self._read_raw()
        step = self._step(raw, step_id, role)
        if role == "params_for_id":
            content = _params_for_id_json(content)
        path, new = self._step_input_file(raw, step, step_id, role)
        if new:
            named = step.get(role)
            if self._edit_root and named and not working_dir.is_inside(
                    self._edit_root, self._resolve(named)):
                self.upload_missing = [f for f in self.upload_missing
                                       if os.path.normpath(f) != os.path.normpath(named)]
            step[role] = new
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(content)
        if new:
            with open(self.path, "w") as fh:
                json.dump(raw, fh, indent=2)
                fh.write("\n")
        return path

    def step_input_save(self, step_id: str, role: str) -> dict:
        """What :meth:`write_step_input` would do: ``{path, mode}``. ``mode`` is ``overwrite``
        (the step's own file ``path``), ``new`` (a new file ``path``, which the step then
        names) or ``version`` (a new version of a workflow stored in a working dir)."""
        raw = self._read_raw()
        path, new = self._step_input_file(raw, self._step(raw, step_id, role), step_id, role)
        stored = working_dir.stored_version(self.path)
        if stored and not working_dir.one_copy(stored[0]):
            return {"path": path, "mode": "version"}
        return {"path": path, "mode": "new" if new else "overwrite"}

    def _step_input_file(self, raw: dict, step: dict, step_id: str, role: str,
                         ) -> tuple[str, str | None]:
        """``(path, new)``: the file an edit of the step's ``role`` input is written to, and the
        name the step is to give it when that is a new file (None: its own, overwritten)."""
        named = step.get(role)
        path = first = None
        if isinstance(named, str) and named and (
                role != "params_for_id" or named.lower().endswith(".json")):
            path = self._resolve(named)
            if self._edit_root and not working_dir.is_inside(self._edit_root, path):
                # a stored version keeps only its own folder: a file it names outside it (an
                # uploaded workflow's "../" path) is written beside the workflow instead
                path, first = None, os.path.basename(named)
        elif isinstance(named, str) and named:
            first = os.path.splitext(named)[0] + ".json"    # a CSV's .json beside the CSV
        if path is not None and not self._owns(raw, step, path):
            # a file other steps (or the study's stored inputs) read too: the step gets one of
            # its own, so an edit for it is not theirs
            path, first = None, None
        if path is not None:
            return path, None
        # a new file; one already there is never taken over
        first = first or f"{step_id}{STEP_INPUTS[role]}"
        name, n = first, 2
        while os.path.exists(self._resolve(name)):
            stem, ext = os.path.splitext(first)
            name, n = f"{stem}_{n}{ext}", n + 1
        return self._resolve(name), name

    def _owns(self, raw: dict, step: dict, path: str) -> bool:
        """Whether ``path`` (a file ``step``, one of ``raw``'s steps or parts, names) is its own
        to overwrite: inside the workflow's folder, and named by no other step or part of a
        shared fit for any input."""
        folder = os.path.dirname(os.path.abspath(self.path))
        if not working_dir.is_inside(folder, path):
            return False
        mine = os.path.normcase(os.path.realpath(path))
        steps = raw.get("steps") or []
        parts = [p for s in steps for p in s.get("parts") or [] if isinstance(p, dict)]
        for other in steps + parts:
            if other is step:
                continue
            for key in STEP_INPUTS:
                named = other.get(key)
                if isinstance(named, str) and named and \
                        os.path.normcase(os.path.realpath(self._resolve(named))) == mine:
                    return False
        return True

    def calibrated_target(self, dest_dir: str, values: dict[str, float] | None = None,
                          ) -> tuple[dict[str, bytes], list[str]]:
        """What a completed workflow sends back to PhLynx: the target's module array, its
        parameters file (nested JSON) and that file as PhLynx's parameters CSV, by their file
        names, in that order. The values are the run's merged ones (CA's ``write_calibrated_parameters_to``)
        with ``values`` (the tab's qnames) set over them (:func:`set_parameter_values`, whose
        unmatched qnames come second). WorkflowError when the target is not a module array,
        or a step has no current result."""
        # CA's reading of the target: a bare module-array path names its parameters file too
        target = _ca_call("plan_workflow", self.path, self.module_library_dirs).get("target") or {}
        if isinstance(target.get("external_model_path"), str):
            model = ca_workflow("ExternalModel")(target["external_model_path"])
            raise WorkflowError(
                "the target is an external Python model, which PhLynx does not build: a "
                "complete run writes its merged values as "
                f"{model.prefix}_calibrated_parameters.json beside it")
        if not (isinstance(target.get("module_array"), str) and isinstance(target.get("parameters"), str)):
            raise WorkflowError("the target is not a module array, so there is none to send back")
        if not self.output_dir:
            raise WorkflowError("the workflow has no run directory")
        array = self._resolve(target["module_array"])
        params = os.path.join(dest_dir, os.path.basename(target["parameters"]))
        _ca_call("write_calibrated_parameters_to", self.path, self.output_dir, params,
                 module_library_dirs=self.module_library_dirs)
        unmatched = set_parameter_values(params, values or {})
        files = {}
        for path in (array, params):
            with open(path, "rb") as fh:
                files[os.path.basename(path)] = fh.read()
        name, csv_text = phlynx_parameters_csv(params)
        files[name] = csv_text.encode("utf-8")
        return files, unmatched

    def write_parameter_set(self, replace: bool = False) -> dict:
        """Write the run as the model's parameter set the workflow belongs to
        (:func:`model_parameter_set`), with its calibration record (libcuflynx's ``write_default_set``);
        returns the workflow described again. WorkflowError when the workflow is in no such folder,
        or the run is not complete and current (CA's reason); ParameterSetExists when the set's
        files exist and ``replace`` is not given."""
        if self.busy:
            raise RuntimeError("a workflow is running; write its result once it has finished")
        with self._lock:
            path, output_dir, libs = self.path, self.output_dir, self.module_library_dirs
        if path is None:
            raise WorkflowError("no workflow is open")
        parameter_set = model_parameter_set(path)
        if parameter_set is None:
            raise WorkflowError(
                f"the workflow is not in a model's {PARAMETER_SETS}/<set>/ folder, or libcuflynx "
                "has no default-set writer")
        if not output_dir:
            raise WorkflowError("the workflow has no run directory")
        if parameter_set["replaces"] and not replace:
            raise ParameterSetExists(
                "saving replaces " + " and ".join(os.path.basename(p) for p in parameter_set["replaces"])
                + "; save again with replace to confirm")
        try:
            _ca_call("write_default_set", path, output_dir, parameter_set["parameterisation"],
                     module_library_dirs=libs)
        except OSError as exc:      # a file that cannot be read or written: libcuflynx names it
            raise WorkflowError(os_error_message(exc)) from exc
        return self.describe()

    # -- running -------------------------------------------------------------

    def build_command(self, config: dict, config_path: str) -> list[str]:
        python = config.get("python") or calibration.python
        base = runner_command(python, self.runner_path, config_path)
        num_cores = int(config.get("num_cores", 1) or 1)
        if num_cores > 1:
            mpiexec = resolve_mpiexec(python)
            if mpiexec is None:
                _warn_no_mpiexec(num_cores, python)
                return base
            return [mpiexec, "-n", str(num_cores), *base]
        return base

    def start(self, from_step: str | None = None, only: str | None = None,
              num_cores: int = 1, python: str | None = None,
              write_calibrated: bool = False, to_step: str | None = None,
              stale_only: bool = False) -> str:
        """Run the open workflow: all of it, ``from_step`` and every step after it, ``only``
        that step, or ``to_step`` and every step it takes from (each alone, in CA's order).
        ``stale_only``: all of it but the steps already run and still current (Run what's
        left)."""
        if len([s for s in (from_step, only, to_step, stale_only) if s]) > 1:
            raise WorkflowError("give one of from_step, only, to_step and stale_only")
        asked = run_requests.now()
        with self._lock:
            if not self.loaded:
                raise WorkflowError("no workflow is open")
            if not self.output_dir:
                raise WorkflowError("the workflow has no run directory; set a working dir")
            if self.busy:
                raise RuntimeError("a workflow is already running" if self._job.state == "running"
                                   else "the cancelled run is still stopping; run again in a "
                                        "moment")
            if calibration.busy:
                raise RuntimeError("a calibration is running; a workflow runs after it")
            panel_step = _panel_study_step()
            if panel_step:
                raise RuntimeError(f"step {panel_step} of the study workflow is running from its "
                                   f"tab; a workflow runs after it")
            run_steps = self._steps_up_to(to_step) if to_step else None
            config = {
                "workflow": self.path, "output_dir": self.output_dir, "run_steps": run_steps,
                "module_library_dirs": self.module_library_dirs,
                "from_step": from_step or None, "only": only or None,
                "stale_only": bool(stale_only),
                "num_cores": num_cores, "python": python,
                "write_calibrated": bool(write_calibrated),
            }
            os.makedirs(self.output_dir, exist_ok=True)
            config_path = write_run_config(config, "workflow_config.json")
            job = WorkflowJob(uuid.uuid4().hex, self.output_dir)
            job.asked = asked
            job.config_path = config_path
            job.first_step = only or from_step or None
            # queued from the start: each of run_steps is a run of its own, naming only itself
            job.step_states.update({s: "queued" for s in run_steps or []})
            env = runner_launch_env(python or calibration.python)
            job.proc = subprocess.Popen(
                self.build_command(config, config_path),
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, bufsize=1, env=env,
                # An explicit, lasting working directory. Without one the runner
                # inherits the server's *current* one -- and Myokit chdirs the whole
                # server into a temporary build directory while it compiles a live
                # simulation, then deletes it. A run started in that window began in
                # a directory that no longer existed, and failed at its first Myokit
                # compile with "[Errno 2] No such file or directory".
                cwd=self.output_dir,
                # its own process group, so Cancel stops the runner and everything it started
                # (mpiexec's ranks) together
                **({"start_new_session": True} if os.name == "posix" else {}),
            )
            self._job = job
        threading.Thread(target=self._reader, args=(job,), daemon=True).start()
        return job.id

    def _steps_up_to(self, step_id: str) -> list[str]:
        import study_workflow  # noqa: PLC0415

        try:
            return study_workflow.steps_up_to(self.path, step_id)
        except (study_workflow.StudyWorkflowError, ValueError, KeyError, OSError) as exc:
            raise WorkflowError(str(exc)) from exc

    def _reader(self, job: WorkflowJob) -> None:
        from workflow_runner import EVENT_MARKER  # noqa: PLC0415

        try:
            assert job.proc and job.proc.stdout is not None
            for raw in job.proc.stdout:
                line = raw.rstrip("\n")
                with job.lock:
                    job.lines.append(line)
                    if job.current_step and SIMULATION_FAILED in line:
                        job.sim_failures[job.current_step] = (
                            job.sim_failures.get(job.current_step, 0) + 1)
                    if line.startswith(EVENT_MARKER):
                        try:
                            self._apply_event(job, json.loads(line[len(EVENT_MARKER):]))
                        except ValueError:
                            pass
        finally:
            code = job.proc.wait() if job.proc else -1
            clear_run_config(job.config_path)
            self._finalize(job, code)

    @staticmethod
    def _apply_event(job: WorkflowJob, event: dict) -> None:
        job.events.append(event)
        kind, step = event.get("event"), event.get("step")
        if kind == "workflow_started":
            for step_id in event.get("running", []):
                job.step_states[step_id] = "queued"
        elif kind == "step_started":
            job.current_step = step
            job.step_states[step] = "running"
            job.step_info[step] = {"kind": event.get("kind"), "started_at": time.time()}
        elif kind == "step_finished":
            job.step_states[step] = "done"
            if step and job.output_dir:
                result = ca_run_history.step_result(os.path.join(job.output_dir, step))
                run_requests.record(job.output_dir, step, job.asked, (result or {}).get("started"))
            job.current_step = None
            job.step_info.setdefault(step, {}).update(
                best_cost=event.get("best_cost"), duration_s=event.get("duration_s"))
        elif kind == "step_failed":
            job.step_states[step] = "failed"
            job.step_errors[step] = str(event.get("error") or "failed")
            job.error = f"step {step}: {event.get('error', 'failed')}"
        elif kind == "step_skipped":
            job.step_states[step] = "reused"
        elif kind == "unset_parameters":
            job.unset_parameters = {"step_id": step, "names": list(event.get("names") or [])}

    def _finalize(self, job: WorkflowJob, code: int) -> None:
        from workflow_runner import DONE_MARKER, FAIL_MARKER  # noqa: PLC0415

        with job.lock:
            if job.state == "cancelled":
                # the step that was running and every step still waiting its turn
                if job.current_step and job.current_step not in job.step_states:
                    job.step_states[job.current_step] = "cancelled"
                for step, state in job.step_states.items():
                    if state in ("running", "queued"):
                        job.step_states[step] = "cancelled"
            else:
                finished = code == 0 or finished_before_exiting(job.lines, DONE_MARKER, FAIL_MARKER)
                if finished and any(e.get("event") == "workflow_finished" for e in job.events):
                    job.state = "done"
                else:
                    job.state = "error"
                    if job.error is None:
                        failure = next((ln[len(FAIL_MARKER):].strip() for ln in reversed(job.lines)
                                        if ln.startswith(FAIL_MARKER)), "")
                        job.error = failure or f"workflow runner exited with code {code}"
                    self._fail_steps(job)
            self._save_step_status(job)

    @staticmethod
    def _fail_steps(job: WorkflowJob) -> None:
        """The steps of a run that failed: each a ``step_failed`` named, or that started
        more often than it ended, is failed though a ``step_finished`` also came. Only
        rank 0 reports a step, so in a sound run they pair up; several copies of the
        runner each reporting it (an mpiexec of another MPI than mpi4py's starts N
        singletons) is a run where one copy finishing the step says nothing of the rest.
        Then :meth:`_attribute_failure` for a failure no step event names."""
        started: dict[str, int] = {}
        for event in job.events:
            step = event.get("step")
            if event.get("event") == "step_started":
                started[step] = started.get(step, 0) + 1
            elif event.get("event") in ("step_finished", "step_failed"):
                started[step] = started.get(step, 0) - 1
        for step, unended in started.items():
            if step in job.step_errors or (unended > 0 and job.step_states.get(step) == "done"):
                job.step_states[step] = "failed"
                job.step_errors.setdefault(step, job.error or "failed")
        WorkflowManager._attribute_failure(job)

    @staticmethod
    def _attribute_failure(job: WorkflowJob) -> None:
        """Put a failure no ``step_failed`` named on a step: the step still running, else
        (a load, resolve or MPI failure before any step started) the one about to run --
        ``only``, ``from_step``, or the first queued."""
        running = [s for s, state in job.step_states.items() if state == "running"]
        if running:
            step = running[0]
        elif job.step_errors or any(e.get("event") == "step_started" for e in job.events):
            return
        else:
            step = job.first_step or next(
                (s for s, state in job.step_states.items() if state == "queued"), None)
        if not step:
            return
        job.step_states[step] = "failed"
        job.step_errors.setdefault(step, job.error or "failed")

    @staticmethod
    def step_warnings(job: WorkflowJob) -> dict[str, str]:
        """``{step: "N simulations failed"}``: CA's calibration scores a failed simulation
        inf and carries on, so a step can finish done having had them."""
        return {step: f"{n} simulation{'s' if n != 1 else ''} failed"
                for step, n in job.sim_failures.items() if n}

    @staticmethod
    def _read_step_status(output_dir: str | None) -> dict:
        if not output_dir:
            return {}
        try:
            with open(os.path.join(output_dir, STEP_STATUS_FILE)) as fh:
                saved = json.load(fh)
        except (OSError, ValueError):
            return {}
        return saved if isinstance(saved, dict) else {}

    def _save_step_status(self, job: WorkflowJob) -> None:
        """Merge this run into the run directory's :data:`STEP_STATUS_FILE`: a step that
        failed or was cancelled is kept with its error, a step that finished drops its
        entry; a step's solver warning is its latest run's."""
        saved = self._read_step_status(job.output_dir)
        states = dict(saved.get("step_states") or {})
        errors = dict(saved.get("step_errors") or {})
        warns = dict(saved.get("step_warnings") or {})
        failed_at = dict(saved.get("failed_at") or {})
        new_warnings = self.step_warnings(job)
        for step, state in job.step_states.items():
            if state == "failed":
                failed_at[step] = job.started_at
            elif state in ("cancelled", "done"):
                failed_at.pop(step, None)
            if state in ("failed", "cancelled"):
                states[step] = state
                if step in job.step_errors:
                    errors[step] = job.step_errors[step]
                else:
                    errors.pop(step, None)
            elif state == "done":
                states.pop(step, None)
                errors.pop(step, None)
            else:
                continue    # queued, reused: this run did not change it
            if step in new_warnings:
                warns[step] = new_warnings[step]
            else:
                warns.pop(step, None)
        path = os.path.join(job.output_dir, STEP_STATUS_FILE)
        try:
            if states or errors or warns:
                with open(path, "w") as fh:
                    json.dump({"step_states": states, "step_errors": errors,
                               "step_warnings": warns, "failed_at": failed_at,
                               "finished": time.strftime("%Y-%m-%dT%H:%M:%S")}, fh, indent=2)
            elif os.path.exists(path):
                os.remove(path)
        except OSError:
            pass

    def status(self, job_id: str, offset: int = 0) -> dict | None:
        job = self._job
        if job is None or job.id != job_id:
            return None
        with job.lock:
            lines = job.lines[offset:]
            return {
                "job_id": job.id, "state": job.state, "lines": lines,
                "next_offset": offset + len(lines), "current_step": job.current_step,
                "step_states": dict(job.step_states), "events": list(job.events),
                "step_errors": dict(job.step_errors), "step_warnings": self.step_warnings(job),
                "error": job.error, "warning": job.warning,
                "unset_parameters": job.unset_parameters,
                "step_info": {k: dict(v) for k, v in job.step_info.items()},
                "step_progress": self._step_progress(job),
            }

    @staticmethod
    def _step_progress(job: WorkflowJob) -> dict | None:
        """The running calibration or shared fit step's progress, as CA's run history has it so
        far (the Progress tab's curves; a shared fit's is the cost of all its parts); None for
        any other step, or before it has written one."""
        step = job.current_step
        if not step or (job.step_info.get(step) or {}).get("kind") not in ("calibration", "shared_fit"):
            return None
        # CA's param_id_output_dir for a calibration step (calibration.study_read_dir)
        read_dir = os.path.join(job.output_dir, step, "param_id")
        if not os.path.isdir(read_dir):
            return None
        try:
            progress = ca_run_history.progress_history(read_dir)
        except (OSError, ValueError):
            return None
        return {"step": step, **progress} if progress.get("cost_history") else None

    def wait_stopped(self, timeout: float) -> None:
        """Wait up to ``timeout`` seconds for a cancelled run's runner to exit (cancel only asks
        it to); a run still going is not waited for."""
        job = self._job
        if job is None or job.state == "running" or job.proc is None:
            return
        try:
            job.proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            pass

    def cancel(self, job_id: str) -> bool:
        job = self._job
        if job is None or job.id != job_id:
            return False
        with job.lock:
            if job.state == "running":
                job.state = "cancelled"
                for step, state in job.step_states.items():
                    if state in ("running", "queued"):
                        job.step_states[step] = "cancelled"
                if job.proc and job.proc.poll() is None:
                    _stop(job.proc)
        return True


def record_study_step(step: dict | None, lines: list[str], code: int,
                      started_at: float) -> None:
    """A panel's run of a study-workflow step (``study_step``), kept in the run directory's
    :data:`STEP_STATUS_FILE` as a Workflow-tab run of it is: failed when the runner failed
    (not a teardown after it finished), else the entry dropped. Never raises: the panel's
    own result stands whatever happens here."""
    if not step:
        return
    try:
        from workflow_runner import DONE_MARKER, EVENT_MARKER, FAIL_MARKER  # noqa: PLC0415

        job = WorkflowJob("panel", step["run_dir"])
        job.first_step, job.started_at = step["step"], started_at
        job.asked = run_requests.at(started_at)
        for line in lines:
            if line.startswith(EVENT_MARKER):
                try:
                    WorkflowManager._apply_event(job, json.loads(line[len(EVENT_MARKER):]))
                except ValueError:
                    pass
        if code != 0 and not finished_before_exiting(lines, DONE_MARKER, FAIL_MARKER):
            job.error = job.error or next(
                (ln[len(FAIL_MARKER):].strip() for ln in reversed(lines)
                 if ln.startswith(FAIL_MARKER)), "") or f"runner exited with code {code}"
            WorkflowManager._fail_steps(job)
        workflow._save_step_status(job)
    except Exception:  # noqa: BLE001
        pass


def _stop(proc: subprocess.Popen) -> None:
    """Ask a runner to stop, with everything it started: its process group on POSIX (it is
    started in a session of its own), so mpiexec's ranks stop with it."""
    if os.name == "posix":
        import signal  # noqa: PLC0415

        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            return
        except (ProcessLookupError, PermissionError, OSError):
            pass
    proc.terminate()


def _panel_study_step() -> str | None:
    """The study-workflow step a left-hand tab's run (sensitivity, UQ, emulation, a
    reduction) is running, or None: it runs the workflow's steps too, in a runner of its own."""
    from emulator import emulator  # noqa: PLC0415
    from sensitivity import param_reduction, sensitivity  # noqa: PLC0415
    from uq import uq  # noqa: PLC0415

    for manager in (sensitivity, param_reduction, uq, emulator):
        job = getattr(manager, "_job", None)
        if job is not None and getattr(job, "state", None) == "running" \
                and getattr(job, "study_step", None):
            return job.study_step.get("step") or "a step"
    return None


workflow = WorkflowManager()
