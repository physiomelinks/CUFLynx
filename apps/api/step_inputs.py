"""A workflow step's obs_data and params_for_id as its study tab shows them, and back.

CA hands most tabs the step's own files. Two kinds of step are shown a copy: one on a single
instance of the target, whose vessel its model calls ``mod``, and one whose protocol has
``params_to_change_factors``, resolved into values. :func:`to_step` turns an edited copy back
into what the step's file says.
"""

from __future__ import annotations

import json

#: What a step's obs_data and params_for_id are called on a model record.
ATTRS = {"obs_data": "obs_path", "params_for_id": "params_path"}
#: The vessel a single instance is in its own model (libcuflynx ``naming.STEP_VESSEL``).
STEP_VESSEL = "mod"
FACTORS = "params_to_change_factors"


def read(path) -> dict | list:
    with open(path, encoding="utf-8-sig") as handle:
        return json.load(handle)


def _renamed(value, place: str):
    """``value`` with every ``mod/x`` and ``mod__sub/x`` in it, keys too, put as the target
    names them: ``<place>/x`` and ``<place>__sub/x``."""
    if isinstance(value, dict):
        return {_renamed(k, place): _renamed(v, place) for k, v in value.items()}
    if isinstance(value, list):
        return [_renamed(v, place) for v in value]
    if isinstance(value, str) and "/" in value:
        vessel, _, rest = value.partition("/")
        if vessel == STEP_VESSEL or vessel.startswith(f"{STEP_VESSEL}__"):
            return f"{place}{vessel[len(STEP_VESSEL):]}/{rest}"
    return value


def _protocol(doc) -> dict:
    info = doc.get("protocol_info") if isinstance(doc, dict) else None
    return info if isinstance(info, dict) else {}


def to_step(edited, shown, own, place: str | None):
    """The ``edited`` document of a tab as its step's file says it. ``shown`` is the copy the
    tab was given and ``own`` the step's file; ``place`` the target's vessel when the copy
    names it ``mod``, else None. A factor stays a factor unless its values were edited."""
    if place:
        edited, shown = _renamed(edited, place), _renamed(shown, place)
    factors = _protocol(own).get(FACTORS)
    info = _protocol(edited)
    if not factors or not info:
        return edited
    values = dict(info.get("params_to_change") or {})
    before = _protocol(shown).get("params_to_change") or {}
    kept = {}
    for name, rows in factors.items():
        if name in values and values[name] == before.get(name):
            kept[name] = rows
            del values[name]
    info = {**info, "params_to_change": values}
    if not values:
        del info["params_to_change"]
    if kept:
        info[FACTORS] = kept
    return {**edited, "protocol_info": info}
