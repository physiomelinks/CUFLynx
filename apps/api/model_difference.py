"""Whether two CellML models compute the same thing, and which values differ.

A study that PhLynx returns has its model split into files, its constants in other
components and its units in a library file, so the text says nothing. :class:`Maths` reads a
flat CellML 2.0 model as its equations over connected variables, with every number in SI
base units, and :func:`difference` compares two of those whatever the components are called.
A variable no equation uses is not compared: it changes no result.
"""

from __future__ import annotations

import hashlib
import xml.etree.ElementTree as ET
from collections import Counter

from cellml_meta import _connected_pairs, _strip_ns

_BASE = ("ampere", "candela", "kelvin", "kilogram", "metre", "mole", "second")
#: CellML's standard units: the factor to SI base units, and the exponent of each.
_STANDARD = {
    **{name: (1.0, {name: 1}) for name in _BASE},
    "dimensionless": (1.0, {}), "radian": (1.0, {}), "steradian": (1.0, {}),
    "becquerel": (1.0, {"second": -1}), "hertz": (1.0, {"second": -1}),
    "coulomb": (1.0, {"ampere": 1, "second": 1}),
    "farad": (1.0, {"ampere": 2, "kilogram": -1, "metre": -2, "second": 4}),
    "gram": (1e-3, {"kilogram": 1}),
    "gray": (1.0, {"metre": 2, "second": -2}), "sievert": (1.0, {"metre": 2, "second": -2}),
    "henry": (1.0, {"ampere": -2, "kilogram": 1, "metre": 2, "second": -2}),
    "joule": (1.0, {"kilogram": 1, "metre": 2, "second": -2}),
    "katal": (1.0, {"mole": 1, "second": -1}),
    "litre": (1e-3, {"metre": 3}), "liter": (1e-3, {"metre": 3}), "meter": (1.0, {"metre": 1}),
    "lumen": (1.0, {"candela": 1}), "lux": (1.0, {"candela": 1, "metre": -2}),
    "newton": (1.0, {"kilogram": 1, "metre": 1, "second": -2}),
    "ohm": (1.0, {"ampere": -2, "kilogram": 1, "metre": 2, "second": -3}),
    "pascal": (1.0, {"kilogram": 1, "metre": -1, "second": -2}),
    "siemens": (1.0, {"ampere": 2, "kilogram": -1, "metre": -2, "second": 3}),
    "tesla": (1.0, {"ampere": -1, "kilogram": 1, "second": -2}),
    "volt": (1.0, {"ampere": -1, "kilogram": 1, "metre": 2, "second": -3}),
    "watt": (1.0, {"kilogram": 1, "metre": 2, "second": -3}),
    "weber": (1.0, {"ampere": -1, "kilogram": 1, "metre": 2, "second": -2}),
}
_PREFIXES = {
    "yotta": 24, "zetta": 21, "exa": 18, "peta": 15, "tera": 12, "giga": 9, "mega": 6,
    "kilo": 3, "hecto": 2, "deca": 1, "deci": -1, "centi": -2, "milli": -3, "micro": -6,
    "nano": -9, "pico": -12, "femto": -15, "atto": -18, "zepto": -21, "yocto": -24,
}
#: Stands for the value of a variable the comparison leaves out.
_ANY = "any"


def _hash(*parts) -> str:
    return hashlib.sha256(repr(parts).encode()).hexdigest()


def _number(text) -> float | None:
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def _rounded(value: float) -> str:
    """A number to ten digits: a file rewritten, or a unit converted, moves the last ones."""
    return f"{value:.10g}"


class Maths:
    """A flat CellML 2.0 model's equations, variables and values.

    ``values`` (``{component/variable: number}``) are used in place of the model's own, in
    the variable's units, as a parameters file beside the model sets them.
    """

    def __init__(self, text: str, values: dict[str, float] | None = None):
        root = ET.fromstring(text)
        self._units = {u.get("name"): u for u in root if _strip_ns(u.tag) == "units"}
        self._reduced: dict[str, tuple] = {}
        components = [c for c in root if _strip_ns(c.tag) == "component"]
        self.units: dict[str, str] = {}
        initial: dict[str, str] = {}
        for component in components:
            for var in component:
                if _strip_ns(var.tag) == "variable":
                    name = f"{component.get('name')}/{var.get('name')}"
                    self.units[name] = var.get("units") or "dimensionless"
                    if var.get("initial_value") is not None:
                        initial[name] = var.get("initial_value")
        self.group = self._groups(_connected_pairs(root))
        self.members: dict[str, list[str]] = {}
        for name, head in self.group.items():
            self.members.setdefault(head, []).append(name)

        #: Each variable's equations, as ``(text with holes, [variables in the holes])``.
        self.equations: list[tuple[str, list[str]]] = []
        #: The SI value of each connected set that has one.
        self.values: dict[str, float] = {}
        #: The variable that gives a state its initial value, where the model names one.
        self.start: dict[str, str] = {}
        for name, value in {**initial, **{k: v for k, v in (values or {}).items()
                                          if k in self.group}}.items():
            component, head = name.split("/")[0], self.group[name]
            if _number(value) is not None:
                self.values[head] = float(value) * self._si(self.units[name])[0]
            elif f"{component}/{value}" in self.group:   # a variable gives the initial value
                self.start[head] = self.group[f"{component}/{value}"]
        for head, source in self.start.items():
            if source in self.values:   # one file names the constant, another has its number
                self.values.setdefault(head, self.values[source])
            else:
                self.equations.append(("initial", [head, source]))
        for component in components:
            for math in component:
                if _strip_ns(math.tag) == "math":
                    for equation in math:
                        holes: list[str] = []
                        text = self._term(equation, component.get("name"), holes)
                        self.equations.append((text, holes))
        self.used = {v for _text, holes in self.equations for v in holes}
        self.used |= {source for head, source in self.start.items() if head in self.used}

    def _groups(self, pairs) -> dict[str, str]:
        parent = {name: name for name in self.units}

        def find(name: str) -> str:
            while parent[name] != name:
                parent[name] = parent[parent[name]]
                name = parent[name]
            return name

        for a, b in pairs:
            if a in parent and b in parent:
                parent[find(a)] = find(b)
        return {name: find(name) for name in parent}

    def _si(self, name: str) -> tuple[float, tuple]:
        """``(factor, ((base unit, exponent), ...))`` of the units ``name``; an unknown one,
        or one the model declares as a new base, stands for itself."""
        if name in self._reduced:
            return self._reduced[name]
        self._reduced[name] = (1.0, ((name, 1.0),))   # a definition that names itself ends here
        parts = [p for p in self._units.get(name, ()) if _strip_ns(p.tag) == "unit"]
        if parts:
            factor, dims = 1.0, Counter()
            for part in parts:
                exponent = float(part.get("exponent") or 1)
                prefix = part.get("prefix") or 0
                power = _PREFIXES[prefix] if prefix in _PREFIXES else float(prefix)
                inner, inner_dims = self._si(part.get("units"))
                factor *= float(part.get("multiplier") or 1) * (10.0 ** power * inner) ** exponent
                for base, n in inner_dims:
                    dims[base] += n * exponent
        elif name in _STANDARD:
            factor, dims = _STANDARD[name]
        else:
            return self._reduced[name]
        self._reduced[name] = (factor, tuple(sorted((b, float(n)) for b, n in dims.items() if n)))
        return self._reduced[name]

    def _unit_text(self, name: str) -> str:
        factor, dims = self._si(name)
        return f"{_rounded(factor)}{dims}"

    def _term(self, el, component: str, holes: list[str]) -> str:
        tag = _strip_ns(el.tag)
        if tag == "ci":
            name = f"{component}/{(el.text or '').strip()}"
            holes.append(self.group.get(name, name))
            return f"ci[{self._unit_text(self.units.get(name, 'dimensionless'))}]"
        if tag == "cn":
            digits = "e".join(t.strip() for t in el.itertext() if t.strip())
            units = next((v for k, v in el.attrib.items() if _strip_ns(k) == "units"),
                         "dimensionless")
            value = _number(digits)
            return f"cn[{digits if value is None else _rounded(value)} {self._unit_text(units)}]"
        inner = ",".join(self._term(child, component, holes) for child in el)
        return f"{tag}({inner or (el.text or '').strip()})"

    def starting_from(self, heads: set[str]) -> set[str]:
        """``heads`` and the states they give the initial value of."""
        return heads | {state for state, source in self.start.items() if source in heads}

    def fingerprint(self, left_out: set[str] = frozenset(), *, values: bool = True) -> Counter:
        """The equations as digests that depend on what each variable is in the whole model
        and not on its name: equal for two models that compute the same thing. ``left_out``
        are connected sets whose value is not compared; without ``values``, none is."""
        label = {v: _hash(_ANY if v in left_out or (not values and v in self.values)
                          else _rounded(self.values[v]) if v in self.values else None)
                 for _text, holes in self.equations for v in holes}
        kinds = 0
        # each round tells apart the variables whose equations differ, until none is left
        while len(set(label.values())) > kinds:
            kinds = len(set(label.values()))
            found: dict[str, list[str]] = {v: [] for v in label}
            for text, holes in self.equations:
                digest = _hash(text, [label[v] for v in holes])
                for place, v in enumerate(holes):
                    found[v].append(_hash(digest, place))
            label = {v: _hash(label[v], sorted(found[v])) for v in label}
        return Counter(_hash(text, [label[v] for v in holes]) for text, holes in self.equations)


def _same(study: Maths, other: Maths, study_out: set[str], other_out: set[str],
          values: bool = True) -> bool:
    return study.fingerprint(study_out, values=values) == other.fingerprint(other_out, values=values)


def _pairs(study: Maths, other: Maths) -> dict[str, str]:
    """``{other's connected set: study's}`` for the values the two name alike: by a whole
    ``component/variable``, else by the one variable name only a single set of each has."""
    def by_variable(model: Maths) -> dict[str, set[str]]:
        found: dict[str, set[str]] = {}
        for head in model.values:
            for name in model.members[head]:
                found.setdefault(name.split("/")[-1], set()).add(head)
        return found

    here, there = by_variable(study), by_variable(other)
    pairs = {}
    for head in other.values:
        heads = {study.group.get(n) for n in other.members[head]} & set(study.values)
        if len(heads) != 1:
            names = {n.split("/")[-1] for n in other.members[head]}
            heads = {h for n in names if len(there[n]) == 1 and len(here.get(n, ())) == 1
                     for h in here[n]}
        if len(heads) == 1:
            pairs[head] = heads.pop()
    return pairs


def difference(study: Maths, other: Maths, given: set[str] = frozenset()) -> dict | None:
    """How ``study`` differs from ``other``, or None when they compute the same thing.

    ``given`` are ``component/variable`` names of ``other`` whose value is not compared.
    Returns ``{equations, values}``: whether more than values differs, and
    ``[{name, study, other, units}]`` for each value that does, in ``other``'s units.
    """
    pairs = _pairs(study, other)
    other_out = other.starting_from({other.group[n] for n in given if n in other.group})
    study_out = study.starting_from({pairs[h] for h in other_out if h in pairs})
    other_out |= {h for h, own in pairs.items() if own in study_out}
    if _same(study, other, study_out, other_out):
        return None
    differ = {head: own for head, own in pairs.items()
              if head not in other_out and (head in other.used or own in study.used)
              and _rounded(study.values[own]) != _rounded(other.values[head])}
    changed = []
    for head, own in differ.items():
        if other.start.get(head) in differ or study.start.get(own) in differ.values():
            continue   # said once, by the constant that gives it
        # the longest variable name says most: ``R_T_systemic_T`` rather than ``R_T``
        name = max(other.members[head], key=lambda n: (len(n.split("/")[-1]), n))
        factor = other._si(other.units[name])[0]
        changed.append({"name": name, "study": float(_rounded(study.values[own] / factor)),
                        "other": float(_rounded(other.values[head] / factor)),
                        "units": other.units[name]})
    return {"equations": not _same(study, other, study_out, other_out, values=False),
            "values": changed}
