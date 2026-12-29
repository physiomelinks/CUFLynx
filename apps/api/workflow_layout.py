"""The Workflow view's chart as the user arranged it, and the arrows the user draws.

Two kinds of thing live here, in ``<workflow stem>.layout.json`` beside the workflow file
(CUFLynx's own file: CA never reads it, and the workflow means the same without it):

* **columns** -- ``{col: name}``: a stage column's own name, by the column in the layout's
  numbering (what a box's ``col`` pushes it to), given on the chart in place of "Stage n".
* **positions** -- ``{id: {col, row}}``: the column a box is pushed to (never left of what it
  takes from: the chart keeps every arrow pointing right) and its order within the column.
* **drafts** and **pending links** -- a step the user has put on the chart with **New step**
  but not yet run (``new-1``), and every arrow with a draft at either end. A draft has no
  kind until a panel's run makes it a step (the run's kind), so it cannot be in the workflow
  file; the run that makes it (``workflow_target {mode: "new_step", draft}``) gives the new
  step the draft's position, and its arrows join the workflow file as soon as both ends are
  steps.

An arrow between two steps is written straight into the workflow file, as CA's keys
(``fixed_from``, ``priors_from``, ``result_from``, ...), and CA checks it (:func:`set_link`).
"""

from __future__ import annotations

import copy
import json
import os
import re
import shutil

import study_workflow
from ca_imports import ca_import
from study_workflow import StudyWorkflowError

#: The keys an arrow the user draws can be: one step taking one source.
SINGLE_KEYS = ("result_from", "start_from", "emulator_from", "sensitivity_from",
               "params_for_id_from")
#: The keys a step can list several sources under.
LIST_KEYS = ("fixed_from", "priors_from", "combine_from")
#: The keys only an action box's step takes (a combine step's inputs), so a plain new step,
#: whose kind is the panel run that makes it, is never offered them.
ACTION_KEYS = {"combine_from": ("combine",)}
#: A combine step's methods (CA's ``combine.method``), the first CA's default.
COMBINE_METHODS = ("best_fit", "mean")
LINK_KEYS = SINGLE_KEYS + LIST_KEYS
#: The arrow from a calibration into a Fit calibrations together box: the calibration becomes a
#: part of the shared fit the box makes. Never written into the workflow file as an arrow.
PART_KEY = "parts"
#: What a priors_from entry may say besides its step (CA's ``prior``).
PRIOR_OPTIONS = ("kind", "inflate", "parameters")
DRAFT = re.compile(r"new-\d+")


def layout_path(workflow_path: str) -> str:
    stem, _ = os.path.splitext(workflow_path)
    return f"{stem}.layout.json"


def read(workflow_path: str) -> dict:
    """The layout of a workflow: ``{positions, drafts, links, columns, models}`` (empty when
    there is none). ``models``: the model a step with none of its own was made on (a reduction
    chosen by hand, from its model box), by step id, for a calibration made from it."""
    out = {"positions": {}, "drafts": [], "links": [], "columns": {}, "models": {}}
    try:
        with open(layout_path(workflow_path), encoding="utf-8") as handle:
            raw = json.load(handle)
    except (OSError, ValueError):
        return out
    if isinstance(raw, dict):
        for key, kind in (("positions", dict), ("drafts", list), ("links", list),
                          ("columns", dict), ("models", dict)):
            if isinstance(raw.get(key), kind):
                out[key] = raw[key]
    return out


def write(workflow_path: str, layout: dict) -> None:
    path = layout_path(workflow_path)
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(layout, indent=1) + "\n")
    os.replace(tmp, path)


def _step_ids(workflow_path: str) -> list[str]:
    return [s["id"] for s in study_workflow.read_raw(workflow_path).get("steps") or []]


def _is_draft(layout: dict, node: str) -> bool:
    return any(d.get("id") == node for d in layout["drafts"])


def _known(workflow_path: str, layout: dict, node: str) -> bool:
    return node in _step_ids(workflow_path) or _is_draft(layout, node)


# -- positions -----------------------------------------------------------------------------

def set_position(workflow_path: str, node: str, col: int, row: float) -> dict:
    """Put a box at column ``col`` (the column it is pushed to) and order ``row`` there."""
    layout = read(workflow_path)
    if not _known(workflow_path, layout, node):
        raise StudyWorkflowError(f"the workflow has no step {node!r}")
    layout["positions"][node] = {"col": max(0, int(col)), "row": float(row)}
    write(workflow_path, layout)
    return layout


def set_positions(workflow_path: str, positions: dict) -> dict:
    """Put several boxes at once (``{id: {col, row}}``): a drop in the gap between two
    columns makes a new column there, and every box right of it moves one column on."""
    layout = read(workflow_path)
    for node, at in positions.items():
        if not _known(workflow_path, layout, node):
            raise StudyWorkflowError(f"the workflow has no step {node!r}")
        layout["positions"][node] = {"col": max(0, int(at["col"])), "row": float(at["row"])}
    write(workflow_path, layout)
    return layout


# -- column names --------------------------------------------------------------------------

#: The longest name a column takes.
COLUMN_NAME_MAX = 60


def set_column_name(workflow_path: str, col: int, name: str) -> dict:
    """Name the stage column ``col`` (the layout's numbering); an empty name gives it back its
    own ("Stage n")."""
    layout = read(workflow_path)
    col = int(col)
    if col < 0:
        raise StudyWorkflowError("a column is numbered from 0")
    name = " ".join(str(name or "").split())
    if len(name) > COLUMN_NAME_MAX:
        raise StudyWorkflowError(f"a column's name is at most {COLUMN_NAME_MAX} characters")
    if name:
        layout["columns"][str(col)] = name
    else:
        layout["columns"].pop(str(col), None)
    write(workflow_path, layout)
    return layout


def shift_column_names(workflow_path: str, from_col: int) -> dict:
    """A new column at ``from_col``: every name from there on moves one column on, with the
    boxes it names."""
    layout = read(workflow_path)
    from_col = int(from_col)
    names = {}
    for key, name in layout["columns"].items():
        try:
            col = int(key)
        except ValueError:
            continue
        names[str(col + 1 if col >= from_col else col)] = name
    layout["columns"] = names
    write(workflow_path, layout)
    return layout


# -- drafts --------------------------------------------------------------------------------

#: The boxes of the step prep box's Actions: steps on no model, each made by its own form.
#: ``set``: values set by hand; ``combine``: a parameter set chosen from several
#: calibrations by cost; ``shared_fit``: several calibrations made one fit; ``figure``: figures drawn from other steps' results; ``simulate``:
#: one run of the merged target through its obs_data's protocol; ``sweep``: runs of the
#: merged target over ranges of parameters (all but ``set`` only where CA has the kind).
#: ``figure``, ``simulate`` and ``sweep`` run on the merged target, so they go after it.
ACTIONS = ("set", "combine", "shared_fit", "figure", "simulate", "sweep")


def add_draft(workflow_path: str, col: int | None = None, row: float | None = None,
              on_target: bool = False, model=None, action: str | None = None) -> str:
    """A new draft box (``new-<n>``); returns its id.

    ``model``: a model box (a step's model as the workflow file writes it): what it becomes
    is what is chosen for it (a panel's run, or its Simulation form). ``action``: an action
    box (:data:`ACTIONS`), made by its own form. ``on_target``: dropped after the target, a
    simulation or sweep of the merged target, made from its form (:func:`make_sweep`)."""
    if action is not None and action not in ACTIONS:
        raise StudyWorkflowError(f"an action box is one of {ACTIONS}")
    layout = read(workflow_path)
    taken = {d.get("id") for d in layout["drafts"]} | set(_step_ids(workflow_path))
    n = 1
    while f"new-{n}" in taken:
        n += 1
    draft = f"new-{n}"
    entry = {"id": draft}
    if on_target:
        entry["on_target"] = True
    if model:
        entry["model"] = copy.deepcopy(model)
    if action:
        entry["action"] = action
    layout["drafts"].append(entry)
    if col is not None:
        layout["positions"][draft] = {"col": max(0, int(col)), "row": float(row or 0)}
    write(workflow_path, layout)
    return draft


def delete_draft(workflow_path: str, draft: str) -> dict:
    layout = read(workflow_path)
    if not _is_draft(layout, draft):
        raise StudyWorkflowError(f"there is no new step {draft!r}")
    layout["drafts"] = [d for d in layout["drafts"] if d.get("id") != draft]
    layout["positions"].pop(draft, None)
    layout["links"] = [k for k in layout["links"] if draft not in (k["source"], k["target"])]
    write(workflow_path, layout)
    return layout


def draft_became(workflow_path: str, draft: str, step_id: str) -> None:
    """The draft ``draft`` is now the step ``step_id`` (a run made it): the step takes its
    position, and every arrow of the draft whose other end is a step joins the workflow file.

    Raises:
        StudyWorkflowError: CA refuses an arrow (a key this kind of step does not take, or a
            source of the wrong kind); the step stays, and so do the arrows not yet written,
            so the user can change them.
    """
    layout = read(workflow_path)
    if not _is_draft(layout, draft):
        return
    layout["drafts"] = [d for d in layout["drafts"] if d.get("id") != draft]
    if draft in layout["positions"]:
        layout["positions"][step_id] = layout["positions"].pop(draft)
    for link in layout["links"]:
        for end in ("source", "target"):
            if link[end] == draft:
                link[end] = step_id
    write(workflow_path, layout)
    apply_pending(workflow_path)


def apply_pending(workflow_path: str) -> None:
    """Write every pending arrow whose ends are both steps into the workflow file."""
    layout = read(workflow_path)
    ids = set(_step_ids(workflow_path))
    ready = [k for k in layout["links"] if k["source"] in ids and k["target"] in ids]
    if not ready:
        return
    raw = study_workflow.read_raw(workflow_path)
    for link in ready:
        raw = _with_link(raw, link["source"], link["target"], link["key"], link.get("options"))
    _write_checked(workflow_path, raw)
    layout["links"] = [k for k in layout["links"] if k not in ready]
    write(workflow_path, layout)


def rename(workflow_path: str, old: str, new: str) -> None:
    """A step renamed: its position and its pending arrows follow it."""
    layout = read(workflow_path)
    for key in ("positions", "models"):
        if old in layout[key]:
            layout[key][new] = layout[key].pop(old)
    for link in layout["links"]:
        for end in ("source", "target"):
            if link[end] == old:
                link[end] = new
    write(workflow_path, layout)


def place_below(workflow_path: str, original: str, copy_id: str) -> None:
    """Put ``copy_id`` right below ``original``: its column, the next row. A box's row is
    its stored ``row``, else its index in the file (the chart's rule), so the copy's row is
    half way from the original's to the next row after it."""
    layout = read(workflow_path)
    ids = _step_ids(workflow_path)
    key = {i: (layout["positions"].get(i) or {}).get("row", n) for n, i in enumerate(ids)}
    mine = float(key[original])
    later = [float(k) for i, k in key.items() if i not in (original, copy_id) and k > mine]
    col = (layout["positions"].get(original) or {}).get("col", 0)
    layout["positions"][copy_id] = {"col": int(col),
                                    "row": (mine + min(later)) / 2 if later else mine + 1}
    write(workflow_path, layout)


def forget(workflow_path: str, step_ids) -> None:
    """Steps deleted: their positions and pending arrows go too."""
    layout = read(workflow_path)
    gone = set(step_ids)
    for step_id in gone:
        layout["positions"].pop(step_id, None)
        layout["models"].pop(step_id, None)
    layout["links"] = [k for k in layout["links"] if not ({k["source"], k["target"]} & gone)]
    write(workflow_path, layout)


SWEEP_DESIGNS = ("grid", "one_at_a_time")


def obs_data_variables(obs_data_path: str) -> list:
    """The variables an obs_data's data and prediction items name (their ``operands``), once
    each in order: what a simulation on it records over time."""
    try:
        with open(obs_data_path, encoding="utf-8-sig") as handle:
            doc = json.load(handle)
    except (OSError, ValueError):
        return []
    out: list = []
    for group in ("data_items", "prediction_items"):
        for item in (doc.get(group) or []) if isinstance(doc, dict) else []:
            for name in (item.get("operands") or []) if isinstance(item, dict) else []:
                if isinstance(name, str) and name and name not in out:
                    out.append(name)
    return out


#: The kinds an output step's form edits: a figure's, and a simulation's (a simulate step may
#: become a sweep and back).
FIGURE_KINDS = ("figure",)
SIMULATION_KINDS = ("simulate", "sweep")
#: The keys of a step each form writes; an edited step keeps every other key (its arrows,
#: description, ...) as it was.
_SWEEP_KEYS = ("kind", "simulate", "sweep", "obs_data", "settings", "model", "on_target")
_FIGURE_KEYS = ("kind", "function", "inputs", "description")


def _one_of(draft: str | None, step_id: str | None) -> None:
    if bool(draft) == bool(step_id):
        raise StudyWorkflowError("give either the new step (draft) or the step to edit (step_id)")


def _existing(raw: dict, step_id: str, kinds: tuple, form: str) -> dict:
    """The step ``step_id`` of ``raw``, refused unless it is one of ``kinds``."""
    step = next((s for s in raw.get("steps") or [] if s.get("id") == step_id), None)
    if step is None:
        raise StudyWorkflowError(f"the workflow has no step {step_id!r}")
    kind = step.get("kind") or "calibration"
    if kind not in kinds:
        raise StudyWorkflowError(f"{step_id!r} is a {kind} step: the {form} form edits a "
                                 f"{' or '.join(kinds)} step")
    return step


def _put(raw: dict, step: dict, old: dict | None, owned: tuple) -> None:
    """Add ``step`` to ``raw``, or put it in place of ``old`` (same place in the list),
    keeping every key of ``old`` the form does not write."""
    steps = raw.setdefault("steps", [])
    if old is None:
        steps.append(step)
        return
    kept = {k: v for k, v in old.items() if k != "id" and k not in owned}
    steps[steps.index(old)] = {**step, **kept}


def _drop_draft(workflow_path: str, layout: dict, draft: str | None) -> None:
    if draft:
        layout["drafts"] = [d for d in layout["drafts"] if d.get("id") != draft]
        write(workflow_path, layout)


def make_sweep(workflow_path: str, draft: str | None = None, *, obs_data: str | None,
               outputs: list, parameters: dict | None = None, design: str | None = None,
               zip_groups: list | None = None, settings: dict | None = None,
               step_id: str | None = None) -> str:
    """Make the draft ``draft`` (after the target, or a model box) a run of its model through
    the protocol of ``obs_data`` (a path, written relative to the workflow file), recording
    the variables ``outputs`` over time: with ``parameters`` swept
    (``{"<vessel>/<param>": range}``, CA's sweep_range) a sweep step, else CA's simulate step
    (one run; a sweep of no parameters where CA has no simulate kind). A Sweep action box
    needs a parameter. Checked by CA. Returns the step id (the draft's).

    With ``step_id`` instead of ``draft``, the simulate or sweep step ``step_id`` is rewritten
    in place (a simulate may become a sweep and back): same id and place, its model, arrows
    and other keys kept, its obs_data kept when none is given."""
    study_workflow._writable_mode(workflow_path)  # before copying data beside it
    _one_of(draft, step_id)
    layout = read(workflow_path)
    raw = copy.deepcopy(study_workflow.read_raw(workflow_path))
    base = os.path.dirname(os.path.abspath(workflow_path))
    old = None
    if draft:
        entry = next((d for d in layout["drafts"] if d.get("id") == draft), None)
        if entry is None:
            raise StudyWorkflowError(f"there is no new step {draft!r}")
        if entry.get("action") == "sweep" and not parameters:
            raise StudyWorkflowError("a sweep varies at least one parameter: choose one, with "
                                     "its range")
    else:
        old = _existing(raw, step_id, SIMULATION_KINDS, "simulation")
        entry = {"model": old.get("model")}
        if not obs_data and isinstance(old.get("obs_data"), str):
            obs_data = os.path.join(base, old["obs_data"])
        settings = {**(old.get("settings") or {}), **(settings or {})}
    new_id = draft or step_id
    if not outputs and obs_data:
        outputs = obs_data_variables(obs_data)
    outputs = [str(o) for o in outputs or []]
    if not parameters and "simulate" in step_kinds():
        step = {"id": new_id, "kind": "simulate"}
        if outputs:
            step["simulate"] = {"outputs": outputs}
    else:
        sweep: dict = {"parameters": dict(parameters or {})}
        if outputs:
            sweep["outputs"] = outputs
        if design:
            if design not in SWEEP_DESIGNS:
                raise StudyWorkflowError(f"a sweep's design is one of {SWEEP_DESIGNS}")
            sweep["design"] = design
        if zip_groups:
            sweep["zip"] = zip_groups
        step = {"id": new_id, "kind": "sweep", "sweep": sweep}
    # after the target it runs on the merged target; a model box runs on its own model
    if entry.get("model"):
        step["model"] = copy.deepcopy(entry["model"])
    else:
        step["on_target"] = True
    if settings:
        step["settings"] = dict(settings)
    if obs_data:
        source = os.path.abspath(obs_data)
        if os.path.commonpath([source, base]) != base:
            # the step depends on it, so it lives beside the workflow (``data/<step>_obs_data
            # .json``, as CA's builder writes one), not in a session's uploads, which are pruned
            kept = os.path.join(base, "data", f"{new_id}_obs_data.json")
            os.makedirs(os.path.dirname(kept), exist_ok=True)
            shutil.copyfile(source, kept)
            source = kept
        step["obs_data"] = _relative(source, base)
    _put(raw, step, old, _SWEEP_KEYS)
    _write_checked(workflow_path, raw)
    _drop_draft(workflow_path, layout, draft)
    return new_id


def make_set(workflow_path: str, draft: str | None, entries: list, point: bool = False,
             step_id: str | None = None) -> str:
    """Make the action box ``draft`` a set step, or rewrite the set step ``step_id`` (its Edit
    settings, #517): each entry a value set by hand, with its reason (``{parameter, value,
    reason}``, CA's set entry). ``point``: only a point for a step to start from or be
    analysed at, not merged into the target. Checked by CA."""
    _one_of(draft, step_id)
    layout = read(workflow_path)
    if draft and not any(d.get("id") == draft for d in layout["drafts"]):
        raise StudyWorkflowError(f"there is no new step {draft!r}")
    rows = []
    for e in entries:
        if not str(e.get("parameter") or "").strip():
            continue
        if not str(e.get("reason") or "").strip():
            raise StudyWorkflowError(
                f"{e['parameter']}: say why it has this value (a value set by hand needs a reason)")
        rows.append({"parameter": str(e["parameter"]).strip(), "value": float(e["value"]),
                     "reason": str(e["reason"]).strip()})
    if not rows:
        raise StudyWorkflowError("give at least one parameter and its value")
    raw = copy.deepcopy(study_workflow.read_raw(workflow_path))
    old = _existing(raw, step_id, ("set",), "Set values by hand") if step_id else None
    step = {"id": step_id or draft, "kind": "set", "set": rows}
    if point:
        step["point"] = True
    _put(raw, step, old, ("kind", "set", "point"))
    _write_checked(workflow_path, raw)
    _drop_draft(workflow_path, layout, draft)
    return step["id"]


def make_combine(workflow_path: str, draft: str, method: str = "best_fit") -> str:
    """Make the action box ``draft`` a combine step (CA's ``kind: combine``): one value per
    parameter from the calibration, set or combine steps drawn into it (its ``combine_from``
    arrows), by ``method`` -- ``best_fit``, every value of the input with the lowest cost, or
    ``mean``, each parameter's mean over the inputs that give it. Its arrows out wait until
    now and join the workflow with it. Checked by CA."""
    if method not in COMBINE_METHODS:
        raise StudyWorkflowError(f"a combine step's method is one of {COMBINE_METHODS}")
    layout = read(workflow_path)
    entry = next((d for d in layout["drafts"] if d.get("id") == draft), None)
    if entry is None:
        raise StudyWorkflowError(f"there is no new step {draft!r}")
    ids = set(_step_ids(workflow_path))
    inputs = [k["source"] for k in layout["links"]
              if k["target"] == draft and k["key"] == "combine_from" and k["source"] in ids]
    if len(inputs) < 2:
        raise StudyWorkflowError(
            "draw arrows from two or more calibrations (or set or combine steps) into it first")
    raw = copy.deepcopy(study_workflow.read_raw(workflow_path))
    raw.setdefault("steps", []).append(
        {"id": draft, "kind": "combine", "combine_from": inputs, "combine": {"method": method}})
    _write_checked(workflow_path, raw)
    layout["drafts"] = [d for d in layout["drafts"] if d.get("id") != draft]
    layout["links"] = [k for k in layout["links"]
                       if not (k["target"] == draft and k["key"] == "combine_from")]
    write(workflow_path, layout)
    apply_pending(workflow_path)
    return draft


#: The settings that say how a calibration is fitted, which a shared fit has once, for all of
#: its parts.
_FIT_SETTINGS = ("param_id_method", "optimiser_options", "debug_optimiser_options", "DEBUG")


def _why_not_part(step: dict, steps: list[dict], links: list[dict], parsed, keys) -> str | None:
    """Why calibration ``step`` cannot be a part of a shared fit (whose parts have ``keys``), or
    None. ``parsed``: CA's workflow of the file; ``links``: the arrows not in the file yet."""
    name = step["id"]
    if step.get("kind", "calibration") != "calibration":
        return f"{name} is a {step['kind']} step; only calibrations are fitted together"
    takes = study_workflow.references(step, steps=steps)
    takes += [(k["key"], k["source"]) for k in links if k["target"] == name]
    if takes:
        taken = ", ".join(f"{source} ({key})" for key, source in takes)
        return f"{name} takes from {taken}, and a part of a shared fit takes from no step"
    extra = [k for k, v in step.items() if k != "kind" and k not in keys and v]
    if extra:
        return f"{name} has {', '.join(extra)}, which a part of a shared fit cannot have"
    from ca_imports import ca_from  # noqa: PLC0415

    parser = ca_from("parsers.PrimitiveParsers", "ObsAndParamDataParser")
    of = parsed.step(name)
    funcs = parsed.step_settings(of).get("modifier_funcs_external_path")
    try:
        info = parser(modifier_funcs_external_path=funcs).get_param_id_info(of.params_for_id)
    except Exception as exc:  # noqa: BLE001  (CA's parser raises a variety of errors)
        return f"the params_for_id of {name} cannot be read: {exc}"
    if info.get("modifiers"):
        return f"{name} calibrates modifier entries, which a shared fit does not fit yet"
    return None


def _why_not_reader(step: dict, steps: list[dict], parts: list[str]) -> list[str]:
    """Why ``step``, which takes from some of the calibrations ``parts``, cannot take from the
    shared fit they become: a reason per thing it takes that a shared fit does not give."""
    from ca_imports import ca_from  # noqa: PLC0415

    name, why = step["id"], []
    sources = study_workflow.source_kinds()
    for key, source in study_workflow.references(step, parts, steps):
        if key != "inputs" and "shared_fit" not in sources.get(key, ()):  # inputs: below
            why.append(f"{name} takes {key} from {source}, which a shared fit does not give")
    for entry in study_workflow.fixed_from_entries(step, steps):
        if isinstance(entry, dict) and entry.get("parameters") \
                and study_workflow._list_ref(entry) in parts:
            # CA names them as the calibration's own model does, a shared fit's as the target's
            why.append(f"{name} fixes only some of the values of "
                       f"{study_workflow._list_ref(entry)}: fix all of them first")
    combined = set(step.get("combine_from") or [])
    if combined & set(parts):
        if (step.get("combine") or {}).get("method", COMBINE_METHODS[0]) == "best_fit":
            why.append(f"{name} chooses between calibrations by their cost, so it cannot read a "
                       f"shared fit: delete it first")
        elif not combined - set(parts):
            why.append(f"{name} combines only these calibrations, so it would have nothing to "
                       f"combine: delete it first")
    for source in (step.get("inputs") or {}).values():
        for kind, of in source.items():
            if of in parts and "shared_fit" not in ca_from(
                    "calibration_workflow.figures", "INPUT_KINDS")[kind].step_kinds:
                why.append(f"{name} draws the {kind} of {of}, which a shared fit does not give")
    return why


def make_shared_fit(workflow_path: str, draft: str) -> str:
    """Make the action box ``draft`` a shared fit step (CA's ``kind: shared_fit``) whose parts
    are the calibrations drawn into it (its ``parts`` arrows): each leaves the workflow and
    becomes a part under its own id, with its model, files and settings, so it is fitted once,
    with the others. The steps that read a calibration read the shared fit. It is fitted as the
    first calibration drawn was (its method and optimiser options) and has no ties yet: its
    detail sets both. Checked by CA.

    Raises:
        StudyWorkflowError: fewer than two calibrations, one that cannot be a part, or a step
            that reads one and cannot read a shared fit; with every reason, and nothing changed.
    """
    layout = read(workflow_path)
    if not any(d.get("id") == draft for d in layout["drafts"]):
        raise StudyWorkflowError(f"there is no new step {draft!r}")
    raw = copy.deepcopy(study_workflow.read_raw(workflow_path))
    steps = raw.get("steps") or []
    by_id = {s["id"]: s for s in steps}
    into = [k for k in layout["links"] if k["target"] == draft and k["source"] in by_id]
    parts = [k["source"] for k in into if k["key"] == PART_KEY]
    if len(parts) < 2:
        raise StudyWorkflowError("draw arrows from two or more calibrations into it first")

    parsed = study_workflow._checked(raw, workflow_path)
    keys = _workflow_schema()["$defs"]["shared_fit_part"]["properties"]
    why = [_why_not_part(by_id[i], steps, layout["links"], parsed, keys) for i in parts]
    why += [f"{k['source']} cannot be both a part of {draft} and give it {k['key']}"
            for k in into if k["key"] != PART_KEY and k["source"] in parts]
    costs = {i: _cost_type(parsed, i) for i in parts}
    if len(set(costs.values())) > 1:
        why.append("they use different cost functions ("
                   + ", ".join(f"{i}: {c or 'the default'}" for i, c in costs.items())
                   + "), and a shared fit has one")
    rest = [s for s in steps if s["id"] not in parts]
    # an arrow waiting for a new step is what that step will take
    outgoing = [k for k in layout["links"] if k["source"] in parts and k["target"] != draft]
    for step in rest + [{"id": k["target"], k["key"]: _entries(k)} for k in outgoing
                        if k["key"] != "combine_from"]:
        why += _why_not_reader(step, steps, parts)
    why = [w for w in why if w]
    if why:
        raise StudyWorkflowError("These calibrations cannot become one shared fit: "
                                 + "; ".join(why) + ".")

    made = {"id": draft, "kind": "shared_fit", "parts": []}
    first = by_id[parts[0]].get("settings") or {}
    fit = {k: first[k] for k in _FIT_SETTINGS if k in first}
    for i in parts:
        part = {k: v for k, v in by_id[i].items() if k in keys}
        own = {k: v for k, v in (part.pop("settings", None) or {}).items()
               if k not in _FIT_SETTINGS}
        made["parts"].append({**part, **({"settings": own} if own else {})})
    if fit:
        made["settings"] = fit
    for step in rest:
        for key, source in study_workflow.references(step, parts):
            study_workflow._replace_ref(step, key, source, draft)
    # where the first of them was, so before every step that reads one
    at = min(steps.index(by_id[i]) for i in parts)
    raw["steps"] = steps[:at] + [made] + [s for s in steps[at:] if s["id"] not in parts]
    _write_checked(workflow_path, raw)

    _drop_draft(workflow_path, layout, draft)
    links = []
    for link in layout["links"]:
        if link["source"] in parts:
            if link["target"] == draft:
                continue
            link = {**link, "source": draft}
        if link not in links:
            links.append(link)
    layout["links"] = links
    write(workflow_path, layout)
    forget(workflow_path, parts)
    apply_pending(workflow_path)
    return draft


def _entries(link: dict):
    """What arrow ``link`` writes under its key: a list key's entry in a list, else the source."""
    if link["key"] in LIST_KEYS:
        return [_entry(link["source"], link["key"], link.get("options"))]
    return link["source"]


def _cost_type(parsed, step_id: str) -> str | None:
    """The cost function step ``step_id`` is fitted by (None: CA's default)."""
    from ca_imports import ca_from  # noqa: PLC0415

    return ca_from("calibration_workflow.spec", "cost_type")(
        parsed.step_settings(parsed.step(step_id)))


#: Where a figure script beside the workflow lives, and where the standard figures are copied.
FIGURE_SCRIPTS_DIR = "figures"


def _figure_functions_of(path: str) -> list:
    """The figure functions a script defines, read without importing it (as CA's
    ``check_script`` reads it): every public top-level function taking ``out_dir`` and no
    ``*args``/``**kwargs``, as ``{name, parameters, doc}`` (parameters without ``out_dir``,
    doc the first paragraph of its docstring). None when the script has no ``main``, which CA
    requires of a figure script."""
    import ast  # noqa: PLC0415

    try:
        with open(path, encoding="utf-8") as handle:
            tree = ast.parse(handle.read(), filename=path)
    except (OSError, SyntaxError, ValueError):
        return []
    functions = [n for n in tree.body if isinstance(n, ast.FunctionDef)]
    if not any(f.name == "main" for f in functions):
        return []
    out = []
    for f in functions:
        args = f.args
        names = [a.arg for a in args.posonlyargs + args.args + args.kwonlyargs]
        if f.name.startswith("_") or args.vararg or args.kwarg or "out_dir" not in names:
            continue
        doc = (ast.get_docstring(f) or "").split("\n\n")[0].replace("``", "")
        out.append({"name": f.name, "parameters": [n for n in names if n != "out_dir"],
                    "doc": " ".join(doc.split())})
    return out


def figure_functions(workflow_path: str) -> dict:
    """What a figure action box can draw, for its form.

    ``functions``: ``[{function, script, standard, name, parameters, doc}]``, ``function``
    as the step writes it (``<script>:<name>``, the script relative to the workflow file):
    libcuflynx's standard figures (the copy beside the workflow when there is one, which is
    what a step runs, else libcuflynx's own, copied when a step first names it), then every
    other script under ``figures/`` or named by a figure step. ``kinds``: CA's input kinds,
    ``{name: {step_kinds, description}}``."""
    figures = ca_import("calibration_workflow.figures")
    base = os.path.dirname(os.path.abspath(workflow_path))
    standard = f"{FIGURE_SCRIPTS_DIR}/{figures.STANDARD_FIGURES}"
    scripts = [standard]
    named = [str(s.get("function") or "").rpartition(":")[0]
             for s in study_workflow.read_raw(workflow_path).get("steps") or []
             if s.get("kind") == "figure"]
    here = os.path.join(base, FIGURE_SCRIPTS_DIR)
    local = sorted(f"{FIGURE_SCRIPTS_DIR}/{n}" for n in (os.listdir(here) if os.path.isdir(here)
                                                          else []) if n.endswith(".py"))
    for rel in named + local:
        rel = os.path.relpath(os.path.normpath(os.path.join(base, rel)), base).replace(os.sep, "/")
        if rel and rel not in scripts:
            scripts.append(rel)
    out = []
    for rel in scripts:
        path = os.path.join(base, rel)
        if rel == standard and not os.path.isfile(path):
            path = os.path.join(os.path.dirname(os.path.abspath(figures.__file__)),
                                figures.STANDARD_FIGURES)
        for f in _figure_functions_of(path):
            out.append({"function": f"{rel}:{f['name']}", "script": rel,
                        "standard": rel == standard, **f})
    kinds = {name: {"step_kinds": list(k.step_kinds), "description": k.description}
             for name, k in figures.INPUT_KINDS.items()}
    return {"functions": out, "kinds": kinds}


#: The function a new figure script defines (``figure_template``).
TEMPLATE_FUNCTION = "draw"
_SCRIPT_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def figure_script(workflow_path: str, name: str) -> tuple[str, str]:
    """``(script, path)`` of the figure script ``name`` beside the workflow: ``script`` as a
    step names it (``figures/<name>.py``), ``path`` absolute. ``name`` is a Python module
    name, with or without ``.py``; never libcuflynx's standard figures, which a step uses as
    libcuflynx ships them."""
    stem = str(name or "").strip().removesuffix(".py")
    if not _SCRIPT_NAME.fullmatch(stem):
        raise StudyWorkflowError(
            f"name the script with letters, digits and underscores (not {name!r})")
    script = f"{FIGURE_SCRIPTS_DIR}/{stem}.py"
    if f"{stem}.py" == ca_import("calibration_workflow.figures").STANDARD_FIGURES:
        raise StudyWorkflowError(f"{script} is libcuflynx's standard figures; name yours otherwise")
    base = os.path.dirname(os.path.abspath(workflow_path))
    return script, os.path.join(base, FIGURE_SCRIPTS_DIR, f"{stem}.py")


def figure_template(inputs: dict, description: str = "") -> str:
    """A figure script to start from: ``draw`` taking ``inputs`` (``{parameter: {kind}}``)
    and ``out_dir``, and the ``main`` CA requires. As written it draws what each input holds
    (its keys, array shapes and values), so its first Plot works whatever the inputs are."""
    figures = ca_import("calibration_workflow.figures")
    names = list(inputs or {})
    held = []
    for name in names:
        kind = str((inputs[name] or {}).get("kind") or "")
        about = figures.INPUT_KINDS[kind].description if kind in figures.INPUT_KINDS else ""
        held.append(f"        {name}: {kind}{': ' + ' '.join(about.split()) if about else ''}")
    title = " ".join(str(description or "").split()) or "My figure"
    params = ", ".join(names + ["out_dir"])
    return f'''"""{title}: a figure step's script (libcuflynx calibration workflow).

The workflow calls {TEMPLATE_FUNCTION}() with each input loaded from the step it names; it
writes its files into out_dir and returns their paths. Run it on its own on a finished run:

    python {{this file}} <run directory> --step <figure step>
"""

import os


def _held(value, depth=0):
    """Lines saying what ``value`` holds: dict keys, array shapes, short values."""
    pad = "  " * depth
    if isinstance(value, dict):
        lines = []
        for key, item in list(value.items())[:12]:
            lines.append(f"{{pad}}{{key}}:")
            lines.extend(_held(item, depth + 1))
        return lines
    shape = getattr(value, "shape", None)
    if shape is not None:
        return [f"{{pad}}array {{tuple(shape)}}"]
    text = repr(value)
    return [pad + (text if len(text) < 70 else text[:67] + "...")]


def {TEMPLATE_FUNCTION}({params}):
    """{title}.

    Inputs:
{chr(10).join(held) if held else "        (none)"}
    """
    import matplotlib.pyplot as plt

    inputs = {{{", ".join(f"{n!r}: {n}" for n in names)}}}
    # Replace this with your plot: it lists what each input holds.
    fig, axes = plt.subplots(1, max(len(inputs), 1), figsize=(5 * max(len(inputs), 1), 6),
                             squeeze=False)
    for ax, (name, value) in zip(axes[0], inputs.items()):
        ax.axis("off")
        ax.set_title(name)
        ax.text(0, 1, "\\n".join(_held(value)[:40]), va="top", family="monospace", fontsize=8)
    path = os.path.join(out_dir, "{TEMPLATE_FUNCTION}.png")
    fig.savefig(path, dpi=120, bbox_inches="tight")
    plt.close(fig)
    return [path]


def main(argv=None):
    from libcuflynx.calibration_workflow.figures import figure_main
    return figure_main({TEMPLATE_FUNCTION}, argv)


if __name__ == "__main__":
    main()
'''


def open_figure_script(workflow_path: str, name: str, inputs: dict | None = None,
                       description: str = "") -> dict:
    """The figure script ``name`` to edit: ``{script, path, text, exists}``, its text the file's
    when it exists, else ``figure_template(inputs, description)``. Nothing is written."""
    script, path = figure_script(workflow_path, name)
    exists = os.path.isfile(path)
    if exists:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    else:
        text = figure_template(inputs or {}, description)
    return {"script": script, "path": path, "text": text, "exists": exists}


def write_figure_script(workflow_path: str, name: str, text: str) -> dict:
    """Write the figure script ``name`` beside the workflow (``figures/<name>.py``):
    ``{script, path, functions}``, ``functions`` as ``figure_functions`` lists them (empty
    when the script has no ``main`` or does not parse, which a step then refuses)."""
    script, path = figure_script(workflow_path, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    functions = [{"function": f"{script}:{f['name']}", "script": script, "standard": False, **f}
                 for f in _figure_functions_of(path)]
    return {"script": script, "path": path, "functions": functions}


def make_figure(workflow_path: str, draft: str | None, function: str, inputs: dict,
                description: str | None = None, step_id: str | None = None) -> str:
    """Make the action box ``draft`` a figure step (CA's ``kind: figure``): ``function``
    (``<script>:<name>``, the script relative to the workflow file) called with one input per
    parameter, ``inputs`` ``{parameter: {"kind": <input kind>, "step": <step id>}}``. A
    standard figure's script is copied beside the workflow first (libcuflynx's
    ``write_standard_figures``; an existing copy is kept), so it is hashed and packed with the
    workflow. Checked by CA, script included. Returns the step id (the draft's).

    With ``step_id`` instead of ``draft``, the figure step ``step_id`` is rewritten in place:
    same id and place, its other keys kept."""
    _one_of(draft, step_id)
    layout = read(workflow_path)
    raw = copy.deepcopy(study_workflow.read_raw(workflow_path))
    old = None
    if draft:
        if not any(d.get("id") == draft for d in layout["drafts"]):
            raise StudyWorkflowError(f"there is no new step {draft!r}")
    else:
        old = _existing(raw, step_id, FIGURE_KINDS, "figure")
    new_id = draft or step_id
    script, _, name = str(function or "").rpartition(":")
    if not script or not name:
        raise StudyWorkflowError("choose the figure to draw")
    given = {}
    for param, source in (inputs or {}).items():
        kind, step = (source or {}).get("kind"), (source or {}).get("step")
        if not kind or not step:
            raise StudyWorkflowError(f"{param}: choose the step it reads and what it reads")
        given[param] = {str(kind): str(step)}
    figures = ca_import("calibration_workflow.figures")
    base = os.path.dirname(os.path.abspath(workflow_path))
    if script == f"{FIGURE_SCRIPTS_DIR}/{figures.STANDARD_FIGURES}":
        figures.write_standard_figures(os.path.join(base, FIGURE_SCRIPTS_DIR))
    step = {"id": new_id, "kind": "figure", "function": f"{script}:{name}", "inputs": given}
    if str(description or "").strip():
        step["description"] = str(description).strip()
    _put(raw, step, old, _FIGURE_KEYS)
    parsed = study_workflow._checked(raw, workflow_path)
    try:
        figures.check_script(parsed.step(new_id))
    except (ValueError, KeyError, TypeError) as exc:
        raise StudyWorkflowError(str(exc)) from exc
    _write_checked(workflow_path, raw)
    _drop_draft(workflow_path, layout, draft)
    apply_pending(workflow_path)
    return new_id


def _workflow_schema() -> dict:
    spec = ca_import("calibration_workflow.spec")
    root = os.path.dirname(os.path.dirname(os.path.abspath(spec.__file__)))
    with open(os.path.join(root, "schemas", "calibration_workflow.schema.json")) as fh:
        return json.load(fh)


def manual_reduction_supported() -> bool:
    """Whether this CA has a reduction chosen by hand (``param_reduction_options.method``
    ``manual``, CA #686), read from its workflow schema."""
    try:
        method = _workflow_schema()["$defs"]["param_reduction_options"]["properties"]["method"]
        return "manual" in method.get("enum", [])
    except (ImportError, OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


def reduction_candidates(params_for_id_path: str) -> list:
    """The entries of a params_for_id a manual reduction can keep: ``[{name, min, max}]``,
    each named as CA labels it (``param_entry_labels``: ``vessel/variable``, a grouped entry's
    names joined by ``+``, a modifier's name), the names CA checks the choice against."""
    from ca_imports import ca_from  # noqa: PLC0415

    parser = ca_from("parsers.PrimitiveParsers", "ObsAndParamDataParser")
    labels = ca_from("parsers.PrimitiveParsers", "param_entry_labels")
    try:
        info = parser().get_param_id_info(params_for_id_path)
    except Exception as exc:  # noqa: BLE001  (CA's parser raises a variety of errors)
        raise StudyWorkflowError(f"cannot read {params_for_id_path}: {exc}") from exc
    # CA gives the bounds as numpy arrays
    mins = [] if info.get("param_mins") is None else list(info["param_mins"])
    maxs = [] if info.get("param_maxs") is None else list(info["param_maxs"])
    out = []
    for i, name in enumerate(labels(info)):
        out.append({"name": str(name),
                    "min": float(mins[i]) if i < len(mins) else None,
                    "max": float(maxs[i]) if i < len(maxs) else None})
    return out


def step_params_for_id(workflow_path: str, step_id: str) -> str:
    """The params_for_id file a step names, as an absolute path."""
    raw = study_workflow.read_raw(workflow_path)
    step = next((x for x in raw.get("steps") or [] if x.get("id") == step_id), None)
    if step is None or not step.get("params_for_id"):
        raise StudyWorkflowError(f"the workflow has no step {step_id!r} with a params_for_id")
    base = os.path.dirname(os.path.abspath(workflow_path))
    return os.path.normpath(os.path.join(base, step["params_for_id"]))


def make_manual_reduction(workflow_path: str, draft: str | None, params_for_id: str,
                          parameters: list, reason: str, step_id: str | None = None) -> str:
    """Make the model box ``draft`` a reduction chosen by hand (CA's ``kind: reduction``,
    ``method: manual``): the ``parameters`` of ``params_for_id`` it keeps, and why. The
    params_for_id is kept beside the workflow (``data/<draft>_params_for_id.json``), as the
    step depends on it and a session's uploads are pruned. Its arrows out wait until now (a
    calibration taking it with params_for_id_from). With ``step_id`` instead, that reduction
    keeps other parameters of its own params_for_id, or another reason (its Edit settings,
    #517). Checked by CA."""
    study_workflow._writable_mode(workflow_path)  # before copying data beside it
    _one_of(draft, step_id)
    layout = read(workflow_path)
    if draft and not any(d.get("id") == draft for d in layout["drafts"]):
        raise StudyWorkflowError(f"there is no new step {draft!r}")
    names = [str(n).strip() for n in parameters or [] if str(n).strip()]
    if not names:
        raise StudyWorkflowError("tick the parameters to keep")
    if not str(reason or "").strip():
        raise StudyWorkflowError("say why these parameters were chosen")
    if step_id:
        params_for_id = step_params_for_id(workflow_path, step_id)
    if not params_for_id or not os.path.isfile(params_for_id):
        raise StudyWorkflowError("the study has no params_for_id to choose from: load one first")
    # CA checks the names only when it plans the workflow; refused here, before the step
    # exists, against CA's own labels of the file
    labels = [c["name"] for c in reduction_candidates(params_for_id)]
    unknown = [n for n in names if n not in labels]
    if unknown:
        raise StudyWorkflowError(f"the params_for_id has no entry {unknown} (its parameters: "
                                 f"{labels})")
    raw = copy.deepcopy(study_workflow.read_raw(workflow_path))
    options = {"method": "manual", "parameters": names, "reason": str(reason).strip()}
    if step_id:
        step = _existing(raw, step_id, ("reduction",), "Choose parameters")
        settings = step.setdefault("settings", {})
        settings["param_reduction_options"] = {
            **(settings.get("param_reduction_options") or {}), **options}
        _write_checked(workflow_path, raw)
        return step_id
    base = os.path.dirname(os.path.abspath(workflow_path))
    kept = os.path.join(base, "data", f"{draft}_params_for_id.json")
    os.makedirs(os.path.dirname(kept), exist_ok=True)
    shutil.copyfile(params_for_id, kept)
    raw.setdefault("steps", []).append({
        "id": draft, "kind": "reduction", "params_for_id": _relative(kept, base),
        "settings": {"param_reduction_options": options}})
    _write_checked(workflow_path, raw)
    model = next((d.get("model") for d in layout["drafts"] if d.get("id") == draft), None)
    if model:
        layout["models"][draft] = model
    layout["drafts"] = [d for d in layout["drafts"] if d.get("id") != draft]
    write(workflow_path, layout)
    apply_pending(workflow_path)
    return draft


def calibrate_reduction(workflow_path: str, step_id: str) -> str:
    """Calibrate the parameters the reduction ``step_id`` keeps: a model box right of it, on
    the model it was chosen on (the target's when none is recorded), taking it with
    ``params_for_id_from`` -- the arrow waits until a calibration run makes the box a step.
    Returns the box's id."""
    raw = study_workflow.read_raw(workflow_path)
    step = next((x for x in raw.get("steps") or [] if x.get("id") == step_id), None)
    if step is None or step.get("kind") != "reduction":
        raise StudyWorkflowError(f"{step_id!r} is not a step that chooses parameters")
    layout = read(workflow_path)
    model = layout["models"].get(step_id) or raw.get("target")
    if not model:
        raise StudyWorkflowError("the workflow has no model to calibrate")
    at = layout["positions"].get(step_id) or {}
    draft = add_draft(workflow_path, int(at.get("col", 0)) + 1, float(at.get("row", 0)),
                      model=model)
    set_link(workflow_path, step_id, draft, "params_for_id_from")
    return draft


# -- calibrating a value from its origin box ----------------------------------------------

def _params_doc(path: str) -> dict:
    with open(path, encoding="utf-8-sig") as handle:
        doc = json.load(handle)
    if not isinstance(doc, dict) or not isinstance(doc.get("params"), list):
        raise StudyWorkflowError(f"{path} is not a params_for_id (version 1, with params)")
    return doc


def reduction_kept(workflow_path: str, step_id: str) -> dict:
    """The params_for_id of the parameters the reduction ``step_id`` keeps: its own file's
    entries that it names (a reduction chosen by hand), else the whole file (a reduction that
    ranks them keeps what its run finds). What a calibration taking it fits, for the study to
    show and run with."""
    raw = study_workflow.read_raw(workflow_path)
    step = next((x for x in raw.get("steps") or [] if x.get("id") == step_id), None)
    if step is None or step.get("kind") != "reduction":
        raise StudyWorkflowError(f"{step_id!r} is not a step that chooses parameters")
    path = step_params_for_id(workflow_path, step_id)
    doc = copy.deepcopy(_params_doc(path))
    kept = ((step.get("settings") or {}).get("param_reduction_options") or {}).get("parameters")
    if kept:
        labels = [c["name"] for c in reduction_candidates(path)]
        if len(labels) != len(doc["params"]):
            raise StudyWorkflowError(f"cannot match {path}'s entries to their names")
        doc["params"] = [p for p, label in zip(doc["params"], labels) if label in kept]
    return doc


def calibrate_value(workflow_path: str, name: str, minimum: float, maximum: float,
                    step_id: str | None = None, obs_data: str | None = None) -> str:
    """Calibrate the target's value ``name`` between ``minimum`` and ``maximum`` (from its
    origin box, #517): :func:`calibrate_values` for one value. Returns the step's id."""
    return calibrate_values(workflow_path, [{"name": name, "min": minimum, "max": maximum}],
                            step_id, obs_data)


def calibrate_values(workflow_path: str, values: list, step_id: str | None = None,
                     obs_data: str | None = None) -> str:
    """Calibrate each of the target's ``values`` (``{name, min, max}``) between its bounds, as
    one edit with one CA check (#554): added to the params_for_id of the calibration step
    ``step_id``, or, with no step, a new calibration step on the target with ``obs_data`` and
    those parameters, on the target's model, its settings those of the workflow's last
    calibration. The step's params_for_id is written to ``data/<step>_params_for_id.json``, so
    a file other steps share is left as it is. Returns the step's id. Checked by CA: if CA
    refuses, the files written are removed, or put back as they were. An error names its
    value."""
    entries = []
    for value in values:
        name = str(value.get("name") or "").strip()
        if not name:
            raise StudyWorkflowError("name the value to calibrate")
        try:
            low, high = float(value.get("min")), float(value.get("max"))
        except (TypeError, ValueError) as exc:
            raise StudyWorkflowError(
                f"{name}: give the bounds to calibrate it between as numbers") from exc
        if not low < high:
            raise StudyWorkflowError(f"{name}: the lower bound must be below the upper one")
        entries.append({"targets": [name], "min": low, "max": high})
    if not entries:
        raise StudyWorkflowError("name the value to calibrate")
    base = os.path.dirname(os.path.abspath(workflow_path))
    raw = copy.deepcopy(study_workflow.read_raw(workflow_path))
    steps = raw.setdefault("steps", [])
    calibrations = [x for x in steps if (x.get("kind") or "calibration") == "calibration"]
    before = {}
    if step_id:
        step = _existing(raw, step_id, ("calibration",), "Calibrate it")
        source = os.path.normpath(os.path.join(base, step.get("params_for_id") or ""))
        doc = _params_doc(source) if step.get("params_for_id") else {"version": 1, "params": []}
        _one_entry_each(step_id, doc["params"], entries)
        doc["params"].extend(entries)
    else:
        if not obs_data or not os.path.isfile(obs_data):
            raise StudyWorkflowError(
                "a new calibration step needs data to fit: load an obs_data in the study first")
        _one_entry_each("the new step", [], entries)
        taken = {x.get("id") for x in steps} | {d.get("id") for d in read(workflow_path)["drafts"]}
        n = 1
        while f"calibration-{n}" in taken:
            n += 1
        # on the target as the file writes it (a CellML target's parameters file included:
        # CA needs one model throughout)
        step = {"id": f"calibration-{n}", "model": copy.deepcopy(raw.get("target"))}
        obs_copy = os.path.join(base, "data", f"{step['id']}_obs_data.json")
        os.makedirs(os.path.dirname(obs_copy), exist_ok=True)
        before[obs_copy] = _contents(obs_copy)
        shutil.copyfile(obs_data, obs_copy)
        step["obs_data"] = _relative(obs_copy, base)
        if calibrations and calibrations[-1].get("settings"):
            step["settings"] = copy.deepcopy(calibrations[-1]["settings"])
        steps.append(step)
        doc = {"version": 1, "params": entries}
    kept = os.path.join(base, "data", f"{step['id']}_params_for_id.json")
    os.makedirs(os.path.dirname(kept), exist_ok=True)
    before[kept] = _contents(kept)
    tmp = f"{kept}.tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(doc, indent=1) + "\n")
    os.replace(tmp, kept)
    step["params_for_id"] = _relative(kept, base)
    try:
        _write_checked(workflow_path, raw)
    except Exception:
        _put_back(before)
        raise
    return step["id"]


def _one_entry_each(step: str, params: list, entries: list) -> None:
    """Refuse a value ``entries`` names twice, or one ``params`` already calibrates."""
    seen = {n for p in params for n in p.get("targets") or [p.get("name")]}
    for entry in entries:
        name = entry["targets"][0]
        if name in seen:
            raise StudyWorkflowError(f"{step} already calibrates {name}")
        seen.add(name)


def _contents(path: str) -> bytes | None:
    """``path``'s bytes, or None when there is no such file."""
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except FileNotFoundError:
        return None


def _put_back(before: dict) -> None:
    """Return each file to ``before[path]``: its old bytes, or no file for None."""
    for path, data in before.items():
        if data is None:
            if os.path.exists(path):
                os.remove(path)
        else:
            with open(path, "wb") as handle:
                handle.write(data)


def step_kinds() -> list:
    """The step kinds this CA has (its schema's ``kind`` enum), so an action box is offered
    only where CA can make it (``combine``)."""
    try:
        spec = ca_import("calibration_workflow.spec")
        root = os.path.dirname(os.path.dirname(os.path.abspath(spec.__file__)))
        with open(os.path.join(root, "schemas", "calibration_workflow.schema.json")) as fh:
            schema = json.load(fh)
        return list(schema["$defs"]["step"]["properties"]["kind"]["enum"])
    except (ImportError, OSError, ValueError, KeyError, TypeError, AttributeError):
        return []


# -- arrows --------------------------------------------------------------------------------

def fixed_parameters_supported() -> bool:
    """Whether this CA takes ``{"step", "parameters"}`` in ``fixed_from`` (only those values
    fixed), read from its workflow schema; else a fixed arrow fixes all of the source's."""
    try:
        spec = ca_import("calibration_workflow.spec")
        root = os.path.dirname(os.path.dirname(os.path.abspath(spec.__file__)))
        with open(os.path.join(root, "schemas", "calibration_workflow.schema.json")) as fh:
            schema = json.load(fh)
        items = schema["$defs"]["step"]["properties"]["fixed_from"]["items"]
    except (ImportError, OSError, ValueError, KeyError, TypeError, AttributeError):
        return False
    shapes = items.get("oneOf") or items.get("anyOf") or [items]
    return any(s.get("type") == "object" or "$ref" in s for s in shapes)


def fixed_all_supported() -> bool:
    """Whether this CA takes ``"fixed_from": "all"`` (every earlier step whose values reach
    the target), read from its workflow schema."""
    try:
        spec = ca_import("calibration_workflow.spec")
        root = os.path.dirname(os.path.dirname(os.path.abspath(spec.__file__)))
        with open(os.path.join(root, "schemas", "calibration_workflow.schema.json")) as fh:
            schema = json.load(fh)
        shapes = schema["$defs"]["step"]["properties"]["fixed_from"].get("anyOf") or []
    except (ImportError, OSError, ValueError, KeyError, TypeError, AttributeError):
        return False
    return any(s.get("const") == study_workflow.FIXED_FROM_ALL for s in shapes)


def _entry(source: str, key: str, options: dict | None):
    """A list key's entry for ``source``: the bare id, or an object with its options."""
    options = {k: v for k, v in (options or {}).items() if v not in (None, "", [])}
    if key == "priors_from":
        options = {k: v for k, v in options.items() if k in PRIOR_OPTIONS}
    elif key == "fixed_from":
        options = {k: v for k, v in options.items() if k == "parameters"}
        if options and not fixed_parameters_supported():
            raise StudyWorkflowError(
                "this circulatory_autogen fixes every value of a fixed_from step: it cannot "
                "fix only some of them yet")
    return {"step": source, **options} if options else source


def _with_link(raw: dict, source: str, target: str, key: str, options: dict | None,
               old_key: str | None = None) -> dict:
    """``raw`` with ``target`` taking ``source`` by ``key`` (replacing its ``old_key`` arrow
    from ``source`` when given)."""
    if key not in LINK_KEYS:
        raise StudyWorkflowError(f"an arrow cannot be {key!r}: it is one of {LINK_KEYS}")
    raw = copy.deepcopy(raw)
    step = next((s for s in raw.get("steps") or [] if s["id"] == target), None)
    if step is None:
        raise StudyWorkflowError(f"the workflow has no step {target!r}")
    if old_key:
        study_workflow._replace_ref(step, old_key, source, None)
        if step.get(old_key) == []:
            step.pop(old_key)
    if key in SINGLE_KEYS:
        step[key] = source
        if key == "params_for_id_from":
            # CA takes the parameters from the reduction instead of a file of the step's own,
            # never both; a panel's run gave the step the study's whole params_for_id
            step.pop("params_for_id", None)
    else:
        if key == "priors_from" and (options or {}).get("objective") == "likelihood":
            # asked for with the arrow: a calibration uses a prior only when it optimises
            # the log posterior (or samples one), CA's rule
            settings = step.setdefault("settings", {})
            settings.setdefault("optimiser_options", {})["objective_function"] = "likelihood"
        if key == "fixed_from":
            every = (options or {}).get("all")
            options = {k: v for k, v in (options or {}).items() if k != "all"}
            if every:  # every earlier step's values, those added later too
                step[key] = study_workflow.FIXED_FROM_ALL
                return raw
            if step.get(key) == study_workflow.FIXED_FROM_ALL:
                if every is None and not options \
                        and source in study_workflow.fixed_from_all(raw["steps"], target):
                    return raw  # "all" already fixes every value of it
                step[key] = study_workflow.fixed_from_all(raw["steps"], target)
        entries = [e for e in step.get(key) or [] if study_workflow._list_ref(e) != source]
        entries.append(_entry(source, key, options))
        step[key] = entries
    return raw


def _relative(path: str, base: str) -> str:
    """``path`` relative to ``base`` with ``/`` separators, as the workflow file stores it, so
    a workflow written on Windows opens elsewhere."""
    return os.path.relpath(path, base).replace(os.sep, "/")


def _write_checked(workflow_path: str, raw: dict) -> None:
    """Check ``raw`` with CA and write it, in an order CA runs it in when a new arrow put a
    step above one it takes from."""
    parsed = study_workflow._checked(raw, workflow_path)
    if study_workflow._order_problem(raw["steps"]):
        by_id = {s["id"]: s for s in raw["steps"]}
        raw["steps"] = [by_id[s.id] for s in parsed.topological_order()]
    study_workflow._write_raw(workflow_path, raw)


def set_link(workflow_path: str, source: str, target: str, key: str,
             options: dict | None = None, old_key: str | None = None) -> None:
    """Draw (or change) the arrow ``source`` -> ``target``: ``target`` takes ``source`` by
    ``key`` (CA's key), with a list key's ``options`` (a prior's ``kind`` / ``inflate`` /
    ``parameters``; a fixed arrow's ``parameters`` where CA takes them). Between two steps
    it is written into the workflow file and checked by CA; with a draft at either end it
    waits in the layout until the draft is a step.

    Raises:
        StudyWorkflowError: an unknown end or key, an arrow to itself or into the model, or
            CA's reason for refusing it.
    """
    layout = read(workflow_path)
    for end in (source, target):
        if not _known(workflow_path, layout, end):
            raise StudyWorkflowError(f"the workflow has no step {end!r}")
    if source == target:
        raise StudyWorkflowError("a step cannot take from itself")
    if key == PART_KEY:
        box = next((d for d in layout["drafts"] if d.get("id") == target), {})
        if box.get("action") != "shared_fit" or _is_draft(layout, source):
            raise StudyWorkflowError("only a calibration can be drawn as a part, and only into "
                                     "a new Fit calibrations together box")
    elif key not in LINK_KEYS:
        raise StudyWorkflowError(f"an arrow cannot be {key!r}: it is one of {LINK_KEYS}")
    if _is_draft(layout, source) or _is_draft(layout, target):
        _entry(source, key, options)  # refuses options this CA cannot write, now
        links = [k for k in layout["links"] if not (
            k["source"] == source and k["target"] == target and k["key"] in (key, old_key))]
        if key in SINGLE_KEYS:  # one source per single key
            links = [k for k in links if not (k["target"] == target and k["key"] == key)]
        links.append({"source": source, "target": target, "key": key,
                      **({"options": options} if options else {})})
        layout["links"] = links
        write(workflow_path, layout)
        return
    raw = _with_link(study_workflow.read_raw(workflow_path), source, target, key, options,
                     old_key)
    _write_checked(workflow_path, raw)


def remove_link(workflow_path: str, source: str, target: str, key: str) -> None:
    """Take the arrow ``source`` -> ``target`` (``key``) away."""
    layout = read(workflow_path)
    pending = [k for k in layout["links"]
               if k["source"] == source and k["target"] == target and k["key"] == key]
    if pending:
        layout["links"] = [k for k in layout["links"] if k not in pending]
        write(workflow_path, layout)
        return
    raw = copy.deepcopy(study_workflow.read_raw(workflow_path))
    step = next((s for s in raw.get("steps") or [] if s["id"] == target), None)
    if step is None or (key, source) not in study_workflow.references(step, steps=raw["steps"]):
        raise StudyWorkflowError(f"{target!r} does not take {key} from {source!r}")
    if key == "fixed_from" and step[key] == study_workflow.FIXED_FROM_ALL:
        # the other steps "all" names stay fixed, as a list
        step[key] = study_workflow.fixed_from_all(raw["steps"], target)
    study_workflow._replace_ref(step, key, source, None)
    if step.get(key) == []:
        step.pop(key)
    _write_checked(workflow_path, raw)


def link_kinds() -> dict:
    """What an arrow can be, for the chart's chooser: ``{key: {sources, users}}`` -- the step
    kinds CA lets a key name (``SOURCE_KINDS``) and the kinds that take it."""
    out = {}
    sources = study_workflow.source_kinds()
    try:
        users = ca_import("calibration_workflow.spec")._SOURCE_USERS
    except (ImportError, AttributeError):
        users = {}
    for key in LINK_KEYS:
        if key in sources:
            out[key] = {"sources": list(sources[key]),
                        "users": list(users.get(key) or ACTION_KEYS.get(key) or [])}
    if "shared_fit" in step_kinds():
        out[PART_KEY] = {"sources": ["calibration"], "users": ["shared_fit"]}
    return out
