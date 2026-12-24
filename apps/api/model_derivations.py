"""The files a model needs beside it to run its Python derivations.

libcuflynx generates such a model with ``<prefix>_python_derivations.json`` and the
functions' files (``derivations/<name>/<file>.py``) in its folder, and runs the functions
whenever a parameter they read is set. A copy of the model alone runs with the stored
values instead, so every place that copies a model copies these with it, through this module
(on libcuflynx's ``derivations.runtime``). Each copied model has its own folder: two models
may have different functions at one path.
"""

from __future__ import annotations

import os
import posixpath
import tempfile
from pathlib import Path

import working_dir
from ca_imports import CaImportError, ca_from

#: What libcuflynx names the file after (``<prefix>_python_derivations.json``).
SUFFIX = "_python_derivations.json"

NEEDS_CA = (
    "{model} has Python derivations, and copying them with a model needs a "
    "circulatory_autogen (libcuflynx) with derivations.runtime.copy_python_derivations "
    "(physiomelinks/circulatory_autogen#1039). Point Settings -> CA dir at one, or upgrade "
    "libcuflynx.")

NOT_WITH_IT = (
    "{model} has Python derivations ({names}), and the files that run them are not with it: "
    "{file} and the derivations/ folder beside it. Load them together: choose the folder that "
    "holds the model, or an archive of it.")


class ModelDerivationsError(ValueError):
    """A model's Python derivations cannot be copied with it, so it would run without them."""


def _file_beside(model: Path) -> Path | None:
    """The derivations file beside ``model``, a flat model's under its prefix's name too."""
    for stem in (model.stem, model.stem.removesuffix("_flat")):
        path = model.with_name(stem + SUFFIX)
        if path.is_file():
            return path
    return None


def copy(model: str | os.PathLike, new_model: str | os.PathLike) -> list[Path]:
    """Copy the files ``model`` runs its Python derivations from beside its copy
    ``new_model``; the copies, none for a model without any.

    Raises :class:`ModelDerivationsError` when a file is missing, or the configured CA
    predates the copy.
    """
    model = Path(model)
    beside = _file_beside(model)
    try:
        copy_files, marked = ca_from(
            "derivations.runtime", "copy_python_derivations", "marked_derivations")
    except CaImportError as exc:
        if beside is None:
            return []
        raise ModelDerivationsError(NEEDS_CA.format(model=model.name)) from exc
    if beside is None and (names := marked(str(model))):
        raise ModelDerivationsError(NOT_WITH_IT.format(
            model=model.name, names=", ".join(names),
            file=model.stem.removesuffix("_flat") + SUFFIX))
    try:
        return [Path(p) for p in copy_files(str(model), str(new_model))]
    except ValueError as exc:  # CAInputError, or a file that is not JSON
        raise ModelDerivationsError(
            f"{str(exc).replace(f'{model.parent}{os.sep}', '')} Load the model with the whole "
            "folder that holds it.") from exc


def members(model: str | os.PathLike, name: str) -> dict[str, bytes]:
    """The files ``model`` runs its Python derivations from, as ``{path: bytes}`` relative to
    a copy of it called ``name``: what goes in an archive beside that member."""
    with tempfile.TemporaryDirectory() as folder:
        return {path.relative_to(folder).as_posix(): path.read_bytes()
                for path in copy(model, Path(folder) / name)}


def members_from_archive(archive: dict[str, bytes], member: str, text: bytes,
                         name: str) -> dict[str, bytes]:
    """:func:`members` of the model ``text``, loaded from ``member`` of an archive
    (``{path: bytes}``), whose files are beside that member."""
    folder = posixpath.dirname(member)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        for path, blob in archive.items():
            if not path.endswith((SUFFIX, ".py")):
                continue
            target = (root / posixpath.relpath(path, folder or ".")).resolve()
            if root in target.parents:  # an archive's paths are not to be trusted
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(blob)
        model = root / posixpath.basename(member)
        model.write_bytes(text)
        return members(model, name)


def store(directory: str | os.PathLike, model: str | os.PathLike, name: str,
          data: bytes | None = None) -> Path:
    """Store ``model`` (or ``data``, the same model with other values) as the study's model
    ``name`` in the working dir (``working_dir.store``), with the files its Python derivations
    run from; its path."""
    with tempfile.TemporaryDirectory() as folder:
        if copy(model, Path(folder) / name):
            (Path(folder) / name).write_bytes(
                Path(model).read_bytes() if data is None else data)
            return working_dir.store(directory, "model", folder, name)
    return working_dir.store(directory, "model", model if data is None else data, name)
