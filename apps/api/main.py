"""FastAPI backend for the CellML slider-visualisation app.

Endpoints
---------
GET  /api/health                       liveness probe
POST /api/models/upload                upload a .cellml file -> metadata
GET  /api/models/{model_id}/variables  classified variable lists
GET  /api/models/{model_id}/source     the .py / .mmt the user actually wrote
POST /api/models/{model_id}/edit       open that source in the user's own editor
POST /api/simulate                     single run (circulatory_autogen helper)
POST /api/protocol/run                 multi-experiment protocol run
POST /api/obs_data/upload              load obs_data.json (protocol + overlays)
POST /api/params_for_id/upload         load a params_for_id (JSON; a CSV is converted) -> slider specs

Simulation is delegated to circulatory_autogen via :mod:`engine`; parsing of
CellML metadata, obs_data and params_for_id is dependency-light so these routes
work (and are unit-tested) without Myokit installed.
"""

from __future__ import annotations

import base64
import contextlib
import errno
import hashlib
import io
import json
import copy
import os
import re
import secrets
import shutil
import tempfile
import threading
import time
import uuid
import zipfile
from collections import OrderedDict
from pathlib import Path
from typing import Literal

import yaml

from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from calibration import (
    calibration,
    list_python_interpreters,
    reset_python_cache,
    resolve_mpiexec,
)
from cellml_flatten import (
    CellMLFlattenError,
    flatten_bundle,
    has_imports,
    imported_hrefs,
    pick_main_cellml,
)
from cellml_meta import CellMLModel, CellMLParseError, parse_cellml
from py_model_meta import PyModelParseError, looks_like_py_filename, parse_py_model
import solver_plots
import mmt_protocol
import model_derivations
import myokit_import
import easyml_import
import omex_import
import omex_export
import bundled_library
import library_calibration
import open_link
from inbox import APP_NAME, MAX_DELIVERY_BYTES, RECEIVE_PORTS, inbox  # noqa: F401 - RECEIVE_PORTS is the contract
from presence import presence
from aadc_check import aadc_status
import editor_launch
from version import __version__
from compiler_check import compiler_status
from engine import LiveRunStopped, SimulationError, engine, _circulatory_autogen_src
from examples import EXAMPLE_MODELS, media_type as example_media_type
from local_sensitivity import local_gradient_sources
import ca_imports
import export_pipeline
import schema_checks
import solver_yield
from optimiser_budget import default_method as default_param_id_method
from model_codegen import resolve_model_path, reset_cache as reset_codegen
from obs_data import (
    ObsData,
    ObsDataError,
    ca_accepts_held_out,
    ca_supports_prediction_features,
    parse_obs_data,
)
import obs_extract
from obs_extract.job import obs_extract_jobs
from obs_options import get_obs_data_options, get_operation_funcs, reset_cache as reset_obs_options
import obs_cost
import cost_gradient
import cost_sensitivity
from obs_series import compute_output_series
import params_json
import ca_run_history
import calibrated_cellml
import load_outputs
import study_manifest
import step_inputs
import step_variables
import study_workflow
import tab_drops
from params_for_id import ParamsForIdError, drop_missing_targets, parse_params_for_id
import saved_runs
from param_io import ParamIOError, load_param_values, save_param_values
from runtime_paths import default_python, frontend_dist, is_frozen, resources_dir
import settings_store
from solver_options import (
    ad_available,
    check_solver_info,
    filter_solver_info,
    get_analysis_options,
    emulator_availability,
    get_param_id_methods,
    get_param_modifier_operations,
    get_param_prior_types,
    gradient_sources,
    get_solver_options,
    reset_cache as reset_solver_options,
)
from user_funcs import (
    FUNC_KINDS,
    FuncPaths,
    UserFuncError,
    convention_path as user_func_convention_path,
    delete_user_func,
    refresh_options as refresh_user_func_options,
    external_path as user_func_path,
    external_paths as user_func_paths,
    install_funcs_from_file,
    model_source_path as study_model_source_path,
    read_user_funcs,
    save_model_module,
    save_model_source,
    save_user_func,
)
from sensitivity import param_reduction as param_reduction_jobs
from sensitivity import sensitivity
import workflow_manager
import workflow_origin
import symbol_mapping
import working_dir
import unit_options
from wire_aliases import WorkingDirAliases
from workflow_manager import workflow
from emulator import emulator
from rom import RomCallError, read_results, rom, summary_rows
from uq import uq

app = FastAPI(title="CUFLynx API", version=__version__)

#: The Vite dev server's page, which is CUFLynx's own.
DEV_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]

#: Origins whose pages may read the API's answers: the dev server, and PhLynx, which finds a
#: running CUFLynx and hands it a study through the inbox (#287). An explicit list, never ``*``.
ALLOWED_ORIGINS = [*DEV_ORIGINS, "https://www.phlynx.com", "https://phlynx.com"]

#: All that a page other than CUFLynx's own may ask for, whatever its origin: whether CUFLynx
#: is running, and a delivery, which then waits for the user's answer in CUFLynx's dialog.
#: A new route for PhLynx is added here, one reviewed line each.
OTHER_PAGES_MAY = {("GET", "/api/health"), ("POST", "/api/inbox")}

#: The names CUFLynx answers to. A site whose own name points at 127.0.0.1 (DNS rebinding)
#: looks like CUFLynx's own page in every other way.
HOSTS = ["localhost", "127.0.0.1"]

# ``working_dir`` on the wire, ``/api/working-dir/*`` routes, and the names they replace.
app.add_middleware(WorkingDirAliases)


@app.exception_handler(working_dir.WorkingDirUnavailable)
async def _working_dir_unavailable(_request: Request, exc: Exception) -> JSONResponse:
    """A CA too old to store a working dir's inputs: say which CA is needed, from any route."""
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(model_derivations.ModelDerivationsError)
async def _model_derivations_missing(_request: Request, exc: Exception) -> JSONResponse:
    """A model that would run without its Python derivations: refused, from any route."""
    return JSONResponse(status_code=422, content={"detail": str(exc)})

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def _allow_private_network(request: Request, call_next):
    """Answer Chrome's Private Network Access preflight.

    A page on the public internet reaching 127.0.0.1 is a private-network request:
    Chrome sends ``Access-Control-Request-Private-Network: true`` on the preflight
    and refuses the real request unless the response grants it. ``CORSMiddleware``
    knows nothing about this header, so the grant has to be added here.

    Only ever added for an origin already in ``ALLOWED_ORIGINS`` -- the CORS layer
    decides *who* may talk to us, and this only says "yes, I know I am local".

    This corner of the platform is moving: Chrome's successor proposal (Local
    Network Access) intends to put a browser permission prompt in front of these
    requests. That would add a prompt rather than break this, but the flow's UX is
    not entirely ours.
    """
    response = await call_next(request)
    if (
        request.method == "OPTIONS"
        and request.headers.get("access-control-request-private-network") == "true"
        and request.headers.get("origin") in ALLOWED_ORIGINS
    ):
        response.headers["Access-Control-Allow-Private-Network"] = "true"
    return response


def _from_other_page(request: Request) -> bool:
    """Whether a web page other than CUFLynx's own sent this request. A request with neither
    header is not from a page (a script, curl, the desktop shell)."""
    origin = request.headers.get("origin")
    if origin is not None:
        return origin not in (*DEV_ORIGINS, f"{request.url.scheme}://{request.headers.get('host')}")
    # a page's plain GET (an image, a script tag, a no-cors fetch) carries no Origin
    return request.headers.get("sec-fetch-site", "none") not in ("same-origin", "none")


@app.middleware("http")
async def _refuse_other_pages(request: Request, call_next):
    """Refuse other pages every API route but ``OTHER_PAGES_MAY``. CORS only stops them reading
    an answer: the request itself would still be carried out."""
    path, method = request.scope["path"], request.method
    if method == "OPTIONS":  # a preflight is answered as the request it asks about
        method = request.headers.get("access-control-request-method", method)
    if (path.startswith("/api/") and (method, path) not in OTHER_PAGES_MAY
            and _from_other_page(request)):
        return JSONResponse(status_code=403, content={
            "detail": "only CUFLynx's own page may use this route"})
    return await call_next(request)


@app.middleware("http")
async def _count_requests(request: Request, call_next):
    """Count the requests being served, so an in-process solve pauses for them
    (:mod:`solver_yield`)."""
    with solver_yield.request():
        return await call_next(request)


app.add_middleware(TrustedHostMiddleware, allowed_hosts=HOSTS)

UPLOAD_DIR = Path(tempfile.gettempdir()) / "cuflynx_uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

# The figures an external_python model draws for itself live under the uploads
# dir, so the TTL prune below ages them out with everything else. Told to the
# store rather than duplicated in it: one definition of where uploads go.
solver_plots.set_root(UPLOAD_DIR / "solver_plots")

# Uploads outlive the session that made them on purpose: _get_model() re-derives
# a model from its .cellml after a --reload, and a calib_/sa_/uq_ run dir is read
# back for results. Nothing ever removed them, so a long-lived server accumulated
# every model, obs_data and run directory it had ever been given, in a temp dir
# the OS only clears at boot. Age them out at startup instead.
UPLOAD_TTL_DAYS = float(os.environ.get("CUFLYNX_UPLOAD_TTL_DAYS", "7"))


def prune_upload_dir(directory: Path = UPLOAD_DIR, ttl_days: float = UPLOAD_TTL_DAYS) -> int:
    """Delete uploads and run directories untouched for *ttl_days*.

    Returns the number of entries removed. A ttl of 0 or less disables the
    prune. Never raises: a temp dir we cannot tidy must not stop the server.
    """
    if ttl_days <= 0:
        return 0
    cutoff = time.time() - ttl_days * 86400
    removed = 0
    try:
        entries = list(directory.iterdir())
    except OSError:
        return 0
    for entry in entries:
        try:
            if entry.stat().st_mtime >= cutoff:
                continue
            if entry.is_dir():
                shutil.rmtree(entry, ignore_errors=True)
            else:
                entry.unlink(missing_ok=True)
            removed += 1
        except OSError:
            continue
    return removed


prune_upload_dir()


class _ModelRecord:
    def __init__(self, model_id: str, path: Path, meta: CellMLModel,
                 file_prefix: str | None = None):
        self.model_id = model_id
        self.path = path
        self.meta = meta
        #: The study's ``file_prefix``: the stem of the file the user loaded, and
        #: the name circulatory_autogen builds everything else out of -- the run
        #: directory ``<method>_<file_prefix>_<obs_prefix>``, the generated model
        #: under ``generated_models/<file_prefix>/``, ``<file_prefix>_calibrated``,
        #: ``emulators/<file_prefix>_<obs_prefix>``.
        #:
        #: **Not the CellML ``<model name>``.** These used to be the model name,
        #: so a study loaded from ``3compartment_flat.cellml`` ran as
        #: ``CardiovascularSystem`` -- the name inside the file -- and its results
        #: landed under a prefix nothing else in the app used. CA keys on
        #: file_prefix, and one study cannot have two names.
        self.file_prefix = file_prefix or None
        self.obs_data: ObsData | None = None
        # Raw input files persisted on disk for circulatory_autogen calibration.
        self.obs_path: Path | None = None
        self.params_path: Path | None = None
        # roles a reopen is opening from a file dropped on a step's tab (:func:`_write_study_file`)
        self.from_drops: frozenset[str] = frozenset()
        # The .omex this study was loaded from, kept whole so it can be sent back
        # with every member CUFLynx does not understand intact (#287/#290).
        self.archive_path: Path | None = None
        #: The working dir this study's inputs are kept in, once one is known
        #: (:func:`_bind_working_dir`). Until then they are in the uploads dir.
        self.working_dir: str | None = None
        #: The inputs the user saved (dropped, uploaded or saved in an editor), by kind, each with
        #: the working dirs it has been stored as saved in (:func:`_store_root`), empty until it
        #: has. An input read back (a reopen, a step's tab) is not listed. :func:`_bind_working_dir`
        #: stores an input as saved only in a working dir it has not been stored as saved in yet.
        self.saved_inputs: dict[str, set[str]] = {}
        #: The model as kept in the working dir (``inputs/model/<prefix>.cellml``).
        self.working_model: Path | None = None
        #: A workflow step's tab: the step and its own obs_data and params_for_id, which the
        #: tab reads and writes (:func:`_open_on_step_files`).
        self.step_files: dict | None = None
        #: The model is one CA generated for a workflow's tab, not a file of the user's.
        self.generated_model = False
        #: The calibration whose results this study was opened with -- a calibration
        #: step's tab in the Workflow tab -- as ``{"results_dir", "step", "workflow"}``.
        #: Its best fit is the previous best fit until this session calibrates.
        self.opened_calibration: dict | None = None
        #: The modifiers of the finished calibrations whose fitted values this model may hold
        #: (``load_outputs.modifier_runs``), for a tab of a workflow; None for a study, whose
        #: are its working dir's.
        self.modifier_runs: list[dict] | None = None
        #: ``{qname: value}`` of the targets and inputs of the modifiers whose baselines are a
        #: finished run's, as that run started from them (:func:`_param_entries`). A run is given the model at them (:func:`_run_model_file`).
        self.run_baselines: dict[str, float] = {}
        # the study workflow's own target, when the study is one of its steps opened as the
        # study (/api/workflow/view): what runs from it name as their model -- its CellML or
        # external model file, or (study_model) a module array target, paths made absolute
        self.study_target: str | None = None
        self.study_model: dict | None = None
        #: A workflow tab's user func files, the ones its workflow names
        #: (:meth:`WorkflowManager.func_paths`); None for a study, whose funcs are its
        #: working dir's. Read through :func:`_funcs_source`.
        self.func_paths: FuncPaths | None = None


# In-memory registry of uploaded models (process-scoped session store).
_models: dict[str, _ModelRecord] = {}


def _uploaded_model_dir(model_id: str) -> Path:
    """The folder of an uploaded model that came with other files it runs from."""
    return UPLOAD_DIR / model_id / "model"


def _save_uploaded_model(model_id: str, raw: bytes, filename: str,
                         archive: dict[str, bytes] | None = None,
                         member: str | None = None) -> tuple[Path, str]:
    """Keep an uploaded CellML model, called ``filename`` by the user; its path and the study's
    prefix. One with Python derivations goes in a folder of its own, with the files of
    ``archive`` (beside ``member``) they run from."""
    name = f"{_display_stem(Path(filename).stem, 'model')}.cellml"
    files = model_derivations.members_from_archive(archive or {}, member or filename, raw, name)
    path = UPLOAD_DIR / f"{model_id}.cellml"
    if files:
        path = _uploaded_model_dir(model_id) / name
        for relative, blob in files.items():
            (path.parent / relative).parent.mkdir(parents=True, exist_ok=True)
            (path.parent / relative).write_bytes(blob)
    path.write_bytes(raw)
    return path, _remember_prefix(model_id, filename)


def _get_model(model_id: str) -> _ModelRecord:
    record = _models.get(model_id)
    if record is None:
        # Recover from the persisted upload if the in-memory registry lost it
        # (e.g. a dev-server --reload wiped it). The model file still lives in
        # UPLOAD_DIR, so a parameter change / new plot can re-derive the model
        # and regenerate its python/casadi build instead of failing. obs_data /
        # params_for_id aren't restored (re-upload to run protocols / calibration).
        # Both upload formats are recoverable, and by the same rule: re-derive
        # the metadata from the persisted file with the parser that made it.
        # An external_python model is re-read by AST here exactly as it was at
        # upload -- recovery must not become the one path that imports it.
        for suffix, parse, failure in (
            (".cellml", parse_cellml, CellMLParseError),
            (".py", parse_py_model, PyModelParseError),
        ):
            path = UPLOAD_DIR / f"{model_id}{suffix}"
            if not path.is_file() and suffix == ".cellml":
                path = next(_uploaded_model_dir(model_id).glob("*.cellml"), path)
            if not path.is_file():
                continue
            try:
                meta = parse(path.read_bytes())
            except failure:
                continue
            record = _ModelRecord(model_id, path, meta, _recover_prefix(model_id))
            record.archive_path = _model_archive_path(model_id)
            _models[model_id] = record
            return record
        raise HTTPException(status_code=404, detail=f"model {model_id!r} not found")
    return record


#: A model id is generated here (``uuid4().hex``), but on the way back in it is a
#: client string, and the one rule for those is that they are never joined onto a
#: path unchecked -- the same discipline ``solver_plots`` applies to its segments.
_SAFE_MODEL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")

#: The suffixes of a model *source*: the file the user wrote, as opposed to the
#: model CUFLynx runs. Ordered by how directly they are the model -- an
#: external_python model **is** its ``.py``, while a ``.mmt`` or an EasyML
#: ``.model`` sits beside the CellML it was converted into at import (#27).
#: A plain CellML model has no
#: entry here on purpose: it is edited in PhLynx, and the flattened document
#: CUFLynx generated is not a file the user has ever seen.
MODEL_SOURCE_SUFFIXES = (".py", ".mmt", ".model")


def _save_model_source(model_id: str, suffix: str, data: bytes) -> None:
    """Keep the dropped file beside the model derived from it.

    Only for a model whose source is *not* what gets simulated: a ``.mmt`` is
    converted to CellML at the door, so without this the file the user wrote
    exists nowhere on the server and "show me my model" has nothing to show.
    The converted CellML is still written exactly as before -- it is what every
    simulation path uses, and this copy is only ever read back to look at.
    """
    with contextlib.suppress(OSError):
        (UPLOAD_DIR / f"{model_id}{suffix}").write_bytes(data)


def _model_source_path(model_id: str) -> Path | None:
    """The stored source for *model_id*, or None when it has none."""
    if not _SAFE_MODEL_ID.match(str(model_id or "")):
        return None
    for suffix in MODEL_SOURCE_SUFFIXES:
        path = UPLOAD_DIR / f"{model_id}{suffix}"
        if path.is_file():
            return path
    return None


#: The archive a study was loaded from, kept whole beside the model derived from
#: it. Deliberately **not** in ``MODEL_SOURCE_SUFFIXES``: that tuple drives the
#: "Edit source" button, and an ``.omex`` there would try to open a zip in the
#: user's text editor. Its only reader is the PhLynx send, which has to return
#: every member CUFLynx does not understand byte-for-byte (#287/#290).
MODEL_ARCHIVE_SUFFIX = ".omex"


def _save_model_archive(model_id: str, data: bytes) -> Path | None:
    """Keep the uploaded archive; never fatal, the study still loaded without it."""
    path = UPLOAD_DIR / f"{model_id}{MODEL_ARCHIVE_SUFFIX}"
    with contextlib.suppress(OSError):
        path.write_bytes(data)
        return path
    return None


def _model_archive_path(model_id: str) -> Path | None:
    """The stored source archive for *model_id*, or None when it has none."""
    if not _SAFE_MODEL_ID.match(str(model_id or "")):
        return None
    path = UPLOAD_DIR / f"{model_id}{MODEL_ARCHIVE_SUFFIX}"
    return path if path.is_file() else None


#: Where a model's ``file_prefix`` is kept so it survives the in-memory registry.
#: ``_get_model`` re-derives a record from the uploaded file after a dev-server
#: reload, and the uploaded file is named by model_id -- so without this the study
#: would quietly change prefix mid-session and its next run would land in a second
#: directory beside the first.
PREFIX_SUFFIX = ".prefix"


def _remember_prefix(model_id: str, filename: str | None) -> str:
    """The study's prefix from the file it was loaded as, kept beside the upload."""
    prefix = _display_stem(Path(str(filename or "")).stem, "model")
    with contextlib.suppress(OSError):
        (UPLOAD_DIR / f"{model_id}{PREFIX_SUFFIX}").write_text(prefix, encoding="utf-8")
    return prefix


def _recover_prefix(model_id: str) -> str | None:
    try:
        return (UPLOAD_DIR / f"{model_id}{PREFIX_SUFFIX}").read_text(encoding="utf-8").strip()
    except OSError:
        return None


def _study_dir(model_id: str) -> Path:
    """This model's own corner of the upload directory.

    The study's obs_data and params_for_id are named after the study rather than
    after the session -- see :func:`_study_file` -- so they need somewhere the
    name cannot collide with another model loaded in the same session. The
    directory carries the model_id; the files carry the study's name.
    """
    directory = UPLOAD_DIR / model_id
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _input_kind(suffix: str) -> str:
    """The ``inputs/`` folder a study file with this suffix belongs in."""
    return "params_for_id" if "params_for_id" in suffix else "obs_data"


def _study_file(record: "_ModelRecord", suffix: str) -> Path:
    """Where a study's obs_data / params_for_id is kept for CA to read.

    **The name matters to circulatory_autogen.** CA takes its
    ``param_id_obs_file_prefix`` from the obs_data's *filename*, and builds the
    run directory (``<method>_<file_prefix>_<obs_prefix>``) and the emulator
    directory out of it. These files used to be named ``<model_id>_obs_data.json``
    -- a session uuid -- so a real run landed in
    ``genetic_algorithm_Study_2e40cca71775406d85df803806997208_obs_data``, and
    re-uploading the same obs_data produced a *different* uuid and therefore a
    different run directory: results for one study scattered across as many
    directories as the session had upload events, none of them reopening as the
    same study.
    """
    return _study_dir(record.model_id) / f"{_record_prefix(record)}{suffix}"


def _write_study_file(record: "_ModelRecord", suffix: str, data: bytes,
                      saved: bool = True) -> Path:
    """Write a study's obs_data / params_for_id (named by :func:`_study_file`); the path
    a run is given.

    The session's copy, and once the record has a working dir, a version of it stored
    there (``working_dir.store``): a new content gets a new dated folder and the earlier
    version stays where it is. ``saved=False`` (a reopen reading back what the folder holds)
    leaves a content stored before at the time it was saved.
    """
    path = _study_file(record, suffix)
    path.write_bytes(data)
    kind = _input_kind(suffix)
    own = _unedited_step_file(record, kind, path)
    if own is not None or not saved:
        record.saved_inputs.pop(kind, None)
    else:
        record.saved_inputs[kind] = set()
    if own is not None:
        if saved:
            _note_drop(record, kind, None)
        return own
    if record.working_dir:
        # a drop, or a copy of one (a tab's, or a reopen's of the drop it opens): never stored
        # under the study's own name where one name is one file, and never the study's
        drop = kind in ((record.step_files or {}).get("inputs") or {}) or (
            not saved and kind in record.from_drops)
        stored = working_dir.store(record.working_dir, kind, path, saved=saved,
                                   name=_drop_name(path, data, kind) if drop else None)
        if saved:
            record.saved_inputs[kind].add(_store_root(record.working_dir))
            _note_drop(record, kind, stored)
        elif drop:
            tab_drops.copied(record.working_dir, stored)
        return stored
    return path


def _drop_name(path: Path, data: bytes, role: str) -> str:
    """The name a file dropped on a step's tab, or a copy of one, is stored under: its own with
    its content's hash, never the study's own name. In a working dir keeping one copy per input
    (where a name is one file) another workflow's step of the same id, or a new step given a
    renamed step's old id, then never overwrites it; and a reopen, which reuses a stored file of
    the same name and content, never takes a drop for the study's own file or the other way.
    The hash goes before the role (``kir_a8850257_params_for_id.json``): the name still ends
    in it, which is how an archive's and a run's files are told apart (``omex_import``).
    ``role`` is the file's kind, ``obs_data`` or ``params_for_id``."""
    head = path.stem[:-len(role)] if path.stem.endswith(role) else f"{path.stem}_"
    return f"{head}{hashlib.sha256(data).hexdigest()[:8]}_{role}{path.suffix}"


def _note_drop(record: "_ModelRecord", role: str, stored: Path | None) -> None:
    """Record that a step's tab now opens ``stored`` as its ``role``, a file dropped on it, or
    the step's own file again (None) (:mod:`tab_drops`)."""
    files = record.step_files or {}
    if record.working_dir and role in (files.get("inputs") or {}):
        tab_drops.record(record.working_dir, files["workflow"], files["step"], role, stored)


def _store_root(directory: str) -> str:
    """The folder ``directory``'s inputs are stored in, resolved: the one-copy working dir it
    is inside, or itself. Two spellings of one working dir (a trailing slash, ``~``, a link)
    give the same root."""
    directory = os.path.expanduser(directory)
    return os.path.realpath(working_dir.one_copy(directory) or directory)


def _model_file(record: "_ModelRecord") -> str:
    """The model file a run is given: the working dir's copy once there is one."""
    return str(record.working_model or record.path)


def _open_on_step_files(record: "_ModelRecord", view: dict, step_id: str) -> None:
    """Point a step's tab at the step's own obs_data and params_for_id, so the study and its
    runs use the files the workflow names, and no copy of them goes into ``inputs/``.

    A step shown a copy (:mod:`step_inputs`) keeps it with the session, and its runs in the
    workflow are given the step's file (:func:`_give_step_files`). A CSV, which CA does not
    read, is left to the converted copy every upload gets. A tab of no step (a library
    module's) is a study of its own.
    """
    try:
        own = workflow.step_input_paths(step_id)
    except workflow_manager.WorkflowError:
        return
    place = view.get("place") if view.get("params_for_id_path") != own["params_for_id_path"] else None
    files = {"workflow": workflow.path, "step": step_id, "place": place, "inputs": {}}
    for role, attr in step_inputs.ATTRS.items():
        path, given = own[f"{role}_path"], view.get(f"{role}_path")
        current = getattr(record, attr)
        if current is None or not path or not path.lower().endswith(".json"):
            continue
        entry = {"own": path, "shown": None}
        if given == path:
            entry["path"] = Path(path)
        else:
            entry["shown"] = step_inputs.read(current)
            entry["path"] = _study_dir(record.model_id) / "step" / Path(current).name
            entry["path"].parent.mkdir(exist_ok=True)
            shutil.copyfile(current, entry["path"])
        setattr(record, attr, entry["path"])
        files["inputs"][role] = entry
    result = view.get("result")
    files["result"] = result if isinstance(result, dict) and result.get("step") == step_id else {}
    record.step_files = files


def _drop_note(record: "_ModelRecord", role: str, stored: Path) -> dict:
    """What a file dropped on a step's tab adds to its upload's reply: the file stored in the
    working dir (``dropped``), the step's own (``step_file``), and a short note that the tab
    opens it next time (:func:`_open_stored_drops`), naming its folder in the working dir.
    Empty for a study of no step, and for a drop that is the step's file (nothing stored, or
    the step's file is itself in ``inputs/``)."""
    entry = ((record.step_files or {}).get("inputs") or {}).get(role)
    if (entry is None or working_dir.stored_version(stored) is None
            or os.path.realpath(stored) == os.path.realpath(entry["own"])):
        return {}
    folder = os.path.relpath(stored.parent, record.working_dir)
    return {"dropped": str(stored), "step_file": str(entry["own"]), "stored_note": (
        f"Stored in {folder}{os.sep}. Step {record.step_files['step']}'s tab opens it next "
        "time; the workflow's own file is unchanged.")}


def _open_stored_drops(record: "_ModelRecord", result: dict) -> None:
    """Open on a step's tab the obs_data or params_for_id last dropped on it in this working
    dir (:mod:`tab_drops`), when it was saved after the step's own file and the step's last
    run (:func:`load_outputs.saved_last`); ``result``'s part then names it as ``dropped``,
    until the step's own file is the drop (a run from the tab gives it the step). A
    tab with no such drop opens the step's own file, also when it held a drop before (one
    dropped back, or another working dir's)."""
    files = record.step_files or {}
    if not record.working_dir or not files.get("inputs"):
        return
    parts, dropped = {}, {}
    for role, entry in files["inputs"].items():
        stored = tab_drops.opened(record.working_dir, files["workflow"], files["step"], role)
        notes: list = []
        if stored is not None and load_outputs.saved_last(
                role, entry["own"], str(stored), files["result"], notes,
                workflow.output_dir) == str(stored):
            parts[role] = (stored.name, stored.read_bytes())
            # after a run from the tab the step's own file is the drop: no longer named as one
            runs = os.path.realpath(stored) == os.path.realpath(entry["own"])
            if not runs:
                dropped[role] = str(stored)
            result["warnings"].extend([
                f"step {files['step']}: runs the {role} dropped on its tab, {stored}" if runs else
                f"step {files['step']}: opened the {role} dropped on its tab, {stored}; the "
                f"workflow's file {entry['own']} is unchanged", *notes])
        elif Path(getattr(record, step_inputs.ATTRS[role])) != Path(entry["path"]):
            parts[role] = (Path(entry["own"]).name, Path(entry["path"]).read_bytes())
    if parts:
        _attach_study_inputs(record, parts.get("obs_data"), parts.get("params_for_id"), result,
                             saved=False)
    for role, path in dropped.items():
        if isinstance(result.get(role), dict) and not result[role].get("error"):
            result[role]["dropped"] = path


def _on_step_file(record: "_ModelRecord", role: str) -> dict | None:
    """The step file entry the study's ``role`` input is, or None when it is another file."""
    entry = ((record.step_files or {}).get("inputs") or {}).get(role)
    return entry if entry and entry["path"] == getattr(record, step_inputs.ATTRS[role]) else None


def _unedited_step_file(record: "_ModelRecord", role: str, path: Path) -> Path | None:
    """The step's input when the file at ``path`` says the same: the step's own params_for_id
    put back after a subset of it was used for another box."""
    entry = ((record.step_files or {}).get("inputs") or {}).get(role)
    if entry is None:
        return None
    try:
        if role == "params_for_id":
            new, old = ([e.as_dict() for e in parse_params_for_id(
                p.read_bytes(), record.meta.initial_values, record.meta.component_ids,
                record.working_dir)] for p in (path, entry["path"]))
        else:
            new, old = step_inputs.read(path), step_inputs.read(entry["path"])
    except (OSError, ValueError):
        return None
    return entry["path"] if new == old else None


def _save_to_step(record: "_ModelRecord", role: str, content: str) -> Path | None:
    """Write an edit made in a step's tab to the step, as the Workflow view's editor does
    (``workflow.write_step_input``: the step's file, or one of its own when others read it).
    The path written; None when this study is not a tab of the open workflow."""
    files = record.step_files
    if not files or files["workflow"] != workflow.path:
        return None
    entry = files["inputs"].get(role)
    edited = content
    if role == "params_for_id" and not params_json.looks_like_json(content.encode()):
        edited = params_json.csv_to_file_text(content.encode())
    copied = bool(entry and entry["shown"] is not None)
    if copied or files["place"]:
        doc = json.loads(edited)
        to_write = json.dumps(step_inputs.to_step(
            doc, entry["shown"] if copied else doc,
            step_inputs.read(entry["own"]) if copied else {}, files["place"]), indent=1)
    else:
        to_write = edited
    path = _workflow_http(workflow.write_step_input, files["step"], role, to_write)
    # an edit can move the workflow (a stored version is written anew) and the step's file
    files["workflow"] = workflow.path
    own = workflow.step_input_paths(files["step"])
    if copied or files["place"]:
        kept = (entry or {}).get("path") or (
            _study_dir(record.model_id) / "step" / f"{_record_prefix(record)}_{role}.json")
        kept.parent.mkdir(exist_ok=True)
        kept.write_text(edited, encoding="utf-8")
        files["inputs"][role] = {"own": path, "path": kept, "shown": json.loads(edited)}
    else:
        files["inputs"][role] = {"own": path, "path": Path(path), "shown": None}
    setattr(record, step_inputs.ATTRS[role], files["inputs"][role]["path"])
    for other, moved in files["inputs"].items():
        now = own[f"{other}_path"]
        if other == role or not now or now == moved["own"]:
            continue
        on_it = _on_step_file(record, other)
        moved["own"] = now
        if moved["shown"] is None:
            moved["path"] = Path(now)
            if on_it:
                setattr(record, step_inputs.ATTRS[other], moved["path"])
    return Path(path)


def _records_of_step(path: str, step_id: str) -> list["_ModelRecord"]:
    """The studies that are a tab of step ``step_id`` (or a part of it) of workflow ``path``."""
    return [r for r in list(_models.values()) if r.step_files and r.step_files["workflow"] == path
            and (r.step_files["step"] == step_id or r.step_files["step"].startswith(f"{step_id}/"))]


def _drop_dirs(path: str, step_id: str) -> set[str]:
    """The working dirs whose drops on tabs of step ``step_id`` of workflow ``path`` a rename
    or deletion changes: the one the workflow was opened with and its open tabs'."""
    return {d for d in [workflow.opened_in, *(r.working_dir for r in _records_of_step(path, step_id))]
            if d}


def _rename_open_step(path: str, old: str, new: str) -> None:
    """Keep the open tabs of a renamed step saving to it."""
    for record in _records_of_step(path, old):
        record.step_files["step"] = new + record.step_files["step"][len(old):]


def _give_step_files(record: "_ModelRecord", config: dict) -> None:
    """Name the step's own files in a workflow run's ``config`` where the tab shows a copy."""
    for role, attr in step_inputs.ATTRS.items():
        entry = _on_step_file(record, role)
        if entry and config.get(attr) == str(entry["path"]):
            config[attr] = str(entry["own"])


def _keep_generated_model(record: "_ModelRecord", directory: str, config: dict) -> None:
    """Store a tab's generated model for a run no step of its workflow is: a direct run, whose
    results name the model they were made with, or a new workflow with it as the target."""
    if not record.generated_model:
        return
    kept = model_derivations.store(directory, record.path, f"{_record_prefix(record)}.cellml")
    for key in ("model_path", "cellml_path", "cellml_model_path"):
        if config.get(key) == str(record.path):
            config[key] = str(kept)
def _param_entries(record: "_ModelRecord", data: bytes | str,
                   directory: str | None = None) -> list:
    """The slider entries of the params_for_id ``data`` on this model. Where the model holds
    the fitted values of a finished calibration, a modifier's baselines are that run's and its
    slider starts at the fitted theta (``record.run_baselines`` keeps them for the runs)."""
    directory = directory or record.working_dir
    runs = record.modifier_runs
    if record.path.suffix == ".py" and record.model_id not in engine.external_parameters:
        runs = []  # its values are its class's, which a run cannot be given others for
    elif runs is None:
        runs = load_outputs.study_modifier_runs(directory)
    entries = parse_params_for_id(data, record.meta.initial_values, record.meta.component_ids,
                                  directory, modifier_runs=runs)
    record.run_baselines = {q: value for e in entries for q, value in e.run_values.items()}
    return entries


def _refresh_param_entries(record: "_ModelRecord", result: dict) -> None:
    """Read an opened study's params_for_id again, once the runs its model comes from are
    known (``modifier_runs``, ``working_dir``)."""
    params = result.get("params_for_id") or {}
    if params.get("params"):
        params["params"] = [e.as_dict() for e in
                            _param_entries(record, record.params_path.read_bytes())]


def _run_model_file(record: "_ModelRecord") -> str:
    """The model file a run is given: :func:`_model_file`, with the targets and inputs
    of a modifier whose baselines are a finished run's at that run's starting values
    (``record.run_baselines``). CA applies theta to the values of the model it is given, so the
    fitted ones would be scaled a second time."""
    source = Path(_model_file(record))
    if not record.run_baselines or source.suffix != ".cellml":
        return str(source)
    text, report = calibrated_cellml.substitute_values(
        source.read_text(encoding="utf-8"), record.run_baselines)
    if report["unresolved"]:
        raise HTTPException(status_code=422, detail=(
            f"the model has no constant for {', '.join(report['unresolved'])}, so the "
            f"modifier's baselines of its calibration cannot be set for this run"))
    return _keep_run_input(record, text.encode("utf-8"), "baselines.cellml", model=source)


def _opened_model_point(record: "_ModelRecord") -> dict[str, float] | None:
    """The opened model's value of each parameter to calibrate (a modifier's theta), when the
    model a run is given holds others (:func:`_run_model_file`); else None."""
    if not record.run_baselines:
        return None
    entries = _param_entries(record, record.params_path.read_bytes())
    return {e.qname: e.initial_value for e in entries if e.initial_value is not None}


def _keep_run_input(record: "_ModelRecord", data: bytes, suffix: str,
                    model: Path | None = None) -> str:
    """Keep a model input made for a run beside the study's model; its path. ``model`` is the
    model ``data`` is a copy of, whose Python derivation files go with it."""
    name = f"{_record_prefix(record)}_{suffix}"
    if record.working_dir and model:
        return str(model_derivations.store(record.working_dir, model, name, data))
    if record.working_dir:
        return str(working_dir.store(record.working_dir, "model", data, name))
    kept = UPLOAD_DIR / "run_inputs" / record.model_id / name
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_bytes(data)
    if model:
        model_derivations.copy(model, kept)
    return str(kept)


def _run_model_path(record: "_ModelRecord", configured: str | None) -> str:
    """The model path of a run's config: :func:`_run_model_file` in the engine's format. The
    *configured* working dir decides which copy of an external_python model every tier runs."""
    source = _run_model_file(record)
    same = source == _model_file(record)
    return resolve_model_path(
        source, engine.model_type, output_dir=configured or None,
        model_id=record.model_id if same else f"{record.model_id}_baselines")


def _run_solver_info(record: "_ModelRecord") -> dict:
    """The solver settings of a run's config, with the values file of an external Python
    model; ``record.run_baselines`` are set in it, as :func:`_run_model_file` does."""
    info = engine.with_external_parameters(
        engine.solver_info_for(record.model_id), record.model_id)
    path = info.get("external_parameters_file")
    if not path or not record.run_baselines:
        return info
    data = _workflow_http(workflow_manager.with_parameter_values, path, record.run_baselines)
    return {**info, "external_parameters_file":
            _keep_run_input(record, data, "baselines_parameters.json")}


def _bind_working_dir(record: "_ModelRecord", directory: str | None) -> None:
    """Keep this study's inputs in ``directory``, the working dir, from now on.

    Copies what is loaded so far -- the model as run, its source and archive, the
    obs_data and params_for_id -- into ``<W>/inputs/<kind>/`` and points the record
    at the copies, so a run records them by a path inside the working dir and the
    folder holds the whole study. Called by every upload that names a working dir and
    by every run. Each content is stored once (``working_dir.store``).

    A workflow's tab stores neither the step's own files, which the workflow names, nor the
    model CA generated for it (:func:`_keep_generated_model`).
    """
    if not directory:
        return
    record.working_dir = directory
    prefix = _record_prefix(record)
    try:
        generated = record.generated_model
        if generated:
            pass
        elif record.path.suffix == ".cellml":
            record.working_model = model_derivations.store(
                directory, record.path, f"{prefix}.cellml")
        elif record.path.suffix == ".py":
            # An external_python model is the study's user_model.py (inputs/funcs/),
            # which is what runs once it exists.
            target = study_model_source_path(".py", directory)
            if not target.is_file():
                save_model_module(record.path.read_bytes(), directory)
        source = _model_source_path(record.model_id)
        if source is not None and source.suffix != ".py" and not generated:
            working_dir.store(directory, "model", source, f"{prefix}{source.suffix}")
        if record.archive_path and Path(record.archive_path).is_file() and not generated:
            working_dir.store(directory, "model", record.archive_path, f"{prefix}.omex")
        root = _store_root(directory)
        for kind, attr in step_inputs.ATTRS.items():
            current = getattr(record, attr)
            if current is not None and Path(current).is_file() and not _on_step_file(record, kind):
                # a file the user saved counts as saved in the first working dir it is
                # stored in; one read back, or stored here before, keeps its time
                saved = kind in record.saved_inputs and root not in record.saved_inputs[kind]
                setattr(record, attr, working_dir.store(directory, kind, current, saved=saved))
                if saved:
                    record.saved_inputs[kind].add(root)
    except OSError as exc:
        raise _fs_error(exc, "copy the study's inputs into", Path(directory),
                        user_dir=True) from exc


def _require_working_dir(settings: dict, record: "_ModelRecord") -> str:
    """The run's working dir from its ``settings``, with the study's inputs bound to it.

    A run needs one: its inputs are copied there and its outputs written there, so the
    folder is the whole study. There is no temporary fallback.
    """
    directory = _working_dir_arg(settings.get("config_outputs_dir"))
    if not directory:
        raise HTTPException(status_code=422, detail=working_dir.REQUIRED_MESSAGE)
    _bind_working_dir(record, directory)
    return directory


def _record_prefix(record: "_ModelRecord", fallback: str = "model") -> str:
    """The study's ``file_prefix`` -- what CA names its outputs after.

    Every analysis run, the export bundle and the model's own directory ask here,
    so a study has exactly one name on disk. Falls back rather than raising: a
    record recovered after a dev-server reload may predate its sidecar, and a run
    under "model" is better than a 500.
    """
    return _display_stem(getattr(record, "file_prefix", None) or "", fallback)


def _display_stem(name: str, fallback: str) -> str:
    """A filename stem safe to put in a Content-Disposition header."""
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", str(name or "")).strip("._-")
    return stem or fallback


def _validate_param_keys(params: dict) -> None:
    bad = [k for k in params if "/" not in k]
    if bad:
        raise HTTPException(
            status_code=422,
            detail=f"param names must be 'component/param' qnames; got {bad}",
        )


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------
class SimulateRequest(BaseModel):
    model_id: str
    params: dict[str, float] = Field(default_factory=dict)
    sim_time: float = 10.0
    pre_time: float = 0.0
    outputs: list[str] | None = None
    # Where the user's custom operation funcs live, so a data_item's operation can
    # be applied to produce its series_output overlay (issue #111). Empty -> only
    # CA's built-in operations are available.
    config_outputs_dir: str = ""

    # "Give me every output you can" rather than a specific list: unresolvable
    # names are skipped instead of failing the run (#150). Used when saving a run
    # so it covers plots that do not exist yet.
    best_effort_outputs: bool = False
    # The page (presence client id) asking, so its live run stops when it leaves or
    # reloads (#735).
    page: str | None = Field(default=None, max_length=64)

class ProtocolRunRequest(BaseModel):
    model_id: str
    protocol_info: dict | None = None
    params: dict[str, float] = Field(default_factory=dict)
    outputs: list[str] | None = None
    config_outputs_dir: str = ""
    page: str | None = Field(default=None, max_length=64)  # see SimulateRequest


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.get("/api/health")
def health() -> dict:
    """Liveness, and *which* app is alive.

    ``app`` and ``version`` exist for PhLynx: it finds a running CUFLynx by
    probing a small range of ports (:data:`RECEIVE_PORTS`), and without a marker
    it could not tell us from anything else that answers ``/api/health`` on 8787 --
    and would post a study at it.
    """
    return {"status": "ok", "app": APP_NAME, "version": __version__}


# The client id travels in the query rather than a body: `navigator.sendBeacon`,
# which is what a closing page can still send, posts a body-less request most
# simply, and a JSON body is not CORS-safelisted for it.
@app.post("/api/presence/beat")
def presence_beat(client: str = Query(..., min_length=1, max_length=64)) -> dict:
    """A tab is still open. See :mod:`presence` for why the shell cares."""
    presence.beat(client)
    return {"ok": True}


@app.post("/api/presence/leave")
def presence_leave(client: str = Query(..., min_length=1, max_length=64)) -> dict:
    """A tab is going away (``pagehide``) -- possibly only to reload. Its live run
    stops: nobody is left to see it, and a reload would otherwise wait for it (#735)."""
    presence.leave(client)
    engine.cancel_live(page=client)
    return {"ok": True}


# ---------------------------------------------------------------------------
# Runtime config — circulatory_autogen location
# ---------------------------------------------------------------------------
class ConfigRequest(BaseModel):
    # The circulatory_autogen directory (repo root or its `src`).
    #   omitted (None) -> leave unchanged   |   "" -> reset to the default
    # Omission must NOT reset it: the Settings popup saves solver choices with a
    # payload that carries no ca_dir, and treating that as "reset" silently
    # dropped the user's CA directory on every solver change. From source that
    # was invisible (the default is the sibling clone), but the packaged app has
    # no sibling — CA was lost and every non-Myokit backend died with
    # "No module named 'generators'".
    ca_dir: str | None = None
    # Backend solver selection. generated_model_format is CA's `model_type`
    # (cellml / python / casadi_python); solver must be compatible with it;
    # solver_info holds the per-solver tuning. Blank/empty => leave unchanged.
    generated_model_format: str = ""
    solver: str = ""
    solver_info: dict = Field(default_factory=dict)
    # Interpreter for calibration / sensitivity / UQ runs.
    #   omitted (None) -> leave unchanged   |   "" -> reset to the default
    # The default is the bundled interpreter (packaged) or the serving one (source),
    # so "" lets the user switch back to "Bundled" after picking an external venv.
    python_path: str | None = None
    # Where the "Edit" button sends a study.
    #   omitted (None) -> leave unchanged   |   "" -> back to production PhLynx
    phlynx_url: str | None = None
    # Global random seed for analysis runs (calibration / sensitivity / UQ). When
    # set, it makes CA's random processes (GA, multi-start sampling, Sobol/SALib
    # sampling, MCMC) reproducible. Default is no seed (non-deterministic).
    #   omitted (None) -> leave unchanged   |   "" -> clear (no seed)   |   int -> use it
    seed: int | str | None = None
    # Cores (MPI ranks) analysis runs and workflow runs use unless a panel overrides it.
    #   omitted (None) -> leave unchanged   |   int >= 1 -> use it
    num_cores: int | None = None
    # Module libraries a calibration workflow's library modules are looked up in
    # (physiome-modules and the like).
    #   omitted (None) -> leave unchanged   |   [] -> none
    module_library_dirs: list[str] | None = None


# Global random seed for analysis runs, or None for non-deterministic (the default).
# Set via POST /api/config, persisted like ca_dir / python_path, and injected into
# every calibration / sensitivity / UQ run config so CA's random processes repeat.
_analysis_seed: int | None = None

#: Cores (MPI ranks) runs use unless a panel overrides it (the top bar's Cores).
_num_cores: int = 1

#: Where the "Edit" button sends a study. Blank means the production PhLynx that
#: `lib/examples.js` defaults to. A developer setting: the two halves of this
#: exchange live in separate repos, phlynx.com serves PhLynx's `main`, and a
#: PhLynx change under review is not there -- so checking the exchange against a
#: branch means pointing the button at a dev server. Persisted like any other
#: setting so the packaged app remembers it too.
_phlynx_url: str = ""

# Module libraries a calibration workflow finds its library modules in (Settings).
_module_library_dirs: list[str] = []


def _run_cores(settings: dict) -> int:
    """The cores (mpiexec -n N) a run uses: its panel's override, else the global Cores."""
    return int(settings.get("num_cores") or _num_cores)


def _parse_seed(value) -> int | None:
    """Coerce a seed from the config request. "" (or blank) clears it; an int (or an
    integer-valued string) sets it. Raises ValueError on anything else."""
    s = str(value).strip()
    if s == "":
        return None
    return int(s)


def _ca_src_from_dir(d: str) -> str:
    """Normalize a chosen CA directory to its importable `src` path: accept the
    repo root (append `src`) or a `src` dir directly."""
    p = Path(d).expanduser()
    return str(p / "src") if (p / "src").is_dir() else str(p)


def _set_analysis_python(path: str) -> None:
    """Point every analysis job manager -- and live simulation -- at ``path``.

    All three analysis managers spawn a runner script the same way, so they share
    one interpreter choice; keeping them in lockstep here avoids a per-manager
    setting the UI would have to expose three times.

    Live simulation is set from the same value (#167). It used to be the
    exception -- it ran in-process, in whatever interpreter started the app --
    which made "switch Python" true of analysis and false of the sliders. The
    engine restarts its worker when this changes, so the choice takes effect
    without a restart.

    Both caches are invalidated afterwards, because both answers depend on which
    interpreter this is: the interpreter list now always includes (and probes)
    the configured one, and the model formats include aadc_python only when AADC
    is importable *there*. Leaving either cached meant switching interpreters
    changed nothing visible until a restart.
    """
    calibration.python = path
    sensitivity.python = path
    param_reduction_jobs.python = path
    emulator.python = path
    rom.python = path
    uq.python = path
    engine.worker_python = path
    reset_python_cache()
    reset_solver_options()


def _restore_persisted_settings() -> None:
    """Re-apply the last-saved ca_dir / solver / interpreter at startup.

    Without this the packaged app forgets where circulatory_autogen and the
    analysis interpreter are every time it's launched — it has no sibling
    checkout to fall back on and no usable default interpreter.

    Best-effort: a stale path (CA moved, venv deleted) must not stop the app from
    starting, so invalid values are dropped and the user re-picks in Settings.
    """
    saved = settings_store.load()

    ca_dir = (saved.get("ca_dir") or "").strip()
    if ca_dir and os.path.isdir(ca_dir):
        os.environ["CIRCULATORY_AUTOGEN_SRC"] = _ca_src_from_dir(ca_dir)

    fmt = (saved.get("generated_model_format") or "").strip()
    if fmt:
        engine.model_type = fmt
    solver = (saved.get("solver") or "").strip()
    if solver:
        engine.solver = solver
    solver_info = saved.get("solver_info")
    if isinstance(solver_info, dict):
        si = dict(solver_info)
        if "dt" in si:
            try:
                engine.dt = float(si.pop("dt"))
            except (TypeError, ValueError):
                si.pop("dt", None)
        # Drop, don't reject: a config saved before a key became unsupported (or
        # before the solver was switched) must not stop the app from starting.
        # Rejection is for a *new* choice, in POST /api/config.
        engine.solver_info = filter_solver_info(engine.solver, si)
    if fmt or solver or solver_info:
        os.environ["CUFLYNX_MODEL_TYPE"] = engine.model_type
        os.environ["CUFLYNX_SOLVER"] = engine.solver
        os.environ["CUFLYNX_SOLVER_INFO"] = json.dumps(engine.solver_info)

    python_path = (saved.get("python_path") or "").strip()
    if python_path and os.path.isfile(python_path) and os.access(python_path, os.X_OK):
        _set_analysis_python(python_path)

    seed = saved.get("seed")
    if isinstance(seed, int) and not isinstance(seed, bool):
        global _analysis_seed
        _analysis_seed = seed

    num_cores = saved.get("num_cores")
    if isinstance(num_cores, int) and not isinstance(num_cores, bool) and num_cores >= 1:
        global _num_cores
        _num_cores = num_cores

    phlynx_url = (saved.get("phlynx_url") or "").strip().rstrip("/")
    if phlynx_url.startswith(("http://", "https://")):
        global _phlynx_url
        _phlynx_url = phlynx_url

    libraries = saved.get("module_library_dirs")
    if isinstance(libraries, list):
        global _module_library_dirs
        _module_library_dirs = [d for d in libraries if isinstance(d, str) and os.path.isdir(d)]


_restore_persisted_settings()


def _config_payload(output_dir: str = "") -> dict:
    """The config the UI reads. ``output_dir`` is the user's working dir,
    needed only because a user's own modifier funcs live under it."""
    src = _circulatory_autogen_src()
    p = Path(src)
    ca_dir = str(p.parent) if p.name == "src" else src
    opts = get_solver_options()
    return {
        "ca_dir": ca_dir,
        "ca_src": src,
        # `bool(src)` guard is load-bearing: when frozen and unconfigured, src is ""
        # and Path("").is_dir() is True (empty path -> cwd), which would wrongly
        # report CA as present and skip the first-run "pick a CA dir" prompt.
        #
        # The packaged app bundles libcuflynx (#18), so an unset directory no longer
        # means CA is absent: an importable package is CA, and prompting for a
        # directory the user does not need is the wrong first run. A configured
        # directory still wins -- that is how a developer points the app at a
        # checkout -- and this only decides whether CA is *present*, never which
        # one is used; ca_imports owns that.
        "ca_exists": (bool(src) and p.is_dir()) or ca_imports.installed_package_available(),
        # Remembered interpreter for analysis runs (blank = none chosen yet).
        "python_path": calibration.python or "",
        # The interpreter "server default" actually resolves to (blank when
        # frozen: analysis then runs in the bundle, there is no external one).
        # Without this the client cannot tell that its "" choice came back as a
        # concrete path, so the picker jumped off "Server default" on reload —
        # and could say nothing about the default's MPI support, though it is as
        # probeable as any other interpreter.
        "python_default": default_python() or "",
        # Global random seed for analysis runs (null = none / non-deterministic).
        "seed": _analysis_seed,
        # Cores runs use unless a panel overrides it.
        "num_cores": _num_cores,
        # Where "Edit" sends a study; blank = the production PhLynx.
        "phlynx_url": _phlynx_url,
        # Where calibration workflows find their library modules.
        "module_library_dirs": list(_module_library_dirs),
        # The library libcuflynx looks in after those (bundled_library.status).
        "pinned_module_library": bundled_library.status(),
        # Current backend solver selection (engine is the source of truth). dt is
        # carried in solver_info for the UI but stored separately on the engine.
        "generated_model_format": engine.model_type,
        "solver": engine.solver,
        "solver_info": {**engine.solver_info, "dt": engine.dt},
        # Capabilities for the settings UI + AD gating.
        **opts,
        "ad_available": ad_available(engine.model_type, opts),
        # Gradient sources (FD / AD / FSA) available for the current model, for the
        # calibration gradient-source menu — introspected from CA's do_ad/FSA rules.
        # The `requires_all_differentiable` gate (CasADi AD) is a *per-model* property
        # (every op the loaded obs_data uses must be @differentiable), and this route
        # is model-agnostic, so it can't apply that gate here — it passes the sources
        # through with their flags and the client gates them against its in-use
        # differentiability (App.vue `adAvailable`). Passing True keeps those sources
        # in the list rather than dropping them on the coarse whole-registry flag.
        # ...and the per-integrator suitability gate IS applied here (the selected
        # integrator is known): AD/FSA drop out for an unsuitable integrator (#298).
        # Local sensitivity implements its own gradients, and its AD path is
        # CasADi-specific -- so the calibration list above is not the right menu
        # for it. Offering AD for a backend whose AD this path cannot do meant
        # the run started and then refused (#122).
        "local_gradient_sources": local_gradient_sources(
            gradient_sources(
                engine.model_type, engine.solver, True, engine.solver_info.get("method"),
            ),
            engine.model_type,
        ),
        "gradient_sources": gradient_sources(
            engine.model_type, engine.solver, True, engine.solver_info.get("method"),
        ),
        # Myokit JIT-compiles models, so a missing C compiler breaks every
        # simulation. Surfaced here so the UI can warn up front rather than
        # letting the first run fail with an opaque 500 (matters most in the
        # packaged desktop build, which can't ship a compiler).
        "cpp_compiler": compiler_status(),
        # AADC (Matlogica) is optional, proprietary and licensed; the aadc_python
        # format is only offered when it is importable, so the UI needs to be
        # able to say why it is missing and how to get it (#122).
        "aadc": aadc_status(calibration.python),
        "packaged": is_frozen(),
        # Whether a matching MPI launcher is available for the current interpreter,
        # so the UI can warn *before* a num_cores>1 run silently drops to a single
        # core (build_command falls back when no mpiexec is found -- common on
        # Windows without MS-MPI). Tracks the selected interpreter: resolved the
        # same way the run does (see calibration.resolve_mpiexec).
        "mpiexec_available": resolve_mpiexec(calibration.python) is not None,
        # Whether libcuflynx validates a calibration against the held-out data in
        # prediction_items (its param_id.validation, CA #535). CUFLynx scores
        # nothing itself, so without it the Analysis tab has only a note to show.
        "held_out_validation_supported": ca_accepts_held_out(),
        # Whether libcuflynx checks input files against their schemas here
        # (schema_checks.status); the release smoke test fails without it.
        "schema_checks": schema_checks.status(),
        # The params_for_id `prior` vocabulary, from CA's schema, so the params
        # editor can offer a picker instead of dropping the column (which
        # silently reverted every non-uniform prior to uniform).
        "param_prior_types": get_param_prior_types(),
        # The modifier vocabulary (CA's PARAM_MODIFIERS / param_modifiers),
        # so the editor's "create modifier parameter" menu tracks what CA can
        # actually run rather than hardcoding it.
        "param_modifier_operations": get_param_modifier_operations(
            output_dir=_working_dir_arg(output_dir)
        ),
    }


@app.get("/api/config")
def get_config(output_dir: str = "") -> dict:
    """``output_dir`` is optional and only widens ``param_modifier_operations``
    to include the modifier funcs the user wrote under it."""
    return _config_payload(output_dir)


def _check_config_request(req: ConfigRequest) -> None:
    """Raise the 422 ``set_config`` would, for everything it can check without CA.

    The solver checks depend on the CA and interpreter the request may be choosing,
    so they stay where they are; these do not, and are checked before anything is set.
    """
    if req.ca_dir is not None:
        d = req.ca_dir.strip()
        if d and not os.path.isdir(d):
            raise HTTPException(status_code=422, detail=f"not a directory: {d}")
    if req.python_path is not None:
        python_path = req.python_path.strip()
        if python_path and not (os.path.isfile(python_path) and os.access(python_path, os.X_OK)):
            raise HTTPException(
                status_code=422,
                detail=f"python interpreter not found or not executable: {python_path}",
            )
    if req.seed is not None:
        try:
            _parse_seed(req.seed)
        except ValueError:
            raise HTTPException(
                status_code=422, detail=f"seed must be an integer, got {req.seed!r}"
            ) from None
    if req.num_cores is not None and req.num_cores < 1:
        raise HTTPException(status_code=422, detail=f"num_cores must be 1 or more, got {req.num_cores}")
    # Where "Edit" sends a study: only http(s). The value becomes the `href` of an
    # anchor the app renders in its own page (#340), and `href="javascript:..."`
    # executes on click, so accepting one would turn a settings field into script
    # execution. Keep this check.
    if req.phlynx_url is not None:
        candidate = req.phlynx_url.strip().rstrip("/")
        if candidate and not candidate.startswith(("http://", "https://")):
            raise HTTPException(
                status_code=422,
                detail=f"phlynx_url must start with http:// or https://, got {req.phlynx_url!r}",
            )
    if req.module_library_dirs is not None:
        missing = [d.strip() for d in req.module_library_dirs
                   if d and d.strip() and not os.path.isdir(d.strip())]
        if missing:
            raise HTTPException(status_code=422,
                                detail=f"module library is not a directory: {missing[0]}")


@app.post("/api/config")
def set_config(req: ConfigRequest) -> dict:
    """Point the backend at a circulatory_autogen directory at runtime.

    Subprocess runs (calibration / sensitivity / UQ) inherit this on their next
    launch. The in-process engine picks it up too, but because Python caches the
    CA modules after the first simulation, switching mid-session fully re-points
    the live-plot engine only after a restart.
    """
    # Refuse a bad request before anything changes (#583): a refused request that
    # had already swapped the CA dir left the server running a mix of two CAs.
    _check_config_request(req)

    # None => not mentioned in this request, so leave the CA dir alone (see
    # ConfigRequest). Only an explicit "" resets it to the default.
    ca_changed = False
    if req.ca_dir is not None:
        d = req.ca_dir.strip()
        new_src = _ca_src_from_dir(d) if d else ""
        # The same directory again changes nothing: forgetting CA under requests
        # that are importing it is what mixes two checkouts, so only a real switch does.
        ca_changed = new_src != os.environ.get("CIRCULATORY_AUTOGEN_SRC", "")
        if new_src:
            os.environ["CIRCULATORY_AUTOGEN_SRC"] = new_src
        else:
            os.environ.pop("CIRCULATORY_AUTOGEN_SRC", None)
        if ca_changed:
            # The new directory may use the other module layout (flat vs libcuflynx.,
            # CA #437), and reset_solver_options() below re-introspects CA before
            # engine.reset() gets to it. Its path goes in before the old modules go.
            ca_imports.reset_cache(repoint=True)


    # Interpreter for analysis runs. Shared by all three job managers.
    #   None  -> not in this request, leave unchanged
    #   ""    -> reset to the default (bundled when packaged, serving when source)
    #   path  -> use that external interpreter (checked by _check_config_request)
    if req.python_path is not None:
        _set_analysis_python(req.python_path.strip() or default_python())

    # Solver selection is validated *after* the interpreter, because which model
    # formats exist depends on it: aadc_python is only offered when AADC can be
    # imported. Validating first meant a single request that set both the
    # interpreter and the format was checked against the previous interpreter and
    # rejected the format it had just enabled.
    # Backend solver selection. Validate against CA's schema (re-read against the
    # possibly-new CA dir), then store on the engine (the live-sim source of truth)
    # and export to env so subprocess runs inherit it.
    reset_solver_options()  # capabilities come from the (possibly new) CA
    solvers_by_format = get_solver_options()["solvers_by_format"]

    fmt = (req.generated_model_format or "").strip()
    if fmt:
        if fmt not in solvers_by_format:
            raise HTTPException(status_code=422, detail=f"unknown generated_model_format: {fmt}")
        engine.model_type = fmt
    solver = (req.solver or "").strip()
    if solver:
        valid = solvers_by_format.get(engine.model_type, [])
        if solver not in valid:
            raise HTTPException(
                status_code=422,
                detail=f"solver {solver!r} is not valid for {engine.model_type!r} (choose from {valid})",
            )
        engine.solver = solver
    if req.solver_info:
        si = dict(req.solver_info)
        # dt is edited in the same form but is engine-level (passed separately to
        # the solver), not a solver_info key; pull it out.
        if "dt" in si:
            try:
                engine.dt = float(si.pop("dt"))
            except (TypeError, ValueError):
                si.pop("dt", None)
        # Reject a setting this backend cannot honour rather than storing it to be
        # silently ignored at run time. Checked against the same schema that drives
        # the Settings form, so the form and the validation cannot disagree.
        try:
            check_solver_info(engine.solver, si)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        engine.solver_info = si

    # Global random seed for analysis runs.
    #   None  -> not in this request, leave unchanged
    #   ""    -> clear (no seed, non-deterministic)
    #   int   -> use that seed
    if req.seed is not None:
        global _analysis_seed
        _analysis_seed = _parse_seed(req.seed)

    if req.num_cores is not None:
        global _num_cores
        _num_cores = req.num_cores

    # Where "Edit" sends a study (http(s) only, checked by _check_config_request).
    if req.phlynx_url is not None:
        global _phlynx_url
        _phlynx_url = req.phlynx_url.strip().rstrip("/")

    if req.module_library_dirs is not None:
        global _module_library_dirs
        _module_library_dirs = [d.strip() for d in req.module_library_dirs if d and d.strip()]

    os.environ["CUFLYNX_MODEL_TYPE"] = engine.model_type
    os.environ["CUFLYNX_SOLVER"] = engine.solver
    os.environ["CUFLYNX_SOLVER_INFO"] = json.dumps(engine.solver_info)

    # drop cached compiled helpers so the next sim uses the new settings; CA itself
    # was forgotten above, and only when it changed
    engine.reset(forget_ca=False)
    reset_codegen()  # regenerate python/casadi models against the new CA / format
    reset_obs_options()  # obs_data operation/cost options come from the new CA too

    payload = _config_payload()
    settings_store.save({k: payload[k] for k in settings_store.PERSISTED_KEYS if k in payload})
    return payload


# ---------------------------------------------------------------------------
# Pipeline export — reproducible script + dated user_inputs.yaml
# ---------------------------------------------------------------------------
class ExportPipelineRequest(BaseModel):
    model_id: str
    # Loaded CellML filename stem (preferred over the internal <model name>).
    file_prefix: str = ""
    sim_time: float = 2.0
    pre_time: float = 0.0
    calibration: dict = Field(default_factory=dict)
    sensitivity: dict = Field(default_factory=dict)
    uq: dict = Field(default_factory=dict)
    enabled: dict = Field(default_factory=dict)
    # The Emulator tab: the "use" tick box, the bundle chosen when the study holds
    # several, and the panel's training settings.
    use_emulator: bool = False
    emulator_dir: str = ""
    emulator: dict = Field(default_factory=dict)
    # The study's working dir; the export goes beside it. Blank => the temp uploads dir.
    config_outputs_dir: str = ""


class ExportPlottingRequest(BaseModel):
    # Where to write plot_outputs.py; blank => the temp uploads dir.
    config_outputs_dir: str = ""
    # The model whose obs_data names the panels. Optional: without it the script
    # still works, discovering its panels from the run directory at draw time --
    # it is just less pleasant to edit, which is the point of naming them.
    model_id: str | None = None


def _export_base_dir(configured: str) -> Path:
    configured = (configured or "").strip()
    if configured:
        if not os.path.isabs(configured):
            raise HTTPException(status_code=422, detail="working_dir must be an absolute path")
        return Path(configured)
    return UPLOAD_DIR


# What each common errno means for someone staring at a failed export. Keyed on
# errno rather than the message text, which is OS- and locale-dependent.
_FS_HINTS = {
    errno.EACCES: "The working dir is not writable — pick another, or change its permissions.",
    errno.EPERM: "The working dir is not writable — pick another, or change its permissions.",
    errno.EROFS: "That filesystem is read-only — pick a working dir you can write to.",
    errno.ENOSPC: "The disk is full.",
    errno.ENAMETOOLONG: (
        "The path is too long — pick a shorter working dir (the export folder name "
        "adds a dated suffix)."
    ),
    errno.ENOENT: "A parent directory does not exist.",
    errno.ENOTDIR: "A component of that path is a file, not a directory.",
    errno.EDQUOT: "The disk quota for that location is exhausted.",
}


def _fs_error_detail(exc: OSError, action: str, fallback: Path) -> str:
    """A failed filesystem operation, said in terms the user can act on.

    Names the path that actually failed (``OSError.filename``, which open/mkdir/
    copyfile all set) rather than the path we asked for, since with
    ``parents=True`` they differ — the failure is usually a parent. Issue #135:
    unhandled, these produced a body-less 500 whose only symptom was
    "AxiosError: Request failed with status code 500".
    """
    path = exc.filename or getattr(exc, "filename2", None) or str(fallback)
    reason = exc.strerror or str(exc) or type(exc).__name__
    hint = _FS_HINTS.get(exc.errno)
    detail = f"could not {action} {path}: {reason}"
    return f"{detail}. {hint}" if hint else f"{detail}."


def _fs_error(exc: OSError, action: str, fallback: Path, *, user_dir: bool) -> HTTPException:
    """Map an OSError to an HTTP error carrying the path and the OS message.

    422 when the client chose the location (its own ``config_outputs_dir`` is
    what needs changing), 500 when we picked it — the server's temp dir failing
    is not the client's to fix.
    """
    return HTTPException(
        status_code=422 if user_dir else 500,
        detail=_fs_error_detail(exc, action, fallback),
    )


def _export_dir(configured: str, suffix: str) -> Path:
    """Where a pipeline bundle is written: beside the working dir, as
    ``<W>_export_<yymmdd>``, or in the temp uploads dir when there is none.

    Not inside the working dir: the bundle is a working dir of its own (its
    ``run_pipeline.py`` writes a study manifest, ``inputs/`` and run dirs into it),
    and one nested in ``<W>`` would be read as part of ``<W>``'s study.
    """
    base = _export_base_dir(configured)
    if base == UPLOAD_DIR:
        return base / f"export_{suffix}"
    return base.parent / f"{base.name}_export_{suffix}"


def _export_emulator(req: ExportPipelineRequest) -> dict:
    """``build_user_inputs``' emulator arguments from the Emulator tab's state.

    The trained bundle the study would run on, when "use the emulator" is on and
    one is trained (the same resolution an analysis run makes); without one, the
    exported pipeline trains it first. The panel's training settings go with it.
    """
    emu_dir = None
    if req.use_emulator:
        resolved = _emulator_dir_for(req.model_id, {
            "config_outputs_dir": req.config_outputs_dir,
            "emulator_dir": req.emulator_dir,
        })
        if ca_run_history.emulator_metadata(resolved) is not None:
            emu_dir = resolved
    from emulator_runner import _emulator_settings  # noqa: PLC0415 - the runner's own rule

    settings = _emulator_settings(dict(req.emulator or {}), "")
    settings.pop("emulator_dir", None)
    return {"use_emulator": req.use_emulator, "emulator_dir": emu_dir,
            "emulator_settings": settings}


@app.post("/api/export/pipeline")
def export_pipeline_route(req: ExportPipelineRequest) -> dict:
    """Write a self-contained, reproducible pipeline bundle with circulatory_autogen's
    ``write_pipeline_bundle``: the dated user_inputs yaml, run_pipeline.py, the
    plotting scripts and copies of the model, obs_data, params_for_id, user funcs
    and a trained emulator the study uses, all referenced by relative paths."""
    record = _get_model(req.model_id)
    suffix = export_pipeline.dated_suffix()
    user_dir = bool((req.config_outputs_dir or "").strip())
    export_dir = _export_dir(req.config_outputs_dir, suffix)

    # The loaded file's prefix (e.g. "3compartment"), not the internal <model name>.
    file_prefix = req.file_prefix.strip() or _record_prefix(record)
    model_source = Path(record.path)
    external_model = model_source.suffix.lower() == ".py"
    # include_modules only for an external_python study: the stored user_model.py is
    # whatever .py was uploaded last under this working dir, and a CellML study's
    # bundle must not carry an external_model_path.
    funcs = user_func_paths(req.config_outputs_dir or None, include_modules=external_model)

    try:
        with tempfile.TemporaryDirectory() as staging:
            # CA copies the model under its own file name: name it after the study.
            model_path = model_source
            wanted = file_prefix + (model_source.suffix or ".cellml")
            if model_source.name != wanted:
                model_path = Path(staging) / wanted
                shutil.copyfile(model_source, model_path)
                if not external_model:
                    model_derivations.copy(model_source, model_path)
            inp = export_pipeline.build_user_inputs(
                file_prefix=file_prefix,
                model_type=engine.model_type,
                solver=engine.solver,
                solver_info=dict(engine.solver_info),
                dt=engine.dt,
                pre_time=req.pre_time,
                sim_time=req.sim_time,
                model_path=str(model_path),
                obs_path=str(record.obs_path) if record.obs_path else None,
                params_for_id_path=str(record.params_path) if record.params_path else None,
                user_func_paths={key: str(path) for key, path in funcs.items()},
                calibration=req.calibration,
                sensitivity=req.sensitivity,
                uq=req.uq,
                enabled=req.enabled,
                # The yaml is for the libcuflynx the user has: an older one rejects
                # the include_prediction_items key.
                prediction_features=ca_supports_prediction_features(),
                **_export_emulator(req),
            )
            files = export_pipeline.write_bundle(inp, str(export_dir))
            if not external_model:
                # CA's bundle copies the model file alone.
                bundled = next(name for name in files if name.endswith(model_path.name))
                files += [path.relative_to(export_dir).as_posix() for path in
                          model_derivations.copy(model_path, export_dir / bundled)]
    except export_pipeline.ExportPipelineError as exc:
        # A malformed setting is the client's to fix: report it rather than a bare
        # 500 with no detail (issue #133).
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ca_imports.CaImportError as exc:
        raise HTTPException(
            status_code=503,
            detail=f"exporting a pipeline needs circulatory_autogen's bundle writer: {exc}",
        ) from exc
    except OSError as exc:
        # An unwritable location, a full disk or a too-long path says which path
        # failed and why (issue #135).
        raise _fs_error(exc, "write the export to", export_dir, user_dir=user_dir) from exc
    return {"export_dir": str(export_dir), "files": files}


@app.post("/api/export/plotting")
def export_plotting_route(req: ExportPlottingRequest) -> dict:
    """Write just the plotting script (regenerates output/progress/analysis plots
    from a pipeline's output data)."""
    base = _export_base_dir(req.config_outputs_dir)
    path = base / export_pipeline.PLOTTING_SCRIPT_NAME
    utilities = base / export_pipeline.PLOT_UTILITIES_NAME
    obs_doc = None
    record = _models.get(req.model_id) if req.model_id else None
    if record is not None and record.obs_data is not None:
        obs_doc = {"data_items": record.obs_data.data_items}
    try:
        base.mkdir(parents=True, exist_ok=True)
        # Both, always: plot_outputs imports plot_utilities, so one without the
        # other is a script that cannot start.
        utilities.write_text(export_pipeline.render_plot_utilities(), encoding="utf-8")
        path.write_text(export_pipeline.render_plotting_script(obs_doc), encoding="utf-8")
    except OSError as exc:
        raise _fs_error(
            exc, "write the plotting script to", path,
            user_dir=bool((req.config_outputs_dir or "").strip()),
        ) from exc
    return {"path": str(path)}


@app.get("/api/fs/list")
def fs_list(
    path: str | None = Query(default=None), dirs_only: bool = False
) -> dict:
    """List a server-side directory for the in-app file/folder browser.

    This is a localhost tool, so the backend filesystem is the user's own. Used
    to pick an absolute Python interpreter path and the calibration working dir.
    Defaults to the user's home directory when no path is given.
    """
    base = Path(path).expanduser() if path else Path.home()
    try:
        base = base.resolve()
    except OSError as exc:
        raise HTTPException(status_code=400, detail=f"invalid path: {path}") from exc
    if not base.is_dir():
        raise HTTPException(status_code=404, detail=f"not a directory: {base}")
    try:
        children = list(base.iterdir())
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    entries = []
    for child in children:
        try:
            is_dir = child.is_dir()
        except OSError:
            continue  # broken symlink / unreadable — skip
        if dirs_only and not is_dir:
            continue
        entries.append({"name": child.name, "path": str(child), "is_dir": is_dir})
    entries.sort(key=lambda e: (not e["is_dir"], e["name"].lower()))

    parent = str(base.parent)
    return {
        "path": str(base),
        "parent": None if parent == str(base) else parent,
        "entries": entries,
    }


#: What ``GET /api/fs/model`` serves: the CellML box's own formats and a study manifest.
_MODEL_PICK_SUFFIXES = (
    ".cellml", ".xml", ".mmt", ".model", ".py", ".omex", ".zip", "cuflynx_study.json",
)


@app.get("/api/fs/model")
def fs_model(path: str = Query(...)) -> Response:
    """The bytes of a model file picked in the in-app browser, or a folder as a zip.

    The client loads them as it loads a dropped file, so a picked model and a dropped
    one cannot differ. A folder's hidden files are left out, and one over the archive
    limit is refused before anything is read. Localhost tool, as ``fs_list`` is.
    """
    target = Path(path).expanduser()
    if not target.is_absolute():
        raise HTTPException(status_code=422, detail="path must be absolute")
    if not target.exists():
        raise HTTPException(status_code=404, detail=f"no such file or folder: {target}")
    try:
        if not target.is_dir():
            if not target.name.lower().endswith(_MODEL_PICK_SUFFIXES):
                raise HTTPException(
                    status_code=422,
                    detail=f'Expected a .cellml, .mmt, .model, .py, .omex or .zip file, got "{target.name}"',
                )
            return Response(target.read_bytes(), media_type="application/octet-stream")
        found: list[Path] = []
        size = 0
        for root, dirs, names in os.walk(target):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for name in names:
                file = Path(root) / name
                if name.startswith(".") or not file.is_file():
                    continue
                size += file.stat().st_size
                if size > omex_import.MAX_UNCOMPRESSED_BYTES:
                    limit = omex_import.MAX_UNCOMPRESSED_BYTES // (1024 * 1024)
                    raise HTTPException(
                        status_code=422,
                        detail=f"{target} holds more than {limit} MB. Pick the model file, "
                               "or a folder with only the model's files.",
                    )
                found.append(file)
        if not found:
            raise HTTPException(status_code=422, detail=f"{target} has no files in it")
        files = {f.relative_to(target).as_posix(): f.read_bytes() for f in found}
    except OSError as exc:
        raise _fs_error(exc, "read", target, user_dir=True) from exc
    return Response(omex_import.bundle_zip(files), media_type="application/zip")


class MkdirRequest(BaseModel):
    parent: str
    name: str


@app.post("/api/fs/mkdir")
def fs_mkdir(req: MkdirRequest) -> dict:
    """Create a new folder under ``parent`` for the file/folder browser (e.g. to
    make a fresh working dir). Localhost tool — see ``fs_list``."""
    name = (req.name or "").strip()
    if not name or name in (".", "..") or "/" in name or "\\" in name:
        raise HTTPException(status_code=422, detail="invalid folder name")
    base = Path(req.parent).expanduser() if req.parent else Path.home()
    try:
        base = base.resolve()
    except OSError as exc:
        raise HTTPException(status_code=400, detail=f"invalid path: {req.parent}") from exc
    if not base.is_dir():
        raise HTTPException(status_code=404, detail=f"not a directory: {base}")
    target = base / name
    try:
        target.mkdir(parents=False, exist_ok=False)
    except FileExistsError as exc:
        raise HTTPException(status_code=409, detail="folder already exists") from exc
    except OSError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"path": str(target)}


@app.get("/api/examples/{name}")
def get_example_model(name: str) -> FileResponse:
    """Serve a bundled example study by its logical name.

    The Start dialog loads the returned archive through the normal .omex upload
    flow, so no separate ingest path is needed -- and the example arrives with
    its obs_data and params_for_id, which a loose CellML could not carry.
    """
    filename = EXAMPLE_MODELS.get(name)
    if filename is None:
        raise HTTPException(status_code=404, detail=f"unknown example model: {name}")
    path = resources_dir() / filename
    if not path.is_file():
        raise HTTPException(status_code=404, detail=f"example model file missing: {filename}")
    return FileResponse(
        path,
        media_type=example_media_type(filename),
        filename=filename,
        # An example is a file that ships with the app, so it changes when the app
        # does -- and the browser is the one that fetches it and posts the bytes
        # back to the upload route. Without this the response carried only an
        # etag, which lets a browser reuse a cached copy without asking: an
        # updated example then imports as the old one, from a server that is
        # serving the new one. `no-cache` still allows a 304 on the etag.
        headers={"Cache-Control": "no-cache"},
    )


def _obs_data_document(record, protocol_info=None) -> dict | None:
    """The loaded obs_data as CA's parser wants it: one dict with protocol_info.

    obs_cost hands this to CA so the cost is computed by the same code the
    calibration runs, rather than reproduced from the data_items here.
    """
    obs = getattr(record, "obs_data", None)
    if obs is None:
        return None
    return {
        "protocol_info": protocol_info if protocol_info is not None else obs.protocol_info,
        "data_items": obs.data_items,
        "prediction_items": obs.prediction_items,
    }


def _with_obs_operands(outputs: list[str], record) -> list[str]:
    """``outputs`` plus every operand the loaded obs_data scores on."""
    obs = getattr(record, "obs_data", None)
    if obs is None:
        return outputs
    wanted = list(outputs)
    seen = set(wanted)
    for item in obs.data_items:
        if not isinstance(item, dict):
            continue
        for operand in item.get("operands") or []:
            if operand not in seen:
                seen.add(operand)
                wanted.append(operand)
    return wanted


def _protocol_from_mmt(data: bytes, filename: str, out_dir: str) -> dict:
    """The .mmt's ``[[protocol]]`` as an obs_data document, ready to adopt.

    The model import takes the ``[[model]]`` section alone, on purpose: the
    protocol belongs in obs_data, and baking Myokit's stimulus into the exported
    CellML would give the model two sources of pacing that disagree. That left
    the user retyping a protocol they had already written, so it is converted
    here and offered to the client.

    Offered, not applied. A model is often dropped alongside an obs_data the user
    wrote themselves, and silently replacing that would be worse than not
    converting at all -- so the decision is the client's, and this only reports
    what is available. A protocol that cannot be converted returns its reason
    rather than nothing: "no protocol appeared" is a question, and the answer is
    usually a one-line fact about the file.
    """
    try:
        info, notes = mmt_protocol.protocol_info_from_mmt(data, filename=filename)
    except mmt_protocol.MmtProtocolError as exc:
        return _offer_protocol(None, [], filename, out_dir, reason=str(exc))
    return _offer_protocol(info, notes, filename, out_dir)


def _protocol_from_easyml(read: dict, filename: str, out_dir: str) -> dict:
    """The stimulus synthesised for an EasyML model, as an obs_data document.

    An EasyML file carries no stimulus at all -- openCARP's own driver supplies
    one from the command line -- so unlike a ``.mmt`` there is nothing here to
    convert, only a default to propose. That is the more important reason to
    offer it rather than apply it, and the reason the notes say what was chosen.
    """
    return _offer_protocol(
        read.get("protocol_info"),
        list(read.get("protocol_notes") or []),
        filename,
        out_dir,
        reason=read.get("protocol_reason"),
    )


def _offer_protocol(info, notes, filename: str, out_dir: str, reason: str | None = None) -> dict:
    """One protocol offer, however it was arrived at.

    Shared because the two callers differ only in where the schedule came from,
    and the part after that -- what the document looks like, where the copy goes,
    and the refusal to overwrite -- is the part worth having in one place.
    """
    stem = Path(filename).stem or "model"
    obs_name = f"{stem}_obs_data.json"
    if info is None:
        return {"filename": obs_name, "obs_data": None, "notes": [], "reason": reason}

    # data_items are the user's to write -- what the model should be measured
    # against is not in the model file. An empty list is a valid obs_data
    # document, and is enough to run the protocol.
    obs_data = {"protocol_info": info, "data_items": []}

    # Keep a file in the working dir, for the same reason: a conversion that existed
    # only in memory would be invisible and unreproducible. Stored as a version of its
    # own (``working_dir.store``), so an obs_data already there -- hand-written
    # data_items nothing here could reconstruct -- is never overwritten.
    saved = None
    if out_dir:
        try:
            saved = str(working_dir.store(
                out_dir, "obs_data",
                (json.dumps(obs_data, indent=4) + "\n").encode("utf-8"), obs_name))
        except OSError:
            # Keeping a copy is a convenience; failing to is no reason to
            # withhold a protocol that converted.
            saved = None

    return {"filename": obs_name, "obs_data": obs_data, "notes": notes, "path": saved, "reason": None}


@app.post("/api/models/upload")
async def upload_model(
    file: UploadFile | None = None,
    files: list[UploadFile] = File(default_factory=list),
    output_dir: str | None = Query(default=None),
) -> dict:
    """Upload a CellML model. Accepts either a single self-contained ``.cellml``
    (``file``, back-compatible) or a bundle of files (``files``): a non-flattened
    main model plus the files it imports, or a whole folder, each file named by its
    path in it (``units/ticks.cellml``). A bundle is loaded as an archive of those
    files (``import_omex_bytes``, and its answer): the model runs flattened and the
    files are kept as they came.
    """
    uploads = list(files) + ([file] if file is not None else [])
    if not uploads:
        raise HTTPException(status_code=422, detail="no file uploaded")

    raw_by_name: dict[str, bytes] = {}
    for up in uploads:
        raw_by_name[up.filename or f"model_{len(raw_by_name)}.cellml"] = await up.read()

    single = len(raw_by_name) == 1
    only_name, only_bytes = next(iter(raw_by_name.items()))

    # An external_python model: the user's own solver class, run by CA's
    # ExternalSimulationHelper. Decided by extension and only for a single file,
    # because a .py has no sniffable signature and a bundle means "a model and
    # the sisters it imports", which is a CellML idea.
    #
    # First, before the Myokit sniff: those heuristics read *content*, and a
    # Python module that mentions a Myokit-ish word is still a Python module.
    # Parsed by AST, never imported -- see py_model_meta.
    if single and looks_like_py_filename(only_name):
        try:
            meta = parse_py_model(only_bytes)
        except PyModelParseError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        model_id = uuid.uuid4().hex
        path = UPLOAD_DIR / f"{model_id}.py"
        path.write_bytes(only_bytes)
        _models[model_id] = _ModelRecord(
            model_id, path, meta, _remember_prefix(model_id, only_name))
        # The study's own copy, beside its user funcs (CA's external_model_path).
        # It travels with the export the way an operation func does -- and it is
        # what runs: resolve_model_path prefers it over the uploaded temp file,
        # so "Edit source" opens the model rather than a doomed sibling of it.
        # Best-effort: an unwritable output dir must not fail the upload, which
        # has already succeeded everywhere that matters.
        directory = _working_dir_arg(output_dir or "")
        if directory:
            # A new upload replaces the study's copy; a run only creates a missing one.
            with contextlib.suppress(OSError):
                save_model_module(only_bytes, directory)
            with contextlib.suppress(HTTPException):
                _bind_working_dir(_models[model_id], directory)
        return {
            "model_id": model_id,
            "name": meta.name,
            "variable_count": meta.variable_count,
            "params": meta.params,
            "odes": meta.odes,
            # The one field a CellML/mmt upload does not carry. Its presence is
            # what tells the client this model is run by the user's own code --
            # different solver menu, possible extra plots, no generated model.
            "model_format": "external_python",
            "converted_from": None,
            "converted_cellml_path": None,
            "protocol_obs_data": None,
        }

    # A Myokit model is converted to CellML on the way in (#27), so everything
    # downstream -- the metadata parser, params_for_id naming, the exported
    # pipeline, CA itself -- keeps seeing the CellML it already expects.
    converted_from = None
    converted_path = None
    protocol: dict | None = None
    # Anything the reader had to decide for itself. Empty for CellML; for an
    # EasyML model it is never empty, because that format leaves the membrane
    # equation out and something had to be put in its place.
    import_warnings: list[str] = []
    # The bytes the user dropped, kept once the model_id exists: the conversion
    # below replaces `only_bytes` with CellML, and the original would otherwise
    # be gone the moment this request returns.
    source_suffix: str | None = None
    source_bytes: bytes | None = None
    if single and (
        myokit_import.is_myokit_filename(only_name) or myokit_import.looks_like_myokit(only_bytes)
    ):
        out_base = _conversion_dir(output_dir)
        mmt_bytes = only_bytes
        try:
            only_bytes, converted_path = myokit_import.cellml_from_myokit(
                only_bytes,
                filename=only_name,
                out_dir=out_base,
            )
        except myokit_import.MyokitImportError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        converted_path = _keep_conversion(output_dir, only_name, out_base, converted_path)
        converted_from = only_name
        source_suffix, source_bytes = ".mmt", mmt_bytes
        raw_by_name = {Path(only_name).stem + ".cellml": only_bytes}
        # The [[protocol]] section the model import deliberately leaves behind.
        # Offered rather than applied: the client decides, because a model
        # dropped alongside an obs_data the user wrote must not be overridden.
        protocol = _protocol_from_mmt(mmt_bytes, only_name, _obs_input_dir(output_dir))
    elif single and easyml_import.wants_easyml(only_name, only_bytes):
        # openCARP's EasyML rides the same rail, for the same reason: by the time
        # the model reaches the engine it is CellML, so no solver, model type or
        # packaging anywhere downstream has to know this format exists.
        out_base = _conversion_dir(output_dir)
        easyml_bytes = only_bytes
        try:
            read = easyml_import.import_easyml(
                only_bytes,
                filename=only_name,
                out_dir=out_base,
            )
        except easyml_import.EasyMLImportError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        only_bytes = read["cellml"]
        converted_path = _keep_conversion(output_dir, only_name, out_base, read["cellml_path"])
        converted_from = only_name
        source_suffix, source_bytes = ".model", easyml_bytes
        raw_by_name = {Path(only_name).stem + ".cellml": only_bytes}
        # These are not diagnostics. A synthesised membrane equation and a gate
        # started at its steady state are places where the imported model differs
        # from the file, and the user is the only one who can judge them.
        import_warnings = list(read["warnings"])
        protocol = _protocol_from_easyml(read, only_name, _obs_input_dir(output_dir))

    if not single:
        # A main model + its modules, or a whole folder (each file named by its path
        # in it, so `units/` hrefs resolve): loaded as an archive of those files, so
        # the modules are kept and a send to PhLynx returns them (#524). The answer is
        # an archive import's, which also loads an obs_data or params_for_id among them.
        try:
            bundle = omex_import.bundle_zip(raw_by_name)
        except omex_import.OmexImportError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return import_omex_bytes(bundle, output_dir)

    if has_imports(only_bytes):
        # A file that imports others cannot load without them, and a browser picks
        # only the files it is given: name them, so the user picks them too (#214).
        name = Path(only_name).name
        missing = sorted(imported_hrefs(only_bytes, name))
        raise HTTPException(status_code=422, detail={
            "message": f"{name} imports {', '.join(missing)}, which were not picked with it. "
                       "Pick them together with it, or choose the folder that holds them.",
            "missing_imports": missing,
        })
    # A self-contained single file is saved as it is.
    raw = only_bytes

    try:
        meta = parse_cellml(raw)
    except CellMLParseError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    model_id = uuid.uuid4().hex
    path, prefix = _save_uploaded_model(model_id, raw, converted_from or only_name)
    if source_bytes is not None and source_suffix is not None:
        _save_model_source(model_id, source_suffix, source_bytes)
    # The file the user dropped names the study, whatever the CellML calls itself
    # inside. A .mmt converted at the door keeps its own stem for the same reason:
    # the study is the thing the user has a name for.
    _models[model_id] = _ModelRecord(
        model_id, path, meta, prefix)
    _bind_working_dir(_models[model_id], _working_dir_arg(output_dir or ""))

    return {
        "model_id": model_id,
        "name": meta.name,
        "variable_count": meta.variable_count,
        "params": meta.params,
        "odes": meta.odes,
        # Set when a Myokit model was converted on the way in (#27), so the UI can
        # say the model it is showing is not the file that was dropped.
        "converted_from": converted_from,
        "converted_cellml_path": converted_path,
        # The .mmt's [[protocol]] section -- or an EasyML model's synthesised
        # stimulus -- as obs_data, for the client to adopt if it has no obs_data
        # of its own. None for CellML, and when the protocol cannot be produced
        # -- in which case `reason` says why.
        "protocol_obs_data": protocol,
        # What the import had to decide. Shown, not logged: see the comment
        # where import_warnings is set.
        "warnings": import_warnings,
    }


@app.post("/api/omex/upload")
async def upload_omex(
    file: UploadFile = File(...),
    output_dir: str | None = Query(default=None),
) -> dict:
    """Load a whole COMBINE archive: model + obs_data + params_for_id (#149).

    Dropped on any of the import boxes, because an archive is not "an obs_data
    file" or "a params file" -- it is the study, and making the user unzip it and
    drop three files in the right order is the thing this removes.

    Each part is loaded through the same code path a dropped file would take, so
    an archive cannot behave differently from its own contents.
    """
    return import_omex_bytes(await file.read(), output_dir)


@app.post("/api/user_inputs/upload")
async def upload_user_inputs(
    file: UploadFile = File(...),
    output_dir: str = Query(default=""),
) -> dict:
    """Adopt the solver settings of a libcuflynx ``user_inputs.yaml``.

    The Settings dialog's "Load from user_inputs.yaml": its ``solver``,
    ``solver_info`` and ``dt`` become the app's, exactly as if they had been set in
    the dialog -- persisted, and used by the live plot and every run. Keys the
    solver cannot honour are dropped with a warning; a file that is not YAML is a
    422, since here the user picked it for nothing else. Returns the config
    payload (so the dialog re-renders from it) plus ``solver_settings`` and
    ``warnings``.
    """
    blob = await file.read()
    name = os.path.basename(file.filename or "user_inputs.yaml")
    si, notes = _solver_settings_from_user_inputs(blob, name)
    if si is None:
        raise HTTPException(
            status_code=422,
            detail=notes[0] if notes else f"{name} carries no solver settings "
            "(no solver_info, solver or dt)",
        )
    more, adopted = _adopt_solver_settings(si, name)
    directory = _working_dir_arg(output_dir)
    kept = None
    if directory:
        # The file itself, not only the settings taken from it: it is an input of the study.
        try:
            kept = str(working_dir.store(directory, "user_inputs", blob, name))
        except OSError as exc:
            more.append(_fs_error_detail(exc, "keep the user_inputs.yaml in", Path(directory)))
    return {
        **_config_payload(directory or ""),
        "solver_settings": adopted,
        "user_inputs_path": kept,
        "warnings": notes + more,
    }


def _no_obs_data_warning(parts: dict, source: str = "archive") -> list[str]:
    """Why an archive's observations tab is empty, in one sentence.

    An archive with no obs_data is perfectly valid and must still load (#149), so
    this is a warning and not an error. But "the study had no observations" and
    "the observations were there and CUFLynx passed over them" produced the same
    thing on screen -- nothing -- and the second is a bug in the file that the
    user could fix in a minute if anyone told them about it.
    """
    # Only the members CUFLynx could not read. One it *could* read and ruled out
    # is not observations, and neither is an archive that simply carries none --
    # a PhLynx project export has a model, an editor state and a simulation
    # settings file and was never going to have observations. Saying so every
    # time is how a banner becomes something people click past, which costs the
    # one case below that is worth reading.
    unreadable = [s for s in (parts.get("obs_skipped") or []) if not s.get("identified")]
    if unreadable:
        looked_at = "; ".join(f"{s['name']} ({s['reason']})" for s in unreadable)
        return [
            f"No obs_data was loaded. Passed over: {looked_at}. An obs_data is taken by its "
            "name (obs_data.json or <name>_obs_data.json), else by an 'obs_data_name', else by "
            "having 'data_items', 'protocol_info' or 'prediction_items'."
        ]
    if source == "archive":
        # Neither an obs_data nor a params_for_id is required to drop a study in,
        # and most archives that carry a model carry neither -- a PhLynx project
        # export never does. The empty tabs already say so, and a banner on the
        # ordinary case is how people learn to click past the one below.
        return []
    # Reopening a run directory is a different claim: this is a study that was
    # *run*, so observations are what it was scored against, and their absence is
    # worth the one sentence.
    missing = "obs_data" if parts.get("params") else "obs_data or params_for_id"
    return [f"This {source} carries no {missing}, so the observations tab is empty."]


def _apply_archive_study(study: dict | None, out_dir: str | None) -> tuple[list[str], dict | None]:
    """Adopt an archive's embedded study manifest: its solver settings and its funcs.

    The funcs are stored as a new version of the study's funcs
    (``<working dir>/inputs/funcs/<stamp>/``). One already there with different contents
    stays as it was, in its own folder, and the notes name it -- it may hold funcs
    another study in the same working dir uses. Returns ``(notes, adopted)``:
    what to report, and the solver settings adopted from the manifest's ``solver_info``
    (as :func:`_adopt_solver_settings` returns them, None when there were none).
    """
    if not study:
        return [], None
    notes, adopted = _adopt_solver_settings(
        (study.get("manifest") or {}).get("solver_info"), "the archive's study manifest")
    notes += study_manifest.outside_warnings(study.get("manifest"))
    funcs = study.get("funcs") or {}
    if funcs and not out_dir:
        notes.append(
            "The archive carries user funcs ("
            + ", ".join(sorted(funcs))
            + "), but no working dir is set to keep them in. Set one and import "
              "the archive again, or the obs_data operations they define will be unknown.")
        return notes, adopted
    wrote = False
    for kind, (member, blob) in sorted(funcs.items()):
        target = user_func_convention_path(kind, out_dir)
        if target.is_file() and target.read_bytes() == blob:
            continue
        # A version of its own: the previous file stays in its dated folder.
        working_dir.store(out_dir, "funcs", blob, target.name)
        if target.is_file():
            notes.append(f"Your {kind} funcs were replaced by the archive's; the previous "
                         f"version is kept as {target}.")
        wrote = True
    if wrote:
        refresh_user_func_options()
    return notes, adopted


def _select_steps(workflow_path: str) -> list[str]:
    """The ids of a workflow's steps that calibrate a selection of the target's instances
    (``"model": {"select": [...]}``). An archive with any comes from a PhLynx selection,
    and the GUI opens its workflow straight away."""
    try:
        raw = json.loads(Path(workflow_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    steps = raw.get("steps") if isinstance(raw, dict) else None
    return [s["id"] for s in steps or []
            if isinstance(s, dict) and isinstance(s.get("model"), dict)
            and "select" in s["model"] and isinstance(s.get("id"), str)]


def _unpack_workflow(files: dict[str, bytes], directory: Path) -> Path:
    """Write a packed workflow's files under ``directory``; the workflow file's path.

    A path that would land outside ``directory`` (absolute, or climbing with ``..``) is
    refused: the archive came from somewhere else.
    """
    root = directory.resolve()
    for relative, blob in files.items():
        target = (root / relative).resolve()
        if root not in target.parents:
            raise HTTPException(status_code=422,
                                detail=f"the archive's workflow names a file outside it: "
                                       f"{relative}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(blob)
    return root / omex_import.PACKED_WORKFLOW_NAME


def _attach_study_inputs(record: "_ModelRecord", obs: tuple[str, bytes] | None,
                         params: tuple[str, bytes] | None, result: dict,
                         drop_missing: bool = False, saved: bool = True) -> None:
    """Give a loaded study its obs_data and params_for_id (each ``(name, bytes)`` or None),
    filling ``result["obs_data"]`` / ``result["params_for_id"]`` as an import reports them
    and adding the obs_data's warnings to ``result["warnings"]``. A part that fails to
    parse is reported in its slot without losing the other. With ``drop_missing``, the
    params_for_id loses the targets the model has no variable for, and a warning names
    them (#525). ``saved``: see :func:`_write_study_file`."""
    if obs:
        name, blob = obs
        try:
            parsed = parse_obs_data(json.loads(blob))
            record.obs_data = parsed
            record.obs_path = _write_study_file(record, "_obs_data.json", blob, saved)
            result["obs_data"] = {
                "filename": name,
                **parsed.summary(),
                "data_items": parsed.data_items,
                "prediction_items": parsed.prediction_items,
                "protocol_info": parsed.protocol_info,
            }
            result["warnings"].extend(parsed.warnings)
        except (ValueError, ObsDataError) as exc:
            result["obs_data"] = {"filename": name, "error": str(exc)}
    if params:
        name, blob = params
        if drop_missing:
            blob, dropped = drop_missing_targets(
                blob, record.meta.initial_values, record.meta.component_ids)
            if dropped:
                result["warnings"].append(
                    f"{name}: the model has no variable {', '.join(dropped)}, so "
                    f"{'it was' if len(dropped) == 1 else 'they were'} removed from the "
                    "parameters to calibrate.")
        try:
            entries = _param_entries(record, blob)
            record.params_path = _save_params_file(record, blob, saved)
            result["params_for_id"] = {
                "filename": name,
                "params": [e.as_dict() for e in entries],
            }
        except ParamsForIdError as exc:
            result["params_for_id"] = {"filename": name, "error": str(exc)}


def import_omex_bytes(data: bytes, output_dir: str | None = None,
                      source: str = "archive", bind: bool = True, saved: bool = True,
                      from_drops: frozenset[str] = frozenset()) -> dict:
    """Load an archive's bytes, whatever delivered them.

    Split out from the upload route so the PhLynx inbox loads a study through the
    **same** code, rather than growing a second importer beside it: an archive
    that arrived over localhost has to behave exactly like one that was dropped,
    and the way to guarantee that is for there to be one body. ``saved=False``: a reopen,
    reading back what the working dir holds (:func:`_write_study_file`); ``from_drops``: the
    roles it reads from a file dropped on a step's tab, stored as copies of drops.
    """
    try:
        parts = omex_import.unpack(data)
    except omex_import.OmexImportError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    out_dir = _working_dir_arg(output_dir or "")

    # The model first: obs_data and params attach to it.
    raw_by_name = parts["cellml"]

    # A Myokit model in the archive goes through the same conversion a dropped
    # .mmt does (#27), including the offer of its [[protocol]] as an obs_data --
    # so an archive built around a .mmt behaves like the file it contains rather
    # than like a lesser kind of study.
    converted_from = None
    protocol = None
    import_warnings: list[str] = []
    source_suffix: str | None = None
    source_bytes: bytes | None = None
    if len(raw_by_name) == 1 and myokit_import.is_myokit_filename(parts["master"] or ""):
        only_name = parts["master"]
        mmt_bytes = raw_by_name[only_name]
        scratch = _conversion_dir(out_dir)
        try:
            cellml_bytes, converted = myokit_import.cellml_from_myokit(
                mmt_bytes, filename=only_name, out_dir=scratch
            )
        except myokit_import.MyokitImportError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        _keep_conversion(out_dir, only_name, scratch, converted)
        converted_from = only_name
        source_suffix, source_bytes = ".mmt", mmt_bytes
        protocol = _protocol_from_mmt(mmt_bytes, only_name, _obs_input_dir(out_dir))
        raw_by_name = {Path(only_name).stem + ".cellml": cellml_bytes}
        parts = {**parts, "master": Path(only_name).stem + ".cellml"}
    elif len(raw_by_name) == 1 and easyml_import.wants_easyml(
        parts["master"] or "", next(iter(raw_by_name.values()))
    ):
        only_name = parts["master"]
        easyml_bytes = raw_by_name[only_name]
        scratch = _conversion_dir(out_dir)
        try:
            read = easyml_import.import_easyml(
                easyml_bytes, filename=only_name, out_dir=scratch
            )
        except easyml_import.EasyMLImportError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        _keep_conversion(out_dir, only_name, scratch, read["cellml_path"])
        converted_from = only_name
        source_suffix, source_bytes = ".model", easyml_bytes
        protocol = _protocol_from_easyml(read, only_name, _obs_input_dir(out_dir))
        import_warnings = list(read["warnings"])
        raw_by_name = {Path(only_name).stem + ".cellml": read["cellml"]}
        parts = {**parts, "master": Path(only_name).stem + ".cellml"}

    if len(raw_by_name) == 1 and not has_imports(next(iter(raw_by_name.values()))):
        raw = next(iter(raw_by_name.values()))
    else:
        try:
            main_name = parts["master"] or pick_main_cellml(raw_by_name)
            raw = flatten_bundle(raw_by_name, main_name).encode("utf-8")
        except CellMLFlattenError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    # A module-library archive carries its calibration result; its values are
    # written into the model here, so every reader of the model -- the sliders,
    # the params_for_id's initial values, a send to PhLynx -- starts from them.
    calibration = None
    if parts.get("calibration"):
        try:
            raw, calibration = library_calibration.apply(
                raw, parts["calibration"], parts["params"][1] if parts["params"] else None
            )
        except (CellMLParseError, UnicodeDecodeError):
            calibration = None  # the parse below reports the model's own problem

    try:
        meta = parse_cellml(raw)
    except CellMLParseError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    model_id = uuid.uuid4().hex
    path, prefix = _save_uploaded_model(
        model_id, raw, converted_from or parts["master"], parts["members"], parts["master"])
    if source_bytes is not None and source_suffix is not None:
        _save_model_source(model_id, source_suffix, source_bytes)
    _models[model_id] = _ModelRecord(model_id, path, meta, prefix)
    # The archive itself, whole. Everything CUFLynx does not understand -- the
    # manifest, SED-ML, `simulation.json`, PhLynx's `flow.json` -- has to come
    # back untouched when the study is sent on (#287), and it cannot come back
    # from four extracted roles.
    _models[model_id].archive_path = _save_model_archive(model_id, data)
    _models[model_id].working_dir = out_dir

    # Everything the import could not do, in the user's words rather than in
    # silence: a part that was never found, a check that could not run, editor
    # state that could not be kept. The study still loads -- but an empty tab
    # must never be the only thing that says so.
    load_warnings: list[str] = list(import_warnings)

    result = {
        "model_id": model_id,
        "warnings": load_warnings,
        "name": meta.name,
        "variable_count": meta.variable_count,
        "params": meta.params,
        "odes": meta.odes,
        "model_filename": Path(parts["master"]).name if parts["master"] else None,
        "obs_data": None,
        "params_for_id": None,
        # Where PhLynx's editor state was kept, so the archive round-trips (#149).
        "module_config_path": None,
        # Set when the archive's model was a .mmt (#27), same fields the
        # single-file upload returns so the UI needs no second code path.
        "converted_from": converted_from,
        "protocol_obs_data": protocol,
        # A calibration_workflow.json the archive carries ({filename, path}), to offer.
        "calibration_workflow": None,
        # The module library's calibration result, when the archive carried one:
        # {source, filename, cost, method, date, applied, unresolved}. Its
        # values are already the model's.
        "calibration": calibration,
        # The archive's own operation / cost / modifier funcs, each with what
        # became of it (installed, unchanged, conflict, invalid, or manifest when
        # the archive's study manifest installs the funcs instead).
        "user_funcs": [],
        # The solver settings adopted from the archive's user_inputs yaml
        # ({solver, solver_info, dt, source, ignored}), or None when it has none.
        "solver_settings": None,
    }
    if calibration and calibration["unresolved"]:
        load_warnings.append(
            f"{calibration['filename']}: no model parameter matched "
            f"{', '.join(calibration['unresolved'])}, so those keep the model's own values."
        )

    # An archive carrying a study manifest is installed only through it
    # (_apply_archive_study: the declared files, whole). Its funcs-named members
    # are listed as covered by the manifest, not installed a def at a time as
    # well: that would install each func twice.
    if parts.get("study"):
        result["user_funcs"] = [
            {"kind": kind, "name": None, "origin": fname, "status": "manifest"}
            for kind, fname, _blob in parts.get("user_funcs") or []
        ]

    # A study is solved the way its author solved it: the user_inputs yaml's
    # solver, solver_info (MaximumStep, ...) and dt become the app's, for the live
    # plot and every run launched from here, exactly as a Settings change would.
    # Not when the archive carries a study manifest: its solver_info is the
    # study's (_apply_archive_study), and the yaml is left as a member.
    if parts.get("user_inputs") and not parts.get("study"):
        ui_name, ui_blob = parts["user_inputs"]
        notes, adopted = _adopt_user_inputs(ui_blob, ui_name)
        result["solver_settings"] = adopted
        load_warnings.extend(notes)

    # Before the obs_data: an obs_data naming an operation the archive defines is
    # only calibratable once that operation is in the user funcs store, and making
    # the user paste it into Custom funcs by hand is what this removes. Installed
    # into the store the upload's working dir names -- the one every run and
    # the obs_data editor read -- one def at a time through the same code
    # `POST /api/{kind}_funcs` uses, so the file stays the canonical one.
    for kind, fname, blob in [] if parts.get("study") else parts.get("user_funcs") or []:
        try:
            text = blob.decode("utf-8")
        except UnicodeDecodeError:
            load_warnings.append(f"{fname} was not installed as {kind} funcs: it is not UTF-8 text.")
            continue
        try:
            funcs, notes = install_funcs_from_file(kind, text, out_dir, origin=fname)
        except OSError as exc:
            load_warnings.append(
                f"{fname} was not installed as {kind} funcs: "
                f"{_fs_error_detail(exc, 'write the user funcs to', Path(out_dir or settings_store.config_dir()))}"
            )
            continue
        result["user_funcs"].extend(funcs)
        load_warnings.extend(notes)

    # obs_data and params_for_id are optional: an archive with only a model is a
    # perfectly good archive, and refusing it would be worse than loading what is
    # there. A part that fails to parse is reported without losing the rest.
    _models[model_id].from_drops = from_drops
    try:
        _attach_study_inputs(_models[model_id], parts["obs"], parts["params"], result,
                             drop_missing=True, saved=saved)
    finally:
        _models[model_id].from_drops = frozenset()

    # A calibration workflow in the archive is kept (the upload dir) and offered,
    # not opened: opening one replaces the study with the workflow's own tabs,
    # which is the user's choice to make. A packed one (``workflow/``) is unpacked
    # whole, so its relative paths -- every step's files, its modules -- resolve.
    if parts.get("workflow_pack"):
        wf_dir = _workflow_input_dir(model_id)
        unpacked = _unpack_workflow(parts["workflow_pack"], wf_dir)
        # the workflow it was sent from, kept beside it, to update in its place (#640)
        sent_from = workflow_origin.valid(
            ((parts.get("study") or {}).get("manifest") or {}).get("workflow_origin"))
        if sent_from:
            workflow_origin.keep(unpacked.parent, sent_from)
        result["calibration_workflow"] = {
            "filename": omex_import.PACKED_WORKFLOW_NAME,
            "path": str(_keep_workflow(out_dir, _record_prefix(_models[model_id]), unpacked)),
            "packed": True,
            "files": len(parts["workflow_pack"]),
        }
        origin = workflow_origin.offer(
            result["calibration_workflow"]["path"], out_dir or "",
            settings_store.load().get("module_library_dirs") or [])
        if origin is not None:
            result["calibration_workflow"]["origin"] = origin
        differs = workflow_origin.model_differs(
            str(path), result["calibration_workflow"]["path"],
            ((parts.get("study") or {}).get("manifest") or {}).get("study_name") or "",
            settings_store.load().get("module_library_dirs") or [])
        if differs is not None:
            result["calibration_workflow"]["model_differs"] = differs
        result["calibration_workflow"]["select_steps"] = _select_steps(
            result["calibration_workflow"]["path"])
    elif parts.get("calibration_workflow"):
        wf_name, wf_blob = parts["calibration_workflow"]
        wf_dir = _workflow_input_dir(model_id)
        wf_dir.mkdir(parents=True, exist_ok=True)
        wf_path = wf_dir / workflow_manager.WORKFLOW_FILE_NAME
        wf_path.write_bytes(wf_blob)
        wf_path = _keep_workflow(out_dir, _record_prefix(_models[model_id]), wf_path)
        result["calibration_workflow"] = {"filename": wf_name, "path": str(wf_path),
                                          "select_steps": _select_steps(str(wf_path))}

    # Beside the model in `generated_models/<prefix>/<stamp>/`, not among the run
    # outputs: this is PhLynx's editor state for that model, not a result of
    # anything. Same layout the export bundle uses, so the archive round-trips
    # into a folder CA already understands. Written together, stored as one version.
    phlynx_scratch = _model_dir(out_dir) if parts.get("phlynx_state") else None
    for cfg_name, blob in parts.get("phlynx_state") or []:
        saved = omex_import.save_module_config(blob, phlynx_scratch, cfg_name)
        # The first one kept is the one reported: the field predates PhLynx
        # splitting its workspace across two files, and a client that reads it is
        # asking "was the layout kept", not "where is each part".
        if result["module_config_path"] is None:
            result["module_config_path"] = saved
        # Only when there was somewhere to put it. With no working dir this
        # copy is simply not made, and nothing is lost: the archive is kept whole
        # (`_save_model_archive`) and `omex_export` re-emits every member it did
        # not understand byte-for-byte, so PhLynx's state still round-trips. A
        # banner on every import until a directory is set would be noise -- and a
        # banner nobody reads is how the real failure below gets missed.
        if out_dir and saved is None:
            load_warnings.append(
                f"PhLynx's {cfg_name} could not be kept beside the model: it is not valid "
                "JSON, or the directory could not be written. The study loaded, and the "
                "archive still round-trips."
            )
    if result["module_config_path"]:
        result["module_config_path"] = _keep_model_files(
            out_dir, _record_prefix(_models[model_id]), phlynx_scratch,
            result["module_config_path"])

    study_notes, study_settings = _apply_archive_study(parts.get("study"), out_dir)
    load_warnings.extend(study_notes)
    if study_settings is not None:
        result["solver_settings"] = study_settings

    # An obs_data in the archive is the author's own and always wins; only when
    # there is none does the .mmt's protocol become the study's protocol.
    if result["obs_data"] is None and protocol and protocol.get("obs_data"):
        try:
            parsed = parse_obs_data(protocol["obs_data"])
        except (ValueError, ObsDataError) as exc:
            # The fallback failing is not the archive's fault, but it is the
            # difference between an observations tab with a protocol in it and an
            # empty one -- which is exactly the kind of thing that used to happen
            # without a word.
            load_warnings.append(
                f"The protocol in {converted_from or 'the .mmt'} could not be used as an "
                f"obs_data: {exc}"
            )
            parsed = None
        else:
            load_warnings.extend(parsed.warnings)
        if parsed is not None:
            _models[model_id].obs_data = parsed
            _models[model_id].obs_path = _write_study_file(
                _models[model_id], "_obs_data.json",
                json.dumps(protocol["obs_data"], indent=4).encode("utf-8"))
            result["obs_data"] = {
                "filename": protocol["filename"],
                **parsed.summary(),
                "data_items": parsed.data_items,
                "prediction_items": parsed.prediction_items,
                "protocol_info": parsed.protocol_info,
                "derived_from_mmt": True,
            }

    # Last, so that an archive whose observations came from its own .mmt protocol
    # is not told it carries none: the slot is what matters, not where it was
    # filled from.
    if result["obs_data"] is None:
        load_warnings.extend(_no_obs_data_warning(parts, source))

    if bind:
        _bind_working_dir(_models[model_id], out_dir)
    return result


class PhlynxSendRequest(BaseModel):
    model_id: str
    #: Which parameter values are written into the model on the way out.
    #: ``current`` -- the sliders, ``best_fit`` -- the last calibration,
    #: ``as_imported`` -- none, the model exactly as CUFLynx holds it.
    source: str = "current"
    values: dict[str, float] = Field(default_factory=dict)  # for source="current"
    output_dir: str = ""  # for source="best_fit"


#: Base64 longer than this is not worth putting in a URL fragment -- browsers
#: differ on where they truncate and none of them says so. Above it the frontend
#: offers *only* the download.
#:
#: Note this limit is a browser one, and the packaged macOS app has a second,
#: **separate and unmeasured** ceiling underneath it: a link click there is
#: handed to `webbrowser.open`, which on darwin is MacOSXOSAScript -- an
#: `open location "<url>"` written into osascript and passed to LaunchServices.
#: Neither AppleScript's literal nor LaunchServices' URL length is documented.
#: That is why the download link below is offered on *every* send rather than
#: only past this limit: it is the escape hatch when a long URL is truncated
#: somewhere none of us can see. (#340)
PHLYNX_URL_LIMIT = 1_500_000

#: Archives built for a send, keyed by a single-use-ish token so the frontend can
#: offer them as an ordinary link. Bounded to the last two: this exists to serve
#: the download the user is looking at, not to be a store.
#:
#: Held in memory rather than written under UPLOAD_DIR on purpose -- the client
#: never names a path, so there is no traversal surface to validate, and the
#: bytes are already in hand. The filename in the URL is cosmetic (it gives the
#: saved file its name in the browser); what is served is the name recorded here.
_PHLYNX_ARCHIVES: "OrderedDict[str, tuple[str, bytes]]" = OrderedDict()
_PHLYNX_ARCHIVE_KEEP = 2


def _best_fit_to_send(record: "_ModelRecord", output_dir: str) -> dict[str, float]:
    """The last calibration's best fit as the model's own values: the previous calibration
    (:func:`_previous_calibration`), else a run directly in the working dir; {} for none."""
    found = _previous_calibration(record, {"config_outputs_dir": output_dir})
    directory = _working_dir_arg(output_dir)
    if not found and directory:
        found = {"best": ca_run_history.best_param_values(directory)["params"],
                 "modifiers": ca_run_history.modifiers(directory)}
    return ca_run_history.physical_params(found["best"], found["modifiers"]) if found else {}


@app.get("/api/phlynx/best-fit")
def phlynx_best_fit(model_id: str, output_dir: str = "") -> dict:
    """Whether ``source="best_fit"`` of :func:`phlynx_send` has a best fit to send."""
    return {"available": bool(_best_fit_to_send(_get_model(model_id), output_dir))}


@app.post("/api/phlynx/send")
def phlynx_send(req: PhlynxSendRequest):
    """Build the study as a COMBINE archive for PhLynx (#290).

    The archive is assembled here rather than in the browser so there is one
    writer, and so the frontend keeps assuming nothing about a local backend: it
    receives base64 and renders it into an anchor's ``href``, plus
    ``download_url`` as a second anchor. It never *scripts* a navigation.

    That distinction is the whole of #340 and must not be "simplified" back.
    pywebview's macOS backend forwards a new-window request only when
    ``navigationType() == WKNavigationTypeLinkActivated``; a scripted
    ``window.open`` is ``WKNavigationTypeOther``, so it was dropped on the floor
    and the packaged Mac app sent nothing while reporting success.

    Every member of the archive the study was loaded from is returned
    byte-for-byte except the model (flattened, with the chosen values
    substituted; a modular model keeps its imports) and params_for_id and obs_data (both refreshed from the study). See
    :mod:`omex_export`.
    """
    record = _get_model(req.model_id)
    if record.path.suffix.lower() != ".cellml":
        raise HTTPException(
            status_code=422,
            detail="only a CellML model can be sent to PhLynx, which is a CellML builder",
        )

    if req.source == "current":
        values = dict(req.values)
    elif req.source == "best_fit":
        values = _best_fit_to_send(record, req.output_dir)
        if not values:
            raise HTTPException(
                status_code=422,
                detail="no calibration best fit was found for this model, in this session "
                "or in the working dir",
            )
    elif req.source == "as_imported":
        values = {}
    else:
        raise HTTPException(status_code=422, detail=f"unknown source {req.source!r}")

    _validate_param_keys(values)

    stem = _record_prefix(record, "study")
    archive = record.archive_path.read_bytes() if record.archive_path else None
    # What the study needs that no other member carries: its solver settings and the
    # user funcs its obs_data and params_for_id name. Without them a study sent to PhLynx
    # and back reopens at the app's default solver with its operations unregistered.
    funcs, study = _study_for_archive(stem, req.output_dir)
    # A workflow tab's study carries its workflow, so the archive reruns all of it.
    workflow_files = returned = None
    workflow_values = None
    if workflow.loaded and _workflow_view_models.get(req.model_id) == workflow.path:
        workflow_files = _packed_workflow()
        # A completed workflow also sends back its target with the merged values and the
        # chosen ones over them, for PhLynx to open (Q-0263); otherwise the response says why not.
        returned, workflow_values = _calibrated_target(values)
        # where it came from, so the study returning from PhLynx can update it (#640)
        study["workflow_origin"] = _workflow_origin(workflow_files, returned)
        if returned:
            study["system"] = _sent_system(returned, workflow_files)
            # CA's generator reads <file_prefix>_module_array.*, so the study that
            # regenerates from ``system`` takes its module array's prefix
            study["file_prefix"] = Path(study["system"]["module_array"]).name.rsplit(
                "_module_array", 1)[0]
    try:
        blob, report = omex_export.build_archive(
            # decoded, not read_text: universal newlines would rewrite \r\n line endings
            cellml_text=record.path.read_bytes().decode("utf-8"),
            values=values,
            source_archive=archive,
            model_path=record.path,
            obs_bytes=record.obs_path.read_bytes() if record.obs_path else None,
            obs_name=f"{stem}_obs_data.json",
            params_bytes=record.params_path.read_bytes() if record.params_path else None,
            params_name=f"{stem}_params_for_id{record.params_path.suffix}"
            if record.params_path
            else "params_for_id.json",
            study=study,
            funcs=funcs,
            workflow_files=workflow_files,
            returned_files=returned,
        )
    except omex_export.OmexExportError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"could not read the study: {exc}") from exc

    filename = f"{stem}.omex"

    # Park the bytes so the frontend can offer them as a plain link. Every send
    # gets one, not only an over-long one -- see PHLYNX_URL_LIMIT.
    download_url = _offer_archive(filename, blob)

    encoded = base64.b64encode(blob).decode("ascii")
    return {
        "base64": encoded,
        "bytes": len(blob),
        "too_large": len(encoded) > PHLYNX_URL_LIMIT,
        "limit": PHLYNX_URL_LIMIT,
        "filename": filename,
        "download_url": download_url,
        "members": report["members"],
        "member_count": len(report["members"]),
        "updated": report["updated"],
        # Named, never silently dropped: a parameter that could not be written
        # into the model is a value PhLynx will not see.
        "unresolved": report["unresolved"],
        # Written, but into a component PhLynx does not read parameter changes
        # back out of (#287) -- so the value travels and is ignored.
        "outside_parameters": report["outside_parameters"],
        # A workflow tab's study: {sent: [file names]} for the target sent back with its
        # merged values, or {sent: [], reason} when the run is not complete.
        "workflow_values": workflow_values,
    }


def _calibrated_target(values: dict[str, float] | None = None,
                       ) -> tuple[dict[str, bytes] | None, dict]:
    """The open workflow's target with its run's merged values and ``values`` over them
    (``{name: bytes}``), or None, and what the send says of it: the files sent, and the
    chosen values its parameters file has no place for (``unmatched``)."""
    dest = UPLOAD_DIR / "workflow_values" / uuid.uuid4().hex
    try:
        files, unmatched = workflow.calibrated_target(str(dest), values)
    except (workflow_manager.WorkflowError, workflow_manager.WorkflowUnavailable) as exc:
        return None, {"sent": [], "reason": str(exc)}
    finally:
        shutil.rmtree(dest, ignore_errors=True)
    said = {"sent": sorted(files)}
    if unmatched:
        said["unmatched"] = unmatched
    return files, said


def _workflow_origin(workflow_files: dict[str, bytes],
                     returned: dict[str, bytes] | None = None) -> dict:
    """The record of the open workflow a send carries (``workflow_origin.record``), with the
    parameter values PhLynx opens the study at: those of ``returned``, else the target's own."""
    work_dir = UPLOAD_DIR / "workflow_values" / uuid.uuid4().hex
    try:
        return workflow_origin.record(workflow.path, workflow_files,
                                      workflow.sent_parameters(returned, str(work_dir)))
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def _sent_system(returned: dict[str, bytes], workflow_files: dict[str, bytes]) -> dict:
    """The study manifest's ``system`` naming the sent target's module array and parameters
    file, the files its flat CellML was generated from. PhLynx opens the study at these
    values rather than the packed workflow's own (Q-0263)."""
    array, parameters = list(returned)[:2]   # calibrated_target's order
    return workflow_manager.sent_system(
        workflow_files[omex_import.PACKED_WORKFLOW_NAME], array, parameters,
        omex_import.WORKFLOW_DIR)


def _study_for_archive(stem: str, output_dir: str) -> tuple[dict, dict]:
    """``(funcs, study)`` for :func:`omex_export.build_archive`: the user funcs and the
    solver settings, the two things a study needs that no other member carries."""
    funcs_dir = _working_dir_arg(output_dir)
    funcs = {}
    for kind in FUNC_KINDS:
        found = user_func_path(kind, funcs_dir)
        if found:
            funcs[kind] = (user_func_convention_path(kind).name, Path(found).read_bytes())
    study = {
        "study_name": stem,
        "file_prefix": stem,
        "solver_info": {**(getattr(engine, "solver_info", None) or {}),
                        "solver": engine.solver, "dt": engine.dt},
    }
    return funcs, study


def _packed_workflow() -> dict[str, bytes]:
    """The open workflow, packed by CA (``{path in the pack: bytes}``)."""
    pack_dir = UPLOAD_DIR / "workflow_packs" / uuid.uuid4().hex
    try:
        return _workflow_http(workflow.pack, str(pack_dir))
    finally:
        shutil.rmtree(pack_dir, ignore_errors=True)


def _offer_archive(filename: str, blob: bytes) -> str:
    """Keep ``blob`` for a plain download link (see :func:`phlynx_archive`); the link."""
    token = secrets.token_urlsafe(16)
    _PHLYNX_ARCHIVES[token] = (filename, blob)
    while len(_PHLYNX_ARCHIVES) > _PHLYNX_ARCHIVE_KEEP:
        _PHLYNX_ARCHIVES.popitem(last=False)
    return f"/api/phlynx/archive/{token}/{filename}"


@app.get("/api/workflow/export.omex")
def workflow_export(output_dir: str = "") -> Response:
    """The open workflow as a COMBINE archive that reruns it, served as a download: the
    target model (as the workflow names it, no calibrated values), the workflow packed by
    CA under ``workflow/`` and a study manifest pointing at it. No results.

    A GET, so the Export .omex button is a plain link and one click saves the file in
    the browser and the desktop app alike (#340). ``output_dir`` is where the study's
    user funcs are (the working dir), as for a send."""
    if not workflow.loaded:
        raise HTTPException(status_code=422, detail="no workflow is open")
    work_dir = UPLOAD_DIR / "workflow_exports" / uuid.uuid4().hex
    try:
        target = _workflow_http(workflow.target_model, str(work_dir))
        if (target.get("model") or {}).get("external_model_path"):
            # A COMBINE archive here carries a CellML model; this target has none.
            raise HTTPException(status_code=422, detail=(
                "the target is an external Python model, and an exported archive carries a "
                "CellML model: share the workflow's folder (the workflow file, the model's "
                ".py and the files its steps name) instead"))
        model_path = Path(target.get("flat_model_path") or target["model_path"])
        cellml = model_path.read_text(encoding="utf-8")
        name = _workflow_http(workflow.describe).get("workflow", {}).get("workflow_name") \
            or "workflow"
        funcs, study = _study_for_archive(name, output_dir)
        workflow_files = _packed_workflow()
        study["workflow_origin"] = _workflow_origin(workflow_files)
        blob, _report = omex_export.build_archive(
            cellml_text=cellml, values={}, model_name=f"{name}.cellml",
            model_path=model_path, study=study,
            funcs=funcs, workflow_files=workflow_files)
    except omex_export.OmexExportError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
    filename = f"{_display_stem(name, 'workflow')}.omex"
    return Response(content=blob, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@app.get("/api/phlynx/archive/{token}/{filename}")
def phlynx_archive(token: str, filename: str) -> Response:
    """Serve an archive built by a previous send, as an ordinary download.

    This exists so the frontend can hand the user a real ``<a download>`` link
    rather than scripting the save. A blob URL cannot do that job in the packaged
    app: pywebview's macOS backend cancels the navigation and re-fetches the URL
    with ``NSURLSession``, which has never heard of ``blob:`` -- and the same
    applies to the Windows and GTK download paths in their own ways. A plain
    ``http://127.0.0.1:<port>/...`` URL works down all of them. (#340)

    ``filename`` is decoration -- it gives the saved file its name in the browser
    and is *not* used to find anything. What is served is the name recorded when
    the archive was built, so a crafted path segment has nothing to reach.
    """
    entry = _PHLYNX_ARCHIVES.get(token)
    if entry is None:
        # Expired (only the last few are kept) or never existed. Same answer for
        # both: there is nothing here.
        raise HTTPException(status_code=404, detail="that archive is no longer available — send it again")
    stored_name, blob = entry
    return Response(
        content=blob,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{stored_name}"'},
    )


#: A delivered archive is a payload from a web page, so it is capped well below
#: anything a real study reaches (:data:`inbox.MAX_DELIVERY_BYTES`).
MAX_INBOX_BYTES = MAX_DELIVERY_BYTES


@app.post("/api/inbox")
async def deliver_to_inbox(request: Request) -> dict:
    """Accept a study from PhLynx and **stage** it for the user to confirm (#287).

    Deliberately not an import. CORS stops a page reading our responses; it does
    not stop it sending, so anything running in the user's browser can reach this.
    Staging is what makes the confirmation in the UI possible -- a route that
    imported on arrival would have nothing left to ask about.

    The archive is validated far enough to fail *here* rather than at accept time,
    so PhLynx learns it sent something unreadable instead of the user learning it
    a minute later.
    """
    data = await request.body()
    if not data:
        raise HTTPException(status_code=422, detail="no archive in the request body")
    if len(data) > MAX_INBOX_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"archive is larger than the {MAX_INBOX_BYTES // (1024 * 1024)} MB limit",
        )
    try:
        omex_import.unpack(data)
    except omex_import.OmexImportError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    origin = request.headers.get("origin") or "an unknown page"
    filename = _display_stem(request.query_params.get("filename") or "", "study") + ".omex"
    return inbox.deliver(data, origin, filename)


@app.get("/api/inbox")
def peek_inbox() -> dict:
    """What is waiting, if anything -- metadata only, never the archive.

    Polled by the UI, which has no push channel: the frontend deliberately assumes
    no local backend, and giving it one for this would be a bigger change than the
    feature. ``error`` is a ``cuflynx://`` link that could not be opened
    (``{origin, message}``), returned once.
    """
    return {"pending": inbox.peek(), "error": inbox.take_error()}


@app.post("/api/open-link")
async def open_link_route(request: Request) -> dict:
    """Open a ``cuflynx://open?url=...`` or ``?study=...`` link handed over by a second launch.

    Only the desktop shell enables this, by setting the token it also writes to
    the instance file (:mod:`open_link`); a request without that token is
    refused, so a web page cannot use the app to fetch URLs. The archive is
    fetched, or the study manifest read, on a background thread and staged in the
    inbox; a failure is shown in the UI. A link that does not parse is refused here
    too (422), after the same error is recorded for the UI.
    """
    if not open_link.token_matches(request.headers.get(open_link.TOKEN_HEADER)):
        raise HTTPException(status_code=403, detail="not a handoff from this CUFLynx")
    try:
        body = await request.json()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="the body must be JSON") from exc
    link = body.get("link") if isinstance(body, dict) else None
    try:
        target = open_link.parse(link)
    except open_link.OpenLinkError as exc:
        open_link.stage(link)  # records the same error for the UI
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    threading.Thread(target=open_link.stage, args=(link,), daemon=True).start()
    return {"accepted": True, "kind": target.kind, "url": target.url}


@app.post("/api/inbox/accept")
def accept_inbox(output_dir: str | None = Query(default=None)) -> dict:
    """Load the staged study.

    An archive returns exactly what ``/api/omex/upload`` returns, so the frontend
    feeds it into the same `model-loaded` / `obs-data-loaded` / `params-loaded` flow
    a dropped archive takes -- there is one importer (:func:`import_omex_bytes`) and
    one set of emits, not a second pair that can drift from the first.

    A study manifest (``cuflynx://open?study=``) returns ``kind: "study"`` and what
    ``/api/working-dir/manifest`` returns for that manifest and its path -- the outputs
    directory to open -- so the frontend opens it as it opens a dropped manifest.
    """
    pending = inbox.take()
    if pending is None:
        raise HTTPException(status_code=404, detail="nothing is waiting in the inbox")
    if pending.kind == "study":
        opened = open_study_manifest(
            StudyManifestRequest(content=pending.data.decode("utf-8-sig"), path=pending.path))
        return {"kind": "study", **opened, "path": pending.path,
                "delivered_from": pending.origin}
    result = import_omex_bytes(pending.data, output_dir)
    return {**result, "delivered_from": pending.origin}


@app.post("/api/inbox/reject")
def reject_inbox() -> dict:
    """Discard without importing."""
    return {"discarded": inbox.clear()}


@app.get("/api/models/{model_id}/variables")
def get_variables(model_id: str) -> dict:
    record = _get_model(model_id)
    m = record.meta
    return {
        "params": m.params,
        "odes": m.odes,
        "algebraic": m.algebraic,
        "all_names": m.all_names,
        # alias -> the connected variable all_names lists it under (#355).
        "aliases": m.aliases,
        "initial_values": m.initial_values,
        # qname -> CellML units identifier, used to label plot axes (#125).
        "units": m.units,
    }


@app.get("/api/models/{model_id}/unit_options")
def get_unit_options(model_id: str) -> dict:
    """The common units each of the model's units can be plotted in, with factors (#136).

    ``{"options": {model unit: [{unit, factor}]}}``, empty for a model that is not CellML.
    """
    record = _get_model(model_id)
    return {"options": unit_options.unit_options(record.path, record.meta.units.values())}


@app.get("/api/models/{model_id}/source")
def get_model_source(model_id: str, config_outputs_dir: str = "") -> FileResponse:
    """The file the user wrote, for a model that has one (#91 follow-up).

    Two kinds of model do. An ``external_python`` model **is** its ``.py``; a
    Myokit ``.mmt`` and an EasyML ``.model`` are kept beside the CellML they were
    converted into at import. A plain CellML model has none: it is edited in
    PhLynx, so this 404s
    rather than answering with the flattened document CUFLynx generated, which is
    not a file the user has ever seen.

    Served as ``text/plain`` **inline**: a browser tab showing the source. This
    is no longer what the Edit button does — that opens the file in the user's
    own editor — but it is what a remote or headless deployment *can* do, and
    reading your own model is worth a route on its own.

    ``config_outputs_dir`` makes it show the same file the editor would: once a
    study copy exists under the working dir, that copy is the model, and
    answering with the uploaded original would show a version the user has since
    edited away from.

    The model id is validated before anything is joined onto a path — the same
    rule ``solver_plots`` follows; a client string never becomes a path segment.
    """
    if not _SAFE_MODEL_ID.match(str(model_id or "")):
        raise HTTPException(status_code=404, detail="model source not found")
    record = _get_model(model_id)
    path = _model_source_path(model_id)
    if path is None:
        raise HTTPException(
            status_code=404,
            detail="this model has no source file to show — a CellML model is edited in PhLynx",
        )
    base_dir = _working_dir_arg(config_outputs_dir)
    if base_dir:
        study_copy = study_model_source_path(path.suffix, base_dir)
        if study_copy.is_file():
            path = study_copy
    stem = _record_prefix(record, model_id)
    return FileResponse(
        path,
        media_type="text/plain; charset=utf-8",
        filename=f"{stem}{path.suffix}",
        content_disposition_type="inline",
    )


class ModelEditRequest(BaseModel):
    #: The study's working dir. Required in practice — see the route: the
    #: editable copy has to live somewhere the study keeps, and there is no
    #: sensible temp-dir default for a file the user is about to invest work in.
    config_outputs_dir: str = ""


@app.post("/api/models/{model_id}/edit")
def edit_model_source(model_id: str, req: ModelEditRequest) -> dict:
    """Put the model's source under the working dir and open it for editing.

    Three things happen, in this order, and the order is the point:

    1. **The source is copied into the study**, at
       ``<working dir>/inputs/funcs/user_model.py`` (``inputs/model/user_model.<mmt|model>``) — beside the funcs, which is
       already where an external_python model's ``.py`` is kept and what CA is
       handed as ``external_model_path``. Only when it is not there yet: once it
       exists it *is* the file, and re-pressing Edit must never overwrite the
       work the last press produced.
    2. **For a ``.py``, that copy becomes the model that runs.**
       ``resolve_model_path`` prefers it over the uploaded temp file, on every
       tier — the live engine, the sim worker, and the calibration / sensitivity
       / UQ runners. Editing a file nothing executes would be a worse trap than
       the TTL-pruned temp copy this replaces.
    3. **It is opened in the user's editor** (``$VISUAL`` / ``$EDITOR``, else the
       platform's default handler). A launch that cannot happen — headless
       server, no handler — is reported as ``opened: false`` with a reason, not
       as a failure: the caller still knows where the file is, which is most of
       what was wanted.

    A ``.mmt`` is copied and opened the same way but is **not** what runs: it was
    converted to CellML at import, so ``runs`` comes back false and the caller
    says the edited file has to be dropped back in to take effect.

    Editing changes the *program*, not CUFLynx's idea of it: a ``.py`` whose
    ``parameters`` or ``output_names`` change needs a re-upload for the sliders
    to follow, because those were read by AST at the door.
    """
    if not _SAFE_MODEL_ID.match(str(model_id or "")):
        raise HTTPException(status_code=404, detail="model source not found")
    record = _get_model(model_id)
    source = _model_source_path(model_id)
    if source is None:
        raise HTTPException(
            status_code=404,
            detail="this model has no source file to edit — a CellML model is edited in PhLynx",
        )

    base_dir = _working_dir_arg(req.config_outputs_dir)
    if not base_dir:
        # Deliberately a refusal rather than a temp-dir fallback: an edited model
        # dropped in the same pruned scratch directory this change exists to get
        # out of would be lost, and silently.
        raise HTTPException(
            status_code=422,
            detail="no working dir is set, so there is nowhere to keep an "
            "editable copy of the model. Choose a working dir first, then "
            "press Edit source again.",
        )

    target = study_model_source_path(source.suffix, base_dir)
    try:
        if not target.is_file():
            target = Path(save_model_source(source.read_bytes(), source.suffix, base_dir))
    except OSError as exc:
        raise HTTPException(
            status_code=422,
            detail=f"could not write the model into {target.parent}: {exc}",
        ) from exc

    launch = editor_launch.open_in_editor(target)
    return {
        "path": str(target),
        "filename": f"{_record_prefix(record, model_id)}{source.suffix}",
        "opened": bool(launch["opened"]),
        "editor": launch["editor"],
        "reason": launch["reason"],
        # Whether this copy is the one CUFLynx runs. True for external_python;
        # false for a .mmt or an EasyML .model, each of which is the source of a
        # CellML that runs instead.
        "runs": source.suffix == ".py",
    }


@app.get("/api/models/{model_id}/solver_plots/{token}/{index}.png")
def get_solver_plot(model_id: str, token: str, index: str) -> FileResponse:
    """One figure an external_python model drew for itself during a run.

    The URL is handed out by the simulate / protocol response's ``solver_plots``
    entries; ``token`` is that run's counter, so each run's images are a distinct
    resource the browser may cache forever. An unknown token or index is a 404
    — the run may simply have been pruned (only the last two are kept).

    All three path segments are validated as ids/integers before anything is
    joined onto a path; the client never supplies a path component directly.
    """
    path = solver_plots.plot_file(model_id, token, index)
    if path is None:
        raise HTTPException(status_code=404, detail="solver plot not found")
    return FileResponse(path, media_type="image/png")


def _adopt_step_settings(model_id: str, view: str) -> None:
    """A workflow tab runs live as its step's runs do: with the func files its workflow
    names, and its step's output step ``dt`` and ``solver_info`` (the latter only for the
    solver the app runs, whose keys it is). A step calibrated at 1e-6 s shows nothing at
    the app's 0.01 s, and its operations are not the working dir's."""
    _models[model_id].func_paths = FuncPaths(_workflow_http(workflow.func_paths, view))
    settings = _workflow_http(workflow.step_settings, view)
    solver_info = dict(settings.get("solver_info") or {})
    step_solver = solver_info.pop("solver", None) or settings.get("solver")
    engine.set_model_settings(
        model_id, dt=settings.get("dt"),
        solver_info=solver_info if step_solver in (None, engine.solver) else None)


#: Warm-up steps at the step cap past which a workflow tab says why its plots are slow:
#: about a million Myokit steps is minutes of solving (#735, Q-0775).
WARMUP_STEPS_WARN = 1e6


def _warmup_warning(model_id: str) -> str | None:
    """Why a workflow tab's plots will be slow, when its protocol's warm-ups
    (``protocol_info.pre_times``, before what is plotted, and ``offline_pre_time``, once
    before the first live run) take more than :data:`WARMUP_STEPS_WARN` steps at the
    MaximumStep its live runs use; None otherwise. Names where that cap comes from: the
    step's own solver_info, or Settings' Max step."""
    record = _models.get(model_id)
    protocol_info = getattr(getattr(record, "obs_data", None), "protocol_info", None) or {}
    warm_up = sum(float(t or 0) for t in protocol_info.get("pre_times") or [])
    try:
        offline = float(protocol_info.get("offline_pre_time") or 0)
        max_step = float(engine.run_solver_info(engine.solver, model_id).get("MaximumStep"))
    except (TypeError, ValueError):
        return None
    if max_step <= 0 or (warm_up + offline) / max_step <= WARMUP_STEPS_WARN:
        return None
    warm_ups = ([f"warm-up of {warm_up:g} s"] if warm_up > 0 else []) + (
        [f"offline warm-up of {offline:g} s"] if offline > 0 else [])
    own = (engine.model_settings.get(model_id, {}).get("solver_info") or {}).get("MaximumStep")
    return (
        f"Slow plots: the protocol's {' and '.join(warm_ups)} "
        f"{'take' if len(warm_ups) > 1 else 'takes'} about "
        f"{(warm_up + offline) / max_step:,.0f} solver steps at MaximumStep {max_step:g} ("
        + ("this step's solver_info). " if own is not None else "Settings → Max step). ")
        + "A larger step is faster but can step over a short stimulus."
    )


@app.get("/api/models/{model_id}/warmup_warning")
def get_warmup_warning(model_id: str) -> dict:
    """``{"warmup_warning": str | None}``: :func:`_warmup_warning` now, for a page whose
    Settings' Max step has changed since it opened the tab."""
    _get_model(model_id)
    return {"warmup_warning": _warmup_warning(model_id)}


def _funcs_source(record, output_dir: str | None):
    """Where the live tier finds ``record``'s user funcs (``user_funcs.external_path``'s
    ``base_dir``): a workflow tab's own files, which its runs use, else the working dir."""
    return record.func_paths or output_dir


def _single_run_cost(record, result: dict, output_dir) -> dict | None:
    """What a single run's parameters cost against the loaded obs_data (#159).

    Its own function because the cost-sensitivity path differences exactly this
    (#188): a gradient of a cost computed even slightly differently from the one
    on screen would rank parameters against a number the user cannot see.
    """
    return obs_cost.evaluate(
        record.obs_data.data_items,
        {0: {**result.get("outputs", {}), "time": result.get("time", [])}},
        _funcs_source(record, output_dir),
        obs_data=_obs_data_document(record),
        dt=engine.dt_for(record.model_id),
    )


def _protocol_run_cost(record, result: dict, protocol_info, output_dir) -> dict | None:
    """The same, for a protocol run's per-experiment segments.

    `time` is an operand of any windowed or peak-timing operation, and it is
    returned beside the outputs rather than in them -- so it is folded in here,
    or every such observable goes unscored. Keyed by (experiment, subexperiment)
    where the run kept its segments, which is what a data_item names and what CA
    scores against (#181); the per-experiment traces stay as a fallback for a
    payload without them.
    """
    scored_by = {
        e: {**exp.get("outputs", {}), "time": exp.get("time", [])}
        for e, exp in enumerate(result.get("experiments", []))
    }
    for sub in result.get("subexperiments") or []:
        scored_by[(sub["experiment_idx"], sub["subexperiment_idx"])] = sub.get(
            "outputs", {}
        )
    return obs_cost.evaluate(
        record.obs_data.data_items, scored_by, _funcs_source(record, output_dir),
        obs_data=_obs_data_document(record, protocol_info),
        dt=engine.dt_for(record.model_id),
    )


_STOPPED_MESSAGES = {
    "superseded": "A newer live run replaced this one before it finished.",
    "cancelled": "The live run was cancelled.",
}


def _live_run_stopped(exc: LiveRunStopped) -> HTTPException:
    """409 for a live run stopped on purpose; ``stopped`` says why, so the plots
    can ignore a superseded run and say a cancelled one was cancelled."""
    return HTTPException(
        status_code=409,
        detail={"stopped": exc.reason, "message": _STOPPED_MESSAGES.get(exc.reason, str(exc))},
    )


@app.post("/api/simulate/cancel")
def simulate_cancel(page: str | None = Query(None, max_length=64)) -> dict:
    """Stop the live run in flight (with ``page``, only that page's). A run in the
    simulation worker or an in-process Myokit run can be stopped; ``cancelled`` says
    whether one was."""
    if engine.cancel_live(page=page):
        return {"cancelled": True}
    return {"cancelled": False, "reason": "No stoppable live run is in progress."}


@app.post("/api/simulate")
def simulate(req: SimulateRequest) -> dict:
    record = _get_model(req.model_id)
    _validate_param_keys(req.params)
    # The states, by default -- they are what a model is usually watched by. An
    # external_python model declares no states (it integrates itself), so for one
    # of those the default is its declared output_names instead; without this
    # "just simulate it" would ask for nothing and draw an empty plot.
    outputs = req.outputs or record.meta.odes or record.meta.algebraic
    # Resolved up front rather than beside the cost below: it also decides which
    # copy of an external_python model is the one that runs.
    output_dir = _working_dir_arg(req.config_outputs_dir)
    try:
        # Resolve the path for the backend the *live* run will actually use: the
        # engine falls back when the configured format cannot run in-process
        # (#122), and a model generated for one backend is not readable by
        # another -- a generated .py handed to Myokit fails as invalid XML.
        live_type, live_solver, _fell_back = engine.live_backend()
        model_path = resolve_model_path(
            str(record.path), live_type, model_id=req.model_id, output_dir=output_dir
        )
        result = engine.simulate(
            model_id=req.model_id,
            model_path=model_path,
            params=req.params,
            sim_time=req.sim_time,
            pre_time=req.pre_time,
            outputs=outputs,
            best_effort_outputs=req.best_effort_outputs,
            live=True,
            page=req.page,
        )
    except LiveRunStopped as exc:
        raise _live_run_stopped(exc) from exc
    except SimulationError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - anything else still owes a reason
        raise HTTPException(
            status_code=500, detail=engine.describe_exception(exc)
        ) from exc

    # Per data_item, the operation's series_output (transformed) series so the
    # Output plots overlay matches CA's saved figures (issue #111).
    if record.obs_data is not None:
        result["output_series"] = compute_output_series(
            record.obs_data.data_items,
            {**result.get("outputs", {}), "time": result.get("time", [])},
            _funcs_source(record, output_dir),
        )
        result["cost"] = _single_run_cost(record, result, output_dir)
    return result


@app.post("/api/protocol/run")
def protocol_run(req: ProtocolRunRequest) -> dict:
    record = _get_model(req.model_id)
    _validate_param_keys(req.params)

    protocol_info = req.protocol_info
    if protocol_info is None and record.obs_data is not None:
        protocol_info = record.obs_data.protocol_info
    if protocol_info is None:
        raise HTTPException(
            status_code=422,
            detail="no protocol_info supplied and no obs_data loaded for this model",
        )

    outputs = req.outputs or (record.meta.odes + record.meta.algebraic)
    # Every operand an obs_data item scores on, so the cost is over all of them
    # and not only the ones that happen to be plotted (#159). Asking for a few
    # extra series is cheap; a cost that silently omits half the observables
    # looks like a better fit than it is.
    outputs = _with_obs_operands(outputs, record)
    # See simulate(): also decides which copy of an external_python model runs.
    output_dir = _working_dir_arg(req.config_outputs_dir)
    try:
        live_type, live_solver, _fell_back = engine.live_backend()
        model_path = resolve_model_path(
            str(record.path), live_type, model_id=req.model_id, output_dir=output_dir
        )
        result = engine.run_protocol(
            model_id=req.model_id,
            model_path=model_path,
            protocol_info=protocol_info,
            params=req.params,
            outputs=outputs,
            live=True,
            page=req.page,
        )
    except LiveRunStopped as exc:
        raise _live_run_stopped(exc) from exc
    except SimulationError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - anything else still owes a reason
        # Model compilation, unit conversion and CA-internal failures all land
        # here. Left uncaught they became a bodyless 500, which is how issue
        # #138's "Request failed with status code 500" reached the browser.
        raise HTTPException(
            status_code=500, detail=engine.describe_exception(exc)
        ) from exc

    # Per experiment, the series_output (transformed) series for each data_item
    # scoped to that experiment, keyed by its global data_item index so the
    # frontend can attach it to the matching overlay (issue #111).
    if record.obs_data is not None:
        items = record.obs_data.data_items
        for e, exp in enumerate(result.get("experiments", [])):
            scoped = [
                (idx, it)
                for idx, it in enumerate(items)
                if isinstance(it, dict) and it.get("experiment_idx", 0) == e
            ]
            # `time` beside the outputs, as the cost has it: an operand of every
            # windowed or timing operation
            local = compute_output_series(
                [it for _, it in scoped],
                {**exp.get("outputs", {}), "time": exp.get("time", [])},
                _funcs_source(record, output_dir),
            )
            exp["output_series"] = {scoped[k][0]: v for k, v in local.items()}
        # What these parameters cost against the loaded data (#159). From this
        # run, not another: scoring a slider move must not double the work it
        # already took to draw it.
        result["cost"] = _protocol_run_cost(record, result, protocol_info, output_dir)
    return result


class CostSensitivityRequest(BaseModel):
    model_id: str
    params: dict[str, float] = Field(default_factory=dict)
    # Which parameters to differentiate, in the order the rows should come back.
    # Defaults to every parameter supplied; the client narrows it so a model with
    # thirty sliders does not pay for sixty simulations it did not ask for.
    param_names: list[str] | None = None
    # The slider's [min, max] per parameter. Used only where the parameter sits
    # at exactly 0, which has no scale of its own to step or normalise by.
    bounds: dict[str, list[float]] | None = None
    rel_step: float = cost_sensitivity.DEFAULT_REL_STEP
    # The same run description the displayed run used, so the base cost here is
    # the number the panel is showing rather than one from a different run.
    sim_time: float = 10.0
    pre_time: float = 0.0
    outputs: list[str] | None = None
    protocol_info: dict | None = None
    config_outputs_dir: str = ""
    # Modifier sliders, differenced in θ: [{name, anchor, targets, operation,
    # baselines: {qname: baseline}, affine: {qname: [a, b]}, value: θ, bounds: [θmin, θmax]}]. Their
    # targets are excluded from param_names by the client (and re-excluded by
    # cost_sensitivity.evaluate) -- they are the modifier's to move.
    modifiers: list[dict] | None = None


def _solver_cost_at(record, params: dict, *, model_id, model_path, protocol_info,
                    output_dir, sim_time: float, pre_time: float,
                    outputs: list[str] | None = None) -> dict | None:
    """A solver run at ``params``, scored -- the cost the Output plots show.

    Deliberately the *same* run the run routes make, down to which outputs are
    requested: a superset would score observables the panel's cost does not, and
    anything built on this -- a differenced gradient (#188), a best-fit
    comparison against the emulator (#333) -- would then belong to a different
    number.
    """
    if protocol_info is not None:
        wanted = outputs or (record.meta.odes + record.meta.algebraic)
        result = engine.run_protocol(
            model_id=model_id,
            model_path=model_path,
            protocol_info=protocol_info,
            params=params,
            outputs=_with_obs_operands(wanted, record),
        )
        return _protocol_run_cost(record, result, protocol_info, output_dir)
    result = engine.simulate(
        model_id=model_id,
        model_path=model_path,
        params=params,
        sim_time=sim_time,
        pre_time=pre_time,
        outputs=outputs or record.meta.odes,
    )
    return _single_run_cost(record, result, output_dir)


@app.post("/api/cost_sensitivity")
def cost_sensitivity_route(req: CostSensitivityRequest) -> dict:
    """``d ln(cost)/d ln(p)`` per parameter, about the current slider values (#188).

    Opt-in, and priced accordingly: 2M+1 simulations for M parameters. The runs
    go through the *live* engine and are scored by the same two helpers the
    displayed cost uses, so the gradient is of the cost on screen -- see
    :mod:`cost_sensitivity` for why this differences rather than calling CA's
    analytic ``get_gradient``.
    """
    record = _get_model(req.model_id)
    _validate_param_keys(req.params)
    if record.obs_data is None:
        raise HTTPException(
            status_code=422,
            detail="no obs_data is loaded, so there is no cost to be sensitive to",
        )

    output_dir = _working_dir_arg(req.config_outputs_dir)
    protocol_info = req.protocol_info
    if protocol_info is None:
        protocol_info = record.obs_data.protocol_info

    try:
        live_type, live_solver, _fell_back = engine.live_backend()
        model_path = resolve_model_path(
            str(record.path), live_type, model_id=req.model_id, output_dir=output_dir
        )
    except Exception as exc:  # noqa: BLE001 - a model that cannot be resolved owes a reason
        raise HTTPException(
            status_code=500, detail=engine.describe_exception(exc)
        ) from exc

    # Deliberately the *same* run each endpoint above makes, down to which
    # outputs are requested: a superset would score observables the panel's cost
    # does not, and the gradient would then belong to a different number.
    def cost_at(params: dict) -> dict | None:
        return _solver_cost_at(
            record, params,
            model_id=req.model_id,
            model_path=model_path,
            protocol_info=protocol_info,
            output_dir=output_dir,
            sim_time=req.sim_time,
            pre_time=req.pre_time,
            outputs=req.outputs,
        )

    # The sensitivity solve first: enabling FSA/AD makes the forward solve carry
    # its own derivatives, so one run gives the cost and dJ/dp together -- about
    # ten times cheaper than 2M+1 differenced solves, and resolvable where
    # differencing is not (a parameter the cost barely depends on comes back with
    # an arbitrary sign from a difference quotient; see cost_gradient).
    try:
        return cost_gradient.evaluate(
            req.params,
            model_path=model_path,
            model_type=live_type,
            # The chosen solver must ride along: solver_info alone has no
            # `solver` key, and CA then falls through to its OpenCOR helper --
            # which is None here, and which this project must never use.
            solver_info={**engine.solver_info_for(record.model_id), "solver": live_solver},
            dt=engine.dt_for(record.model_id),
            obs_data=_obs_data_document(record, protocol_info),
            sim_time=req.sim_time,
            pre_time=req.pre_time,
            param_names=req.param_names,
            bounds=req.bounds,
            output_dir=_funcs_source(record, output_dir),
            modifiers=req.modifiers,
        )
    except cost_gradient.GradientUnavailable as exc:
        # Not an error: differencing works on every backend the sliders work on.
        # The reason travels with the result so the panel can say which it used,
        # and is logged because a fallback that is really *our* bug reads exactly
        # like a backend that cannot do it -- which is how a list/dict mix-up in
        # the bounds silently differenced every request that carried them.
        fallback_reason = str(exc)
        print(f"[cost_sensitivity] no analytic gradient, differencing instead: "
              f"{fallback_reason}", flush=True)

    try:
        result = cost_sensitivity.evaluate(
            req.params,
            cost_at,
            param_names=req.param_names,
            bounds=req.bounds,
            rel_step=req.rel_step,
            modifiers=req.modifiers,
        )
        result["analytic"] = False
        result["fallback_reason"] = fallback_reason
        return result
    except SimulationError as exc:
        # Only the *base* run reaches here: a perturbed one that fails is that
        # parameter's reason, not the whole request's failure.
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - anything else still owes a reason
        raise HTTPException(
            status_code=500, detail=engine.describe_exception(exc)
        ) from exc


class CostAtParamsRequest(BaseModel):
    model_id: str
    # Physical model values, the way the sliders hand them to a run.
    params: dict[str, float] = Field(default_factory=dict)
    # The same point written as theta -- one value per params_for_id row, at a
    # modifier's anchor rather than its expansion (#208). The emulator was
    # trained on theta and must be given theta; `params` alone would feed a
    # modifier's expanded value to a surrogate that has never seen one. Absent
    # means "they are the same", which is true of a study with no modifiers.
    analysis_params: dict[str, float] | None = None
    sim_time: float = 10.0
    pre_time: float = 0.0
    outputs: list[str] | None = None
    protocol_info: dict | None = None
    config_outputs_dir: str | None = None
    # Which trained emulator to score with, when the study holds several. Ignored
    # unless it names one of them; absent means the default.
    emulator_dir: str | None = None


@app.post("/api/cost_at_params")
def cost_at_params(req: CostAtParamsRequest) -> dict:
    """One parameter set, scored twice: by the model and by the emulator (#333).

    The question this answers is the calibration one -- a fit found on the
    surrogate reports a cost and per-observable errors that describe the
    *emulator's* features, and there was no way to see what the model says at the
    same parameters. Both sides come back from a single request so that they are
    unarguably the same point: one ``params`` in, one theta derived from it, no
    opportunity for the two to be asked at different slider values.

    Both are scored through the one CA-backed path (``obs_cost``), so the
    difference between them is the surrogate's error and nothing else. The
    emulator side is absent -- never an error -- when there is no bundle, when it
    cannot be loaded, or when its features cannot be matched to the obs_data.
    """
    record = _get_model(req.model_id)
    _validate_param_keys(req.params)
    if record.obs_data is None:
        raise HTTPException(
            status_code=422,
            detail="no obs_data is loaded, so there is nothing to score against",
        )

    output_dir = _working_dir_arg(req.config_outputs_dir)
    protocol_info = req.protocol_info
    if protocol_info is None:
        protocol_info = record.obs_data.protocol_info

    try:
        live_type, _live_solver, _fell_back = engine.live_backend()
        model_path = resolve_model_path(
            str(record.path), live_type, model_id=req.model_id, output_dir=output_dir
        )
        cost = _solver_cost_at(
            record, req.params,
            model_id=req.model_id,
            model_path=model_path,
            protocol_info=protocol_info,
            output_dir=output_dir,
            sim_time=req.sim_time,
            pre_time=req.pre_time,
            outputs=req.outputs,
        )
    except SimulationError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - anything else still owes a reason
        raise HTTPException(
            status_code=500, detail=engine.describe_exception(exc)
        ) from exc

    return {
        "cost": cost,
        "emulator_cost": _emulator_cost_at(
            record,
            req.model_id,
            req.analysis_params if req.analysis_params is not None else req.params,
            req.config_outputs_dir,
            output_dir,
            protocol_info,
            emulator_dir=req.emulator_dir,
        ),
    }


def _emulator_cost_at(record, model_id: str, params: dict, config_outputs_dir,
                      output_dir, protocol_info=None, emulator_dir=None) -> dict | None:
    """The emulator's cost at ``params``, or None if it cannot answer.

    Every reason it might not -- no bundle, a bundle trained on a different
    parameter set, no autoemulate in the configured interpreter -- is a silence
    rather than a failure: the solver's cost is still correct and complete, and
    an error banner over a missing second opinion would be worse than not
    offering one.
    """
    try:
        emu_dir = _emulator_dir_for(model_id, {
            "config_outputs_dir": config_outputs_dir or "",
            "emulator_dir": emulator_dir or "",
        })
        metadata = ca_run_history.emulator_metadata(emu_dir)
        if metadata is None:
            return None
        theta = _emulator_theta(model_id, params, metadata)
        prediction = engine.emulator_predict(emu_dir, theta)
    except Exception:  # noqa: BLE001 - an emulator that cannot answer says nothing
        return None
    # This caller wants the cost alone: the Analysis toggle's legend says which source
    # is displayed, so an absent emulator cost there means "no emulator side to show"
    # rather than a state needing explanation.
    return _emulator_feature_cost(record, prediction, output_dir, protocol_info)[0]


@app.post("/api/obs_data/upload")
async def upload_obs_data(
    request: Request,
    model_id: str | None = Query(default=None),
    # Set by the editor's Save (#215): the dated copy is written where the study
    # lives instead of being handed to the browser as a download. Absent for a
    # plain file upload, which has a file on disk already.
    output_dir: str | None = Query(default=None),
    filename: str | None = Query(default=None),
    # Also the editor's: in a workflow step's tab the save is the step's (#695).
    for_step: bool = Query(default=False),
) -> dict:
    ctype = request.headers.get("content-type", "")
    if ctype.startswith("multipart/form-data"):
        form = await request.form()
        upload = form.get("file")
        model_id = form.get("model_id", model_id)
        if upload is None:
            raise HTTPException(status_code=422, detail="no file provided")
        raw = await upload.read()
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=422, detail=f"invalid JSON: {exc}") from exc
    else:
        try:
            obj = await request.json()
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=422, detail=f"invalid JSON: {exc}") from exc
        if isinstance(obj, dict) and "obs_data" in obj and "protocol_info" not in obj:
            model_id = obj.get("model_id", model_id)
            obj = obj["obs_data"]

    try:
        parsed = parse_obs_data(obj)
    except ObsDataError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if model_id and model_id in _models:
        _models[model_id].obs_data = parsed
        if output_dir:
            _models[model_id].working_dir = _working_dir_arg(output_dir)
        saved = _save_to_step(_models[model_id], "obs_data",
                              json.dumps(obj, indent=1)) if for_step else None
        if saved:
            return {"model_id": model_id, **_obs_data_reply(parsed), **_step_saved(saved)}
        _models[model_id].obs_path = _write_study_file(
            _models[model_id], "_obs_data.json", json.dumps(obj).encode("utf-8"))
        note = _drop_note(_models[model_id], "obs_data", _models[model_id].obs_path)
    else:
        note = {}

    saved_path = _save_edited_copy(
        output_dir, filename, json.dumps(obj, indent=1).encode("utf-8"), "obs_data"
    )

    return {
        "model_id": model_id,
        # Where Save put the dated copy, so the panel can say it (#215).
        "saved_path": saved_path,
        **_obs_data_reply(parsed),
        **note,
    }


def _step_saved(path: Path) -> dict:
    """What a save to a step's own file (:func:`_save_to_step`) adds to an upload's reply."""
    return {"saved_path": str(path), "filename": path.name}


def _obs_data_reply(parsed: ObsData) -> dict:
    """An uploaded obs_data, as the page shows it."""
    return {
        # What could not be checked, or is written in a vocabulary on its way
        # out. The document loaded; these are the things a silent load hid.
        "warnings": parsed.warnings,
        **parsed.summary(),
        "data_items": parsed.data_items,
        "prediction_items": parsed.prediction_items,
        # protocol_info lets the frontend plot the controlled (params_to_change)
        # inputs per experiment.
        "protocol_info": parsed.protocol_info,
    }


@app.get("/api/obs_data/document")
def obs_data_document(model_id: str) -> dict:
    """The study's obs_data as its file holds it (``document``, null when it has none):
    every key, for the obs_data editor to edit and write back whole."""
    record = _get_model(model_id)
    if record.obs_path is None or not record.obs_path.is_file():
        return {"document": None}
    try:
        return {"document": json.loads(record.obs_path.read_text(encoding="utf-8"))}
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=f"cannot read the study's obs_data: {exc}") from exc


@app.get("/api/obs_data/options")
def obs_data_options(refresh: bool = False, output_dir: str = "") -> dict:
    """Operation (obs_funcs) and cost_type (cost_func) names from circulatory_autogen.

    Drives the obs_data editor's dropdowns; degrades to a small built-in set when
    CA can't be introspected. ``output_dir`` locates the user's custom funcs so
    they appear in the lists.
    """
    return get_obs_data_options(refresh=refresh, output_dir=_working_dir_arg(output_dir))


# --- Add from dataset: build obs_data from raw recordings -------------------
# Seven thin routes over `obs_extract`, which is a package rather than a module so
# it can be lifted into its own repository. Each body parses, delegates and maps
# ObsExtractError to a 422; keeping them this thin is what keeps the directory
# movable. There is no APIRouter in this codebase and six endpoints is not the
# reason to introduce one.


class ObsExtractScanRequest(BaseModel):
    root: str
    recurse: bool = True
    suffixes: list[str] | None = None
    exclude: list[str] = []
    #: Per case_name reader settings from a config being re-scanned, so a .npy
    #: whose sample rate the user supplied stays readable across a rescan.
    reader_opts: dict = {}
    #: When given, the scan also suggests a model binding from its variables.
    model_id: str = ""


class ObsExtractConfigRequest(BaseModel):
    config: dict
    output_dir: str = ""
    filename: str = "obs_extraction_config.json"


class ObsExtractPreviewRequest(BaseModel):
    config: dict
    case_name: str


class ObsExtractRunRequest(BaseModel):
    config: dict
    output_dir: str = ""
    model_id: str = ""


def _obs_extract_dir(output_dir: str) -> str:
    """Where this extraction's artefacts go.

    The working dir the user already chose, falling back to the config dir
    the way ``_save_edited_copy`` does -- so a Save never silently loses work
    because no directory was set.
    """
    base = _working_dir_arg(output_dir) or str(settings_store.config_dir())
    return base


@app.get("/api/obs_extract/formats")
def obs_extract_formats() -> dict:
    """Which recording formats this install can read, and what is missing."""
    return {"formats": obs_extract.available_formats()}


@app.post("/api/obs_extract/scan")
def obs_extract_scan(req: ObsExtractScanRequest) -> dict:
    """Discover recordings under a directory, grouped and probed.

    In-request rather than a job: the probe reads headers only, and the full
    488-file reference corpus scans in a few seconds.
    """
    try:
        found = obs_extract.discover(
            req.root, recurse=req.recurse,
            suffixes=tuple(req.suffixes or obs_extract.SUPPORTED_SUFFIXES),
            exclude=tuple(req.exclude), reader_opts=req.reader_opts)
    except obs_extract.ObsExtractError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if req.model_id:
        record = _get_model(req.model_id)
        meta = record.meta
        variables = {
            "params": meta.params, "odes": meta.odes, "algebraic": meta.algebraic,
            "all_names": meta.all_names, "aliases": meta.aliases, "units": meta.units,
        }
        found["suggested_binding"] = obs_extract.suggested_binding(variables).to_config()
        channels = sorted({c["name"] for d in found["datasets"] for c in d.get("channels") or ()})
        found["suggested_channels"] = obs_extract.suggest_channels(variables, channels)
    return found


@app.get("/api/obs_extract/config")
def obs_extract_load_config(path: str) -> dict:
    """Read a saved extraction config.

    The one place a client-supplied path is read here. Same posture as
    ``/api/fs/list``, which is already a localhost filesystem tool: the suffix is
    checked so a mis-click cannot try to parse an arbitrary file as JSON.
    """
    if not str(path).lower().endswith(".json"):
        raise HTTPException(status_code=422,
                            detail="an extraction config must be a .json file")
    try:
        return {"config": obs_extract.config.load(path), "path": path}
    except obs_extract.ObsExtractError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/obs_extract/config")
def obs_extract_save_config(req: ObsExtractConfigRequest) -> dict:
    """Save the decisions, so the afternoon spent making them happens once."""
    name = os.path.basename(req.filename or "obs_extraction_config.json")
    directory = _working_dir_arg(req.output_dir)
    # An input of the study: stored with the others as a version of its own (the config
    # dir when there is no working dir).
    try:
        if not directory:
            path = os.path.join(_obs_extract_dir(req.output_dir), name)
            obs_extract.config.save(req.config, path)
            return {"path": path}
        with tempfile.TemporaryDirectory() as scratch:
            path = os.path.join(scratch, name)
            obs_extract.config.save(req.config, path)
            return {"path": str(working_dir.store(directory, "obs_extraction", path))}
    except obs_extract.ObsExtractError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/obs_extract/preview")
def obs_extract_preview(req: ObsExtractPreviewRequest) -> dict:
    """One recording as the config would extract it: a PNG, the window, the ranges."""
    try:
        return obs_extract.preview(req.config, req.case_name)
    except obs_extract.ObsExtractError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/obs_extract/run")
def obs_extract_run(req: ObsExtractRunRequest) -> dict:
    """Start an extraction. The per-sweep log is the product, so this is a job."""
    variables = None
    if req.model_id:
        meta = _get_model(req.model_id).meta
        variables = {"params": meta.params, "odes": meta.odes,
                     "algebraic": meta.algebraic, "all_names": meta.all_names,
                     "aliases": meta.aliases, "units": meta.units,
                     "initial_values": meta.initial_values}
    output_dir = _obs_extract_dir(req.output_dir)
    try:
        job_id = obs_extract_jobs.start(
            req.config,
            operation_funcs=get_operation_funcs(_working_dir_arg(req.output_dir)),
            variables=variables, output_dir=output_dir,
            cuflynx_version=__version__)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except obs_extract.ObsExtractError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"job_id": job_id, "output_dir": output_dir}


@app.get("/api/obs_extract/{job_id}/status")
def obs_extract_status(job_id: str, offset: int = 0) -> dict:
    status = obs_extract_jobs.status(job_id, offset)
    if status is None:
        raise HTTPException(status_code=404, detail="extraction job not found")
    return status


@app.post("/api/obs_extract/{job_id}/cancel")
def obs_extract_cancel(job_id: str) -> dict:
    if not obs_extract_jobs.cancel(job_id):
        raise HTTPException(status_code=404, detail="extraction job not found")
    return {"cancelled": True}


class UserFuncRequest(BaseModel):
    # The func being edited, or "" for a new one. NOT the name it is saved under:
    # that comes from the `def` in `source`, so the name is entered in one place.
    # Sent so that renaming the `def` renames the func instead of leaving the old
    # one behind as a stale copy.
    name: str = ""
    source: str
    # The user's working dir (config_outputs_dir); funcs are stored there so
    # they travel with the run outputs. Empty falls back to the config dir.
    output_dir: str = ""


def _working_dir_arg(output_dir: str | None) -> str | None:
    """Normalise a client-supplied output dir for user-func storage: '' -> None
    (config-dir fallback), and require an absolute path when given."""
    d = (output_dir or "").strip()
    if d and not os.path.isabs(d):
        raise HTTPException(status_code=422, detail="working_dir must be an absolute path")
    return d or None


def _model_dir(base_dir: str | None) -> str | None:
    """A new scratch folder (in the uploads dir) to write a model's own files into, before
    :func:`_keep_model_files` stores them in the working dir. ``None`` when there is no
    working dir to keep them in."""
    if not base_dir:
        return None
    scratch = UPLOAD_DIR / "generated_models" / uuid.uuid4().hex
    scratch.mkdir(parents=True, exist_ok=True)
    return str(scratch)


def _keep_model_files(base_dir: str | None, file_prefix: str | None, scratch: str | None,
                      saved: str | None) -> str | None:
    """Store the files written into ``scratch`` (:func:`_model_dir`) -- conversions (Myokit,
    EasyML) or PhLynx's editor state for the model -- as one version in
    ``<W>/inputs/generated_models/<prefix>/<stamp>/``; where ``saved`` (one of them) is
    now. Inputs of the study, beside the rest of its inputs."""
    if not (base_dir and scratch and saved and any(Path(scratch).iterdir())):
        return saved
    kept = working_dir.store(base_dir, f"generated_models/{file_prefix or 'model'}", scratch,
                             os.path.relpath(saved, scratch))
    shutil.rmtree(scratch, ignore_errors=True)
    return str(kept)


def _conversion_dir(output_dir: str | None) -> str | None:
    """Where a model converted at import (.mmt, EasyML) is written: :func:`_model_dir`."""
    return _model_dir(_working_dir_arg(output_dir or ""))


def _keep_conversion(output_dir: str | None, filename: str, scratch: str | None,
                     saved: str | None) -> str | None:
    """:func:`_keep_model_files` for a conversion of ``filename``, kept under its stem."""
    return _keep_model_files(_working_dir_arg(output_dir or ""),
                             _display_stem(Path(str(filename or "")).stem, "model"),
                             scratch, saved)


def _obs_input_dir(output_dir: str | None) -> str | None:
    """The working dir an obs_data derived from a model's protocol is stored in
    (``inputs/obs_data/<stamp>/``), or None."""
    return _working_dir_arg(output_dir or "")


def _workflow_input_dir(fallback_id: str) -> Path:
    """A folder of the uploads dir to write a workflow brought in with a study into."""
    return UPLOAD_DIR / "workflows" / fallback_id


def _keep_workflow(directory: str | None, name: str, path: Path) -> Path:
    """The workflow file ``path`` (written into :func:`_workflow_input_dir`), stored with
    the files beside it as a version in ``<W>/inputs/workflows/<name>/<stamp>/`` when
    there is a working dir; the path to open."""
    if not directory:
        return path
    return working_dir.store(directory, f"workflows/{name}", path.parent, path.name)


def _save_edited_copy(output_dir: str | None, filename: str | None, data: bytes,
                      kind: str) -> str | None:
    """Write the dated copy of a config file the user just saved in an editor.

    The obs_data and params_for_id editors used to hand this file to the browser
    as a download; issue #215 makes Save write it where the study lives instead.
    Stored in the working dir as a version of ``kind`` (``working_dir.store``: a new
    dated folder under ``inputs/<kind>/`` for a new content, the earlier versions left
    as they are), or written to the app's own config dir when there is no working dir --
    Save must never silently lose an edit because no directory was chosen, so there is
    a fallback rather than a refusal.

    Only the *basename* is taken from the client: the editors name the file
    (``<stem>_<yymmdd>.json``) but they do not choose where it goes, and a
    filename carrying ``..`` must not be able to walk out of the directory. A working dir
    keeping one copy per input (#676) drops the date suffixes, so a save overwrites the
    input's one copy rather than adding another (#605).
    """
    if not filename:
        return None
    directory = _working_dir_arg(output_dir)
    target = Path(directory or settings_store.config_dir())
    try:
        if directory:
            name = Path(filename).name
            if working_dir.one_copy(directory):
                name = working_dir.undated_name(name)
            target = working_dir.store(directory, kind, data, name)
        else:
            target = target / Path(filename).name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    except OSError as exc:
        raise _fs_error(
            exc, "save the edited file to", target if directory else target.parent,
            user_dir=bool(output_dir)
        ) from exc
    return str(target)


# One trio of routes per user-func kind: list, save, delete. CUFLynx saves the
# func to an external file under the user's working dir and points CA at it
# via that kind's config key (issue #104 rework; CA #303, CA #383), instead of
# writing into CA's tracked tree.
#
# Registered from `user_funcs.KINDS` rather than written out three times. The
# bodies differed only by a kind string, so the third copy (modifiers) was the
# point at which "one more near-identical block" stopped being cheaper than the
# loop. The paths are still literal, so the URLs are exactly what they were --
# a `{kind}` path parameter would have changed them.
def _register_user_func_routes(kind: str, label: str) -> None:
    def list_funcs(output_dir: str = "") -> dict:
        return read_user_funcs(kind, _working_dir_arg(output_dir))

    def save_func(req: UserFuncRequest) -> dict:
        try:
            return save_user_func(
                kind, req.name, req.source, _working_dir_arg(req.output_dir)
            )
        except UserFuncError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    def delete_func(name: str, output_dir: str = "") -> dict:
        try:
            return delete_user_func(kind, name, _working_dir_arg(output_dir))
        except UserFuncError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    # Named and documented per kind, so /docs reads as it did when these were
    # three hand-written trios.
    list_funcs.__name__ = f"list_{kind}_funcs"
    list_funcs.__doc__ = f"User-authored {label} + the editor templates."
    save_func.__name__ = f"save_{kind}_func"
    save_func.__doc__ = (
        f"Create or update a user {kind} func; then it appears in the options "
        f"list. Named by the ``def`` in ``source``; ``req.name`` is only the "
        f"entry being edited."
    )
    delete_func.__name__ = f"delete_{kind}_func"
    delete_func.__doc__ = f"Remove a user {kind} func."

    app.get(f"/api/{kind}_funcs")(list_funcs)
    app.post(f"/api/{kind}_funcs")(save_func)
    app.delete(f"/api/{kind}_funcs/{{name}}")(delete_func)


for _kind, _label in (
    ("operation", "observable operations (issue #58)"),
    ("cost", "cost functions (issue #104)"),
    # The third kind, and the one a params_for_id refers to rather than an
    # obs_data: a modifier maps the calibrated theta to each parameter it
    # governs (CA #383).
    ("modifier", "parameter modifiers (CA #383)"),
):
    # user_funcs also carries a *module* kind (an external_python model's solver
    # class), which travels with a study like a func but is not one: it has no
    # list of top-level defs to list, validate or template. FUNC_KINDS is the
    # editor's own list, so a module kind can never acquire these routes.
    assert _kind in FUNC_KINDS, f"{_kind} is not an editable func kind"
    _register_user_func_routes(_kind, _label)


class SaveParamsRequest(BaseModel):
    values: dict[str, float]  # {qname: value} — the current slider values
    order: list[str] = Field(default_factory=list)  # qname order for the npy array
    filename: str = "manual_params.npy"
    output_dir: str = ""  # where to save; empty -> the uploads dir
    # The traces those values produced, saved under the same prefix so the run
    # can be overlaid later without re-running it (#126). Omitted -> params only.
    result: dict | None = None


class LoadParamsRequest(BaseModel):
    path: str
    order: list[str] = Field(default_factory=list)  # current qnames, to name npy values


@app.post("/api/params/save")
def save_params(req: SaveParamsRequest) -> dict:
    """Save the current slider values to a named file (issue #106). Format follows
    the extension: ``.csv`` -> CSV, else numpy ``.npy`` (default). Saved under
    ``<working dir>/saved_params/``, falling back to the uploads dir."""
    directory = _working_dir_arg(req.output_dir)
    out_dir = str(working_dir.saved_params_dir(directory)) if directory else str(UPLOAD_DIR)
    try:
        path = save_param_values(req.values, req.order, out_dir, req.filename)
    except ParamIOError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"could not write file: {exc}") from exc

    # The traces alongside the values, under the same prefix (#126). Saving the
    # parameters is the user's action; the outputs riding along must not be able
    # to fail it, so a write error here is reported without losing the params.
    outputs_path = None
    outputs_error = None
    if req.result:
        try:
            outputs_path = saved_runs.save_run(path, req.values, req.result)
        except OSError as exc:
            outputs_error = _fs_error_detail(exc, "write the saved outputs to", Path(path))
    return {"path": path, "outputs_path": outputs_path, "outputs_error": outputs_error}


@app.get("/api/runs")
def list_saved_runs(dir: str | None = Query(default=None)) -> dict:
    """Saved runs in a working dir, for the "show saved" list (#126).

    Metadata only — the traces are fetched per run when one is shown.
    """
    directory = _working_dir_arg(dir or "")
    if not directory:
        return {"dir": str(UPLOAD_DIR), "runs": saved_runs.list_runs(str(UPLOAD_DIR))}
    # saved_params/, and the top level where an older folder kept them.
    base = str(working_dir.saved_params_dir(directory))
    runs = saved_runs.list_runs(base) if os.path.isdir(base) else []
    runs += saved_runs.list_runs(directory)
    return {"dir": base, "runs": runs}


@app.get("/api/working-dir/load")
def load_outputs_directory(
    dir: str = Query(...),
    file_prefix: str | None = Query(default=None),
    obs_path: str | None = Query(default=None),
    run_dir: str | None = Query(default=None),
    workflow_file: str | None = Query(default=None, alias="workflow"),
) -> dict:
    """Everything a finished run left in a working dir (#255, #256).

    ``workflow``: which of the folder's workflows to open (and remember there). A folder
    with several and none named opens none of them: ``study_workflow`` lists them as
    ``choices`` (``chosen``: the one opened there last, else the latest) for the user to
    pick, and the pick is loaded with ``workflow``.

    The panels are filled by job polls, so today they only fill for a run
    started in this session -- a run produced by cuflynx-param-id, by a
    generated run_pipeline.py, or by this app yesterday, is invisible even
    though every file is there.

    Tolerant on purpose: a folder with a calibration and no UQ is a perfectly
    ordinary folder, so what could not be read is returned in ``missing`` rather
    than raising, and ``found`` says which panels have something to show.
    """
    choices = study_workflow.list_workflows(dir)
    asked = os.path.abspath(workflow_file) if workflow_file else None
    if asked not in {w["path"] for w in choices}:
        asked = None
    if asked:
        study_workflow.remember_workflow(dir, asked)
    found = load_outputs.load_outputs(dir, file_prefix, obs_path, run_dir)
    # A calibration workflow run (CA wrote the workflow it ran beside its steps):
    # say so, so the directory can be reopened as the workflow rather than as one
    # study it does not directly contain.
    found["workflow_run"] = os.path.isfile(
        os.path.join(dir, workflow_manager.WORKFLOW_FILE_NAME))
    # The working dir's study workflow (every run made from the panels, as steps) opens in
    # the Workflow tab, whose step tabs load each run's results.
    study_path = study_workflow.workflow_path(dir)
    if len(choices) > 1 and not asked:
        found["study_workflow"] = {
            "path": study_path, "chosen": study_path,
            "choices": [{key: w[key] for key in ("path", "name", "steps")} for w in choices]}
    elif os.path.isfile(study_path):
        found["study_workflow"] = {"path": study_path}
        if not workflow.busy and (study_path in (workflow.path, asked)
                                  or not _stays_open_in(dir)):
            try:
                _open_workflow_file(study_path, dir)
                found["study_workflow"]["opened"] = True
            except HTTPException as exc:
                found.setdefault("warnings", []).append(
                    f"the study workflow {study_path} was not opened: {exc.detail}")
    return found


class StudyManifestRequest(BaseModel):
    #: The dropped ``*_cuflynx_study.json``: its parsed JSON, or its text.
    content: dict | str
    #: Where it is on disk, when the shell knows (a desktop drop or a picked file). A
    #: browser drop carries only the contents, and the manifest's own ``study_dir`` is
    #: what says where the study is then.
    path: str | None = None
    #: The current working dir, opened when the manifest records no ``study_dir`` and this
    #: folder holds it.
    working_dir: str | None = None


@app.post("/api/working-dir/manifest")
def open_study_manifest(req: StudyManifestRequest) -> dict:
    """Which working dir a dropped study manifest opens.

    circulatory_autogen writes ``<study>_cuflynx_study.json`` into a study's
    ``param_id_output_dir`` and records every analysis in it, so the file is the handle
    a user has on a study run from a script. The frontend sets the working dir to
    the answer and reloads it, which is the path a picked directory already takes -- so
    a dropped manifest and a picked folder cannot open a study differently.
    """
    raw = req.content
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=f"not JSON: {exc}") from exc
    try:
        return study_manifest.study_location(raw, req.path, "the dropped study manifest",
                                             _working_dir_arg(req.working_dir))
    except study_manifest.ManifestError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


#: Where a dropped working-dir zip waits until the user says where to extract it.
WORKING_DIR_ZIPS = UPLOAD_DIR / "working_dir_zips"


def _staged_zip(token: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{32}", token or ""):
        raise HTTPException(status_code=422, detail="not a staged zip")
    path = WORKING_DIR_ZIPS / f"{token}.zip"
    if not path.is_file():
        raise HTTPException(status_code=404,
                            detail="The dropped zip is no longer staged: drop it again.")
    return path


def _documents_dir() -> Path:
    documents = Path.home() / "Documents"
    return documents if documents.is_dir() else Path.home()


@app.post("/api/working-dir/zip")
async def inspect_working_dir_zip(
    file: UploadFile = File(...),
    zip_path: str | None = Query(default=None),
) -> dict:
    """What a dropped .zip is: a zipped working dir, or an OMEX.

    A working dir (a ``*_cuflynx_study.json`` at its root or one folder down) is staged
    until :func:`extract_working_dir_zip` is told where to put it, and the answer proposes
    a folder named after the study: beside the zip when ``zip_path`` (where the desktop
    shell says the zip is) is given, else in the user's documents dir. An OMEX, or a plain
    zip of a model's files (a modular model's folder), answers ``{"kind": "omex"}`` and is
    loaded through ``/api/omex/upload`` like any archive.
    A member that would land outside the folder (``..``, an absolute path, a link) is a
    422 and nothing is staged.
    """
    blob = await file.read()
    try:
        with zipfile.ZipFile(io.BytesIO(blob)) as zf:
            found = study_manifest.zip_study(zf)
    except zipfile.BadZipFile as exc:
        raise HTTPException(status_code=422, detail=f"not a zip: {exc}") from exc
    except study_manifest.ManifestError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if found is None:
        raise HTTPException(
            status_code=422,
            detail="This zip holds no study: a zipped working dir has a "
                   "<study>_cuflynx_study.json at its top, an OMEX a manifest.xml, and "
                   "a zipped model folder a .cellml, .mmt or .model file.")
    if found["kind"] == "omex":
        return {"kind": "omex"}
    filename = os.path.basename(file.filename or "study.zip")
    name = study_manifest.zip_study_name(found, os.path.splitext(filename)[0])
    beside = Path(zip_path).expanduser().parent if zip_path else None
    parent = beside if beside is not None and beside.is_dir() else _documents_dir()
    token = uuid.uuid4().hex
    WORKING_DIR_ZIPS.mkdir(parents=True, exist_ok=True)
    (WORKING_DIR_ZIPS / f"{token}.zip").write_bytes(blob)
    return {
        "kind": "working_dir",
        "token": token,
        "study_name": name,
        "default_dir": study_manifest.free_folder(str(parent), name),
    }


class ExtractWorkingDirZipRequest(BaseModel):
    #: What ``/api/working-dir/zip`` answered for the dropped zip.
    token: str
    #: The folder to extract into: created when missing.
    dest: str
    #: Extract into a folder that already holds files. Without it that is a 409.
    overwrite: bool = False


@app.post("/api/working-dir/zip/extract")
def extract_working_dir_zip(req: ExtractWorkingDirZipRequest) -> dict:
    """Extract a staged working-dir zip into ``dest`` and say which working dir it opens.

    Answers what ``/api/working-dir/manifest`` answers for the extracted manifest
    (``{"dir", "study_name", "file_prefix", "warnings"}``, the warnings naming outputs the
    study wrote outside its working dir, which the zip cannot carry), so the app sets the
    working dir and reloads it the way a dropped manifest does. A ``dest`` that is a file, or a
    folder holding files without ``overwrite``, is a 409.
    """
    staged = _staged_zip(req.token)
    dest = Path((req.dest or "").strip()).expanduser()
    if not str(dest).strip() or not dest.is_absolute():
        raise HTTPException(status_code=422, detail="Extract into an absolute folder path.")
    if dest.is_file():
        raise HTTPException(status_code=409, detail=f"{dest} is a file, not a folder.")
    if study_manifest.is_nonempty_dir(dest) and not req.overwrite:
        raise HTTPException(
            status_code=409,
            detail=f"{dest} already holds files: extracting there can overwrite them.")
    try:
        with zipfile.ZipFile(staged) as zf:
            found = study_manifest.zip_study(zf)
            if not found or found["kind"] != "working_dir":
                raise HTTPException(status_code=422, detail="The staged zip holds no working dir.")
            dest.mkdir(parents=True, exist_ok=True)
            directory = study_manifest.extract_study_zip(zf, found, dest)
    except study_manifest.ManifestError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except OSError as exc:
        raise _fs_error(exc, "extract the zip into", dest, user_dir=True) from exc
    staged.unlink(missing_ok=True)
    # The manifest's place under the working dir: at its top, or in a study workflow's run.
    manifest = os.path.join(directory, found["manifest"][len(found["root"]):])
    try:
        opened = study_manifest.study_location(found["raw"], manifest, found["manifest"])
    except study_manifest.ManifestError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return opened


class OpenStudyRequest(BaseModel):
    #: The working dir the user picked, the same one `/api/working-dir/load` reads.
    dir: str
    #: Which run's snapshots to open, when the directory holds several. Omitted
    #: takes the one `/api/working-dir/load` chose.
    run_dir: str | None = None
    #: The loaded model's name, when there is one, for resolving `<prefix>_calibrated`.
    file_prefix: str | None = None


def _adopt_study_solver_info(solver_info, source: str = "this study") -> list[str]:
    """Apply a study's recorded solver settings to the engine. Returns what to report.

    Thin wrapper over :func:`_adopt_solver_settings` for callers that only want the
    notes (a run directory's manifest).
    """
    return _adopt_solver_settings(solver_info, source)[0]


def _adopt_solver_settings(solver_info, source: str = "this study") -> tuple[list[str], dict | None]:
    """Apply recorded solver settings to the engine: ``(notes, adopted)``.

    Same shape, and the same handling, as the ``solver_info`` in a saved config: ``dt`` is
    folded in beside the solver's own keys and popped out here. A key the (resulting)
    solver cannot honour -- ``MaximumNumberOfSteps`` under ``CVODE_myokit`` -- is
    **dropped with a note**, never rejected: a study written by a newer pipeline, or for
    another backend, must not stop an older app from opening it at all. A solver this
    model format does not offer (OpenCOR's, which CUFLynx never surfaces) is likewise
    kept out and said so.

    Persisted exactly as a Settings change is -- the env the runners inherit, the saved
    settings, and ``engine.reset()`` so no cached helper keeps the old step -- because
    an adopted setting the next launch forgot, or the live plot ignored, would be a
    setting the user was told about and did not get.

    Reported rather than applied quietly. Adopting dt = 1e-4 where the app was at 0.01
    makes every subsequent simulation a hundred times slower, and a user watching that
    happen deserves the reason. ``adopted`` is ``{"solver", "solver_info", "dt",
    "source", "ignored"}`` -- what the engine now runs with -- or None when there was
    nothing to adopt.
    """
    if not isinstance(solver_info, dict) or not solver_info:
        return [], None
    notes, si, changed = [], dict(solver_info), False
    if "dt" in si:
        try:
            new_dt = float(si.pop("dt"))
        except (TypeError, ValueError):
            new_dt = None
        if new_dt and new_dt > 0 and new_dt != engine.dt:
            effect = ("At the finer step simulations will be slower." if new_dt < engine.dt
                      else "At the coarser step the output grid misses the fast parts of a trace.")
            notes.append(
                f"Solver dt set to {new_dt:g} s (was {engine.dt:g} s), as {source} "
                f"specifies. {effect}"
            )
            engine.dt = new_dt
            changed = True
    solver = si.pop("solver", None)
    si.pop("method", None)          # CA's own spelling of the solver; not a solver_info key here
    si.pop("model_type", None)      # the model's format is the model's, not the study's to set
    if isinstance(solver, str) and solver and solver != engine.solver:
        try:
            valid = get_solver_options()["solvers_by_format"].get(engine.model_type)
        except Exception:  # noqa: BLE001 - no schema: nothing to check against
            valid = None
        if valid is not None and solver not in valid:
            notes.append(
                f"Solver {solver} from {source} is not available for {engine.model_type} "
                f"models here; kept {engine.solver}."
            )
        else:
            notes.append(f"Solver set to {solver}, as {source} specifies.")
            engine.solver = solver
            changed = True
    # Against the solver now in force: what was valid for the old one may not be.
    current = filter_solver_info(engine.solver, dict(getattr(engine, "solver_info", {}) or {}))
    kept = filter_solver_info(engine.solver, si)
    ignored = sorted(k for k in si if k not in kept)
    if ignored:
        notes.append(
            f"Ignored {', '.join(ignored)} from {source}: {engine.solver} does not use "
            f"{'it' if len(ignored) == 1 else 'them'}."
        )
    merged = {**current, **kept}
    if merged != getattr(engine, "solver_info", None):
        engine.solver_info = merged
        changed = True
    if kept:
        notes.append(f"Solver options taken from {source}: "
                     + ", ".join(f"{k}={v}" for k, v in sorted(kept.items())) + ".")
    if changed:
        _persist_solver_settings()
    return notes, {
        "solver": engine.solver,
        "solver_info": dict(engine.solver_info),
        "dt": engine.dt,
        "source": source,
        "ignored": ignored,
    }


def _persist_solver_settings() -> None:
    """Make the engine's solver settings stick, as ``POST /api/config`` does.

    The env is what every analysis runner inherits, the settings store is what the
    next launch restores, and the reset drops cached helpers -- whose cache key does
    not include solver_info -- so the live plot picks the new step up too.
    """
    os.environ["CUFLYNX_MODEL_TYPE"] = engine.model_type
    os.environ["CUFLYNX_SOLVER"] = engine.solver
    os.environ["CUFLYNX_SOLVER_INFO"] = json.dumps(engine.solver_info)
    engine.reset(forget_ca=False)  # new helpers, same CA (#583)
    try:
        payload = _config_payload()
        settings_store.save(
            {k: payload[k] for k in settings_store.PERSISTED_KEYS if k in payload})
    except Exception:  # noqa: BLE001 - the settings apply this session regardless
        pass


def _solver_settings_from_user_inputs(blob: bytes, name: str) -> tuple[dict | None, list[str]]:
    """The solver settings in a libcuflynx ``user_inputs.yaml``: ``(solver_info, notes)``.

    In the shape :func:`_adopt_solver_settings` takes -- ``solver_info`` with ``solver``
    and ``dt`` folded in. CA's own keys: ``solver_info.{solver, MaximumStep, ...}``, a
    legacy top-level ``solver`` (CA merges it in), and a top-level ``dt``. Nothing else
    in the file is read: the rest describes CA's file layout, not how to solve.
    """
    try:
        doc = yaml.safe_load(blob.decode("utf-8")) if blob else None
    except (UnicodeDecodeError, yaml.YAMLError) as exc:
        return None, [f"{name} could not be read as YAML, so its solver settings were not used: {exc}"]
    if not isinstance(doc, dict):
        return None, [f"{name} is not a user_inputs mapping, so its solver settings were not used."]
    si = doc.get("solver_info")
    si = dict(si) if isinstance(si, dict) else {}
    if not si.get("solver") and isinstance(doc.get("solver"), str):
        si["solver"] = doc["solver"]
    if doc.get("dt") is not None:
        si["dt"] = doc["dt"]
    if not si:
        return None, []
    return si, []


def _adopt_user_inputs(blob: bytes, name: str) -> tuple[list[str], dict | None]:
    """Read a user_inputs yaml and adopt its solver settings: ``(notes, adopted)``."""
    si, notes = _solver_settings_from_user_inputs(blob, name)
    if si is None:
        return notes, None
    more, adopted = _adopt_solver_settings(si, name)
    return notes + more, adopted


def _finest_scored_obs_dt(obs_data_path) -> float | None:
    """The smallest ``obs_dt`` among series an obs_data will actually score, or None.

    This is the constraint CA enforces before it will compare a run against the data: the
    solver output has to be at least as finely sampled as the series it is resampled onto.
    Read from the obs_data itself rather than from the study manifest, which does not
    record a timestep, and rather than from a user_inputs.yaml, which a finished run
    directory need not contain.

    Only *scored* series count, matching CA: a zero-weighted item is dropped from the cost
    and an empty one has nothing to compare, so neither can require anything of dt.
    SN_full ships eight empty zero-weighted series at 1e-4, and honouring those would drop
    the app's timestep a hundredfold to satisfy placeholders that are never read.

    Unreadable is None, not an error: opening a study whose obs_data has moved should
    still show the results that are there.
    """
    if not obs_data_path or not os.path.isfile(str(obs_data_path)):
        return None
    try:
        with open(obs_data_path) as handle:
            document = json.load(handle)
    except (OSError, ValueError):
        return None
    items = document.get("data_items") if isinstance(document, dict) else document
    if not isinstance(items, list):
        return None
    finest = None
    for item in items:
        if not isinstance(item, dict) or item.get("data_type") != "series":
            continue
        try:
            if float(item.get("weight", 1.0)) == 0.0:
                continue
        except (TypeError, ValueError):
            pass
        value = item.get("value")
        if not isinstance(value, list) or not value:
            continue
        try:
            obs_dt = float(item["obs_dt"])
        except (KeyError, TypeError, ValueError):
            continue
        if obs_dt > 0 and (finest is None or obs_dt < finest):
            finest = obs_dt
    return finest


def _prepared_working_dir(directory: str) -> str:
    """The working dir an export prepares: an existing absolute folder, else a 422."""
    path = os.path.abspath(os.path.expanduser((directory or "").strip()))
    if not directory or not os.path.isdir(path):
        raise HTTPException(status_code=422, detail=f"{directory!r} is not a folder.")
    return path


def _runs_in_use(directory: str) -> dict[str, str]:
    """``{folder: reason}``: the run folder each of the working dir's workflows uses, and
    the open workflow's, which an export never deletes."""
    used = {}
    for found in study_workflow.list_workflows(directory):
        folder = study_workflow.run_dir(found["path"], found["name"], directory)
        used[folder] = f"workflow {found['name']} keeps its results here"
    if workflow.output_dir:
        used.setdefault(os.path.abspath(workflow.output_dir), "the open workflow's results")
    return used


def _busy_runs() -> list[str]:
    """The kinds of run going now, which an export must not delete under."""
    managers = {"workflow": workflow, "calibration": calibration, "sensitivity": sensitivity,
                "UQ": uq, "emulator": emulator, "parameter reduction": param_reduction_jobs}
    return [name for name, manager in managers.items() if getattr(manager, "busy", False)]


def _zip_path(directory: str) -> str:
    """``<study>_<yyyy-mm-dd>.zip`` beside the working dir, numbered if that name is taken."""
    stem = f"{os.path.basename(directory.rstrip(os.sep))}_{time.strftime('%Y-%m-%d')}"
    parent = os.path.dirname(directory.rstrip(os.sep))
    path, n = os.path.join(parent, f"{stem}.zip"), 2
    while os.path.exists(path):
        path, n = os.path.join(parent, f"{stem}_{n}.zip"), n + 1
    return path


@app.get("/api/working-dir/export-plan")
def working_dir_export_plan(dir: str = Query(...)) -> dict:
    """The runs a working dir holds, for "Prepare working dir for export" (#399).

    ``keep`` ticks the newest run that no workflow run holds, the runs inside it and every
    locked run. ``zip_path`` is where the zip goes unless the user names another place.
    """
    directory = _prepared_working_dir(dir)
    runs = working_dir.runs(directory, _runs_in_use(directory))
    newest = next((run["id"] for run in runs if run["within"] is None), None)
    keep = [run["id"] for run in runs
            if run["locked"] or run["id"] == newest or (newest and run["within"] == newest)]
    return {"dir": directory, "runs": runs, "keep": keep, "zip_path": _zip_path(directory),
            "busy": _busy_runs()}


#: What an export can leave out of its zip (libcuflynx's ``cuflynx_study.LEAVE_OUT``).
LEAVE_OUT = ("nothing", "traces", "results")


class OneCopyRequest(BaseModel):
    dir: str
    #: Keep one copy of each input (True) or a dated copy of each content (False).
    on: bool


@app.get("/api/working-dir/one-copy")
def working_dir_one_copy(dir: str = Query(...)) -> dict:
    """Whether the working dir keeps one copy of each input (#676): ``on``, and ``root``, the
    working dir that set it (``dir`` or a folder holding it), or None."""
    root = working_dir.one_copy(_prepared_working_dir(dir))
    return {"on": root is not None, "root": root}


@app.post("/api/working-dir/one-copy")
def set_working_dir_one_copy(req: OneCopyRequest) -> dict:
    """Make the working dir keep one copy of each input, overwritten when it changes, for a
    working dir whose history git keeps (#676); or dated copies again. Answers as the GET."""
    directory = _prepared_working_dir(req.dir)
    working_dir.set_one_copy(directory, req.on)
    root = working_dir.one_copy(directory)
    return {"on": root is not None, "root": root}


class PrepareExportRequest(BaseModel):
    dir: str
    #: The ids of the runs to keep; the rest that are not locked are deleted.
    keep: list[str] = Field(default_factory=list)
    #: Say what would be deleted and change nothing.
    dry_run: bool = False
    #: Where the zip goes; default ``<study>_<yyyy-mm-dd>.zip`` beside the working dir.
    zip_path: str | None = None
    #: What the zip leaves out: ``nothing``, ``traces`` (sweep and simulate steps' time
    #: traces, which a rerun makes again) or ``results`` (every run: the inputs only).
    leave_out: str = "traces"


@app.post("/api/working-dir/prepare-export")
def prepare_working_dir_export(req: PrepareExportRequest) -> dict:
    """Delete the runs not kept, with the input versions only they used, then zip the
    working dir (#399). A dry run says what would go and the bytes it frees.

    Refused (409) while any run is going, since a run writes into the working dir.
    """
    directory = _prepared_working_dir(req.dir)
    if req.leave_out not in LEAVE_OUT:
        raise HTTPException(status_code=422,
                            detail=f"leave_out is one of {', '.join(LEAVE_OUT)}.")
    in_use = _runs_in_use(directory)
    try:
        if req.dry_run:
            return {"deleted": working_dir.prune(directory, req.keep, in_use, dry_run=True)}
        busy = _busy_runs()
        if busy:
            raise HTTPException(status_code=409, detail=(
                f"A {busy[0]} run is going: prepare the export once it has finished."))
        zip_path = os.path.abspath(os.path.expanduser(req.zip_path or _zip_path(directory)))
        if not zip_path.endswith(".zip"):
            zip_path += ".zip"
        if os.path.normpath(zip_path).startswith(directory.rstrip(os.sep) + os.sep):
            raise HTTPException(status_code=422,
                                detail="Save the zip outside the working dir it holds.")
        if not os.path.isdir(os.path.dirname(zip_path)):
            raise HTTPException(status_code=422,
                                detail=f"{os.path.dirname(zip_path)} is not a folder.")
        deleted = working_dir.prune(directory, req.keep, in_use)
        left_behind = working_dir.export(directory, zip_path, req.leave_out)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"deleted": deleted, "zip": zip_path, "left_behind": left_behind}


class RevealRequest(BaseModel):
    path: str


@app.post("/api/reveal")
def reveal_file(req: RevealRequest) -> dict:
    """Show a file the app wrote (an export's zip) in the platform's file manager."""
    if not os.path.isfile(req.path):
        raise HTTPException(status_code=404, detail=f"{req.path} is not a file.")
    return editor_launch.reveal(req.path)


def _stored_study_archive(directory: str, record: "_ModelRecord",
                          model_path: str | None) -> Path | None:
    """The ``<prefix>.omex`` the study was imported as, kept in ``directory``, or None.

    The three repacked files carry none of PhLynx's editor state; the stored archive does
    (#692). It is taken only when it was stored after the model, as an import stores them,
    so a model stored since never travels with an earlier canvas.

    :param directory: the working dir the study is reopened from.
    :param record: the reopened study's model record.
    :param model_path: the model file the study was reopened with.
    :returns: the stored archive's path, or None.
    """
    try:
        archive = working_dir.latest(directory, "model", f"{_record_prefix(record)}.omex")
        if archive is None or not model_path:
            return None
        model_stored = working_dir.stored_at(model_path)
        archive_stored = working_dir.stored_at(archive)
    except (working_dir.WorkingDirUnavailable, OSError):
        return None
    return archive if model_stored and archive_stored >= model_stored else None


@app.post("/api/working-dir/study")
def open_study_from_outputs(req: OpenStudyRequest) -> dict:
    """Load the model, obs_data and params_for_id a finished run was made from.

    ``/api/working-dir/load`` reports the study's files as *paths*, which fill no
    panel: a user who reopened a directory got its results and an empty
    Parameters tab, and had to find the same three files on disk and drop them
    in by hand -- after which the results they had just loaded were replaced by
    an empty study.

    The three files are packed into an archive in memory and handed to
    :func:`import_omex_bytes`, rather than loaded by a second copy of the same
    logic. A study opened from a directory then behaves exactly like one dropped
    as a .omex or delivered by PhLynx -- same parsing, same warnings, same
    response shape -- which is the only way the three stay in step.
    """
    found = load_outputs.load_outputs(req.dir, req.file_prefix, run_dir=req.run_dir)
    if found.get("error"):
        raise HTTPException(status_code=422, detail=found["error"])

    study = found.get("study") or {}
    members: dict[str, bytes] = {}
    unreadable: list[str] = []

    def take(path, name):
        if not path:
            return
        try:
            members[name] = Path(path).read_bytes()
        except OSError as exc:
            unreadable.append(f"{os.path.basename(path)} ({exc.strerror or exc})")

    model_path = study.get("model")
    if model_path:
        take(model_path, os.path.basename(model_path))
        if os.path.isfile(model_path):
            members.update(model_derivations.members(model_path, os.path.basename(model_path)))
    take(study.get("obs_data"), "study_obs_data.json")
    take(study.get("params_for_id"), "study_params_for_id.json")

    if not members.get(os.path.basename(model_path or "")):
        raise HTTPException(
            status_code=422,
            detail=(
                f"no model to open in {req.dir}: a study needs the CellML the run was "
                f"made from, under generated_models/<prefix>/ or as <prefix>_calibrated.cellml"
                + (f". Could not read: {'; '.join(unreadable)}" if unreadable else "")
            ),
        )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, blob in members.items():
            zf.writestr(name, blob)

    # an input that is a file dropped on a step's tab is stored as a drop's copy, not the study's
    drops = frozenset(key for key in ("obs_data", "params_for_id")
                      if study.get(key) and tab_drops.is_drop(req.dir, study[key]))
    result = import_omex_bytes(buf.getvalue(), req.dir, source="run directory", bind=False,
                               saved=False, from_drops=drops)
    # which of a step's files and newer stored inputs opened, when only file times told
    result["warnings"] = list(result.get("warnings") or []) + list(study.get("input_notes") or [])
    record = _models[result["model_id"]]
    # The model is already in the working dir: run it from there rather than from a copy.
    if model_path and working_dir.is_inside(req.dir, model_path):
        record.working_dir = req.dir
        record.working_model = Path(model_path)
    else:
        _bind_working_dir(record, _working_dir_arg(req.dir))
    stored_archive = _stored_study_archive(req.dir, record, model_path)
    if stored_archive is not None:
        record.archive_path = _save_model_archive(record.model_id, stored_archive.read_bytes())
    _refresh_param_entries(record, result)
    # Where each part came from, so the UI can say which run it reopened rather
    # than implying the user dropped these files.
    result["study_paths"] = {
        "model": model_path,
        "obs_data": study.get("obs_data"),
        "params_for_id": study.get("params_for_id"),
        "run_dir": found.get("run_dir"),
    }
    result["model_is_calibrated"] = bool(study.get("model_is_calibrated"))

    # Solve the study the way the study was solved. Opening a directory used to adopt
    # nothing, so a run configured for dt = 1e-4 with CVODE bounded by MaximumStep = 1e-4
    # was reopened at the app's DEFAULT_DT of 0.01 and no maximum step.
    #
    # For a spiking model that is not cosmetic. dt is the *output* interval, so a 10 ms
    # grid samples straight over every 1-4 ms action potential: the trace comes back
    # showing only the voltage between spikes and appears to sit at about -20 mV. Nothing
    # is wrong with the resting potential or the parameters, and there is nothing on
    # screen to say so.
    # From the manifest rather than from ``study``, which is a narrower projection built for
    # the panels and carries only the study's file paths.
    manifest = found.get("manifest") or {}
    adopted, settings = _adopt_solver_settings(
        manifest.get("solver_info") or study.get("solver_info"))
    # Else the run's user_inputs yaml, which a pipeline bundle carries and the
    # manifest of a run started from this app does not: same settings, same handling.
    if settings is None and study.get("user_inputs"):
        try:
            blob = Path(study["user_inputs"]).read_bytes()
        except OSError as exc:
            adopted = [f"{os.path.basename(study['user_inputs'])} could not be read, so its "
                       f"solver settings were not used: {exc.strerror or exc}"]
        else:
            adopted, settings = _adopt_user_inputs(blob, os.path.basename(study["user_inputs"]))
    if settings is not None:
        result["solver_settings"] = settings
    for note in adopted:
        result["warnings"].append(note)

    # A study written before the manifest recorded solver settings has none, so fall back
    # to what its obs_data requires: CA will not compare a solver output against series
    # sampled finer than it. Only if the manifest did not already say.
    if settings is None:
        required = _finest_scored_obs_dt(study.get("obs_data"))
        if required is not None and required < engine.dt:
            result["warnings"].append(
                f"Solver dt lowered from {engine.dt:g} s to {required:g} s: this study's "
                f"series data is sampled that finely, and a coarser solver output cannot "
                f"be compared against it. Simulations will be slower."
            )
            engine.dt = required

    if unreadable:
        result["warnings"].append(
            "Some of the run's inputs could not be read: " + "; ".join(unreadable)
        )
    return result


@app.get("/api/runs/load")
def load_saved_run(path: str = Query(...)) -> dict:
    """One saved run, with its series, to overlay on the plots (#126)."""
    try:
        return saved_runs.load_run(path)
    except saved_runs.SavedRunError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/params/load")
def load_params(req: LoadParamsRequest) -> dict:
    """Load slider values from a ``.npy`` or ``.csv`` file (issue #106). For npy,
    ``order`` (the current qnames) names the bare array; csv carries its own names."""
    try:
        values = load_param_values(req.path, req.order)
    except ParamIOError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"values": values}


def _save_params_file(record: "_ModelRecord", data: bytes | str, saved: bool = True) -> Path:
    """Persist an uploaded params_for_id as ``<study>_params_for_id.json``.

    **A CSV is converted on the way in** (:func:`params_json.csv_to_file_text`, CA's
    converter when CA is importable), so the stored study, the export bundle and
    every runner see the one form CA reads: it refuses a params_for_id CSV. The
    caller has parsed ``data`` already, so the conversion does not fail here.

    A stale ``_params_for_id.csv`` beside it is removed, so two files cannot
    disagree about which is current.
    """
    raw = data if isinstance(data, bytes) else data.encode()
    if not params_json.looks_like_json(raw):
        raw = params_json.csv_to_file_text(raw).encode()
    # Named after the study, like the obs_data beside it -- see `_study_file`.
    _study_file(record, "_params_for_id.csv").unlink(missing_ok=True)
    return _write_study_file(record, "_params_for_id.json", raw, saved)


@app.post("/api/params_for_id/upload")
async def upload_params_for_id(
    request: Request,
    model_id: str | None = Query(default=None),
    # Set by the editor's Save (#215); see upload_obs_data.
    output_dir: str | None = Query(default=None),
    filename: str | None = Query(default=None),
    for_step: bool = Query(default=False),
) -> dict:
    ctype = request.headers.get("content-type", "")
    if ctype.startswith("multipart/form-data"):
        form = await request.form()
        upload = form.get("file")
        model_id = form.get("model_id", model_id)
        if upload is None:
            raise HTTPException(status_code=422, detail="no file provided")
        data = await upload.read()
    else:
        data = await request.body()

    record = _models.get(model_id)
    funcs_dir = _working_dir_arg(output_dir)
    try:
        entries = (_param_entries(record, data, funcs_dir) if record
                   else parse_params_for_id(data, funcs_dir=funcs_dir))
    except ParamsForIdError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if record:
        if output_dir:
            record.working_dir = funcs_dir
        saved = _save_to_step(record, "params_for_id",
                              data if isinstance(data, str) else data.decode("utf-8-sig")
                              ) if for_step else None
        if saved:
            return {"params": [e.as_dict() for e in entries], **_step_saved(saved)}
        record.params_path = _save_params_file(record, data)

    raw = data if isinstance(data, bytes) else data.encode()
    saved_path = _save_edited_copy(output_dir, filename, raw, "params_for_id")

    return {"params": [e.as_dict() for e in entries], "saved_path": saved_path,
            **(_drop_note(record, "params_for_id", record.params_path) if record else {})}


# ---------------------------------------------------------------------------
# Calibration (circulatory_autogen parameter identification)
# ---------------------------------------------------------------------------
class CalibrationRequest(BaseModel):
    model_id: str
    settings: dict = Field(default_factory=dict)
    # Current parameter values from the UI sliders ({qname: value}); used as the
    # gradient-descent start point when settings['start_from'] == 'current' (#65).
    current_params: dict | None = None


CALIBRATION_DEFAULTS = {
    # Replaced by CA's default method in calibration_defaults().
    "param_id_method": "genetic_algorithm",
    # NB: `methods` is replaced by the CA-introspected list in calibration_defaults();
    # this literal is only a shape placeholder.
    "methods": ["genetic_algorithm", "CMA-ES"],
    "num_calls_to_function": 100,
    "cost_convergence": 0.001,
    "max_patience": 10,
    "cost_type": "",
    "dt": 0.01,
    "solver": "CVODE_myokit",
    "DEBUG": False,
    # Note: pre_time / sim_time are taken from the obs_data protocol_info (#13).
}


def _with_engine_dt(settings: dict, model_id: str | None) -> dict:
    """A run's settings with the dt ``model_id`` is simulated live with (a workflow tab's is
    its step's, ``engine.dt_for``) filled in where the request gave none.

    The runners read ``settings["dt"]`` and fell back to a literal 0.01, so a study
    whose dt was adopted from its user_inputs (or set in Settings) was simulated live
    at one step and calibrated at another. An explicit dt in the request still wins:
    that is a caller asking for a specific step.
    """
    settings = dict(settings or {})
    # which step of the study workflow the run is (the route reads it): never a CA option
    settings.pop("workflow_target", None)
    if settings.get("dt") in (None, ""):
        settings["dt"] = engine.dt_for(model_id)
    return settings


# ---------------------------------------------------------------------------
# The study workflow: each run is a step of <W>/workflow/calibration_workflow.json
# ---------------------------------------------------------------------------
#: Said once per session when the configured CA cannot record runs as workflow steps.
_study_unavailable_said: str | None = None


def _study_note(text: str) -> str:
    return f"Study workflow: {text}"


def _configuring(settings: dict | None) -> bool:
    """Whether a panel run only sets its step up in the study workflow, without running it
    (``workflow_target.configure_only``: the Workflow view's Configure dialog). The step then
    runs with the rest of the workflow (``POST /api/workflow/run``)."""
    target = (settings or {}).get("workflow_target")
    return isinstance(target, dict) and bool(target.get("configure_only"))


def _settings_only(config: dict) -> set | None:
    """The panel settings (``workflow_target.edited``) a set-up run writes to a step that is
    not the open study (``workflow_target.settings_only``), or None for any other run. The
    step keeps its own obs_data and params_for_id, and its point unless that is edited."""
    target = config.get("workflow_target")
    if not _configuring(config) or not target.get("settings_only"):
        return None
    return set(target.get("edited") or [])


def _keeps_point(config: dict, point_keys: set) -> bool:
    """Whether a :func:`_settings_only` run leaves the step at its own point: none of the
    panel settings that choose it (``point_keys``) is edited."""
    edited = _settings_only(config)
    return edited is not None and not edited & point_keys


def _configured(config: dict, what: str) -> dict:
    """The answer of a run that only set its steps up: ``{configured: [step ids]}``, with
    ``notices`` for the user when setting them up left something out (``study_notices``), or a
    422 when the run would not be a workflow step (a direct run has no step to set up)."""
    steps = config.get("configured_steps")
    if not steps:
        why = " ".join(config.get("log_preamble") or []) or "it runs outside the study workflow"
        raise HTTPException(status_code=422, detail=(
            f"this {what} cannot be set up as a workflow step without running it: {why}"))
    notices = config.get("study_notices")
    return {"configured": steps, **({"notices": notices} if notices else {})}


#: The arrow a run asking for the previous best fit takes instead when it is only set up:
#: the best fit is known only once a calibration has run.
POINT_WORDS = {"start_from": "the calibration (or set values) it starts from",
               "result_from": "the calibration (or set values) it is analysed at"}


def _drawn_point(plan, key: str) -> None:
    """A step set up without running that asks for the previous best fit takes it from an
    arrow drawn in the Workflow view (``key``: start_from or result_from), pending on its box
    or kept on the step it changes; a 422 saying so when none is drawn."""
    import workflow_layout  # noqa: PLC0415

    if plan.draft and any(link.get("target") == plan.draft and link.get("key") == key
                          for link in workflow_layout.read(plan.path)["links"]):
        return
    if plan.edit and (plan.before.get(plan.edit) or {}).get(key):
        return
    where = plan.draft or plan.edit or "the new step"
    raise HTTPException(status_code=422, detail=(
        f"the previous best fit is known only once a calibration has run: draw an arrow from "
        f"{POINT_WORDS[key]} into {where}, or choose another point"))


def _study_running_step() -> str | None:
    """The study-workflow step a panel or the Workflow tab is running, or None."""
    for manager in (calibration, sensitivity, uq, param_reduction_jobs):
        job = manager._job
        if job is not None and job.state == "running" and getattr(job, "study_step", None):
            return job.study_step["step"]
    if workflow.busy and study_workflow.working_dir_of(workflow.path):
        return workflow._job.current_step or "a step"
    return None


def _study_entries(record: "_ModelRecord") -> list:
    try:
        return parse_params_for_id(Path(record.params_path).read_bytes(),
                                   funcs_dir=record.working_dir)
    except (OSError, ParamsForIdError):
        return []


def _external_draft_plan(configured: str, config: dict):
    """``(plan, notes)`` for a run that makes a model box of the open workflow when that
    workflow is not one of the working dir's study workflows (one opened from elsewhere, such
    as a workflow of module-library models): the step goes into that workflow's own file, on
    the box's model, its results into that workflow's run directory, with its module
    libraries. None for any other run.

    Raises:
        HTTPException: 422 when the box is not one a panel's run makes.
    """
    import workflow_layout  # noqa: PLC0415

    wanted = config.get("workflow_target") or {}
    path = wanted.get("workflow")
    if wanted.get("mode") != "new_step" or not wanted.get("draft") or not path:
        return None
    if not workflow.loaded or os.path.abspath(path) != workflow.path \
            or study_workflow.working_dir_of(workflow.path):
        return None
    draft = next((d for d in workflow_layout.read(path)["drafts"]
                  if d.get("id") == wanted["draft"]), None)
    if draft is None:
        raise HTTPException(status_code=422, detail=f"the workflow has no new step {wanted['draft']!r}")
    if not draft.get("model"):
        raise HTTPException(status_code=422, detail=(
            f"{draft['id']} is not on a model: in this workflow a step a panel runs is made "
            f"from a model box (New step, Models)"))
    try:
        (builder_cls,) = study_workflow._ca("WorkflowBuilder")
        builder = builder_cls.load(path)
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=422, detail=f"the workflow: {exc}") from exc
    plan = study_workflow.Plan(builder, configured)
    plan.external_run_dir = workflow.output_dir or None
    plan.module_library_dirs = list(workflow.module_library_dirs or _module_library_dirs)
    plan.draft = draft["id"]
    # every step this run writes is on the box's model, not the study's: its paths resolved
    # against the workflow's folder, and none at all when it is the target (a step with no
    # model runs on the target)
    model = study_workflow.resolved_model(draft["model"], os.path.dirname(path))
    # builder.target, not to_dict(): a workflow with no steps yet (#512) has no to_dict
    target = study_workflow.resolved_model(builder.target, os.path.dirname(path))
    # the target's own CellML, with or without the parameters file it has since been given
    # (#517), is the target: a step with no model runs on it
    config["study_model"] = None if model == target or (
        isinstance(model, dict) and model.get("cellml_model_path")
        and study_workflow._model_file(model, "") == study_workflow._model_file(target, "")
    ) else model
    return plan, [_study_note(
        f"this run makes {draft['id']} a step of {builder.name} on "
        f"{study_workflow.model_words(draft['model'])}; its results go to "
        f"{plan.run_dir}.")]


def _library_draft_model(path: str | None, wanted: dict) -> dict | None:
    """The library module (``{module_type, version, parameterisation}``) of the new step a
    run makes (``workflow_target`` ``wanted``) in the workflow ``path``, when its box is on
    one; else None. Its study is that module's model alone (#649), not the workflow's target,
    so the step goes into this workflow on the module rather than a workflow of the study."""
    if wanted.get("mode") != "new_step" or not wanted.get("draft") or not path:
        return None
    import workflow_layout  # noqa: PLC0415

    try:
        drafts = workflow_layout.read(path)["drafts"]
    except (OSError, ValueError):
        return None
    model = next((d.get("model") for d in drafts if d.get("id") == wanted["draft"]), None)
    if not isinstance(model, dict) or not model.get("module_type"):
        return None
    return {key: model[key] for key in workflow_manager.MODULE_KEYS if key in model}


def _study_plan(record: "_ModelRecord", configured: str, config: dict, *, flavour: str,
                held_out: bool = False, needs_point: bool = False, profile: bool = False):
    """``(plan, notes)``: the study workflow to add this run's steps to, or ``(None,
    notes)`` when the run keeps its direct runner, ``notes`` saying why for the run log.

    The run's ``workflow_target`` (``config``) says which workflow and step it is
    (:data:`study_workflow.TARGET_MODES`): by default the open workflow's latest step of
    this ``flavour`` (:func:`study_workflow.flavour`) is changed, and a step is added only
    when it has none of them; with a step of another kind open, only one that starts from it.
    """
    plan, notes = _workflow_plan(record, configured, config, flavour=flavour, held_out=held_out,
                                 needs_point=needs_point, profile=profile)
    if plan is None:
        _keep_generated_model(record, configured, config)
    return plan, notes


def _workflow_plan(record: "_ModelRecord", configured: str, config: dict, *, flavour: str,
                   held_out: bool, needs_point: bool, profile: bool):
    """:func:`_study_plan`'s answer."""
    global _study_unavailable_said
    if not study_workflow.enabled():
        return None, []
    reason = study_workflow.unavailable_reason()
    if reason:
        # once a session: every run would say the same
        if _study_unavailable_said == reason:
            return None, []
        _study_unavailable_said = reason
        return None, [_study_note(f"runs are not recorded as workflow steps, because "
                                  f"{reason}; they run as before.")]
    modifier_point = needs_point and any(e.modifies for e in _study_entries(record))
    direct = study_workflow.direct_reason(config["model_type"], held_out=held_out,
                                          modifier_point=modifier_point, profile=profile)
    if direct is None and config.get("solver_info", {}).get("external_parameters_file"):
        direct = ("the model runs with a workflow step's values file, which the study "
                  "workflow's target does not take")
    if direct:
        return None, [_study_note(f"this run is not recorded in it: {direct}.")]
    running = _study_running_step()
    if running:
        raise HTTPException(status_code=409, detail=(
            f"step {running} of the study workflow is running; this run is the next step "
            f"of the same workflow, so start it when that one has finished"))
    external = _external_draft_plan(configured, config)
    if external:
        external[0].configure_only = _configuring(config)
        return external
    # the CellML the workflow's model is, for a model type CA generates from it; a study
    # opened from a study workflow's step runs as that workflow's own target
    study_target = getattr(record, "study_target", None)
    config.setdefault("cellml_model_path", study_target or _run_model_file(record))
    if study_target:
        config["study_target_path"] = study_target
    # a step of a module-array workflow opened as the study: its runs are on that target
    study_model = getattr(record, "study_model", None)
    if not study_target and not study_model:
        _keep_generated_model(record, configured, config)
    if study_model:
        config.setdefault("study_model", study_model)
    try:
        target = study_model or _study_target(config)
        wanted = config.get("workflow_target") or {}
        open_path = wanted.get("workflow") or (
            workflow.path if study_workflow.working_dir_of(workflow.path) else None)
        # the open step: the one this run changes, or (a run of another kind) starts from
        opened = wanted.get("step") if wanted.get("mode") in ("edit", "from_step") else None
        module = _library_draft_model(open_path, wanted)
        builder, note = study_workflow.open_workflow(
            configured, target, path=open_path, new=wanted.get("mode") == "new_workflow",
            step=opened, keep=module is not None)
        if module is not None:
            # the step is on the box's library module, not the study (its model, generated),
            # and names its constants as CA's step on the module does
            config["study_model"] = module
            config["obs_path"], config["params_path"] = workflow_manager.module_step_inputs(
                config.get("obs_path"), config.get("params_path"),
                str(UPLOAD_DIR / "module_step_inputs" / uuid.uuid4().hex))
        else:
            _give_step_files(record, config)
        if opened:
            # the run is on the open step's own model, not the study's (a packed copy of it):
            # none when it runs on the target
            found = study_workflow.model_step(study_workflow.file_steps(builder), opened)
            if found is not None:
                own_model = found.get("model")
                config["study_model"] = study_workflow.resolved_model(
                    own_model, os.path.dirname(os.fspath(builder.path))) if own_model else None
                # and its own funcs files, not the working dir's latest (#616)
                config["step_funcs"] = study_workflow.step_funcs(
                    found, os.path.dirname(os.fspath(builder.path)))
                if _settings_only(config) is not None:
                    config.update(study_workflow.step_input_files(
                        found, os.path.dirname(os.fspath(builder.path))))
        # a CellML target given its own parameters file (#517): CA needs every step on that
        # model to name the same file, so this run's step takes the target's model
        own = builder.target
        if ("study_model" not in config and isinstance(own, dict) and own.get("parameters")
                and study_workflow._model_file(own, "") == study_workflow._model_file(target, "")):
            config["study_model"] = own
        edit = study_workflow.edited_step(builder, wanted, flavour, config.get("obs_path"),
                                          config.get("params_path"))
    except (study_workflow.StudyWorkflowError, ValueError, OSError) as exc:
        raise HTTPException(status_code=422, detail=f"the study workflow: {exc}") from exc
    notes = [_study_note(note)] if note else []
    if edit:
        notes.append(_study_note(
            f"this run changes step {edit} of workflow {builder.name}, and runs it and the "
            f"steps that take from it (choose a new step in the Workflow view to add one "
            f"instead)."))
    plan = study_workflow.Plan(builder, configured, edit=edit)
    plan.configure_only = _configuring(config)
    solvers = get_solver_options()
    plan.solvers_by_type = solvers["solvers_by_format"]
    plan.default_solver_by_type = solvers.get("default_solver_by_format")
    plan.solver_aliases_by_type = solvers.get("solver_aliases_by_format")
    if edit and wanted.get("mode") == "edit":
        plan.keep_settings = True
        plan.keep_inputs = _settings_only(config) is not None
        plan.sent = set(config.get("settings") or {})
        if isinstance(wanted.get("edited"), list):
            # the panel says what the user changed: the step's file changes only by that
            plan.edited = set(wanted["edited"])
    # a new step the user put on the chart (a draft), which this run makes a step
    plan.draft = wanted.get("draft") if wanted.get("mode") == "new_step" else None
    if plan.draft:
        import workflow_layout  # noqa: PLC0415

        drafts = workflow_layout.read(builder.path)["drafts"]
        if any(d.get("id") == plan.draft and d.get("on_target") for d in drafts):
            raise HTTPException(status_code=422, detail=(
                f"{plan.draft} is after the target, where a step is a simulation of the merged "
                f"model: fill in its form (click it), or choose another new "
                f"step for this {flavour} run"))
    return plan, notes


def _study_settings(config: dict, settings: dict, extra: dict) -> dict:
    """A step's settings: its model type, the user funcs this run is given, and ``extra``
    (never the app's solver settings: :func:`study_workflow.step_settings`)."""
    out = study_workflow.step_settings(
        model_type=config["model_type"],
        funcs={**user_func_paths(config["output_dir"], include_modules=False),
               **config.get("step_funcs", {})},
        debug=bool(settings.get("DEBUG")), extra=extra)
    for key in ("pre_time", "sim_time"):
        if settings.get(key) not in (None, ""):
            out[key] = float(settings[key])
    if out.get("DEBUG"):
        # CA reads the debug_ options under DEBUG; the panel's options are the run's either way
        for key in ("optimiser_options", "UQ_options"):
            if key in out:
                out[f"debug_{key}"] = dict(out[key])
    if config.get("use_emulator"):
        out["emulator_settings"] = dict(config.get("emulator_settings") or {})
    return out


def _own_target(path: str) -> tuple[str | None, dict | None]:
    """``(study_target, study_model)`` of a study opened from a step of the workflow at
    ``path`` (:class:`_ModelRecord`): its target's CellML or external model file, or a
    module array target with its paths made absolute; ``(None, None)`` for any other."""
    try:
        target = study_workflow.read_raw(path).get("target") or {}
    except (OSError, ValueError):
        return None, None
    directory = os.path.dirname(path)
    rel = target.get("cellml_model_path") or target.get("external_model_path")
    if isinstance(rel, str):
        return os.path.normpath(os.path.join(directory, rel)), None
    if isinstance(target.get("module_array"), str):
        return None, study_workflow.resolved_model(target, directory)
    return None, None


def _study_target(config: dict) -> dict | None:
    """The workflow model of this run: the user's file for an external Python model, else
    the CellML (the run's ``model_path`` is the generated ``.py`` for a generated type)."""
    model_type = config["model_type"]
    path = (config.get("study_target_path") or config["model_path"]
            if model_type == "external_python"
            else config.get("cellml_model_path") or config["model_path"])
    return study_workflow.target_model(path, model_type)


def _study_inputs(config: dict, obs_path: str | None = None) -> dict:
    """The model, obs_data and params_for_id every step of this run names, and the
    emulator it runs on when the Emulator tab's tick box is on."""
    out = {"model": config["study_model"] if "study_model" in config else _study_target(config),
           "obs_data": obs_path or config["obs_path"], "params_for_id": config["params_path"]}
    if config.get("use_emulator"):
        out["emulator_dir"] = config["emulator_dir"]
    return out


def _calibration_in(record: "_ModelRecord", results_dir: str) -> dict | None:
    """``{"best", "modifiers"}``: the best fit of the calibration in ``results_dir``, when
    it calibrated this study's parameters; else None."""
    best = (ca_run_history.best_param_values(results_dir) or {}).get("params")
    qnames = {q for e in _study_entries(record) for q in e.qnames}
    if not best or not qnames or not qnames <= set(best):
        return None
    return {"best": best, "modifiers": ca_run_history.modifiers(results_dir)}


def _reopened_calibration(record: "_ModelRecord", settings: dict) -> dict | None:
    """:func:`_calibration_in` and its ``step``, for the latest done calibration step of the
    study workflow in the run's working dir. What "the previous best fit" is in a working
    dir reopened in a new session, where no calibration has run yet."""
    directory = _working_dir_arg(settings.get("config_outputs_dir"))
    if not directory:
        return None
    step = load_outputs.latest_study_steps(directory).get("calibration")
    case = (step or {}).get("param_id_output_dir")
    found = _calibration_in(record, os.path.dirname(case)) if case else None
    return found and {"step": step.get("step"), **found}


def _opened_calibration(record: "_ModelRecord") -> dict | None:
    """:func:`_calibration_in`, its ``step`` and ``workflow``, for the calibration this
    study was opened with (a calibration step's tab)."""
    opened = getattr(record, "opened_calibration", None)
    found = _calibration_in(record, opened["results_dir"]) if opened else None
    return found and {"step": opened.get("step"), "workflow": opened.get("workflow"), **found}


def _previous_calibration(record: "_ModelRecord", settings: dict) -> dict | None:
    """``{"best", "modifiers"}`` of the previous calibration: this session's, else that of
    the calibration step this study was opened from, else a reopened study's."""
    best = calibration.last_completed_best_params(record.model_id)
    if best:
        return {"best": best,
                "modifiers": calibration.last_completed_modifiers(record.model_id)}
    return _opened_calibration(record) or _reopened_calibration(record, settings)


def _previous_best_fit(record: "_ModelRecord", settings: dict) -> dict | None:
    """The best fit of :func:`_previous_calibration`, as raw slot values."""
    return (_previous_calibration(record, settings) or {}).get("best")


def _study_point(plan, model_id: str, qnames: list, key: str = "result_from") -> str | None:
    """The step a run starts from or is analysed at when it asks for the previous best fit:
    that calibration's step when it finished in this workflow (this session's, else the
    latest done one of a reopened working dir), else a set step with the best fit (or the
    best-so-far of a calibration stopped early), its reason saying which. A step only set up
    takes it from the ``key`` arrow drawn to it instead (None here; the arrow is written with
    the step)."""
    if getattr(plan, "configure_only", False):
        _drawn_point(plan, key)
        return None
    finished = calibration.last_completed_step(model_id)
    if finished and finished["workflow"] == plan.path and finished["step"] == plan.edit:
        # the step this run changes: its best fit as it stands, as values, since a step
        # cannot start from itself
        best = calibration.last_completed_best_params(model_id)
        if best:
            return plan.add_set("best_fit", study_workflow.set_entries(
                best, qnames, f"best fit of step {plan.edit} before this run changed it"))
    if finished and finished["workflow"] == plan.path and \
            finished["step"] in plan.builder.steps and finished["step"] != plan.edit:
        return finished["step"]
    best = calibration.last_completed_best_params(model_id)
    if not best and finished is None:
        record = _get_model(model_id)
        opened = _opened_calibration(record)
        if opened:
            if opened["workflow"] == plan.path and opened["step"] in plan.builder.steps \
                    and opened["step"] != plan.edit:
                return opened["step"]
            return plan.add_set("best_fit", study_workflow.set_entries(
                opened["best"], qnames,
                f"best fit of calibration step {opened['step']} of {opened['workflow']}"))
        reopened = _reopened_calibration(record, {"config_outputs_dir": plan.working_dir})
        if reopened and reopened["step"] in plan.builder.steps:
            if reopened["step"] != plan.edit:
                return reopened["step"]
            return plan.add_set("best_fit", study_workflow.set_entries(
                reopened["best"], qnames,
                f"best fit of step {plan.edit} before this run changed it"))
    if not best:
        return None
    stopped = calibration.last_completed_step(model_id, finished_only=False)
    if stopped and not finished:
        reason = f"best so far of calibration step {stopped['step']}, which was stopped early"
    else:
        reason = "best fit of the previous calibration, run outside the study workflow"
    return plan.add_set("best_fit", study_workflow.set_entries(best, qnames, reason))


def _study_start(plan, config: dict, markers: tuple, notes: list) -> None:
    """Write the workflow, point ``config`` at its step and open it in the Workflow tab.
    A run made from a draft gives the new step the draft's place and arrows, checked by CA
    (a 422 with CA's reason when it refuses one, before anything runs)."""
    plan.write()
    for said in getattr(plan, "notices", ()):
        notes.append(_study_note(said[0].lower() + said[1:]))
        config.setdefault("study_notices", []).append(said)
    if getattr(plan, "draft", None):
        import workflow_layout  # noqa: PLC0415

        try:
            workflow_layout.draft_became(plan.path, plan.draft, plan.step)
        except (study_workflow.StudyWorkflowError, OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=(
                f"step {plan.step} was added, but an arrow drawn to it was refused: {exc}. "
                f"Change the arrow in the Workflow view and run again.")) from exc
    if getattr(plan, "configure_only", False):
        # set up only: written, and run with the rest of the workflow
        config["configured_steps"] = list(plan.added)
        config["log_preamble"] = notes
        _study_show(plan)
        return
    config.update(plan.runner_config({"done": markers[0], "fail": markers[1]}))
    config["log_preamble"] = notes + [_study_note(
        f"step {plan.step} of {plan.path} ({'changes' if plan.edit else 'adds'} "
        f"{', '.join(plan.added)}); its results "
        f"go to {plan.step_dir()}.")]
    _study_show(plan)


def _study_show(plan) -> None:
    """Open the workflow a run wrote in the Workflow tab, unless another is in use."""
    if not workflow.busy and (not workflow.loaded or workflow.path == plan.path
                              or study_workflow.working_dir_of(workflow.path)):
        try:
            workflow.load(plan.path, plan.run_dir, [])
        except (workflow_manager.WorkflowError, workflow_manager.WorkflowUnavailable,
                RuntimeError):
            pass


def _study_ga_options(settings: dict, defaults: dict) -> dict:
    """``optimiser_options`` of the calibration a sensitivity or UQ run makes first.

    A setting the panel left empty (absent or null) takes its default: the budget is
    the method's own (``optimiser_budget``; one population for CA's GA, the smallest
    it accepts).
    """
    from optimiser_budget import default_num_calls  # noqa: PLC0415

    def given(key):
        value = settings.get(key)
        return None if value is None or (isinstance(value, str) and not value.strip()) else value

    num_calls = given("num_calls_to_function")
    if num_calls is None:
        num_calls = default_num_calls(settings.get("param_id_method") or default_param_id_method(),
                                      debug=bool(settings.get("DEBUG")))
    convergence = given("cost_convergence")
    patience = given("max_patience")
    opts = {"num_calls_to_function": int(num_calls),
            "cost_convergence": float(defaults["cost_convergence"] if convergence is None
                                      else convergence),
            "max_patience": int(10 if patience is None else patience)}
    cost_type = settings.get("cost_type") or defaults.get("cost_type")
    if cost_type:
        opts["cost_type"] = cost_type
    if _analysis_seed is not None:
        opts["seed"] = int(_analysis_seed)
    return opts


def _calibration_step_extra(settings: dict, model_type: str) -> dict:
    """A calibration step's own settings from the Calibration panel's (or a step dialog's):
    the method, its optimiser options and whether it takes an analytic gradient."""
    from calibration_runner import _optimiser_options  # noqa: PLC0415
    from local_sensitivity import resolve_gradient_method  # noqa: PLC0415

    return {"param_id_method": settings.get("param_id_method") or default_param_id_method(),
            "optimiser_options": _optimiser_options(study_workflow.options(settings),
                                                    _analysis_seed),
            "do_ad": resolve_gradient_method(settings, model_type) in ("AD", "FSA")}


def _study_calibration(record, req, config: dict, configured: str) -> list:
    """Make this calibration a step of the study workflow; the run-log notes."""
    from calibration_runner import DONE_MARKER, FAIL_MARKER  # noqa: PLC0415
    from obs_data import has_held_out_data  # noqa: PLC0415

    settings = config["settings"]
    start_from = settings.get("start_from") or (
        "current" if settings.get("start_from_current") else "model")
    own_point = _keeps_point(config, {"start_from"})
    if own_point:
        start_from = "model"
    try:
        held_out = has_held_out_data(json.loads(Path(config["obs_path"]).read_text()))
    except (OSError, ValueError):
        held_out = False
    with study_workflow.lock():
        plan, notes = _study_plan(record, configured, config, flavour="calibration",
                                  held_out=held_out,
                                  needs_point=start_from in ("current", "best_fit"))
        if plan is None:
            return notes
        qnames = [q for e in _study_entries(record) for q in e.qnames]
        start = plan.own_point("start_from") if own_point else None
        if start_from == "current" and req.current_params:
            start = plan.add_set("sliders", study_workflow.set_entries(
                req.current_params, qnames, study_workflow.SLIDER_REASON))
        elif start_from == "best_fit":
            start = _study_point(plan, record.model_id, qnames, key="start_from")
        extra = _calibration_step_extra(settings, config["model_type"])
        method = extra["param_id_method"]
        if start and method == "genetic_algorithm":
            notes.append(_study_note(f"the genetic algorithm draws its first population at "
                                     f"random, so it does not start at step {start}'s values "
                                     f"(they are recorded as where it was asked to start)."))
        plan.add("add_calibration", plan.main_id(study_workflow.LABELS["calibration"]),
                 **_study_inputs(config), start_from=start,
                 settings=_study_settings(config, settings, extra))
        _study_start(plan, config, (DONE_MARKER, FAIL_MARKER), notes)
    return config["log_preamble"]


def _study_sensitivity(record, req, config: dict, configured: str) -> list:
    """Make this sensitivity analysis a step of the study workflow; the run-log notes.

    A local analysis is at a point: a calibration made first (``result_from`` it), the
    previous calibration's best fit, the slider values or the params_for_id bounds' midpoint
    (a set step with its reason), or the model's own values (no point step).
    """
    import numpy as np  # noqa: PLC0415

    from local_sensitivity import _bounds_point, resolve_gradient_method  # noqa: PLC0415
    from sensitivity_runner import DONE_MARKER, FAIL_MARKER, _sa_options  # noqa: PLC0415

    settings = config["settings"]
    method = settings.get("method", "sobol")
    local = method == "local"
    first = local and bool(settings.get("run_calibration_first"))
    nominal = str(settings.get("nominal", "current"))
    own_point = not first and _keeps_point(config,
                                           {"method", "nominal", "run_calibration_first"})
    if own_point:
        nominal = ""
    needs_point = local and not first and (
        nominal in ("best_fit", "midpoint", "geometric")
        or (nominal == "current" and bool(req.current_params)))
    with study_workflow.lock():
        plan, notes = _study_plan(record, configured, config, flavour=method,
                                  needs_point=needs_point)
        if plan is None:
            return notes
        entries = _study_entries(record)
        qnames = [q for e in entries for q in e.qnames]
        own = plan.main_id(study_workflow.LABELS["local" if local else "sobol"])
        at = plan.own_point("result_from") if own_point and local else None
        if first:
            ga = {"param_id_method": (settings.get("param_id_method") or default_param_id_method()),
                  "optimiser_options": _study_ga_options(settings, {"cost_convergence": 0.0001})}
            at = plan.add("add_calibration", plan.first_id(study_workflow.LABELS["calibration"],
                                                          "result_from", own),
                          **_study_inputs(config), settings=_study_settings(config, settings, ga),
                          description=study_workflow.first_description(own))
        elif local and nominal == "best_fit":
            at = _study_point(plan, record.model_id, qnames)
        elif local and nominal == "current" and req.current_params:
            at = plan.add_set("sliders", study_workflow.set_entries(
                req.current_params, qnames, study_workflow.SLIDER_REASON))
        elif local and nominal in ("midpoint", "geometric"):
            point = _bounds_point(np.array([e.min for e in entries], dtype=float),
                                  np.array([e.max for e in entries], dtype=float), nominal)
            values = {q: float(v) for e, v in zip(entries, point) for q in e.qnames}
            at = plan.add_set("bounds", study_workflow.set_entries(
                values, qnames, f"the {nominal} of the params_for_id bounds, the point of a "
                                f"local sensitivity analysis"))
        sa_options = _sa_options(study_workflow.options(settings), "", _analysis_seed)
        sa_options.pop("output_dir", None)
        gradient = None
        if local:
            gradient = sa_options.get("gradient_method") or resolve_gradient_method(
                settings, config["model_type"])
            sa_options["gradient_method"] = gradient
            sa_options["fd_rel_step"] = float(settings.get("rel_step") or 0.01)
        plan.add("add_sensitivity", own, **_study_inputs(config),
                 sa_options=sa_options, result_from=at,
                 settings=_study_settings(config, settings, {}))
        config["study_meta"] = {"method": method, "gradient_method": gradient}
        _study_start(plan, config, (DONE_MARKER, FAIL_MARKER), notes)
    return config["log_preamble"]


def _reduction_supported() -> bool:
    """Whether the configured CA's workflows have reduction steps (``add_reduction``)."""
    try:
        (builder_cls,) = study_workflow._ca("WorkflowBuilder")
        kinds = ca_imports.ca_from("calibration_workflow.spec", "STEP_KINDS")
    except ImportError:
        return False
    return "reduction" in kinds and hasattr(builder_cls, "add_reduction")


def _add_reduction_step(plan, options: dict, sensitivity_from: str, notes: list) -> str:
    """Add the reduction step of ``sensitivity_from`` with the panel's options; its id."""
    (builder_cls,) = study_workflow._ca("WorkflowBuilder")
    kwargs, left_out = study_workflow.reduction_options(options, builder_cls.add_reduction)
    if left_out:
        notes.append(_study_note(
            f"the reduction step does not take {', '.join(sorted(left_out))}, which this "
            f"libcuflynx's workflows have no place for; they are left out."))
    return plan.add("add_reduction", plan.main_id(study_workflow.LABELS["reduction"]),
                    sensitivity_from=sensitivity_from, **kwargs)


def _study_reduction(record, config: dict, configured: str, options: dict, *,
                     sobol_first: bool) -> list:
    """Make this parameter reduction a ``reduction`` step of a workflow (``sensitivity_from``
    its Sobol step), setting ``config`` up to run it through workflow_runner; the run-log
    notes. When it stays a direct run ``config`` is left as it was.

    * ``sobol_first``: a new Sobol step of the study workflow and the reduction of it, run
      together. By default both are new; a reduction step chosen in the Workflow view is
      changed, and takes from the new Sobol step.
    * else the Sobol run chosen (``options['sensitivity_dir']``) must be a step of a workflow
      of the working dir, or of the open workflow: the reduction is a step of that workflow,
      and by default changes the latest reduction of the same Sobol step. A Sobol run that is
      no step (a direct run) is reduced directly.
    """
    from sensitivity_runner import DONE_MARKER, FAIL_MARKER, _sa_options  # noqa: PLC0415

    if not study_workflow.enabled():
        return []
    reason = study_workflow.unavailable_reason() or (
        None if _reduction_supported() else "this libcuflynx's workflows have no reduction step")
    if reason:
        return [_study_note(f"this run is not recorded in it, because {reason}; it runs as "
                            f"before.")]
    wanted = dict(config.get("workflow_target") or {})
    if sobol_first:
        if (wanted.get("mode") or "default") in ("default", "from_step"):
            # the Sobol run made for this reduction is a new step, and so is its reduction
            config["workflow_target"] = {**wanted, "mode": "new_step"}
        with study_workflow.lock():
            plan, notes = _study_plan(record, configured, config, flavour="reduction")
            if plan is None:
                return notes
            settings = config["settings"]
            sa_options = _sa_options(study_workflow.options(settings), "", _analysis_seed)
            sa_options.pop("output_dir", None)
            sobol = plan.add("add_sensitivity", plan.new_id(study_workflow.LABELS["sobol"]),
                             **_study_inputs(config), sa_options=sa_options,
                             settings=_study_settings(config, settings, {}))
            reduction = _add_reduction_step(plan, options, sobol, notes)
            _study_start(plan, config, (DONE_MARKER, FAIL_MARKER), notes)
            config["sobol_dir"] = os.path.join(plan.step_dir(sobol), "sensitivity")
            config["reduction_dir"] = plan.step_dir(reduction)
        return config["log_preamble"]

    sensitivity_dir = options.get("sensitivity_dir") or ""
    workflows = [(w["path"], study_workflow.run_dir(w["path"], w["name"], configured))
                 for w in (study_workflow.list_workflows(configured) if configured else [])]
    if workflow.loaded and workflow.path and workflow.output_dir:
        workflows.append((workflow.path, workflow.output_dir))
    found = study_workflow.sobol_step_of(sensitivity_dir, workflows)
    if found is None:
        return [_study_note(
            f"this run is not recorded in it: the Sobol run {sensitivity_dir} is not a step of "
            f"a workflow (a Sobol run from the Sensitivity tab, or 'Run a Sobol analysis "
            f"first', is one).")]
    running = _study_running_step()
    if running:
        raise HTTPException(status_code=409, detail=(
            f"step {running} of the study workflow is running; this reduction is a step of "
            f"the same workflow, so start it when that one has finished"))
    with study_workflow.lock():
        try:
            (builder_cls,) = study_workflow._ca("WorkflowBuilder")
            builder = builder_cls.load(found["workflow"])
            edit = study_workflow.edited_reduction(builder, wanted, found["step"])
        except (study_workflow.StudyWorkflowError, ValueError, OSError) as exc:
            raise HTTPException(status_code=422, detail=f"the study workflow: {exc}") from exc
        owner = study_workflow.working_dir_of(found["workflow"])
        plan = study_workflow.Plan(builder, owner or configured, edit=edit)
        if owner is None:
            # the open workflow, from elsewhere: its own run directory and module libraries
            plan.external_run_dir = found["run_dir"]
            plan.module_library_dirs = list(workflow.module_library_dirs
                                            or _module_library_dirs)
        if wanted.get("mode") == "new_step" and os.path.abspath(
                wanted.get("workflow") or "") == found["workflow"]:
            plan.draft = wanted.get("draft")
        notes = []
        if edit:
            notes.append(_study_note(
                f"this run changes step {edit} of workflow {builder.name}, and runs it and the "
                f"steps that take from it."))
        reduction = _add_reduction_step(plan, options, found["step"], notes)
        _study_start(plan, config, (DONE_MARKER, FAIL_MARKER), notes)
        config["sobol_dir"] = sensitivity_dir
        config["reduction_dir"] = plan.step_dir(reduction)
    return config["log_preamble"]


def _study_reduction_or_422(record, config: dict, configured: str, options: dict, *,
                            sobol_first: bool) -> list:
    """:func:`_study_reduction`, a refused step being a 422 with CA's reason."""
    try:
        return _study_reduction(record, config, configured, options, sobol_first=sobol_first)
    except study_workflow.StudyWorkflowError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _study_uq(record, config: dict, configured: str) -> list:
    """Make this UQ run a step of the study workflow (a ``uq`` step at the previous
    calibration's best fit, or at a calibration it makes first); the run-log notes."""
    from uq_runner import (  # noqa: PLC0415
        DONE_MARKER, FAIL_MARKER, _ia_options, _mle_obs_path, _uq_options)

    settings = config["settings"]
    method = settings.get("method", "mcmc")
    first = bool(settings.get("run_calibration_first"))
    # The Identifiability tab's ia_options (CA's, from its descriptors). A profile
    # likelihood is an identifiability step (CA #673), not a uq step; on a CA without it, or
    # on the emulator (an identifiability step takes none), it keeps the direct runner.
    ia = _ia_options(settings) if method == "laplace" else {}
    profile = ia.get("method") == "profile_likelihood"
    if profile and config.get("use_emulator"):
        return [_study_note("this run is not recorded in it: an identifiability step does "
                            "not run on an emulator.")]
    with study_workflow.lock():
        # a profile likelihood is an identifiability step: by default it changes the latest one
        plan, notes = _study_plan(record, configured, config,
                                  flavour="identifiability" if profile else method,
                                  needs_point=not first, profile=profile)
        if plan is None:
            return notes
        qnames = [q for e in _study_entries(record) for q in e.qnames]
        # MCMC and Laplace take ln L = -cost: the obs_data with an MLE cost on every item,
        # stored as an input of its own (as the direct runner stores it)
        settings = {**plan.own_options("UQ_options", method, ("cost_type", "cost_convergence")),
                    **settings}
        cost_type = settings.get("cost_type", "gaussian_MLE")
        obs = _mle_obs_path(config, cost_type)
        own = plan.main_id(study_workflow.LABELS["profile"] if profile
                           else study_workflow.LABELS.get(method, "uq"))
        if first:
            ga = {"param_id_method": (settings.get("param_id_method") or default_param_id_method()),
                  "optimiser_options": _study_ga_options(
                      settings, {"cost_convergence": 0.001, "cost_type": cost_type})}
            at = plan.add("add_calibration", plan.first_id(study_workflow.LABELS["calibration"],
                                                          "result_from", own),
                          **_study_inputs(config, obs),
                          settings=_study_settings(config, settings, ga),
                          description=study_workflow.first_description(own))
        else:
            at = (_keeps_point(config, {"run_calibration_first"})
                  and plan.own_point("result_from")
                  or _study_point(plan, record.model_id, qnames))
        if profile:
            # a profile likelihood re-calibrates at each held value: it needs the budget a
            # calibration made first gets (CA's GA refuses a step with none)
            refit = {"param_id_method": (settings.get("param_id_method") or default_param_id_method()),
                     "optimiser_options": _study_ga_options(
                         settings, {"cost_convergence": 0.001, "cost_type": cost_type})}
            plan.add("add_identifiability", own,
                     **_study_inputs(config, obs), ia_options=ia, result_from=at,
                     settings=_study_settings(config, settings, refit))
        else:
            uq_options = dict(_uq_options(study_workflow.options(settings), _analysis_seed),
                              method=method)
            extra = {"ia_options": ia} if method == "laplace" else {}
            plan.add("add_uq", own,
                     **_study_inputs(config, obs), uq_options=uq_options, result_from=at,
                     settings=_study_settings(config, settings, extra))
        _study_start(plan, config, (DONE_MARKER, FAIL_MARKER), notes)
        if profile and "study_step" in config:
            # the uq manager reads the profiles where CA recorded them, not a uq posterior
            config["study_step"]["ia_method"] = "profile_likelihood"
    return config["log_preamble"]


def _study_emulation(record, config: dict, configured: str) -> list:
    """Make this emulator training a step of the study workflow (an ``emulation`` step);
    the run-log notes. Its emulator is where CA trains a step's (``<run>/<step>/``), and
    the Emulator tab finds it there (``ca_run_history.workflow_emulator_bundles``)."""
    from emulator_runner import DONE_MARKER, FAIL_MARKER, _emulator_settings  # noqa: PLC0415

    settings = config["settings"]
    with study_workflow.lock():
        plan, notes = _study_plan(record, configured, config, flavour="emulation")
        if plan is None:
            return notes
        emu = _emulator_settings(
            study_workflow.options(settings, keep=study_workflow.EMULATOR_USE_SETTINGS), "",
            _analysis_seed)
        emu.pop("emulator_dir", None)     # CA trains a step's emulator in its step dir
        inputs = _study_inputs(config)
        inputs.pop("emulator_dir", None)
        plan.add("add_emulation", plan.main_id(study_workflow.LABELS["emulation"]), **inputs,
                 emulator_settings=emu, settings=_study_settings(config, settings, {}))
        _study_start(plan, config, (DONE_MARKER, FAIL_MARKER), notes)
    return config["log_preamble"]


@app.get("/api/calibration/defaults")
def calibration_defaults() -> dict:
    # `methods` is introspected from CA's PARAM_ID_METHODS schema (never hardcoded);
    # falls back to the built-in list on an older CA without that schema. `dt` is
    # the engine's, which is what a run that names none is given.
    return {**CALIBRATION_DEFAULTS, "dt": engine.dt, "methods": get_param_id_methods(),
            "param_id_method": default_param_id_method()}


@app.get("/api/calibration/pythons")
def calibration_pythons(refresh: bool = False) -> dict:
    """Discover Python interpreters that can run a calibration.

    ``default`` is null in the packaged desktop build: there, the app's own
    "interpreter" is the frozen bundle, which cannot run a runner script. The
    client then requires an explicit pick from ``pythons``.
    """
    return {
        "default": default_python(),
        "pythons": list_python_interpreters(refresh=refresh),
    }


@app.post("/api/calibration/run")
def calibration_run(req: CalibrationRequest) -> dict:
    record = _get_model(req.model_id)
    if record.obs_path is None or record.params_path is None:
        raise HTTPException(
            status_code=422,
            detail="calibration requires both an obs_data.json and a "
            "params_for_id to be uploaded for this model",
        )
    python_path = req.settings.get("python_path") or None
    if python_path and not (
        os.path.isfile(python_path) and os.access(python_path, os.X_OK)
    ):
        raise HTTPException(
            status_code=422,
            detail=f"python interpreter not found or not executable: {python_path}",
        )

    # start_from == 'best_fit' continues from the previous calibration's best fit
    # (#83) — including one you stopped early (its best-so-far is recovered). The
    # backend supplies those values so the UI needn't carry them.
    best_fit_params = None
    configuring = _configuring(req.settings)
    if req.settings.get("start_from") == "best_fit" and not configuring:
        best_fit_params = _previous_best_fit(record, req.settings)
        if not best_fit_params:
            raise HTTPException(
                status_code=422,
                detail="cannot start from the previous best fit: no finished "
                "calibration (completed or stopped) is available for this model yet",
            )

    configured = _require_working_dir(req.settings, record)
    output_dir = configured
    config = {
        "model_id": req.model_id,
        "model_path": _run_model_path(record, configured),
        "model_type": engine.model_type,
        "solver": engine.solver,
        "solver_info": _run_solver_info(record),
        "obs_path": str(record.obs_path),
        "params_path": str(record.params_path),
        # CUFLynx-authored operation/cost funcs, saved under the output dir; CA
        # loads them from these paths (CA #303).
        "operation_funcs_external_path": user_func_path("operation", configured or None),
        "cost_funcs_external_path": user_func_path("cost", configured or None),
        "output_dir": output_dir,
        "file_prefix": _record_prefix(record),
        "num_cores": _run_cores(req.settings),
        "python": python_path,
        "settings": _with_engine_dt(req.settings, req.model_id),
        "workflow_target": req.settings.get("workflow_target"),
        # The original uploaded CellML, so the runner can save a calibrated copy
        # with best-fit values baked in (issue #114), independent of model_type.
        "cellml_path": _run_model_file(record),
        "current_params": req.current_params,
        "best_fit_params": best_fit_params,
        "model_params": _opened_model_point(record),
        # Global random seed (Settings popup); None => non-deterministic run.
        "seed": _analysis_seed,
        # Evaluate the trained emulator instead of the solver when the
        # Emulator tab's tick box is on (CA #333).
        **_emulator_run_config(req.model_id, req.settings),
    }
    if workflow.busy:
        raise HTTPException(status_code=409,
                            detail="a calibration workflow is running; calibrate after it")
    if calibration.busy and not configuring:
        raise HTTPException(status_code=409, detail="a calibration job is already running")
    config.setdefault("log_preamble", _study_calibration(record, req, config, configured))
    if configuring:
        return _configured(config, "calibration")
    try:
        job_id = calibration.start(config)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"job_id": job_id}


@app.get("/api/calibration/{job_id}/status")
def calibration_status(job_id: str, offset: int = 0) -> dict:
    status = calibration.status(job_id, offset)
    if status is None:
        raise HTTPException(status_code=404, detail="calibration job not found")
    return status


@app.get("/api/calibration/{job_id}/calibrated_model")
def download_calibrated_model(job_id: str) -> FileResponse:
    """Download the calibrated CellML saved when the run finished (issue #114) —
    the best-fit values baked into the uploaded flat model, for reloading."""
    status = calibration.status(job_id)
    if status is None:
        raise HTTPException(status_code=404, detail="calibration job not found")
    path = status.get("calibrated_model_path")
    if not path or not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="no calibrated model for this job")
    return FileResponse(path, media_type="application/xml", filename=os.path.basename(path))


@app.get("/api/calibration/{job_id}/progress")
def calibration_progress(job_id: str) -> dict:
    prog = calibration.progress(job_id)
    if prog is None:
        raise HTTPException(status_code=404, detail="calibration job not found")
    return prog


@app.post("/api/calibration/{job_id}/cancel")
def calibration_cancel(job_id: str) -> dict:
    if not calibration.cancel(job_id):
        raise HTTPException(status_code=404, detail="calibration job not found")
    return {"cancelled": True}


# ---------------------------------------------------------------------------
# Calibration workflows (CA's libcuflynx.calibration_workflow)
# ---------------------------------------------------------------------------
class WorkflowLoadRequest(BaseModel):
    # A calibration_workflow.json, or a workflow run directory (which holds the
    # calibration_workflow.json CA ran). Exactly one.
    path: str = ""
    run_dir: str = ""
    # The user's working dir; the run goes to study_workflow.run_dir (output/
    # beside the workflow file, inside the working dir) unless run_dir names one.
    config_outputs_dir: str = ""


class WorkflowStepDeleteRequest(BaseModel):
    step: str
    #: Delete the steps that would go with it too (``deleted`` of an unconfirmed answer).
    confirm: bool = False


class WorkflowStepRenameRequest(BaseModel):
    step: str
    #: The step's new id.
    to: str


class WorkflowStepSettingsRequest(BaseModel):
    step_id: str
    #: The step's settings as the Calibration panel has them (CalibrationSettingsForm).
    settings: dict


class WorkflowStepMoveRequest(BaseModel):
    step: str
    #: Its new position in the workflow's steps, from 0.
    index: int


class WorkflowViewRequest(BaseModel):
    # A step id, or "target" for the supermodule the workflow calibrates.
    view: str
    # The user's working dir: an external Python model is kept there as the study's
    # model (inputs/funcs/user_model.py), as an upload keeps it.
    config_outputs_dir: str = ""
    # False: the view's model only, without the step's obs_data and params_for_id (a new
    # step on that model brings its own).
    inputs: bool = True
    # A step whose obs_data and params_for_id the view is opened with instead of its own:
    # a step run on the target (`view` "target"), which has no model of its own.
    inputs_from: str = ""
    # A library module no step uses yet ({module_type, version, parameterisation}): its model
    # alone, as a new step on it would run it (#649); ``view`` is then ignored.
    module: dict | None = None


class WorkflowRunRequest(BaseModel):
    from_step: str = ""
    only: str = ""
    # this step and every step it takes from
    to_step: str = ""
    # only the steps that have not run, or whose inputs changed since (Run what's left)
    stale_only: bool = False
    # None: the global Cores (top bar)
    num_cores: int | None = None
    # Write the merged values beside the target (CA's <prefix>_calibrated_parameters.json)
    # when the run completes.
    write_calibrated: bool = False


#: model_id -> the workflow file of the workflow tab it was loaded from: a study sent on from
#: a tab carries its workflow, packed.
_workflow_view_models: dict[str, str] = {}
#: Each tab loaded as the study, by what it was built from (``_view_key``): clicking back to a
#: box returns the same study, so neither CA's model generation (seconds: a Myokit compile
#: to validate it) nor the live simulation's compile runs again.
_workflow_view_cache: dict[tuple, dict] = {}
#: The model each tab was last built as, by :func:`_tab_of`; and the models a later build of
#: their tab replaced (a run, a rerun or an edit changes what a tab is built from), which
#: :func:`_drop_superseded` forgets at the next click on a box.
_tab_models: dict[tuple, str] = {}
_superseded: set[str] = set()


def _tab_of(key: tuple) -> tuple:
    """A tab, whatever it was built from: its workflow file, view, inputs and inputs_from."""
    *_, view, inputs, inputs_from = key
    return (key[0], view, inputs, inputs_from and inputs_from[0])


def _note_tab_model(key: tuple, model_id: str) -> None:
    old = _tab_models.get(_tab_of(key))
    _tab_models[_tab_of(key)] = model_id
    if old and old != model_id:
        _superseded.add(old)


def _drop_superseded(keep: str) -> None:
    """Forget the models of tabs built again since, all but ``keep``, the one a click has
    just opened. The page asks for a tab's model by clicking its box, which returns the
    tab's latest model, so once it has clicked a box it names no replaced one again; until
    then the box open when its tab was rebuilt (by a run, or the warm-up after it) keeps
    working. Their files stay in the uploads dir, pruned with it."""
    dropped = _superseded - {keep}
    if not dropped:
        return
    for model_id in dropped:
        _models.pop(model_id, None)
        _workflow_view_models.pop(model_id, None)
        workflow.view_models.pop(model_id, None)
    for key in [k for k, v in _workflow_view_cache.items() if v["model_id"] in dropped]:
        del _workflow_view_cache[key]
    _superseded.intersection_update({keep})


def _input_stats(view: str) -> tuple:
    """When the obs_data and params_for_id a tab shows were last written: the step's own, or
    every step's for the target, whose tab has those of a step CA picks; empty for a library
    module, which names none."""
    try:
        paths = workflow.input_paths(view)
    except workflow_manager.WorkflowError:
        return ()
    stats = []
    for path in paths:
        try:
            st = os.stat(path) if path else None
        except OSError:
            st = None
        stats.append(st and (st.st_mtime_ns, st.st_size))
    return tuple(stats)


def _view_key(req) -> tuple | None:
    """What a tab's study depends on: the workflow file, the inputs the tab shows, every step's
    result in its run directory (a run, a rerun or a deletion changes them), the CA dir, the
    tab, whether its inputs come with it and whose they are. A workflow never run has no run directory yet: no results.
    None when no workflow is open. (The working dir matters only to an external model's
    tab, which is not kept.)"""
    out = workflow.output_dir
    if not workflow.path or not out:
        return None
    try:
        own = os.stat(workflow.path)
    except OSError:
        return None
    results = []
    for name in sorted(os.listdir(out)) if os.path.isdir(out) else ():
        for leaf in ("step_result.json", ""):
            path = os.path.join(out, name, leaf) if leaf else os.path.join(out, name)
            if leaf and os.path.isfile(path):
                st = os.stat(path)
                results.append((name, st.st_mtime_ns, st.st_size))
    # an edit writes a step's file in place, leaving the workflow file as it was
    inputs, inputs_from = _input_stats(req.view), None
    if req.inputs_from:
        inputs_from = (req.inputs_from, _input_stats(req.inputs_from))
    top = os.path.join(out, "workflow_result.json")
    top_stat = os.stat(top).st_mtime_ns if os.path.isfile(top) else 0
    return (workflow.path, own.st_mtime_ns, own.st_size, tuple(results), top_stat,
            tuple(workflow.module_library_dirs or ()), os.environ.get("CIRCULATORY_AUTOGEN_SRC", ""),
            inputs, req.view, bool(req.inputs), inputs_from)


def _workflow_http(fn, *args, **kwargs):
    """Call into the workflow manager, mapping its failures to HTTP errors."""
    try:
        return fn(*args, **kwargs)
    except workflow_manager.WorkflowUnavailable as exc:
        raise HTTPException(status_code=501, detail=str(exc)) from exc
    except workflow_manager.UnsetParameters as exc:
        # CA's message, and the step and parameters, for the protocol editor to open on
        raise HTTPException(status_code=422, detail={
            "message": str(exc), "unset_parameters": exc.as_dict()}) from exc
    except workflow_manager.WorkflowError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


def _open_workflow_file(path: str, outputs_dir: str, uploaded: bool = False,
                        dropped_libraries: list[str] | None = None) -> dict:
    """Open the workflow at ``path``. An ``uploaded`` one is described with
    ``upload_hint`` while files it names relative to its own folder are not there, and
    naming the relative module library folders taken out of it (``dropped_libraries``)."""
    loaded = _workflow_http(workflow.load, path, "", list(_module_library_dirs))
    output_dir = workflow_manager.default_output_dir(
        path, outputs_dir, loaded["name"], str(UPLOAD_DIR))
    workflow.output_dir = output_dir
    workflow.opened_in = os.path.abspath(outputs_dir) if outputs_dir else None
    if uploaded:
        workflow.upload_missing = workflow_manager.missing_relative_files(
            path, list(_module_library_dirs))
        workflow.upload_libraries = list(dropped_libraries or [])
    return _workflow_http(workflow.describe)


@app.get("/api/workflow")
def workflow_describe() -> dict:
    """The open workflow: its file, which parameter of each step lands where, and
    where each step stands in the run directory."""
    return _with_warm_up(_workflow_http(workflow.describe))


def _with_warm_up(described: dict) -> dict:
    """A described workflow, its tabs being built in the background (:func:`_warm_views`),
    with what that build is doing as ``warm_up`` when it is doing anything."""
    warm_up = _warm_views()
    return {**described, "warm_up": warm_up} if warm_up else described


@app.post("/api/workflow/load")
def workflow_load(req: WorkflowLoadRequest) -> dict:
    """Open a calibration_workflow.json, or reopen a workflow run directory.

    A run directory is a workflow *run*: CA stored the workflow it ran there,
    beside every step's results, so reopening it brings back both.
    """
    if bool(req.path.strip()) == bool(req.run_dir.strip()):
        raise HTTPException(status_code=422, detail="give a workflow path or a run_dir")
    outputs_dir = _working_dir_arg(req.config_outputs_dir) or ""
    if req.run_dir.strip():
        _workflow_http(workflow.load_run, req.run_dir.strip(), list(_module_library_dirs))
        workflow.opened_in = os.path.abspath(outputs_dir) if outputs_dir else None
        described = _workflow_http(workflow.describe)
    else:
        described = _open_workflow_file(req.path.strip(), outputs_dir)
        study_workflow.remember_workflow(outputs_dir, req.path.strip())
    return _with_warm_up(described)


class WorkflowNewRequest(BaseModel):
    #: The study whose model is the new workflow's target.
    model_id: str
    #: The user's working dir, where the workflow is written.
    config_outputs_dir: str = ""


@app.post("/api/workflow/new")
def workflow_new(req: WorkflowNewRequest) -> dict:
    """Start a new workflow of the study's model with no steps yet, and open it, so New step
    can put boxes on its chart before any run (#512). The first run or form that makes a
    step makes it a workflow CA accepts (``study_workflow.create_empty``)."""
    working = _working_dir_arg(req.config_outputs_dir)
    if not working:
        raise HTTPException(status_code=422, detail=(
            "choose a working dir first: a workflow is written into it"))
    record = _get_model(req.model_id)
    running = _study_running_step()
    if workflow.busy or running:
        raise HTTPException(status_code=409, detail=(
            f"step {running or 'a step'} of a workflow is running; start a new one when it "
            f"has finished"))
    _bind_working_dir(record, working)
    model_type = engine.model_type
    model_path = getattr(record, "study_target", None) or (
        str(record.path) if model_type == "external_python" else _run_model_file(record))
    if model_path == str(record.path) and record.generated_model:
        config = {"model_path": model_path}
        _keep_generated_model(record, working, config)
        model_path = config["model_path"]
    try:
        target = study_workflow.target_model(model_path, model_type)
        if target is None:
            raise HTTPException(status_code=422, detail=(
                f"a {model_type} model has no workflow form, so it cannot be a workflow's "
                f"target"))
        with study_workflow.lock():
            path = study_workflow.create_empty(working, target)
    except (study_workflow.StudyWorkflowError, ValueError, OSError) as exc:
        raise HTTPException(status_code=422, detail=f"the new workflow: {exc}") from exc
    described = _open_workflow_file(path, working)
    study_workflow.remember_workflow(working, path)
    return _with_warm_up(described)


@app.post("/api/workflow/upload")
async def workflow_upload(file: UploadFile = File(...), config_outputs_dir: str = "") -> dict:
    """Open an uploaded calibration_workflow.json (one a browser cannot name a path for).

    Kept under ``<working dir>/inputs/workflows/<name>/<stamp>/`` (the uploads directory
    when no working dir is set), where paths relative to the original file mean nothing: an
    uploaded workflow must name its steps' files (and any module library) by absolute
    path, or be packed with them (an OMEX). One that names files relative to its own folder
    still opens, with ``upload_hint`` naming the missing files and saying to open it with
    Browse instead. Module library folders it names relative to its own folder are taken
    out of the kept copy (never searched) and named too; library modules are looked up in
    the libraries set in Settings.
    """
    blob = await file.read()
    try:
        raw = json.loads(blob)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"not a JSON file: {exc}") from exc
    dropped = workflow_manager.drop_relative_libraries(raw)
    if dropped:
        blob = json.dumps(raw, indent=2).encode()
    work = _working_dir_arg(config_outputs_dir)
    stem = _display_stem(Path(file.filename or "").stem, "workflow")
    directory = _workflow_input_dir(uuid.uuid4().hex)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / workflow_manager.WORKFLOW_FILE_NAME
    path.write_bytes(blob)
    return _open_workflow_file(str(_keep_workflow(work, stem, path)), work or "", uploaded=True,
                               dropped_libraries=dropped)


@app.post("/api/workflow/close")
def workflow_close() -> dict:
    """Close the open workflow; a run just cancelled is given a few seconds to stop."""
    workflow.wait_stopped(10)
    if workflow.busy:
        raise HTTPException(status_code=409, detail="a workflow is running; cancel it first")
    workflow.reset()
    return {"loaded": False}


class WorkflowWorkingDirRequest(BaseModel):
    #: The working dir the user has just chosen; "" when it was cleared.
    config_outputs_dir: str = ""
    #: What to do with a workflow the user opened that would close: "" asks (``would_close``),
    #: "bring" copies it into the new working dir and reopens it there, "close" closes it.
    action: Literal["", "bring", "close"] = ""


def _workflow_runs_in(directory: str | None) -> bool:
    """Whether the open workflow's run directory is inside ``directory``."""
    if not directory or not workflow.output_dir:
        return False
    root = os.path.abspath(directory)
    run_dir = os.path.abspath(workflow.output_dir)
    return os.path.commonpath([root, run_dir]) == root


def _stays_open_in(directory: str | None) -> bool:
    """Whether the open workflow stays open when ``directory`` is the working dir.

    A study workflow stays only if it is this folder's. A workflow the user opened stays
    where it runs, and in the working dir it was opened in (a reload) unless that folder has
    a study workflow of its own to show instead; another working dir closes it.
    """
    if not workflow.loaded:
        return False
    folder = study_workflow.working_dir_of(workflow.path)
    if folder:
        return bool(directory) and os.path.abspath(folder) == os.path.abspath(directory)
    if _workflow_runs_in(directory):
        return True
    own = study_workflow.workflow_path(directory) if directory else None
    opened_here = bool(directory) and workflow.opened_in == os.path.abspath(directory)
    return opened_here and not (own and os.path.isfile(own))


@app.post("/api/workflow/working-dir")
def workflow_working_dir(req: WorkflowWorkingDirRequest) -> dict:
    """Follow a change of working dir: the workflow open is that folder's.

    An open workflow that does not stay (``_stays_open_in``) is closed, and this folder's
    study workflow opened when it has one. A running workflow stays open. A workflow the
    user opened is not closed without asking: with no ``action`` it stays open and the
    answer carries ``would_close`` for the app to ask "bring" or "close".
    """
    directory = _working_dir_arg(req.config_outputs_dir)
    own = study_workflow.workflow_path(directory) if directory else None
    own = own if own and os.path.isfile(own) else None
    if workflow.busy:
        return _workflow_http(workflow.describe)
    if workflow.loaded and not _stays_open_in(directory):
        user_opened = not study_workflow.working_dir_of(workflow.path)
        if user_opened and directory and req.action == "":
            return {**_workflow_http(workflow.describe), "would_close": {
                "to": os.path.abspath(directory), "opened_in": workflow.opened_in,
                "name": workflow.name or Path(workflow.path).stem,
                "results": workflow.output_dir if workflow.output_dir
                and os.path.isdir(workflow.output_dir) else None,
                "study_workflow": own}}
        if user_opened and directory and req.action == "bring":
            return _bring_workflow(directory)
        workflow.reset()
    if own and not workflow.loaded:
        try:
            _open_workflow_file(own, directory)
        except HTTPException:
            pass
    return _workflow_http(workflow.describe)


def _named_from(value, home: Path, copy: Path):
    """``value`` (a workflow's JSON) for its copy in ``copy``: a path relative to ``home``
    whose file was not copied with it (``../model.cellml``) made absolute."""
    if isinstance(value, dict):
        return {k: _named_from(v, home, copy) for k, v in value.items()}
    if isinstance(value, list):
        return [_named_from(v, home, copy) for v in value]
    if not isinstance(value, str) or not value or os.path.isabs(value):
        return value
    source = home / value
    # a bare word that is also a folder's name (a step's id) is not a path
    is_path = os.path.isfile(source) or (os.path.isdir(source) and ("/" in value or value == ".."))
    # "../x" from the copy could meet another file: only what is inside it counts as copied
    copied = os.path.normpath(copy / value).startswith(f"{copy}{os.sep}") and (copy / value).exists()
    return os.path.normpath(source) if is_path and not copied else value


def _bring_workflow(directory: str) -> dict:
    """Copy the open workflow into ``directory`` (``inputs/workflows/<name>/<stamp>/``)
    with the files beside it, except its results, and reopen it there, so its runs go to
    that working dir. Earlier results stay where they are."""
    path = Path(workflow.path).absolute()
    home = path.parent
    left = {os.path.abspath(d) for d in (workflow.output_dir, directory) if d}
    name = _display_stem(workflow.name or path.stem, "workflow")
    stage = _workflow_input_dir(uuid.uuid4().hex).absolute()
    try:
        if str(home) in left:  # a run's own folder: all of it is results
            stage.mkdir(parents=True)
        else:
            shutil.copytree(home, stage, ignore=lambda folder, names: [
                n for n in names if os.path.join(folder, n) in left])
        raw = json.loads(path.read_text(encoding="utf-8"))
        named = _named_from(raw, home, stage)
        if named != raw or not (stage / path.name).exists():
            (stage / path.name).write_text(json.dumps(named, indent=2), encoding="utf-8")
        kept = _keep_workflow(directory, name, stage / path.name)
    except (OSError, ValueError, working_dir.WorkingDirUnavailable) as exc:
        raise HTTPException(status_code=422, detail=f"could not copy the workflow: {exc}") from exc
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    workflow.reset()
    return _with_warm_up(_open_workflow_file(str(kept), directory))


class WorkflowUpdateRequest(BaseModel):
    #: The archive's workflow, as the import offered it (``calibration_workflow.path``).
    archive_workflow: str
    #: The working dir: the workflow updated must be in it, and its backup goes there.
    working_dir: str


@app.post("/api/workflow/update_from_archive")
def workflow_update_from_archive(req: WorkflowUpdateRequest) -> dict:
    """Bring the workflow a returning archive was sent from up to date with it (#640):
    the files the archive changed since the send, where that workflow keeps them, the
    ones replaced backed up (``workflow_origin.update``). The workflow is then opened."""
    if workflow.busy:
        raise HTTPException(status_code=409, detail="a workflow is running; wait for it to finish")
    directory = _working_dir_arg(req.working_dir)
    try:
        report = workflow_origin.update(
            req.archive_workflow, working_dir=directory or "",
            fallback_libraries=settings_store.load().get("module_library_dirs") or [])
    except workflow_origin.WorkflowOriginError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return report


@app.get("/api/workflow/list")
def workflow_list(config_outputs_dir: str = "") -> dict:
    """The working dir's workflows (``study_workflow.list_workflows``), the most recently
    written first, and which one is open."""
    directory = _working_dir_arg(config_outputs_dir)
    found = study_workflow.list_workflows(directory) if directory else []
    return {"workflows": found, "open": workflow.path if workflow.loaded else None}


def _editable_workflow() -> str:
    """The open workflow's file, when no run is using it; else an HTTP error."""
    if not workflow.loaded or not workflow.path:
        raise HTTPException(status_code=422, detail="no workflow is open")
    running = _study_running_step()
    if workflow.busy or running:
        raise HTTPException(status_code=409, detail=(
            f"step {running or 'a step'} of the workflow is running; change the workflow "
            f"when it has finished"))
    return workflow.path


def _reopen_edited(path: str) -> dict:
    """Re-read the edited workflow into the Workflow view, its run directory kept."""
    output_dir = workflow.output_dir
    loaded = _workflow_http(workflow.load, path, "", list(_module_library_dirs))
    workflow.output_dir = output_dir or workflow_manager.default_output_dir(
        path, study_workflow.working_dir_of(path) or "", loaded["name"], str(UPLOAD_DIR))
    return _with_warm_up(_workflow_http(workflow.describe))


@app.get("/api/workflow/edge")
def workflow_edge(source: str, target: str, key: str = "") -> dict:
    """What passes along one arrow of the open workflow's chart: the values a step fixes in
    the next, the distribution it gives as a prior, the point an analysis is at, the emulator,
    the model, or the values merged into the target (``workflow_edges.edge_detail``)."""
    import workflow_edges  # noqa: PLC0415

    if not workflow.loaded or not workflow.path:
        raise HTTPException(status_code=422, detail="no workflow is open")
    try:
        raw = study_workflow.read_raw(workflow.path)
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=f"cannot read {workflow.path}: {exc}") from exc
    return workflow_edges.edge_detail(workflow.output_dir or "", raw, source, target, key)


@app.get("/api/workflow/target_modules")
def workflow_target_modules() -> dict:
    """The module versions the open workflow's target uses, each a model a new step can
    analyse alone (``WorkflowManager.target_modules``)."""
    if not workflow.loaded:
        raise HTTPException(status_code=422, detail="no workflow is open")
    try:
        return {"modules": workflow.target_modules()}
    except (workflow_manager.WorkflowError, workflow_manager.WorkflowUnavailable) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/workflow/step/delete")
def workflow_step_delete(req: WorkflowStepDeleteRequest) -> dict:
    """Delete a step of the open workflow; the steps that took values from it stay, on the
    model's own values in their place (``study_workflow.delete_plan``).

    When other steps would lose values, or go too (a reduction without its sensitivity
    step), nothing changes until the request is made again with ``confirm``: ``applied`` is
    false, ``deleted`` names every step that would go and each ``dropped`` reference names
    its ``parameters`` (those that revert). The steps' results stay in the run directory.
    """
    import workflow_edges  # noqa: PLC0415

    path = _editable_workflow()
    with study_workflow.lock():
        try:
            raw = study_workflow.read_raw(path)
            result = study_workflow.delete_step(path, req.step, confirm=req.confirm)
            for change in result["dropped"]:
                change["parameters"] = workflow_edges.values_passed(
                    workflow.output_dir or "", raw, change["from"], change["step"],
                    change["key"])
            if result["applied"]:
                import workflow_layout  # noqa: PLC0415

                workflow_layout.forget(path, result.get("deleted") or [req.step])
                for step in result.get("deleted") or [req.step]:
                    for directory in _drop_dirs(path, step):
                        tab_drops.delete(directory, path, step)
        except (study_workflow.StudyWorkflowError, OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    described = _reopen_edited(path) if result["applied"] else _workflow_http(workflow.describe)
    return {**result, "workflow": described}


class NewWindowRequest(BaseModel):
    #: The working dir the new window opens on.
    working_dir: str = ""


@app.post("/api/window/new")
def window_new(req: NewWindowRequest) -> dict:
    """Start a second CUFLynx server on a free port for another working dir, so a run here
    keeps going on this one (``new_window.start``); returns ``{url}``, which the page opens
    in a new tab from a link the user clicks."""
    import new_window  # noqa: PLC0415

    try:
        return {"url": new_window.start(req.working_dir.strip())}
    except (new_window.NewWindowError, OSError) as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/workflow/step/copy")
def workflow_step_copy(req: WorkflowStepDeleteRequest) -> dict:
    """Paste a copy of a step of the open workflow right below it on the chart, with its own
    copies of the step's data files (``study_workflow.copy_step``). Returns the workflow, and
    the copy's id as ``copied``."""
    import workflow_layout  # noqa: PLC0415

    path = _editable_workflow()
    with study_workflow.lock():
        try:
            new = study_workflow.copy_step(path, req.step)
            workflow_layout.place_below(path, req.step, new)
        except (study_workflow.StudyWorkflowError, OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {**_reopen_edited(path), "copied": new}


@app.post("/api/workflow/step/rename")
def workflow_step_rename(req: WorkflowStepRenameRequest) -> dict:
    """Rename a step of the open workflow, and every reference to it; its results folder in
    the run directory moves with it, so it keeps its results
    (``study_workflow.rename_step``)."""
    path = _editable_workflow()
    with study_workflow.lock():
        try:
            study_workflow.rename_step(path, req.step, req.to, workflow.output_dir or None)
            import workflow_layout  # noqa: PLC0415

            workflow_layout.rename(path, req.step, req.to.strip())
            for directory in _drop_dirs(path, req.step):
                tab_drops.rename(directory, path, req.step, req.to.strip())
            _rename_open_step(path, req.step, req.to.strip())
        except (study_workflow.StudyWorkflowError, OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _reopen_edited(path)


@app.post("/api/workflow/step/settings")
def workflow_step_settings(req: WorkflowStepSettingsRequest) -> dict:
    """Change a calibration step's settings (its method, optimiser options, DEBUG) without
    running it: the panel's settings as a run from the Calibration panel writes them
    (``_calibration_step_extra``), set over the step's own, so its solve, funcs and the
    optimiser options the panel does not show (a prior's objective) stay. CA checks the
    workflow before it is written; the step is then stale."""
    path = _editable_workflow()
    with study_workflow.lock():
        try:
            raw = study_workflow.read_raw(path)
        except (OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=f"cannot read {path}: {exc}") from exc
        step = next((s for s in raw.get("steps") or [] if s.get("id") == req.step_id), None)
        if step is None:
            raise HTTPException(status_code=404,
                                detail=f"the workflow has no step {req.step_id!r}")
        kind = step.get("kind") or "calibration"
        if kind != "calibration":
            raise HTTPException(status_code=422, detail=(
                f"step {req.step_id} is a {kind} step: only a calibration step's settings "
                f"are set here so far"))
        old = step.get("settings") or {}
        extra = _calibration_step_extra(req.settings, old.get("model_type") or "cellml")
        options = {**(old.get("optimiser_options") or {}), **extra["optimiser_options"]}
        debug = bool(req.settings.get("DEBUG"))
        # as _study_settings writes them: CA reads the debug_ options under DEBUG
        changes = {**extra, "optimiser_options": options, "DEBUG": True if debug else None,
                   "debug_optimiser_options": dict(options) if debug else None}
        try:
            study_workflow.set_step_settings(path, req.step_id, changes)
        except study_workflow.UnknownStepError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except (study_workflow.StudyWorkflowError, OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _reopen_edited(path)


class WorkflowDescriptionRequest(BaseModel):
    #: The workflow's description; empty removes it.
    description: str = ""


@app.post("/api/workflow/description")
def workflow_description(req: WorkflowDescriptionRequest) -> dict:
    """Set the open workflow's description (its file's ``description``; empty removes it),
    checked by CA (``study_workflow.set_description``)."""
    path = _editable_workflow()
    with study_workflow.lock():
        try:
            study_workflow.set_description(path, req.description)
        except (study_workflow.StudyWorkflowError, OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _reopen_edited(path)


class WorkflowLinkRequest(BaseModel):
    #: The step (or draft) the arrow leaves, and the one it points at.
    source: str
    target: str
    #: CA's key: what the target takes from the source (fixed_from, priors_from, ...).
    key: str
    #: A list key's options: a prior's kind / inflate / parameters, a fixed arrow's parameters.
    options: dict | None = None
    #: The arrow's key before this change, when changing what it passes.
    old_key: str | None = None


class WorkflowPositionRequest(BaseModel):
    node: str
    col: int
    row: float


class WorkflowPositionsRequest(BaseModel):
    #: {id: {col, row}}: several boxes at once (a new column made in a gap).
    positions: dict[str, dict]


class WorkflowChooseParametersRequest(BaseModel):
    #: The model box this makes a reduction chosen by hand, or (``step_id``) the reduction
    #: it changes, choosing from that step's own params_for_id.
    draft: str | None = None
    step_id: str | None = None
    #: The study whose params_for_id holds the candidates.
    model_id: str
    #: Labels of the entries kept (``reduction_candidates``' names).
    parameters: list[str]
    reason: str


class WorkflowSweepRequest(BaseModel):
    #: The new step (a Simulate or Sweep box, or a model box's Simulation) this makes.
    draft: str | None = None
    #: Or the simulate or sweep step this edits in place (exactly one of the two).
    step_id: str | None = None
    #: The protocol's obs_data file; absent: the study's (``model_id``) current obs_data.
    obs_data: str | None = None
    model_id: str | None = None
    outputs: list[str] = []
    #: {"<vessel>/<param>": CA's sweep_range}; empty: one run (CA's simulate step).
    parameters: dict = {}
    design: str | None = None
    zip: list[list[str]] | None = None
    #: The solver's output step; absent: the step the app's solver uses now.
    dt: float | None = None


class WorkflowDraftRequest(BaseModel):
    #: Where the new box goes (absent: the chart places it).
    col: int | None = None
    row: float | None = None
    #: Dropped after the target: a sweep on the merged target.
    on_target: bool = False
    #: A model box: the step's model as the workflow file writes it.
    model: dict | str | None = None
    #: An action box (workflow_layout.ACTIONS): set by hand, combine.
    action: str | None = None
    #: A draft to delete.
    draft: str | None = None


class WorkflowSetValuesRequest(BaseModel):
    #: The action box this makes a set step, or (``step_id``) the set step it rewrites.
    draft: str | None = None
    step_id: str | None = None
    #: [{parameter, value, reason}]
    entries: list[dict]
    point: bool = False


class WorkflowSharedFitRequest(BaseModel):
    step_id: str
    #: groups of target values ("vessel/param") the step fits as one value each
    tie: list[list[str]] = []
    #: CA's param_id_method, and the optimiser options set over the step's own
    param_id_method: str | None = None
    optimiser_options: dict = {}


class WorkflowCombineRequest(BaseModel):
    draft: str
    #: CA's combine.method: best_fit or mean
    method: str = "best_fit"


class WorkflowSharedFitMakeRequest(BaseModel):
    draft: str


class WorkflowFigureRequest(BaseModel):
    #: The figure action box this makes, or the figure step this edits (exactly one).
    draft: str | None = None
    step_id: str | None = None
    #: ``<script>:<function>``, the script relative to the workflow file
    function: str
    #: {parameter: {kind, step}}
    inputs: dict = {}
    description: str = ""


class WorkflowFigureScriptRequest(BaseModel):
    #: the script's name beside the workflow (``figures/<name>.py``)
    name: str
    #: to open: the inputs ({parameter: {kind, step}}) and description a new one's template
    #: takes; to plot: the function and the inputs it is called with
    inputs: dict = {}
    description: str = ""
    #: to write or plot: the script's text
    text: str | None = None
    function: str = ""


def _one_step(draft: str | None, step_id: str | None) -> None:
    """A form makes a new step (``draft``) or edits one (``step_id``): exactly one."""
    if bool(draft) == bool(step_id):
        raise HTTPException(status_code=422, detail=(
            "give either the new step (draft) or the step to edit (step_id)"))


def _layout_edit(fn, *args, **kwargs) -> dict:
    """Run a workflow_layout change on the open workflow; the Workflow view's description."""
    import workflow_layout  # noqa: PLC0415

    path = _editable_workflow()
    with study_workflow.lock():
        try:
            getattr(workflow_layout, fn)(path, *args, **kwargs)
        except (study_workflow.StudyWorkflowError, OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _reopen_edited(path)


@app.post("/api/workflow/link")
def workflow_link(req: WorkflowLinkRequest) -> dict:
    """Draw or change an arrow: ``target`` takes ``source`` by ``key``. Between two steps it
    goes into the workflow file, checked by CA; with a new step (a draft) at either end it
    waits until the draft is a step (``workflow_layout.set_link``)."""
    return _layout_edit("set_link", req.source, req.target, req.key, req.options, req.old_key)


@app.post("/api/workflow/link/delete")
def workflow_link_delete(req: WorkflowLinkRequest) -> dict:
    return _layout_edit("remove_link", req.source, req.target, req.key)


@app.post("/api/workflow/position")
def workflow_position(req: WorkflowPositionRequest) -> dict:
    """Where a box sits on the chart: its column and its order there (the layout only)."""
    return _layout_edit("set_position", req.node, req.col, req.row)


@app.post("/api/workflow/draft")
def workflow_draft(req: WorkflowDraftRequest) -> dict:
    """A new step on the chart, to place and draw arrows to; a panel's run with
    ``workflow_target {mode: "new_step", draft}`` makes it a step of that run's kind.
    ``draft`` in the response is its id."""
    import workflow_layout  # noqa: PLC0415

    path = _editable_workflow()
    with study_workflow.lock():
        try:
            draft = workflow_layout.add_draft(path, req.col, req.row, on_target=req.on_target,
                                              model=req.model, action=req.action)
        except study_workflow.StudyWorkflowError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {**_reopen_edited(path), "draft": draft}


class WorkflowColumnRequest(BaseModel):
    #: The stage column, in the layout's numbering.
    col: int
    #: Its name; empty gives it back its own ("Stage n").
    name: str = ""


@app.post("/api/workflow/column")
def workflow_column(req: WorkflowColumnRequest) -> dict:
    """Name a stage column of the chart (the layout only)."""
    return _layout_edit("set_column_name", req.col, req.name)


class WorkflowColumnShiftRequest(BaseModel):
    #: Where a new column went: every name from this column on moves one on.
    from_col: int


@app.post("/api/workflow/column/shift")
def workflow_column_shift(req: WorkflowColumnShiftRequest) -> dict:
    """A new stage dropped in a gap: the column names right of it move with their boxes."""
    return _layout_edit("shift_column_names", req.from_col)


@app.post("/api/workflow/positions")
def workflow_positions(req: WorkflowPositionsRequest) -> dict:
    """Several boxes placed at once: a box dropped in the gap between two columns makes a
    new column, and the boxes right of it move one column on."""
    return _layout_edit("set_positions", req.positions)


@app.post("/api/workflow/sweep")
def workflow_sweep(req: WorkflowSweepRequest) -> dict:
    """Make a Simulate or Sweep box (after the target, or a model box's Simulation) a step:
    CA's ``simulate`` step when no parameter is swept, else its ``sweep`` step
    (``workflow_layout.make_sweep``), checked by CA. The workflow's Run runs it. With
    ``step_id``, that simulate or sweep step is edited in place, keeping its own obs_data
    unless one is given."""
    _one_step(req.draft, req.step_id)
    obs = req.obs_data
    if not obs and req.model_id and not req.step_id:
        record = _get_model(req.model_id)
        obs = str(record.obs_path) if record.obs_path else None
    if not obs and not req.step_id:
        raise HTTPException(status_code=422, detail=(
            "a simulation needs a protocol: load an obs_data in the study, or give its file"))
    dt = req.dt if req.dt is not None else engine.dt
    return _layout_edit("make_sweep", req.draft, obs_data=obs, outputs=req.outputs,
                        parameters=req.parameters, design=req.design, zip_groups=req.zip,
                        settings={"dt": float(dt)} if dt else None, step_id=req.step_id)


@app.post("/api/workflow/set_values")
def workflow_set_values(req: WorkflowSetValuesRequest) -> dict:
    """Make a Set values by hand action box a set step: each value with its reason, checked
    by CA (a red set-by-hand box)."""
    return _layout_edit("make_set", req.draft, req.entries, point=req.point,
                        step_id=req.step_id)


@app.get("/api/workflow/reduction_candidates")
def workflow_reduction_candidates(model_id: str = "", step_id: str = "") -> dict:
    """The study's params_for_id entries a reduction chosen by hand can keep, named as CA
    names them, with their bounds; with ``step_id``, those of that reduction step's own
    params_for_id (its Edit settings, #517)."""
    import workflow_layout  # noqa: PLC0415

    try:
        if step_id:
            path = workflow_layout.step_params_for_id(_editable_workflow(), step_id)
        else:
            record = _get_model(model_id)
            if record.params_path is None:
                raise HTTPException(status_code=422,
                                    detail="load the params_for_id to choose from")
            path = str(record.params_path)
        return {"params_for_id": Path(path).name,
                "candidates": workflow_layout.reduction_candidates(path)}
    except study_workflow.StudyWorkflowError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/workflow/choose_parameters")
def workflow_choose_parameters(req: WorkflowChooseParametersRequest) -> dict:
    """Make a model box's Choose parameters a reduction chosen by hand (CA's manual
    reduction, an orange box): the study's params_for_id entries ticked, and why."""
    record = _get_model(req.model_id)
    return _layout_edit("make_manual_reduction", req.draft,
                        str(record.params_path) if record.params_path else "",
                        req.parameters, req.reason, step_id=req.step_id)


class WorkflowCalibrateReductionRequest(BaseModel):
    #: The reduction whose kept parameters a new calibration fits.
    step_id: str


@app.post("/api/workflow/calibrate_reduction")
def workflow_calibrate_reduction(req: WorkflowCalibrateReductionRequest) -> dict:
    """An orange box's Calibrate these: a model box right of the reduction, taking its kept
    parameters (``params_for_id_from``), for the Calibration tab's next run to make
    (``workflow_layout.calibrate_reduction``). ``draft`` in the response is its id."""
    import workflow_layout  # noqa: PLC0415

    path = _editable_workflow()
    with study_workflow.lock():
        try:
            draft = workflow_layout.calibrate_reduction(path, req.step_id)
        except (study_workflow.StudyWorkflowError, OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {**_reopen_edited(path), "draft": draft}


class WorkflowReductionAdoptRequest(BaseModel):
    model_id: str
    #: The reduction whose kept parameters become the study's params_for_id.
    step_id: str


@app.post("/api/workflow/reduction/adopt")
def workflow_reduction_adopt(req: WorkflowReductionAdoptRequest) -> dict:
    """Make the parameters a reduction of the open workflow keeps the study's params_for_id
    (``workflow_layout.reduction_kept``), stored as an upload is: what a calibration taking it
    fits shows in the study and its run needs one. Returns the upload's shape."""
    import workflow_layout  # noqa: PLC0415

    record = _get_model(req.model_id)
    path = _editable_workflow()
    try:
        doc = workflow_layout.reduction_kept(path, req.step_id)
    except (study_workflow.StudyWorkflowError, OSError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    data = (json.dumps(doc, indent=1) + "\n").encode()
    try:
        entries = _param_entries(record, data)
    except ParamsForIdError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    record.params_path = _save_params_file(record, data)
    return {"params": [e.as_dict() for e in entries],
            "filename": f"{req.step_id}_params_for_id.json"}


@app.post("/api/workflow/combine")
def workflow_combine(req: WorkflowCombineRequest) -> dict:
    """Make a Choose a parameter set by cost action box a combine step of the steps drawn
    into it (CA's ``kind: combine``), checked by CA. The workflow's Run runs it."""
    return _layout_edit("make_combine", req.draft, req.method)


@app.post("/api/workflow/shared_fit/make")
def workflow_shared_fit_make(req: WorkflowSharedFitMakeRequest) -> dict:
    """Make a Fit calibrations together action box one shared fit step, the calibrations drawn
    into it its parts (``workflow_layout.make_shared_fit``); its ties and optimiser are then set
    with ``/api/workflow/shared_fit``."""
    return _layout_edit("make_shared_fit", req.draft)


@app.post("/api/workflow/shared_fit")
def workflow_shared_fit(req: WorkflowSharedFitRequest) -> dict:
    """Set a shared fit step's ties and its optimiser (its method, and options set over the
    step's own), checked by CA (``study_workflow.set_shared_fit``)."""
    path = _editable_workflow()
    with study_workflow.lock():
        try:
            raw = study_workflow.read_raw(path)
        except (OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=f"cannot read {path}: {exc}") from exc
        step = next((s for s in raw.get("steps") or [] if s.get("id") == req.step_id), None)
        if step is None:
            raise HTTPException(status_code=404,
                                detail=f"the workflow has no step {req.step_id!r}")
        old = (step.get("settings") or {}).get("optimiser_options") or {}
        options = {**old, **{k: v for k, v in req.optimiser_options.items() if v is not None}}
        changes = {"optimiser_options": options or None}
        if req.param_id_method:
            changes["param_id_method"] = req.param_id_method
        try:
            study_workflow.set_shared_fit(path, req.step_id, req.tie, changes)
        except study_workflow.UnknownStepError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except (study_workflow.StudyWorkflowError, OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        described = _reopen_edited(path)
        # CA checks a tie's names when it plans, not when it parses: a plan that fails puts
        # the file back
        if described.get("plan_error"):
            study_workflow._write_raw(path, raw)
            _reopen_edited(path)
            raise HTTPException(status_code=422, detail=described["plan_error"])
    return described


@app.get("/api/workflow/figure_functions")
def workflow_figure_functions() -> dict:
    """What a figure action box can draw: libcuflynx's standard figures and the scripts beside
    the workflow, and CA's input kinds (``workflow_layout.figure_functions``)."""
    import workflow_layout  # noqa: PLC0415

    path = _editable_workflow()
    try:
        return workflow_layout.figure_functions(path)
    except (ImportError, AttributeError) as exc:
        raise HTTPException(status_code=422,
                            detail=f"this libcuflynx has no figure steps: {exc}") from exc


@app.post("/api/workflow/figure_step")
def workflow_figure(req: WorkflowFigureRequest) -> dict:
    """Make a figure action box CA's figure step: a function and the step each of its
    parameters reads, checked by CA (script included). The workflow's Run draws it. With
    ``step_id``, that figure step is edited in place."""
    _one_step(req.draft, req.step_id)
    return _layout_edit("make_figure", req.draft, req.function, req.inputs, req.description,
                        step_id=req.step_id)


def _figure_script_call(fn, *args):
    import workflow_layout  # noqa: PLC0415

    try:
        return getattr(workflow_layout, fn)(*args)
    except (study_workflow.StudyWorkflowError, OSError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (ImportError, AttributeError) as exc:
        raise HTTPException(status_code=422,
                            detail=f"this libcuflynx has no figure steps: {exc}") from exc


@app.post("/api/workflow/figure_script/open")
def workflow_figure_script_open(req: WorkflowFigureScriptRequest) -> dict:
    """A figure script beside the workflow to edit (``figures/<name>.py``): its text, or a
    template taking ``inputs`` when there is none yet, and where it is saved. Writes nothing."""
    return _figure_script_call("open_figure_script", _editable_workflow(), req.name,
                               req.inputs, req.description)


@app.post("/api/workflow/figure_script")
def workflow_figure_script_write(req: WorkflowFigureScriptRequest) -> dict:
    """Save a figure script beside the workflow; where, and the figure functions it defines."""
    return _figure_script_call("write_figure_script", _editable_workflow(), req.name,
                               req.text or "")


@app.post("/api/workflow/figure_preview")
def workflow_figure_preview(req: WorkflowFigureScriptRequest) -> dict:
    """The Draw figures form's Plot: save the script (when ``text`` is given), then draw
    ``function`` of it from the open run's results, as the figure step will; ``files``, each
    served by ``GET /api/workflow/figure_preview``."""
    path = _editable_workflow()
    if req.text is not None:
        written = _figure_script_call("write_figure_script", path, req.name, req.text)
    else:
        script, file = _figure_script_call("figure_script", path, req.name)
        written = {"script": script, "path": file}
    names = _workflow_http(workflow.preview_figure, written["path"],
                           req.function or "draw", req.inputs)
    return {**written, "files": names}


@app.get("/api/workflow/figure_preview")
def workflow_figure_preview_file(name: str) -> FileResponse:
    """A file the Draw figures form's last Plot drew, by the name it listed."""
    path = workflow.preview_path(name)
    if path is None:
        raise HTTPException(status_code=404, detail=f"the last plot drew no file {name!r}")
    return FileResponse(path, headers={"Cache-Control": "no-store"})


@app.post("/api/workflow/draft/delete")
def workflow_draft_delete(req: WorkflowDraftRequest) -> dict:
    return _layout_edit("delete_draft", req.draft or "")


@app.post("/api/workflow/step/move")
def workflow_step_move(req: WorkflowStepMoveRequest) -> dict:
    """Move a step of the open workflow to another position. CA runs every step after the
    steps it takes from, so a move that would put a step above one of those is refused."""
    path = _editable_workflow()
    with study_workflow.lock():
        try:
            study_workflow.move_step(path, req.step, req.index)
        except (study_workflow.StudyWorkflowError, OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _reopen_edited(path)


@app.get("/api/workflow/step/model")
def workflow_step_model(step_id: str) -> dict:
    """The model a step of the open workflow was last loaded as (``model_id``: its own tab, or
    the target's with its inputs), without loading it; null when it has not been, or no longer
    is. Settings kept for a step that is not the open study are written on it."""
    for (path, view, inputs, inputs_from), model_id in reversed(_tab_models.items()):
        if path == workflow.path and inputs and model_id in _models \
                and step_id in (view, inputs_from):
            return {"model_id": model_id}
    return {"model_id": None}


def _bind_tab_dir(result: dict, config_outputs_dir: str | None) -> None:
    """Give an opened tab's study the working dir it is opened with (kept when none is
    given), here and not in the cached view, which the warm-up builds with none: a drop on
    the tab is stored there, and that working dir's last one opens
    (:func:`_open_stored_drops`)."""
    record = _models[result["model_id"]]
    record.working_dir = _working_dir_arg(config_outputs_dir) or record.working_dir
    _open_stored_drops(record, result)


@app.post("/api/workflow/view")
def workflow_view(req: WorkflowViewRequest) -> dict:
    """Load one tab of the workflow -- a step, the target, or a library module no step uses
    yet -- as the current study (see :func:`_workflow_view`)."""
    if req.module is not None:
        req.view = _workflow_http(workflow.module_view, req.module)
    result = _workflow_view(req)
    _bind_tab_dir(result, req.config_outputs_dir)
    _drop_superseded(result["model_id"])
    # Here, not in the cached view: Settings' Max step may have changed since.
    result["warmup_warning"] = _warmup_warning(result["model_id"])
    return result


#: One tab's model is generated at a time: Myokit changes the process's directory while it
#: compiles, and the background warm-up (:func:`_warm_views`) and a click share it.
_view_lock = threading.Lock()
#: Clicks waiting for :data:`_view_lock`: the warm-up starts no box while one waits, so a
#: click waits at most for the box being built.
_clicks_waiting = 0
_clicks_lock = threading.Lock()
#: CA's model of each tab (``workflow.view``) and the folder holding its files, by
#: :func:`_view_key` less whose inputs come with it: the target and every step run on it
#: (``inputs_from``) share one model and differ only in their obs_data and params_for_id.
_workflow_ca_views: dict[tuple, tuple[dict, Path]] = {}


def _workflow_view(req: WorkflowViewRequest, background: bool = False) -> dict:
    """Load one tab of the workflow -- a step, or the target -- as the current study.

    CA builds the model (``workflow_model``): a step's own model with the values its
    earlier steps have calibrated so far fixed in it, or the target with every
    calibrated value. A CellML model is packed with that step's obs_data and
    params_for_id and loaded through :func:`import_omex_bytes`, so a tab behaves exactly
    like a dropped study; an external Python model is loaded as an uploaded ``.py`` is
    (:func:`_load_external_view`), with the values CA wrote for it.
    """
    global _clicks_waiting
    key = _view_key(req)
    cached = _workflow_view_cache.get(key) if key else None
    if cached and cached["model_id"] in _models:
        return copy.deepcopy(cached)
    if _ca_view_kept(key):
        # CA's model is kept: loading it with this tab's inputs compiles nothing (it is a
        # dropped archive's import), so it does not wait for the box the warm-up is building
        return _generate_view(req, key)
    if not background:
        with _clicks_lock:
            _clicks_waiting += 1
    try:
        with _view_lock:
            # the warm-up may have built it while this waited
            cached = _workflow_view_cache.get(key) if key else None
            if cached and cached["model_id"] in _models:
                return copy.deepcopy(cached)
            return _generate_view(req, key)
    finally:
        if not background:
            with _clicks_lock:
                _clicks_waiting -= 1


def _rebased_view(view: dict) -> dict:
    """``view`` with its step's result (and the calibration's ``param_id_output_dir``,
    which CA copies from it) read where the run directory is now: CA hands both over as
    recorded when the step ran (:func:`ca_run_history.rebase_step_paths`)."""
    result = view.get("result")
    if not isinstance(result, dict) or not workflow.output_dir or not result.get("step"):
        return view
    step_dir = os.path.join(workflow.output_dir, str(result["step"]))
    rebased = ca_run_history.rebase_step_paths(result, step_dir)
    if rebased is result:
        return view
    out = {**view, "result": rebased}
    if view.get("param_id_output_dir") == result.get("param_id_output_dir"):
        out["param_id_output_dir"] = rebased.get("param_id_output_dir")
    return out


def _ca_view_kept(key: tuple | None) -> bool:
    """Whether CA's model of the tab ``key`` is kept, its folder still there."""
    kept = _workflow_ca_views.get(key[:-2]) if key else None
    return bool(kept and kept[1].is_dir())


def _ca_view(req: WorkflowViewRequest, key: tuple | None) -> tuple[dict, Path | None]:
    """``(view, scratch)``: CA's model of the tab, the one kept for it
    (:data:`_workflow_ca_views`, :func:`_ca_view_kept`), else generated now. ``scratch`` is a
    folder to delete once the tab is loaded (a model not kept), or None."""
    base = key[:-2] if key else None
    if _ca_view_kept(key):
        return copy.deepcopy(_workflow_ca_views[base][0]), None
    work_dir = UPLOAD_DIR / "workflow_views" / uuid.uuid4().hex
    view = _rebased_view(_workflow_http(workflow.view, req.view, str(work_dir)))
    if base is None:
        return view, work_dir
    # one per tab: a rebuild (after a run, or an edit) replaces the tab's earlier model
    for old in [k for k in _workflow_ca_views if (k[0], k[-1]) == (base[0], base[-1])
                or len(_workflow_ca_views) > 64]:
        shutil.rmtree(_workflow_ca_views.pop(old)[1], ignore_errors=True)
    _workflow_ca_views[base] = (copy.deepcopy(view), work_dir)
    return view, None


def _values_steps(view: str) -> set[str]:
    """The steps whose values of its own parameters the tab of a step shows: itself and the
    one it is analysed at (``result_from``). Another earlier step's are its model's own."""
    step_id = view.partition("/")[0]
    steps = {s.get("id"): s for s in study_workflow.read_raw(workflow.path).get("steps") or []}
    return {step_id, (steps.get(step_id) or {}).get("result_from")}


def _generate_view(req: WorkflowViewRequest, key: tuple | None) -> dict:
    view, work_dir = _ca_view(req, key)
    if req.inputs_from:
        # a step run on the target (a sweep with on_target) has no model of its own: the
        # target's, with the step's own obs_data and params_for_id
        view = {**view, **_workflow_http(workflow.step_input_paths, req.inputs_from)}
    if not req.inputs:
        view = {**view, "obs_data_path": None, "params_for_id_path": None}
    # a shared fit step's part ("step/part") is packed under a name of its own
    prefix = req.view.replace("/", "__")
    try:
        external = (view.get("model") or {}).get("external_model_path")
        if external:
            result = _load_external_view(view, prefix, req.config_outputs_dir)
        else:
            result = _load_cellml_view(view, prefix)
        record = _models[result["model_id"]]
        record.generated_model = not external
        # the target's tab has the inputs of a step on it, which CA names
        step_id = req.inputs_from or (
            view.get("step_id") if view.get("kind") == "target" else req.view)
        if req.inputs and step_id:
            _open_on_step_files(record, view, step_id)
        if external:
            _bind_working_dir(record, _working_dir_arg(req.config_outputs_dir))
    finally:
        if work_dir is not None:
            shutil.rmtree(work_dir, ignore_errors=True)
    record = _models[result["model_id"]]
    record.modifier_runs = load_outputs.modifier_runs(
        workflow.output_dir, None if req.view == "target" else _values_steps(req.view))
    _refresh_param_entries(record, result)
    _workflow_view_models[result["model_id"]] = workflow.path
    workflow.view_models[result["model_id"]] = req.view
    _adopt_step_settings(result["model_id"], req.inputs_from or req.view)
    result["name"] = _view_model_name(view, req.view)
    # A step of a study workflow opened as the study (a block clicked in the workflow): its
    # model is a packed copy, so runs from it name the workflow's own target, or the next
    # run would see another model and start a new workflow instead of changing the step.
    if study_workflow.working_dir_of(workflow.path):
        record = _models[result["model_id"]]
        record.study_target, record.study_model = _own_target(workflow.path)
    result["workflow_view"] = {
        key: view.get(key) for key in (
            "view", "kind", "model", "step_id", "place", "fixed", "calibrated",
            "waiting_for", "stale", "param_id_output_dir", "obs_data_path",
            "params_for_id_path", "shared_fit")
    }
    # The calibration's run directory sits beside its MCMC run's (CA's param_id dir):
    # results are loaded from there, with the calibration's run chosen.
    case_dir = view.get("param_id_output_dir")
    result["workflow_view"]["results_dir"] = os.path.dirname(case_dir) if case_dir else None
    # a shared fit step's part: its outputs at the shared fit, read as a calibration's
    if case_dir and (view.get("result") or {}).get("kind") in ("calibration", "shared_fit"):
        _models[result["model_id"]].opened_calibration = {
            "results_dir": os.path.dirname(case_dir), "step": view.get("step_id"),
            "workflow": workflow.path}
    # A sensitivity, emulation or identifiability step's own results, as a loaded working
    # dir reports them.
    result["workflow_view"]["step_outputs"] = load_outputs.step_outputs(view.get("result"))
    if key:
        _note_tab_model(key, result["model_id"])
    if key and not (view.get("model") or {}).get("external_model_path"):
        if len(_workflow_view_cache) > 64:
            _workflow_view_cache.clear()
        _workflow_view_cache[key] = copy.deepcopy(result)
    return result


#: The thread building every box's study in the background (:func:`_warm_views`).
_warm_thread: threading.Thread | None = None
#: Step kinds with no model of their own, so no tab to build.
_NO_TAB_KINDS = ("reduction", "set", "combine", "figure")
#: Seconds the warm-up may spend without asking. Past it, the warm-up builds one box,
#: predicts the rest from it and stops; the user then builds all, or clicks the boxes
#: wanted. A 240-instance module array takes ~35 s a box, the enterocyte workflow ~3 s.
WARM_BUDGET_S = float(os.environ.get("CUFLYNX_WARM_BUDGET_S", "30"))
#: The warm-up of the open workflow: its ``path``, ``state`` (building, paused, done,
#: declined), whether the user asked for ``everything``, and the ``seconds_per_box`` seen.
_warm: dict = {}


def _tab_views(path: str) -> list[str]:
    """The tabs of a workflow that have a model to build: its steps', then the target."""
    steps = study_workflow.read_raw(path).get("steps") or []
    views = []
    for s in steps:
        if not isinstance(s, dict) or not s.get("id") or s.get("on_target"):
            continue
        kind = s.get("kind") or "calibration"
        if kind == "shared_fit":
            # a shared fit step's tabs are its parts (CA's "step/part" views)
            views += [f"{s['id']}/{part['id']}" for part in s.get("parts") or []
                      if isinstance(part, dict) and part.get("id")]
        elif kind == "uq" and not s.get("obs_data"):
            # a uq step on a shared fit samples its parts together: no model of its own
            continue
        elif kind not in _NO_TAB_KINDS:
            views.append(s["id"])
    return [*views, "target"]


def _view_built(view: str) -> bool:
    key = _view_key(WorkflowViewRequest(view=view))
    cached = _workflow_view_cache.get(key) if key else None
    return bool(cached and cached["model_id"] in _models)


def _warm_status() -> dict | None:
    """What the warm-up of the open workflow is doing, the tabs not built yet (``left``),
    and how long they would take (``predicted_s``) once one box has been timed."""
    if not _warm or _warm.get("path") != workflow.path:
        return None
    try:
        left = [v for v in _tab_views(_warm["path"]) if not _view_built(v)]
    except (OSError, ValueError):
        left = []
    per_box = _warm.get("seconds_per_box")
    return {"state": _warm["state"], "left": left, "seconds_per_box": per_box,
            "predicted_s": round(per_box * len(left), 1) if per_box else None,
            "budget_s": WARM_BUDGET_S}


def _warm_views(everything: bool = False) -> dict | None:
    """Build every box's study of the open workflow in the background, so a click on a box
    finds it ready. One at a time, through the same lock a click takes; it stops when
    another workflow is opened, and a box already built costs nothing. Started whenever
    the workflow is described.

    The first box built is timed. When the rest would take longer than
    :data:`WARM_BUDGET_S`, the warm-up stops there (``paused``) and builds no more until
    the user asks for ``everything`` (``POST /api/workflow/warm-up``). Returns
    :func:`_warm_status`.
    """
    global _warm_thread
    if os.environ.get("CUFLYNX_WARM_VIEWS", "1") == "0":  # off: the test suite
        return None
    if not workflow.loaded or not workflow.output_dir:
        return None
    path = workflow.path
    if _warm.get("path") != path:
        _warm.clear()
        _warm.update(path=path, state="building", everything=False, seconds_per_box=None)
    if everything:
        _warm["everything"] = True
    elif _warm["state"] in ("paused", "declined"):
        return _warm_status()
    if _warm_thread is not None and _warm_thread.is_alive():
        return _warm_status()
    _warm["state"] = "building"

    def warm():
        try:
            views = _tab_views(path)
        except (OSError, ValueError):
            _warm["state"] = "done"
            return
        times: list[float] = []
        for i, view in enumerate(views):
            while _clicks_waiting and workflow.path == path:
                time.sleep(0.05)  # a click goes first
            if workflow.path != path:
                return
            if _view_built(view):
                continue
            if times and not _warm["everything"]:
                left = [v for v in views[i:] if not _view_built(v)]
                if sum(times) / len(times) * len(left) > WARM_BUDGET_S:
                    _warm["state"] = "paused"
                    return
            started = time.monotonic()
            try:
                _workflow_view(WorkflowViewRequest(view=view), background=True)
            except Exception:  # noqa: BLE001  (a box that cannot load says so when clicked)
                continue
            times.append(time.monotonic() - started)
            _warm["seconds_per_box"] = round(sum(times) / len(times), 2)
        _warm["state"] = "done"

    _warm_thread = threading.Thread(target=warm, name="workflow-view-warm-up", daemon=True)
    _warm_thread.start()
    return _warm_status()


class WarmUpRequest(BaseModel):
    # True: build every tab ahead, however long it takes. False: build none ahead (a
    # click still builds its own box).
    everything: bool


@app.get("/api/workflow/warm-up")
def workflow_warm_up_status() -> dict:
    """What the background build of the open workflow's tabs is doing (:func:`_warm_status`)."""
    return {"warm_up": _warm_status()}


@app.post("/api/workflow/warm-up")
def workflow_warm_up(req: WarmUpRequest) -> dict:
    """Build every tab of the open workflow ahead, or none."""
    if not workflow.loaded:
        raise HTTPException(status_code=409, detail="no workflow is open")
    if req.everything:
        return {"warm_up": _warm_views(everything=True)}
    if _warm.get("path") == workflow.path:
        _warm["state"] = "declined"
    return {"warm_up": _warm_status()}


def _view_inputs(view: dict, prefix: str) -> tuple:
    """``(obs, params)`` of a workflow view, each ``(file name, bytes)`` or None. Each keeps
    the step's own file name (``krapivinsky1998_obs_data.json``), so the study shows the files
    the step names; a name that does not say which it is gets the step's prefix instead, as
    the archive importer tells them apart by name."""
    obs = params = None
    if view.get("obs_data_path"):
        path = Path(view["obs_data_path"])
        name = path.name if "obs" in path.name.lower() else f"{prefix}_obs_data.json"
        obs = (name, path.read_bytes())
    if view.get("params_for_id_path"):
        path = Path(view["params_for_id_path"])
        name = (path.name if "param" in path.name.lower()
                else f"{prefix}_params_for_id{path.suffix.lower()}")
        params = (name, path.read_bytes())
    return obs, params


def _view_model_name(view: dict, step: str) -> str:
    """The study's name for a workflow view: the step and its model, ``kir: i_K1 ·
    krapivinsky1998`` (a generated model's own name is the same for every step); a library
    module's tab, which has no step, by its model alone."""
    model = view.get("model") or {}
    if model.get("module_type"):
        label = f"{model['module_type']} · {model.get('parameterisation') or ''}".strip(" ·")
    elif model.get("cellml_model_path") or model.get("external_model_path"):
        label = Path(model.get("cellml_model_path") or model["external_model_path"]).name
    elif model.get("module_array"):
        label = Path(str(model["module_array"])).stem
    else:
        label = ""
    if view.get("kind") == "module":
        # a library module no step uses yet: no step to name, only the module
        return label or step
    return f"{step}: {label}" if label else step


def _load_cellml_view(view: dict, prefix: str) -> dict:
    """A CellML view, packed with its inputs and loaded as an archive."""
    members: dict[str, bytes] = {}
    # The flat model: the generated one imports its _modules / _units files.
    model_path = Path(view.get("flat_model_path") or view["model_path"])
    members[f"{prefix}.cellml"] = model_path.read_bytes()
    members.update(model_derivations.members(model_path, f"{prefix}.cellml"))
    for part in _view_inputs(view, prefix):
        if part:
            members[part[0]] = part[1]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, blob in members.items():
            zf.writestr(name, blob)
    # the workflow's files, read back: not a save of the user's (:func:`_bind_working_dir`)
    return import_omex_bytes(buf.getvalue(), None, source="calibration workflow", saved=False)


def _load_external_view(view: dict, prefix: str, output_dir: str) -> dict:
    """An external Python view, loaded as ``/api/models/upload`` loads a ``.py``.

    CA writes the values the step runs with (its class defaults under every value earlier
    steps gave it) as ``parameters_path``, the model's ``external_parameters_file``. They
    become the model's initial values -- what the sliders and the params_for_id start
    from -- and the file is kept with the study and given to every simulation and run of
    it (``engine.set_external_parameters``), so a parameter with no slider has the step's
    value too.
    """
    blob = Path(view["model_path"]).read_bytes()
    try:
        meta = parse_py_model(blob)
    except PyModelParseError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    model_id = uuid.uuid4().hex
    path = UPLOAD_DIR / f"{model_id}.py"
    path.write_bytes(blob)
    record = _ModelRecord(model_id, path, meta, _remember_prefix(model_id, f"{prefix}.py"))
    _models[model_id] = record
    values_path = None
    if view.get("parameters_path"):
        values = _workflow_http(workflow_manager.external_parameter_values,
                                view["parameters_path"])
        meta.initial_values.update({k: v for k, v in values.items() if k in meta.initial_values})
        values_path = _keep_view_parameters(record, view["parameters_path"], output_dir)
    directory = _working_dir_arg(output_dir)
    if directory:
        # The step's model replaces the study's copy, which is what runs.
        try:
            save_model_module(blob, directory)
        except OSError as exc:
            raise _fs_error(exc, "keep the step's model in", Path(directory),
                            user_dir=True) from exc
    engine.set_external_parameters(model_id, values_path)
    result = {
        "model_id": model_id,
        "warnings": [],
        "name": meta.name,
        "variable_count": meta.variable_count,
        "params": meta.params,
        "odes": meta.odes,
        "model_format": "external_python",
        "model_filename": Path(view["model_path"]).name,
        "obs_data": None,
        "params_for_id": None,
        "converted_from": None,
        "protocol_obs_data": None,
        # The step's values file, and the values it gives each parameter.
        "external_parameters_file": values_path,
        "external_parameters": {k: meta.initial_values[k] for k in meta.params},
    }
    _attach_study_inputs(record, *_view_inputs(view, prefix), result, saved=False)
    return result


def _keep_view_parameters(record: "_ModelRecord", source: str, output_dir: str) -> str:
    """Keep a view's ``external_parameters_file`` with the study (``inputs/model/`` of the
    working dir, else the uploads dir); its path."""
    name = f"{_record_prefix(record)}_parameters.json"
    directory = _working_dir_arg(output_dir)
    if directory:
        try:
            return str(working_dir.store(directory, "model", source, name))
        except OSError as exc:
            raise _fs_error(exc, "keep the step's values in", Path(directory),
                            user_dir=True) from exc
    kept = UPLOAD_DIR / "workflow_values" / record.model_id / name
    kept.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, kept)
    return str(kept)


class WorkflowStepInputRequest(BaseModel):
    step_id: str
    role: str  # obs_data | params_for_id
    content: str


@app.get("/api/workflow/step_input")
def workflow_step_input(step_id: str, role: str) -> dict:
    """A step's obs_data or params_for_id as the workflow names it: ``{path, content}``
    (both null when it names none). A selection step's names the target's instances,
    where the tab's copy (``workflow_view.obs_data_path``) may name ``mod``."""
    return _workflow_http(workflow.step_input, step_id, role)


@app.get("/api/workflow/step_input/save")
def workflow_step_input_save(model_id: str, role: str) -> dict:
    """Where an editor's save (``for_step``) writes the ``role`` input of the study
    ``model_id``: ``{step, path, mode}`` (``workflow.step_input_save``) in a workflow step's
    tab, ``{step: null}`` in any other study."""
    files = _get_model(model_id).step_files
    if not files or files["workflow"] != workflow.path:
        return {"step": None}
    return {"step": files["step"], **_workflow_http(workflow.step_input_save, files["step"], role)}


@app.get("/api/workflow/step/next")
def workflow_next_step(step_id: str, flavour: str, model_id: str) -> dict:
    """``{"step"}``: the step a run of this ``flavour`` (:func:`study_workflow.flavour`) from
    step ``step_id``'s tab changes, as the run itself decides it (``from_step``); None when it
    adds one. ``model_id`` is the study the run is on: its obs_data and params_for_id count."""
    record = _get_model(model_id)
    if not workflow.loaded:
        return {"step": None}
    config = {"obs_path": str(record.obs_path) if record.obs_path else None,
              "params_path": str(record.params_path) if record.params_path else None}
    _give_step_files(record, config)
    try:
        return {"step": study_workflow.edited_step(
            study_workflow.load_builder(workflow.path), {"mode": "from_step", "step": step_id},
            flavour, config["obs_path"], config["params_path"])}
    except (study_workflow.StudyWorkflowError, ValueError, OSError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/workflow/step_variables")
def workflow_step_variables(step_id: str) -> dict:
    """The variables a step's obs_data can name (:func:`get_variables`' fields): its own
    model's, or the target's for a step run on it, whichever tab is open. Builds the step's
    model when no tab has yet."""
    step = _workflow_http(workflow.step, step_id)
    req = (WorkflowViewRequest(view="target", inputs_from=step_id) if step.get("on_target")
           else WorkflowViewRequest(view=step_id))
    view = _workflow_view(req)
    variables = get_variables(view["model_id"])
    place = view["workflow_view"]["place"]
    if place and "select" in (step.get("model") or {}):
        return step_variables.named_at(variables, place)
    return variables


@app.post("/api/workflow/step_input")
def workflow_write_step_input(req: WorkflowStepInputRequest) -> dict:
    """Write a step's obs_data or params_for_id, then describe the workflow again.

    The step's own file is overwritten, so CA marks it and every step after it stale; a
    step that names none gets a new file beside the workflow file, which then names it.
    ``open_in`` lists the model ids of the step's tabs, which show the earlier input until
    they are opened again.
    """
    open_records = _records_of_step(workflow.path, req.step_id)
    path = _workflow_http(workflow.write_step_input, req.step_id, req.role, req.content)
    return {"path": path, "workflow": _workflow_http(workflow.describe),
            "open_in": [r.model_id for r in open_records]}


class WorkflowValueOriginRequest(BaseModel):
    name: str
    origin: str | None = None  # libcuflynx's parameters_file.ORIGINS; none: not recorded
    data_reference: str = ""
    reason: str = ""
    #: The value itself (set by hand, measured); none keeps the one the target has.
    value: float | None = None


@app.post("/api/workflow/value_origin")
def workflow_value_origin(req: WorkflowValueOriginRequest) -> dict:
    """Record where a value of the target comes from in the target's parameters file, then
    describe the workflow again, the value in its origin's box."""
    _workflow_http(workflow.set_value_origin, req.name, req.origin, req.data_reference,
                   req.reason, req.value)
    return _workflow_http(workflow.describe)


@app.get("/api/workflow/python_derivation")
def workflow_python_derivation(name: str) -> dict:
    """The target's own Python derivation ``name`` for its form (``{derivation}``, null for a
    CellML or a module library's derivation)."""
    return {"derivation": _workflow_http(workflow.python_derivation, name)}


class WorkflowPythonDerivationRequest(BaseModel):
    #: The target's value the derivation sets, as its origin box names it.
    output: str
    #: {name, symbol, source, function, inputs: {symbol: {parameter|input_item|data_item: name}},
    #: fixed_constants: [{name, value, units, origin, reason, data_reference}], comment}
    derivation: dict


@app.post("/api/workflow/python_derivation")
def workflow_set_python_derivation(req: WorkflowPythonDerivationRequest) -> dict:
    """Set a value of the target by a Python derivation (Q-0337: CellML stays the default),
    then describe the workflow again."""
    _workflow_http(workflow.set_python_derivation, req.output, req.derivation)
    return _workflow_http(workflow.describe)


class WorkflowRemovePythonDerivationRequest(BaseModel):
    name: str


@app.post("/api/workflow/python_derivation/remove")
def workflow_remove_python_derivation(req: WorkflowRemovePythonDerivationRequest) -> dict:
    """Remove the target's own Python derivation, then describe the workflow again."""
    _workflow_http(workflow.remove_python_derivation, req.name)
    return _workflow_http(workflow.describe)


class WorkflowCalibrateValueRequest(BaseModel):
    #: The target's value, as its origin box names it (``component/variable``).
    name: str
    min: float
    max: float
    #: The calibration step to add it to; none: a new calibration step on the target.
    step: str | None = None
    #: The study whose obs_data a new calibration step fits.
    model_id: str | None = None


@app.post("/api/workflow/calibrate_value")
def workflow_calibrate_value(req: WorkflowCalibrateValueRequest) -> dict:
    """Calibrate a value of the target, from its origin box (#517): added with its bounds to
    a calibration step's params_for_id, or as a new calibration step on the study's obs_data
    (``workflow_layout.calibrate_value``). The value then shows as "to be calibrated"."""
    obs = None
    if not req.step and req.model_id:
        record = _get_model(req.model_id)
        obs = str(record.obs_path) if record.obs_path else None
    return _layout_edit("calibrate_value", req.name, req.min, req.max, step_id=req.step,
                        obs_data=obs)


class WorkflowValueEntry(BaseModel):
    #: The target's value, as its origin box names it (``component/variable``).
    name: str
    #: Its bounds, to calibrate it.
    min: float | None = None
    max: float | None = None


class WorkflowValuesRequest(BaseModel):
    values: list[WorkflowValueEntry]
    #: Calibrate them (each between its bounds) instead of recording an origin.
    calibrate: bool = False
    origin: str | None = None  # as WorkflowValueOriginRequest
    data_reference: str = ""
    reason: str = ""
    step: str | None = None  # as WorkflowCalibrateValueRequest
    model_id: str | None = None


@app.post("/api/workflow/values")
def workflow_values(req: WorkflowValuesRequest) -> dict:
    """Record one origin for several values of the target, or calibrate them, as one edit
    with one CA check (#554; one value at a time took a check each). An error names its
    value. Returns the workflow described again."""
    if req.calibrate:
        obs = None
        if not req.step and req.model_id:
            record = _get_model(req.model_id)
            obs = str(record.obs_path) if record.obs_path else None
        return _layout_edit("calibrate_values", [v.model_dump() for v in req.values],
                            step_id=req.step, obs_data=obs)
    _workflow_http(workflow.set_value_origins, [v.name for v in req.values], req.origin,
                   req.data_reference, req.reason)
    return _workflow_http(workflow.describe)


class WorkflowParameterSetRequest(BaseModel):
    # the user agreed to replace the set's files that exist (the describe's ``replaces``)
    replace: bool = False


@app.post("/api/workflow/parameter_set")
def workflow_parameter_set(req: WorkflowParameterSetRequest | None = None) -> dict:
    """Write the open workflow's complete run as the library model's parameter set it belongs to
    (``parameterisations/<set>/<set>_parameters.json`` and its calibration record: libcuflynx's
    ``write_default_set``). Refused (409) when those files exist, unless ``replace``. Returns the
    workflow described again."""
    return _with_warm_up(_workflow_http(workflow.write_parameter_set,
                                        replace=bool(req and req.replace)))


@app.post("/api/workflow/run")
def workflow_run(req: WorkflowRunRequest) -> dict:
    """Run the open workflow with CA: all of it, from a step, one step, or up to a step."""
    # Opened with no working dir, the workflow would run into the uploads dir.
    if workflow.loaded and workflow.output_dir and \
            working_dir.is_inside(UPLOAD_DIR, workflow.output_dir):
        raise HTTPException(status_code=422, detail=working_dir.REQUIRED_MESSAGE
                            + " Then open the workflow again.")
    job_id = _workflow_http(workflow.start, from_step=req.from_step or None,
                            only=req.only or None, to_step=req.to_step or None,
                            stale_only=req.stale_only, num_cores=req.num_cores or _num_cores,
                            python=calibration.python,
                            write_calibrated=req.write_calibrated)
    return {"job_id": job_id}


@app.get("/api/workflow/{job_id}/status")
def workflow_status(job_id: str, offset: int = 0) -> dict:
    status = workflow.status(job_id, offset)
    if status is None:
        raise HTTPException(status_code=404, detail="workflow job not found")
    return status


@app.post("/api/workflow/{job_id}/cancel")
def workflow_cancel(job_id: str) -> dict:
    if not workflow.cancel(job_id):
        raise HTTPException(status_code=404, detail="workflow job not found")
    return {"cancelled": True}


#: The provenance files a run directory holds, by the name they are served under.
_PROVENANCE_ROUTES = {"provenance.svg": ("svg", "image/svg+xml"),
                      "provenance_graph.json": ("graph", "application/json")}


@app.get("/api/workflow/provenance/{name}")
def workflow_provenance(name: str) -> Response:
    """The open workflow run's provenance, as CA wrote it into the run directory:
    ``provenance.svg`` (the diagram) or ``provenance_graph.json`` (the graph it draws).
    Served by URL so the page shows and links it as an ordinary file."""
    if name not in _PROVENANCE_ROUTES:
        raise HTTPException(status_code=404, detail=f"no provenance file {name!r}")
    key, media_type = _PROVENANCE_ROUTES[name]
    path = workflow.provenance_path(key)
    if path is None:
        raise HTTPException(status_code=404,
                            detail="the workflow has not written its provenance yet: run it")
    return Response(content=Path(path).read_bytes(), media_type=media_type,
                    headers={"Cache-Control": "no-store"})


@app.get("/api/workflow/figure")
def workflow_figure(step: str, name: str) -> FileResponse:
    """A file a figure step of the open workflow run drew, by the name the described status
    lists under that step's ``figures``. Served by URL, so the page shows an image as an
    ``<img>`` and links any other file."""
    path = workflow.figure_path(step, name)
    if path is None:
        raise HTTPException(status_code=404, detail=f"step {step!r} drew no file {name!r}")
    return FileResponse(path, headers={"Cache-Control": "no-store"})


# ---------------------------------------------------------------------------
# Variable mapping: the LaTeX symbol of every variable (CA's libcuflynx.reporting)
# ---------------------------------------------------------------------------
class VariableMappingSave(BaseModel):
    # [{variable_name, latex}]; other columns are CA's and come from the model.
    rows: list[dict] = Field(default_factory=list)
    output_dir: str = ""


def _mapping_path(model_id: str, output_dir: str) -> tuple[str, str | None]:
    """Where this study's variable mapping lives (see symbol_mapping), and the working dir
    a save stores it in (None: written where it is)."""
    record = _get_model(model_id)
    if workflow.loaded and workflow.view_models.get(model_id) == workflow_manager.TARGET_VIEW:
        try:
            return symbol_mapping.workflow_target_path(workflow.path,
                                                       workflow.module_library_dirs), None
        except (symbol_mapping.MappingError, symbol_mapping.MappingUnavailable):
            # A library no longer set, or a CA without the methods writer: keep it with
            # the study instead (a CA that cannot map at all says so on the next call).
            pass
    directory = _working_dir_arg(output_dir)
    return symbol_mapping.default_path(_record_prefix(record), directory or "",
                                       str(UPLOAD_DIR)), directory


def _mapping_http(fn, *args):
    try:
        return fn(*args)
    except symbol_mapping.MappingUnavailable as exc:
        raise HTTPException(status_code=501, detail=str(exc)) from exc
    except symbol_mapping.MappingError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/models/{model_id}/variable_mapping")
def get_variable_mapping(model_id: str, output_dir: str = "") -> dict:
    """Every variable of the model with its LaTeX symbol: the saved one, else CA's default."""
    record = _get_model(model_id)
    return _mapping_http(symbol_mapping.describe, str(record.path),
                         _mapping_path(model_id, output_dir)[0])


@app.put("/api/models/{model_id}/variable_mapping")
def put_variable_mapping(model_id: str, req: VariableMappingSave) -> dict:
    """Save edited symbols (CA writes the file)."""
    record = _get_model(model_id)
    path, keep_in = _mapping_path(model_id, req.output_dir)
    return _mapping_http(symbol_mapping.save, str(record.path), path, req.rows, keep_in)


# ---------------------------------------------------------------------------
# Sensitivity analysis (circulatory_autogen Sobol indices)
# ---------------------------------------------------------------------------
class SensitivityRequest(BaseModel):
    model_id: str
    settings: dict = Field(default_factory=dict)
    # Current parameter values from the UI sliders ({qname: value}); used as the
    # nominal (linearisation) point for local SA when nominal=="current" (#65).
    current_params: dict | None = None


SENSITIVITY_DEFAULTS = {
    "method": "sobol",
    "methods": ["sobol", "local"],
    "sample_type": "saltelli",
    "sample_types": ["saltelli", "sobol"],
    "num_samples": 256,
    # Local (derivative-based) sensitivity gradient source. The available list is
    # NOT hardcoded here: sensitivity_defaults() sources it from CA's gradient_sources
    # accessor for the current model (FD always; AD for casadi_python; FSA for
    # cellml + CVODE_myokit), exactly like the calibration menu.
    "gradient_method": "FD",
    "rel_step": 0.01,  # relative central-difference step about the nominal point
    # Where the nominal (linearisation) point comes from. "current" (default)
    # uses the model's current parameter values; "best_fit" reuses a completed
    # calibration; "midpoint"/"geometric" derive it from the params_for_id bounds.
    "nominal": "current",
    "nominals": ["current", "best_fit", "midpoint", "geometric"],
    # Local SA convenience flag: when True, run a fresh calibration first and take
    # the local sensitivity about that best fit. Default False — the user can run
    # a calibration separately and then reuse it via nominal="best_fit". The GA
    # settings come from the Calibration panel (folded in by the frontend), so
    # they are not duplicated here.
    "run_calibration_first": False,
    # sa_options.include_prediction_items: also treat the obs_data's
    # prediction_items that have an operation as features (libcuflynx decides
    # which; `prediction_features_supported` says whether it can at all).
    "include_prediction_items": False,
    "dt": 0.01,
    "solver": "CVODE_myokit",
    "DEBUG": False,
    # Note: pre_time / sim_time are taken from the obs_data protocol_info (#13).
}


@app.get("/api/sensitivity/defaults")
def sensitivity_defaults() -> dict:
    # `options` are CA's sensitivity_analysis descriptors (introspected from
    # ANALYSIS_OPTIONS, never hardcoded) so the Sobol settings form tracks CA.
    sa = get_analysis_options().get("sensitivity_analysis", {})
    # Local-SA gradient sources for the current model, from CA's gradient_sources
    # accessor (FD / AD / FSA) — same source of truth as the calibration menu, so
    # FSA surfaces for cellml + CVODE_myokit and AD for casadi_python. The
    # requires_all_differentiable (CasADi AD) gate is applied client-side against
    # the in-use differentiability (SensitivityPanel adAvailable), so pass True here.
    grad = gradient_sources(
        engine.model_type, engine.solver, True, engine.solver_info.get("method"),
    )
    gradient_methods = [
        {"value": g["value"], "label": g["label"],
         "requires_all_differentiable": bool(g.get("requires_all_differentiable"))}
        for g in grad
    ]
    return {
        **SENSITIVITY_DEFAULTS,
        "dt": engine.dt,
        "gradient_methods": gradient_methods,
        "options": sa.get("options", []),
        # libcuflynx's feature detect for include_prediction_items (obs_data.
        # PREDICTION_FEATURES_FLAG); the checkbox is disabled without it.
        "prediction_features_supported": ca_supports_prediction_features(),
    }


@app.post("/api/sensitivity/run")
def sensitivity_run(req: SensitivityRequest) -> dict:
    config = _sensitivity_config(req, study=True)
    if _configuring(req.settings):
        return _configured(config, "sensitivity analysis")
    try:
        job_id = sensitivity.start(config)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"job_id": job_id}


def _sensitivity_config(req: SensitivityRequest, study: bool = False) -> dict:
    """The sensitivity runner's config for ``req``; an HTTPException when it cannot run.

    ``study``: make the run a step of the working dir's study workflow (the Sensitivity
    tab's runs). A parameter reduction's Sobol-first run stays a direct run.
    """
    record = _get_model(req.model_id)
    if record.obs_path is None or record.params_path is None:
        raise HTTPException(
            status_code=422,
            detail="sensitivity analysis requires both an obs_data.json and a "
            "params_for_id to be uploaded for this model",
        )
    python_path = req.settings.get("python_path") or None
    if python_path and not (
        os.path.isfile(python_path) and os.access(python_path, os.X_OK)
    ):
        raise HTTPException(
            status_code=422,
            detail=f"python interpreter not found or not executable: {python_path}",
        )

    # Local SA with nominal="best_fit" reuses a completed calibration's best fit
    # (mirrors UQ's reuse mode). run_calibration_first runs a fresh one in the
    # runner instead, so no reuse is needed here.
    best_params = None
    if (
        req.settings.get("method") == "local"
        and not req.settings.get("run_calibration_first", False)
        and req.settings.get("nominal") == "best_fit"
        and not _configuring(req.settings)
    ):
        if calibration.busy:
            raise HTTPException(
                status_code=409,
                detail="a calibration is still running; wait for it to finish "
                "before running local sensitivity about its best fit",
            )
        best_params = _previous_best_fit(record, req.settings)
        if not best_params:
            raise HTTPException(
                status_code=422,
                detail="no completed calibration to reuse — run a calibration to "
                "completion first, enable 'run a fresh calibration first', or pick "
                "a different nominal point",
            )

    configured = _require_working_dir(req.settings, record)
    output_dir = configured
    # Local (finite-difference) SA is single-process; only Sobol parallelises
    # sample evaluation across MPI ranks.
    num_cores = _run_cores(req.settings)
    if req.settings.get("method") == "local":
        num_cores = 1
    config = {
        "model_path": _run_model_path(record, configured),
        "model_type": engine.model_type,
        "solver": engine.solver,
        "solver_info": _run_solver_info(record),
        "obs_path": str(record.obs_path),
        "params_path": str(record.params_path),
        # CUFLynx-authored operation/cost funcs, saved under the output dir; CA
        # loads them from these paths (CA #303).
        "operation_funcs_external_path": user_func_path("operation", configured or None),
        "cost_funcs_external_path": user_func_path("cost", configured or None),
        "output_dir": output_dir,
        "sa_output_dir": str(working_dir.sensitivity_dir(output_dir)),
        "file_prefix": _record_prefix(record),
        "num_cores": num_cores,
        "python": python_path,
        "settings": _with_engine_dt(req.settings, req.model_id),
        "workflow_target": req.settings.get("workflow_target"),
        "best_params": best_params,
        "current_params": req.current_params,
        # Global random seed (Settings popup); None => non-deterministic run.
        "seed": _analysis_seed,
        # recorded with a direct local result, which is judged by it when reopened
        "cuflynx_version": __version__,
        # Evaluate the trained emulator instead of the solver when the Emulator
        # tab's tick box is on (CA #333).
        **_emulator_run_config(req.model_id, req.settings),
    }
    if study:
        if sensitivity.busy and not _configuring(req.settings):
            raise HTTPException(status_code=409, detail="a sensitivity job is already running")
        config.setdefault("log_preamble", _study_sensitivity(record, req, config, configured))
    return config


class RomCheckRequest(BaseModel):
    setup: str


class RomRunRequest(BaseModel):
    setup: str
    action: str = "fit"
    root: str = ""
    methods: list[str] | None = None
    seed: int | None = None


def _rom_setup_path(setup: str) -> str:
    path = (setup or "").strip()
    if not path or not os.path.isabs(path):
        raise HTTPException(status_code=422, detail="the rom setup must be an absolute path to a .json file")
    if not os.path.isfile(path):
        raise HTTPException(status_code=422, detail=f"no rom setup file at {path}")
    return path


def _rom_default_root(setup: str) -> str:
    """Where a setup's runs, fits and results go when no folder is given: beside the setup, named after it."""
    stem = os.path.basename(setup)
    for suffix in (".rom_setup.json", ".json"):
        if stem.endswith(suffix):
            stem = stem[: -len(suffix)]
            break
    return os.path.join(os.path.dirname(setup), f"rom_{stem}")


def _rom_require_available() -> None:
    probe = rom.probe()
    if not probe.get("available"):
        raise HTTPException(status_code=409, detail=probe.get("reason") or "reduced-order models are unavailable")


@app.get("/api/rom/availability")
def rom_availability(refresh: bool = False) -> dict:
    """Whether the analysis interpreter's libcuflynx has reduced-order models (rom setups), and if not, why.

    They are not in the public libcuflynx release yet, so "unavailable" with a reason is the usual answer there; the
    Surrogate tab's ROM section shows it and stays out of the way. Cached per interpreter and CA dir; ``refresh``
    asks again (after installing or pointing Settings at another checkout).
    """
    if refresh:
        rom.reset()
    return rom.probe()


@app.get("/api/rom/generators")
def rom_generators(external: str = "") -> dict:
    """The schedule generators a rom setup can name, with their settings (libcuflynx.rom.schedules)."""
    _rom_require_available()
    try:
        return {"generators": rom.call({"action": "generators", "external": external or None})}
    except RomCallError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/rom/check")
def rom_check(req: RomCheckRequest) -> dict:
    """A rom setup's problems (each with where it is), and when it has none, what it names: fitted states, run
    variables, W, beats and run sizes. Also the folder its results go to by default, and whether one is there."""
    setup = _rom_setup_path(req.setup)
    _rom_require_available()
    try:
        checked = rom.call({"action": "check", "setup": setup})
        description = rom.call({"action": "describe", "setup": setup}) if checked.get("ok") else None
    except RomCallError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    root = _rom_default_root(setup)
    return {"ok": bool(checked.get("ok")), "problems": checked.get("problems", []), "description": description,
            "default_root": root, "has_results": read_results(root) is not None}


@app.post("/api/rom/run")
def rom_run(req: RomRunRequest) -> dict:
    """Start a ROM job: ``runs`` (the true runs) or ``fit`` (the runs, then every method, or ``methods``, fitted,
    selected and scored). Finished runs and fits are kept under ``root`` and read back on a rerun."""
    setup = _rom_setup_path(req.setup)
    if req.action not in ("runs", "fit"):
        raise HTTPException(status_code=422, detail="action must be 'runs' or 'fit'")
    root = (req.root or "").strip() or _rom_default_root(setup)
    if not os.path.isabs(root):
        raise HTTPException(status_code=422, detail="root must be an absolute path")
    _rom_require_available()
    try:
        job_id = rom.start({"action": req.action, "setup": setup, "root": root, "methods": req.methods or None,
                            "seed": req.seed})
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"job_id": job_id, "root": root}


@app.get("/api/rom/{job_id}/status")
def rom_status(job_id: str, offset: int = 0) -> dict:
    status = rom.status(job_id, offset)
    if status is None:
        raise HTTPException(status_code=404, detail="rom job not found")
    return {**status, "rows": summary_rows(status.get("results"))}


@app.post("/api/rom/{job_id}/cancel")
def rom_cancel(job_id: str) -> dict:
    if not rom.cancel(job_id):
        raise HTTPException(status_code=404, detail="rom job not found")
    return {"ok": True}


@app.get("/api/rom/results")
def rom_results(root: str) -> dict:
    """A finished fit's results under ``root`` (libcuflynx's results.json) and its one-row-per-method table."""
    if not os.path.isabs(root):
        raise HTTPException(status_code=422, detail="root must be an absolute path")
    results = read_results(root)
    return {"root": root, "results": results, "rows": summary_rows(results)}


class EmulatorTrainRequest(BaseModel):
    model_id: str
    settings: dict = Field(default_factory=dict)


class EmulatorPredictRequest(BaseModel):
    model_id: str
    params: dict = Field(default_factory=dict)
    settings: dict = Field(default_factory=dict)


def _emulator_candidates(model_id: str, settings: dict) -> tuple[str, str | None, list[dict]]:
    """This study's outputs directory, its manifest's declared emulator, and every
    emulator it could be read with.

    One place that answers "what is on offer here", so the chooser, the info route
    and the run config cannot disagree about which bundles exist.
    """
    record = _get_model(model_id)
    configured = _working_dir_arg(settings.get("config_outputs_dir")) or ""
    output_dir = configured or str(UPLOAD_DIR / f"emu_{model_id}")
    prefix = _record_prefix(record)
    obs = str(record.obs_path) if record.obs_path else None
    declared = None
    try:
        manifest = study_manifest.read(output_dir)
        declared = (manifest or {}).get("emulator")
    except study_manifest.ManifestError:
        # A broken manifest is reported by the loader, which is where a user can act
        # on it. Here it only means "no declaration", and the conventions still apply.
        declared = None
    return output_dir, declared, ca_run_history.emulator_choices(output_dir, prefix, obs,
                                                                  declared)


def _chosen_emulator_dir(settings: dict, choices: list[dict]) -> str | None:
    """The caller's pick, but only if it is one of the bundles actually on offer.

    Checked against ``choices`` rather than taken at its word. The panel deliberately
    has no free-text path -- deriving the location on both sides is what stops training
    writing to one directory and using reading from another -- and a chooser only
    weakens that if it can name somewhere that was never found. Constrained to the
    discovered set, it cannot: the user picks among this study's own emulators, and an
    unknown path falls back to the default rather than being read.
    """
    return ca_run_history.emulator_choice_named(choices, settings.get("emulator_dir"))


def _emulator_dir_for(model_id: str, settings: dict) -> str:
    """Where this study's emulator lives, from the same rule the trainer uses.

    Derived rather than remembered, so a training run and a later analysis agree
    without a second setting to keep in step, and so an emulator trained by CA's
    own script into the same working dir is found here too.

    A study may hold several -- one design fitted by several emulator families. Which
    one is read is :func:`ca_run_history.default_emulator_dir`'s answer, the same one
    the Results view gets from ``load_outputs``.
    """
    record = _get_model(model_id)
    output_dir, declared, choices = _emulator_candidates(model_id, settings)
    prefix = _record_prefix(record)
    obs = str(record.obs_path) if record.obs_path else None
    found = ca_run_history.default_emulator_dir(output_dir, prefix, obs, choices, declared,
                                                settings.get("emulator_dir"))
    # A missing emulator still reports where training would put it, which is
    # what makes "train one in the Surrogate tab" actionable.
    return found or ca_run_history.emulator_dir(output_dir, prefix, obs)


def _emulator_run_config(model_id: str, settings: dict) -> dict:
    """Config keys that put an analysis run on the trained emulator, or ``{}``.

    Lifted out of the panel's settings here rather than sent as a path by the
    frontend: the location is derived from the working dir by one rule
    (:func:`ca_run_history.emulator_dir`), and deriving it in one place is what
    stops a run training into one directory and reading from another.

    Refuses up front when the tick box is on and nothing is trained — the run
    would otherwise start, compile the model, and fail inside CA.
    """
    if not settings.get("use_emulator"):
        return {}
    emu_dir = _emulator_dir_for(model_id, settings)
    if ca_run_history.emulator_metadata(emu_dir) is None:
        raise HTTPException(
            status_code=422,
            detail="'use the emulator' is on but no emulator has been trained for "
            "this study; train one in the Surrogate tab first",
        )
    return {
        "use_emulator": True,
        "emulator_dir": emu_dir,
        "emulator_settings": {
            k: v
            for k, v in settings.items()
            if k in ("min_r2", "out_of_bounds", "fd_rel_step")
        },
    }


@app.get("/api/emulator/defaults")
def emulator_defaults() -> dict:
    """The emulator settings form, from CA's ``emulation`` schema entry (#333).

    ``supported`` is False on a circulatory_autogen that predates emulators, so
    the tab can say so plainly instead of rendering an empty form. ``models`` is a
    runtime registry (whatever autoemulate has registered), not a schema, so an
    empty list means "type a name" rather than "there are none".

    ``available`` / ``interpreter`` / ``unavailable_reason`` are what the tab needs
    to stop degrading in silence. Emulation needs autoemulate in the interpreter
    that would *train*, and that is an optional extra with heavy dependencies: a
    user who pointed Settings at a conda env built for FEniCSx watched the model
    dropdown become a free-text box and had no way to learn why. The panel turns
    orange and shows ``unavailable_reason`` alone -- so the reason is a complete,
    actionable sentence, not a code the client has to phrase.

    One probe answers both ``models`` and ``available`` (``solver_options`` owns it,
    and caches it per interpreter + CA dir), so polling this costs no subprocess and
    the menu can never disagree with the explanation beside it.
    """
    meta = get_analysis_options().get("emulation", {})
    # The interpreter that will train is the one that knows what it can train with.
    probe = emulator_availability(emulator.python)
    return {
        "supported": bool(meta.get("options")),
        "label": meta.get("label", "Emulator"),
        "enable_flag": meta.get("enable_flag"),
        "use_flag": meta.get("use_flag"),
        "options": meta.get("options", []),
        "models": probe["models"],
        "available": probe["available"],
        "interpreter": probe["interpreter"],
        "unavailable_reason": probe["unavailable_reason"],
        # emulator_settings.include_prediction_items, as for sensitivity.
        "prediction_features_supported": ca_supports_prediction_features(),
    }


@app.get("/api/emulator/info")
def emulator_info(model_id: str, config_outputs_dir: str = "",
                  emulator_dir: str = "") -> dict:
    """The trained emulator for this study, if there is one.

    Read on load and after a run so the tab can show what is available -- and,
    above all, its held-out R2 per feature. Absent is not an error: most studies
    have no emulator, and the tab's job is then to offer to train one.

    ``choices`` is every bundle the study could be read with. Usually that is the
    one being reported and the list adds nothing; when a study trains several
    emulator families on one design it is the difference between choosing an
    emulator and being handed whichever was written last. ``emulator_dir`` selects
    among them, and is ignored unless it names one of them.
    """
    settings = {"config_outputs_dir": config_outputs_dir,
                "emulator_dir": emulator_dir}
    _, _, choices = _emulator_candidates(model_id, settings)
    emu_dir = _emulator_dir_for(model_id, settings)
    metadata = ca_run_history.emulator_metadata(emu_dir)
    # The held-out points travel with the metadata rather than behind a second
    # route: they are what the Analysis view draws, and a caller that has one
    # without the other can only show half the picture.
    points = ca_run_history.emulator_error_points(emu_dir) if metadata else None
    return {
        "emulator_dir": emu_dir,
        "metadata": metadata,
        "error_points": points,
        # Whether `emulator_settings.reuse_samples` could run here. Its own key
        # rather than inferred from `metadata`: CA needs the saved samples *as
        # well as* the metadata, so a bundle can be perfectly usable and still
        # have nothing to refit.
        "reusable": ca_run_history.emulator_reusable(emu_dir),
        "choices": choices,
        # Whether the reported bundle was picked by the caller or fallen back to.
        # The panel says so, because "the newest one" and "the one you chose" look
        # identical on screen and only one of them is a decision.
        "chosen": _chosen_emulator_dir(settings, choices) is not None,
    }


@app.post("/api/emulator/train")
def emulator_train(req: EmulatorTrainRequest) -> dict:
    record = _get_model(req.model_id)
    if record.obs_path is None or record.params_path is None:
        raise HTTPException(
            status_code=422,
            detail="training an emulator requires both an obs_data.json and a "
            "params_for_id to be uploaded for this model",
        )
    python_path = req.settings.get("python_path") or None
    if python_path and not (
        os.path.isfile(python_path) and os.access(python_path, os.X_OK)
    ):
        raise HTTPException(
            status_code=422,
            detail=f"python interpreter not found or not executable: {python_path}",
        )

    configured = _require_working_dir(req.settings, record)
    output_dir = configured
    config = {
        "model_path": _run_model_path(record, configured),
        "model_type": engine.model_type,
        "solver": engine.solver,
        "solver_info": _run_solver_info(record),
        "obs_path": str(record.obs_path),
        "params_path": str(record.params_path),
        "operation_funcs_external_path": user_func_path("operation", configured or None),
        "cost_funcs_external_path": user_func_path("cost", configured or None),
        "output_dir": output_dir,
        "file_prefix": _record_prefix(record),
        "num_cores": _run_cores(req.settings),
        "python": python_path,
        "settings": _with_engine_dt(req.settings, req.model_id),
        "workflow_target": req.settings.get("workflow_target"),
        "seed": _analysis_seed,
    }
    configuring = _configuring(req.settings)
    if emulator.busy and not configuring:
        raise HTTPException(status_code=409, detail="an emulator training job is already running")
    config.setdefault("log_preamble", _study_emulation(record, config, configured))
    if configuring:
        return _configured(config, "emulator training")
    try:
        job_id = emulator.start(config)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"job_id": job_id}


@app.get("/api/emulator/{job_id}/status")
def emulator_status(job_id: str, offset: int = 0) -> dict:
    status = emulator.status(job_id, offset)
    if status is None:
        raise HTTPException(status_code=404, detail="emulator job not found")
    return status


@app.post("/api/emulator/{job_id}/cancel")
def emulator_cancel(job_id: str) -> dict:
    if not emulator.cancel(job_id):
        raise HTTPException(status_code=404, detail="emulator job not found")
    return {"ok": True}


@app.post("/api/emulator/predict")
def emulator_predict(req: EmulatorPredictRequest) -> dict:
    """The emulator's predicted features at the current slider values (#333).

    Drawn beside the model's own features so the two can be read against the
    ground truth in the same plot -- which is the only way to see, while moving a
    parameter, whether the surrogate still agrees with the model there.

    Values are returned keyed by the emulator's own feature labels; the caller
    matches them to its data_items rather than assuming a shared ordering.

    ``cost`` rides along: what those predicted features cost against the loaded
    obs_data, scored by the same CA path ``/api/simulate`` scores the solver's
    features with (#333). Here rather than on the run routes because this request
    is already made every time the parameters settle -- so the panel gets both
    numbers without a second round trip, and, since both are asked for at the
    same slider values, they are two costs of one parameter set rather than two
    parameter sets. None when there is no obs_data or CA cannot score it.
    """
    record = _get_model(req.model_id)
    emu_dir = _emulator_dir_for(req.model_id, req.settings)
    metadata = ca_run_history.emulator_metadata(emu_dir)
    if metadata is None:
        raise HTTPException(
            status_code=404,
            detail="no trained emulator for this study; train one in the Surrogate tab",
        )
    theta = _emulator_theta(req.model_id, req.params, metadata)
    try:
        result = engine.emulator_predict(emu_dir, theta)
    except SimulationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    result["cost"], result["cost_unavailable"] = _emulator_feature_cost(
        record, result, _working_dir_arg(req.settings.get("config_outputs_dir"))
    )
    return result


def _emulator_feature_cost(record, prediction: dict, output_dir,
                           protocol_info=None) -> dict | None:
    """What an emulator's predicted features cost, through CA's own cost path.

    The prediction is matched to the data_items by circulatory_autogen's feature
    labels -- the same rule the Output plots' overlay matches by, and the labels
    the bundle was trained with -- and then scored by exactly the code that
    scores a solver run (:func:`obs_cost.evaluate_features`). Two numbers meant
    to be read against each other cannot come from two implementations.

    Quiet on failure: an emulator that cannot be scored (no obs_data, an
    obs_data CA cannot parse, a bundle whose labels no longer match) leaves the
    solver's cost exactly as it was and simply offers no second number.
    """
    labels = prediction.get("labels") or []
    values = prediction.get("values") or []
    if not labels or len(labels) != len(values):
        return None, "the emulator returned no usable predictions"
    why: list[str] = []
    try:
        cost = obs_cost.evaluate_features(
            dict(zip(labels, values)),
            _obs_data_document(record, protocol_info),
            _funcs_source(record, output_dir),
            dt=engine.dt_for(record.model_id),
            why=why,
        )
    except Exception:  # noqa: BLE001 - a cost is never worth failing the prediction over
        return None, "circulatory_autogen could not score the emulator's prediction"
    if cost is not None:
        return cost, None
    # Why, not just "no". The predicted features still draw their dotted overlay, so a
    # silent None left the user with lines on the plot and no number beside them and
    # nothing to act on -- which is exactly how this was reported.
    return None, (why[0] if why else "the emulator's prediction could not be scored")


def _emulator_theta(model_id: str, params: dict, metadata: dict) -> list:
    """The theta vector for the emulator, ordered as it was trained.

    A params_for_id row is one calibrated variable that may write several model
    constants (#193), and the emulator carries one value per row. The sliders are
    keyed by qname, so the value is taken from the row's first member -- the same
    anchor CUFLynx uses everywhere else for a grouped row.
    """
    record = _get_model(model_id)
    entries = parse_params_for_id(Path(record.params_path).read_bytes(),
                                   funcs_dir=record.working_dir)
    theta = []
    for entry in entries:
        value = None
        for qname in entry.qnames or [entry.qname]:
            if qname in params:
                value = float(params[qname])
                break
        if value is None:
            # No slider for this row (it was never added, or the study changed):
            # its own initial value is the honest stand-in, and the midpoint of
            # its range when it has none.
            value = entry.initial_value
            if value is None:
                value = 0.5 * (float(entry.min) + float(entry.max))
        theta.append(float(value))
    expected = len(metadata.get("param_entry_labels") or [])
    if expected and len(theta) != expected:
        raise HTTPException(
            status_code=409,
            detail=f"this emulator was trained on {expected} parameters but the "
            f"study now has {len(theta)}; retrain it",
        )
    return theta


@app.get("/api/sensitivity/{job_id}/status")
def sensitivity_status(job_id: str, offset: int = 0) -> dict:
    status = sensitivity.status(job_id, offset)
    if status is None:
        raise HTTPException(status_code=404, detail="sensitivity job not found")
    return status


@app.get("/api/sensitivity/{job_id}/sobol-progress")
def sensitivity_sobol_progress(job_id: str) -> dict:
    """The Sobol run's design, each sample's status and the indices' convergence (CA #702),
    for the Progress tab's pairs and convergence plots."""
    found = sensitivity.sobol_progress(job_id)
    if found is None:
        raise HTTPException(status_code=404, detail="sensitivity job not found")
    return found


@app.post("/api/sensitivity/{job_id}/cancel")
def sensitivity_cancel(job_id: str) -> dict:
    if not sensitivity.cancel(job_id):
        raise HTTPException(status_code=404, detail="sensitivity job not found")
    return {"cancelled": True}


# ---------------------------------------------------------------------------
# Identifiability tab: parameter reduction over a Sobol run, and CA's
# identifiability analysis (run through the UQ runner's laplace method)
# ---------------------------------------------------------------------------
class ParamReductionRequest(BaseModel):
    model_id: str
    # ``param_reduction_options`` (CA's, built from its descriptors), ``source``
    # ("existing": reduce the Sobol run in param_reduction_options.sensitivity_dir;
    # "sobol_first": run Sobol with do_param_reduction), plus the Sobol and run
    # settings the sensitivity runner reads.
    settings: dict = Field(default_factory=dict)
    current_params: dict | None = None


class AdoptReductionRequest(BaseModel):
    model_id: str
    report_dir: str


@app.get("/api/identifiability/defaults")
def identifiability_defaults() -> dict:
    """CA's descriptors for both halves of the tab, never hardcoded:
    ``ANALYSIS_OPTIONS['param_reduction']`` (each option marked with the
    ``methods`` that read it, when CA says) and ``['identifiability_analysis']``."""
    ao = get_analysis_options()
    reduction = ao.get("param_reduction") or {}
    return {
        "param_reduction": {
            "label": reduction.get("label"),
            "enable_flag": reduction.get("enable_flag"),
            "options_key": reduction.get("options_key"),
            "options": reduction.get("options", []),
        },
        "param_reduction_available": bool(reduction),
        "ia_options": ao.get("identifiability_analysis", {}).get("options", []),
    }


@app.get("/api/param_reduction/sobol_runs")
def param_reduction_sobol_runs(config_outputs_dir: str = "") -> dict:
    """Sobol runs a reduction can read: under the outputs directory, and the last
    finished Sobol run of this session wherever it went."""
    roots = []
    configured = config_outputs_dir.strip()
    if configured and os.path.isabs(configured):
        roots.append(configured)
    for manager in (sensitivity, param_reduction_jobs):
        job = manager._job
        if job is not None and job.state == "done":
            roots.append(job.output_dir)
    runs, seen = [], set()
    for root in roots:
        for run in ca_run_history.sobol_runs(root):
            if run["dir"] not in seen:
                seen.add(run["dir"])
                runs.append(run)
    runs.sort(key=lambda r: r["mtime"], reverse=True)
    return {"runs": runs}


@app.post("/api/param_reduction/run")
def param_reduction_run(req: ParamReductionRequest) -> dict:
    settings = dict(req.settings)
    options = dict(settings.get("param_reduction_options") or {})
    source = settings.pop("source", "existing")
    configuring = _configuring(settings)
    if param_reduction_jobs.busy and not configuring:
        raise HTTPException(status_code=409, detail="a parameter reduction is already running")
    if source == "sobol_first":
        # The Sensitivity tab's runner and config, with Sobol and the reduction on: a Sobol
        # step and its reduction step of the study workflow, or a direct run.
        config = _sensitivity_config(SensitivityRequest(
            model_id=req.model_id,
            settings={**settings, "method": "sobol", "do_param_reduction": True,
                      "param_reduction_options": options},
            current_params=req.current_params,
        ))
        config["log_preamble"] = _study_reduction_or_422(
            _get_model(req.model_id), config, config["output_dir"], options, sobol_first=True)
    elif source == "existing":
        record = _get_model(req.model_id)
        if record.params_path is None:
            raise HTTPException(
                status_code=422,
                detail="a parameter reduction keeps entries of the study's "
                "params_for_id; upload one first",
            )
        sensitivity_dir = (options.get("sensitivity_dir") or "").strip()
        if not sensitivity_dir or not os.path.isdir(sensitivity_dir):
            raise HTTPException(
                status_code=422,
                detail="choose the Sobol run to reduce (no directory "
                f"{sensitivity_dir!r})",
            )
        python_path = settings.get("python_path") or None
        if python_path and not (
            os.path.isfile(python_path) and os.access(python_path, os.X_OK)
        ):
            raise HTTPException(
                status_code=422,
                detail=f"python interpreter not found or not executable: {python_path}",
            )
        config = {
            "reduce_only": True,
            "params_path": str(record.params_path),
            "output_dir": sensitivity_dir,
            "num_cores": 1,
            "python": python_path,
            "settings": {"param_reduction_options": options},
            "workflow_target": settings.get("workflow_target"),
        }
        # a reduction of a Sobol step is a step of that step's workflow
        configured = _working_dir_arg(settings.get("config_outputs_dir")) or ""
        config["log_preamble"] = _study_reduction_or_422(
            record, config, configured, options, sobol_first=False)
    else:
        raise HTTPException(status_code=422, detail=f"unknown source {source!r}")
    if configuring:
        return _configured(config, "parameter reduction")
    try:
        job_id = param_reduction_jobs.start(config)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"job_id": job_id}


@app.get("/api/param_reduction/{job_id}/status")
def param_reduction_status(job_id: str, offset: int = 0) -> dict:
    status = param_reduction_jobs.status(job_id, offset)
    if status is None:
        raise HTTPException(status_code=404, detail="parameter reduction job not found")
    return status


@app.get("/api/param_reduction/{job_id}/sobol-progress")
def param_reduction_sobol_progress(job_id: str) -> dict:
    """A "Sobol first" reduction's Sobol design and convergence, as for a Sobol run."""
    found = param_reduction_jobs.sobol_progress(job_id)
    if found is None:
        raise HTTPException(status_code=404, detail="parameter reduction job not found")
    return found


@app.post("/api/param_reduction/{job_id}/cancel")
def param_reduction_cancel(job_id: str) -> dict:
    if not param_reduction_jobs.cancel(job_id):
        raise HTTPException(status_code=404, detail="parameter reduction job not found")
    return {"cancelled": True}


def _reduction_report(report_dir: str) -> dict:
    report = ca_run_history.param_reduction(report_dir)
    if report is None:
        raise HTTPException(status_code=404,
                            detail=f"no parameter reduction report in {report_dir}")
    return report


@app.get("/api/param_reduction/heatmap")
def param_reduction_heatmap(report_dir: str) -> FileResponse:
    """The ``pca`` reduction's mode heatmap, served so the page links to the API
    rather than a ``blob:`` URL (which the packaged app's webview cannot read)."""
    report = _reduction_report(report_dir)
    if not report.get("heatmap"):
        raise HTTPException(status_code=404, detail="this reduction drew no heatmap")
    return FileResponse(report["heatmap"], media_type="image/png")


@app.post("/api/param_reduction/adopt")
def param_reduction_adopt(req: AdoptReductionRequest) -> dict:
    """Make the reduction's ``reduced_params_for_id.json`` the study's params_for_id,
    through the same parse and store as an upload; returns the upload's shape."""
    record = _get_model(req.model_id)
    report = _reduction_report(req.report_dir)
    path = report.get("reduced_params_for_id")
    if not path:
        raise HTTPException(status_code=404,
                            detail="this reduction wrote no reduced_params_for_id.json")
    data = Path(path).read_bytes()
    try:
        entries = _param_entries(record, data)
    except ParamsForIdError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    record.params_path = _save_params_file(record, data)
    return {"params": [e.as_dict() for e in entries], "filename": os.path.basename(path),
            "path": path}


# ---------------------------------------------------------------------------
# UQ — uncertainty quantification (MCMC / Laplace posterior on parameters)
# ---------------------------------------------------------------------------
class UQRequest(BaseModel):
    model_id: str
    settings: dict = Field(default_factory=dict)


UQ_DEFAULTS = {
    "method": "mcmc",
    "methods": ["mcmc", "laplace"],
    "num_steps": 1000,
    "num_walkers": 64,
    "cost_type": "gaussian_MLE",
    "cost_convergence": 0.001,
    "dt": 0.01,
    "solver": "CVODE_myokit",
    "DEBUG": False,
    # False (default) reuses the latest completed calibration's best fit;
    # True runs a fresh GA calibration first (self-contained).
    "run_calibration_first": False,
    "param_id_method": "genetic_algorithm",
    "num_calls_to_function": 100,
    "max_patience": 10,
}


@app.get("/api/uq/defaults")
def uq_defaults() -> dict:
    # `uq_options` / `ia_options` are CA's descriptors (introspected from
    # ANALYSIS_OPTIONS, never hardcoded) so the UQ settings forms track CA.
    ao = get_analysis_options()
    uq_options = ao.get("uq", {}).get("options", [])
    return {
        **UQ_DEFAULTS,
        "dt": engine.dt,
        "param_id_method": default_param_id_method(),
        "uq_options": uq_options,
        "ia_options": ao.get("identifiability_analysis", {}).get("options", []),
    }


@app.post("/api/uq/run")
def uq_run(req: UQRequest) -> dict:
    record = _get_model(req.model_id)
    if record.obs_path is None or record.params_path is None:
        raise HTTPException(
            status_code=422,
            detail="UQ requires both an obs_data.json and a params_for_id to be "
            "uploaded for this model",
        )
    python_path = req.settings.get("python_path") or None
    if python_path and not (
        os.path.isfile(python_path) and os.access(python_path, os.X_OK)
    ):
        raise HTTPException(
            status_code=422,
            detail=f"python interpreter not found or not executable: {python_path}",
        )

    # Reuse mode (default): need a completed calibration's best fit to start from.
    best_params = None
    configuring = _configuring(req.settings)
    if not req.settings.get("run_calibration_first", False) and not configuring:
        if calibration.busy:
            raise HTTPException(
                status_code=409,
                detail="a calibration is still running; wait for it to finish before "
                "running UQ (or enable 'run a fresh calibration first')",
            )
        best_params = _previous_best_fit(record, req.settings)
        if not best_params:
            raise HTTPException(
                status_code=422,
                detail="no completed calibration to reuse — run a calibration to "
                "completion first, or enable 'run a fresh calibration first'",
            )

    configured = _require_working_dir(req.settings, record)
    output_dir = configured
    config = {
        "model_id": req.model_id,
        "model_path": _run_model_path(record, configured),
        "model_type": engine.model_type,
        "solver": engine.solver,
        "solver_info": _run_solver_info(record),
        "obs_path": str(record.obs_path),
        "params_path": str(record.params_path),
        # CUFLynx-authored operation/cost funcs, saved under the output dir; CA
        # loads them from these paths (CA #303).
        "operation_funcs_external_path": user_func_path("operation", configured or None),
        "cost_funcs_external_path": user_func_path("cost", configured or None),
        "output_dir": output_dir,
        "file_prefix": _record_prefix(record),
        "num_cores": _run_cores(req.settings),
        "python": python_path,
        "settings": _with_engine_dt(req.settings, req.model_id),
        "workflow_target": req.settings.get("workflow_target"),
        "best_params": best_params,
        # Global random seed (Settings popup); None => non-deterministic run.
        "seed": _analysis_seed,
        # Evaluate the trained emulator instead of the solver when the
        # Emulator tab's tick box is on (CA #333).
        **_emulator_run_config(req.model_id, req.settings),
    }
    if uq.busy and not configuring:
        raise HTTPException(status_code=409, detail="a UQ job is already running")
    config.setdefault("log_preamble", _study_uq(record, config, configured))
    if configuring:
        return _configured(config, "uncertainty analysis")
    try:
        job_id = uq.start(config)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"job_id": job_id}


@app.get("/api/uq/{job_id}/status")
def uq_status(job_id: str, offset: int = 0) -> dict:
    status = uq.status(job_id, offset)
    if status is None:
        raise HTTPException(status_code=404, detail="UQ job not found")
    return status


@app.get("/api/uq/{job_id}/posterior-predictive")
def uq_posterior_predictive(job_id: str) -> dict:
    """Posterior draws pushed back through the model, against the measurements.

    Everything is returned in units of each measurement's own standard
    deviation, so observables on different scales share one axis and "inside the
    error bar" means the same distance for all of them. ``available: false``
    when the run predates the check or the engine could not run it -- that is
    not an error, it is a run that was not scored.
    """
    payload = uq.posterior_predictive(job_id)
    if payload is None:
        raise HTTPException(status_code=404, detail="UQ job not found")
    return payload


@app.get("/api/uq/{job_id}/progress")
def uq_progress(job_id: str) -> dict:
    """The chain so far, as the three views the Progress tab draws (#244).

    Separate from /status on purpose: status is polled for log lines at a rate suited to text,
    and the chain is the largest thing a run produces. Keeping them apart lets the client ask
    for each at the rate it is worth.
    """
    progress = uq.progress(job_id)
    if progress is None:
        raise HTTPException(status_code=404, detail="UQ job not found")
    return progress


@app.post("/api/uq/{job_id}/cancel")
def uq_cancel(job_id: str) -> dict:
    if not uq.cancel(job_id):
        raise HTTPException(status_code=404, detail="UQ job not found")
    return {"cancelled": True}


# ---------------------------------------------------------------------------
# Static frontend — single-server deployment
# ---------------------------------------------------------------------------
# Serve the built Vue app (apps/web/dist) from the same server as the API so the
# whole thing runs as one process on one port. Mounted LAST so the /api/* routes
# above take precedence; the SPA is served for everything else. The app uses no
# client-side routing, so html=True (index.html for "/") is sufficient.
_FRONTEND_DIST = frontend_dist()
if _FRONTEND_DIST.is_dir():
    app.mount("/", StaticFiles(directory=str(_FRONTEND_DIST), html=True), name="frontend")
else:

    @app.get("/")
    def _frontend_not_built() -> dict:
        return {
            "detail": "frontend not built — run `yarn build` in apps/web, then reload "
            "http://localhost:8000"
        }
