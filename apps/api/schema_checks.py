"""Whether libcuflynx checks input files against their JSON Schemas in this app.

libcuflynx skips every schema check, with one warning, when jsonschema does not import. In a
frozen app that happens when a data file of one of jsonschema's dependencies is left out of
the bundle (rfc3987_syntax's grammar, which it reads at import). ``status()`` asks libcuflynx
for the problems in an empty obs_data: only a check that really runs finds any, so this
covers jsonschema, its data files and libcuflynx's schemas together. ``GET /api/config``
reports it as ``schema_checks``, and the release smoke test fails on ``available: false``.

The schemas are physiome_schemas' (physiomelinks/physiome_schemas), which libcuflynx vendors at
a pinned tag and commit: ``physiome_schemas`` names that pin (libcuflynx's
``schemas.PHYSIOME_SCHEMAS``), None for a libcuflynx that pins none. CUFLynx keeps no copy of
any schema, so this pin is the version every file the app checks is checked against.
"""

from ca_imports import ca_import


def status() -> dict:
    """``{available, reason, physiome_schemas}``: ``reason`` says why the checks do not run,
    else None; ``physiome_schemas`` is ``pin()``."""
    return {**_checks(), "physiome_schemas": pin()}


def pin() -> dict | None:
    """``{tag, commit}`` of the physiome_schemas libcuflynx checks against, None when it pins
    none (or has no schemas)."""
    try:
        found = getattr(ca_import("libcuflynx.schemas"), "PHYSIOME_SCHEMAS", None)
    except ImportError:
        return None
    if not isinstance(found, dict) or not found.get("tag"):
        return None
    return {"tag": str(found["tag"]), "commit": str(found.get("commit") or "")}


def _checks() -> dict:
    try:
        validation = ca_import("libcuflynx.schemas.validation")
        schemas = ca_import("libcuflynx.schemas")
    except ImportError as exc:
        return {"available": False, "reason": f"this libcuflynx has no schema checks ({exc})"}
    try:
        import jsonschema  # noqa: F401
    except Exception as exc:  # noqa: BLE001 - a missing data file raises FileNotFoundError
        return {"available": False,
                "reason": f"jsonschema does not import ({type(exc).__name__}: {exc})"}
    try:
        found = validation.problems(schemas.OBS_DATA_SCHEMA, {})
    except Exception as exc:  # noqa: BLE001 - any failure means the checks do not run
        return {"available": False, "reason": f"{type(exc).__name__}: {exc}"}
    if not found:
        return {"available": False, "reason": "the obs_data schema refused nothing in an empty file"}
    return {"available": True, "reason": None}
