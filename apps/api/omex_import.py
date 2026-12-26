"""Unpack a COMBINE archive (.omex) into the files CUFLynx already understands (#149).

An OMEX is a zip with a `manifest.xml` listing its contents. A user with a whole
study in one archive should be able to drop it on *any* of the import boxes and
get the model, obs_data and params_for_id all loaded, rather than unzipping it
and dropping three files in the right order.

Two things this deliberately does not do:

* It does not require the manifest. Real archives in the wild have missing or
  wrong manifests, and the contents are identifiable anyway -- a `.cellml` is a
  CellML, `*_params_for_id.json` is a params_for_id. The manifest is used to pick the
  *master* model when it says which one is master, and to rule out members whose
  declared format says they are not observations -- neither of which file names
  can tell you.
* It does not interpret `module_config.json`, `flow.json` or `changes.json`.
  That is PhLynx's own state; CUFLynx keeps it beside the outputs so PhLynx can
  be reopened with the same memory (#149), returns it untouched in any archive
  it writes (#287/#290), and otherwise leaves it entirely alone.

``unpack`` also returns **every** member and the parsed manifest, because an
archive sent back to PhLynx has to carry the parts CUFLynx does not understand
through byte-for-byte -- see :mod:`omex_export`. Nothing can be returned verbatim
that was not kept.
"""

from __future__ import annotations

import contextlib
import io
import json
import posixpath
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from cellml_flatten import CellMLFlattenError, pick_main_cellml

# PhLynx's editor state, carried along so the archive round-trips through it.
MODULE_CONFIG_NAME = "module_config.json"
#: Where an archive keeps a packed calibration workflow (libcuflynx's pack_workflow): its
#: own directory tree, run as it is, so none of it is a role of the archive's study.
WORKFLOW_DIR = "workflow/"
PACKED_WORKFLOW_NAME = "calibration_workflow.json"
#: CA's calibration workflow file (``calibration_workflow.json``, or ``<x>_calibration_workflow.json``).
CALIBRATION_WORKFLOW_RE = re.compile(r"(^|[_-])calibration_workflow\.json$", re.I)

#: The COMBINE format specifiers PhLynx uses for its own state files (#287).
#: The *format* is the contract, not the file name -- upstream is explicit that
#: `flow.json` may be renamed -- so these are only ever matched against the
#: manifest, never against a member name.
PHLYNX_FLOW_FORMAT = "application/x.vnd.phlynx-flow+json"
PHLYNX_CHANGES_FORMAT = "application/x.vnd.phlynx-changes+json"

#: Substrings of a declared format that mean "this member is not observations".
#: Matched loosely because a format is written both as a media type and as a
#: COMBINE specification URL (`http://identifiers.org/combine.specifications/sed-ml`).
_NON_OBS_FORMAT_MARKERS = (
    "x.vnd.phlynx-flow+json",
    "x.vnd.phlynx-changes+json",
    "x.vnd.cuflynx-study+json",
    "sed-ml",
    "sedml",
)

#: The top-level keys that make a JSON object an obs_data (the last way one is found).
OBS_DATA_KEYS = ("data_items", "protocol_info", "prediction_items")

OMEX_SUFFIXES = (".omex",)

#: Ceiling on an archive's *uncompressed* size. Zip compresses XML by an order of
#: magnitude and then some, so a small download can expand into far more than this
#: process has, and every member is read into memory below. Harmless for a file
#: the user chose; the reason it is enforced is that an archive can now also
#: arrive from a web page (the PhLynx inbox, #287). Generous enough that no real
#: study is anywhere near it.
MAX_UNCOMPRESSED_BYTES = 512 * 1024 * 1024

# The model formats an archive may carry. A .mmt or an EasyML .model is
# converted to CellML on the way in exactly as a dropped one is (#27), so an
# archive built around either is not a second kind of study.
MODEL_SUFFIXES = (".cellml", ".mmt", ".model")

#: The user-func kinds an archive can carry, one ``.py`` per kind, recognised by
#: name: ``*operation_funcs*.py``, ``*cost_funcs*.py``, ``*modifier_funcs*.py`` --
#: the names CUFLynx itself stores them under (``operation_funcs_user.py`` ...)
#: and the names CA's ``*_funcs_external_path`` files conventionally carry.
#: Mirrors ``user_funcs.FUNC_KINDS`` (checked by a test) rather than importing it,
#: because this module stays free of the engine.
USER_FUNC_KINDS = ("operation", "cost", "modifier")


def is_user_inputs_name(name: str) -> bool:
    """Whether a member is a libcuflynx ``user_inputs`` yaml, by its name.

    ``*user_inputs*.yaml`` / ``.yml`` -- what CA's pipeline and CUFLynx's own
    export (``user_inputs_<date>.yaml``) call it, and how ``load_outputs`` finds
    one in a run directory.
    """
    path = Path(str(name or ""))
    return path.suffix.lower() in (".yaml", ".yml") and "user_inputs" in path.stem.lower()


def user_func_kind(name: str) -> str | None:
    """The func kind a ``.py`` member holds, judged by its name, or None.

    By name and not by manifest: a manifest says ``text/x-python`` for any Python
    file, including an external_python *model*, which is not a funcs file and
    must never be split into defs.
    """
    path = Path(str(name or ""))
    if path.suffix.lower() != ".py":
        return None
    for kind in USER_FUNC_KINDS:
        if f"{kind}_funcs" in path.stem.lower():
            return kind
    return None


class OmexImportError(ValueError):
    """A COMBINE archive that could not be read (surface as HTTP 422)."""


def is_omex_filename(name: str) -> bool:
    return Path(str(name or "")).suffix.lower() in OMEX_SUFFIXES


def looks_like_omex(data: bytes) -> bool:
    """Whether ``data`` is a zip that plausibly holds a model.

    Extension alone is not enough -- archives are handed around as `.zip` too --
    and a zip that contains no model is not something to route through here.
    """
    if not data[:2] == b"PK":
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = [n.lower() for n in zf.namelist()]
    except zipfile.BadZipFile:
        return False
    return any(n.endswith(MODEL_SUFFIXES) for n in names) or any(
        n.endswith("manifest.xml") for n in names
    )


def read_manifest(zf: zipfile.ZipFile) -> dict | None:
    """``{"name", "entries": [{"location", "format", "master"}]}``, or None.

    Parsed once and handed to everything that needs it: which CellML is master,
    which members are declared as something other than observations, and (in
    :mod:`omex_export`) which entries have to be re-emitted verbatim.
    """
    for name in zf.namelist():
        if not name.lower().endswith("manifest.xml"):
            continue
        try:
            root = ET.fromstring(zf.read(name))
        except ET.ParseError:
            continue
        entries = [
            {
                "location": entry.get("location") or "",
                "format": entry.get("format") or "",
                "master": str(entry.get("master", "")).lower() == "true",
            }
            for entry in root.iter()
            if entry.tag.endswith("content")
        ]
        if entries:
            return {"name": name, "entries": entries}
    return None


def member_path(location: str) -> str:
    """A manifest location as the archive member it names: ``./a/b`` -> ``a/b``."""
    path = posixpath.normpath(location.strip())
    return "" if path == "." else path


def _sedml_model_source(sedml: bytes | None, location: str) -> str | None:
    """The member the SED-ML's first ``<model source>`` names, or None."""
    if not sedml:
        return None
    try:
        root = ET.fromstring(sedml)
    except ET.ParseError:
        return None
    for el in root.iter():
        if el.tag.rsplit("}", 1)[-1] == "model" and el.get("source"):
            return member_path(posixpath.join(posixpath.dirname(location), el.get("source")))
    return None


def _master_from_manifest(entries: list[dict], members: dict[str, bytes]) -> str | None:
    """The model member the manifest's master leads to, if any.

    Which CellML is the main model is the one thing file names cannot tell you,
    so this is the manifest's job. A master model is taken as it is; a master
    SED-ML (PhLynx marks its SED-ML master) leads to the model it runs.
    """
    for entry in entries:
        if not entry["master"]:
            continue
        loc = member_path(entry["location"])
        if loc.lower().endswith(MODEL_SUFFIXES):
            return loc
        source = _sedml_model_source(members.get(loc), loc)
        if source and source in members and source.lower().endswith(MODEL_SUFFIXES):
            return source
    return None


def formats_by_member(entries: list[dict]) -> dict[str, str]:
    """``{basename(lower): format}`` from manifest entries.

    Keyed on the basename because manifest locations are relative and may or may
    not carry a leading ``./`` or a directory prefix -- the same comparison
    :func:`unpack` makes for the master model.
    """
    out: dict[str, str] = {}
    for entry in entries:
        loc = entry["location"].lstrip("./")
        if not loc or loc == ".":
            continue
        out[Path(loc).name.lower()] = entry["format"]
    return out


def _declared_phlynx_state(name: str, formats: dict[str, str]) -> bool:
    """Whether the manifest declares this member as PhLynx's own editor state.

    ``application/x.vnd.phlynx-flow+json`` and ``-changes+json``. Kept beside the
    model like ``module_config.json`` so a study can be reopened in PhLynx with
    the same memory (#149), and -- as importantly -- kept *out* of the obs_data
    candidate pool, which is where an unrecognised JSON otherwise lands.
    """
    fmt = str(formats.get(Path(name).name.lower(), "")).lower()
    return any(marker in fmt for marker in (PHLYNX_FLOW_FORMAT, PHLYNX_CHANGES_FORMAT))


def _declared_study(name: str, formats: dict[str, str]) -> bool:
    """Whether the manifest declares this member as a CUFLynx study manifest."""
    fmt = str(formats.get(Path(name).name.lower(), "")).lower()
    return "x.vnd.cuflynx-study+json" in fmt


def _declared_non_obs(name: str, formats: dict[str, str]) -> bool:
    fmt = str(formats.get(Path(name).name.lower(), "")).lower()
    return any(marker in fmt for marker in _NON_OBS_FORMAT_MARKERS)


def _json_object_has(blob: bytes | None, keys: tuple[str, ...]) -> bool:
    """Whether ``blob`` is a JSON object with any of ``keys`` at its top level."""
    if not blob:
        return False
    try:
        doc = json.loads(blob.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return False
    return isinstance(doc, dict) and any(k in doc for k in keys)


def obs_verdict(blob: bytes | None) -> tuple[str, bool]:
    """``(reason, identified)`` for a JSON member that was not taken as obs_data.

    ``identified`` is the half that decides whether the user hears about it. A
    member CUFLynx could *read* and positively rule out -- a JSON object with
    neither ``data_items`` nor ``protocol_info``, or one the manifest declares as
    something else -- is simply not observations, and saying so for every such
    member turns the import banner into a list of files nobody was wondering
    about. PhLynx's own archives carry three.

    A member CUFLynx could **not** read is a different matter: an obs_data one
    typo away from loading is indistinguishable, from the outside, from an
    archive that never carried observations. Those stay reported, which is the
    whole reason this function returns a reason rather than a boolean.
    """
    reason = why_not_obs_data(blob)
    if not reason:
        return "", False
    if reason.startswith("it is a module config"):
        return reason, True
    unreadable = (
        blob is None
        or not blob.strip()
        or reason.startswith(("it is not valid JSON", "it is not UTF-8"))
    )
    return reason, not unreadable


def why_not_obs_data(blob: bytes | None) -> str:
    """Why a JSON member is not plausibly an obs_data -- "" when it is.

    The reason, not merely the verdict, because an archive whose observations
    were passed over used to import as *silence*: the model landed, the
    observations tab stayed empty, and nothing said which member had been looked
    at or what was wrong with it. A file one typo'd key away from loading looks
    exactly like an archive that never carried observations at all.

    :func:`unpack` carries these out as ``obs_skipped`` so the importer can say
    which member it read and why it did not take it.
    """
    if blob is None:
        return "it is not in the archive"
    if not blob.strip():
        return "it is empty"
    try:
        doc = json.loads(blob.decode("utf-8"))
    except UnicodeDecodeError:
        return "it is not UTF-8 text"
    except ValueError as exc:
        return f"it is not valid JSON ({exc})"
    if isinstance(doc, list):
        if doc and all(isinstance(e, dict) and ("module_type" in e or "vessel_type" in e) for e in doc):
            return "it is a module config (a list of module entries), not observations"
        # a bare list is only ever taken by its name (see _classify)
        return (
            "it is a JSON list, which is only taken as the obs_data under an obs_data name "
            "(obs_data.json or <name>_obs_data.json)"
        )
    if isinstance(doc, dict):
        if any(k in doc for k in OBS_DATA_KEYS):
            return ""
        keys = ", ".join(repr(k) for k in list(doc)[:6]) or "no keys at all"
        return (
            "it is a JSON object with none of 'data_items', 'protocol_info' or 'prediction_items' "
            f"(it has {keys})"
        )
    return f"it is a JSON {type(doc).__name__}, not an obs_data object or array"


def looks_like_calibration(blob: bytes | None) -> bool:
    """Whether a JSON member is a module-library calibration result.

    The module library (physiome-modules) writes one per calibrated
    instance as ``<instance>_calibration.json``: an object whose
    ``calibrated_parameters`` maps parameter names to values, beside ``cost``,
    ``method`` and ``date``. Matched by content as well as by name, so a renamed
    one is still kept out of the obs_data and params_for_id slots.
    """
    if not blob:
        return False
    try:
        doc = json.loads(blob.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return False
    return isinstance(doc, dict) and isinstance(doc.get("calibrated_parameters"), dict)


def _classify(
    names: list[str],
    formats: dict[str, str] | None = None,
    members: dict[str, bytes] | None = None,
) -> dict:
    """Sort archive members into the roles CUFLynx imports."""
    formats = formats or {}
    members = members or {}
    # A packed calibration workflow is a tree of its own (its steps' obs_data, its
    # modules' CellML): none of it is the study's model, obs_data or params_for_id.
    workflow_pack = [n for n in names if n.startswith(WORKFLOW_DIR)]
    names = [n for n in names if not n.startswith(WORKFLOW_DIR)]

    cellml = [n for n in names if n.lower().endswith(".cellml")]
    myokit = [n for n in names if n.lower().endswith(".mmt")]
    easyml = [n for n in names if n.lower().endswith(".model")]
    csvs = [n for n in names if n.lower().endswith(".csv")]
    jsons = [n for n in names if n.lower().endswith(".json")]

    def named(candidates, word):
        return [n for n in candidates if re.search(word, Path(n).name, re.I)]

    # The study manifest CUFLynx embeds (study_manifest.OMEX_FORMAT), by its declared
    # format and never by its name -- `<prefix>_cuflynx_study.json` would otherwise be
    # taken for a params_for_id whenever the prefix says "param". Out of every other
    # pool from here on.
    study = [n for n in jsons if _declared_study(n, formats)]
    jsons = [n for n in jsons if n not in study]

    # The module library's calibration result: ``<instance>_calibration.json``
    # and ``<instance>_calibrated_parameters.csv``. Both are claimed before the
    # params_for_id and obs_data pools are filled -- the CSV's name contains
    # "param", and the JSON is otherwise a leftover JSON the obs_data sniff reads.
    # Only those names (or a JSON with ``calibrated_parameters``): other files that
    # mention calibration, such as a ``calibration_workflow.json``, keep their roles.
    calibration_json = [
        n for n in jsons
        if re.search(r"(^|[_-])calibration\.json$", Path(n).name, re.I)
        or looks_like_calibration(members.get(n))
    ]
    calibration_csv = named(csvs, r"(^|[_-])calibrated_parameters\.csv$")
    csvs = [n for n in csvs if n not in calibration_csv]
    jsons = [n for n in jsons if n not in calibration_json]

    # Each role by its name, never by which member came first. A params_for_id is
    # `params_for_id.json` / `.csv`, or ends in `_params_for_id` (or `-params_for_id`);
    # the JSON wins, being the form CUFLynx stores and CA reads (a CSV is converted
    # on load). A model's parameter values, `<prefix>_parameters.json` (or the CSV
    # PhLynx writes), are not a params_for_id, and not observations either.
    params_named = r"(^|[_-])params_for_id\.(csv|json)$"
    params_csv = named(csvs, params_named)
    params_json = named(jsons, params_named)
    parameters = named(csvs + jsons, r"(^|[_-])parameters\.(csv|json)$")
    # PhLynx's editor state, by what the manifest calls it rather than by what it
    # is named. PhLynx flattened its workspace format (phlynx#542) and now writes
    # `flow-snapshot.json` + `changes.json` where it used to write
    # `module_config.json`, so matching on the filename stopped recognising any of
    # it: the layout was no longer kept beside the model, and -- because an
    # unrecognised member falls through to the observations pool -- both files were
    # then reported as candidates that had been "passed over" for an obs_data they
    # never claimed to be. The declared format is the part PhLynx controls and has
    # kept stable across that rename.
    module_config = [
        n for n in jsons
        if Path(n).name == MODULE_CONFIG_NAME or _declared_phlynx_state(n, formats)
    ]

    # A calibration workflow (CA's calibration_workflow.json, which the module
    # library's instance archives carry) is matched by name only: it is an object
    # with "steps", and must never be sniffed into the obs_data pool.
    calibration_workflow = [n for n in jsons if CALIBRATION_WORKFLOW_RE.search(Path(n).name)]

    spoken_for = (set(module_config) | set(params_json) | set(parameters)
                  | set(calibration_workflow)
                  # what a model's derivations are, and what it runs its Python ones from
                  | {n for n in jsons if n.endswith("_derivations.json")})
    # Held-out data (`<name>_validation_obs_data.json`) is never what to fit, by
    # any of the three rules below: taking it whenever nothing else turned up
    # would calibrate on the very data kept back to check the calibration.
    held_out = [n for n in jsons if re.search(r"(^|[_-])validation[_-]obs_data\.json$", Path(n).name, re.I)]
    candidates = [
        n
        for n in jsons
        if n not in spoken_for and n not in held_out and not _declared_non_obs(n, formats)
    ]
    # Three layers, first match wins, and with none there is no obs_data:
    #   1. the name: `obs_data.json` or `<anything>_obs_data.json` (or `-obs_data.json`);
    #   2. a JSON object naming itself with "obs_data_name";
    #   3. a JSON object with "data_items", "protocol_info" or "prediction_items" (an
    #      obs_data holding only held-out validation data has no data_items).
    # A bare list is only ever taken by name: a module config is a bare list of
    # entries too, and sniffing lists took a module library's config as its
    # observations.
    obs_named = named(candidates, r"(^|[_-])obs_data\.json$")
    obs = (
        obs_named
        or [n for n in candidates if _json_object_has(members.get(n), ("obs_data_name",))]
        or [n for n in candidates if _json_object_has(members.get(n), OBS_DATA_KEYS)]
    )

    # Only when nothing was found. With an obs_data in hand the leftover JSON is
    # simply not observations -- a PhLynx `simulation.json` is the normal case --
    # and reporting it would be noise. With nothing found, the same silence is
    # the whole problem, so every member that could have been the obs_data is
    # listed with the reason it was passed over.
    obs_skipped = []
    if not obs:
        for name in jsons:
            if name in spoken_for:
                continue  # a params_for_id, a model's parameters or PhLynx's own state
            declared = (formats or {}).get(Path(name).name.lower())
            if name in held_out:
                # reported: "your observations were not loaded" with nothing but
                # held-out data in the archive is worth one sentence
                obs_skipped.append({
                    "name": name,
                    "reason": "it is held-out validation data, never the obs_data to fit",
                    "identified": False,
                })
                continue
            if _declared_non_obs(name, formats):
                reason = f"the manifest declares it as {declared!r}"
                readable = True
            elif not members:
                reason = "its contents were not read"
                readable = False
            else:
                reason, readable = obs_verdict(members.get(name))
            # Reported unless the archive's own manifest accounts for it. A member
            # the producer listed and described is the producer's business --
            # PhLynx's `simulation.json` is one, and naming it on every import is
            # how a banner becomes something people click past. A member nothing
            # explains might be the observations under a name the sniff did not
            # recognise, and that is worth one sentence. Anything unreadable is
            # reported whatever the manifest says: a corrupt obs_data is exactly
            # the case this exists for.
            obs_skipped.append({
                "name": name,
                "reason": reason,
                # a module config is positively not observations, whatever the manifest says
                "identified": readable and (declared is not None or reason.startswith("it is a module config")),
            })

    # The user's own operation / cost / modifier funcs (#58, CA #303/#383): an
    # obs_data naming an operation the archive defines is not calibratable until
    # that func is installed, so the archive's copy is what installs it.
    user_funcs = [n for n in names if user_func_kind(n)]

    # A libcuflynx user_inputs yaml: the solver, its solver_info and dt the study
    # was run with. Only those are read from it (see main._solver_settings_from_
    # user_inputs); everything else in it describes CA's own file layout.
    user_inputs = [n for n in names if is_user_inputs_name(n)]

    return {
        "user_funcs": user_funcs,
        "user_inputs": user_inputs,
        "obs_skipped": obs_skipped,
        # A .mmt or an EasyML .model only counts when there is no CellML: an
        # archive holding both has presumably already been converted, and the
        # CellML is the authoritative copy -- re-converting would silently prefer
        # the source over the file the author chose to ship. EasyML comes last
        # for the same reason plus one of its own: `.model` is a generic suffix
        # that other tools use, so it is the least trustworthy claim to be a
        # model in the archive.
        "cellml": cellml or myokit or easyml,
        "params": params_json or params_csv,
        "obs": obs,
        "module_config": module_config,
        "study": study,
        "calibration_workflow": calibration_workflow,
        "workflow_pack": workflow_pack,
        "parameters": parameters,
        # JSON first: it carries the cost, the CSV only the values.
        "calibration": calibration_json + calibration_csv,
    }


def unpack(data: bytes) -> dict:
    """Read an archive into its roles, plus everything it holds.

    ``cellml`` keeps *every* CellML in the archive, with the master first: a
    non-flattened model needs its sister files, and the existing upload path
    already knows how to flatten a bundle. An archive whose model is a Myokit
    ``.mmt`` yields that instead, for the caller to convert.

    ``members`` and ``manifest`` are what make the archive re-emittable: an OMEX
    sent back to PhLynx has to carry every member CUFLynx does not understand
    through byte-for-byte (#287), and it cannot do that from four roles.
    """
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise OmexImportError(f"not a readable archive: {exc}") from exc

    with zf:
        names = [n for n in zf.namelist() if not n.endswith("/")]
        if not names:
            raise OmexImportError("the archive is empty")
        # Checked against the *declared* sizes, before a single member is read:
        # the point is to refuse a decompression bomb, not to notice one after it
        # has already been unpacked into memory.
        declared = sum(i.file_size for i in zf.infolist() if not i.filename.endswith("/"))
        if declared > MAX_UNCOMPRESSED_BYTES:
            raise OmexImportError(
                f"the archive expands to {declared // (1024 * 1024)} MB, over the "
                f"{MAX_UNCOMPRESSED_BYTES // (1024 * 1024)} MB limit"
            )
        members = {n: zf.read(n) for n in names}
        manifest = read_manifest(zf)
        entries = manifest["entries"] if manifest else []
        formats = formats_by_member(entries)
        roles = _classify(names, formats, members)
        if not roles["cellml"]:
            raise OmexImportError(
                "the archive contains no .cellml or .mmt file, so there is no model "
                "to load."
            )

        ordered = list(roles["cellml"])
        master = _master_from_manifest(entries, members)
        if not master and len(ordered) > 1:
            # No manifest says: the root of the import graph, when there is one.
            with contextlib.suppress(CellMLFlattenError):
                master = pick_main_cellml({n: members[n] for n in ordered})
        if master:
            ordered.sort(key=lambda n: n != master)

        def read_first(role_members):
            for m in role_members:
                return Path(m).name, members[m]
            return None, None

        # By archive path, not by name: an import href is a path, and a modular
        # model imports its units from `units/`.
        cellml = {n: members[n] for n in ordered}
        obs_name, obs_bytes = read_first(roles["obs"])
        params_name, params_bytes = read_first(roles["params"])
        cfg_name, cfg_bytes = read_first(roles["module_config"])
        wf_name, wf_bytes = read_first(roles["calibration_workflow"])
        # All of them: PhLynx used to keep its state in one file and now keeps it
        # in two, so "the first one found" silently drops half of it.
        phlynx_state = [
            (Path(n).name, members[n]) for n in roles["module_config"] if n in members
        ]

    study = _study_member(roles["study"], members)
    pack = {n[len(WORKFLOW_DIR):]: members[n] for n in roles["workflow_pack"]}

    out = {
        #: A packed calibration workflow (``workflow/``), as ``{path in the pack: bytes}``
        #: with ``calibration_workflow.json`` among them; None when there is none.
        "workflow_pack": pack if PACKED_WORKFLOW_NAME in pack else None,
        #: The embedded study manifest, as ``{"name", "manifest", "funcs"}``: what the
        #: archive says about solver settings and which members are the user's funcs
        #: (``funcs`` is ``{kind: (member name, bytes)}``). None when there is none.
        "study": study,
        "cellml": cellml,
        "master": ordered[0] if ordered else None,
        "obs": (obs_name, obs_bytes) if obs_bytes is not None else None,
        "params": (params_name, params_bytes) if params_bytes is not None else None,
        "module_config": (cfg_name, cfg_bytes) if cfg_bytes is not None else None,
        #: A calibration workflow carried by the archive, as ``(name, bytes)``.
        "calibration_workflow": (wf_name, wf_bytes) if wf_bytes is not None else None,
        #: Every PhLynx state member as ``(name, bytes)``. ``module_config`` above
        #: is the first of these, kept because callers predate there being more
        #: than one.
        "phlynx_state": phlynx_state,
        #: The module library's calibration members as ``(name, bytes)``, JSON
        #: before CSV. See :mod:`library_calibration`.
        "calibration": [(Path(n).name, members[n]) for n in roles["calibration"]],
        #: ``(kind, name, bytes)`` per user-funcs file, for the importer to install
        #: into the user funcs store (see :func:`user_func_kind`).
        "user_funcs": [
            (user_func_kind(n), Path(n).name, members[n]) for n in roles["user_funcs"]
        ],
        #: ``(name, bytes)`` of the first user_inputs yaml, or None.
        "user_inputs": next(
            ((Path(n).name, members[n]) for n in roles["user_inputs"]), None
        ),
        # Everything, under its archive-relative name, for re-emission (#290).
        "members": members,
        "manifest": manifest,
        # The role members by archive-relative name, so a writer can tell which
        # member to replace without re-running the name heuristics.
        # Why no observations were loaded, when none were (see `_classify`).
        "obs_skipped": roles["obs_skipped"],
        "roles": {
            "cellml": ordered,
            "obs": list(roles["obs"]),
            "params": list(roles["params"]),
            "parameters": list(roles["parameters"]),
            "module_config": list(roles["module_config"]),
            "study": list(roles["study"]),
            #: ``{kind: member}`` of the funcs the study manifest declares (what an
            #: export replaces); ``user_func_files`` is every member named like one.
            "user_funcs": {kind: name for kind, (name, _) in (study or {}).get("funcs", {}).items()},
            "calibration_workflow": list(roles["calibration_workflow"]),
            "workflow_pack": list(roles["workflow_pack"]),
            "calibration": list(roles["calibration"]),
            "user_func_files": list(roles["user_funcs"]),
            "user_inputs": list(roles["user_inputs"]),
        },
    }
    return out


def bundle_zip(files: dict[str, bytes]) -> bytes:
    """A zip (no ``manifest.xml``) of loose files keyed by their relative paths.

    How a folder or several dropped files become an archive :func:`unpack` reads, so a
    modular model keeps its module and ``units/`` files. A folder shared by every path
    (the dropped folder's own name) is stripped, and so is a leading ``/`` (a browser's
    ``fullPath``). A path with ``..`` or a drive letter is refused.
    """
    paths = {}
    for name, blob in files.items():
        path = str(name).replace("\\", "/").lstrip("/")
        parts = [p for p in path.split("/") if p not in ("", ".")]
        if not parts or ".." in parts or re.match(r"^[A-Za-z]:$", parts[0]):
            raise OmexImportError(f"{name!r} is not a path inside the folder")
        paths["/".join(parts)] = blob
    split = [p.split("/") for p in paths]
    while all(len(s) > 1 for s in split) and len({s[0] for s in split}) == 1:
        split = [s[1:] for s in split]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for parts, blob in zip(split, paths.values()):
            zf.writestr("/".join(parts), blob)
    return buf.getvalue()


def _study_member(names: list[str], members: dict[str, bytes]) -> dict | None:
    """The first embedded study manifest that reads, with the func members it names.

    One that does not read is passed over rather than failing the import: the rest of
    the archive is a perfectly good study without it.
    """
    import study_manifest  # noqa: PLC0415 - small, but keep this module's imports lean

    for name in names:
        try:
            manifest = json.loads(members[name].decode("utf-8"))
            study_manifest.check(manifest, name)
        except (ValueError, UnicodeDecodeError, study_manifest.ManifestError):
            continue
        funcs = {}
        for kind, member in (manifest.get("user_funcs") or {}).items():
            member = str(member).lstrip("./")
            if kind in study_manifest.USER_FUNC_KINDS and member in members:
                funcs[kind] = (member, members[member])
        return {"name": name, "manifest": manifest, "funcs": funcs}
    return None


def save_module_config(data: bytes, out_dir: str | None, name: str | None = None) -> str | None:
    """Keep PhLynx's editor state beside the outputs so it can be reopened (#149).

    Written under the name it arrived with, defaulting to ``module_config.json``
    for the single-file shape that predates PhLynx splitting its workspace in
    two. Saving both under one name would keep whichever was written last and
    silently lose the other.

    Validated as JSON before saving -- writing a corrupt file under a name PhLynx
    will try to read is worse than not writing one. Never fatal: the model still
    imported, and this is a convenience.
    """
    if not data or not out_dir:
        return None
    try:
        json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    try:
        target = Path(out_dir) / (Path(name).name if name else MODULE_CONFIG_NAME)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return str(target)
    except OSError:
        return None
