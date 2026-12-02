"""Units a plotted variable can be shown in, with the factor from the model's unit (#136).

The plot's unit converter (#125) takes a unit and a factor typed by hand. This module
offers the common units of the same dimension instead, with the factor computed by
libCellML from the model's own definition of its units -- so ``kPa_per_s``,
``m3_per_s`` or ``J_per_m3`` convert by what the model says they are, not by their
names. Display only: the model, obs_data and runs keep the model's units.
"""
from __future__ import annotations

from pathlib import Path

# (label, [(reference, prefix, exponent, multiplier), ...]); a prefix is a power of 10.
# Grouped by quantity; a unit is offered wherever it is compatible, so the groups only
# keep the list readable.
COMMON_UNITS: list[tuple[str, list[tuple[str, int, float, float]]]] = [
    # time
    ("s", [("second", 0, 1, 1)]),
    ("ms", [("second", -3, 1, 1)]),
    ("min", [("second", 0, 1, 60)]),
    ("h", [("second", 0, 1, 3600)]),
    # frequency
    ("Hz", [("second", 0, -1, 1)]),
    ("1/min", [("second", 0, -1, 1 / 60)]),
    # length
    ("m", [("metre", 0, 1, 1)]),
    ("cm", [("metre", -2, 1, 1)]),
    ("mm", [("metre", -3, 1, 1)]),
    ("µm", [("metre", -6, 1, 1)]),
    # volume
    ("m³", [("metre", 0, 3, 1)]),
    ("L", [("litre", 0, 1, 1)]),
    ("mL", [("litre", -3, 1, 1)]),
    ("µL", [("litre", -6, 1, 1)]),
    # flow
    ("m³/s", [("metre", 0, 3, 1), ("second", 0, -1, 1)]),
    ("L/s", [("litre", 0, 1, 1), ("second", 0, -1, 1)]),
    ("mL/s", [("litre", -3, 1, 1), ("second", 0, -1, 1)]),
    ("L/min", [("litre", 0, 1, 1), ("second", 0, -1, 1 / 60)]),
    ("mL/min", [("litre", -3, 1, 1), ("second", 0, -1, 1 / 60)]),
    # pressure
    ("Pa", [("pascal", 0, 1, 1)]),
    ("kPa", [("pascal", 3, 1, 1)]),
    ("mmHg", [("pascal", 0, 1, 133.322387415)]),
    ("cmH₂O", [("pascal", 0, 1, 98.0665)]),
    ("bar", [("pascal", 5, 1, 1)]),
    # vascular resistance, compliance, elastance
    ("Pa·s/m³", [("pascal", 0, 1, 1), ("second", 0, 1, 1), ("metre", 0, -3, 1)]),
    ("mmHg·s/mL", [("pascal", 0, 1, 133.322387415), ("second", 0, 1, 1), ("litre", -3, -1, 1)]),
    ("m³/Pa", [("metre", 0, 3, 1), ("pascal", 0, -1, 1)]),
    ("mL/mmHg", [("litre", -3, 1, 1), ("pascal", 0, -1, 133.322387415)]),
    ("Pa/m³", [("pascal", 0, 1, 1), ("metre", 0, -3, 1)]),
    ("mmHg/mL", [("pascal", 0, 1, 133.322387415), ("litre", -3, -1, 1)]),
    # mass
    ("kg", [("gram", 3, 1, 1)]),
    ("g", [("gram", 0, 1, 1)]),
    ("mg", [("gram", -3, 1, 1)]),
    # amount
    ("mol", [("mole", 0, 1, 1)]),
    ("mmol", [("mole", -3, 1, 1)]),
    ("µmol", [("mole", -6, 1, 1)]),
    ("nmol", [("mole", -9, 1, 1)]),
    # concentration
    ("mol/m³", [("mole", 0, 1, 1), ("metre", 0, -3, 1)]),
    ("M", [("mole", 0, 1, 1), ("litre", 0, -1, 1)]),
    ("mM", [("mole", -3, 1, 1), ("litre", 0, -1, 1)]),
    ("µM", [("mole", -6, 1, 1), ("litre", 0, -1, 1)]),
    ("nM", [("mole", -9, 1, 1), ("litre", 0, -1, 1)]),
    # electrical
    ("V", [("volt", 0, 1, 1)]),
    ("mV", [("volt", -3, 1, 1)]),
    ("A", [("ampere", 0, 1, 1)]),
    ("mA", [("ampere", -3, 1, 1)]),
    ("µA", [("ampere", -6, 1, 1)]),
    ("nA", [("ampere", -9, 1, 1)]),
    ("pA", [("ampere", -12, 1, 1)]),
    ("C", [("coulomb", 0, 1, 1)]),
    ("F", [("farad", 0, 1, 1)]),
    ("µF", [("farad", -6, 1, 1)]),
    ("Ω", [("ohm", 0, 1, 1)]),
    # energy, power, force
    ("J", [("joule", 0, 1, 1)]),
    ("kJ", [("joule", 3, 1, 1)]),
    ("mJ", [("joule", -3, 1, 1)]),
    ("W", [("watt", 0, 1, 1)]),
    ("mW", [("watt", -3, 1, 1)]),
    ("N", [("newton", 0, 1, 1)]),
    ("mN", [("newton", -3, 1, 1)]),
]


def _flat_model(path: Path):
    """The model at ``path`` with its imports resolved, or None if it is not CellML."""
    import libcellml as lc  # noqa: PLC0415 - only this route needs it

    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return None
    model = lc.Parser(False).parseModel(text)
    if model is None or model.componentCount() == 0:
        return None
    if model.hasUnresolvedImports():
        importer = lc.Importer(False)
        importer.resolveImports(model, str(Path(path).parent) + "/")
        if model.hasUnresolvedImports():
            return None
        model = importer.flattenModel(model)
    return model


def _model_units(lc, model, name: str):
    """The model's units ``name``, or the standard unit of that name."""
    units = model.units(name)
    if units is None:
        units = lc.Units(f"cuflynx_{name}")
        units.addUnit(name)
    return units


def _candidate(lc, parts):
    units = lc.Units("cuflynx_candidate")
    for reference, prefix, exponent, multiplier in parts:
        units.addUnit(reference, prefix, float(exponent), float(multiplier))
    return units


def unit_options(path: Path, unit_names) -> dict[str, list[dict]]:
    """``{model unit: [{unit, factor}, ...]}`` for each unit in ``unit_names``.

    ``factor`` is what a value in the model's unit is multiplied by to read in
    ``unit`` (1 kPa = 7.50062 mmHg), the convention the plot's converter uses. A unit
    with no compatible common unit, and every unit of a model that is not CellML
    (an external Python model's units are only names), has none.
    """
    import libcellml as lc  # noqa: PLC0415

    model = _flat_model(path)
    if model is None:
        return {}
    candidates = [(label, _candidate(lc, parts)) for label, parts in COMMON_UNITS]
    out: dict[str, list[dict]] = {}
    for name in sorted(set(unit_names)):
        if name in ("dimensionless", ""):
            continue
        source = _model_units(lc, model, name)
        options = []
        for label, units in candidates:
            if label == name or not lc.Units.compatible(source, units):
                continue
            scaling = lc.Units.scalingFactor(source, units)
            if scaling:
                options.append({"unit": label, "factor": 1.0 / scaling})
        if options:
            out[name] = options
    return out
