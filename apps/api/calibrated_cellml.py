"""Write parameter values into a CellML model (issue #114).

:func:`substitute_values` is the one entry point: the calibrated-model save of a
direct calibration run, the send to PhLynx (``omex_export``) and a module
library's calibration (``library_calibration``) all write through it. It is
libcuflynx's writer, ``param_id.calibrated_model.substitute_parameter_values``,
the one a workflow step's calibrated model is written with, so every calibrated
model is the same file for the same values (#307).

The values are keyed by their params_for_id ``vessel/param`` full names. CA's
writer substitutes them into the model's ``initial_value`` attributes as text,
so the rest of the document stays byte-for-byte intact, which the PhLynx exchange
depends on (#287). A model PhLynx wrote with component ids gets the value in
PhLynx's own parameter component (``instance_parameters_1``), not a modeller's
component of the bare name (#422).
"""

from __future__ import annotations

from ca_imports import ca_from


def substitute_values(cellml_text: str, values: dict[str, float]) -> tuple[str, dict]:
    """``(new_text, report)``: ``values`` (``vessel/param`` -> value) written into
    the model's ``initial_value`` attributes, nothing else changed.

    ``report`` is ``{"updated": [...], "unresolved": [...], "resolved": {name:
    "component/variable"}}``: the names written, those that match no constant
    (never silently dropped), and where each written one landed. ``resolved`` is
    how a send to PhLynx warns about a value written outside ``parameters`` /
    ``parameters_global`` (#287).
    """
    writer = ca_from("param_id.calibrated_model", "substitute_parameter_values")
    return writer(cellml_text, values)
