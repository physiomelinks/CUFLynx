"""Read everything a finished run left in a working dir (#255, #256).

The panels are populated by job polls today, so they only fill for a run started
in this session. A run produced by ``cuflynx-param-id``, by a generated
``run_pipeline.py``, or by the same app yesterday, is invisible: the files are
all there and nothing reads them.

Every artefact already has a directory-keyed reader in :mod:`ca_run_history`.
This is the one place that calls all of them, so a caller asks once and is told
both what was found and what was not.

Deliberately tolerant. A directory may hold a calibration and no UQ, an emulator
and nothing else, or results from a different model entirely -- none of which is
an error, and any of which would make a stricter reader refuse a folder the user
can see perfectly well. Whatever is unreadable is reported by name in ``missing``
rather than raising, so the UI can say what it could not load.
"""
from __future__ import annotations

import glob
import json
import os
import re

import ca_run_history
import study_manifest
import study_workflow
import working_dir
import mcmc_progress
import run_requests

#: What a caller can ask for, and the order the summary lists them in.
SECTIONS = ("calibration", "progress", "sensitivity", "uq", "emulator")

COVERAGE_FILE = ca_run_history.PREDICTIVE_COVERAGE_FILE
PREDICTIVE_FILE = ca_run_history.PREDICTIVE_FILE
SERIES_FILE = ca_run_history.PREDICTIVE_SERIES_FILE


#: Files that mark a directory as holding a finished run.
_RUN_MARKERS = ("best_param_vals.npy", "mcmc_chain.npy", "best_cost.npy")


def list_run_dirs(output_dir: str) -> list:
    """Every finished run under ``output_dir``, newest first.

    One working dir very often holds several: a study fitted to three
    datasets writes three sibling run directories, and ``find_run_dir`` returns
    exactly one of them. Loading that one silently is how a panel ends up
    describing a different dataset than the user thinks they are looking at, so
    the caller is given the whole list and told which was chosen.
    """
    if not output_dir or not os.path.isdir(output_dir):
        return []

    found = []
    candidates = [output_dir]
    try:
        candidates += [entry.path for entry in os.scandir(output_dir) if entry.is_dir()]
    except OSError:
        return []

    for path in candidates:
        newest = None
        for marker in _RUN_MARKERS:
            marker_path = os.path.join(path, marker)
            if os.path.isfile(marker_path):
                stamp = os.path.getmtime(marker_path)
                newest = stamp if newest is None else max(newest, stamp)
        if newest is not None:
            found.append({"path": path, "name": os.path.basename(path) or path,
                          "modified": newest})
    found.sort(key=lambda run: run["modified"], reverse=True)
    return found


def _safely(name, read, missing):
    """Run one reader, recording rather than raising when it cannot.

    A directory that half-loads is far more useful than one that refuses: the
    panels that can fill, fill, and the rest are named.
    """
    try:
        return read()
    except Exception as exc:  # noqa: BLE001 - one bad artefact must not lose the rest
        missing.append("%s (%s)" % (name, exc))
        return None


def _calibration(output_dir, file_prefix, missing):
    best = _safely("best parameter values",
                   lambda: ca_run_history.best_param_values(output_dir), missing)
    return {
        "best": best,
        "modifiers": _safely("modifiers",
                             lambda: ca_run_history.modifiers(output_dir), missing),
        "error_vectors": _safely(
            "error vectors", lambda: ca_run_history.error_vectors(output_dir), missing),
        # None, not an empty result, when the run had no held-out data (CA #535).
        "validation": _safely(
            "validation", lambda: ca_run_history.validation_results(output_dir), missing),
        "calibrated_model": _safely(
            "calibrated model", lambda: _calibrated_model(output_dir, file_prefix), missing),
    }


def _calibrated_model(output_dir, file_prefix):
    """``<prefix>_calibrated.cellml``, found even when the caller could not name the prefix.

    The convention is ``file_prefix``-driven, and the frontend passes the *loaded model's*
    name -- which is empty in exactly the case this feature exists for: opening a directory
    before any model is loaded. So the lookup returned None and the calibrated model went
    unreported for a folder that had one sitting at its top level.

    Falling back to the file itself rather than parsing a prefix out of the run directory's
    name: run directories are ``<method>_<prefix>_<hash>_obs_data`` and a prefix may itself
    contain underscores, so that split has no unambiguous answer. The file does.
    """
    named = ca_run_history.calibrated_model_path(output_dir, file_prefix)
    if named:
        return named
    matches = sorted(glob.glob(
        os.path.join(output_dir, f"*{ca_run_history.CALIBRATED_SUFFIX}")))
    # More than one means several studies shared this directory, and picking one would be
    # picking a model for results it may not belong to. Reported as absent instead.
    return matches[0] if len(matches) == 1 else None


def _newest(paths):
    """The most recently modified of ``paths``, or None."""
    existing = [q for q in paths if os.path.isfile(q)]
    if not existing:
        return None
    return max(existing, key=os.path.getmtime)


# The obs_data snapshot is JSON and the params_for_id snapshot is CSV, so the stamp has to
# be readable off either or the pairing sees only half the run.
_STAMP = re.compile(r"_(\d{6}_\d{6})\.(?:json|csv)$")


def _stamped(paths):
    """``{stamp: path}`` for the snapshots whose name carries a run stamp."""
    out = {}
    for q in paths:
        match = _STAMP.search(os.path.basename(q))
        if match:
            out[match.group(1)] = q
    return out


def _snapshot_pair(run_dir):
    """The obs_data and params_for_id the run finished with, as a matched pair.

    Chosen by the stamp in the filename, **not** by mtime. On a real run directory all four
    snapshots carried the same mtime to the microsecond -- CA writes them in one go -- so
    "newest file" was decided by whatever order the glob happened to return, and the obs_data
    of one run was paired with the params_for_id of another. Two files that were never used
    together, presented as the study.

    The stamp is the run's own, so it orders them and it pairs them. A params_for_id with no
    matching obs_data stamp falls back to its own newest rather than to nothing: half a study
    is still worth reporting, and the caller can see the two stamps differ.

    The two snapshots are not the same file type. CA writes the obs_data snapshot as JSON
    and the params_for_id snapshot as **CSV** -- ``SN_full_params_for_id_260825_102226.csv``
    -- because that is the format params_for_id is authored in. Globbing both as ``.json``
    matched no params_for_id snapshot that CA has ever written, in any run directory, so
    every loaded study reported ``params_for_id: null``. Both extensions are accepted here:
    csv is what CA writes today, and a study that has been through a JSON-producing path
    should still be readable.
    """
    obs_paths = glob.glob(os.path.join(run_dir, "*_obs_data_*.json"))
    par_paths = (glob.glob(os.path.join(run_dir, "*_params_for_id_*.csv"))
                 + glob.glob(os.path.join(run_dir, "*_params_for_id_*.json")))
    obs_by_stamp = _stamped(obs_paths)
    par_by_stamp = _stamped(par_paths)
    if not obs_by_stamp and not par_by_stamp:
        return _newest(obs_paths), _newest(par_paths)

    stamps = sorted(set(obs_by_stamp) | set(par_by_stamp), reverse=True)
    # Prefer the newest stamp that has both halves; that is the run that completed.
    for stamp in stamps:
        if stamp in obs_by_stamp and stamp in par_by_stamp:
            return obs_by_stamp[stamp], par_by_stamp[stamp]
    newest = stamps[0]
    return obs_by_stamp.get(newest), par_by_stamp.get(newest)


def _study(output_dir, run_dir, file_prefix, missing, manifest=None):
    """The inputs the run was made from, so a loaded directory is a study and not just
    a set of result panels.

    A run directory keeps timestamped snapshots of the obs_data and params_for_id it
    actually used -- ``<hash>_obs_data_<yymmdd_HHMMSS>.json`` -- which is what makes a
    finished run re-openable at all. The newest snapshot in the chosen run is the one that
    run finished with; earlier ones are from re-runs against the same directory.

    The model is resolved by ``file_prefix`` rather than by picking whatever CellML is
    lying about: a directory may hold artefacts from several studies (this is ordinary --
    working dirs get reused), and attaching one study's model to another's results
    produces numbers that look right.

    A manifest changes both of those from a search into a reading. ``model`` is taken
    from it outright -- the whole contract of the file is that a declaration is believed
    -- and it is the only way to reach a model that lives outside the study directory,
    which is where a CA pipeline's ``generated_models/`` actually is. ``params_for_id``
    prefers the run's own snapshot, because that is the copy the run was made from, and
    falls back to the declaration for a study that has been trained but not yet
    calibrated and so has no run to snapshot.
    """
    declared = manifest or {}
    prefix = file_prefix or declared.get("file_prefix") or _prefix_from_calibrated_model(
        output_dir)
    generated = None
    if prefix:
        # The working dir's own copy of the model first (the version stored last, from
        # inputs/index.json), then a conversion stored there, then CA's
        # generated_models/ (also the older CUFLynx layout).
        for kind in ("model", f"generated_models/{prefix}"):
            found = working_dir.latest(output_dir, kind, f"{prefix}.cellml")
            if found is not None:
                generated = str(found)
                break
        candidate = os.path.join(output_dir, "generated_models", prefix)
        if not generated and os.path.isdir(candidate):
            models = sorted(glob.glob(os.path.join(candidate, "*.cellml")))
            generated = models[0] if len(models) == 1 else None

    # CA's own generation step writes the fitted model *as* the generated model, so a
    # directory produced by cuflynx-param-id has one there and no `*_calibrated.cellml`
    # at all. `generated` above already found it when there is exactly one CellML in the
    # prefix's folder; this names it when the folder holds more than the model.
    # A manifest written during a run declares the model it started from: the calibrated one
    # this app writes appears only after the run's last record. So a declared model that is
    # still the base model gives way to a calibrated one sitting where this app puts it.
    declared_model = declared.get("model")
    if declared_model and declared_model == declared.get("base_model"):
        declared_model = (ca_run_history.calibrated_model_path(output_dir, prefix)
                          or declared_model)
    model = (declared_model
             or generated
             or ca_run_history.ca_calibrated_model(output_dir, prefix)
             or _calibrated_model(output_dir, file_prefix))

    obs = params = None
    if run_dir and os.path.isdir(run_dir):
        obs, params = _snapshot_pair(run_dir)
    obs = obs or declared.get("obs_data")
    params = params or declared.get("params_for_id")
    # A run in a working dir keeps no copies of its inputs: ``inputs/`` holds them.
    obs = obs or _stored_input(output_dir, "obs_data")
    params = params or _stored_input(output_dir, "params_for_id")

    # Looked for in the working dir, which is where a generated pipeline bundle puts
    # it. Absent is ordinary -- a run started from this app has never written one -- so it
    # is reported rather than treated as a fault.
    user_inputs = declared.get("user_inputs") if declared.get("user_inputs") and \
        os.path.isfile(declared["user_inputs"]) else None
    # The version stored last (inputs/index.json), CA's dated archives in
    # inputs/user_inputs/, or one at the top of an older folder.
    stored = working_dir.latest(output_dir, "user_inputs")
    user_inputs = user_inputs or _newest(
        [str(stored)] * (stored is not None)
        + [path for folder in (os.path.join(output_dir, "inputs", "user_inputs"), output_dir)
           for pattern in ("*.yaml", "*.yml")
           for path in glob.glob(os.path.join(folder, pattern))
           if os.path.basename(path).startswith("user_inputs") or folder != output_dir]
    )

    return {
        "model": model,
        "no_model": None,  # filled by _with_stored_model
        "model_is_calibrated": bool(model) and model.endswith(
            ca_run_history.CALIBRATED_SUFFIX),
        "obs_data": obs,
        "params_for_id": params,
        "user_inputs": user_inputs,
        "file_prefix": prefix,
    }


def _holds_only_stored_inputs(output_dir):
    """True when ``output_dir`` holds nothing but what uploading inputs writes: ``inputs/``
    with only its index and the upload kinds' folders (``working_dir.UPLOAD_KINDS``), and
    hidden files; also the ``inputs/`` of the one-copy working dir it is in, where its
    inputs and workflows are stored. Anything else (a run's folders, a workflow, a manifest,
    a workflow run in ``inputs/workflows/``, a file not known here) may be a run, whose
    model is never replaced by a stored one (#742)."""
    def only(directory, names):
        return not os.path.isdir(directory) or all(
            entry.name in names or entry.name.startswith(".") for entry in os.scandir(directory))

    stored = {working_dir.INDEX, *working_dir.UPLOAD_KINDS}
    root = working_dir.one_copy(output_dir)
    return (only(output_dir, {working_dir.INPUTS})
            and only(os.path.join(output_dir, working_dir.INPUTS), stored)
            and (root is None or only(os.path.join(root, working_dir.INPUTS), stored)))


def _with_stored_model(output_dir, result, no_run):
    """A folder with no run at all (``no_run``: it holds only stored inputs, see
    :func:`_holds_only_stored_inputs`) whose working dir stores models of one name opens
    that model, also over another open model, as a folder with a run opens its own study
    (#742). Any other folder opens only the model its results name, never one stored
    beside them. Else ``study.no_model`` says why no model opened."""
    study = result.get("study")
    if study is None or study.get("model"):
        return
    files = working_dir.stored_models(output_dir)
    names = sorted({os.path.splitext(name)[0] for name in files})
    if no_run and len(names) == 1:
        model = working_dir.latest(output_dir, "model", f"{names[0]}.cellml")
        if model is not None:
            study.update(model=str(model), file_prefix=names[0], model_is_calibrated=False)
            return
    study["no_model"] = _why_no_model(study.get("file_prefix"), files, names, no_run)


def _why_no_model(prefix, files, names, no_run):
    """Why a folder opened no model, in words for the load's message."""
    if no_run and len(names) > 1:
        return ("the working dir stores models of several names (%s), so none was chosen"
                % ", ".join(names))
    if no_run and names:
        return "the working dir stores only %s, and Load opens a CellML model" % ", ".join(files)
    if names and prefix not in names:
        # the open model's name (``prefix``) is not one the folder stores
        return ("the folder holds more than a stored model, obs_data and params_for_id (a run, "
                "a workflow or other files) and names no model, so the stored %s was not "
                "opened beside them" % ", ".join(files))
    if prefix:
        return f"no CellML model named {prefix} is in the folder"
    return "the folder holds no model"


def _stored_input(output_dir, kind):
    """The newest ``kind`` input in the working dir's ``inputs/``, or None (also for a
    libcuflynx without working dirs)."""
    try:
        from ca_imports import ca_from, ensure_ca_path  # noqa: PLC0415

        ensure_ca_path()
        return ca_from("utilities.cuflynx_study", "latest_input")(output_dir, kind)
    except Exception:  # noqa: BLE001 - an older CA, or a dir that is not a working dir
        return None


def _prefix_from_calibrated_model(output_dir):
    """The study's prefix, taken from the one artefact that carries it unambiguously.

    Run directories are ``<method>_<prefix>_<hash>_obs_data`` and a prefix may itself
    contain underscores, so splitting those has no single answer. The calibrated model's
    name does -- and the parsing lives with the naming, in ``ca_run_history``.
    """
    matches = sorted(glob.glob(
        os.path.join(output_dir, f"*{ca_run_history.CALIBRATED_SUFFIX}")))
    if len(matches) != 1:
        return None
    return ca_run_history.prefix_from_calibrated_model(matches[0])


def _progress(run_dir, output_dir, missing):
    """The per-generation history the Progress tab draws.

    The result files say where a calibration *ended*; this is how it got there,
    and it is written by every run into the same directory. Left out, a loaded
    calibration showed its best fit and an empty Progress tab -- which reads as
    "this run recorded nothing", not as "nobody asked for it".

    Read from the chosen run directory, so the history belongs to the run whose
    best fit is being shown beside it rather than to whichever run
    ``read_run_history`` would have resolved for itself.
    """
    return _safely(
        "progress history",
        lambda: ca_run_history.progress_history(run_dir or output_dir),
        missing,
    )


def _sensitivity(output_dir, missing, declared=None):
    """Local and Sobol results: the working dir's own, else the study's declared ones.

    The working dir's are in ``sensitivity/`` (at its top level in an older folder). CA
    writes sensitivity results to ``sa_options.output_dir``; the study manifest records
    where each analysis actually went, newest first. A local result says whether it can be
    wrong (``may_be_wrong``, :func:`direct_local_may_be_wrong`).
    """
    def first(reader, method):
        for directory in (os.path.join(output_dir, working_dir.SENSITIVITY), output_dir):
            found = reader(directory) if os.path.isdir(directory) else None
            if found:
                return found, directory
        for entry in declared or []:
            if entry.get("method") in (method, None):
                found = reader(entry["dir"])
                if found:
                    return found, entry["dir"]
        return None, None

    def local():
        found, directory = first(ca_run_history.local_sensitivity, "local")
        if found:
            entry = next((e for e in declared or [] if "local" in _analyses(e)
                          and os.path.realpath(e["dir"]) == os.path.realpath(directory)), None)
            found["may_be_wrong"] = direct_local_may_be_wrong(found, entry)
        return found

    return {
        "local": _safely("local sensitivity", local, missing),
        "sobol": _safely("Sobol indices",
                         lambda: first(ca_run_history.sobol_indices, "sobol")[0], missing),
    }


def _analyses(entry: dict) -> list:
    """The methods a manifest entry's directory holds (``analyses``, else its ``method``)."""
    return list(entry.get("analyses") or [entry.get("method")])


#: The first releases whose local sensitivities are right for data outside experiment 0's
#: first sub-experiment (#741): CUFLynx for a direct run, libcuflynx for a workflow step and
#: for a direct run with AD (circulatory_autogen #974).
LOCAL_SA_FIXED_IN = {"cuflynx": (0, 8, 0), "libcuflynx": (0, 9, 3)}
#: When libcuflynx 0.9.3 reached PyPI: a workflow step that finished before it ran an
#: older libcuflynx (a step's ``finished`` is local time, so this is good to a time zone).
LIBCUFLYNX_FIXED_RELEASED = 1798196521.0  # 2026-12-25T11:02:01Z
#: An output row's (experiment, sub-experiment): ``var^{e,s} [op]`` (a direct run) or
#: ``item (Exp<e>, Sub<s>)`` (libcuflynx).
_SUBEXPERIMENT_LABEL = re.compile(r"\^\{(\d+),(\d+)\}|\(Exp(\d+), Sub(\d+)\)")


def _before_fix(version, package: str) -> bool:
    """True when ``version`` is a ``package`` release before :data:`LOCAL_SA_FIXED_IN`, or
    is not a release at all (none was recorded)."""
    match = re.match(r"(\d+)\.(\d+)\.(\d+)", str(version or ""))
    return match is None or tuple(map(int, match.groups())) < LOCAL_SA_FIXED_IN[package]


def _outside_first_subexperiment(local: dict) -> bool:
    """Whether any of a local result's rows is outside experiment 0's first sub-experiment,
    read from their labels; True when no label says. Before the fix of #741 every item was
    divided by its value there, so only rows all in (0, 0) were right."""
    pairs = [tuple(g for g in match.groups() if g is not None)
             for match in map(_SUBEXPERIMENT_LABEL.search,
                              map(str, local.get("output_names") or [])) if match]
    return not pairs or any(pair != ("0", "0") for pair in pairs)


def _rows_can_be_wrong(local: dict, may_be_ad: bool) -> bool:
    """Whether a result from before the fix of #741 can have wrong rows: one outside experiment
    0's first sub-experiment, or any row of an AD result. Before the fix, CasADi gave every
    row the protocol's last sub-experiment's sensitivities (circulatory_autogen #970), so
    rows in (0, 0) were wrong too when the protocol had more sub-experiments, which the rows
    cannot show."""
    return may_be_ad or _outside_first_subexperiment(local)


def _step_may_be_ad(step_result: dict) -> bool:
    """Whether a workflow step's local result may be CasADi's: its ``sa_options`` say AD, or
    name no method (the backend's analytic arm) on a CasADi solver; True when the step
    records no settings."""
    settings = step_result.get("settings")
    if not isinstance(settings, dict):
        return True
    method = str((settings.get("sa_options") or {}).get("gradient_method") or "auto").upper()
    if method != "AUTO":
        return method == "AD"
    return "casadi" in json.dumps([step_result.get("solver_info"), settings.get("solver_info"),
                                   settings.get("model_type")], default=str).lower()


def direct_local_may_be_wrong(local: dict, entry: dict | None) -> bool:
    """Whether a reopened direct local result can be wrong (#747): its rows can be wrong
    (:func:`_rows_can_be_wrong`; AD unless the entry names another method), and the study
    manifest's entry for its directory (``entry``, which ``sensitivity_runner`` records) names
    no CUFLynx since the fix, or ``AD`` with a libcuflynx before it. A result without an entry
    predates the record, so counts as old."""
    entry = entry or {}
    if not _rows_can_be_wrong(local, entry.get("gradient_method") in (None, "AD")):
        return False
    return _before_fix(entry.get("cuflynx_version"), "cuflynx") or (
        entry.get("gradient_method") == "AD"
        and _before_fix(entry.get("libcuflynx_version"), "libcuflynx"))


def step_local_may_be_wrong(local: dict, step_result: dict) -> bool:
    """Whether a workflow step's local result can be wrong (#747): its rows can be wrong
    (:func:`_rows_can_be_wrong`, :func:`_step_may_be_ad`), and the step finished before
    libcuflynx 0.9.3 was released or its run directory's latest run (``workflow_result.json``) used an older libcuflynx. A step
    records no version of its own; the latest run's stands for it, so a wrong step loses its
    note once another step of the run is run on a libcuflynx since the fix (or a right one
    gains it after a downgrade). The run directory is the one above ``step_dir``, or above
    ``sensitivity_dir`` for a libcuflynx before 0.9.0, which writes no ``step_dir``."""
    if not _rows_can_be_wrong(local, _step_may_be_ad(step_result)):
        return False
    finished = _iso_time(step_result.get("finished"))
    if finished is None or finished < LIBCUFLYNX_FIXED_RELEASED:
        return True
    sensitivity_dir = step_result.get("sensitivity_dir")
    step_dir = step_result.get("step_dir") or (
        os.path.dirname(os.path.normpath(sensitivity_dir)) if sensitivity_dir else None)
    run = ca_run_history.workflow_result(os.path.dirname(step_dir)) if step_dir else None
    return run is not None and _before_fix(run.get("libcuflynx_version"), "libcuflynx")


def _uq(output_dir, run_dir, missing):
    """Posteriors, and how well they reproduce the data.

    The coverage and predictive artefacts live in the run directory beside the
    chain, not in the directory the user chose, which is why both are passed.
    """
    # Read from the run that was chosen, not from output_dir: uq_distributions
    # would resolve the newest run for itself, so picking an earlier one showed
    # its coverage next to a different run's posterior.
    source = run_dir or output_dir

    # Where the posterior was actually read from, so the panel can say so when it is not the
    # run being shown elsewhere.
    uq_source = {"path": source}

    def posteriors():
        # The chosen run is the newest of *any* kind, and `uq_distributions` resolves the
        # newest run for itself -- so in a directory whose newest run is a calibration, both
        # land on a run holding no chain and the answer was "no UQ" for a folder with a
        # finished UQ in it. Observed on a real working dir.
        found = ca_run_history.uq_distributions(source)
        if found:
            # Without its own samples file, the posterior came from the chain in the
            # MCMC run's directory.
            if not os.path.isfile(os.path.join(source, ca_run_history.UQ_SAMPLES_FILE)):
                uq_source["path"] = ca_run_history.uq_source_dir(source)
            return found
        # Newest first, so "the UQ" means the most recent one, consistent with how the run
        # itself is chosen. An explicit run_dir that *has* a chain never reaches here, so a
        # deliberate choice is still honoured.
        for entry in list_run_dirs(output_dir):
            candidate = entry["path"]
            if candidate == source:
                continue
            found = ca_run_history.uq_distributions(candidate)
            if found:
                uq_source["path"] = candidate
                return found
        return found

    payload = {
        "params": _safely("UQ posteriors", posteriors, missing),
        "coverage": None,
        "progress": None,
        "has_posterior_predictive": False,
        "has_sample_traces": False,
    }
    # After the read, because that is what decides which run answered.
    payload["run_dir"] = uq_source["path"]
    # Follow the run that actually supplied the posterior, not the one chosen for the
    # directory as a whole. This module's own docstring says the coverage and the posterior
    # have to describe the same run -- and once the posterior can come from a different run
    # than the newest, reading the artefacts from the newest breaks exactly that promise:
    # a calibration run holds no coverage, so the numbers vanished beside a posterior that
    # had loaded fine.
    answered = uq_source["path"]
    if not answered or not os.path.isdir(answered):
        return payload

    coverage_path = os.path.join(answered, COVERAGE_FILE)
    if os.path.isfile(coverage_path):
        def read():
            with open(coverage_path) as handle:
                return json.load(handle)
        payload["coverage"] = _safely("posterior predictive coverage", read, missing)

    payload["has_posterior_predictive"] = os.path.isfile(
        os.path.join(answered, PREDICTIVE_FILE))
    if payload["has_posterior_predictive"]:
        payload["posterior_predictive"] = ca_run_history.posterior_predictive_band(
            answered, payload["coverage"])
    payload["has_sample_traces"] = os.path.isfile(os.path.join(answered, SERIES_FILE))

    # The chain itself, as the three views the UQ Progress tab draws (#244). The posterior
    # says where the sampler ended up; this is the run that got there, and it is the same
    # file -- so a reopened UQ that showed its distributions beside three empty trace plots
    # was only ever missing this call.
    #
    # Read from the run that supplied the posterior, for the reason above it: traces and
    # distributions describing different runs is worse than no traces.
    #
    # `burn_in` is the sampler's default rather than the setting the run used: a finished
    # directory does not record it, and the alternative -- no cumulative-mean view at all --
    # loses more than a default that matches what most runs asked for.
    def chain_progress():
        labels = [row[0] for row in ca_run_history.param_names(answered) or []]
        return mcmc_progress.progress(answered, labels)

    progress = _safely("MCMC progress", chain_progress, missing)
    payload["progress"] = progress if (progress or {}).get("steps") else None
    return payload


def _emulator(output_dir, file_prefix, obs_path, missing, declared=None, chosen=None):
    """The emulator to report, and every one this study could be read with.

    A manifest naming the emulator is believed outright. It is the only way to reach
    one bundle shared by several studies, which is what a jointly-trained emulator is
    for -- the conventional search only ever looks inside the selected directory. What
    it names may be a bundle or a directory of them: a study that fits one design with
    several emulator families has no single emulator to declare, and declaring the
    container is how it says "these, pick one" instead of silently nominating whichever
    happened to be written last.
    """
    choices = _safely(
        "emulator choices",
        lambda: ca_run_history.emulator_choices(output_dir, file_prefix, obs_path,
                                                declared),
        missing) or []

    emu_dir = _safely(
        "emulator directory",
        lambda: ca_run_history.default_emulator_dir(output_dir, file_prefix, obs_path,
                                                    choices, declared, chosen),
        missing)
    if not emu_dir:
        return {"dir": None, "metadata": None, "error_points": None, "choices": []}
    return {
        "dir": emu_dir,
        "metadata": _safely("emulator metadata",
                            lambda: ca_run_history.emulator_metadata(emu_dir), missing),
        "error_points": _safely(
            "emulator error points",
            lambda: ca_run_history.emulator_error_points(emu_dir), missing),
        "choices": choices,
    }


def step_outputs(step_result: dict | None) -> dict | None:
    """The results of a calibration workflow step that are not a calibration, from CA's
    ``step_result.json`` (``workflow_model``'s ``result``), in :func:`load_outputs`' shape:
    a sensitivity step's indices (``sensitivity_dir``), an emulation step's emulator
    (``emulator_dir``), a uq step's posterior and predictive check (as ``uq``) and an
    identifiability step's Laplace posterior (``laplace``, as ``uq`` with method
    ``laplace``) or profile likelihoods (``profile_likelihood_dir``, as
    ``identifiability.profiles``). None when the step has none of them; a calibration
    step's results are read from its ``param_id_output_dir`` by :func:`load_outputs`.
    """
    result = step_result or {}
    sensitivity_dir = result.get("sensitivity_dir")
    emulator = result.get("emulator_dir")
    laplace = result.get("laplace") or {}
    profile_dir = result.get("profile_likelihood_dir")
    is_uq = _step_panel(result) == "uq"
    if not (sensitivity_dir or emulator or laplace or profile_dir or is_uq):
        return None
    missing: list[str] = []
    out: dict = {"dir": (sensitivity_dir or emulator or laplace.get("mean_path") or profile_dir
                         or result.get("uq_output_dir")),
                 "run_dir": None, "found": [], "missing": missing}
    if profile_dir:
        profiles = _safely("profile likelihoods", lambda: ca_run_history.profile_likelihood(
            os.path.dirname(profile_dir)), missing)
        out["identifiability"] = {"method": "profile_likelihood", "profiles": profiles}
        if profiles:
            out["found"].append("profile likelihood")
    if sensitivity_dir:
        def local():
            found = ca_run_history.step_local_sensitivity(result)
            if found:
                found["may_be_wrong"] = step_local_may_be_wrong(found, result)
            return found

        out["sensitivity"] = {
            "local": _safely("local sensitivity", local, missing),
            "sobol": _safely("Sobol indices",
                             lambda: ca_run_history.sobol_indices(sensitivity_dir), missing),
        }
        if out["sensitivity"]["local"] or out["sensitivity"]["sobol"]:
            out["found"].append("sensitivity")
    if emulator:
        metadata = _safely("emulator metadata",
                           lambda: ca_run_history.emulator_metadata(emulator), missing)
        out["emulator"] = {
            "dir": emulator, "metadata": metadata, "choices": [],
            "error_points": _safely("emulator error points",
                                    lambda: ca_run_history.emulator_error_points(emulator),
                                    missing),
        }
        if metadata:
            out["found"].append("emulator")
    if laplace:
        params = _safely("Laplace posterior", lambda: ca_run_history.laplace_distributions(
            laplace.get("mean_path") or "", laplace.get("covariance_path") or "",
            result.get("parameters")), missing)
        out["uq"] = {"params": params, "method": "laplace", "coverage": None,
                     "progress": None, "run_dir": os.path.dirname(laplace.get("mean_path") or "")}
        if params:
            out["found"].append("Laplace posterior")
    if is_uq:
        out["uq"] = _study_step_uq(result, missing)
        if out["uq"]["params"]:
            out["found"].append("uq")
    return out


#: The panels a study workflow step fills: ``(kind, method)`` of its ``step_result.json``.
STUDY_PANELS = ("calibration", "sobol", "local", "uq")


def _step_panel(result: dict) -> str | None:
    kind = result.get("kind")
    if kind == "calibration":
        return "calibration"
    if kind == "sensitivity":
        return "local" if result.get("method") == "local" else "sobol"
    if kind == "uq":
        return "uq"
    return None


def _iso_time(text) -> float | None:
    """A step's ``finished`` (local ISO time, as CA writes it) as a timestamp, or None."""
    import datetime  # noqa: PLC0415

    try:
        return datetime.datetime.fromisoformat(str(text)).timestamp()
    except (TypeError, ValueError):
        return None


def _study_run_dir(output_dir: str) -> str | None:
    """The run directory of the working dir's study workflow, or None when it has none."""
    path = study_workflow.workflow_path(output_dir)
    try:
        with open(path, encoding="utf-8") as handle:
            name = json.load(handle).get("workflow_name")
    except (OSError, ValueError, AttributeError):
        return None
    run = study_workflow.run_dir(path, str(name or study_workflow.WORKFLOW_NAME), output_dir)
    return run if os.path.isdir(run) else None


def latest_study_steps(output_dir: str) -> dict:
    """``{panel: step_result}``: per panel (:data:`STUDY_PANELS`), the ``step_result.json``
    of the study workflow's latest done step of that kind, by its ``finished`` time. Empty
    when the working dir has no study workflow, or no step has finished."""
    run = _study_run_dir(output_dir)
    if run is None:
        return {}
    latest: dict = {}
    for entry in sorted(os.listdir(run)):
        result = ca_run_history.step_result(os.path.join(run, entry))
        if not result or result.get("status") != "done":
            continue
        panel = _step_panel(result)
        finished = _iso_time(result.get("finished"))
        if panel is None or finished is None:
            continue
        if panel not in latest or finished >= latest[panel][0]:
            latest[panel] = (finished, result)
    return {panel: result for panel, (_, result) in latest.items()}


def modifier_runs(run_dir: str | None, steps: set[str] | None = None) -> list[dict]:
    """The modifiers of every finished calibration of the workflow run directory
    ``run_dir`` (of those in ``steps``, when given), the latest first: ``{operation, baselines,
    inputs, values, theta}`` each, theta applying to those baselines and input values and giving
    the values (``{qname: value}``). A shared fit step's parts count as calibrations."""
    if not run_dir or not os.path.isdir(run_dir):
        return []
    found = []
    for entry in os.listdir(run_dir):
        if steps is not None and entry not in steps:
            continue
        result = ca_run_history.step_result(os.path.join(run_dir, entry))
        if not result or result.get("status") != "done":
            continue
        mods = [mod for part in [result, *(result.get("parts") or {}).values()]
                for mod in part.get("modifiers") or []]
        resolved = ca_run_history.modifier_inputs(os.path.join(run_dir, entry)) if mods else []
        for mod in mods:
            found.append((str(result.get("finished") or ""), _modifier_run(
                mod.get("modifier"), mod["targets"], mod["baselines"], mod["theta"],
                next((r["inputs"] for r in resolved if r["name"] == mod.get("name")
                      and r["targets"] == mod["targets"]
                      and r["baselines"] == mod["baselines"]), {}),
                mod.get("values"))))
    return [run for _, run in sorted(found, key=lambda f: f[0], reverse=True)]


def study_modifier_runs(output_dir: str | None) -> list[dict]:
    """:func:`modifier_runs` of the working dir's study workflow, then of a calibration run
    directly in ``output_dir``."""
    if not output_dir or not os.path.isdir(output_dir):
        return []
    return modifier_runs(_study_run_dir(output_dir)) + _direct_modifier_runs(output_dir)


def _direct_modifier_runs(output_dir: str) -> list[dict]:
    return [_modifier_run(m["operation"], m["targets"], m["baselines"], m["theta"], m["inputs"],
                          _affine_values(m))
            for m in ca_run_history.modifiers(output_dir)
            if m["baselines"] is not None and m["theta"] is not None]


def _affine_values(mod: dict) -> list[float]:
    """The value each target of ``mod`` (:func:`ca_run_history.modifiers`) was fitted to."""
    fitted = ca_run_history.physical_params({mod["anchor"]: mod["theta"]}, [mod])
    return [fitted.get(t) for t in mod["targets"]]


def _modifier_run(operation, targets, baselines, theta, inputs, values) -> dict:
    return {"operation": operation or "scale", "theta": float(theta), "inputs": inputs,
            "baselines": {t: float(b) for t, b in zip(targets, baselines)},
            "values": dict(zip(targets, values or []))}


def _study_step_uq(result: dict, missing: list) -> dict:
    """A workflow uq step's results in :func:`_uq`'s shape: its posterior, its posterior
    predictive check (coverage and band) and, for MCMC, its chain."""
    predictive = ca_run_history.step_predictive_dir(result)
    coverage = _safely("posterior predictive coverage",
                       lambda: ca_run_history.predictive_coverage(predictive), missing)
    payload = {
        "params": _safely("UQ posteriors", lambda: ca_run_history.step_uq_marginals(result),
                          missing),
        "method": result.get("method") or "mcmc",
        "coverage": coverage,
        "progress": None,
        "run_dir": result.get("uq_output_dir"),
        "has_posterior_predictive": bool(
            predictive and os.path.isfile(os.path.join(predictive, PREDICTIVE_FILE))),
        "has_sample_traces": bool(
            predictive and os.path.isfile(os.path.join(predictive, SERIES_FILE))),
    }
    if payload["has_posterior_predictive"]:
        payload["posterior_predictive"] = ca_run_history.posterior_predictive_band(
            predictive, coverage)
    uq_dir = result.get("uq_output_dir")
    if payload["method"] == "mcmc" and uq_dir and os.path.isdir(uq_dir):
        labels = [str(p) for p in result.get("parameters") or []]
        progress = _safely("MCMC progress", lambda: mcmc_progress.progress(uq_dir, labels),
                           missing)
        payload["progress"] = progress if (progress or {}).get("steps") else None
    return payload


def _study_step_sections(panel: str, result: dict, missing: list) -> dict:
    """The sections of :func:`load_outputs`' result that ``result`` (a workflow step's
    ``step_result.json``) fills for ``panel``."""
    if panel == "calibration":
        case = result.get("param_id_output_dir") or ""
        base = os.path.dirname(case)
        calibration = _calibration(base, None, missing)
        calibration["calibrated_model"] = (result.get("calibrated_model")
                                           or calibration.get("calibrated_model"))
        return {"calibration": calibration, "progress": _progress(case, base, missing)}
    if panel in ("sobol", "local"):
        outputs = step_outputs(result) or {}
        missing.extend(outputs.get("missing") or [])
        return {"sensitivity": {panel: (outputs.get("sensitivity") or {}).get(panel)}}
    return {"uq": _study_step_uq(result, missing)}


def _mtime(paths) -> float | None:
    """The newest modification time of the files among ``paths``, or None."""
    times = [os.path.getmtime(p) for p in paths if p and os.path.isfile(p)]
    return max(times) if times else None


def _direct_times(output_dir: str, result: dict) -> dict:
    """``{panel: time}`` of the direct results :func:`load_outputs` read, for comparing
    with the study workflow's steps: when each run's result files were written."""
    run_dir = result.get("run_dir") or ""
    sensitivity_dirs = [os.path.join(output_dir, working_dir.SENSITIVITY), output_dir]
    uq_dir = (result.get("uq") or {}).get("run_dir") or ""
    return {
        "calibration": _mtime([os.path.join(run_dir, "best_param_vals.npy")]),
        "sobol": _mtime([p for d in sensitivity_dirs
                         for p in glob.glob(os.path.join(d, "*Sobol_indices.csv"))]),
        "local": _mtime([os.path.join(d, ca_run_history.LOCAL_SA_FILES["relative"])
                         for d in sensitivity_dirs]),
        "uq": _mtime([os.path.join(uq_dir, ca_run_history.UQ_SAMPLES_FILE),
                      os.path.join(uq_dir, "mcmc_chain.npy"),
                      os.path.join(output_dir, ca_run_history.UQ_SAMPLES_FILE)]),
    }


def _has_best(result: dict) -> bool:
    """Whether a calibration's best fit was read: CA's reader answers an empty one
    (no params, no cost) for a folder with no run."""
    best = (result.get("calibration") or {}).get("best") or {}
    return bool(best.get("params")) or best.get("cost") is not None


def _has_direct(panel: str, result: dict) -> bool:
    if panel == "calibration":
        return _has_best(result)
    if panel in ("sobol", "local"):
        return bool((result.get("sensitivity") or {}).get(panel))
    return bool((result.get("uq") or {}).get("params"))


def _with_study_steps(output_dir: str, result: dict, missing: list) -> None:
    """Fill each panel from the study workflow's latest done step of its kind
    (:func:`latest_study_steps`), unless the direct result read for that panel is newer
    (a direct run's files written after the step finished). ``study_steps`` names the step
    each filled panel came from."""
    steps = latest_study_steps(output_dir)
    if not steps:
        return
    times = _direct_times(output_dir, result)
    used = {}
    for panel in STUDY_PANELS:
        step = steps.get(panel)
        if step is None:
            continue
        direct = times.get(panel) if _has_direct(panel, result) else None
        if direct is not None and direct > (_iso_time(step.get("finished")) or 0):
            continue
        for section, value in _study_step_sections(panel, step, missing).items():
            if section == "sensitivity":
                result["sensitivity"] = {**(result.get("sensitivity") or {}), **value}
            else:
                result[section] = value
        used[panel] = step.get("step")
    result["study_steps"] = used
    result["warnings"] = list(result.get("warnings") or [])
    result["study"] = _study_from_steps(
        result.get("study"), steps, study_workflow.workflow_path(output_dir),
        result["warnings"], shown=set(used.values()), run_dir=_study_run_dir(output_dir),
        output_dir=output_dir)


def _sobol_progress(directory: str) -> dict | None:
    """A Sobol run's progress file with its design and convergence, or None."""
    progress = ca_run_history.run_progress(directory, finished=True)
    if (progress or {}).get("kind") != "sobol":
        return None
    return {"progress": progress, "design": ca_run_history.sobol_design(directory),
            "convergence": ca_run_history.sobol_convergence(directory)}


def _run_progress(output_dir: str, result: dict) -> dict:
    """CA's progress files (CA #702) of the runs whose results the panels show, for the
    Progress tab: ``{sobol: {progress, design, convergence}, emulator, profile}``, each None
    when there is none. Read as finished runs, so one left ``running`` reads ``stopped``.

    The Sobol run is the one the indices came from: the study step's when the panel was
    filled from one, else the working dir's ``sensitivity/`` (its top level in an older
    folder). The emulator's is in its bundle. A profile likelihood's is the newest in the
    working dir's ``profile_likelihood/`` or a study step's ``uq/profile_likelihood/``.
    """
    sobol_dirs = [os.path.join(output_dir, working_dir.SENSITIVITY), output_dir]
    if "sobol" in (result.get("study_steps") or {}):
        sobol_dirs = [(latest_study_steps(output_dir).get("sobol") or {}).get("sensitivity_dir")]
    sobol = next((found for found in map(_sobol_progress, filter(None, sobol_dirs)) if found),
                 None)

    emulator = ca_run_history.run_progress((result.get("emulator") or {}).get("dir") or "",
                                           finished=True)
    if (emulator or {}).get("kind") != "emulation":
        emulator = None

    roots = [os.path.join(output_dir, ca_run_history.PROFILE_LIKELIHOOD_SUBDIR),
             _study_run_dir(output_dir)]
    profiles = [ca_run_history.find_progress(root, "profile_likelihood", finished=True)
                for root in roots if root]
    profile = max(filter(None, profiles), key=lambda p: str(p.get("updated") or ""),
                  default=None)
    return {"sobol": sobol, "emulator": emulator, "profile": profile}


def _workflow_step_input(workflow_file: str, step_id, key: str) -> str | None:
    """The ``key`` file (obs_data, params_for_id) that ``step_id`` of ``workflow_file``
    names, resolved against the workflow file's folder; None when it names none."""
    try:
        raw = study_workflow.read_raw(workflow_file)
    except (OSError, ValueError):
        return None
    step = next((s for s in raw.get("steps") or [] if isinstance(s, dict)
                 and s.get("id") == step_id), None)
    name = (step or {}).get(key)
    if not isinstance(name, str):
        return None
    return os.path.normpath(os.path.join(os.path.dirname(workflow_file), name))


def _study_from_steps(study: dict | None, steps: dict, workflow_file: str,
                      warnings: list, shown: set = frozenset(),
                      run_dir: str | None = None, output_dir: str | None = None) -> dict:
    """``study`` with what it could not find taken from the study workflow: the model the
    steps ran (the target) and the obs_data and params_for_id of the latest calibration step
    (else of the latest step; a uq step's obs_data is its MLE copy). A working dir reopened
    with no model loaded has no file prefix to find them by. An input recorded where it is
    not now comes from ``workflow_file``'s step, else is named in ``warnings``.

    When that step is one whose results the panels show (its id in ``shown``), its
    obs_data and params_for_id replace the study's unless the study's was saved later
    (:func:`saved_last`, ``run_dir`` the workflow's run directory): the study then opens the
    inputs that step runs from (the files its tab edits), not an older copy in ``inputs/``.
    A file dropped on another step's tab is that tab's (:func:`_study_input`)."""
    study = dict(study or {})
    source = steps.get("calibration") or max(
        steps.values(), key=lambda r: _iso_time(r.get("finished")) or 0)
    inputs = source.get("inputs") or {}

    def existing(path):
        return path if isinstance(path, str) and os.path.isfile(path) else None

    model = source.get("model") or {}
    found = {
        "model": existing(model.get("cellml_model_path") or model.get("external_model_path")),
        "obs_data": existing((inputs.get("obs_data") or {}).get("path")),
        "params_for_id": existing((inputs.get("params_for_id") or {}).get("path")),
    }
    # The workflow's own step names its inputs relative to the workflow file, which is what
    # the run directory belongs to: those first (a changed one marks the step stale), so a
    # run made in another folder or on another machine opens with this folder's files.
    for key in ("obs_data", "params_for_id"):
        own = existing(_workflow_step_input(workflow_file, source.get("step"), key))
        recorded = (inputs.get(key) or {}).get("path")
        found[key] = own or found[key]
        if recorded and not found[key]:
            warnings.append(f"the {key} of step {source.get('step')} was not found: "
                            f"{recorded} is not on this machine, and the workflow names "
                            f"none that is")
    if not study.get("model") and found["model"]:
        study["model_is_calibrated"] = False
        study["file_prefix"] = study.get("file_prefix") or os.path.splitext(
            os.path.basename(found["model"]))[0]
    for key in ("obs_data", "params_for_id"):
        study[key] = _study_input(study.get(key), key, workflow_file, source.get("step"),
                                  study.get("file_prefix"), output_dir)
    own_wins = source.get("step") in shown
    for key, path in found.items():
        if own_wins and key != "model" and path:
            study[key] = saved_last(key, path, study.get(key), source,
                                     study.setdefault("input_notes", []), run_dir)
        else:
            study[key] = study.get(key) or path
    warnings.extend(study.get("input_notes") or [])
    return study


def _study_input(path: str | None, key: str, workflow_file: str, source: str | None,
                 prefix: str | None, output_dir: str | None) -> str | None:
    """``path``, the newest ``key`` in ``inputs/``, unless it is a file dropped on the tab of a
    step other than ``source`` (stored as ``<step>_<key>.json``, a shared fit's part as
    ``<step>__<part>_<key>.json``), which that tab opens: then the later stored of the
    ``source`` step's tab's and the study's own (named by ``prefix``), else None."""
    if not path or not output_dir:
        return path
    name = os.path.basename(path)
    try:
        steps = {s.get("id") for s in study_workflow.read_raw(workflow_file).get("steps") or []
                 if isinstance(s, dict)} - {source, None}
    except (OSError, ValueError):
        return path
    if not any(name == f"{s}_{key}.json" or (name.startswith(f"{s}__") and name.endswith(f"_{key}.json"))
               for s in map(str, steps)):
        return path
    found = [p for p in (working_dir.latest(output_dir, key, f"{n}_{key}.json")
                         for n in {source, prefix} if n) if p]
    return str(max(found, key=lambda p: working_dir.stored_at(p))) if found else None


def _sha256(path: str) -> str | None:
    import hashlib  # noqa: PLC0415

    try:
        with open(path, "rb") as handle:
            return hashlib.sha256(handle.read()).hexdigest()
    except OSError:
        return None


def saved_last(key: str, own: str, stored: str | None, step: dict, notes: list,
                run_dir: str | None = None) -> str:
    """Of the step's own ``key`` file and the one the study found (``stored``, the newest in
    ``inputs/``), the one saved or run last. A run counts from when it was asked for
    (:func:`run_requests.asked`), and only the run of ``step`` that wrote its result: one
    that failed, was cancelled or did not run the step leaves the earlier result.

    A file in a stored version (``inputs/``, also a stored workflow's folder) is never written
    in place, so its ``inputs/index.json`` time is when it was saved. The step's file was saved
    before its run or edited after it, so it is the later when the study's was stored no later
    than the run was asked for; and unchanged since its run (the digest the run recorded), the
    run is the last thing done to it. Otherwise the later by file time opens (a copy or an unzip
    can change that), and ``notes`` names the one opened and the one not when the study's opens
    or was stored after the run was asked for. A stored copy holding the step's file's bytes
    is the step's file: it opens with no note."""
    if not stored or os.path.realpath(stored) == os.path.realpath(own):
        return own
    digest = _sha256(own)
    if digest and digest == _sha256(stored):
        return own
    stored_time = _iso_time(working_dir.stored_at(stored))
    if stored_time is None:
        return own
    ran = _iso_time(run_requests.asked(run_dir, step))
    own_time = _iso_time(working_dir.stored_at(own))
    if own_time is not None:
        return stored if stored_time > max(own_time, ran or 0) else own
    if ran is not None and stored_time <= ran:
        return own
    recorded = ((step.get("inputs") or {}).get(key) or {}).get("sha256")
    if ran is not None and recorded and _sha256(own) == recorded:
        return stored
    try:
        own_time = os.path.getmtime(own)
    except OSError:
        return stored
    newer, other = (stored, own) if stored_time > own_time else (own, stored)
    if newer == stored or ran is None or stored_time > ran:
        notes.append(
            f"the {key} of step {step.get('step')}: opened {newer}, the later saved by its "
            f"file time (a copy or an unzip can change that), not {other}")
    return newer


def load_outputs(output_dir: str, file_prefix: str | None = None,
                 obs_path: str | None = None, run_dir: str | None = None,
                 emulator_dir: str | None = None) -> dict:
    """Everything readable in ``output_dir``, plus what was found and what wasn't.

    ``found`` is the point of the return value as much as the data is: "this
    folder has a calibration and an emulator but no UQ" is what the caller needs
    in order to say something true about a directory it did not produce.
    """
    if not output_dir or not os.path.isdir(output_dir):
        return {
            "dir": output_dir, "run_dir": None, "found": [], "missing": [],
            "error": "no such directory: %s" % output_dir,
        }

    missing: list[str] = []

    # A study may say where its own parts are. Read first, because everything below is
    # otherwise inferred from where files happen to sit, and an inference here does not
    # fail loudly -- it returns another study's numbers.
    manifest = None
    manifest_error = None
    try:
        manifest = study_manifest.read(output_dir, file_prefix)
    except study_manifest.ManifestError as error:
        # Not swallowed into the conventions: a manifest that exists and cannot be read
        # means this directory is not what it claims, and answering from guesses would
        # hide that behind a plausible result.
        manifest_error = str(error)
    if manifest:
        file_prefix = file_prefix or manifest.get("file_prefix")
        obs_path = obs_path or manifest.get("obs_data")
        missing.extend(manifest.get("missing") or [])

    runs = list_run_dirs(output_dir)
    declared_runs = [entry["dir"] for entry in (manifest or {}).get("runs") or []]
    if declared_runs:
        # Only the runs the study claims. A directory can accumulate runs from other
        # studies, and "the most recent" then picks one at random with respect to what
        # was asked for.
        runs = [run for run in runs if run["path"] in declared_runs] or runs

    # An explicit choice wins; otherwise the manifest's first calibration run, otherwise
    # the newest, which is what find_run_dir would have picked anyway -- but now the caller
    # can see the alternatives. An MCMC run has a directory of its own, with no best fit or
    # progress history to show; the UQ panel finds it for itself.
    if run_dir and any(run["path"] == run_dir for run in runs):
        chosen = run_dir
    elif declared_runs:
        chosen = next((d for d in declared_runs if not ca_run_history.is_uq_run_dir(d)),
                      declared_runs[0])
    else:
        chosen = ca_run_history.find_run_dir(output_dir)
    run_dir = chosen

    result = {
        "dir": output_dir,
        "run_dir": run_dir,
        "calibration": _calibration(output_dir, file_prefix, missing),
        "progress": _progress(run_dir, output_dir, missing),
        "sensitivity": _sensitivity(output_dir, missing, (manifest or {}).get("sensitivity")),
        "uq": _uq(output_dir, run_dir, missing),
        "emulator": _emulator(output_dir, file_prefix, obs_path, missing,
                              declared=(manifest or {}).get("emulator"),
                              chosen=emulator_dir),
        "study": _safely("study inputs",
                         lambda: _study(output_dir, run_dir, file_prefix, missing,
                                        manifest=manifest), missing),
        "saved_runs_dir": output_dir,
        "run_dirs": runs,
        "manifest": manifest,
        "manifest_error": manifest_error,
        # Outputs the study recorded outside its working dir: not carried with it.
        "warnings": study_manifest.outside_warnings(manifest),
    }
    # The study workflow's steps fill the panels a newer direct run has not.
    _safely("study workflow steps",
            lambda: _with_study_steps(output_dir, result, missing), missing)
    result["run_progress"] = _safely("progress files",
                                     lambda: _run_progress(output_dir, result), missing)

    found = []
    if _has_best(result):
        found.append("calibration")
    if (result["progress"] or {}).get("cost_history"):
        found.append("progress")
    sensitivity = result["sensitivity"] or {}
    if sensitivity.get("local") or sensitivity.get("sobol"):
        found.append("sensitivity")
    if (result["uq"] or {}).get("params"):
        found.append("uq")
    emulator = bool((result["emulator"] or {}).get("metadata"))
    no_run = (not (runs or found or emulator or "study_steps" in result)
              and _holds_only_stored_inputs(output_dir))
    _safely("stored model", lambda: _with_stored_model(output_dir, result, no_run), missing)
    # Reported separately from the result panels: a directory can hold the inputs a run was
    # made from without holding the run's results, and vice versa, and "what can be reopened"
    # is a different question from "what can be shown".
    study = result["study"] or {}
    if any(study.get(k) for k in ("model", "obs_data", "params_for_id", "user_inputs")):
        found.append("study inputs")
    if emulator:
        found.append("emulator")

    result["found"] = found
    result["missing"] = missing
    return result
