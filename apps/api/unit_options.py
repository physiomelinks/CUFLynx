"""Units a plotted variable can be shown in, with the factor from the model's unit (#136).

The plot's unit converter (#125) takes a unit and a factor typed by hand. This module
offers the units of the same dimension instead: those of UCUM's table of common units,
plus ``EXTRA_UNITS`` for the ones circulatory models use that the table lacks. Each is
read from UCUM's definitions (``ucum/``, shipped unchanged) into libCellML units, and
libCellML computes the factor from the model's own definition of its unit -- so
``kPa_per_s``, ``m3_per_s`` or ``J_per_m3`` convert by what the model says they are,
not by their names. Display only: the model, obs_data and runs keep the model's units.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
import zipfile
from functools import lru_cache
from pathlib import Path

from runtime_paths import is_frozen, resource_path

ESSENCE = "ucum-essence.xml"
TABLE = "TableOfExampleUcumCodesForElectronicMessaging.xlsx"

# Units circulatory and electrophysiology models use that UCUM's table lacks, in UCUM.
EXTRA_UNITS = [
    "m3", "Pa.s/m3", "mm[Hg].s/mL", "m3/Pa", "mL/mm[Hg]", "Pa/m3", "mm[Hg]/mL",
    "uA", "nA", "C", "uF", "kJ", "mJ", "W", "mW", "mN",
]

# Where UCUM's definitions stop: its base units, as libCellML's standard units, and the
# mole, which UCUM defines as a number (6.02e23) but CellML keeps as a dimension.
CELLML_ATOMS = {"m": "metre", "s": "second", "g": "gram", "K": "kelvin", "cd": "candela",
                "C": "coulomb", "rad": "radian", "mol": "mole"}

_SUP = str.maketrans("-0123456789", "⁻⁰¹²³⁴⁵⁶⁷⁸⁹")
_SUB = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")
_XL = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def ucum_dir() -> Path:
    return resource_path("ucum") if is_frozen() else Path(__file__).with_name("ucum")


def _symbol(element) -> str:
    """A printSymbol as plain text: ``m H<sub>2</sub>O`` -> ``mH₂O``."""
    if element is None:
        return ""
    text = element.text or ""
    for child in element:
        inner = "".join(child.itertext())
        text += (inner.translate(_SUB) if child.tag.endswith("sub") else
                 inner.translate(_SUP) if child.tag.endswith("sup") else inner) + (child.tail or "")
    return re.sub(r"\s+", "", text)


class Ucum:
    """UCUM's definitions, and the codes written with them."""

    def __init__(self, essence: Path):
        root = ET.fromstring(Path(essence).read_text(encoding="ascii")
                             .replace(' xmlns="http://unitsofmeasure.org/ucum-essence"', ""))
        self.prefixes = {p.get("Code"): (float(p.find("value").get("value")), p.findtext("name"),
                                         _symbol(p.find("printSymbol"))) for p in root.iter("prefix")}
        self.atoms = {}
        for kind in ("base-unit", "unit"):
            for u in root.iter(kind):
                value = u.find("value")
                self.atoms[u.get("Code")] = {
                    # with no printSymbol, the code without brackets or qualifier: [gal_us] -> gal
                    "name": u.findtext("name"),
                    "symbol": _symbol(u.find("printSymbol")) or re.sub(r"_.*", "", u.get("Code").strip("[]")),
                    "metric": kind == "base-unit" or u.get("isMetric") == "yes",
                    "linear": u.get("isSpecial") != "yes" and u.get("isArbitrary") != "yes",
                    "unit": None if value is None else value.get("Unit"),
                    "value": None if value is None or value.get("value") is None else float(value.get("value")),
                }

    def parse(self, code: str) -> dict:
        """``{factor, dims: {cellml unit: exponent}, symbol, name, numbers}``; ValueError if not linear."""
        out, i = self._term(code, 0)
        if i != len(code):
            raise ValueError(f"cannot read {code!r} at {i}")
        return out

    @lru_cache(maxsize=None)
    def _atom(self, code: str) -> tuple[float, tuple]:
        if code in CELLML_ATOMS:
            return 1.0, ((CELLML_ATOMS[code], 1),)
        atom = self.atoms[code]
        if not atom["linear"] or atom["unit"] is None:
            raise ValueError(f"{code} is not a linear unit")
        if atom["unit"] == "1":
            return atom["value"], ()
        inner = self.parse(atom["unit"])
        return atom["value"] * inner["factor"], tuple(inner["dims"].items())

    def _term(self, s: str, i: int):
        out = {"factor": 1.0, "dims": {}, "symbol": "", "name": "", "numbers": False}
        sign = 1
        if s.startswith("/", i):
            sign, i, out["symbol"], out["name"] = -1, i + 1, "1/", "per "
        while True:
            part, i = self._component(s, i)
            out["factor"] *= part["factor"] ** sign
            for ref, e in part["dims"].items():
                out["dims"][ref] = out["dims"].get(ref, 0) + sign * e
            out["symbol"] += part["symbol"]
            out["name"] += part["name"]
            out["numbers"] |= part["numbers"]
            if i < len(s) and s[i] in "./":
                sign = 1 if s[i] == "." else -1
                out["symbol"] += "·" if s[i] == "." else "/"
                out["name"] += " " if s[i] == "." else " per "
                i += 1
                continue
            out["dims"] = {k: v for k, v in out["dims"].items() if v}
            return out, i

    def _component(self, s: str, i: int):
        if s.startswith("(", i):
            inner, i = self._term(s, i + 1)
            if not s.startswith(")", i):
                raise ValueError(f"unclosed bracket in {s!r}")
            return dict(inner, symbol=f"({inner['symbol']})"), i + 1
        j = i
        while j < len(s) and s[j] not in "./(){":
            j = s.index("]", j) + 1 if s[j] == "[" else j + 1
        token, i = s[i:j], j
        if s.startswith("{", i):  # an annotation counts as 1
            i = s.index("}", i) + 1
        if not token:
            return {"factor": 1.0, "dims": {}, "symbol": "", "name": "", "numbers": True}, i
        if token.isdigit():
            return {"factor": float(token), "dims": {}, "symbol": token, "name": token, "numbers": True}, i
        m = re.fullmatch(r"(.*?)([+-]?\d+)?", token)
        unit, exponent = m.group(1), int(m.group(2) or 1)
        factor, dims, symbol, name = self._simple(unit)
        power = {1: "", 2: "square ", 3: "cubic "}.get(exponent, "")
        return {"factor": factor ** exponent, "dims": {r: e * exponent for r, e in dims},
                "symbol": symbol + (str(exponent).translate(_SUP) if exponent != 1 else ""),
                "name": power + name + ("" if power or exponent == 1 else f" to the power {exponent}"),
                "numbers": unit in ("10*", "10^")}, i

    def _simple(self, unit: str):
        if unit in ("10*", "10^"):
            return 10.0, (), "10", "ten"
        if unit in self.atoms:
            factor, dims = self._atom(unit)
            return factor, dims, self.atoms[unit]["symbol"], self.atoms[unit]["name"]
        for prefix in sorted(self.prefixes, key=len, reverse=True):
            atom = unit[len(prefix):]
            if unit.startswith(prefix) and atom in self.atoms and self.atoms[atom]["metric"]:
                value, pname, psym = self.prefixes[prefix]
                factor, dims = self._atom(atom)
                return value * factor, dims, psym + self.atoms[atom]["symbol"], pname + self.atoms[atom]["name"]
        raise ValueError(f"unknown unit {unit!r}")


def common_table(path: Path) -> list[tuple[str, str]]:
    """``[(UCUM code, description)]`` of the table's first sheet, read without a spreadsheet library."""
    with zipfile.ZipFile(path) as z:
        strings = ["".join(t.text or "" for t in si.iter(f"{_XL}t"))
                   for si in ET.fromstring(z.read("xl/sharedStrings.xml")).iter(f"{_XL}si")]
        rows = []
        for row in ET.fromstring(z.read("xl/worksheets/sheet1.xml")).iter(f"{_XL}row"):
            cells = {}
            for c in row.iter(f"{_XL}c"):
                col = re.match(r"[A-Z]+", c.get("r")).group(0)
                v = c.find(f"{_XL}v")
                text = (strings[int(v.text)] if c.get("t") == "s" else v.text) if v is not None else \
                    "".join(t.text or "" for t in c.iter(f"{_XL}t"))
                cells[col] = (text or "").strip()
            rows.append(cells)
    header = next(r for r in rows if "UCUM_CODE" in r.values())
    code_col = next(k for k, v in header.items() if v == "UCUM_CODE")
    desc_col = next(k for k, v in header.items() if v.startswith("Description"))
    start = rows.index(header) + 1
    return [(r[code_col], " ".join(r.get(desc_col, "").split())) for r in rows[start:] if r.get(code_col)]


@lru_cache(maxsize=1)
def offered_units() -> tuple[dict, ...]:
    """Every unit offered, ``{ucum, symbol, name, factor, dims}``, one per symbol.

    The table's rows that are a quantity's unit -- not a count, a number times a unit
    (``24.h``), an annotated unit (``mL/min/{1.73_m2}``), an arbitrary or a non-linear
    one (``[IU]/L``, ``Cel``) -- then ``EXTRA_UNITS``, named from UCUM's names.
    """
    ucum = Ucum(ucum_dir() / ESSENCE)
    rows = [(code, desc) for code, desc in common_table(ucum_dir() / TABLE) if "{" not in code]
    rows += [(code, None) for code in EXTRA_UNITS]
    out, seen = [], set()
    for code, description in rows:
        try:
            unit = ucum.parse(code)
        except (ValueError, KeyError):
            continue
        if unit["numbers"] or not unit["dims"] or unit["symbol"] in seen:
            continue
        seen.add(unit["symbol"])
        out.append({"ucum": code, "symbol": unit["symbol"], "name": description or unit["name"],
                    "factor": unit["factor"], "dims": tuple(unit["dims"].items())})
    return tuple(out)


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


def _candidate(lc, unit):
    """``unit`` as libCellML units: its UCUM factor is the first part's multiplier."""
    units = lc.Units("cuflynx_candidate")
    for n, (reference, exponent) in enumerate(unit["dims"]):
        units.addUnit(reference, 0, float(exponent), unit["factor"] if n == 0 else 1.0)
    return units


def unit_options(path: Path, unit_names) -> dict[str, list[dict]]:
    """``{model unit: [{unit, factor, ucum, name}, ...]}`` for each unit in ``unit_names``.

    ``unit`` is the familiar symbol (mmHg), ``ucum`` its UCUM code (mm[Hg]) and ``name``
    UCUM's name for it. ``factor`` is what a value in the model's unit is multiplied by
    to read in ``unit`` (1 kPa = 7.50062 mmHg), the convention the plot's converter
    uses. Options run from the smallest unit to the largest. A unit with no compatible
    unit, and every unit of a model that is not CellML (an external Python model's units
    are only names), has none.
    """
    import libcellml as lc  # noqa: PLC0415

    model = _flat_model(path)
    if model is None:
        return {}
    candidates = [(u, _candidate(lc, u)) for u in offered_units()]
    out: dict[str, list[dict]] = {}
    for name in sorted(set(unit_names)):
        if name in ("dimensionless", ""):
            continue
        source = _model_units(lc, model, name)
        options = []
        for unit, units in candidates:
            if unit["symbol"] == name or not lc.Units.compatible(source, units):
                continue
            scaling = lc.Units.scalingFactor(source, units)
            if scaling:
                options.append({"unit": unit["symbol"], "factor": 1.0 / scaling,
                                "ucum": unit["ucum"], "name": unit["name"]})
        if options:
            out[name] = sorted(options, key=lambda o: -o["factor"])
    return out
