"""The study workflow: every analysis run from the GUI is a step of one calibration workflow.

A working dir ``<W>`` holds independent workflows, each in its own directory,
``<W>/workflow/<name>/calibration_workflow.json``, written with CA's ``WorkflowBuilder``
(``libcuflynx.calibration_workflow``); an older single ``<W>/workflow/calibration_workflow.json``
(and the ``calibration_workflow_<name>.json`` kept beside it) is still read. Each calibration,
sensitivity analysis and UQ run from a panel is a step of one of them, run through
``workflow_runner.py`` into the workflow's run directory, ``output/`` beside its
file (:func:`run_dir`), so a workflow and its runs are one folder. So the
workflow file is the record of what was run, and CA's ``provenance.svg`` in the run directory
draws it after every run.

* **Which step** a run is comes from its ``workflow_target`` (the Workflow view): by default
  it changes the workflow's latest step of the same kind (:func:`edited_step`), and runs that
  step and the steps that take from it; a new step, or a new workflow, has to be asked for.
  A run that adds a step runs it alone (``only=<step>``, or ``from_step=`` when the run added a
  set step it starts from).
* **The target** is the loaded model: ``cellml_model`` for a CellML (a ``.mmt`` runs as the
  CellML it was converted into) or ``external_model`` for an external Python model, the stored
  copy in ``<W>/inputs/``. Every step names the same model, as CA requires. A run of another
  model (or another version of it) goes to the working dir's workflow of that model, or a new
  one.
* **Editing** the file -- deleting a step (reconnecting what took from it), moving one -- is
  :func:`delete_step` and :func:`move_step`, checked by CA's ``parse_workflow``.
* **Inputs** are the working dir's stored versions (``<W>/inputs/<kind>/<stamp>/``), so each
  step names the obs_data and params_for_id it ran with.
* **Values nobody fitted** -- the slider values, a bounds midpoint, the best-so-far of a
  calibration that was stopped -- go in a ``set`` step with the reason, and the step that uses
  them takes them with ``start_from`` / ``result_from``. The step is ``"point": true`` (where
  the CA has the key), so those values never reach the merged target. A previous calibration
  step is named directly.

Which runs have no workflow form, and so keep the direct runner, is decided in
:func:`direct_reason`; the run log says why. A CA without the workflow features this needs
(``cellml_model``, the ``uq`` step kind, ``start_from``) keeps every run on the direct runners
(:func:`unavailable_reason`).

Nothing here writes to the run directory: CA does (#210). This module writes the workflow
file, through CA's builder, and reads ``step_result.json`` back through ``ca_run_history``.
"""

from __future__ import annotations

import contextlib
import copy
import glob
import hashlib
import inspect
import json
import os
import re
import shutil
import stat
import tempfile
import threading
from pathlib import Path, PurePath

import ca_run_history
import settings_store
from obs_data import data_items_of
from ca_imports import CaImportError, ca_from, ensure_ca_path

WORKFLOW_DIR = "workflow"
WORKFLOW_FILE_NAME = "calibration_workflow.json"
#: The first workflow's name. A new workflow in the same working dir (another model) is
#: ``study-2``, ...
WORKFLOW_NAME = "study"
#: A workflow's runs go to ``output/`` beside its file, ``<W>/workflow/<name>/output/``.
RUNS_DIR = "output"
#: CA's own default run folder, ``<cwd>/workflow_output/<name>``
#: (``calibration_workflow.runner.default_output_dir``): beside the file when
#: ``cuflynx-calibration-workflow`` ran in the workflow's folder without ``--output-dir``. Still
#: used for a workflow whose runs are there (:func:`run_dir`).
CA_RUNS_DIR = "workflow_output"
#: Where older working dirs kept their workflows' runs, ``<W>/workflows/<name>``: still used
#: for a workflow whose runs are there (:func:`run_dir`).
LEGACY_RUNS_DIR = "workflows"
#: Where physiome-modules keeps a model's workflow: in the folder of the
#: personalisation it calibrates (``parameterisations/default/``, or the personalisation's
#: name), from a repo root or from the model's own folder, so a working dir set to either
#: opens it where CAM's tools expect it.
CAM_WORKFLOW_GLOBS = (
    os.path.join("system_models", "*", "*", "parameterisations", "*", "*_workflow.json"),
    os.path.join("parameterisations", "*", "*_workflow.json"),
)
#: The reason a set step of slider values carries into the provenance.
SLIDER_REASON = "slider values in CUFLynx"

#: ``CUFLYNX_STUDY_WORKFLOW=0`` runs every analysis on its direct runner, as before.
ENV_SWITCH = "CUFLYNX_STUDY_WORKFLOW"

#: Step id labels, by kind of run.
LABELS = {"calibration": "calibration", "sobol": "sobol", "local": "local-sa",
          "mcmc": "mcmc", "laplace": "laplace", "profile": "profile-likelihood",
          "sliders": "sliders", "emulation": "surrogate",
          "bounds": "nominal", "best_fit": "best-fit", "reduction": "reduction"}

#: Settings keys of a panel that are CUFLynx's own and never reach CA's option dicts. A uq
#: step's ``posterior_predictive`` / ``posterior_predictive_samples`` do: they are its
#: ``UQ_options``.
#: ``working_dir`` / ``output_dir`` / ``outputs_dir`` are ``config_outputs_dir`` under its
#: wire names (``wire_aliases``): the run's folder, never an option.
_PANEL_ONLY = {"start_from", "start_from_current", "use_emulator", "emulator_dir", "min_r2",
               "out_of_bounds", "fd_rel_step", "config_outputs_dir", "working_dir",
               "output_dir", "outputs_dir", "python_path", "num_cores"}

#: Settings of a run on the emulator that an emulation step trains with: libcuflynx saves
#: them in the bundle, and a run on it reads them there unless it sets its own.
EMULATOR_USE_SETTINGS = ("min_r2", "out_of_bounds", "fd_rel_step")

_lock = threading.Lock()


class StudyWorkflowError(RuntimeError):
    """The step could not be added (CA refused the workflow); the message is CA's."""


def enabled() -> bool:
    return os.environ.get(ENV_SWITCH, "1").strip() != "0"


def _ca(*names):
    """Names from CA's ``calibration_workflow.builder``, where they are defined. Not from
    the package: its ``cellml_model`` function is replaced by the ``cellml_model`` submodule
    of the same name once anything imports that submodule (CA's calibrated-CellML writer
    does), after which ``cellml_model(path)`` raises "'module' object is not callable"."""
    ensure_ca_path()
    found = ca_from("calibration_workflow.builder", *names)
    return found if len(names) > 1 else (found,)


def unavailable_reason() -> str | None:
    """None when the configured CA can record runs as workflow steps; else why not."""
    if not enabled():
        return f"{ENV_SWITCH}=0"
    try:
        builder, _, _ = _ca("WorkflowBuilder", "cellml_model", "external_model")
        kinds = ca_from("calibration_workflow.spec", "STEP_KINDS")
    except (CaImportError, ImportError) as exc:
        return f"this libcuflynx has no calibration workflow builder with CellML models ({exc})"
    if "uq" not in kinds or not hasattr(builder, "add_uq"):
        return "this libcuflynx's calibration workflows have no uq step"
    if "start_from" not in inspect.signature(builder.add_calibration).parameters:
        return "this libcuflynx's calibration workflows have no start_from"
    return None


def point_steps() -> bool:
    """Whether the configured CA's workflow schema has a set step's ``point`` key: its values
    are then only a point for ``start_from`` / ``result_from`` and are never merged into the
    workflow's target. Without it, CUFLynx's set steps are merged like any other."""
    try:
        ensure_ca_path()
        load_schema, name = ca_from("schemas", "load_schema", "CALIBRATION_WORKFLOW_SCHEMA")
        step = load_schema(name)["$defs"]["step"]["properties"]
    except (CaImportError, ImportError, KeyError, TypeError, OSError, ValueError):
        return False
    return "point" in step


def workflow_files(working_dir: str) -> list[str]:
    """Every workflow file of the working dir: ``<W>/workflow/<name>/calibration_workflow.json``
    for each workflow, an older layout's ``<W>/workflow/calibration_workflow.json`` and
    the ``calibration_workflow_<name>.json`` files kept beside it, and the workflows kept
    where physiome-modules keeps them (:data:`CAM_WORKFLOW_GLOBS`)."""
    import glob  # noqa: PLC0415

    out = []
    if working_dir:
        for pattern in CAM_WORKFLOW_GLOBS:
            out.extend(sorted(glob.glob(os.path.join(glob.escape(working_dir), pattern))))
    base = os.path.join(working_dir, WORKFLOW_DIR)
    if not os.path.isdir(base):
        return out
    for entry in sorted(os.listdir(base)):
        path = os.path.join(base, entry)
        if os.path.isfile(os.path.join(path, WORKFLOW_FILE_NAME)):
            out.append(os.path.join(path, WORKFLOW_FILE_NAME))
        elif os.path.isfile(path) and (entry == WORKFLOW_FILE_NAME or re.fullmatch(
                r"calibration_workflow_(.+)\.json", entry)):
            out.append(path)
    return out


def working_dir_of(path: str | None) -> str | None:
    """The working dir whose study workflow ``path`` is, or None for any other file."""
    if not path:
        return None
    path = os.path.abspath(path)
    for up in (6, 3, 2):
        folder = path
        for _ in range(up):
            folder = os.path.dirname(folder)
        if path in (os.path.abspath(f) for f in workflow_files(folder)):
            return folder
    return None


def list_workflows(working_dir: str) -> list[dict]:
    """``{path, name, steps, modified}`` of each workflow of the working dir, the most
    recently written first. A file that is not a workflow is left out."""
    out = []
    for path in workflow_files(working_dir):
        try:
            with open(path, encoding="utf-8-sig") as handle:
                raw = json.load(handle)
            steps = [{"id": s["id"], "kind": s.get("kind", "calibration")}
                     for s in raw.get("steps") or []]
            out.append({"path": path, "name": str(raw["workflow_name"]), "steps": steps,
                        "modified": os.path.getmtime(path)})
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    return sorted(out, key=lambda w: -w["modified"])


def workflow_path(working_dir: str) -> str:
    """The working dir's workflow: the one last chosen there (:func:`chosen_workflow`), else
    its latest (the one written last); where a first one named :data:`WORKFLOW_NAME` goes
    when it has none."""
    found = list_workflows(working_dir)
    if found:
        return chosen_workflow(working_dir, found) or found[0]["path"]
    return os.path.join(working_dir, WORKFLOW_DIR, WORKFLOW_NAME, WORKFLOW_FILE_NAME)


#: The persisted setting ``{working dir: workflow file}``: the workflow last opened in each.
CHOICES_KEY = "workflow_choices"


def chosen_workflow(working_dir: str, found: list[dict] | None = None) -> str | None:
    """The workflow last opened in ``working_dir`` (:func:`remember_workflow`), while it is
    still one of the folder's; else None."""
    choices = settings_store.load().get(CHOICES_KEY)
    path = choices.get(os.path.abspath(working_dir)) if isinstance(choices, dict) else None
    paths = {w["path"] for w in (list_workflows(working_dir) if found is None else found)}
    return path if path in paths else None


def remember_workflow(working_dir: str, path: str) -> None:
    """Remember ``path`` as ``working_dir``'s workflow, when it is one of the folder's."""
    folder, path = os.path.abspath(working_dir or ""), os.path.abspath(path)
    if not working_dir or path not in (os.path.abspath(f) for f in workflow_files(folder)):
        return
    choices = settings_store.load().get(CHOICES_KEY)
    choices = dict(choices) if isinstance(choices, dict) else {}
    choices[folder] = path
    settings_store.save({CHOICES_KEY: choices})


def _inside(path: str, folder: str) -> bool:
    """Whether ``path`` is in ``folder``, by the paths as given or by their real paths: a
    folder of the working dir linked in from another place is still inside it, and so is a
    file named through a link to the working dir."""
    return any(_within(Path(p), Path(f)) for p, f in (
        (os.path.abspath(path), os.path.abspath(folder)),
        (os.path.realpath(path), os.path.realpath(folder))))


def _within(path: PurePath, folder: PurePath) -> bool:
    """Whether ``path`` is ``folder`` or in it, by their parts (case ignored on Windows); a
    path on another drive is not in it."""
    return path == folder or folder in path.parents


def _runs_of(folder: str, path: str) -> bool:
    """Whether the runs in ``folder`` are those of the workflow file ``path``: its
    ``workflow_result.json`` names that file."""
    try:
        with open(os.path.join(folder, "workflow_result.json"), encoding="utf-8") as handle:
            ran = json.load(handle).get("workflow_file")
    except (OSError, ValueError, AttributeError):
        return False
    return isinstance(ran, str) and os.path.realpath(ran) == os.path.realpath(path)


def _outside_home(path: str, name: str, working_dir: str) -> str:
    """Where a workflow file from outside ``working_dir`` keeps its runs in it.
    ``<W>/workflow/<name>/`` only when its finished runs there are this file's (a run
    stopped part-way has no ``workflow_result.json``) and no working-dir workflow lives
    there; else ``<W>/workflow/<name>-<hash of the file's path>/``, its own
    (#812). Never a folder whose runs may be another workflow's."""
    shared = os.path.join(working_dir, WORKFLOW_DIR, name)
    own = f"{shared}-{hashlib.sha1(os.path.realpath(path).encode()).hexdigest()[:8]}"
    if os.path.isdir(own) or os.path.isfile(os.path.join(shared, WORKFLOW_FILE_NAME)):
        return own
    runs = [os.path.join(shared, RUNS_DIR), os.path.join(shared, CA_RUNS_DIR, name)]
    return shared if any(_runs_of(d, path) for d in runs) else own


def run_dir(path: str | None, name: str, working_dir: str | None = None) -> str:
    """The run directory of workflow ``name`` whose file is ``path``: ``output/`` beside the
    file (:data:`RUNS_DIR`). A workflow file from outside ``working_dir`` (a module library's)
    runs into a folder of its own under ``<W>/workflow/`` (:func:`_outside_home`), so the
    working dir gains no other folder and no workflow of the working dir is overwritten; with
    no file, ``<W>/workflow/<name>/``. A workflow whose runs are already elsewhere, and not in
    ``output/``, keeps using that folder, so its results stay reusable: CA's default
    ``workflow_output/<name>/`` beside the file (:data:`CA_RUNS_DIR`, a run of
    ``cuflynx-calibration-workflow`` in that folder), else an older working dir's
    ``<W>/workflows/<name>/`` (:data:`LEGACY_RUNS_DIR`), for a workflow from outside only when
    its runs there are its own."""
    home = os.path.dirname(os.path.abspath(path)) if path else None
    outside = bool(working_dir and home is not None and not _inside(home, working_dir))
    if outside:
        home = _outside_home(path, name, working_dir)
    elif working_dir and home is None:
        home = os.path.join(working_dir, WORKFLOW_DIR, name)
    if home is None:
        raise ValueError("a workflow's run directory needs its file or a working dir")
    new = os.path.join(home, RUNS_DIR)
    if os.path.isdir(new):
        return new
    earlier = [os.path.join(home, CA_RUNS_DIR, name)]
    if working_dir:
        earlier.append(os.path.join(working_dir, LEGACY_RUNS_DIR, name))
    return next((d for d in earlier if os.path.isdir(d)
                 and (not outside or _runs_of(d, path))), new)


def run_dirs(working_dir: str) -> list[str]:
    """Every run directory of the working dir's workflows that exists: each workflow's
    (:func:`run_dir`), and every older ``<W>/workflows/<name>/``."""
    found = [run_dir(w["path"], w["name"], working_dir) for w in list_workflows(working_dir)]
    legacy = os.path.join(working_dir, LEGACY_RUNS_DIR)
    if os.path.isdir(legacy):
        found += [os.path.join(legacy, e) for e in sorted(os.listdir(legacy))]
    out = []
    for path in found:
        if os.path.isdir(path) and path not in out:
            out.append(path)
    return out


def cellml_model_types() -> tuple:
    """The model types a CellML workflow model runs as: CA's ``CELLML_MODEL_TYPES`` (CA
    generates the step's backend from the CellML), or ``cellml`` alone on a CA without it."""
    try:
        ensure_ca_path()
        return tuple(ca_from("calibration_workflow.spec", "CELLML_MODEL_TYPES"))
    except ImportError:
        return ("cellml",)


def runs_from_cellml(model_type: str) -> bool:
    """Whether a run of this model type is a CellML workflow model."""
    return model_type in (None, "") or model_type in cellml_model_types()


def target_model(model_path: str, model_type: str) -> dict | None:
    """The workflow model for the loaded model, or None when it has no workflow form.

    ``model_path`` is the CellML for every model type CA generates from it (never the
    generated ``.py``), and the user's own file for ``external_python``.
    """
    _, cellml_model, external_model = _ca("WorkflowBuilder", "cellml_model", "external_model")
    if model_type == "external_python":
        return external_model(os.path.abspath(model_path))
    if runs_from_cellml(model_type):
        return cellml_model(os.path.abspath(model_path))
    return None


def step_records(kind: str, output: str) -> bool:
    """Whether CA's workflow steps of ``kind`` record ``output`` (``runner.STEP_OUTPUTS``):
    how a feature a step gained is detected, False on a CA without it."""
    try:
        ensure_ca_path()
        outputs = ca_from("calibration_workflow.runner", "STEP_OUTPUTS")
    except ImportError:
        return False
    return output in (outputs.get(kind) or ())


def direct_reason(model_type: str, *, held_out: bool = False,
                  modifier_point: bool = False, profile: bool = False) -> str | None:
    """Why this run keeps its direct runner, or None when it can be a workflow step.

    * a model type with no workflow model kind: a CellML model runs only as the model types
      CA generates from it in a workflow (:func:`cellml_model_types`), so ``cpp`` has none;
    * held-out data in the obs_data, on a CA whose calibration steps do not validate the
      best fit against it (``validation_results.json``) as the direct calibration does;
    * a point to start from or analyse at, when the params_for_id has a modifier entry: the
      point is a modifier's theta, and a set step sets model values;
    * a profile likelihood (the Identifiability tab): a uq step runs MCMC or a Laplace
      approximation, and the UQ panel reads the profiles from the direct run's files.
    """
    if model_type != "external_python" and not runs_from_cellml(model_type):
        return (f"the {model_type} model type has no calibration workflow model kind "
                f"(a CellML model runs in a workflow as {', '.join(cellml_model_types())})")
    if held_out and not step_records("calibration", "validation_results"):
        return ("the obs_data has held-out data, which a workflow calibration step does not "
                "validate the best fit against")
    if modifier_point:
        return ("the params_for_id has a modifier, and a set step cannot give a modifier's "
                "theta as the point to start from or analyse at")
    if profile and not step_records("identifiability", "profile_likelihood_dir"):
        return ("a profile likelihood is not a uq step (those run MCMC or a Laplace "
                "approximation), and this CA's identifiability steps do not record one")
    return None


def _abs(path: str, directory: str) -> str:
    return os.path.normpath(path if os.path.isabs(path) else os.path.join(directory, path))


def _model_file(model: dict | str | None, directory: str) -> str | None:
    """The file a workflow model is identified by (absolute, against ``directory``): its
    CellML, external model or module array; None for a library module or no model."""
    if not isinstance(model, dict):
        return None
    for key in ("cellml_model_path", "external_model_path", "module_array"):
        if isinstance(model.get(key), str):
            return _abs(model[key], directory)
    return None


def _taken_names(working_dir: str) -> set[str]:
    """Workflow names the working dir has used: its workflows' and run directories'."""
    names = {w["name"] for w in list_workflows(working_dir)}
    base = os.path.join(working_dir, WORKFLOW_DIR)
    if os.path.isdir(base):
        names.update(e for e in os.listdir(base) if os.path.isdir(os.path.join(base, e)))
    runs = os.path.join(working_dir, LEGACY_RUNS_DIR)
    if os.path.isdir(runs):
        names.update(os.listdir(runs))
    return names


def new_workflow(working_dir: str, target: dict):
    """A new workflow of ``target`` in its own ``<W>/workflow/<name>/``: ``study``, else
    ``study-2``, ... (a name no workflow or run directory of the working dir has)."""
    (Builder,) = _ca("WorkflowBuilder")
    taken = _taken_names(working_dir)
    name, n = WORKFLOW_NAME, 2
    while name in taken:
        name, n = f"{WORKFLOW_NAME}-{n}", n + 1
    directory = os.path.join(working_dir, WORKFLOW_DIR, name)
    os.makedirs(directory, exist_ok=True)
    return Builder(name, target, directory=directory)


def create_empty(working_dir: str, target: dict) -> str:
    """Write a new workflow of ``target`` with no steps yet, for New step to put boxes on
    before any run (#512); its path. CA writes no workflow without a step, so this is the
    file as CA would write it with ``steps`` empty: ``Builder.load`` reads it, and the first
    step a run or a form adds makes it a workflow CA accepts."""
    builder = new_workflow(working_dir, target)
    directory = os.fspath(builder.directory)
    model = target
    if isinstance(target, dict):
        model = {k: (os.path.relpath(v, directory).replace(os.sep, "/")
                     if k in _MODEL_PATH_KEYS and isinstance(v, str) else v)
                 for k, v in target.items()}
    raw = {"schema_version": 1, "workflow_name": builder.name, "target": model, "steps": []}
    path = os.fspath(builder.path)
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(raw, indent=2) + "\n")
    os.replace(tmp, path)
    return path


def is_empty(raw: dict) -> bool:
    """Whether a workflow file has no steps yet (:func:`create_empty`)."""
    return isinstance(raw, dict) and raw.get("steps") == []


def open_workflow(working_dir: str, target: dict, *, path: str | None = None,
                  new: bool = False, step: str | None = None, keep: bool = False,
                  elsewhere: bool = False):
    """``(builder, note)``: the workflow a run of ``target`` goes to, and a note for the run
    log when it is not the one asked for (None when it is).

    ``new``: a new workflow. Else ``path`` (the workflow the user has open) when it is one
    of this working dir's and either has ``step`` (the step the run changes, whatever its
    model: a library module's or a module array's step has no CellML of the study's), or
    ``keep`` (the run makes a step of it on a model of its own: a library module's new step,
    #649), or is of this model; else the working dir's latest workflow of this model; else a
    new one. ``elsewhere``: ``path`` is the open workflow, in no working dir: the run changes
    its ``step``, never another workflow's.

    Raises:
        StudyWorkflowError: the run changes ``step`` and no workflow here is of this model,
            or ``elsewhere`` and ``path`` has no ``step``.
    """
    (Builder,) = _ca("WorkflowBuilder")
    if new:
        return new_workflow(working_dir, target), None
    files = [w["path"] for w in list_workflows(working_dir)]
    asked = os.path.abspath(path) if path else None
    if step and (elsewhere or asked in files):
        builder = Builder.load(asked)
        if any(s["id"] == step for s in file_steps(builder)):
            return builder, None
        if elsewhere:
            raise StudyWorkflowError(f"the open workflow {asked} has no step {step!r} to change")
    if keep and asked in files:
        return Builder.load(asked), None
    if asked in files:
        files.remove(asked)
        files.insert(0, asked)
    for candidate in files:
        builder = Builder.load(candidate)
        directory = os.path.dirname(candidate)
        # builder.target, not to_dict(): a workflow with no steps yet has no to_dict
        if _model_file(builder.target, directory) == _model_file(
                target, directory):
            note = None
            if asked and candidate != asked:
                note = (f"the open workflow {asked} is not of this model, so this run is a "
                        f"step of {candidate}, which is")
            return builder, note
    if step:
        raise StudyWorkflowError(f"no workflow of this study has a step {step!r} to change")
    builder = new_workflow(working_dir, target)
    note = None
    if asked:
        note = (f"the open workflow {asked} is not of this model, so this run starts the new "
                f"workflow {builder.name}")
    return builder, note


#: The keys of a step's model that are file paths, relative to the workflow's folder.
_MODEL_PATH_KEYS = ("cellml_model_path", "external_model_path", "module_array", "parameters")


def resolved_model(model, directory: str):
    """``model`` (a step's or the target's, as the workflow file writes it) with its file
    paths made absolute against the workflow's folder ``directory``."""
    if isinstance(model, str):
        return os.path.normpath(os.path.join(directory, model))
    if not isinstance(model, dict):
        return model
    out = copy.deepcopy(model)
    for key in _MODEL_PATH_KEYS:
        if isinstance(out.get(key), str):
            out[key] = os.path.normpath(os.path.join(directory, out[key]))
    return out


#: The settings of a step that name its user funcs files, relative to the workflow's folder.
_FUNC_KEYS = ("operation_funcs_external_path", "cost_funcs_external_path")


def step_funcs(step: dict, directory: str) -> dict:
    """The user funcs files ``step``'s settings name, made absolute against the workflow's
    folder ``directory``: what a run that changes the step keeps, rather than the working
    dir's latest files (#616)."""
    settings = step.get("settings") or {}
    return {k: _abs(settings[k], directory) for k in _FUNC_KEYS
            if isinstance(settings.get(k), str) and settings[k]}


def model_words(model) -> str:
    """A step's model in a few words, for the run log: ``i_K1 · krapivinsky1998``, a file's
    name, or ``the target``."""
    if not model:
        return "the target"
    if isinstance(model, str):
        return os.path.basename(model)
    if model.get("module_type"):
        return " · ".join(str(model[k]) for k in ("module_type", "parameterisation") if model.get(k))
    for key in ("cellml_model_path", "external_model_path", "module_array"):
        if model.get(key):
            return os.path.basename(str(model[key]))
    if model.get("select"):
        return "a selection of " + ", ".join(map(str, model["select"]))
    return "its model"


#: How a run says which step it is (``workflow_target.mode``): ``default`` changes the
#: workflow's latest step of the same kind of analysis, or adds one when it has none;
#: ``new_step`` adds one; ``edit`` changes ``step``; ``new_workflow`` starts a workflow.
TARGET_MODES = ("default", "new_step", "edit", "new_workflow")


def flavour(step: dict) -> str:
    """The kind of analysis a step is, as the panels tell them apart: CA's step kind, with
    a sensitivity step's ``sobol`` / ``local`` and a uq step's ``mcmc`` / ``laplace``."""
    kind = step.get("kind", "calibration")
    settings = step.get("settings") or {}
    if kind == "sensitivity":
        return "local" if (settings.get("sa_options") or {}).get("method") == "local" else "sobol"
    if kind == "uq":
        return str((settings.get("UQ_options") or {}).get("method") or "mcmc")
    return kind


def kind_of(flavour_name: str) -> str:
    """CA's step kind of a :func:`flavour`."""
    return {"sobol": "sensitivity", "local": "sensitivity", "mcmc": "uq",
            "laplace": "uq"}.get(flavour_name, flavour_name)


def file_steps(builder) -> list[dict]:
    """The builder's steps as its file has them (none for a new workflow)."""
    if not builder.steps:
        return []
    return list(builder.to_dict().get("steps") or [])


def edited_step(builder, target: dict | None, flavour_name: str) -> str | None:
    """The step a run changes, from its ``workflow_target``; None when it adds one.

    Raises:
        StudyWorkflowError: an unknown mode, or ``edit`` naming no step of the workflow or
            one of another kind.
    """
    target = target or {}
    mode = target.get("mode") or "default"
    if mode not in TARGET_MODES:
        raise StudyWorkflowError(f"workflow_target mode {mode!r} is not one of {TARGET_MODES}")
    if mode in ("new_step", "new_workflow"):
        return None
    steps = file_steps(builder)
    if mode == "edit":
        step_id = target.get("step")
        found = next((s for s in steps if s["id"] == step_id), None)
        if found is None:
            raise StudyWorkflowError(f"workflow {builder.name} has no step {step_id!r} to change")
        kind = found.get("kind", "calibration")
        if kind != kind_of(flavour_name):
            raise StudyWorkflowError(
                f"step {step_id} is a {kind} step and this run is a {kind_of(flavour_name)}, "
                f"so it cannot change it: choose a {kind_of(flavour_name)} step, or a new "
                f"step, in the Workflow view")
        return step_id
    same = [s["id"] for s in steps if flavour(s) == flavour_name]
    return same[-1] if same else None


def sobol_step_of(sensitivity_dir: str, workflows) -> dict | None:
    """The Sobol step whose results ``sensitivity_dir`` is (``<run dir>/<step>/sensitivity``),
    as ``{workflow, run_dir, step}``, searching ``workflows`` (``[(workflow file, run dir)]``);
    None for a Sobol run that is no workflow step (a direct run)."""
    found = os.path.normpath(os.path.abspath(sensitivity_dir))
    if os.path.basename(found) != "sensitivity":
        return None
    step_dir = os.path.dirname(found)
    step_id, runs = os.path.basename(step_dir), os.path.dirname(step_dir)
    for path, run in workflows:
        if not run or os.path.normpath(os.path.abspath(run)) != runs:
            continue
        try:
            steps = read_raw(path).get("steps") or []
        except (OSError, ValueError):
            continue
        step = next((s for s in steps if s.get("id") == step_id), None)
        if step is not None and flavour(step) == "sobol":
            return {"workflow": os.path.abspath(path), "run_dir": run, "step": step_id}
    return None


def edited_reduction(builder, target: dict | None, sensitivity_from: str) -> str | None:
    """The reduction step a reduction of the Sobol step ``sensitivity_from`` changes, from its
    ``workflow_target``; None when it adds one. By default that is the latest reduction of the
    same Sobol step (a reduction of another Sobol run is a step of its own); ``edit`` and
    ``new_step`` are :func:`edited_step`'s."""
    mode = (target or {}).get("mode") or "default"
    if mode != "default":
        return edited_step(builder, target, "reduction")
    same = [s["id"] for s in file_steps(builder)
            if s.get("kind") == "reduction" and s.get("sensitivity_from") == sensitivity_from]
    return same[-1] if same else None


def reduction_options(options: dict, add_reduction) -> tuple[dict, list[str]]:
    """``(kwargs, left_out)``: the IA panel's ``param_reduction_options`` as the keyword
    arguments of CA's ``add_reduction``. The paths (``sensitivity_dir``, ``output_dir``) are
    the workflow's to choose, and any other key ``add_reduction`` does not take is left out
    and named."""
    accepted = set(inspect.signature(add_reduction).parameters) - {
        "self", "id", "sensitivity_from", "params_for_id", "description", "comment"}
    kwargs, left_out = {}, []
    for key, value in (options or {}).items():
        if value is None or value == "" or key in ("sensitivity_dir", "output_dir"):
            continue
        if key in accepted:
            kwargs[key] = value
        else:
            left_out.append(key)
    return kwargs, left_out


def next_id(builder, label: str, runs: str) -> str:
    """``<label>-<n>``: one more than any step of that label, or step directory in the
    workflow's run directory ``runs``, so a new step never takes a deleted one's results."""
    pattern = re.compile(rf"{re.escape(label)}-(\d+)")
    taken = list(builder.steps)
    if os.path.isdir(runs):
        taken += os.listdir(runs)
    numbers = [int(m.group(1)) for s in taken if (m := pattern.fullmatch(s))]
    return f"{label}-{max(numbers, default=0) + 1}"


def step_settings(*, model_type: str, funcs: dict, debug: bool = False,
                  extra: dict | None = None) -> dict:
    """A step's settings: its model type, the user funcs the run is given, and ``extra``.

    The app's solver, ``solver_info`` and ``dt`` (its Settings) are never written: a step runs
    with its own and the workflow's, so runs in and outside the app agree. An external model's
    solver is CA's to set (``external_inputs``), and so is the values file each step's model is
    generated with.
    """
    out: dict = {}
    if model_type != "external_python" and runs_from_cellml(model_type):
        # CA generates this backend from the step's CellML; without it the step runs as cellml
        out["model_type"] = model_type or "cellml"
    if debug:
        out["DEBUG"] = True
    for key, path in funcs.items():
        if path:
            out[key] = path
    out.update(extra or {})
    return out


#: The settings a run always decides itself: one it does not write is off, or the default.
RUN_SETTINGS = ("model_type", "solver", "solver_info", "dt", "pre_time", "sim_time", "DEBUG",
                "emulator_settings")
#: The solve settings a run never writes (:func:`step_settings`): a step keeps its own
#: (:func:`kept_solve`).
SOLVE_SETTINGS = ("solver", "solver_info", "dt")


def kept_settings(old: dict, new: dict, sent=()) -> dict:
    """``new``, a changed step's settings as the run gives them, with those of ``old`` it does
    not give: the options of the same method (an optimiser's ``cost_type`` and ``seed``, which
    the panel does not show) and any other key but the run's own (:data:`RUN_SETTINGS`, its
    funcs files, the ``debug_`` copies). ``sent``: the options the panel sent, which it decides
    even where the run writes none (one emptied, or a box unticked). Its solve is
    :func:`kept_solve`'s."""
    out = dict(new)
    for key, value in old.items():
        if key == "solver_info" or key.startswith("debug_"):
            continue
        given = new.get(key)
        if isinstance(value, dict) and isinstance(given, dict):
            if value.get("method") == given.get("method"):
                out[key] = {**{k: copy.deepcopy(v) for k, v in value.items()
                               if k not in sent}, **given}
        elif key not in new and key not in sent and key not in RUN_SETTINGS \
                and not key.endswith("_funcs_external_path"):
            out[key] = copy.deepcopy(value)
    for key in new:
        if key.startswith("debug_") and key[len("debug_"):] in out:
            out[key] = copy.deepcopy(out[key[len("debug_"):]])
    return out


def step_solver(inherited: dict, settings: dict, aliases=None) -> tuple[str | None, bool]:
    """The solver a step with these own ``settings`` runs with under its workflow's
    (``inherited``), as libcuflynx reads it: the settings merged one level
    (:func:`merged_settings`), then ``solver_info.solver`` over ``solver``, a shorthand of
    ``aliases`` (``solver_options``' ``solver_aliases_by_format``) read as the solver it names
    for the step's model_type. The second item says whether that solver is the step's own
    (None when no solver is named)."""
    merged = merged_settings(inherited, settings)
    info = merged.get("solver_info") if isinstance(merged.get("solver_info"), dict) else {}
    solver = info.get("solver", merged.get("solver"))
    if not solver:
        return None, False
    own_info = settings.get("solver_info") if isinstance(settings.get("solver_info"), dict) else {}
    own = "solver" in own_info or ("solver" in settings and "solver" not in info)
    model_type = merged.get("model_type") or "cellml"
    return (aliases or {}).get(model_type, {}).get(solver, solver), own


def kept_solve(old: dict, new: dict, inherited: dict, solvers_by_type=None,
               aliases=None) -> tuple[dict, str]:
    """``new``, a changed step's settings as the run leaves them, with the step's own solve from
    ``old`` (its settings before): its ``solver``, ``solver_info`` and ``dt``, which no run
    writes (:data:`SOLVE_SETTINGS`). When the run changes the step's model_type (its own over
    the workflow's, ``inherited``), its solver and solver_info stay only if the solver it runs
    with is its own (:func:`step_solver`) and one of ``solvers_by_type`` for the new type; else
    they are dropped, as they belong to the old backend (:func:`suited_solver` then says which
    solver the step runs with). The second item says what was dropped ("" when nothing was),
    for a notice."""
    out = dict(new)
    for key in SOLVE_SETTINGS:
        if key in old:
            out[key] = copy.deepcopy(old[key])
    was = merged_settings(inherited, old).get("model_type") or "cellml"
    now = merged_settings(inherited, new).get("model_type") or "cellml"
    solver, own = step_solver(inherited, {**old, "model_type": now}, aliases)
    if was == now or not {"solver", "solver_info"} & set(old) \
            or (own and solver in (solvers_by_type or {}).get(now, ())):
        return out, ""
    out.pop("solver", None)
    out.pop("solver_info", None)
    info = old.get("solver_info") if isinstance(old.get("solver_info"), dict) else {}
    written = info.get("solver", old.get("solver"))
    options = bool(set(info) - {"solver"})
    if not written:
        return out, (f"runs as {now} now (it ran as {was}), so its own solver options were "
                     f"dropped: they belong to {was}.")
    if options:
        return out, (f"runs as {now} now (it ran as {was}), so its own solver {written} and "
                     f"solver options were dropped: they belong to {was}.")
    return out, (f"runs as {now} now (it ran as {was}), so its own solver {written} was "
                 f"dropped: it belongs to {was}.")


def suited_solver(settings: dict, inherited: dict, solvers_by_type=None,
                  default_by_type=None, aliases=None) -> tuple[dict, str]:
    """A step's own ``settings`` with a solver its model_type can run. When the solver it runs
    with (:func:`step_solver`) comes from its workflow (``inherited``) and is not in
    ``solvers_by_type`` for the step's model_type, the step is given libcuflynx's default
    solver for that type (``default_by_type``) in ``solver``, and in ``solver_info.solver`` too
    when the workflow's solver_info names one (which would win otherwise): the only solver a
    run ever writes into a step (Q-0777). A step's own solver is left as it is. The second item
    says which solver the step runs with: why one was written, else (for a step whose own
    solver was dropped) the workflow's or the default."""
    now = merged_settings(inherited, settings).get("model_type") or "cellml"
    solver, own = step_solver(inherited, settings, aliases)
    suited = (solvers_by_type or {}).get(now)
    default = (default_by_type or {}).get(now)
    if solver and not own and suited is not None and solver not in suited and default:
        out = {**settings, "solver": default}
        wf_info = (inherited or {}).get("solver_info")
        wf_info = wf_info if isinstance(wf_info, dict) else {}
        source = f"its workflow's solver {solver}"
        if "solver" in wf_info:
            own_info = settings.get("solver_info") if isinstance(settings.get("solver_info"),
                                                                 dict) else {}
            out["solver_info"] = {**own_info, "solver": default}
            source = f"its workflow's solver_info solver {solver}"
            if settings.get("solver"):
                source += f" (which wins over the step's own solver {settings['solver']})"
        said = (f"runs as {now}, which {source} cannot run, so the step was given {default}, "
                f"the default for {now}.")
        others = sorted(k for k in wf_info if k != "solver" and k not in out.get("solver_info", {}))
        if others:
            said += (f" Its workflow's other solver options ({', '.join(others)}) still apply "
                     f"to it.")
        return out, said
    if solver and own:
        return settings, ""
    return settings, (f"It runs with its workflow's solver {solver}." if solver
                      else f"It runs with libcuflynx's default solver for {now}.")


def merged_settings(base: dict | None, over: dict | None) -> dict:
    """``over`` on top of ``base`` as libcuflynx merges a step's settings over its workflow's
    (``Workflow.step_settings``): one level of dict merge."""
    out = copy.deepcopy(base or {})
    for key, value in (over or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = {**out[key], **copy.deepcopy(value)}
        else:
            out[key] = copy.deepcopy(value)
    return out


def own_settings(inherited: dict, own: dict, new: dict, edited) -> dict:
    """A changed step's own settings when its panel's run writes only what the user changed.

    ``own`` (the step's settings before) with, from ``new`` (the run's settings in full), only
    the panel settings named in ``edited``: a top-level key of that name, a key of that name in
    any options block (``optimiser_options``, ``sa_options``, ...), or ``block.key``, that key
    of that block only. An edited key the run no longer gives is removed; one now equal to the
    workflow's (``inherited``) is removed so the step inherits it again. A ``debug_<block>``
    takes the edits of its block (from the run's ``debug_`` copy, or its block when it writes
    none), where the step runs with one (libcuflynx puts it over, or in place of, the block
    under DEBUG); one the step does not have is not added. ``solver_info`` is no panel's: the
    step keeps its own."""
    edited = set(edited) | ({"fd_rel_step"} if "rel_step" in edited else set())
    plain = {k for k in edited if "." not in k}
    dotted = {}
    for name in edited - plain:
        block, sub = name.split(".", 1)
        dotted.setdefault(block, set()).add(sub)
    runs_with = merged_settings(inherited, own)

    def subs(key):
        return plain | dotted.get(key.removeprefix("debug_"), set())

    out = copy.deepcopy(own)
    for key in set(new) | set(runs_with):
        if key == "solver_info" or (key.startswith("debug_") and key not in runs_with):
            continue
        given, mine = new.get(key), own.get(key)
        if given is None and key.startswith("debug_") and new.get("DEBUG"):
            given = new.get(key.removeprefix("debug_"))  # a run that writes no debug_ copy
        if key in plain:
            if key in new:
                out[key] = copy.deepcopy(given)
            else:
                out.pop(key, None)
        elif isinstance(given, dict) and isinstance(mine, (dict, type(None))):
            block = dict(mine or {})
            for sub in subs(key) & (set(given) | set(block)):
                if sub in given:
                    block[sub] = copy.deepcopy(given[sub])
                else:
                    block.pop(sub, None)
            if block or key in own:
                out[key] = block
    for key in list(out):
        value, base = out[key], inherited.get(key)
        if isinstance(value, dict) and isinstance(base, dict):
            for sub in [k for k in value if (k in subs(key) or key in plain)
                        and k in base and value[k] == base[k]]:
                value.pop(sub)
            if not value and own.get(key) != value:
                out.pop(key)
        elif key in plain and key in inherited and value == base:
            out.pop(key)
    return out


def kept_obs_data(old: dict, new: dict, settings: dict) -> bool:
    """Whether a UQ step may keep obs_data ``old`` in place of ``new``, the run's copy of it
    with an MLE ``cost_type`` on every item: whether ``old``, each item without a cost type
    given the one libcuflynx gives it (``paramID.ensure_mle_cost_type_for_bayesian_inner``: the
    first options block of the step's ``settings`` that names one, else ``gaussian_MLE``), is
    ``new``."""
    blocks = (("debug_optimiser_options", "debug_UQ_options") if settings.get("DEBUG")
              else ()) + ("optimiser_options", "UQ_options")
    fallback = next((settings[b]["cost_type"] for b in blocks
                     if isinstance(settings.get(b), dict) and settings[b].get("cost_type")),
                    "gaussian_MLE")
    filled = copy.deepcopy(old)
    for item in data_items_of(filled):
        if isinstance(item, dict):
            item.setdefault("cost_type", fallback)
    return filled == new


def same_file_content(folder: str, old: str, new: str) -> bool:
    """Whether workflow paths ``old`` and ``new`` (relative to ``folder``) name files with the
    same JSON, or the same bytes when either is not JSON."""
    def read(rel):
        with open(os.path.join(folder, rel), "rb") as handle:
            data = handle.read()
        try:
            return json.loads(data)
        except ValueError:
            return data
    try:
        return read(old) == read(new)
    except OSError:
        return False


def fitted_to(result: dict | None, step: dict | None, folder: str, files: dict) -> dict:
    """``{key: True | False | None}`` for each input ``key`` of ``files`` (``{key: [paths]}``):
    whether a calibration was fitted to one of those files, by the input its step result
    records (``result["inputs"][key]``, a path and the sha256 it had), else by the file its
    ``step`` names in the workflow file in ``folder``. None when neither says."""
    def one(key, paths):
        recorded = ((result or {}).get("inputs") or {}).get(key)
        recorded = recorded if isinstance(recorded, dict) else {}
        sha = recorded.get("sha256")
        if sha and sha in [_file_sha256(p) for p in paths]:
            return True
        # the file fitted: where the result says, or (a study moved since) where the step does
        fitted = [os.path.join(folder, p) for p in (recorded.get("path"), (step or {}).get(key))
                  if isinstance(p, str)]
        if sha:
            # one edited since is not what was fitted
            fitted = [p for p in fitted if _file_sha256(p) == sha]
        if not fitted:
            return False if sha else None
        return any(same_file_content(folder, fitted[0], p) for p in paths)

    return {key: one(key, [p for p in paths if p]) for key, paths in files.items()}


def _file_sha256(path: str) -> str | None:
    try:
        with open(path, "rb") as handle:
            return hashlib.sha256(handle.read()).hexdigest()
    except OSError:
        return None


def file_style(data: bytes) -> dict:
    """How a JSON file's bytes are written, to write it again the same way: its indent
    (:func:`file_indent`), line ending, byte-order mark, and whether it escapes every
    non-ASCII character (``ascii``: it has none written as itself). A new file (``b""``): an
    indent of 1, LF, no BOM, escaped."""
    text = data.decode("utf-8-sig")
    return {"indent": file_indent(text), "newline": "\r\n" if "\r\n" in text else "\n",
            "bom": "\ufeff" if data.startswith(b"\xef\xbb\xbf") else "", "ascii": text.isascii()}


def file_indent(text: str):
    """The JSON indent ``text`` uses: its first indented line's leading whitespace (a tab, or
    a number of spaces); 1 for none."""
    match = re.search(r"\n([ \t]+)\S", text or "")
    if not match:
        return 1
    lead = match.group(1)
    return lead if "\t" in lead else len(lead)


def options(settings: dict, reserved=(), keep=()) -> dict:
    """A panel's settings without the keys that are CUFLynx's own (except those in ``keep``)."""
    return {k: v for k, v in (settings or {}).items()
            if (k in keep or k not in _PANEL_ONLY) and k not in reserved and v is not None}


def first_description(step_id: str) -> str:
    """The description of a calibration a sensitivity or UQ run makes first, for its step
    ``step_id`` ("run a calibration first"): how the Workflow view tells it from a
    calibration of the user's own, which the step may be at too."""
    return f"calibrated first for step {step_id}"


def set_entries(values: dict, qnames, reason: str) -> list[dict]:
    """Set-step entries for ``qnames`` (in that order) that ``values`` gives."""
    set_value = ca_from("calibration_workflow.builder", "set_value")
    return [set_value(q, float(values[q]), reason=reason)
            for q in dict.fromkeys(qnames) if q in values and values[q] is not None]


class Plan:
    """The steps one GUI run adds, and how the runner runs them."""

    def __init__(self, builder, working_dir: str, edit: str | None = None):
        self.builder = builder
        self.working_dir = working_dir
        self.added: list[str] = []
        #: The step this run changes (:func:`edited_step`); None when it adds one.
        self.edit = edit
        #: The workflow's steps before this run, by id.
        self.before = {s["id"]: s for s in file_steps(builder)}
        #: The workflow file's bytes before this run (b"" for a new one).
        try:
            with open(self.path, "rb") as handle:
                self.bytes_before = handle.read()
        except OSError:
            self.bytes_before = b""
        #: Every step the run runs, in CA's order (set by :meth:`write` when changing a step).
        self.run_steps: list[str] | None = None
        #: What writing the steps left out or added, for the user (:func:`kept_solve`,
        #: :func:`suited_solver`).
        self.notices: list[str] = []
        #: What the step's box warns of once it has run, kept with its result.
        self.warning: str | None = None
        #: What :func:`kept_solve` dropped from the changed step, by step id.
        self._dropped: dict[str, str] = {}

    def main_id(self, label: str) -> str:
        """The id of the run's own step: the step it changes, else a new ``<label>-<n>``."""
        return self.edit or self.new_id(label)

    def first_id(self, label: str, key: str, for_step: str) -> str:
        """The id of a calibration the run makes first for its step ``for_step`` (whose
        ``key`` names it). When changing a step whose ``key`` is the calibration made first
        for it (:func:`first_description`) and no other step takes from it, that calibration
        is changed too, rather than left behind unused; a calibration of the user's own is
        never replaced."""
        old = self.edit and self.before.get(self.edit, {}).get(key)
        was = self.before.get(old) or {}
        if old and was.get("description") == first_description(for_step):
            before = list(self.before.values())
            others = (s for s in before if s["id"] not in (self.edit, old))
            if not any(r == old for s in others for _, r in references(s, steps=before)):
                return old
        return self.new_id(label)

    def _drop_unused_points(self) -> None:
        """Remove the point set steps the changed step took from that nothing takes from now."""
        old = self.before.get(self.edit) or {}
        now = file_steps(self.builder)
        used = {r for s in now for _, r in references(s)}
        for _, source in references(old):
            was = self.before.get(source) or {}
            if was.get("kind") == "set" and was.get("point") and source not in used \
                    and source in self.builder.steps:
                self.builder.remove_step(source)

    def add(self, adder: str, step_id: str, *args, **kwargs) -> str:
        try:
            getattr(self.builder, adder)(step_id, *args, **kwargs)
        except (ValueError, TypeError) as exc:
            raise StudyWorkflowError(f"the study workflow refused step {step_id}: {exc}") from exc
        self.added.append(step_id)
        return step_id

    def new_id(self, label: str) -> str:
        return next_id(self.builder, label, self.run_dir)

    def add_set(self, kind: str, entries: list[dict]) -> str | None:
        """A set step of ``entries``, its id labelled by ``kind`` (:data:`LABELS`). It is only
        the point a later step starts from or analyses at, so it is written ``point: true``
        where the CA has that key (:func:`point_steps`), and stays out of the merged target."""
        if not entries:
            return None
        point = {"point": True} if point_steps() else {}
        return self.add("add_set", self.new_id(LABELS[kind]), entries, **point)

    @property
    def step(self) -> str:
        """The step whose results the panel reads: the last one added."""
        return self.added[-1]

    #: Set for a run into a workflow that is not one of the working dir's study workflows
    #: (one opened from elsewhere, such as a module-library workflow): its own run directory
    #: and module libraries.
    external_run_dir: str | None = None
    module_library_dirs: list = []

    @property
    def run_dir(self) -> str:
        return self.external_run_dir or run_dir(self.path, self.builder.name, self.working_dir)

    def step_dir(self, step_id: str | None = None) -> str:
        return os.path.join(self.run_dir, step_id or self.step)

    @property
    def path(self) -> str:
        """The workflow file. A str, though CA's ``WorkflowBuilder.path`` is a ``pathlib.Path``
        in newer libcuflynx: it goes into the runner's JSON config and is compared with the
        paths read back from it."""
        return os.fspath(self.builder.path)

    def write(self) -> str:
        """Write the workflow. When the run changes a step, the steps it added go just above
        that step, and :attr:`run_steps` is that step, what it now takes from that the run
        added, and every step below it that takes from it, in CA's order.

        A read-only workflow file is never written to: the builder writes a temporary file
        beside it instead (so its relative paths resolve the same), which is compared with it
        and removed. A run that leaves it as it was goes on with it untouched; one that would
        change it is refused (StudyWorkflowError), with the builder's data and functions files
        and its record of them put back as they were. In a read-only folder, where no
        temporary file can be made, every run is refused."""
        if _locked_mode(self.path) is None:
            return self._write(self.path)
        real, directory = self.path, os.fspath(self.builder.directory)
        files = _builder_files(directory)
        try:
            handle, temp = tempfile.mkstemp(prefix=".", suffix=".json", dir=directory)
        except OSError:
            # no cause: callers that show the cause would show the temporary file's name
            raise StudyWorkflowError(
                f"{real} and its folder {directory} are read-only, so the changes were not "
                f"saved: make the folder and the file writable and save again") from None
        os.close(handle)
        own = self.builder._path
        kept = False
        try:
            self.builder._path = temp
            try:
                self._write(temp)
            finally:
                self.builder._path = own
            with open(temp, "rb") as written:
                kept = _holds(real, written.read())
            if kept:
                _rename_record(directory, temp, real)
        finally:
            with contextlib.suppress(OSError):
                os.remove(temp)
            if not kept:
                _put_back(files, directory)
        if not kept:
            raise _read_only(real)
        return real

    def _write(self, path: str) -> str:
        """Write the workflow to ``path`` (the builder writes to its own path, which
        :meth:`write` points at ``path``)."""
        try:
            if self.edit:
                self._drop_unused_points()
            self.builder.write()
        except (ValueError, OSError) as exc:
            raise StudyWorkflowError(f"the study workflow was not written: {exc}") from exc
        if self.edit:
            new = [s for s in self.added if s not in self.before]
            if new:
                move_before(path, new, self.edit)
            self._keep_drawn(path)
            self._keep_untouched(path)
        self._suit_solvers(path)
        if self.edit:
            raw = read_raw(path)
            wanted = set(self.added) | {self.edit} | descendants(raw, self.edit)
            order = [s.id for s in _checked(raw, path).topological_order()]
            self.run_steps = [s for s in order if s in wanted]
        return path

    #: What a changed step keeps from before when the panel's run does not say it: the arrows
    #: drawn on the chart and what goes with them.
    KEPT_KEYS = ("fixed_from", "priors_from", "emulator_from", "params_for_id_from",
                 "sensitivity_from", "store_distribution")
    #: Kept too when the step is only set up (the Workflow view's Configure dialog): its
    #: point is the arrow drawn to it, since no best fit is known before the workflow runs.
    POINT_KEYS = ("start_from", "result_from")

    #: Set when the run names the step it changes (``workflow_target`` mode ``edit``), whose
    #: panel was filled from it: the step keeps the settings the panel did not send (``sent``
    #: names those it did).
    keep_settings: bool = False
    sent: frozenset | set = frozenset()
    #: The panel settings the user changed since the panel was filled from the step
    #: (``workflow_target.edited``): when set, the step's own settings change only by those
    #: (:func:`own_settings`) and its obs_data and params_for_id only when their content did.
    edited: set | None = None
    #: The solvers each model_type can run (``solver_options``' ``solvers_by_format``): a
    #: changed step whose model_type the run changes keeps its own solver only if it is one.
    solvers_by_type: dict | None = None
    #: libcuflynx's default solver for each model_type (``solver_options``'
    #: ``default_solver_by_format``): what a step gets when its workflow's solver does not suit
    #: its model_type (:func:`suited_solver`).
    default_solver_by_type: dict | None = None
    #: The shorthands libcuflynx reads as each model_type's solver (``solver_options``'
    #: ``solver_aliases_by_format``): ``CVODE`` on a cellml step is CVODE_myokit.
    solver_aliases_by_type: dict | None = None

    def _keep_untouched(self, path: str) -> None:
        """With :attr:`edited` set, the steps this run neither adds nor changes stay as the
        file had them (CA's builder rewrites their paths), the file keeps its style
        (:func:`file_style`), and a workflow left the same is left byte for byte."""
        if self.edited is None or not self.bytes_before:
            return
        original = json.loads(self.bytes_before.decode("utf-8-sig"))
        before = {s["id"]: s for s in original.get("steps") or []}
        raw = read_raw(path)
        mine = set(self.added) | {self.edit}
        raw["steps"] = [before[s["id"]] if s["id"] in before and s["id"] not in mine else s
                        for s in raw.get("steps") or []]
        if raw == original:
            with open(path, "wb") as handle:
                handle.write(self.bytes_before)
        else:
            _write_raw(path, raw, file_style(self.bytes_before))

    def runs_with(self) -> dict:
        """The settings the changed step runs with before this run: the workflow's with the
        step's own on top (:func:`merged_settings`)."""
        original = json.loads(self.bytes_before.decode("utf-8-sig")) if self.bytes_before else {}
        step = self.before.get(self.edit) or {}
        return merged_settings(original.get("settings"), step.get("settings"))

    def own_options(self, block: str, method: str, keys) -> dict:
        """Those of ``keys`` the changed step's options ``block`` sets (its own or its
        workflow's), for a run whose panel does not show them; none for another method, or
        when :attr:`keep_settings` is off."""
        opts = (self.runs_with().get(block) or {}) if self.keep_settings else {}
        return {k: opts[k] for k in keys if k in opts} if opts.get("method") == method else {}

    def _keep_drawn(self, path: str) -> None:
        """The changed step keeps the arrows drawn to it in the Workflow view, a prior's
        objective and (:attr:`keep_settings`) its settings that the panel's run does not set;
        CA checks the result."""
        old = self.before.get(self.edit) or {}
        raw = read_raw(path)
        step = next((s for s in raw["steps"] if s["id"] == self.edit), None)
        if step is None:
            return
        ids = {s["id"] for s in raw["steps"]}
        changed = False
        keys = self.KEPT_KEYS + (self.POINT_KEYS if getattr(self, "configure_only", False)
                                 else ())
        for key in keys:
            if key in old and key not in step:
                value = old[key]
                if value == FIXED_FROM_ALL and key == "fixed_from":
                    pass  # names no step: CA reads it against the steps as they are now
                elif key in ("fixed_from", "priors_from"):
                    value = [e for e in value if _list_ref(e) in ids]
                    if not value:
                        continue
                elif isinstance(value, str) and value not in ids:
                    continue
                step[key] = copy.deepcopy(value)
                changed = True
        if self.keep_settings and self.edited is not None:
            settings = own_settings(raw.get("settings") or {}, old.get("settings") or {},
                                    step.get("settings") or {}, self.edited)
            if settings != step.get("settings"):
                if settings or "settings" in old:
                    step["settings"] = settings
                else:
                    step.pop("settings", None)
                changed = True
            folder = os.path.dirname(path)
            for key in ("obs_data", "params_for_id"):
                if key in old and step.get(key) not in (None, old[key]) \
                        and (same_file_content(folder, old[key], step[key])
                             or (key == "obs_data" and step.get("kind") == "uq"
                                 and self._mle_copy_of(folder, old[key], step[key],
                                                       merged_settings(raw.get("settings"),
                                                                       step.get("settings"))))):
                    step[key] = old[key]
                    changed = True
        elif self.keep_settings:
            settings = kept_settings(old.get("settings") or {}, step.get("settings") or {},
                                     self.sent)
            if settings != (step.get("settings") or {}):
                step["settings"] = settings
                changed = True
        settings, dropped = kept_solve(old.get("settings") or {}, step.get("settings") or {},
                                       raw.get("settings") or {}, self.solvers_by_type,
                                       self.solver_aliases_by_type)
        if dropped:
            self._dropped[self.edit] = dropped
        if settings != (step.get("settings") or {}):
            step["settings"] = settings
            changed = True
        objective = (old.get("settings") or {}).get("optimiser_options", {}).get("objective_function")
        if objective and step.get("priors_from"):
            opts = step.setdefault("settings", {}).setdefault("optimiser_options", {})
            if "objective_function" not in opts:
                opts["objective_function"] = objective
                changed = True
        if step.get("params_for_id_from") and "params_for_id" in step:
            # the run named the study's params_for_id, but the step fits what the reduction
            # keeps: CA takes one or the other
            step.pop("params_for_id")
            changed = True
        if changed:
            _checked(raw, path)
            _write_raw(path, raw)

    def _suit_solvers(self, path: str) -> None:
        """Every step this run adds or changes runs with a solver its model_type can run
        (:func:`suited_solver`), and the notices say which."""
        if not (self.solvers_by_type and self.default_solver_by_type) and not self._dropped:
            return  # no solver to check against, and nothing dropped to say
        raw = read_raw(path)
        mine = set(self.added) | ({self.edit} if self.edit else set())
        changed = False
        for step in raw.get("steps") or []:
            if step["id"] not in mine:
                continue
            settings, said = suited_solver(step.get("settings") or {}, raw.get("settings") or {},
                                           self.solvers_by_type, self.default_solver_by_type,
                                           self.solver_aliases_by_type)
            dropped = self._dropped.get(step["id"])
            if settings != (step.get("settings") or {}):
                step["settings"] = settings
                changed = True
                if dropped:
                    self.notices.append(f"Step {step['id']} {dropped}")
                self.notices.append(f"Step {step['id']} {said}")
            elif dropped:
                self.notices.append(f"Step {step['id']} {dropped} {said}")
        if changed:
            _checked(raw, path)
            _write_raw(path, raw)

    @staticmethod
    def _mle_copy_of(folder: str, old: str, new: str, settings: dict) -> bool:
        """Whether obs_data ``new`` (a UQ run's MLE copy) scores as ``old`` does in a step with
        these ``settings`` (:func:`kept_obs_data`)."""
        try:
            docs = []
            for rel in (old, new):
                with open(os.path.join(folder, rel), "rb") as handle:
                    docs.append(json.loads(handle.read()))
        except (OSError, ValueError):
            return False
        return kept_obs_data(docs[0], docs[1], settings)

    def completes(self) -> bool:
        """Whether every step outside this run has a done result, so a run whose own steps
        succeed leaves the workflow complete."""
        running = set(self.run_steps or self.added)
        for step in self.builder.to_dict().get("steps") or []:
            step_id = step.get("id")
            if step_id in running:
                continue
            if (ca_run_history.step_result(self.step_dir(step_id)) or {}).get("status") != "done":
                return False
        return True

    def runner_config(self, markers: dict) -> dict:
        """The keys a manager's config gains so it runs the step through workflow_runner.

        One step runs ``only``; a run that added several (a set step, or a calibration, then
        the step that uses it) runs ``from_step`` its first, which are the last in the file.

        ``write_calibrated``: the study's target is a CellML or external model, so a run
        writes the merged values beside it (``<stem>_calibrated_parameters.json``, and for a
        CellML the calibrated CellML) -- when it leaves the workflow complete, as CA refuses
        the write for an incomplete run (an earlier step failed or was cancelled).

        A run that changes a step runs :attr:`run_steps`, each ``only`` in turn
        (``run_steps``): the step, then what takes from it, but not the workflow's other
        steps, which ``from_step`` would run too.
        """
        if self.run_steps is not None:
            only, from_step, steps = None, None, list(self.run_steps)
        else:
            only = self.added[0] if len(self.added) == 1 else None
            from_step, steps = (None if only else self.added[0]), list(self.added)
        return {
            # a workflow opened from elsewhere writes its own calibrated values when it runs
            "write_calibrated": not self.external_run_dir and self.completes(),
            "study_step": {"workflow": self.path, "run_dir": self.run_dir,
                           "step": self.step, "steps": steps,
                           "step_dir": self.step_dir(), "edited": self.edit,
                           "warning": self.warning},
            "workflow": self.path,
            "workflow_output_dir": self.run_dir,
            "only": only,
            "from_step": from_step,
            "run_steps": steps if self.run_steps is not None else None,
            "module_library_dirs": list(self.module_library_dirs),
            "markers": markers,
        }


# ---------------------------------------------------------------------------------------
# Editing a workflow file: reorder and delete steps
# ---------------------------------------------------------------------------------------
#: The keys by which a step takes one other step.
_SINGLE_KEYS = ("emulator_from", "result_from", "sensitivity_from", "params_for_id_from",
                "start_from")
#: References a step cannot go without: a reduction reads its sensitivity step, a
#: calibration or emulation its reduction's parameters, and a figure's function takes exactly
#: the figure's inputs. Every other reference passes values, and without it the step uses the
#: model's own.
_STRUCTURAL = ("sensitivity_from", "params_for_id_from", "inputs")
#: CA's ``of`` for a set entry that scales the model's own value.
INHERITED = "inherited"


#: A ``fixed_from`` that names every earlier step whose values reach the target (CA #856).
FIXED_FROM_ALL = "all"
#: CA's ``VALUE_KINDS``: the kinds whose values pass on to later steps and reach the target.
VALUE_KINDS = ("calibration", "set", "combine", "shared_fit")


def fixed_from_all(steps: list[dict], step_id: str) -> list[str]:
    """The ids ``"fixed_from": "all"`` names for step ``step_id`` of ``steps`` (in file order),
    as CA reads it (``spec.fixed_from_entries``): every calibration, set and combine step
    listed before it, not a point step, nor one an earlier combine step takes in."""
    ids = [s["id"] for s in steps]
    earlier = [s for s in steps[:ids.index(step_id)] if step_id in ids
               and s.get("kind", "calibration") in VALUE_KINDS and not s.get("point")]
    combined = {i for s in earlier for i in s.get("combine_from") or []}
    return [s["id"] for s in earlier if s["id"] not in combined]


def fixed_from_entries(step: dict, steps: list[dict] | None = None) -> list:
    """``step``'s ``fixed_from`` entries, ``"all"`` read as the ids it names in ``steps``
    (none without them)."""
    value = step.get("fixed_from")
    if value == FIXED_FROM_ALL:
        return fixed_from_all(steps, step["id"]) if steps else []
    return value if isinstance(value, list) else [value] if value else []


def _list_ref(entry) -> str | None:
    if isinstance(entry, str):
        return entry
    if isinstance(entry, dict):
        return entry.get("step") or entry.get("from_step")
    return None


def references(step: dict, ids=None, steps: list[dict] | None = None) -> list[tuple[str, str]]:
    """``[(key, step id)]``: every step ``step`` takes something from, by CA's key
    (``scale_from`` for a set entry's ``of``, ``inputs`` for a figure's). With ``ids``, only
    references to those. A ``"fixed_from": "all"`` names the steps it reads as in the
    workflow's ``steps``, and none without them."""
    out = [(k, step[k]) for k in _SINGLE_KEYS if isinstance(step.get(k), str)]
    for key in ("fixed_from", "priors_from", "combine_from"):
        value = step.get(key)
        entries = (fixed_from_entries(step, steps) if key == "fixed_from"
                   else value if isinstance(value, list) else [value] if value else [])
        for entry in entries:
            if _list_ref(entry):
                out.append((key, _list_ref(entry)))
    for entry in step.get("set") or []:
        if isinstance(entry, dict) and isinstance(entry.get("of"), str):
            out.append(("scale_from", entry["of"]))
    if step.get("kind") == "figure":
        read = [s for source in (step.get("inputs") or {}).values() for s in source.values()]
        out += [("inputs", s) for s in dict.fromkeys(read)]
    return [(k, s) for k, s in out if ids is None or s in ids]


def _replace_ref(step: dict, key: str, old: str, new: str | None) -> None:
    """Point ``step``'s ``key`` reference to ``old`` at ``new`` (None: take it away)."""
    if key in _SINGLE_KEYS:
        if new is None:
            step.pop(key, None)
        else:
            step[key] = new
        return
    if key == "scale_from":
        for entry in step.get("set") or []:
            if isinstance(entry, dict) and entry.get("of") == old:
                entry["of"] = INHERITED if new is None else new
        return
    if key == "inputs":
        for source in step["inputs"].values():
            source.update({kind: new for kind, ref in source.items() if ref == old})
        return
    value = step.get(key)
    if value == FIXED_FROM_ALL and key == "fixed_from":
        return  # names no step: a renamed step stays in it, a deleted one drops out
    entries = value if isinstance(value, list) else [value]
    have = {_list_ref(e) for e in entries}
    kept = []
    for entry in entries:
        if _list_ref(entry) != old:
            kept.append(entry)
        elif new is not None and new not in have:
            if isinstance(entry, dict):
                entry = dict(entry, **{"step" if "step" in entry else "from_step": new})
            else:
                entry = new
            kept.append(entry)
    step[key] = kept


def source_kinds() -> dict:
    """CA's ``{key: step kinds it may name}``."""
    ensure_ca_path()
    return ca_from("calibration_workflow.spec", "SOURCE_KINDS")


def read_raw(path: str) -> dict:
    with open(path, encoding="utf-8-sig") as handle:
        return json.load(handle)


def _checked(raw: dict, path: str):
    """CA's parsed workflow of ``raw``; StudyWorkflowError with CA's reason when it refuses."""
    ensure_ca_path()
    parse_workflow = ca_from("calibration_workflow.spec", "parse_workflow")
    try:
        return parse_workflow(copy.deepcopy(raw), path=path)
    except (ValueError, KeyError, TypeError) as exc:
        raise StudyWorkflowError(str(exc)) from exc


def _locked_mode(path: str) -> int | None:
    """The permissions of the file ``path`` names (through a symbolic link) when it is
    read-only; None when it is writable or there is no file yet."""
    real = os.path.realpath(path)
    try:
        mode = stat.S_IMODE(os.stat(real).st_mode)
    except FileNotFoundError:
        return None
    return None if os.access(real, os.W_OK) else mode


def _read_only(path: str) -> StudyWorkflowError:
    return StudyWorkflowError(f"{path} is read-only, so the changes were not saved: make it "
                              f"writable and save again")


def _writable_mode(path: str) -> int | None:
    """The permissions of the file ``path`` names (through a symbolic link); None when there
    is no file yet.

    Raises:
        StudyWorkflowError: the file is read-only, so a save must not replace it.
    """
    if _locked_mode(path) is not None:
        raise _read_only(path)
    try:
        return stat.S_IMODE(os.stat(os.path.realpath(path)).st_mode)
    except FileNotFoundError:
        return None


def _record_path(directory: str) -> str:
    """CA's record of the files its builder wrote into ``directory``, by workflow file
    name."""
    return os.path.join(directory, ca_from("calibration_workflow.builder", "WRITTEN_FILES"))


def _builder_files(directory: str) -> dict[str, bytes]:
    """The files CA's builder writes beside a workflow (``data/*``, ``*_funcs.py`` and its
    record of them, :func:`_record_path`) and their bytes."""
    out = {}
    for name in (*glob.glob(os.path.join(glob.escape(directory), "data", "*")),
                 *glob.glob(os.path.join(glob.escape(directory), "*_funcs.py")),
                 _record_path(directory)):
        if os.path.isfile(name):
            with open(name, "rb") as handle:
                out[name] = handle.read()
    return out


def _put_back(files: dict[str, bytes], directory: str) -> None:
    """The builder's files as :func:`_builder_files` gave them: new ones removed, changed ones
    rewritten."""
    for name, data in _builder_files(directory).items():
        with contextlib.suppress(OSError):
            if name not in files:
                os.remove(name)
            elif files[name] != data:
                with open(name, "wb") as handle:
                    handle.write(files[name])


def _rename_record(directory: str, temp: str, path: str) -> None:
    """Give the workflow file ``path`` what CA's builder recorded (:func:`_record_path`) for
    the temporary file ``temp`` it wrote in its place, written as the builder writes it."""
    record_path = _record_path(directory)
    try:
        with open(record_path, encoding="utf-8") as handle:
            record = json.load(handle)
        entry = record["workflows"].pop(os.path.basename(temp))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return
    record["workflows"].setdefault(os.path.basename(path), {}).update(entry)
    with open(record_path, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(record, indent=1, sort_keys=True) + "\n")


def _holds(path: str, data: bytes) -> bool:
    """Whether the file ``path`` names holds ``data``."""
    try:
        with open(path, "rb") as handle:
            return handle.read() == data
    except OSError:
        return False


def _write_raw(path: str, raw: dict, style: dict | None = None) -> None:
    """Write ``raw`` to ``path`` in the file's own style (:func:`file_style`; ``style`` when
    given), through a symbolic link to the file it points to, keeping that file's permissions.
    A file that holds it already is left as it is.

    Raises:
        StudyWorkflowError: the file is read-only and would change.
    """
    if style is None:
        try:
            with open(path, "rb") as handle:
                style = file_style(handle.read())
        except OSError:
            style = file_style(b"")
    text = json.dumps(raw, indent=style["indent"], ensure_ascii=style["ascii"], allow_nan=False)
    data = (style["bom"] + (text + "\n").replace("\n", style["newline"])).encode("utf-8")
    if _holds(path, data):
        return
    mode = _writable_mode(path)
    real = os.path.realpath(path)
    tmp = f"{real}.tmp"
    with open(tmp, "wb") as handle:
        handle.write(data)
    if mode is not None:
        os.chmod(tmp, mode)
    os.replace(tmp, real)


def _order_problem(steps: list[dict]) -> str | None:
    """Why this order cannot be the order the steps run in, or None: a step above a step it
    takes from. CA runs every step after those it takes from, so the file's order is the
    run's only when no step comes before its sources."""
    ids = [s["id"] for s in steps]
    for i, step in enumerate(steps):
        for key, source in references(step, set(ids), steps):
            if ids.index(source) > i:
                return (f'step "{step["id"]}" takes from "{source}" ({key}), so it has to '
                        f'stay below it')
    return None


def move_step(path: str, step_id: str, index: int) -> dict:
    """Move ``step_id`` to position ``index`` of the workflow file; returns the new file.

    Raises:
        StudyWorkflowError: no such step, or the move would put a step above one it takes from.
    """
    raw = read_raw(path)
    steps = list(raw.get("steps") or [])
    ids = [s["id"] for s in steps]
    if step_id not in ids:
        raise StudyWorkflowError(f"the workflow has no step {step_id!r}")
    step = steps.pop(ids.index(step_id))
    steps.insert(max(0, min(int(index), len(steps))), step)
    problem = _order_problem(steps)
    if problem:
        raise StudyWorkflowError(f"{step_id} cannot go there: {problem}")
    raw["steps"] = steps
    _checked(raw, path)
    _write_raw(path, raw)
    return raw


def move_before(path: str, moved: list[str], before: str) -> None:
    """Move the steps ``moved`` (in their order) to just above ``before``."""
    raw = read_raw(path)
    steps = raw.get("steps") or []
    taken = [s for s in steps if s["id"] in moved]
    rest = [s for s in steps if s["id"] not in moved]
    at = next((i for i, s in enumerate(rest) if s["id"] == before), len(rest))
    raw["steps"] = rest[:at] + taken + rest[at:]
    if raw["steps"] != steps and _order_problem(raw["steps"]) is None:
        _write_raw(path, raw)


def delete_plan(raw: dict, step_id: str) -> dict:
    """What deleting ``step_id`` does to the others, without doing it.

    A step that takes values from a deleted step stays: that reference goes, and the step
    uses the model's own values in their place (a set entry scaling the deleted step's value
    scales the model's own, CA's ``inherited``). Only a step that cannot be without its
    source goes too: a reduction reading a deleted sensitivity step, a step taking its
    parameters from a deleted reduction, a figure drawn from a deleted step, a combine step
    left with nothing to combine.

    Returns:
        ``{"deleted": [ids, file order], "dropped": [{"step", "key", "from"}]}``.
    """
    steps = raw.get("steps") or []
    by_id = {s["id"]: s for s in steps}
    if step_id not in by_id:
        raise StudyWorkflowError(f"the workflow has no step {step_id!r}")
    doomed = {step_id}
    while True:
        dropped, more = [], set()
        for step in steps:
            if step["id"] in doomed:
                continue
            refs = references(step, doomed, steps)
            combined = [s for k, s in references(step) if k == "combine_from"]
            if any(k in _STRUCTURAL for k, _ in refs) or (
                    combined and all(s in doomed for s in combined)):
                more.add(step["id"])
            dropped += [{"step": step["id"], "key": k, "from": s} for k, s in refs]
        if not more:
            break
        doomed |= more
    return {"deleted": [s["id"] for s in steps if s["id"] in doomed], "dropped": dropped}


def delete_step(path: str, step_id: str, *, confirm: bool = False) -> dict:
    """Delete ``step_id`` from the workflow file (:func:`delete_plan`). When that deletes
    more than the step itself, or other steps lose values they take from it, nothing changes
    unless ``confirm``. Returns the plan with ``"applied"``. The steps' results stay in the
    run directory.

    Raises:
        StudyWorkflowError: no such step, every step would go, or CA refuses the result.
    """
    raw = read_raw(path)
    plan = delete_plan(raw, step_id)
    if (len(plan["deleted"]) > 1 or plan["dropped"]) and not confirm:
        return {**plan, "applied": False}
    doomed = set(plan["deleted"])
    steps = [copy.deepcopy(s) for s in raw.get("steps") or [] if s["id"] not in doomed]
    if not steps:
        raise StudyWorkflowError(
            "that would delete every step of the workflow; a workflow keeps at least one")
    by_id = {s["id"]: s for s in steps}
    for change in plan["dropped"]:
        _replace_ref(by_id[change["step"]], change["key"], change["from"], None)
    for step in steps:
        if step.get("fixed_from") == FIXED_FROM_ALL and not fixed_from_all(steps, step["id"]):
            step.pop("fixed_from")  # CA refuses an "all" that names no step
    raw = dict(raw, steps=steps)
    _checked(raw, path)
    _write_raw(path, raw)
    return {**plan, "applied": True}


#: A step id a rename may give: it names the step's results folder and data files.
STEP_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.\-]{0,63}")


def rename_step(path: str, old: str, new: str, run_dir: str | None = None) -> dict:
    """Rename step ``old`` to ``new`` in the workflow file, and every reference to it (the
    ``*_from`` keys, ``fixed_from`` / ``priors_from`` entries, a set entry's ``of``, a figure's
    ``inputs``). CA keeps a
    step's results in ``<run_dir>/<id>/`` and finds them by that name, so the folder is moved
    with it and the step keeps its results. Returns the new file.

    Raises:
        StudyWorkflowError: no such step, a name a step id cannot have, a name another step
            has (case aside: the folders would clash on Windows and macOS), or CA refuses the
            file.
    """
    new = (new or "").strip()
    raw = read_raw(path)
    steps = raw.get("steps") or []
    ids = [s["id"] for s in steps]
    if old not in ids:
        raise StudyWorkflowError(f"the workflow has no step {old!r}")
    if new == old:
        return raw
    if not STEP_ID.fullmatch(new):
        raise StudyWorkflowError(
            f"{new!r} cannot name a step: use letters, digits, '_', '.' or '-' (it names the "
            f"step's results folder), starting with a letter or digit, at most 64 characters")
    if any(i.casefold() == new.casefold() for i in ids if i != old):
        raise StudyWorkflowError(f"another step is already called {new!r}")
    folder = os.path.join(run_dir, old) if run_dir else None
    target = os.path.join(run_dir, new) if run_dir else None
    if target and os.path.exists(target) and folder and os.path.exists(folder):
        raise StudyWorkflowError(
            f"{target} already exists, from an earlier step of that name: rename it or the "
            f"folder first")
    raw = copy.deepcopy(raw)
    for step in raw["steps"]:
        if step["id"] == old:
            step["id"] = new
        for key, ref in references(step):
            if ref == old:
                _replace_ref(step, key, old, new)
    _checked(raw, path)
    _write_raw(path, raw)
    if folder and os.path.isdir(folder) and not os.path.exists(target):
        os.rename(folder, target)
    return raw


class UnknownStepError(StudyWorkflowError):
    """The workflow has no step of that id."""


def set_step_settings(path: str, step_id: str, changes: dict) -> dict:
    """Set ``changes`` over step ``step_id``'s settings in the workflow file, nothing run: a
    key with a value replaces the step's, a key with None removes it, every other setting
    stays. CA checks the workflow before it is written, and the step is then stale (its
    settings are not those it ran with). Returns the step.

    Raises:
        UnknownStepError: no such step.
        StudyWorkflowError: CA refuses the result (the file is unchanged).
    """
    raw = copy.deepcopy(read_raw(path))
    step = next((s for s in raw.get("steps") or [] if s["id"] == step_id), None)
    if step is None:
        raise UnknownStepError(f"the workflow has no step {step_id!r}")
    settings = dict(step.get("settings") or {})
    for key, value in changes.items():
        if value is None:
            settings.pop(key, None)
        else:
            settings[key] = value
    step["settings"] = settings
    _checked(raw, path)
    _write_raw(path, raw)
    return step


def set_shared_fit(path: str, step_id: str, tie: list, changes: dict) -> dict:
    """Set shared fit step ``step_id``'s ``tie`` (groups of target values fitted as one; an
    empty list removes it) and ``changes`` over its settings (as :func:`set_step_settings`). CA checks
    the workflow before it is written; the step is then stale. Returns the step.

    Raises:
        UnknownStepError: no such step.
        StudyWorkflowError: not a shared fit step, or CA refuses the result (the file is unchanged).
    """
    raw = copy.deepcopy(read_raw(path))
    step = next((s for s in raw.get("steps") or [] if s["id"] == step_id), None)
    if step is None:
        raise UnknownStepError(f"the workflow has no step {step_id!r}")
    if step.get("kind") != "shared_fit":
        raise StudyWorkflowError(f"step {step_id} is not a shared fit step")
    groups = [[n.strip() for n in group if n.strip()] for group in tie]
    groups = [list(dict.fromkeys(g)) for g in groups if g]
    if groups:
        step["tie"] = groups
    else:
        step.pop("tie", None)
    settings = dict(step.get("settings") or {})
    for key, value in changes.items():
        if value is None:
            settings.pop(key, None)
        else:
            settings[key] = value
    if settings:
        step["settings"] = settings
    else:
        step.pop("settings", None)
    _checked(raw, path)
    _write_raw(path, raw)
    return step


def set_description(path: str, text: str) -> dict:
    """Set the workflow's ``description`` in its file; an empty one removes the key. CA
    checks the workflow before it is written. Returns the new file.

    Raises:
        StudyWorkflowError: CA refuses the result (the file is unchanged).
    """
    raw = copy.deepcopy(read_raw(path))
    text = (text or "").strip()
    if text:
        raw["description"] = text
    else:
        raw.pop("description", None)
    _checked(raw, path)
    _write_raw(path, raw)
    return raw


#: A step's own data files, which a copy gets copies of (its model is shared).
_DATA_KEYS = ("obs_data", "params_for_id")


def _copy_id(step_id: str, ids) -> str:
    taken = {i.casefold() for i in ids}
    base = f"{step_id}-copy"
    new, n = base, 1
    while new.casefold() in taken:
        n += 1
        new = f"{base}{n}"
    return new


def copy_step(path: str, step_id: str) -> str:
    """Paste a copy of ``step_id`` right after it in the workflow file: a new id
    (``<id>-copy``), the same sources and settings, and its own copies of the step's data
    files (``data/<new id>_<name>``), so editing one step's obs_data or params_for_id leaves
    the other's alone. Steps taking from the original keep the original. Returns the new id.

    Raises:
        StudyWorkflowError: no such step, or CA refuses the result.
    """
    _writable_mode(path)
    raw = read_raw(path)
    steps = list(raw.get("steps") or [])
    ids = [s["id"] for s in steps]
    if step_id not in ids:
        raise StudyWorkflowError(f"the workflow has no step {step_id!r}")
    new = _copy_id(step_id, ids)
    step = copy.deepcopy(steps[ids.index(step_id)])
    step["id"] = new
    base = os.path.dirname(path)
    for key in _DATA_KEYS:
        if not isinstance(step.get(key), str):
            continue
        source = _abs(step[key], base)
        if not os.path.isfile(source):
            continue
        name = os.path.basename(source)
        if name.startswith(f"{step_id}_"):
            name = name[len(step_id) + 1:]
        os.makedirs(os.path.join(base, "data"), exist_ok=True)
        relative = os.path.join("data", f"{new}_{name}")
        shutil.copyfile(source, os.path.join(base, relative))
        step[key] = relative.replace(os.sep, "/")
    steps.insert(ids.index(step_id) + 1, step)
    raw = dict(raw, steps=steps)
    _checked(raw, path)
    _write_raw(path, raw)
    return new


def descendants(raw: dict, step_id: str) -> set[str]:
    """Every step that takes from ``step_id``, directly or through others."""
    steps = raw.get("steps") or []
    ids = {s["id"] for s in steps}
    found, changed = {step_id}, True
    while changed:
        changed = False
        for step in steps:
            if step["id"] not in found and any(s in found for _, s in references(step, ids, steps)):
                found.add(step["id"])
                changed = True
    return found - {step_id}


def steps_up_to(path: str, step_id: str) -> list[str]:
    """``step_id`` and every step it takes from, directly or through others, in CA's order:
    what "run up to this step" runs, each step alone in turn."""
    workflow = _checked(read_raw(path), path)
    workflow.step(step_id)  # CA's error for an unknown id
    wanted = workflow.ancestors()[step_id] | {step_id}
    return [s.id for s in workflow.topological_order() if s.id in wanted]


def lock():
    """Serialises edits of the workflow file (two panels starting runs at once)."""
    return _lock
