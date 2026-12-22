"""The canonical JSON form of a circulatory_autogen ``params_for_id``.

JSON is the only form circulatory_autogen reads (``libcuflynx.utilities.
params_for_id_file``). A CSV row can only say "one parameter name, in these
vessels" -- a group is forced to share a single ``param_name`` and there is
nowhere to put a parameter that *modifies* other parameters.

An uploaded CSV is **converted to this JSON on the way in** and stored as JSON:
one code path after the front door, and a file CA reads. Everything downstream
sees only the JSON form.

    {
      "version": 1,
      "params": [
        {"targets": ["aortic_root/C"], "min": 1e-9, "max": 5e-8},
        {"targets": ["heart/lv/E_A", "heart/rv/E_A"], "min": 1e8, "max": 1e9}
      ]
    }

``params`` rather than ``parameters`` because that is already CA's key --
``get_param_id_info_from_entries`` unwraps ``{"params": [...]}``.

``targets`` names parameters as CA's users write them: ``<vessel>/<variable>``,
a nested vessel by its path (``heart/lv/E_A`` for the model's ``heart__lv``).
A list of names has no reason to share a ``param_name``, so arbitrary
parameters can be grouped. One target is the ordinary single-parameter case;
several mean one value set on all of them.

**The CSV -> JSON conversion is CA's** (``ObsAndParamDataParser.
params_for_id_csv_to_json``, which is what ``cuflynx-upgrade params-for-id``
writes), so a column CA adds flows through without an edit here and the two
repositories cannot disagree about the mapping. The app bundles libcuflynx, so
the converter is always there; a circulatory_autogen chosen in Settings that
lacks it gets a :class:`ParamsJsonError` asking for the JSON form.
"""

from __future__ import annotations

import json

SCHEMA_VERSION = 1


class ParamsJsonError(ValueError):
    """Raised for a malformed params_for_id document (maps to HTTP 422)."""


def prior_param_names() -> tuple:
    """The prior hyper-parameter names CA recognises.

    Introspected from CA's vocabulary with a fallback, so a hyper-parameter CA
    adds is carried through without a change here. Deliberately *not* conditional
    on CA being importable: these names decide whether a key is read at all,
    and dropping them when CA is unreachable would silently discard the
    hyper-parameters rather than merely fail to validate them.
    """
    try:
        from solver_options import get_param_prior_types  # noqa: PLC0415

        names = tuple(
            spec["name"]
            for t in get_param_prior_types().get("types", [])
            for spec in (t.get("params") or [])
            if spec.get("name")
        )
        if names:
            return names
    except Exception:  # noqa: BLE001 - any CA import/shape problem falls back
        pass
    return ("prior_mean", "prior_std", "prior_lambda")


def looks_like_json(data: bytes | str) -> bool:
    """Whether this payload should be read as JSON rather than CSV.

    Sniffed from the first non-space character rather than from a filename: the
    upload path receives bytes, and a user who renames a file should still get
    the parser their content needs.
    """
    if isinstance(data, bytes):
        data = data.decode("utf-8-sig", errors="replace")
    return data.lstrip()[:1] in ("{", "[")


def load_doc(data: bytes | str | dict, modifiers_path: str | None = None) -> dict:
    """Parse and normalise a params_for_id JSON payload.

    Validation and defaults-folding are **CA's** whenever it is importable
    (``resolve_params_for_id_doc``): unknown keys, duplicate names,
    targets-XOR-modifies and the modifier relationship rules, with CA's own
    wording -- the same verdict a calibration would give later. Without CA the
    local fold runs with the minimal structural checks the sliders need;
    everything deeper re-runs at calibration time anyway. ``modifiers_path`` is the
    user's own modifier functions file, whose names are accepted beside CA's.
    """
    if isinstance(data, (dict, list)):
        doc = data
    else:
        if isinstance(data, bytes):
            data = data.decode("utf-8-sig", errors="replace")
        try:
            doc = json.loads(data)
        except ValueError as exc:
            raise ParamsJsonError(f"could not parse JSON: {exc}") from exc

    # A bare list is accepted because CA's own entry point does
    # (`get_param_id_info_from_entries` takes a list of dicts), and rejecting
    # what CA accepts would make the two formats subtly different.
    if isinstance(doc, list):
        doc = {"params": doc}
    if not isinstance(doc, dict):
        raise ParamsJsonError("params_for_id JSON must be an object or a list of parameters")

    params = doc.get("params")
    if params is None:
        raise ParamsJsonError("params_for_id JSON has no 'params' list")
    if not isinstance(params, list):
        raise ParamsJsonError("'params' must be a list of parameter objects")

    defaults = doc.get("defaults") or {}
    if not isinstance(defaults, dict):
        raise ParamsJsonError("'defaults' must be an object")

    version = doc.get("version", SCHEMA_VERSION)
    resolve = _ca_doc_resolver()
    if resolve is not None and params:
        own = {}
        unread = ""
        if modifiers_path:
            import user_funcs  # noqa: PLC0415

            try:
                own = {"modifier_funcs": user_funcs.modifier_funcs(modifiers_path)}
            except Exception as exc:  # noqa: BLE001 - a user's file may raise anything
                # Only a document that CA refuses without the file needs it.
                unread = (f" The modifier functions in {modifiers_path} could not be read: "
                          f"{type(exc).__name__}: {exc}")
        try:
            resolved = resolve({"version": version, "defaults": defaults, "params": params},
                               **own)
        except ValueError as exc:
            raise ParamsJsonError(f"{exc}{unread}") from exc
        return {"version": version, "defaults": defaults, "params": resolved}

    return {
        "version": version,
        "defaults": defaults,
        "params": [_resolved(entry, defaults, idx) for idx, entry in enumerate(params)],
    }


def _ca_doc_resolver():
    """CA's ``resolve_params_for_id_doc``, or None when CA is unreachable."""
    try:
        from ca_imports import ca_from, ensure_ca_path  # noqa: PLC0415

        ensure_ca_path()
        return ca_from(
            "parsers.PrimitiveParsers", "ObsAndParamDataParser"
        ).resolve_params_for_id_doc
    except (ImportError, AttributeError):
        return None


def _resolved(entry, defaults: dict, idx: int) -> dict:
    """One entry with the file's ``defaults`` filled in underneath it.

    Shallow per key, *including* inside ``prior_params``: a defaults block that
    sets ``prior_std`` for the whole file must not wipe an entry's own
    ``prior_mean``. Setting a family-wide prior in one place is the reason the
    block exists, so it has to compose rather than replace.
    """
    if not isinstance(entry, dict):
        raise ParamsJsonError(f"params[{idx}] must be an object")

    merged = dict(defaults)
    merged.update(entry)

    default_priors = defaults.get("prior_params") or {}
    entry_priors = entry.get("prior_params") or {}
    if default_priors or entry_priors:
        merged["prior_params"] = {**default_priors, **entry_priors}
    return merged


#: Why a params_for_id CSV cannot be read: the circulatory_autogen in use has no
#: CSV converter. Never says to set the CA directory: the app ships libcuflynx.
CSV_NEEDS_CONVERTER = (
    "This circulatory_autogen cannot read a params_for_id CSV (it has no "
    "params_for_id_csv_to_json). Upload the params_for_id as JSON instead: "
    "`cuflynx-upgrade params-for-id <file.csv>` writes it."
)


def csv_to_json(data: bytes | str) -> dict:
    """A params_for_id CSV as the canonical JSON structure, by CA's converter.

    CA's parse failures are translated into :class:`ParamsJsonError` -- it
    raises bare ``ValueError``/pandas errors, and anything that is not a
    ``ParamsJsonError`` escapes ``parse_params_for_id`` as an HTTP 500 instead
    of a 422 naming the problem.
    """
    text = data.decode("utf-8-sig", errors="replace") if isinstance(data, bytes) else data
    convert = _ca_csv_converter()
    if convert is None:
        raise ParamsJsonError(CSV_NEEDS_CONVERTER)
    try:
        doc = convert(text)
    except Exception as exc:  # noqa: BLE001 - CA raises bare ValueError / pandas errors
        raise ParamsJsonError(f"could not read params_for_id CSV: {exc}") from exc
    if not doc.get("params"):
        # CA's schema wants at least one entry
        raise ParamsJsonError("params_for_id CSV has a header but no rows.")
    return load_doc(doc)


def csv_to_file_text(data: bytes | str) -> str:
    """A params_for_id CSV as the JSON text to store: what ``cuflynx-upgrade
    params-for-id`` writes (CA's converter and ``dump_params_for_id``: one line per
    entry, numbers as numbers), or the document as plain JSON for a CA without
    ``dump_params_for_id``. Checked by :func:`csv_to_json` first, so a CSV it
    refuses raises :class:`ParamsJsonError` here too."""
    doc = csv_to_json(data)
    convert, dump = _ca_csv_converter(), _ca_dump()
    if dump is None:
        return json.dumps({k: v for k, v in doc.items() if k != "defaults" or v},
                          indent=2) + "\n"
    text = data.decode("utf-8-sig", errors="replace") if isinstance(data, bytes) else data
    return dump(convert(text))


def _ca_dump():
    """CA's ``dump_params_for_id``, or None when CA cannot provide it."""
    try:
        from ca_imports import ca_from, ensure_ca_path  # noqa: PLC0415

        ensure_ca_path()
        return ca_from("utilities.params_for_id_file", "dump_params_for_id")
    except (ImportError, AttributeError):
        return None


def _ca_csv_converter():
    """CA's ``params_for_id_csv_to_json``, or None when CA cannot provide it."""
    try:
        from ca_imports import ca_from, ensure_ca_path  # noqa: PLC0415

        ensure_ca_path()
        return ca_from(
            "parsers.PrimitiveParsers", "ObsAndParamDataParser"
        ).params_for_id_csv_to_json
    except (ImportError, AttributeError):
        return None


def entries_to_json(entries, defaults: dict | None = None) -> dict:
    """Canonical JSON for a list of :class:`params_for_id.ParamEntry`.

    What the editor writes back. ``targets`` order is preserved exactly as read:
    CA's ``baselines[i]`` are index-aligned with ``targets[i]``, so reordering
    here would silently pair a scale factor with the wrong parameter's baseline.
    """
    params = []
    for entry in entries:
        item: dict = {"name": entry.name or entry.qnames[0]}
        # A modifier writes `modifies` + `modifier` and never `targets` -- CA
        # refuses an entry carrying both. Keys outside CA's closed entry-key set
        # must never be invented here, or the file stops being CA-readable.
        if entry.modifies:
            item["modifies"] = list(entry.modifies)
            item["modifier"] = entry.operation or "scale"
            # The model constants the modifier function declared as inputs, as
            # this entry names them. Written back verbatim: dropping a key the
            # user authored is data loss, and without them CA cannot call a
            # modifier that takes any (`remainder`'s ``subtract``, CA #383).
            if entry.inputs:
                item["inputs"] = dict(entry.inputs)
        else:
            item["targets"] = list(entry.qnames)
        if entry.param_type:
            item["param_type"] = entry.param_type
        # An unbounded row's bounds are derived, not authored; writing them back
        # would freeze a derived value into the file and stop it tracking the
        # prior it came from.
        if not entry.unbounded:
            if entry.min is not None:
                item["min"] = entry.min
            if entry.max is not None:
                item["max"] = entry.max
        else:
            item["unbounded"] = True
        if entry.name_for_plotting:
            item["name_for_plotting"] = entry.name_for_plotting
        if entry.prior:
            item["prior"] = entry.prior
        if entry.prior_params:
            item["prior_params"] = dict(entry.prior_params)
        if entry.comment:
            item["comment"] = entry.comment
        params.append(item)

    return {"version": SCHEMA_VERSION, "defaults": dict(defaults or {}), "params": params}
