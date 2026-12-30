"""The working dir: one folder holding every input and output of a study.

The user picks it in the app ("Working dir"). Runs write their outputs into it, and
every input a study uses is stored under ``<W>/inputs/<kind>/`` when it is loaded,
edited or first used, so the folder can be zipped, moved or sent and opened again from
its study manifest. The layout is libcuflynx's (``utilities.cuflynx_study``): this module
stores through :func:`store` and finds through :func:`latest`, both libcuflynx's, so
CUFLynx and libcuflynx scripts write one layout.

    <W>/
      <study>_cuflynx_study.json     study manifest, paths relative to <W>
      inputs/
        index.json                   every stored version: kind, file, folder, content
                                     hash, when first used / last stored, runs using it
        <kind>/<yyyy-mm-dd_HHMMSS>/  one version of an input, by kind:
          model                      <prefix>.cellml as run, source .mmt/.model/.omex,
                                     a dropped multi-file CellML as given
          obs_data                   <prefix>_obs_data.json, edited copies, uq_obs_data.json
          params_for_id              <prefix>_params_for_id.json, edited copies
                                     (module_steps/ in either: a library module's tab's)
          user_inputs                user_inputs.yaml as given
          funcs                      operation/cost/modifier_funcs_user.py, user_model.py
          variable_mapping           <prefix>_variable_mapping.csv
          obs_extraction             obs_extraction_config.json
        workflows/<wf>/<stamp>/      calibration_workflow.json and its packed inputs
        generated_models/<prefix>/<stamp>/
                                     Myokit/EasyML conversions, PhLynx module_config
      <method>_<prefix>_<obs>/       calibration / UQ run dirs (CA)
      sensitivity/                   Sobol and local sensitivity results
      emulators/, workflows/<wf>/    emulator bundles, workflow run outputs
      saved_params/                  saved manual parameter sets
      export_<yymmdd>/               exported script bundles

Every version lives in a folder dated when it was first used, and saving an input
never rewrites one: a new content gets a new folder, a content stored before reuses
its folder. So no file looks current by sitting under a plain name. Which version is
current is said by the study's record (the paths a run is given and the manifest
records) or, for a file the app keeps per working dir (funcs, the variable mapping),
by :func:`latest`: the version stored last.

A folder written before this layout keeps opening: :func:`readable` falls back to the
old place of each file (``user_funcs/``, ``generated_models/`` and the top level).
"""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Callable
from pathlib import Path

from ca_imports import CaImportError, ca_from

INPUTS = "inputs"

INDEX = "index.json"

#: The kinds an upload stores; a run never writes into their folders.
UPLOAD_KINDS = ("model", "obs_data", "params_for_id")

#: The copy of the obs_data a UQ run stores, its costs set to MLE ones: never the study's own.
UQ_OBS_DATA = "uq_obs_data.json"

#: Kinds of input, each a folder of ``inputs/``. ``workflows`` and ``generated_models``
#: take a subfolder (``workflows/<wf>``); a workflow opened from an archive or upload runs
#: in ``workflows/<wf>/<stamp>/output``.
KINDS = UPLOAD_KINDS + ("user_inputs", "funcs", "system", "emulator", "workflows",
                        "generated_models", "variable_mapping", "obs_extraction")

#: Where each kind lived in a folder written before the dated layout, relative to the
#: working dir. ``""`` is the working dir itself.
LEGACY = {
    "funcs": "user_funcs",
    "generated_models": "generated_models",
    "obs_data": "",
    "params_for_id": "",
    "variable_mapping": "",
    "obs_extraction": "",
}

SENSITIVITY = "sensitivity"
SAVED_PARAMS = "saved_params"

#: What a run says when there is no working dir to run in.
REQUIRED_MESSAGE = (
    "Set a working dir before running: every input and output of the study is kept "
    "there, so it can be reopened, zipped and sent. Pick one under Working dir in the "
    "import panel.")

NEEDS_CA = (
    "Keeping a study's inputs in its working dir needs a circulatory_autogen (libcuflynx) "
    "with utilities.cuflynx_study.store_input (physiomelinks/circulatory_autogen#619). "
    "Point Settings -> CA dir at one, or upgrade libcuflynx.")


NEEDS_ONE_COPY = (
    "Keeping one copy of each input needs a circulatory_autogen (libcuflynx) with "
    "utilities.cuflynx_study.keep_one_copy (physiomelinks/circulatory_autogen#896). "
    "Point Settings -> CA dir at one, or upgrade libcuflynx.")


class WorkingDirUnavailable(RuntimeError):
    """The configured CA cannot store a working dir's inputs (:data:`NEEDS_CA`)."""


def _ca(name: str, needs: str = NEEDS_CA):
    try:
        return ca_from("utilities.cuflynx_study", name)
    except CaImportError as exc:
        raise WorkingDirUnavailable(needs) from exc


def _kind(kind: str) -> str:
    if str(kind).split("/")[0] not in KINDS:
        raise ValueError(f"unknown input kind {kind!r}")
    return kind


def inputs_dir(working_dir: str | os.PathLike, kind: str = "") -> Path:
    """``<W>/inputs/<kind>/`` (``<W>/inputs/`` for ``kind=""``): the folder holding the
    dated versions of ``kind``. Not created."""
    root = Path(working_dir) / INPUTS
    return root / _kind(kind) if kind else root


def is_inside(working_dir: str | os.PathLike, path: str | os.PathLike) -> bool:
    """Whether ``path`` is in the working dir (or is it)."""
    try:
        root = Path(working_dir).resolve()
        target = Path(path).resolve()
    except OSError:
        return False
    return target == root or root in target.parents


def store(working_dir: str | os.PathLike, kind: str, source: str | os.PathLike | bytes,
          name: str | None = None, saved: bool = True) -> Path:
    """Store ``source`` (a file, a folder or bytes) as an input of ``kind``; its path.

    libcuflynx's ``store_input``: a new content goes into a new
    ``<W>/inputs/<kind>/<yyyy-mm-dd_HHMMSS>/`` folder, a content stored before reuses
    its folder, and either way it becomes the :func:`latest` of its kind and name, its
    ``stored`` time now. ``name`` is the file name to store it under (required for bytes;
    for a folder, the file within it the version is of). A source already in the working
    dir is used where it is. Raises :class:`WorkingDirUnavailable` when the configured CA
    predates it.

    ``saved=False`` is for CUFLynx keeping what a study already has (a reopen, a run binding
    its inputs), which is not the user saving it: a file the working dir already holds
    (:func:`_held`) is returned as it is, its ``stored`` time left at when it was saved.
    """
    if not isinstance(source, (bytes, bytearray)):
        source = str(source)
    if not saved:
        held = _held(working_dir, kind, source, name)
        if held is not None:
            return held
    relative = _ca("store_input")(str(working_dir), _kind(kind), source, name)
    return Path(working_dir) / relative


def _held(working_dir: str | os.PathLike, kind: str, source: str | bytes,
          name: str | None) -> Path | None:
    """The stored file of ``kind`` holding ``source`` (a file or bytes) in this working dir, or
    None: ``source`` itself when it is in a listed version of ``kind`` of this working dir (or
    the one-copy working dir it is in), else the file of that name and content
    (``inputs/index.json``'s sha256) of such a version that still exists. A file stored in
    another working dir is not held here. None for a folder and when the configured CA
    predates working dirs."""
    if not isinstance(source, (bytes, bytearray)) and not os.path.isfile(source):
        return None
    try:
        read_index = _ca("read_index")
    except WorkingDirUnavailable:
        return None
    root = Path(one_copy(working_dir) or working_dir)
    if not isinstance(source, (bytes, bytearray)):
        found = stored_version(source)
        if found and found[0].resolve() == root.resolve() and found[1] == _kind(kind):
            return Path(source)
    data = source if isinstance(source, (bytes, bytearray)) else Path(source).read_bytes()
    file = os.path.basename(name or str(source))
    digest = hashlib.sha256(data).hexdigest()
    for version in read_index(str(root)):
        held = root / str(version.get("folder") or "") / file
        if (version.get("kind") == _kind(kind) and version.get("folder")
                and (version.get("files") or {}).get(file) == digest and held.is_file()):
            return Path(working_dir) / os.path.relpath(held, working_dir)
    return None


def latest(working_dir: str | os.PathLike, kind: str, name: str | None = None) -> Path | None:
    """The version of ``kind`` (called ``name``) stored last in the working dir, or None:
    libcuflynx's ``latest_input`` over ``inputs/index.json``. None too when the configured
    CA predates it: such a CA cannot have stored one through :func:`store`."""
    _kind(kind)
    try:
        latest_input = _ca("latest_input")
    except WorkingDirUnavailable:
        return None
    found = latest_input(str(working_dir), kind, name)
    return Path(found) if found else None



def latest_unless(working_dir: str | os.PathLike, kind: str,
                  skip: Callable[[Path], bool]) -> Path | None:
    """As :func:`latest` (any name), of the versions whose file ``skip`` leaves: every version
    is looked at, so an older one under the name of a newer skipped one is still found."""
    _kind(kind)
    try:
        read_index = _ca("read_index")
    except WorkingDirUnavailable:
        return None
    root = Path(one_copy(working_dir) or os.path.abspath(working_dir))
    best, best_key = None, None
    for position, version in enumerate(read_index(str(root))):
        if version.get("kind") != kind or not version.get("folder"):
            continue
        path = root / str(version["folder"]) / str(version.get("file") or "")
        if not path.exists() or skip(path):
            continue
        key = (str(version.get("stored") or version.get("updated") or version.get("first_used")
                   or ""), position)
        if best_key is None or key > best_key:
            best, best_key = path, key
    return best


def is_uq_copy(path: str | os.PathLike) -> bool:
    """Whether ``path`` is a UQ run's copy of the obs_data: under its own name, or stored
    after it with the same content under another (a reopen of the copy as the study's).
    A file stored before the copy is the user's, also when its costs were MLE ones already
    and the copy is the same."""
    if os.path.basename(path) == UQ_OBS_DATA:
        return True
    found = stored_version(path)
    if found is None or found[1] != "obs_data":
        return False
    root, _kind_, folder = found
    copies = set()
    for version in _ca("read_index")(str(root)):  # in the order they were first stored
        if version.get("kind") != "obs_data" or not version.get("folder"):
            continue
        files = version.get("files") or {}
        if (root / str(version["folder"])).resolve() == folder:
            return files.get(os.path.basename(path)) in copies
        if UQ_OBS_DATA in files:
            copies.add(files[UQ_OBS_DATA])
    return False


MODEL_SUFFIXES = (".cellml", ".omex")


def stored_models(working_dir: str | os.PathLike) -> list[str]:
    """The file names of the models (``.cellml``, ``.omex``) the working dir stores and still
    holds, sorted and each once, from the index :func:`latest` reads (that of the one-copy
    working dir it is in, else its own). Left out: the ``<name>_baselines`` copies a run keeps
    of its input, and the other files stored as kind ``model`` (a view's parameters). []
    when the configured CA predates working dirs."""
    try:
        read_index = _ca("read_index")
    except WorkingDirUnavailable:
        return []
    root = Path(one_copy(working_dir) or working_dir)
    names = set()
    for v in read_index(str(root)):
        file = os.path.basename(str(v.get("file") or ""))
        stem, suffix = os.path.splitext(file)
        if (v.get("kind") == "model" and v.get("folder") and suffix in MODEL_SUFFIXES
                and not stem.endswith("_baselines")
                and (root / str(v["folder"]) / file).exists()):
            names.add(file)
    return sorted(names)


def stored_version(path: str | os.PathLike) -> tuple[Path, str, Path] | None:
    """``(working dir, kind, folder)`` of the stored version holding ``path``, or None when
    ``path`` is not in one (``inputs/index.json`` of the working dir it is in)."""
    target = Path(path).resolve()
    for parent in target.parents:
        if parent.name == INPUTS and (parent / INDEX).is_file():
            try:
                read_index = _ca("read_index")
            except WorkingDirUnavailable:
                return None
            root = parent.parent
            for version in read_index(str(root)):
                folder = (root / str(version.get("folder") or "")).resolve()
                if version.get("folder") and folder in target.parents:
                    return root, str(version.get("kind")), folder
            return None
    return None


def stored_at(path: str | os.PathLike) -> str:
    """When the version holding ``path`` was last stored, the order :func:`latest` goes by
    (``inputs/index.json``'s ``stored``, else ``updated``, else ``first_used``), as an ISO
    time; "" when ``path`` is not in a stored version."""
    found = stored_version(path)
    if found is None:
        return ""
    root, _kind_, folder = found
    for version in _ca("read_index")(str(root)):
        if version.get("folder") and (root / str(version["folder"])).resolve() == folder:
            return str(version.get("stored") or version.get("updated")
                       or version.get("first_used") or "")
    return ""


def readable(working_dir: str | os.PathLike, kind: str, name: str) -> Path | None:
    """The file ``name`` of ``kind`` in this working dir: the :func:`latest` stored
    version, else where a folder in the older layout keeps it (see :data:`LEGACY`), else
    None."""
    found = latest(working_dir, kind, name)
    if found is not None:
        return found
    if kind in LEGACY:
        legacy = Path(working_dir) / LEGACY[kind] / name
        if legacy.exists():
            return legacy
    return None


def sensitivity_dir(working_dir: str | os.PathLike) -> Path:
    """``<W>/sensitivity/``: where sensitivity analyses write."""
    return Path(working_dir) / SENSITIVITY


def saved_params_dir(working_dir: str | os.PathLike) -> Path:
    """``<W>/saved_params/``: where saved manual parameter sets go."""
    return Path(working_dir) / SAVED_PARAMS


def runs(working_dir: str | os.PathLike, in_use: dict[str, str] | None = None) -> list[dict]:
    """The runs ``working_dir`` holds, newest first (libcuflynx's ``working_dir_runs``).

    :param working_dir: the working dir.
    :param in_use: ``{folder: reason}`` to lock as well.
    :returns: ``[{"id", "kind", "label", "method", "status", "updated", "bytes", "within",
        "locked", "reason"}]``.
    """
    return _ca("working_dir_runs")(str(working_dir), in_use)


def prune(working_dir: str | os.PathLike, keep: list[str],
          in_use: dict[str, str] | None = None, dry_run: bool = False) -> dict:
    """Delete the runs of ``working_dir`` not in ``keep`` and not locked, and the input versions
    only they used (libcuflynx's ``prune_working_dir``).

    :param working_dir: the working dir.
    :param keep: the ids of the runs to keep.
    :param in_use: ``{folder: reason}`` to lock as well.
    :param dry_run: say what would be deleted and delete nothing.
    :returns: ``{"runs", "inputs", "bytes"}``: what was (or would be) deleted.
    """
    return _ca("prune_working_dir")(str(working_dir), list(keep), in_use, dry_run)


def export(working_dir: str | os.PathLike, zip_path: str | os.PathLike,
           leave_out: str = "nothing") -> list[dict]:
    """Write a zip of ``working_dir`` to share it (libcuflynx's ``export_working_dir``).

    :param working_dir: the working dir.
    :param zip_path: where the zip goes.
    :param leave_out: ``nothing``, ``traces`` (sweep and simulate steps' results) or
        ``results`` (every run: the zip is the inputs).
    :returns: the paths left behind, as libcuflynx says them.
    """
    return _ca("export_working_dir")(str(working_dir), str(zip_path), leave_out=leave_out)


def one_copy(working_dir: str | os.PathLike) -> str | None:
    """The working dir keeping one copy per input that ``working_dir`` is, or is inside
    (libcuflynx's ``one_copy_root``), or None: None too when the configured CA predates it.

    :param working_dir: the working dir.
    :returns: that working dir's absolute path, or None.
    """
    try:
        return _ca("one_copy_root")(str(working_dir))
    except WorkingDirUnavailable:
        return None


def set_one_copy(working_dir: str | os.PathLike, on: bool) -> None:
    """Make ``working_dir`` keep one copy of each input, overwritten when it changes (``on``),
    or a dated copy of each content (libcuflynx's ``keep_one_copy``), for a working dir whose
    history git keeps. Raises :class:`WorkingDirUnavailable` when the configured CA predates it.

    :param working_dir: the working dir.
    :param on: keep one copy (True) or dated copies (False).
    :returns: None.
    """
    _ca("keep_one_copy", NEEDS_ONE_COPY)(str(working_dir), on)


#: The ``_<yymmdd>`` suffixes the config editors add to a saved file's stem, one per save.
_DATE_SUFFIXES = re.compile(r"(?:_\d{6})+$")


def undated_name(name: str) -> str:
    """``name`` without the ``_<yymmdd>`` suffixes the editors add to its stem
    (``katp_obs_data_261217_261221.json`` -> ``katp_obs_data.json``); unchanged when the stem
    is nothing but a date.

    :param name: a file name.
    :returns: the name without them.
    """
    stem, suffix = os.path.splitext(name)
    undated = _DATE_SUFFIXES.sub("", stem)
    return f"{undated}{suffix}" if undated else name
