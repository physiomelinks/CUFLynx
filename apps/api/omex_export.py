"""Write a COMBINE archive back out, preserving what CUFLynx did not author (#290).

CUFLynx and PhLynx exchange a study as an ``.omex``. #287 fixes what that means:
the exchanged data is the flattened CellML, PhLynx expects CUFLynx to change only
the constants, and **every other member of the archive comes back untouched** --
PhLynx's ``flow.json`` / ``changes.json`` editor state, its SED-ML and
``simulation.json``, and anything CUFLynx has never heard of.

So the rule this module implements is *copy everything, replace three things*:

* the model CellML, by CUFLynx's flattened copy with the current parameter
  values substituted into its ``initial_value`` attributes -- or, when the
  archive's model imports others (PhLynx's modular export, #407), by the
  archive's own model with the values written into it, its imports and every
  imported file kept;
* params_for_id, by the study's own, so range and selection edits made in the
  params editor travel back;
* obs_data, by the study's own, so edits made in the observations and protocol
  editors travel back (#371). It keeps the archive's member name; an archive
  with none gets the study's under its own name.

PhLynx's own state files are never parsed, never
authored and never mutated: whichever of them arrived is exactly what leaves, and
none is invented when absent. #287 has not settled whether ``flow.json`` or
``module_config.json`` is authoritative, and this is what keeps CUFLynx from
having to care.

With no source archive at all -- a study assembled from three dropped files -- a
minimal one is synthesised rather than the send being refused: manifest, model,
obs_data, params_for_id, and no editor state, because CUFLynx has none to invent.

A calibration workflow travels as the directory libcuflynx's ``pack_workflow`` writes --
the workflow file, every step's obs_data and params_for_id, its module arrays, the module
versions it uses and its settings files, none of its results -- under ``workflow/``
(:data:`omex_import.WORKFLOW_DIR`), with the study manifest's ``workflow`` naming the
packed workflow file. Unpacked anywhere, that directory runs the whole workflow again.
"""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from xml.sax.saxutils import quoteattr

import model_derivations
import omex_import
import study_manifest
import calibrated_cellml
from cellml_flatten import has_imports
from cellml_meta import CellMLParseError, parse_cellml
from params_for_id import PARAM_COMPONENTS

#: The name a synthesised archive gives its model. PhLynx's URL loader looks the
#: member up by this exact name today, and per #287 the filename is ours to
#: choose, so choosing the one that works is free.
DEFAULT_MODEL_NAME = "model.cellml"

CELLML_FORMAT = "http://identifiers.org/combine.specifications/cellml"
OMEX_FORMAT = "http://identifiers.org/combine.specifications/omex"
MANIFEST_FORMAT = "http://identifiers.org/combine.specifications/omex-manifest"
MANIFEST_NAME = "manifest.xml"

_FORMATS_BY_SUFFIX = {
    ".cellml": CELLML_FORMAT,
    ".json": "application/json",
    ".csv": "text/csv",
    ".mmt": "http://purl.org/NET/mediatypes/text/x-myokit",
    ".py": "text/x-python",
}


class OmexExportError(ValueError):
    """The archive could not be built (surface as HTTP 422)."""


def _format_for(name: str) -> str:
    return _FORMATS_BY_SUFFIX.get(Path(name).suffix.lower(), "application/octet-stream")


def build_manifest(entries: list[dict]) -> bytes:
    """Serialise ``[{"location", "format", "master"}]`` as a COMBINE manifest.

    The self-referencing ``.`` entry and the manifest's own entry are mandatory
    and are emitted here rather than carried in ``entries``, so a caller only
    ever deals with real members.
    """
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<omexManifest xmlns="http://identifiers.org/combine.specifications/omex-manifest">',
        f'  <content location="." format="{OMEX_FORMAT}"/>',
        f'  <content location="./{MANIFEST_NAME}" format="{MANIFEST_FORMAT}"/>',
    ]
    for entry in entries:
        loc = entry["location"]
        master = ' master="true"' if entry.get("master") else ""
        lines.append(
            f"  <content location={quoteattr(loc)} "
            f"format={quoteattr(entry['format'])}{master}/>"
        )
    lines.append("</omexManifest>")
    lines.append("")
    return "\n".join(lines).encode("utf-8")


def substitute_values(cellml_text: str, values: dict[str, float]) -> tuple[str, dict]:
    """The model with ``values`` written into it, plus what happened.

    Delegates to :func:`calibrated_cellml.substitute_values` (libcuflynx's writer,
    or the built-in one on an older CA), which maps a params_for_id ``vessel/param``
    onto the model's owning component and substitutes without a libCellML
    round-trip. There is deliberately no second substituter here: a send and a
    saved calibrated model must write the same file for the same values.
    """
    if not values:
        return cellml_text, {"updated": [], "unresolved": [], "resolved": {}}
    return calibrated_cellml.substitute_values(cellml_text, values)


def outside_parameter_components(report: dict,
                                 components: tuple[str, ...] = PARAM_COMPONENTS) -> list[str]:
    """Written names whose owning component is not one PhLynx reads back (#287).

    A value written anywhere else is still written -- CUFLynx does not own the
    model's layout -- but the caller is told, because PhLynx will not pick it up.
    ``components``: the model's parameter components (``CellMLModel.parameter_components``:
    PhLynx's by id, #422), the same ones the resolver prefers, so what CUFLynx finds a
    parameter in and what it reports as readable cannot drift apart (#345)."""
    out = []
    for full_name, key in (report.get("resolved") or {}).items():
        component = key.partition("/")[0]
        if component not in components:
            out.append(f"{full_name} -> {key}")
    return sorted(out)


def _parameter_components(cellml_text: str) -> tuple[str, ...]:
    try:
        return parse_cellml(cellml_text).parameter_components
    except CellMLParseError:
        return PARAM_COMPONENTS


def _relative(location: str) -> str:
    return omex_import.member_path(location)


def _entry_for(location: str, master: bool = False) -> dict:
    return {
        "location": f"./{location}",
        "format": _format_for(location),
        "master": master,
    }


def _replace_member(
    members: dict[str, bytes],
    entries: list[dict],
    old_name: str | None,
    new_name: str,
    blob: bytes,
) -> None:
    """Write ``blob`` as ``new_name``, retiring ``old_name`` when it differs.

    The rename case is real: an archive from PhLynx carries a params_for_id
    ``.csv`` while CUFLynx stores the canonical ``.json`` (there is no converter
    back), so the outgoing archive must not keep both -- two files disagreeing
    about which is current is the same failure ``_save_params_file`` avoids
    inside the uploads dir.
    """
    if old_name and old_name != new_name:
        members.pop(old_name, None)
        base = Path(old_name).name.lower()
        entries[:] = [e for e in entries if Path(_relative(e["location"])).name.lower() != base]
    members[new_name] = blob
    base = Path(new_name).name.lower()
    if not any(Path(_relative(e["location"])).name.lower() == base for e in entries):
        entries.append(_entry_for(new_name))


def _final_member(parts, role, new_name, new_bytes, members):
    """The archive member that ends up holding ``role``, or None."""
    if new_bytes is not None and new_name in members:
        return new_name
    existing = (parts["roles"][role] or [None])[0] if parts else None
    return existing if existing in members else None


def _embed_study(members, entries, parts, study, funcs, model_member, obs_member,
                 params_member) -> None:
    """Write the study manifest and the user funcs into the archive.

    Results do not travel -- ``runs``, ``sensitivity``, ``emulator`` and ``study_dir``
    describe directories on one machine -- so they are dropped, and the paths that remain
    are archive members, which is what ``omex_import`` resolves them against.
    """
    roles = parts["roles"] if parts else {}
    old_funcs = roles.get("user_funcs") or {}
    func_members = {}
    for kind, (filename, blob) in sorted(funcs.items()):
        name = f"user_funcs/{filename}"
        _replace_member(members, entries, old_funcs.get(kind), name, blob)
        func_members[kind] = name
    # A func the study no longer has must not come back from the source archive.
    for kind, name in old_funcs.items():
        if kind not in func_members:
            members.pop(name, None)
            entries[:] = [e for e in entries if _relative(e["location"]) != name]

    # a workflow block from a manifest names files on one machine; the packed workflow, when
    # the archive has one, is what replaces it
    dropped = {"runs", "sensitivity", "emulator", "study_dir", "base_model", "user_inputs",
               "manifest_path", "missing", "workflow"}
    record = {"schema": study_manifest.SCHEMA}
    record.update({k: v for k, v in study.items() if v is not None and k not in dropped})
    packed = omex_import.WORKFLOW_DIR + omex_import.PACKED_WORKFLOW_NAME
    record.update({"model": model_member, "obs_data": obs_member,
                   "params_for_id": params_member, "user_funcs": func_members,
                   "workflow": packed if packed in members else None})
    record = {k: v for k, v in record.items() if v not in (None, {}, [])}

    prefix = study.get("study_name") or study.get("file_prefix") or "study"
    name = f"{prefix}{study_manifest.MANIFEST_SUFFIX}"
    old = (roles.get("study") or [None])[0]
    _replace_member(members, entries, old, name, (json.dumps(record, indent=2) + "\n").encode())
    for entry in entries:
        if _relative(entry["location"]) == name:
            entry["format"] = study_manifest.OMEX_FORMAT


def _embed_workflow(members, entries, workflow_files: dict[str, bytes]) -> None:
    """Replace the archive's packed workflow (``workflow/``) with ``workflow_files``.

    Members go in by their full path: the basename matching of :func:`_replace_member` is for
    the top-level roles, and a packed step's ``obs_data.json`` is not the study's.
    """
    prefix = omex_import.WORKFLOW_DIR
    for name in [n for n in members if n.startswith(prefix)]:
        del members[name]
    entries[:] = [e for e in entries if not _relative(e["location"]).startswith(prefix)]
    for relative, blob in sorted(workflow_files.items()):
        name = prefix + relative.replace("\\", "/")
        members[name] = blob
        entries.append(_entry_for(name))


def build_archive(
    *,
    cellml_text: str,
    values: dict[str, float] | None = None,
    source_archive: bytes | None = None,
    obs_bytes: bytes | None = None,
    obs_name: str = "obs_data.json",
    params_bytes: bytes | None = None,
    params_name: str = "params_for_id.json",
    model_name: str = DEFAULT_MODEL_NAME,
    model_path: str | Path | None = None,
    study: dict | None = None,
    funcs: dict[str, tuple[str, bytes]] | None = None,
    workflow_files: dict[str, bytes] | None = None,
    returned_files: dict[str, bytes] | None = None,
) -> tuple[bytes, dict]:
    """Return ``(omex_bytes, report)``.

    ``report`` carries the substitution outcome (``updated`` / ``unresolved`` /
    ``outside_parameters``) and ``members``, the names written.

    ``model_path`` is the file ``cellml_text`` was read from: the files its Python derivations
    run from go beside the model, unless the source archive has them there.

    ``study`` (``file_prefix``, ``study_name``, ``solver_info``, ...) and ``funcs``
    (``{kind: (filename, bytes)}``) are the two things a study needs that no other member
    carries: the settings it is solved with and the user funcs its obs_data and
    params_for_id name. They travel as a study manifest -- the same document circulatory
    _autogen writes beside a study's results, declared ``study_manifest.OMEX_FORMAT`` --
    with its paths pointing at the archive's own members, plus the func files under
    ``user_funcs/``. Both are CUFLynx's own, so unlike PhLynx's members they are replaced
    on the way out, never carried through stale.

    ``workflow_files`` (``{path in the pack: bytes}``, from ``pack_workflow``) replaces the
    source archive's packed workflow; without it one the source archive carries is kept.

    ``returned_files`` (``{name: bytes}``) are top-level members a completed workflow sends
    back: its target's module array and parameters file with the merged values, which PhLynx
    re-imports. Each replaces a top-level member of the same name.
    """
    members: dict[str, bytes] = {}
    entries: list[dict] = []
    parts: dict | None = None

    if source_archive:
        try:
            parts = omex_import.unpack(source_archive)
        except omex_import.OmexImportError as exc:
            raise OmexExportError(f"the stored archive could not be read: {exc}") from exc
        # Everything, byte for byte -- minus the manifest, which is rebuilt from
        # its own entries below so that a member CUFLynx retires cannot be left
        # behind as a dangling <content> line.
        manifest_name = (parts["manifest"] or {}).get("name")
        members = {
            name: blob
            for name, blob in parts["members"].items()
            if name != manifest_name
        }
        for entry in (parts["manifest"] or {}).get("entries", []):
            loc = _relative(entry["location"])
            if not loc or loc == "." or loc.lower().endswith(MANIFEST_NAME):
                continue
            entries.append(dict(entry))

    model_member = parts["roles"]["cellml"][0] if parts and parts["roles"]["cellml"] else None
    # A modular model (PhLynx's export, #407): the values go into the archive's
    # own model text and every module and units file leaves as it came, so
    # PhLynx gets back its own files. A constant that lives in a module file is
    # not in that text and is reported unresolved.
    modular = model_member is not None and has_imports(parts["members"][model_member])
    source_text = parts["members"][model_member].decode("utf-8") if modular else cellml_text
    new_cellml, report = substitute_values(source_text, values or {})

    if modular:
        members[model_member] = new_cellml.encode("utf-8")
        model_out = model_member
    elif model_member:
        # Exactly one CellML leaves. The others are the master's imports, and
        # CUFLynx's model is the *flattened* document that subsumes them --
        # shipping both would hand PhLynx the same definitions twice, and per
        # #287 several CellMLs is also the case where the master entry has to
        # disambiguate. This is the one member class not carried through
        # verbatim, and the flattening is why.
        for extra in parts["roles"]["cellml"][1:]:
            members.pop(extra, None)
            entries = [e for e in entries if _relative(e["location"]) != extra]
        _replace_member(members, entries, model_member, model_member, new_cellml.encode("utf-8"))
        model_out = model_member
        # `master` is deliberately left exactly as the source manifest had it. A
        # PhLynx archive marks its SED-ML master, not its CellML, and with one
        # CellML in the archive that file is used regardless (#287 answer 4) --
        # so rewriting the flag would edit a member we promised to return
        # untouched in order to say something already unambiguous.
    else:
        # Synthesised from a study that never came from an archive. Here nobody
        # else has claimed master, so the model takes it.
        model_out = model_name
        _replace_member(members, entries, None, model_out, new_cellml.encode("utf-8"))
        for entry in entries:
            entry["master"] = Path(_relative(entry["location"])).name.lower() == Path(
                model_out
            ).name.lower()

    if model_path is not None:
        folder = model_out.rpartition("/")[0]
        beside = [n for n in members if n.rpartition("/")[0] == folder]
        if not any(n.endswith(model_derivations.SUFFIX) for n in beside):
            for name, blob in model_derivations.members(model_path, Path(model_out).name).items():
                name = f"{folder}/{name}" if folder else name
                members[name] = blob
                entries.append(_entry_for(name))

    # params_for_id: refreshed from the study, because range and selection edits
    # made in CUFLynx are edits to the study and belong in what goes back.
    if params_bytes is not None:
        old = (parts["roles"]["params"] or [None])[0] if parts else None
        _replace_member(members, entries, old, params_name, params_bytes)

    # obs_data: the study's, under the archive's member name when it has one.
    if obs_bytes is not None:
        old = (parts["roles"]["obs"] or [None])[0] if parts else None
        _replace_member(members, entries, None, old or obs_name, obs_bytes)

    if workflow_files is not None:
        _embed_workflow(members, entries, workflow_files)

    for name, blob in sorted((returned_files or {}).items()):
        # by its full location: a packed step's file of the same basename is not this one
        members[name] = blob
        entries[:] = [e for e in entries if _relative(e["location"]) != name]
        entries.append(_entry_for(name))

    if study is not None:
        _embed_study(members, entries, parts, study, funcs or {}, model_out,
                     obs_member=_final_member(parts, "obs", obs_name, obs_bytes, members),
                     params_member=_final_member(parts, "params", params_name, params_bytes,
                                                 members))

    if parts and not parts["manifest"]:
        # A source with no manifest (a folder or plain zip): every member is listed and
        # the model is master, so the receiver need not guess which file it is.
        listed = {_relative(e["location"]) for e in entries}
        entries.extend(_entry_for(name, master=name == model_out)
                       for name in sorted(members) if name not in listed)

    report = {
        "updated": report.get("updated", []),
        "unresolved": report.get("unresolved", []),
        "outside_parameters": outside_parameter_components(report, _parameter_components(new_cellml)),
        "model_name": model_out,
        "members": sorted(members),
    }

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(MANIFEST_NAME, build_manifest(entries))
        for name in sorted(members):
            zf.writestr(name, members[name])
    return buf.getvalue(), report
