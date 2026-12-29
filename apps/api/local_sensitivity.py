"""Local (derivative-based) sensitivity analysis for CellML models.

Complements the global Sobol engine in :mod:`sensitivity_runner`: instead of
sampling the whole parameter box, this perturbs each parameter about a single
*nominal* point and measures how each observable responds — a local sensitivity
analysis (CUFLynx issue #22).

Three gradient sources are available, per the loaded model:

* **FD** (finite difference) — any backend; only needs the forward simulation the
  sobol engine already wires up. Implemented here directly.
* **AD** (CasADi automatic differentiation) — ``model_type: casadi_python`` with
  all-``@differentiable`` ops. Implemented here directly.
* **FSA** (Myokit CVODES forward sensitivities) — ``cellml`` + ``CVODE_myokit``.
  Delegated to circulatory_autogen's backend-agnostic
  ``ParamID.get_observable_sensitivities`` (CA #283/#284), driven through a
  ``do_ad`` ``CVS0DParamID`` engine the runner builds; we only normalise + relabel
  its output to match the FD/AD payload.

Rather than re-derive obs_data / params_for_id parsing, observable extraction and
the simulation helper, we reuse the already-constructed
``SensitivityAnalysis.SA_manager`` (a ``sobol_SA`` instance): it exposes the
``ProtocolExecutor``, parsed ``obs_info`` / ``protocol_info`` / ``param_id_info``
and the operation-function table. We only add the FD loop on top.

The returned payload matches the Sobol runner's shape so the job manager and the
frontend heatmap consume it unchanged, with the index ``kind`` keyed as
``"local"`` instead of ``"S1"`` / ``"ST"``::

    {"indices": {"local": {out_name: {param: coeff}}},
     "param_names": [...], "output_names": [...]}

Each coefficient is the dimensionless relative (log-log) sensitivity
``d ln(output) / d ln(param)`` evaluated by a central difference about the
nominal point. Cells where the base output is ~0 (relative sensitivity
undefined) or a simulation failed are reported as ``None`` ("–" in the heatmap).
"""

from __future__ import annotations

import re

import numpy as np

import ca_obs

_TINY = 1e-12


def format_output_name(name_for_plotting, exp_idx, subexp_idx, operation=None) -> str:
    """Shared sensitivity output-name label, used by both the local and Sobol paths.

    Produces ``var^{exp,subexp} [operation]`` (e.g. ``V_lv^{0,1} [max]``). When the
    operation is empty/None the ``[..]`` suffix is omitted (``V_lv^{0,1}``). The
    ``^{e,s}`` superscript is LaTeX so the frontend's ``renderMath`` typesets it.
    """
    label = f"{name_for_plotting}^{{{exp_idx},{subexp_idx}}}"
    op = (str(operation).strip() if operation is not None else "")
    if op and op.lower() != "none":
        label += f" [{op}]"
    return label


# Matches the legacy Sobol key form ``name (ExpX, SubY)`` with an optional
# trailing ``[op]`` (added by CA on name collisions) and ``#k`` dedupe suffix, so
# the Sobol path can be reformatted to match the local path without re-deriving
# from obs_info (which would risk misaligning labels with the indices columns).
_SOBOL_KEY_RE = re.compile(
    r"^(?P<name>.*?)\s*\(Exp(?P<exp>[^,]+),\s*Sub(?P<sub>[^)]+)\)"
    r"(?:\s*\[(?P<op>[^\]]*)\])?(?P<dup>\s*#\d+)?$"
)


def format_sobol_output_name(key: str) -> str:
    """Reformat one CA Sobol indices key into the shared output-name format.

    CA keys look like ``name (ExpX, SubY)``, optionally ``... [op]`` and/or
    ``... #k`` (collision dedupe). Keys that don't match (e.g. the trailing
    ``Cost`` column) are returned unchanged. The ``#k`` dedupe suffix is preserved
    so distinct columns keep distinct (and still unique) keys.
    """
    m = _SOBOL_KEY_RE.match(key)
    if not m:
        return key
    label = format_output_name(
        m.group("name").strip(), m.group("exp").strip(), m.group("sub").strip(),
        m.group("op"),
    )
    dup = m.group("dup")
    return f"{label}{dup}" if dup else label


def _bounds_point(mins: np.ndarray, maxs: np.ndarray, mode: str) -> np.ndarray:
    """A nominal point derived purely from the params_for_id bounds.

    ``geometric`` uses sqrt(min·max) where both bounds are positive (better for
    parameters spanning orders of magnitude, common in biology) and falls back
    to the arithmetic midpoint otherwise. ``midpoint`` is the plain arithmetic
    centre.
    """
    if mode == "geometric":
        both_pos = (mins > 0) & (maxs > 0)
        return np.where(both_pos, np.sqrt(np.abs(mins * maxs)), 0.5 * (mins + maxs))
    return 0.5 * (mins + maxs)


def _resolve_nominal(pid, param_names, mins, maxs, settings, best_vals, best_params,
                     current_params=None):
    """Pick the parameter point to linearise about, and a label for the log.

    Priority:
      1. ``best_vals`` — a fresh calibration was run first (``run_calibration_first``).
      2. ``nominal == "best_fit"`` — reuse a completed calibration's best fit
         (``best_params`` dict, keyed by qname), supplied by the API.
      3. ``nominal == "current"`` (default) — the current parameter values. When the
         UI passes ``current_params`` (the live slider values), sensitivity is taken
         about exactly those; otherwise it falls back to the model's built-in init
         values (``get_init_param_vals``). Fixes local SA ignoring the sliders (#65).
      4. ``nominal in {"midpoint", "geometric"}`` — derived from the bounds.
    """
    if best_vals is not None:
        return np.asarray(best_vals, dtype=float), "fresh calibration best fit"

    mode = str(settings.get("nominal", "current"))
    if mode == "best_fit":
        if not best_params:
            raise RuntimeError(
                "nominal='best_fit' but no calibration best fit was supplied; "
                "run a calibration first or enable 'run_calibration_first'."
            )
        return (
            np.array([float(best_params[name]) for name in param_names], dtype=float),
            "reused calibration best fit",
        )
    if mode == "current":
        first_members = ca_obs.param_row_keys(pid.param_id_info)
        vals = pid.sim_helper.get_init_param_vals(first_members)
        nominal = np.asarray(
            [v[0] if isinstance(v, (list, tuple)) else v for v in vals], dtype=float
        )
        # A modifier slot's nominal is theta, but get_init_param_vals returns the
        # anchor's *physical* model default -- overwrite modifier slots with the
        # operation's identity (theta = 1 for scale), CA's own rule
        # (apply_modifier_identity_nominals, used by its param-id nominals). The
        # slider override below still wins: analysisDict puts theta at the anchor.
        try:
            from ca_imports import ca_from  # noqa: PLC0415

            apply_modifier_identity_nominals = ca_from(
                "parsers.PrimitiveParsers", "apply_modifier_identity_nominals")
            apply_modifier_identity_nominals(getattr(pid, "param_id_info", None) or {}, nominal)
        except ImportError:  # a CA predating modifiers has none to overwrite
            pass
        if current_params:
            applied = 0
            for i, name in enumerate(param_names):
                val = current_params.get(name)
                if val is not None:
                    nominal[i] = float(val)
                    applied += 1
            if applied:
                return nominal, "current parameter values (from sliders)"
        return nominal, "current parameter values (model defaults)"
    return _bounds_point(mins, maxs, mode), f"{mode} of bounds"


def relative_coeff(deriv: float, pj: float, denom: float, rng: float) -> float | None:
    """Dimensionless relative sensitivity from a raw derivative ``dY/dP``.

    Shared by the FD and AD paths: ``d ln(Y)/d ln(P) = (dY/dP)·P/Y`` about a
    non-zero nominal; when the nominal is 0 there's no log scale, so normalise by
    the parameter range instead. Returns ``None`` when undefined (Y≈0 / non-finite).

    Public, and shared with :mod:`cost_sensitivity` (#188), which normalises the
    cost gradient the same way. Two panels reporting "relative sensitivity" have
    to mean the same thing by it, or a user comparing them is comparing nothing.
    """
    if not (np.isfinite(deriv) and np.isfinite(denom) and abs(denom) > _TINY):
        return None
    if pj != 0.0:
        return float(deriv * pj / denom)
    return float(deriv * (rng if rng > 0 else 1.0) / denom)


def resolve_gradient_method(settings: dict, model_type: str) -> str:
    """The gradient source to use, in CUFLynx's vocabulary (FD / AD / FSA).

    Accepts circulatory_autogen's spellings too. Its API -- and its schema's
    default -- use ''/'ANALYTIC'/'AUTO' for "this backend's analytic arm",
    because a backend has only one. CUFLynx names the arm so the menu can offer,
    disable and report it; rejecting CA's word for the same choice is what made a
    defaulted run fail with "gradient_method 'AUTO' is not available".

    Public because it is the *one* rule for "what will this run actually do":
    the runner must call it to decide whether the FSA engine is needed, rather
    than testing the raw string -- resolving 'AUTO' only after that decision is
    how 'AUTO' came to demand an engine nobody had built.
    """
    method = str(settings.get("gradient_method", "FD") or "").upper()
    if method == "CVODES":
        method = "FSA"  # legacy alias -> the Myokit forward-sensitivity path
    if method in ("", "AUTO", "ANALYTIC"):
        # circulatory_autogen's own spelling of "this backend's analytic arm" --
        # and the default its schema hands back, so it arrives here whenever the
        # panel is seeded from CA rather than from a user's choice. CUFLynx names
        # the arm instead (so the menu can offer, disable and report it), but
        # rejecting CA's word for the same thing made a defaulted run fail with
        # "gradient_method 'AUTO' is not available" -- true of the name, and
        # quite wrong about the capability. Resolved to the arm CA would pick.
        return "AD" if model_type in LOCAL_GRADIENT_SUPPORT["AD"] else "FSA"
    if method not in ("FD", "AD", "FSA"):
        raise NotImplementedError(
            f"gradient_method '{method}' is not available; use 'FD' (finite "
            "difference), 'AD' (casadi_python), or 'FSA' (cellml + CVODE_myokit)."
        )
    return method


def _check_ad_operations() -> None:
    """Refuse an AD run whose obs operations are not all ``@differentiable``.

    circulatory_autogen already raises this, naming the offending operation, the
    moment its casadi-mode operation table is built -- so all that is missing is
    what to do about it. Enriching CA's message beats restating its check: the
    registry is CA's, and a copy here would be another thing to keep in step.

    Resolved, not bare-imported. This runs unconditionally on every AD run, and a
    bare ``import operation_funcs`` needs the ``<src>/param_id`` entry
    :func:`ca_imports.ca_paths` adds -- which the runners were not adding at all
    (they put only ``src`` on the path), and which an installed or bundled
    libcuflynx does not have (#18). Either way the run died with
    ``ModuleNotFoundError: operation_funcs`` instead of the message this function
    exists to produce.
    """
    from ca_imports import ca_import, ensure_ca_path  # noqa: PLC0415

    ensure_ca_path()
    _op = ca_import("operation_funcs")

    try:
        _op.get_operation_funcs_dict_for_mode("casadi")
    except ValueError as exc:
        raise ValueError(
            f"{exc} Switch the gradient method to 'FD' (finite difference), or mark "
            f"the operation @differentiable in circulatory_autogen."
        ) from exc


def _ca_feature_values(pid, nominal) -> dict:
    """Nominal feature value ``Y`` per observable label, for the log-log denominator,
    each from its own experiment and sub-experiment.

    libcuflynx's own evaluation, the one its finite differences use, keyed by
    ``get_observable_sensitivities``' labels (``pid._observable_label``).
    """
    from ca_imports import ca_from  # noqa: PLC0415

    values = ca_from("param_id.fd_backend", "observable_features")(pid, nominal)
    if values is None:
        raise RuntimeError("Local sensitivity nominal simulation failed to converge.")
    return {pid._observable_label(o): float(y)
            for o, y in zip(ca_obs.scalar_rows(pid.obs_info), values)}


def _ca_local_sensitivity(
    pid, param_names, nominal, mins, maxs, gradient_method=None, rel_step=None,
    features=None,
):
    """Local sensitivities via circulatory_autogen's backend-agnostic accessor
    ``ParamID.get_observable_sensitivities``.

    **All three gradient sources come through here.** CA implements each of them
    -- FD (``fd_backend``), AD (``casadi_backend``, which flattens grouped and
    modifier rows to their member constants and folds the jacobian back per
    calibrated variable itself) and FSA (``fsa_backend``) -- behind one call with
    one return shape. CUFLynx used to reimplement the FD loop and the CasADi
    jacobian, which is why it had to mirror CA's flatten/fold contract and why
    tightening that contract (CA #390) broke the AD path.

    What is left here is only what CA does not answer: the *nominal point* (CA's
    own local SA hardcodes the model defaults), the *normalisation* (CA's
    relative index is unsigned, and the sign is half the answer), and the *label*
    spelling the heatmap shares with the Sobol path.

    CA returns the raw ``d(feature)/d(param)`` per const (scalar) observable, keyed
    by entry label; this normalises to the dimensionless ``d ln(Y)/d ln(P)`` via
    :func:`relative_coeff` and relabels with :func:`format_output_name`. Returns
    ``(local, output_names)``; a ``features`` dict given is filled with each row's
    nominal value ``Y``.
    """
    nominal = np.asarray(nominal, dtype=float)
    # `rel_step` is passed explicitly rather than left to CA's default: CUFLynx's
    # is 1e-2 and CA's fd_rel_step is 1e-3, and per CA's own measurement the two
    # differ by up to 48% on a rough functional -- a silent change of answer.
    kwargs = {}
    if gradient_method:
        kwargs["gradient_method"] = gradient_method
    if rel_step is not None:
        kwargs["fd_rel_step"] = float(rel_step)
    # The nominal features FIRST, while the helper is still numeric. CA's CasADi
    # arm leaves the simulation helper in AD mode (a symbolic parameter subset),
    # so a numeric evaluation afterwards comes back as an SX expression and the
    # reduction blows up in numpy. Order is the whole fix, and it costs nothing
    # for the other two arms.
    y0 = _ca_feature_values(pid, nominal)  # {obs_label: Y}
    try:
        sens = pid.get_observable_sensitivities(nominal, **kwargs)
    except TypeError:  # a CA whose accessor predates the two arguments
        sens = pid.get_observable_sensitivities(nominal)
    # CA keys its columns by *entry label*, not by the first member's qname: a
    # grouped entry is 'a/E+b/E' and a modifier is its own name, because the
    # sensitivity is d/dtheta over all of that entry's members. Looking them up
    # by qname misses every such entry and reports an empty cell -- which reads
    # as "no sensitivity" rather than "asked the wrong question".
    labels = ca_obs.param_row_labels(pid.param_id_info) or list(param_names)

    local: dict[str, dict[str, float | None]] = {}
    failed: dict[str, list[str]] = {}  # parameter label -> items with no derivative
    output_names = _data_row_names(pid)
    for oname, obs_idx in zip(output_names, ca_obs.scalar_rows(pid.obs_info)):
        label = pid._observable_label(obs_idx)
        denom = y0.get(label, float("nan"))
        if features is not None:
            features[oname] = denom
        deriv_map = sens.get(label, {})
        row: dict[str, float | None] = {}
        for j, pname in enumerate(param_names):
            rng = maxs[j] - mins[j]
            # Reported under CUFLynx's own key (the entry's first member, which
            # is the slider's key) but read out under CA's label for it.
            entry_label = labels[j] if j < len(labels) else pname
            deriv = _derivative(deriv_map, entry_label, pname, oname, failed)
            row[pname] = relative_coeff(
                np.nan if deriv is None else float(deriv), nominal[j], denom, rng)
        local[oname] = row
    _log_empty_cells(failed)
    return local, output_names


def _derivative(deriv_map, entry_label, pname, row, failed):
    """d(``row``)/d(parameter) from libcuflynx's ``deriv_map``, under CA's label for the
    entry, else under the slider's key ``pname``; None when there is none or it is not
    finite. libcuflynx gives None for an FD derivative whose stepped runs failed, and NaN
    where FSA or AD gave none: that cell stays empty, and ``failed[entry_label]`` gets
    ``row`` for :func:`_log_empty_cells` (#745)."""
    deriv = deriv_map.get(entry_label)
    if deriv is None:
        deriv = deriv_map.get(pname)
    if deriv is not None and not np.isfinite(float(deriv)):
        deriv = None
    if deriv is None and (entry_label in deriv_map or pname in deriv_map):
        failed.setdefault(entry_label, []).append(row)
    return deriv


def empty_cell_lines(failed):
    """One log line per parameter in ``failed`` ({parameter: [row, ...]}) naming the rows
    whose cell for it is empty, and why (#745)."""
    return [f"Local sensitivity: no value for {param} on {', '.join(items)}: "
            "the model did not converge, or gave no finite value or derivative, "
            "for this parameter, so those cells are empty." for param, items in failed.items()]


def empty_cells(table, param_names):
    """The empty (None) cells of a ``{row: {parameter: value}}`` table, as
    ``{parameter: [row, ...]}`` in ``param_names`` order, for :func:`empty_cell_lines`."""
    failed = {}
    for pname in param_names:
        rows = [row for row, values in table.items() if pname in values and values[pname] is None]
        if rows:
            failed[pname] = rows
    return failed


def _log_empty_cells(failed):
    """Say in the run's log which cells :func:`_derivative` left empty, and why."""
    for line in empty_cell_lines(failed):
        print(line, flush=True)


def _data_row_names(pid) -> list:
    """The output name of each constant observable's row, in ``scalar_rows`` order."""
    obs = pid.obs_info
    item_labels = ca_obs.item_labels(obs)
    experiment_idxs = ca_obs.experiment_indices(obs)
    subexperiment_idxs = ca_obs.subexperiment_indices(obs)
    operations = ca_obs.operations(obs)
    return [format_output_name(item_labels[o], experiment_idxs[o], subexperiment_idxs[o],
                               operations[o])
            for o in ca_obs.scalar_rows(obs)]


def _prediction_rows(sa, pid, settings, param_names, nominal, mins, maxs,
                     features=None) -> dict:
    """The prediction features' rows (``include_prediction_items``), by row name.

    Finite differences, so call it before an AD run's sensitivities: those leave the
    simulation helper symbolic.

    Computed by libcuflynx, never here: its local SA's
    ``SensitivityAnalysis._prediction_feature_sensitivities`` -- the same call its own
    ``run_local_sensitivity`` makes, including the check that an emulator in use was
    trained with these features -- evaluated at CUFLynx's nominal point, which is the one
    thing libcuflynx's local SA does not let a caller choose (it linearises about the model
    defaults). The rows are named by data_item_name (``" [prediction]"`` on a clash) and
    normalised like the data_item rows. Empty when the option is off or this libcuflynx
    does not support it. A ``features`` dict given is filled with each row's nominal value.
    """
    from obs_data import prediction_features_option  # noqa: PLC0415 (runners/ too)

    if not prediction_features_option(settings):
        return {}
    rows_for = getattr(sa, "_prediction_feature_sensitivities", None)
    if rows_for is None:
        print("warning: this libcuflynx's local sensitivity has no prediction features; "
              "they are left out", flush=True)
        return {}
    psens, pnominal, rows = rows_for(pid, nominal, dict.fromkeys(_data_row_names(pid)))
    labels = ca_obs.param_row_labels(pid.param_id_info) or list(param_names)
    out = {}
    failed: dict[str, list[str]] = {}
    for row in rows:
        denom = float(pnominal.get(row, float("nan")))
        if features is not None:
            features[row] = denom
        deriv_map = psens.get(row, {})
        values: dict[str, float | None] = {}
        for j, pname in enumerate(param_names):
            entry_label = labels[j] if j < len(labels) else pname
            deriv = _derivative(deriv_map, entry_label, pname, row, failed)
            values[pname] = (None if deriv is None else relative_coeff(
                float(deriv), nominal[j], denom, maxs[j] - mins[j]))
        out[row] = values
    _log_empty_cells(failed)
    return out


#: Which model formats each gradient method supports **in this module**.
#:
#: Not a statement about the backends' capabilities: circulatory_autogen offers
#: AD for aadc_python too (a tape, not a CasADi graph), and calibration uses it.
#: This path builds the jacobian from CasADi SX expressions, so only
#: casadi_python works *here*. Kept beside the implementation whose limitation it
#: describes, and surfaced to the UI so the option is not offered and then
#: refused.
LOCAL_GRADIENT_SUPPORT = {
    "FD": None,  # any backend: it just runs forward simulations
    "AD": ("casadi_python",),
    "FSA": ("cellml",),
}


def local_gradient_sources(sources, model_type: str) -> list:
    """``sources`` (CA's gradient_sources) narrowed to what local SA implements.

    Unsupported entries are marked rather than dropped, so the menu still shows
    that a gradient exists for this backend and says why it is unavailable
    *here* -- dropping it silently would read as "this backend has no AD".
    """
    out = []
    for src in sources or []:
        value = str(src.get("value", "")).upper()
        allowed = LOCAL_GRADIENT_SUPPORT.get(value)
        if allowed is None or model_type in allowed:
            out.append({**src, "disabled_here": False})
            continue
        out.append({
            **src,
            "disabled_here": True,
            "reason": (
                f"local sensitivity's {value} path needs generated_model_format "
                f"{' or '.join(allowed)}; the current format is {model_type}"
            ),
        })
    return out


def compute_local_sensitivity(
    sa, settings: dict, best_vals=None, best_params=None,
    model_type: str = "cellml", engine=None, current_params=None,
) -> dict:
    """Local sensitivities ``d ln(Y)/d ln(P)`` about a nominal parameter point.

    ``sa`` is a constructed ``SensitivityAnalysis`` (built by the runner exactly
    as for the Sobol path); we drive its ``SA_manager`` evaluation machinery.
    ``best_vals`` is a fresh-calibration best-fit vector (``run_calibration_first``);
    ``best_params`` is a reused best-fit dict keyed by qname. See
    :func:`_resolve_nominal` for how the nominal point is chosen.

    **Every gradient source is computed by circulatory_autogen**, through the one
    backend-agnostic accessor ``get_observable_sensitivities`` on the ``engine``
    (a ``do_ad`` ``CVS0DParamID`` the runner builds): ``FD`` central differences,
    ``AD`` the CasADi jacobian (``casadi_python`` only), ``FSA`` Myokit CVODES
    forward sensitivities (``cellml`` + ``CVODE_myokit``). ``CVODES`` is
    accepted as a legacy alias for ``FSA``.

    CUFLynx reimplemented the FD loop and the CasADi jacobian until #210's
    follow-up. That is why it had to mirror CA's flatten/fold contract for
    grouped and modifier rows, and why CA #390 tightening that contract broke the
    AD path. What is left here is the nominal point, the normalisation and the
    labels -- the three things CA does not answer.
    """
    gradient_method = resolve_gradient_method(settings, model_type)
    if gradient_method == "AD" and model_type not in LOCAL_GRADIENT_SUPPORT["AD"]:
        raise NotImplementedError(
            "Local sensitivity's AD path is CasADi-specific -- it builds the jacobian "
            "from CasADi SX expressions -- so it needs generated_model_format "
            f"'casadi_python'; current format is {model_type!r}. Other backends' AD "
            "(AADC's tape, for instance) is a different mechanism this path does not "
            "implement, though calibration can use it. Use 'FD' here, or switch the "
            "format to casadi_python in Settings."
        )
    if gradient_method == "FSA" and model_type not in LOCAL_GRADIENT_SUPPORT["FSA"]:
        raise NotImplementedError(
            "FSA (Myokit CVODES forward sensitivities) requires generated_model_format "
            f"'cellml' with solver 'CVODE_myokit'; current format is {model_type!r}."
        )

    if engine is None:
        raise RuntimeError(
            "Local sensitivity needs a param-id engine; the runner must build one "
            "(internal error)."
        )
    # Everything comes from the param-id engine, nothing from the Sobol sampling
    # manager -- which is what CA's own run_local_sensitivity does, and the reason
    # is #216. Both objects parse the same study and each owns a simulation
    # helper; reading the study from one and the sensitivities from the other
    # realises both, so a local SA compiled the model twice. CA made
    # sobol_SA.sim_helper lazy for exactly this, and touching it here defeated
    # that. `sa` is now unused on this path.
    pid = engine.param_id
    # Modifier baselines are resolved once here, against the sim helper's
    # pristine defaults -- the same idempotent call CA's param-id and Sobol
    # paths make at setup (a no-op without modifiers). The chain rule refuses to
    # run on unresolved baselines.
    try:
        from ca_imports import ca_from  # noqa: PLC0415

        resolve_modifier_baselines = ca_from(
            "parsers.PrimitiveParsers", "resolve_modifier_baselines")
        resolve_modifier_baselines(pid.param_id_info, pid.sim_helper)
    except ImportError:  # a CA predating modifiers has none to resolve
        pass
    param_names = ca_obs.param_row_keys(pid.param_id_info)
    mins_raw, maxs_raw = ca_obs.param_bounds(pid.param_id_info)
    mins = np.asarray(mins_raw, dtype=float)
    maxs = np.asarray(maxs_raw, dtype=float)
    nominal, nominal_source = _resolve_nominal(
        pid, param_names, mins, maxs, settings, best_vals, best_params, current_params
    )
    h = float(settings.get("rel_step", 0.01))
    if gradient_method == "AD":
        _check_ad_operations()
    # "Include prediction items": libcuflynx's own local SA supplies the extra rows
    # (always FD), at *this* nominal point -- see _prediction_rows.
    features: dict[str, float] = {}  # each row's nominal value Y
    prediction_rows = _prediction_rows(
        sa, pid, settings, param_names, nominal, mins, maxs, features=features)
    # The output names are CA's. It answers for the scalar (const) observables
    # only, and a series row has no local sensitivity to report -- listing one
    # with an empty cell reads as "no sensitivity" rather than "not a question
    # this can answer".
    local, output_names = _ca_local_sensitivity(
        pid, param_names, nominal, mins, maxs,
        gradient_method=gradient_method, rel_step=h, features=features,
    )
    local.update(prediction_rows)
    output_names += prediction_rows

    source = {
        "AD": "AD jacobian",
        "FSA": "Myokit CVODES forward sensitivities",
    }.get(gradient_method, f"finite difference, rel_step={h}")
    print(
        f"Local sensitivity ({source}, nominal={nominal_source}): "
        f"{len(param_names)} params x {len(output_names)} outputs",
        flush=True,
    )

    return {
        "indices": {"local": local},
        "param_names": param_names,
        "output_names": output_names,
        # The rows that are prediction features (include_prediction_items), by name.
        "prediction_outputs": list(prediction_rows),
        "method": "local",
        "gradient_method": gradient_method,
        "nominal": nominal.tolist(),
        "nominal_source": nominal_source,
        # each row's nominal value, for libcuflynx's unsigned relative file
        "nominal_features": features,
    }
