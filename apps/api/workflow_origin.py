"""The workflow a study was sent to PhLynx from, and bringing it up to date when the study
comes back (#640).

A send records the open workflow's path and a digest of each file it packed
(:func:`record`) in the study manifest's ``workflow_origin``; PhLynx keeps manifest fields
it does not write. On import, the archive's workflow is kept with that record beside it
(:data:`RECORD_NAME`), and :func:`update` writes into the origin workflow only the files the
archive changed since the send: its target's module array and parameters, and its module
library's files, each where the origin keeps it. The steps and settings stay the origin's.

The target's parameters are compared value by value, not as a file: PhLynx is given the
values the workflow's steps set and calibrated, and returns every one, so the record holds
the values sent (:func:`parameter_values`) and only an entry that differs from its own is
written into the origin's file (#708). One a step of the origin sets or fits is not written,
since the next run would scale or replace it: the offer and the report name it (``held``).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import tempfile
import time
from pathlib import Path

log = logging.getLogger(__name__)

#: The send's record, kept beside the archive's workflow on import.
RECORD_NAME = "workflow_origin.json"
#: The suffixes of a module library's config files (CA's ``ModuleSources``).
CONFIG_SUFFIXES = ("_modules_config.json", "_module_config.json")
TARGET_KEYS = ("module_array", "parameters")


class WorkflowOriginError(ValueError):
    """The archive's workflow cannot update its origin; the message says why."""


def digest(blob: bytes) -> str:
    """A file's sha256, as the record keeps it."""
    return hashlib.sha256(blob).hexdigest()


def parameter_values(path: str) -> dict[str, list[str]]:
    """``{<instance>/<variable>: [value, units, data_reference]}`` of the model parameters
    file ``path`` (a global as ``global/<name>``), as the record keeps the values sent."""
    read, leaves = _parameters_file("read_parameters_file", "leaves")
    return {"/".join(place): _sent_fields(leaf) for place, leaf in leaves(read(path))}


def _sent_fields(leaf: dict) -> list[str]:
    return [str(leaf["value"]), str(leaf.get("units") or ""),
            str(leaf.get("data_reference") or "")]


def record(path: str, packed: dict[str, bytes],
           parameters: dict[str, list[str]] | None = None) -> dict:
    """The manifest's ``workflow_origin``: the open workflow's path, the digest of each
    packed file, by its path in the pack, and the target's ``parameters`` as PhLynx is given
    them (:func:`parameter_values`)."""
    return {"path": os.path.abspath(path),
            "files": {name.replace("\\", "/"): digest(blob) for name, blob in packed.items()},
            **({"parameters": parameters} if parameters else {})}


def valid(origin) -> dict | None:
    """``origin`` as a record (a path, a digest map and any values sent), else None."""
    if not isinstance(origin, dict) or not isinstance(origin.get("path"), str):
        return None
    files = origin.get("files")
    if not isinstance(files, dict):
        return None
    out = {"path": origin["path"], "files": {str(k): str(v) for k, v in files.items()}}
    parameters = origin.get("parameters")
    if isinstance(parameters, dict) and all(
            isinstance(v, list) and len(v) == 3 for v in parameters.values()):
        out["parameters"] = {k: [str(x) for x in v] for k, v in parameters.items()}
    return out


def keep(directory: Path, origin: dict) -> None:
    """Write the record beside the archive's workflow, in ``directory``."""
    (directory / RECORD_NAME).write_text(json.dumps(origin, indent=1) + "\n")


def kept(workflow_path: str) -> dict | None:
    """The record kept beside an archive's workflow at ``workflow_path``, or None."""
    path = Path(workflow_path).parent / RECORD_NAME
    try:
        return valid(json.loads(path.read_text()))
    except (OSError, ValueError):
        return None


def _read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        raise WorkflowOriginError(f"cannot read {path}: {exc}") from exc


def _library_dirs(raw: dict, folder: Path, fallback: list[str]) -> list[Path]:
    """A workflow's module library folders: its own, against its folder, else ``fallback``
    (the app's configured ones)."""
    dirs = raw.get("module_library_dirs")
    dirs = [dirs] if isinstance(dirs, str) else (dirs or [])
    paths = [(folder / os.path.expanduser(d)).resolve() for d in dirs] if dirs else \
        [Path(d).expanduser().resolve() for d in fallback]
    return [p for p in paths if p.is_dir()]


def _versions(libraries: list[Path]) -> dict[tuple[str, str], Path]:
    """The folder of each module version the libraries' configs define."""
    found: dict[tuple[str, str], Path] = {}
    for library in libraries:
        for config in library.rglob("*.json"):
            if not config.name.endswith(CONFIG_SUFFIXES):
                continue
            try:
                entries = json.loads(config.read_text())
            except (OSError, ValueError):
                continue
            for entry in entries if isinstance(entries, list) else []:
                if isinstance(entry, dict) and "module_type" in entry:
                    found.setdefault((entry["module_type"], entry.get("module_subtype")),
                                     config.parent)
    return found


def _version_folder(path: Path, root: Path) -> Path | None:
    """The folder of the module version holding ``path`` in the library at ``root``: its
    nearest folder with a config, or None."""
    for parent in path.parents:
        if parent == root or root not in parent.parents:
            return None
        if any(p.name.endswith(CONFIG_SUFFIXES) for p in parent.iterdir() if p.is_file()):
            return parent
    return None


def _pairs(archive: Path, origin: Path, fallback: list[str]) -> list[tuple[Path, Path]]:
    """``(archive file, origin file)`` for each file the update may write: the target's
    module array and parameters, and each file of the archive's module library, at the
    origin's folder of its version, else at the same place in the origin's first library."""
    raw_a, raw_o = _read_json(archive), _read_json(origin)
    folder_a, folder_o = archive.parent, origin.parent
    target_a, target_o = raw_a.get("target"), raw_o.get("target")
    if not all(isinstance(t, dict) and all(isinstance(t.get(k), str) for k in TARGET_KEYS)
               for t in (target_a, target_o)):
        raise WorkflowOriginError(
            "only a workflow whose target is a module array and its parameters can be "
            "updated from an archive")
    pairs = [((folder_a / target_a[k]).resolve(), (folder_o / target_o[k]).resolve())
             for k in TARGET_KEYS]

    libraries_o = _library_dirs(raw_o, folder_o, fallback)
    versions_o = _versions(libraries_o)
    for root in _library_dirs(raw_a, folder_a, []):
        versions_a = {folder: key for key, folder in _versions([root]).items()}
        for path in sorted(p for p in root.rglob("*") if p.is_file()):
            version = _version_folder(path, root)
            where = versions_o.get(versions_a.get(version)) if version else None
            if where is not None:
                pairs.append((path, where / path.relative_to(version)))
            elif libraries_o:
                pairs.append((path, libraries_o[0] / path.relative_to(root)))
    return pairs


def origin_in(archive_workflow: str, working_dir: str) -> Path | None:
    """The workflow the archive's workflow at ``archive_workflow`` was sent from, when it
    is a file in the working dir; None otherwise. The record comes from the archive, so a
    workflow anywhere else is never offered for updating."""
    sent = kept(archive_workflow)
    if sent is None or not working_dir:
        return None
    import working_dir as wd  # noqa: PLC0415

    origin = Path(sent["path"])
    return origin if origin.is_file() and wd.is_inside(working_dir, origin) else None


def _parameters_file(*names):
    """CA's ``utilities.parameters_file`` functions."""
    from workflow_manager import WorkflowUnavailable, _ca_from_parameters_file  # noqa: PLC0415

    try:
        return _ca_from_parameters_file(*names)
    except WorkflowUnavailable as exc:
        raise WorkflowOriginError(str(exc)) from exc


def _number(text) -> float | None:
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def _same_value(a, b) -> bool:
    """Whether two values are one number (``1.2e-8`` and ``0.000000012``)."""
    return str(a) == str(b) or (_number(a) is not None and _number(a) == _number(b))


def _steps_giving(origin: Path, fallback: list[str]) -> dict[str, list[str]]:
    """``{<instance>/<variable>: [step ids]}``: the target's parameters that steps of the
    workflow ``origin`` calibrate, estimate or set, from CA's plan. A derivation's output is
    not one: CA keeps a value set by hand over it."""
    from workflow_manager import (  # noqa: PLC0415
        WorkflowError, WorkflowUnavailable, _ca_call, _ca_warnings)

    name_path = _parameters_file("name_path")
    try:
        with _ca_warnings("ignore"):   # the view shows them once the workflow is opened
            plan = _ca_call("plan_workflow", str(origin), fallback)
    except (WorkflowError, WorkflowUnavailable) as exc:
        raise WorkflowOriginError(f"cannot tell which values its steps set: {exc}") from exc
    found = {"/".join(name_path(v["name"])): list(dict.fromkeys(
        s for key in ("calibrated_by", "estimated_by", "set_by") for s in v.get(key) or []))
        for v in plan.get("target_values") or []}
    return {name: steps for name, steps in found.items() if steps}


def _edited_parameters(returned: Path, dest: Path, sent: dict[str, list[str]],
                       steps_giving) -> tuple[bytes | None, list[dict]]:
    """The origin's parameters file ``dest`` with what PhLynx changed in the ``returned`` one
    since the values ``sent`` (None when that changes nothing in it), and the changed values
    not written because a step gives them, ``[{name, value, units, steps}]``;
    ``steps_giving()`` is :func:`_steps_giving`, asked for only when a value changed.

    A changed value or unit is written as set by hand (nothing in the workflow fitted it), and
    a parameter the send did not have as it came. A value left to be filled is not written.
    A parameter PhLynx did not return stays: a derivation may read one no module has."""
    read, leaves, get_leaf, set_leaf, new, dump, by_hand = _parameters_file(
        "read_parameters_file", "leaves", "get_leaf", "set_leaf", "new_document",
        "dump_parameters", "SET_BY_HAND")
    try:
        back = leaves(read(str(returned)))
        doc = read(str(dest)) if dest.is_file() else new()
        before = dump(doc)
        held, given = [], None
        for place, leaf in back:
            if _number(leaf["value"]) is None:
                continue
            own = get_leaf(doc, place)
            value, units, reference = _sent_fields(leaf)
            name = "/".join(place)
            was = sent.get(name)
            # PhLynx writes "phlynx" for a value with no reference
            recited = was and reference != was[2] and (was[2] or reference != "phlynx")
            changed = (own is None or _sent_fields(own) != [value, units, reference]) \
                if was is None else units != was[1] or not _same_value(value, was[0])
            if changed:
                given = steps_giving() if given is None else given
                if name in given:
                    held.append({"name": name, "value": value, "units": units,
                                 "steps": given[name]})
                    continue
            if was is None:
                if changed:
                    set_leaf(doc, place, leaf)
            elif changed:
                if own and own.get("units") == units and _same_value(own["value"], value):
                    continue
                set_leaf(doc, place, {
                    "value": leaf["value"], "units": units,
                    "data_reference": reference if recited
                    else (own or {}).get("data_reference", ""),
                    "origin": by_hand, "reason": "changed in PhLynx"})
            elif recited and own and _same_value(own["value"], value):
                own["data_reference"] = reference
    except WorkflowOriginError:
        raise
    except ValueError as exc:
        raise WorkflowOriginError(f"cannot read the parameters to update: {exc}") from exc
    after = dump(doc)
    return after.encode("utf-8") if after != before else None, held


def _writes(archive_workflow: str, working_dir: str, fallback: list[str],
            ) -> tuple[Path, list, list[dict]]:
    """The origin of the archive's workflow at ``archive_workflow`` and what an update writes
    to it: ``(dest, blob, existing, conflict)`` for each file the archive changed since the
    send that the origin does not have the same already; and the changed values it does not
    write (:func:`_edited_parameters`). Raises WorkflowOriginError when the
    origin cannot be updated."""
    sent = kept(archive_workflow)
    if sent is None:
        raise WorkflowOriginError("this archive's workflow does not record where it was sent from")
    origin = origin_in(archive_workflow, working_dir)
    if origin is None:
        raise WorkflowOriginError(
            f"the workflow it was sent from, {sent['path']}, is not in the working dir")
    archive = Path(archive_workflow).resolve()
    archive_root = archive.parent

    writes, held = [], []
    pairs = _pairs(archive, origin, fallback)
    parameters = pairs[TARGET_KEYS.index("parameters")][0]
    for source, dest in pairs:
        if archive_root not in source.parents:
            raise WorkflowOriginError(f"the archive's workflow names a file outside it: {source}")
        blob = source.read_bytes()
        name = source.relative_to(archive_root).as_posix()
        if sent["files"].get(name) == digest(blob):
            continue
        existing = dest.read_bytes() if dest.is_file() else None
        if source == parameters and "parameters" in sent:
            blob, held = _edited_parameters(source, dest, sent["parameters"],
                                            lambda: _steps_giving(origin, fallback))
        if blob is None or existing == blob:
            continue
        conflict = existing is not None and name in sent["files"] \
            and digest(existing) != sent["files"][name]
        writes.append((dest, blob, existing, conflict))

    return origin, writes, held


def offer(archive_workflow: str, working_dir: str, fallback_libraries: list[str] = ()) -> dict | None:
    """What the import offers for the archive's workflow at ``archive_workflow``: its origin's
    ``{path, name, changed, held}`` when :func:`update` could bring it up to date, ``changed``
    when the update would write a file (the archive changed it since the send, and the origin
    does not have it the same already), ``held`` as :func:`update` reports it; None when the
    origin cannot be updated."""
    try:
        origin, writes, held = _writes(archive_workflow, working_dir, list(fallback_libraries))
    except (WorkflowOriginError, OSError):
        return None
    return {"path": str(origin), "name": origin.name, "changed": bool(writes),
            "held": held}


def _flat_text(path: Path) -> str:
    """The model at ``path`` as flat CellML 2.0. One that is so already is read as it is:
    libCellML takes minutes to flatten a model of a few MB."""
    from cellml_flatten import flatten_cellml, has_imports  # noqa: PLC0415

    blob = path.read_bytes()
    if b"http://www.cellml.org/cellml/2.0#" in blob and not has_imports(blob):
        return blob.decode("utf-8")
    return flatten_cellml(str(path))


def _scaled_from_target(steps: list[dict]) -> set[str]:
    """``<instance>/<variable>`` of the target's own values that a set step multiplies."""
    from study_workflow import INHERITED  # noqa: PLC0415

    name_path = _parameters_file("name_path")
    return {"/".join(name_path(entry["parameter"])) for step in steps
            for entry in step.get("set") or [] if entry.get("of") == INHERITED}


def model_differs(study_model: str, workflow_path: str, step: str = "",
                  fallback_libraries: list[str] = ()) -> dict | None:
    """How the study's model at ``study_model`` differs from the CellML model the workflow
    beside it in an archive runs: ``{file, equations, values}`` (``model_difference``), or None
    when they compute the same thing.

    PhLynx can return a study with its model edited and its workflow's as sent, and the
    workflow then runs without the edit. ``step`` is the step the study is of (the study's
    name); its model is compared, else the target's. A value a step of the workflow gives is
    not compared, since a run replaces it, unless the step scales the target's own value. A
    model that is not a CellML file, or cannot be read, is not compared (:func:`offer` reports
    a module array PhLynx changed). No error here stops an import."""
    from model_difference import Maths, difference  # noqa: PLC0415

    path = Path(workflow_path)
    try:
        raw = _read_json(path)
        if not isinstance(raw, dict):
            return None
        # a shared fit step's part is packed as "<step>__<part>"
        own = next((s["model"] for s in raw.get("steps") or []
                    if s.get("model") and s.get("id") in (step, step.split("__")[0])), None)
        model = own or raw.get("target")
        if not isinstance(model, dict) or not isinstance(model.get("cellml_model_path"), str):
            return None
        file = path.parent / model["cellml_model_path"]
        values = {}
        if isinstance(model.get("parameters"), str):
            values = {name: float(value) for name, (value, _units, _reference) in
                      parameter_values(str(path.parent / model["parameters"])).items()
                      if _number(value) is not None}
        study, runs = Maths(_flat_text(Path(study_model))), Maths(_flat_text(file), values)
        if difference(study, runs) is None:
            return None
        try:
            given = set(_steps_giving(path, list(fallback_libraries)))
            given -= _scaled_from_target(raw.get("steps") or [])
        except WorkflowOriginError:
            given = set()   # opening the workflow says what is wrong with it
        found = difference(study, runs, given)
    except Exception:  # noqa: BLE001 - the notice is optional, the import is not
        log.warning("could not compare the study's model with its workflow's", exc_info=True)
        return None
    return {"file": file.name, **found} if found else None


def update(archive_workflow: str, *, working_dir: str,
           fallback_libraries: list[str] = ()) -> dict:
    """Bring the origin of the archive's workflow at ``archive_workflow`` up to date.

    Writes each file the archive changed since the send (its digest is not the recorded
    one, or the send had no such file), where the origin keeps it; a file the origin has
    the same already is left. Of the target's parameters, only the values changed since the
    send are written into the origin's file. Each file replaced is backed up first, under
    ``<W>/inputs/workflows/<name>_before_update/<stamp>/``. Only an origin in the working
    dir (:func:`origin_in`) is updated.
    Returns ``{origin, written, added, held, conflicts, backup}``: ``held`` are the values
    changed in PhLynx that a step gives, not written (:func:`_edited_parameters`);
    ``conflicts`` are files changed at the origin since the send too, updated all the same (their old content in the backup).
    """
    origin, writes, held = _writes(archive_workflow, working_dir, list(fallback_libraries))
    backup = _back_up(origin, [(d, e) for d, _b, e, _c in writes if e is not None], working_dir)
    for dest, blob, _existing, _conflict in writes:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(blob)
    return {
        "origin": str(origin),
        "written": [str(d) for d, _b, e, _c in writes if e is not None],
        "added": [str(d) for d, _b, e, _c in writes if e is None],
        "held": held,
        "conflicts": [str(d) for d, _b, _e, c in writes if c],
        "backup": backup,
    }


def _back_up(origin: Path, files: list[tuple[Path, bytes]], working_dir: str) -> str | None:
    """Keep the content of each file about to be replaced, at its path below a common
    folder; where the backup went, or None with nothing to keep."""
    if not files:
        return None
    paths = [d for d, _ in files] + [origin]
    common = Path(os.path.commonpath([str(p) for p in paths]))
    stage = Path(tempfile.mkdtemp(prefix="workflow_backup_"))
    try:
        for dest, content in files:
            copy = stage / dest.relative_to(common)
            copy.parent.mkdir(parents=True, exist_ok=True)
            copy.write_bytes(content)
        (stage / "BACKUP.md").write_text(
            f"Files of the workflow {origin} as they were before it was updated from a "
            f"PhLynx archive, at their paths below {common}.\n")
        import working_dir as wd  # noqa: PLC0415

        try:
            return str(wd.store(working_dir, f"workflows/{origin.stem}_before_update",
                                stage, "BACKUP.md").parent)
        except wd.WorkingDirUnavailable:
            pass
        dest = origin.parent / "backups" / time.strftime("%Y-%m-%d_%H%M%S")
        shutil.copytree(stage, dest)
        return str(dest)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
