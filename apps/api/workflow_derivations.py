"""A Python derivation for a value of a workflow's target (Q-0337, Q-0379).

CellML derivations are the default: they come with the model (PhLynx, a module library) and are
not edited here. A value may instead be set by a Python function the user writes in CUFLynx.
This module writes it as libcuflynx reads it, beside the target's parameters file
(``<name>_parameters.json``):

* the function, in ``derivations/<derivation>.py`` (:data:`FUNCTIONS_DIR`);
* its entry in ``<name>_derivations.json`` (libcuflynx's ``derivations.schema.json``): its inputs
  (a parameter of the target, an obs_data ``input_item`` or ``data_item``), the output it sets,
  and its fixed constants, each ``{name, value, units, origin, reason, data_reference}``;
* the value's leaf in the parameters file: origin ``derived``, ``derivation`` naming it.

libcuflynx does the rest: generation makes each obs_data input and fixed constant a parameter
of the model, ``derivation_<derivation>/<symbol>``, which can be set by hand or calibrated, and
the simulation helper runs the function again whenever a parameter it reads is set
(``libcuflynx.derivations.runtime``, physiomelinks/circulatory_autogen#813). A libcuflynx
without that runtime raises :class:`DerivationsUnavailable`.
"""
from __future__ import annotations

import ast
import json
import os
import re

from ca_imports import CaImportError, ca_import

#: Where a derivation's function file goes, beside the derivations file.
FUNCTIONS_DIR = "derivations"
#: A derivation's name and its symbols: they name model parameters (``derivation_<name>/<symbol>``).
IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
#: What a fixed constant may record as its origin (libcuflynx's derivations schema).
CONSTANT_ORIGINS = ("measured", "inherited", "set_by_hand")

NEEDS_RUNTIME = (
    "Python derivations need a libcuflynx that runs them in the simulation "
    "(libcuflynx.derivations.runtime, physiomelinks/circulatory_autogen#813). Point Settings -> "
    "CA dir at one, or upgrade libcuflynx.")


class DerivationEditError(ValueError):
    """A Python derivation that cannot be written as asked; the message says why."""


class DerivationsUnavailable(RuntimeError):
    """The libcuflynx in use does not run Python derivations in the simulation."""


def _ca():
    """libcuflynx's derivations core, its Python method and its parameters_file."""
    try:
        ca_import("derivations.runtime")
        return (ca_import("derivations.core"), ca_import("derivations.python_method"),
                ca_import("utilities.parameters_file"))
    except (CaImportError, ImportError) as exc:
        raise DerivationsUnavailable(NEEDS_RUNTIME) from exc


def _read_json(path: str) -> dict:
    if not os.path.isfile(path):
        return {"derivations": []}
    with open(path, encoding="utf-8-sig") as fh:
        return json.load(fh)


def _write_json(path: str, doc: dict) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(doc, indent=2) + "\n")


def _function_name(source: str, function: str = "") -> str:
    """The function of ``source`` the derivation calls: ``function``, else its only (or first)
    top-level function. It takes ``(inputs, units)``."""
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        raise DerivationEditError(f"the function does not parse: line {exc.lineno}: {exc.msg}") \
            from exc
    defs = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
    if not defs:
        raise DerivationEditError("the source defines no function: write "
                                  "def derive(inputs, units): return {...}")
    name = function or next(iter(defs))
    node = defs.get(name)
    if node is None:
        raise DerivationEditError(f"the source defines no function {name!r}")
    if len(node.args.args) < 2 and node.args.vararg is None:
        raise DerivationEditError(f"{name} takes (inputs, units): a dict of the inputs' values "
                                  "and one of their units, and returns {output symbol: value}")
    return name


def _split_spec(spec: str) -> tuple[str | None, str]:
    """``file.py:function`` as (file, function); a function libcuflynx ships has no file."""
    file, sep, function = spec.rpartition(":")
    return (file, function) if sep and file.endswith(".py") else (None, spec)


def read(parameters_path: str, name: str) -> dict | None:
    """The target's own Python derivation ``name`` (in the derivations file beside
    ``parameters_path``), for the form: ``{name, inputs, outputs, fixed_constants, function,
    source, comment}``, the fixed constants as objects. None when there is none: a CellML
    derivation, or one of a module library."""
    core, _, _ = _ca()
    path = core.derivations_file_for(parameters_path)
    entry = next((e for e in _read_json(path).get("derivations") or []
                  if e.get("name") == name and "python" in e), None)
    if entry is None:
        return None
    file, function = _split_spec(entry["python"])
    source = ""
    if file:
        full = os.path.join(os.path.dirname(path), file)
        if os.path.isfile(full):
            with open(full, encoding="utf-8") as fh:
                source = fh.read()
    constants = [c if isinstance(c, dict) else {"name": c}
                 for c in entry.get("fixed_constants") or []]
    return {"name": name, "inputs": entry.get("inputs") or {},
            "outputs": entry.get("outputs") or {}, "fixed_constants": constants,
            "function": function, "source": source, "comment": entry.get("comment") or "",
            "file": path}


def _check(derivation: dict, output: str, names: set) -> dict:
    """The derivation the form sent, checked: ``{name, symbol, source, function, inputs,
    fixed_constants, comment}``; ``names`` the target's values a parameter input may read."""
    name = str(derivation.get("name") or "").strip()
    if not IDENTIFIER.match(name):
        raise DerivationEditError(f"{name!r} is not a derivation name: letters, digits and _, "
                                  "not starting with a digit")
    symbol = str(derivation.get("symbol") or "").strip()
    if not IDENTIFIER.match(symbol):
        raise DerivationEditError(f"{symbol!r} is not a symbol for the output: the key the "
                                  "function returns its value under")
    inputs = {}
    for key, ref in (derivation.get("inputs") or {}).items():
        if not IDENTIFIER.match(str(key)):
            raise DerivationEditError(f"input {key!r} is not a symbol: letters, digits and _")
        if not isinstance(ref, dict) or len(ref) != 1:
            raise DerivationEditError(f"input {key}: give one of parameter, input_item, data_item")
        kind, target = next(iter(ref.items()))
        target = str(target or "").strip()
        if kind not in ("parameter", "input_item", "data_item") or not target:
            raise DerivationEditError(f"input {key}: give one of parameter, input_item, "
                                      "data_item, and what it names")
        if kind == "parameter":
            if target == output:
                raise DerivationEditError(f"input {key}: {output} is the value it sets")
            if target not in names:
                raise DerivationEditError(f"input {key}: the target has no parameter {target!r}")
        inputs[key] = {kind: target}
    constants = []
    for c in derivation.get("fixed_constants") or []:
        cname = str(c.get("name") or "").strip()
        if not IDENTIFIER.match(cname):
            raise DerivationEditError(f"fixed constant {cname!r} is not a symbol")
        if cname in inputs:
            raise DerivationEditError(f"{cname} is both an input and a fixed constant")
        try:
            value = float(c.get("value"))
        except (TypeError, ValueError) as exc:
            raise DerivationEditError(f"fixed constant {cname}: {c.get('value')!r} is not a "
                                      "number") from exc
        units = str(c.get("units") or "").strip()
        if not units:
            raise DerivationEditError(f"fixed constant {cname}: give its units (a units name "
                                      "the model defines)")
        origin = c.get("origin") or "set_by_hand"
        if origin not in CONSTANT_ORIGINS:
            raise DerivationEditError(f"fixed constant {cname}: origin is one of "
                                      f"{', '.join(CONSTANT_ORIGINS)}")
        reason = str(c.get("reason") or "").strip()
        if origin == "set_by_hand" and not reason:
            raise DerivationEditError(f"fixed constant {cname}: set by hand, so say why it has "
                                      "this value")
        constant = {"name": cname, "value": value, "units": units, "origin": origin}
        if reason:
            constant["reason"] = reason
        reference = str(c.get("data_reference") or "").strip()
        if reference:
            constant["data_reference"] = reference
        constants.append(constant)
    if not inputs and not constants:
        raise DerivationEditError("the derivation reads nothing: give it an input or a fixed "
                                  "constant")
    source = str(derivation.get("source") or "")
    function = _function_name(source, str(derivation.get("function") or "").strip())
    return {"name": name, "symbol": symbol, "source": source, "function": function,
            "inputs": inputs, "fixed_constants": constants,
            "comment": str(derivation.get("comment") or "").strip()}


def write(parameters_path: str, kind: str, output: dict, derivation: dict, names: set) -> str:
    """Set the target's value ``output`` (its ``target_values`` row: name, value, units,
    derivation) by the Python derivation ``derivation`` (the form's: name, symbol, source,
    function, inputs, fixed_constants, comment), creating it or replacing the target's own one
    of that name. ``kind``: the parameters file's (libcuflynx's MODEL or MODULE); ``names``: the
    target's values. Returns the derivations file's path."""
    core, python_method, pf = _ca()
    target = output["name"]
    d = _check(derivation, target, names)
    path = core.derivations_file_for(parameters_path)
    folder = os.path.dirname(path)
    doc = _read_json(path)
    entries = list(doc.get("derivations") or [])
    own = None
    for e in entries:
        method = "CellML" if "cellml" in e else "Python"
        if e.get("name") == d["name"]:
            if "python" not in e:
                raise DerivationEditError(f"{d['name']} is a CellML derivation of the target: "
                                          "give the Python one another name")
            own = e
        elif target in (e.get("outputs") or {}).values():
            raise DerivationEditError(
                f"the {method} derivation {e.get('name')} sets {target}"
                + (": a CellML derivation is the default, changed in its own file"
                   if method == "CellML" else ": edit that one"))
    if own is None and output.get("derivation"):
        raise DerivationEditError(f"a derivation of the module library ({output['derivation']}) "
                                  f"sets {target}: it is changed in the library")
    outputs = {s: p for s, p in ((own or {}).get("outputs") or {}).items()
               if p != target and s != d["symbol"]}
    outputs[d["symbol"]] = target
    relative = f"{FUNCTIONS_DIR}/{d['name']}.py"
    entry = {"name": d["name"], "inputs": d["inputs"], "outputs": outputs,
             "python": f"{relative}:{d['function']}"}
    if d["fixed_constants"]:
        entry["fixed_constants"] = d["fixed_constants"]
    if d["comment"]:
        entry["comment"] = d["comment"]
    new_doc = {**doc, "derivations": [entry if e is own else e for e in entries]
               + ([] if own else [entry])}
    try:
        core.load_derivations(new_doc, folder)
    except Exception as exc:  # noqa: BLE001 -- the schema's and libcuflynx's checks, as said
        raise DerivationEditError(f"libcuflynx refuses the derivation: {exc}") from exc

    file = os.path.join(folder, *relative.split("/"))
    before = None
    if os.path.isfile(file):
        with open(file, encoding="utf-8") as fh:
            before = fh.read()
    os.makedirs(os.path.dirname(file), exist_ok=True)
    with open(file, "w", encoding="utf-8") as fh:
        fh.write(d["source"])
    try:
        python_method.derivation_function(entry["python"], folder)
    except Exception as exc:  # noqa: BLE001 -- the function as libcuflynx loads it
        if before is None:
            os.remove(file)
        else:
            with open(file, "w", encoding="utf-8") as fh:
                fh.write(before)
        raise DerivationEditError(f"libcuflynx cannot load the function: {exc}") from exc
    _write_json(path, new_doc)

    params = pf.read_parameters_file(parameters_path, kind=kind) \
        if os.path.isfile(parameters_path) else pf.new_document()
    for name in [p for p in (own or {}).get("outputs", {}).values() if p not in outputs.values()]:
        _undo_derived(pf, params, pf.name_path(name, kind), d["name"])
    where = pf.name_path(target, kind)
    leaf = dict(pf.get_leaf(params, where) or {
        "value": output.get("value"), "units": output.get("units") or "", "data_reference": ""})
    if leaf.get("value") is None:
        raise DerivationEditError(f"{target} has no value in the target to start from")
    leaf["origin"] = pf.DERIVED
    leaf[pf.DERIVATION] = d["name"]
    leaf.pop("reason", None)
    leaf.pop(pf.FIXED_CONSTANTS, None)
    pf.set_leaf(params, where, leaf)
    pf.write_parameters_file(parameters_path, params)
    return path


def _undo_derived(pf, params: dict, where: list, name: str) -> None:
    """A value derivation ``name`` no longer sets: no derivation, no origin recorded."""
    leaf = pf.get_leaf(params, where)
    if leaf and leaf.get(pf.DERIVATION) == name:
        leaf = {k: v for k, v in leaf.items()
                if k not in (pf.DERIVATION, pf.FIXED_CONSTANTS, "origin", "reason")}
        pf.set_leaf(params, where, leaf)


def _drop_node(doc: dict, where: list) -> None:
    """Remove the leaf at ``where`` from a parameters document, and parents it leaves empty."""
    trail, node = [], doc
    for key in where[:-1]:
        if not isinstance(node, dict) or key not in node:
            return
        trail.append((node, key))
        node = node[key]
    if isinstance(node, dict):
        node.pop(where[-1], None)
    for parent, key in reversed(trail):
        if parent[key]:
            break
        parent.pop(key)


def remove(parameters_path: str, kind: str, name: str) -> str:
    """Remove the target's own Python derivation ``name``: its entry, its function file when
    it is the one this module writes, and in the parameters file the derivation on the values
    it set (their origin then not recorded) and its own parameters
    (``derivation_<name>/<symbol>``) the file holds. Returns the derivations file's path."""
    core, _, pf = _ca()
    path = core.derivations_file_for(parameters_path)
    doc = _read_json(path)
    entries = doc.get("derivations") or []
    entry = next((e for e in entries if e.get("name") == name), None)
    if entry is None or "python" not in entry:
        raise DerivationEditError(f"the target has no Python derivation {name!r}")
    rest = [e for e in entries if e is not entry]
    if rest:
        _write_json(path, {**doc, "derivations": rest})
    else:
        os.remove(path)
    file, _ = _split_spec(entry["python"])
    if file == f"{FUNCTIONS_DIR}/{name}.py" and not any(
            _split_spec(e.get("python") or ":")[0] == file for e in rest):
        full = os.path.join(os.path.dirname(path), *file.split("/"))
        if os.path.isfile(full):
            os.remove(full)
    if os.path.isfile(parameters_path):
        params = pf.read_parameters_file(parameters_path, kind=kind)
        for target in (entry.get("outputs") or {}).values():
            _undo_derived(pf, params, pf.name_path(target, kind), name)
        own = f"{core.OWN_PREFIX}{name}/"
        for where, _ in list(pf.leaves(params)):
            if "/".join(where).startswith(own):
                _drop_node(params, list(where))
        pf.write_parameters_file(parameters_path, params)
    return path
