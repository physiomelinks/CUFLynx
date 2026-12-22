"""A step's own model variables, named as the step's obs_data names them.

A step that calibrates one instance of the target runs that instance alone, as a model whose
vessel is ``mod``, while its obs_data names the instance: ``mod_module/x`` in the model is
``<instance>/x`` there.
"""

from __future__ import annotations

import re

#: A component of the step's instance (libcuflynx ``naming.STEP_VESSEL``) or of a submodule of
#: it, or its vessel: ``mod_module/x``, ``mod__sub_module/x``, ``mod/x``.
_STEP_NAME = re.compile(r"mod(?P<sub>__\w+?)?(_module)?/(?P<var>[^/]+)")


def at_place(name: str, place: str) -> str:
    """``name`` as the target names it when it is of the step's instance, at ``place``."""
    match = _STEP_NAME.fullmatch(name)
    return f"{place}{match['sub'] or ''}/{match['var']}" if match else name


def named_at(variables: dict, place: str) -> dict:
    """``variables`` (``GET /api/models/{id}/variables``) of a step at the target's instance
    ``place``, in the target's names. A parameter of the instance, listed as
    ``parameters/x_mod``, is ``<place>/x`` too; a global one keeps its name."""
    names = {}

    def rename(name: str) -> str:
        return names.get(name) or at_place(name, place)

    for alias, name in variables["aliases"].items():
        match = _STEP_NAME.fullmatch(alias)
        if match and name == f"parameters/{match['var']}_mod{match['sub'] or ''}":
            names[name] = rename(alias)

    out = {}
    for key, value in variables.items():
        if isinstance(value, dict):
            out[key] = {rename(k): rename(v) if key == "aliases" else v for k, v in value.items()}
        else:
            out[key] = [rename(v) for v in value]
    out["aliases"] = {k: v for k, v in out["aliases"].items() if k != v}
    return out
