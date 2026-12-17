"""What the current parameters cost, against the loaded obs_data (issue #159).

Manual exploration had no number attached: you moved a slider, the trace moved,
and whether it moved *towards* the data was left to the eye. A calibration
reports a cost and a per-observable error; the same figures are computable for
whatever the sliders currently say, from a run the app has already done.

Computed with circulatory_autogen's own functions, not reimplementations of
them. The operation that turns a trace into an observable is CA's, and so is
the cost function that scores it -- a `gaussian_MLE` here that disagreed with
the one calibration minimises would be worse than showing nothing, because it
would look authoritative while ranking parameter sets differently.

Both errors mirror what a calibration writes to percent_error_vec.npy and
std_error_vec.npy, so a manual perturbation and a best fit can be put on the
same axes.

The *aggregation* is CA's too, and has to be (#181): CA takes the mean
contribution per weighted observable, not the sum --

    paramID.get_cost_obs_and_pred_from_params:
        cost += sub_cost                       # over experiments x subexperiments
        cost = cost / float(weighted_obs_denominator)

-- so summing here reported a number larger by exactly the observable count.
Same parameters, same data, two different costs, with nothing on screen to say
which was which.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import math
import os
import sys
import tempfile
import threading

import ca_obs
from obs_options import get_cost_funcs, get_operation_funcs

# The cost when a data_item names none. CA's own default for a data_item with no
# cost_type; kept here so a file written before cost_type existed still scores.
DEFAULT_COST_TYPE = "MSE"


def _ca_call_cost_func():
    """CA's ``call_cost_func``, or None on a CA that predates it (CA #370).

    Puts CA on ``sys.path`` itself rather than assuming an earlier call did: this
    is reached from both the CA path and the local-walk fallback, and a silent
    ImportError here would look exactly like an older CA and quietly go back to
    calling every cost func positionally.
    """
    try:
        from ca_imports import ca_from, ensure_ca_path  # noqa: PLC0415

        ensure_ca_path()
        return ca_from("param_id.cost_kwargs", "call_cost_func")
    except Exception:  # noqa: BLE001 - older CA without the contract, or no CA
        return None


def _call_cost(func, *positional, std=None, weight=None, cost_kwargs=None):
    """Call a cost func the way circulatory_autogen calls it (CA #370).

    A cost func no longer has one fixed ``(output, ground_truth, std, weight)``
    signature: it is handed ``std``/``weight`` only if it declares them, plus the
    data_item's own ``cost_kwargs``. Routing through CA's own ``call_cost_func``
    keeps this panel calling the func exactly as the calibration will -- calling it
    positionally here would silently score a kwarg-taking cost with its defaults,
    or blow up on a cost that has no ``std`` (``multimodal_gaussian``), while
    looking authoritative, which is the failure this module exists to avoid (#159).

    Falls back to the old positional call on a pre-#370 CA, where every cost func
    still had the fixed signature and no cost_kwargs existed to pass.
    """
    call = _ca_call_cost_func()
    if call is None:
        return func(*positional, std, weight)
    return call(func, *positional, std=std, weight=weight, cost_kwargs=cost_kwargs)


def _weight_of(item: dict) -> float:
    """The item's weight, with a *deliberate* zero preserved.

    ``item.get("weight") or 1.0`` reads a 0 as "unset" and substitutes 1.0 --
    the one coercion that reverses what the user asked for, since 0 is how an
    observable is switched off.
    """
    weight = item.get("weight")
    if not isinstance(weight, (int, float)):
        return 1.0
    return float(weight)


def _std_of(item: dict) -> float:
    """The item's std; 1.0 when absent. A std of 0 would divide by zero, so it
    is treated as absent rather than passed to the cost func."""
    std = item.get("std")
    if not isinstance(std, (int, float)) or not std:
        return 1.0
    return float(std)


def _model_value(item: dict, outputs: dict, op_funcs) -> float | None:
    """The scalar this data_item's operation produces from the run."""
    operands = item.get("operands") or []
    if not operands:
        return None
    series = []
    for name in operands:
        values = outputs.get(name)
        if values is None:
            # `time` is an operand of windowed and peak-timing operations; the
            # caller folds it in beside the recorded variables.
            values = outputs.get("time") if str(name).split("/")[-1] == "time" else None
        if values is None:
            return None
        series.append(values)

    operation = item.get("operation")
    if not operation:
        # No operation: the observable *is* the operand, so the last value is
        # the only reading that makes sense for a constant.
        return float(series[0][-1]) if len(series[0]) else None

    func = (op_funcs or {}).get(operation)
    if func is None:
        return None
    kwargs = item.get("operation_kwargs")
    kwargs = kwargs if isinstance(kwargs, dict) else {}
    try:
        value = func(*series, **kwargs)
    except Exception:  # noqa: BLE001 - a bad operand shape is not our failure
        return None
    try:
        scalar = float(value)
    except (TypeError, ValueError):
        # A series-returning operation has no single value to score.
        return None
    return scalar if math.isfinite(scalar) else None


# One cost-only engine per (CA, obs_data, dt, user func files). `evaluate` runs on every slider
# move, and parsing the obs_data and loading the func registries is most of its time (#335).
_ENGINES: dict = {}
_ENGINES_LIMIT = 4
# Cost requests run in FastAPI's thread pool: every lookup, add and eviction holds this.
_ENGINES_LOCK = threading.Lock()


def _func_files(output_dir: str | None) -> tuple:
    """The user's operation and cost func files with their mtimes: an edit is a new engine."""
    out = []
    for kind in ("operation", "cost"):
        path = _external(output_dir, kind)
        try:
            out.append((path, os.stat(path).st_mtime_ns if path else None))
        except OSError:
            out.append((path, None))
    return tuple(out)


def _ca_engine(obs_data: dict, output_dir: str | None, dt: float):
    """The cost-only engine for ``obs_data``, built once and reused (``_build_engine``).

    Keyed by the obs_data's content (the caller rebuilds the document per request), dt, the
    user's func files, and CA's ``ParamID`` class itself: a CA directory switched in Settings
    (``ca_imports.reset_cache()``) re-imports CA, so its class is a new key.
    """
    try:
        from ca_imports import ca_first_of, ensure_ca_path  # noqa: PLC0415

        ensure_ca_path()
        param_id_class = ca_first_of("param_id.paramID", "ParamID")
    except Exception:  # noqa: BLE001 - no CA, or one too old
        return None
    key = (param_id_class, float(dt), _func_files(output_dir),
           hashlib.sha1(json.dumps(obs_data, sort_keys=True, default=str).encode()).hexdigest())
    with _ENGINES_LOCK:
        if key in _ENGINES:
            return _ENGINES[key]
    # Built outside the lock so one slow parse holds up no other request; two threads may
    # both build an engine for a new key, and the last one stored is kept.
    pid = _build_engine(obs_data, output_dir, dt)
    if pid is not None:
        with _ENGINES_LOCK:
            _ENGINES[key] = pid
            while len(_ENGINES) > _ENGINES_LIMIT:
                _ENGINES.pop(next(iter(_ENGINES)))
    return pid


def _build_engine(obs_data: dict, output_dir: str | None, dt: float):
    """A cost-only ``ParamID`` built from an in-memory obs_data.

    ``__init__`` is bypassed deliberately: it instantiates a solver for a model
    path we do not have and would compile it, while the cost path touches none of
    that -- it needs the parsed obs_info/protocol_info, the func registries and
    dt. This is the same seam CA reuses itself for gradients (fsa_backend calls
    get_cost_from_operands on externally perturbed operands).

    Returns None when CA cannot be reached or the document cannot be parsed, so
    the caller falls back rather than losing the panel.
    """
    try:
        from ca_imports import ca_first_of, ca_from, ensure_ca_path  # noqa: PLC0415

        ensure_ca_path()
        ParamID = ca_first_of("param_id.paramID", "ParamID")
        ObsAndParamDataParser, scriptFunctionParser = ca_from(
            "parsers.PrimitiveParsers", "ObsAndParamDataParser", "scriptFunctionParser")
    except Exception:  # noqa: BLE001 - no CA, or one too old
        return None

    try:
        from obs_data import for_ca  # noqa: PLC0415 - held-out keys an older CA refuses

        parser = ObsAndParamDataParser()
        parsed = parser.parse_obs_data_json(obs_data_dict=for_ca(obs_data))
        # get_ground_truth_values writes its .npy copies unconditionally; a temp
        # dir keeps a cost evaluation from depositing files in the user's outputs.
        with tempfile.TemporaryDirectory() as scratch:
            obs_info = parser.process_obs_info(
                gt_df=parsed["gt_df"], output_dir=scratch, dt=dt)
        protocol_info = parser.process_protocol_and_weights(
            gt_df=parsed["gt_df"], protocol_info=parsed["protocol_info"], dt=dt)

        sfp = scriptFunctionParser(
            operation_funcs_external_path=_external(output_dir, "operation"),
            cost_funcs_external_path=_external(output_dir, "cost"),
        )
        pid = ParamID.__new__(ParamID)
        pid.obs_info = obs_info
        pid.protocol_info = protocol_info
        pid.cost_type = ca_obs.cost_types(obs_info)
        pid.dt = float(dt)
        pid.model_type = "cellml"  # only decides symbolic vs numeric; this path is numeric
        pid.cost_funcs_dict = sfp.get_cost_funcs_dict("numpy")
        pid.cost_funcs_dict_symbolic = pid.cost_funcs_dict
        pid.operation_funcs_dict = sfp.get_operation_funcs_dict("numpy")
        pid.operation_funcs_dict_symbolic = pid.operation_funcs_dict
        pid._num_weighted_obs_by_exp_sub = None
        pid._refresh_num_weighted_obs_tables()
    except Exception:  # noqa: BLE001 - an obs_data CA cannot use
        return None
    # Held for a whole evaluation (_ca_evaluate). The engine is shared by every request for
    # this obs_data and FastAPI runs the routes in a threadpool; an evaluation sets
    # emulates_features and CA's table of computed items, so two at once read each other's (#521).
    pid._cuflynx_eval_lock = threading.Lock()
    return pid


def _external(output_dir: str | None, kind: str):
    """The user's external func file for ``kind``, if there is one (CA #303)."""
    try:
        from user_funcs import external_path  # noqa: PLC0415

        return external_path(kind, output_dir or None)
    except Exception:  # noqa: BLE001
        return None


def _operands_for(pid, segment: dict):
    """CUFLynx's ``{variable: series}`` for one segment, in CA's operand layout.

    ``operands_outputs[JJ][k]`` is operand k of data_item JJ -- the shape
    get_obs_output_dict indexes.
    """
    import numpy as np  # noqa: PLC0415

    return [
        [np.asarray(segment.get(name, []), dtype=float)
         for name in ca_obs.operand_lists(pid.obs_info)[JJ]]
        for JJ in range(ca_obs.count(pid.obs_info))
    ]


def _ca_feature_labels(obs_info) -> list[str] | None:
    """CA's own label per emulated feature, in the emulator's output order.

    The same function the trainer labelled the bundle with
    (``emulated_feature_labels``), so matching predictions by these strings is
    matching them by what the emulator actually recorded -- including the
    ``[exp e, sub s]`` suffix CA appends only where a label repeats. Rebuilding
    the rule here would be a second convention that agrees until it does not,
    which is exactly the failure the by-label matching exists to avoid.

    None on a CA that predates emulators; the caller then has no way to say which
    prediction belongs to which observable, and reports no cost rather than
    guessing by position.

    Resolved through :func:`ca_imports.ca_from`, not a literal ``from
    param_id.paramID import ...``. The flat spelling still works on a 0.4.x CA —
    through the deprecation shim, which is why this line was the one emitting a
    ``DeprecationWarning`` in the unit run — and stops working in 0.5.0. Since
    the failure is swallowed here by design, that would have been silent: every
    study would report ``None``, ``_emulated_operands`` would give up, and the
    emulator's "EM COST" would vanish with a generic reason and no log.
    """
    try:
        from ca_imports import ca_from, ensure_ca_path  # noqa: PLC0415

        ensure_ca_path()
        emulated_feature_labels = ca_from("param_id.paramID", "emulated_feature_labels")
        return [str(label) for label in emulated_feature_labels(obs_info)]
    except Exception:  # noqa: BLE001 - no CA, or one without emulators
        return None


def _emulated_operands(pid, feature_values: dict, why: list | None = None):
    """CA's operand layout for features that were *predicted* rather than derived.

    An emulator answers with one scalar per data_item -- the value the operation
    would have produced -- and CA's own emulator helper hands those to
    ``get_cost_from_operands`` as length-1 arrays, one per operand slot, with
    ``emulates_features`` set so the operation is not run over them a second
    time. Building that same shape here is what lets the emulator's cost go
    through the identical call the solver's cost goes through: same weights, same
    cost funcs, same cost_kwargs, same denominator.

    Returns None when the predictions cannot be matched to the observables, which
    is the only honest answer -- a partly-filled vector would be scored as if the
    observables it is missing fitted perfectly.
    """
    import numpy as np  # noqa: PLC0415

    def _give_up(reason):
        # The caller shows this to the user. A silent None is why the missing number
        # was undiagnosable: a stale bundle, an edited obs_data and a series
        # observable all looked identical from the outside.
        if why is not None:
            why.append(reason)
        return None

    obs_info = pid.obs_info
    labels = _ca_feature_labels(obs_info)
    if labels is None:
        return _give_up('circulatory_autogen could not label this obs_data\'s observables')
    num_obs = ca_obs.count(obs_info)
    const_to_obs = [int(i) for i in ca_obs.scalar_rows(obs_info)]
    # An emulator predicts scalar features only. A series/frequency observable
    # has no prediction, and CA would score whatever stood in for it -- so the
    # whole cost is reported unavailable rather than quietly computed over a
    # subset of the observables the solver's cost covers.
    if len(const_to_obs) != num_obs or len(labels) != len(const_to_obs):
        return _give_up(
            'an emulator predicts scalar features only, and this obs_data has an observable '
            'that is not one (a series or frequency item)')

    by_item: list[float | None] = [None] * num_obs
    for k, obs_idx in enumerate(const_to_obs):
        label = labels[k]
        if label not in feature_values:
            return _give_up(
                f'the emulator has no prediction for "{label}". Its features were fixed when '
                f'it was trained, so an observable added or renamed since is not among them '
                f'-- retrain the emulator for this obs_data')
        try:
            value = float(feature_values[label])
        except (TypeError, ValueError):
            return _give_up(f'the emulator\'s prediction for "{label}" is not a number')
        if not math.isfinite(value):
            return _give_up(f'the emulator predicted a non-finite value for "{label}"')
        by_item[obs_idx] = value
    if any(v is None for v in by_item):
        return _give_up('the emulator\'s predictions do not cover every scored observable')
    return [
        [np.array([by_item[JJ]], dtype=float) for _ in ca_obs.operand_lists(obs_info)[JJ]]
        for JJ in range(num_obs)
    ]


def _ca_evaluate(obs_data, outputs_by_experiment, output_dir, dt, why=None,  # noqa: PLR0913
                 feature_values: dict | None = None) -> dict | None:
    """The cost, computed by circulatory_autogen rather than reproduced here.

    Every part of the number is CA's: the operation that turns a trace into an
    observable (with its operation_kwargs resolved, including a kwarg naming
    another observable), the cost func, which data_types are scorable at all, and
    the mean-per-weighted-observable aggregation. Walking the data_items here
    scored only `constant` items and left series, frequency and prob_dist counted
    but never evaluated -- so the panel could differ from the calibration it is
    meant to mirror while looking authoritative.

    ``feature_values`` (#333) replaces the step that turns a run into scalar
    observables: given ``{CA feature label: value}`` -- an emulator's prediction
    -- the observables are those values and ``outputs_by_experiment`` is not
    read. *Only* that step changes; the cost of each observable and the way they
    are combined are the same lines either way, which is the whole point. Two
    costs from two implementations would not be comparable, so if this cannot be
    done through CA there is no emulator cost at all.
    """
    pid = _ca_engine(obs_data, output_dir, dt)
    if pid is None:
        # The one failure with no better description available: CA could not be
        # imported, or could not parse this obs_data. Saying so beats saying nothing,
        # which is what the emulator path did before.
        if why is not None:
            why.append('circulatory_autogen could not read this obs_data '
                       '(check the CA directory in Settings, and that the obs_data parses)')
        return None
    # One table of computed items across every segment, as CA's own cost loop keeps it
    # (paramID ~2907). Otherwise CA clears it per segment, and an item whose operation_kwargs
    # name an item in another sub-experiment raises "has not been computed yet" (#521).
    # Absent on an older CA, which keeps the per-segment table.
    accumulating = getattr(pid, "accumulating_temp_results", None)
    with pid._cuflynx_eval_lock, (accumulating() if accumulating else contextlib.nullcontext()):
        return _ca_score(pid, outputs_by_experiment, why, feature_values)


def _ca_score(pid, outputs_by_experiment, why, feature_values) -> dict | None:
    """``_ca_evaluate``'s walk over the protocol, inside its lock and CA's one table."""
    obs_info = pid.obs_info
    feature_operands = None
    if feature_values is not None:
        feature_operands = _emulated_operands(pid, feature_values, why)
        if feature_operands is None:
            return None
    # CA's own flag for "these operands are already the reduced features", set either way:
    # the engine is reused by the next evaluation, which may be the solver's
    pid.emulates_features = feature_values is not None
    # Absent on a CA that predates cost_kwargs; then no data_item can carry any.
    kwargs_for = getattr(pid, "_cost_kwargs_for", None)
    # A bare get_obs_output_dict clears the table and evaluates every item against the operands
    # it is handed; inside its own segment it does neither. Absent on an older CA.
    in_segment = getattr(pid, "evaluating_segment", None)
    num_sub = ca_obs.subexperiment_counts(pid.protocol_info)
    # Bound above the exp/sub/observable triple below. `evaluate` runs on every simulation --
    # every slider move -- so a lookup here is a lookup per observable per sub-experiment per
    # experiment. These are the columns that loop reads.
    obs_info = pid.obs_info
    scalar_rows = ca_obs.scalar_rows(obs_info)
    scalar_ground_truth = ca_obs.scalar_ground_truth(obs_info)
    scalar_std = ca_obs.scalar_std(obs_info)
    experiment_idxs = ca_obs.experiment_indices(obs_info)
    subexperiment_idxs = ca_obs.subexperiment_indices(obs_info)
    total = 0.0
    denom = 0
    models: dict[int, float] = {}
    costs: dict[int, float] = {}

    try:
        for exp in range(len(ca_obs.sim_times(pid.protocol_info))):
            for sub in range(num_sub[exp]):
                if feature_operands is not None:
                    # The emulator predicts every data_item's feature at once,
                    # whichever subexperiment it belongs to; the weights CA
                    # applies below are what scope each one to its own segment.
                    operands = feature_operands
                else:
                    segment = outputs_by_experiment.get((exp, sub))
                    if segment is None:
                        segment = outputs_by_experiment.get(exp)
                    if segment is None:
                        continue
                    operands = _operands_for(pid, segment)
                total += float(pid.get_cost_from_operands(operands, exp_idx=exp, sub_idx=sub))
                denom += int(pid._num_weighted_obs_by_exp_sub[exp][sub])
                # The scalar observables this segment produced, for the per-item
                # rows; taken from CA's own evaluation rather than recomputed.
                with (in_segment(exp, sub) if in_segment else contextlib.nullcontext()):
                    const = pid.get_obs_output_dict(operands).get("const")
                if const is not None:
                    weights = ca_obs.scaled_scalar_weights(pid.protocol_info)[exp][sub]
                    for k, obs_idx in enumerate(scalar_rows):
                        obs_idx = int(obs_idx)
                        if int(experiment_idxs[obs_idx]) != exp or \
                                int(subexperiment_idxs[obs_idx]) != sub:
                            continue
                        models[obs_idx] = float(const[k])
                        # This item's own contribution, from the same call
                        # cost_calc makes -- CA's cost func, CA's ground truth,
                        # CA's weight (indexed by data_item row, CA #349). Not a
                        # second formula: the per-item column and the total have
                        # to be the same arithmetic or they will disagree.
                        weight = float(weights[obs_idx])
                        if weight == 0:
                            continue
                        func = pid.cost_funcs_dict.get(pid.cost_type[obs_idx])
                        if func is None:
                            continue
                        try:
                            value = float(_call_cost(
                                func,
                                float(const[k]),
                                float(scalar_ground_truth[k]),
                                std=float(scalar_std[k]),
                                weight=weight,
                                # The data_item's own cost_kwargs, read through CA's
                                # accessor so the per-item column indexes them the
                                # same way cost_calc does (by observable, CA #370).
                                cost_kwargs=(kwargs_for(obs_idx) if kwargs_for else None),
                            ))
                        except Exception:  # noqa: BLE001 - a func that cannot score it
                            continue
                        if math.isfinite(value):
                            costs[obs_idx] = value
    except Exception as exc:  # noqa: BLE001 - a run CA cannot score; fall back
        if why is not None:
            why.append(_ca_score_failure(pid, exc))
        return None

    if not denom:
        return None
    return {
        "cost": total / float(denom),
        "items": _ca_items(obs_info, models, costs),
        "n_weighted": denom,
        "incomplete": False,
        "computed_by": "circulatory_autogen",
    }


def _ca_score_failure(pid, exc: Exception) -> str:
    """Why CA could not score a run, in words the cost note can show.

    A data_item whose operation is not among the loaded funcs is the usual case: the
    study's operation file is not in this working dir's User funcs."""
    missing = exc.args[0] if isinstance(exc, KeyError) and exc.args else None
    if isinstance(missing, str) and missing not in (pid.operation_funcs_dict or {}):
        return (f"circulatory_autogen has no operation '{missing}': "
                "add the study's operation funcs under User funcs")
    return f"circulatory_autogen could not score this run ({type(exc).__name__}: {exc})"


def _ca_items(obs_info, models: dict, costs: dict) -> list:
    """Per-observable rows for the panel, from CA's own obs_info."""
    # All bound once. The labels were previously resolved *and* called per observable, in a
    # function `evaluate` reaches on every simulation -- i.e. every slider move.
    labels = ca_obs.item_labels(obs_info)
    operations = ca_obs.operations(obs_info)
    experiment_idxs = ca_obs.experiment_indices(obs_info)
    subexperiment_idxs = ca_obs.subexperiment_indices(obs_info)
    rows = ca_obs.scalar_rows(obs_info)

    items = []
    gt = {int(o): float(v) for o, v in zip(rows, ca_obs.scalar_ground_truth(obs_info))}
    std = {int(o): float(v) for o, v in zip(rows, ca_obs.scalar_std(obs_info))}
    for obs_idx in range(ca_obs.count(obs_info)):
        model = models.get(obs_idx)
        observed = gt.get(obs_idx)
        entry = {
            "label": str(labels[obs_idx]),
            "operation": str(operations[obs_idx] or ""),
            "experiment_idx": int(experiment_idxs[obs_idx]),
            "subexperiment_idx": int(subexperiment_idxs[obs_idx]),
            "observed": observed,
            "model": model,
            "percent_error": None,
            "std_error": None,
            "cost": costs.get(obs_idx),
        }
        if model is not None and observed is not None:
            if observed:
                entry["percent_error"] = (model - observed) / abs(observed) * 100.0
            sigma = std.get(obs_idx)
            if sigma:
                entry["std_error"] = (model - observed) / sigma
        items.append(entry)
    return items


def evaluate_features(feature_values: dict, obs_data: dict | None,
                      output_dir: str | None = None, dt: float = 0.01,
                      why: list | None = None) -> dict | None:
    """Score *precomputed* observable values -- an emulator's predictions (#333).

    The sibling of :func:`evaluate`, sharing its internals rather than repeating
    them: only the step that produces the scalar per data_item differs, and
    everything after it -- weights, std, cost funcs, cost_kwargs, CA's
    mean-per-weighted-observable aggregation, the per-item rows -- is the same
    code. That is what makes the two numbers comparable. A calibration with the
    emulator on minimises *this* cost while the Output plots show the solver's,
    and a user reading them side by side is entitled to assume the only
    difference is which features were scored.

    ``feature_values`` is keyed by circulatory_autogen's own feature labels, the
    ones the emulator recorded when it was trained; the match is by those labels,
    never by position (a label can repeat, and CA disambiguates it).

    Returns the same dict shape :func:`evaluate` returns, or None -- no CA, no
    obs_data, no predictions, or an observable the emulator has no value for.
    Deliberately no fallback to the local walk here: a cost computed by a
    different engine from the one beside it would be a comparison of two
    functions presented as a comparison of two feature sets.
    """
    if not feature_values or obs_data is None:
        if why is not None:
            why.append('there is no obs_data loaded to score the emulator against'
                       if obs_data is None else 'the emulator returned no predictions')
        return None
    return _ca_evaluate(obs_data, {}, output_dir, dt, why, feature_values=feature_values)


def evaluate(data_items, outputs_by_experiment, output_dir: str | None = None,
             obs_data: dict | None = None, dt: float = 0.01) -> dict | None:
    """Score the current run against the data_items.

    ``outputs_by_experiment`` is keyed by ``(experiment_idx, subexperiment_idx)``
    or, for a run with no subexperiments, by ``experiment_idx`` alone; a single
    run passes ``{0: outputs}``. A data_item names both, and CA scores it against
    that subexperiment's own segment (#181) -- keying on the experiment alone put
    every item past the first subexperiment against the wrong trace.

    Returns ``{"cost", "items": [...]}`` or None when nothing could be scored --
    no CA, no data_items, or a run that recorded none of the operands. None
    rather than a cost of zero: "perfect fit" and "could not tell" must not look
    the same.
    """
    items = [it for it in (data_items or []) if isinstance(it, dict)]
    if not items:
        return None

    # CA first: it owns the cost the calibration minimises, and reproducing that
    # here is what made the two disagree (#181, #182). The walk below stays as the
    # fallback for a CA that cannot be reached or an obs_data it cannot parse --
    # losing the panel entirely would be worse than an approximate number, but it
    # is approximate, and `computed_by` says which one you are looking at.
    ca_why: list = []
    if obs_data is not None:
        via_ca = _ca_evaluate(obs_data, outputs_by_experiment, output_dir, dt, ca_why)
        if via_ca is not None:
            return via_ca

    op_funcs = get_operation_funcs(output_dir)
    cost_funcs = get_cost_funcs(output_dir)
    if cost_funcs is None:
        return None

    scored = []
    total = 0.0
    any_scored = False
    # CA's denominator: every observable with a non-zero weight, across all
    # experiments and subexperiments. Counted even when we cannot score it --
    # CA can, so leaving it out would report a *better* cost than the
    # calibration for the same parameters.
    weighted = 0
    unscored = 0
    for item in items:
        exp = int(item.get("experiment_idx", 0) or 0)
        sub = int(item.get("subexperiment_idx", 0) or 0)
        weight = _weight_of(item)
        # (exp, sub) when the run kept its segments; the experiment alone when
        # it did not, so a plain simulate still scores.
        outputs = (
            outputs_by_experiment.get((exp, sub))
            if (exp, sub) in outputs_by_experiment
            else outputs_by_experiment.get(exp)
        ) or {}
        label = (item.get("item_name_for_plotting") or item.get("trace_name_for_plotting")
                 or item.get("data_item_name") or item.get("name_for_plotting")
                 or item.get("variable") or "")
        entry = {
            "label": label,
            "operation": item.get("operation") or "",
            "experiment_idx": exp,
            "subexperiment_idx": sub,
            "observed": item.get("value"),
            "model": None,
            "percent_error": None,
            "std_error": None,
            "cost": None,
        }

        if weight == 0.0:
            # CA skips these (`if weight_entry != 0`), and so must the
            # denominator: switching an observable off would otherwise change
            # the cost of the ones left on.
            scored.append(entry)
            continue
        weighted += 1

        model = _model_value(item, outputs, op_funcs)
        observed = item.get("value")
        if model is not None and isinstance(observed, (int, float)):
            entry["model"] = model
            # The same two error measures a calibration saves, so a manual
            # perturbation can be compared with a best fit on one axis.
            if observed:
                entry["percent_error"] = (model - observed) / abs(observed) * 100.0
            std = item.get("std")
            if isinstance(std, (int, float)) and std:
                entry["std_error"] = (model - observed) / std

            func = cost_funcs.get(item.get("cost_type") or DEFAULT_COST_TYPE)
            if func is not None:
                item_kwargs = item.get("cost_kwargs")
                try:
                    cost = float(_call_cost(
                        func, model, observed,
                        std=_std_of(item), weight=weight,
                        cost_kwargs=item_kwargs if isinstance(item_kwargs, dict) else None,
                    ))
                except Exception:  # noqa: BLE001 - a cost func that cannot score this item
                    cost = None
                if cost is not None and math.isfinite(cost):
                    entry["cost"] = cost
                    total += cost
                    any_scored = True
        if entry["cost"] is None:
            unscored += 1
        scored.append(entry)

    if not any_scored:
        return None
    return {
        "cost": total / float(weighted or 1),
        "items": scored,
        "n_weighted": weighted,
        "computed_by": "cuflynx",
        # Some weighted observable had no number behind it, so this is the mean
        # over a numerator CA would have filled in -- lower than CA's, and worth
        # saying so rather than presenting it as the same figure.
        "incomplete": unscored > 0,
        # Why CA did not compute it, for the cost note; None when there was no obs_data.
        "ca_why": ca_why[0] if ca_why else None,
    }
