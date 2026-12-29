"""Standalone UQ runner — spawned as a subprocess by the API.

Runs uncertainty quantification on a CellML model and persists the posterior
*samples* it settled on (``uq_posterior_samples.npy``); the manager bins them into
the per-parameter distributions the UQ panel plots (#210). Two methods:

- ``mcmc``    — emcee sampling (circulatory_autogen ``CVS0DParamID(mcmc_instead=True)``).
- ``laplace`` — Gaussian approx around the best fit (``IdentifiabilityAnalysis``).

Both need a best-fit point. With ``run_calibration_first`` the runner does its own
GA calibration; otherwise the API passes the reused best fit as ``config["best_params"]``
(qname -> value) from the latest completed calibration.

Usage:  python -u uq_runner.py <config.json>
"""

from __future__ import annotations

import json
import os
import sys
import traceback
from pathlib import Path

import ca_obs
import emulator_config
from ca_imports import ensure_ca_path
from solver_info_defaults import with_declared_step_defaults
from obs_data import data_items_of, with_ca_obs_path
from optimiser_budget import default_method

# Headless matplotlib for any plots circulatory_autogen produces server-side.
os.environ.setdefault("MPLBACKEND", "Agg")

# Markers the API watches for in stdout.
DONE_MARKER = "__UQ_DONE__"
FAIL_MARKER = "__UQ_FAILED__"
#: Prefix for the one line of run metadata no file holds: which method ran. The
#: posterior itself is read from the samples on disk (#210).
META_MARKER = "__UQ_META__ "

# CUFLynx-level / calibration settings that must NOT be forwarded into CA's
# UQ_options (the rest are the CA UQ option values the UI collected).
# config_outputs_dir is attached to every run by the UI (App.vue) alongside
# python_path; cost_convergence is NOT reserved here because for MCMC it is a
# genuine UQ_options value (_uq_options sets it explicitly).
_UQ_RESERVED = {
    "method", "run_calibration_first", "num_cores", "dt", "DEBUG", "solver",
    "solver_info", "python_path", "sim_time", "pre_time", "generated_model_format",
    "param_id_method", "num_calls_to_function", "max_patience", "gradient_method",
    "config_outputs_dir",
    # CA's ia_options for the laplace method (ANALYSIS_OPTIONS['identifiability_analysis']).
    "ia_options",
}

LAPLACE_SAMPLES = 100000


def _optimiser_options(settings: dict, seed=None) -> dict:
    """optimiser_options for the ``run_calibration_first`` best-fit search, which the
    identifiability analysis's profile re-calibrations take too. An empty budget is one
    GA population (``optimiser_budget``), the smallest CA's GA runs. A global random
    ``seed`` lands under ``optimiser_options['seed']`` (the multi-start start sampler
    key); ``None`` omits it."""
    from optimiser_budget import default_num_calls  # noqa: E402 (shipped into runners/ too)

    method = settings.get("param_id_method") or default_method()
    num_calls = settings.get("num_calls_to_function")
    if num_calls is None or (isinstance(num_calls, str) and not num_calls.strip()):
        num_calls = default_num_calls(method, debug=bool(settings.get("DEBUG", False)))
    opts = {
        "num_calls_to_function": int(num_calls),
        "cost_convergence": float(settings.get("cost_convergence") or 0.001),
        "max_patience": int(settings.get("max_patience") or 10),
        "cost_type": settings.get("cost_type", "gaussian_MLE"),
    }
    if seed is not None:
        opts["seed"] = int(seed)
    return opts


def _uq_options(settings: dict, seed=None) -> dict:
    """CA ``UQ_options`` from the UI settings. Any additional CA UQ option the UI
    collected from CA's ANALYSIS_OPTIONS schema is forwarded (forward-compatible).
    A global random ``seed`` is forwarded under ``UQ_options['seed']``; ``None``
    omits it."""
    opts = {
        "num_steps": int(settings.get("num_steps") or 1000),
        "num_walkers": int(settings.get("num_walkers") or 64),
        "cost_convergence": float(settings.get("cost_convergence", 0.001)),
        "cost_type": settings.get("cost_type", "gaussian_MLE"),
    }
    for k, v in settings.items():
        if k not in _UQ_RESERVED and k not in opts and v is not None:
            opts[k] = v
    if seed is not None:
        opts["seed"] = int(seed)
    return opts


#: The one CA-path rule, from the module that ships into ``runners/`` beside this
#: script. Four runners each carried a copy that inserted only ``src`` -- but CA
#: #431 removed CA's own ``sys.path`` surgery, so a bare-name CA import (
#: ``operation_funcs``, which every AD local-sensitivity run reaches through
#: ``local_sensitivity._check_ad_operations``) no longer resolves from ``src``
#: alone; ``ca_imports.ca_paths()`` adds the three further entries that make it
#: work. The copies also guessed ``<runner>/../../../circulatory_autogen/src``
#: when nothing was configured, which inside the bundle names a directory two
#: levels above it that has never existed.
_ensure_ca_on_path = ensure_ca_path


def _solver_info(config: dict, settings: dict) -> dict:
    """Solver_info for the chosen backend: the config's solver_info (set in the
    Settings popup) with the solver name + CVODE step defaults filled in."""
    si = dict(config.get("solver_info") or {})
    si.setdefault("solver", config.get("solver") or settings.get("solver", "CVODE_myokit"))
    # The solver's own step defaults first, so CVODE's 1e-4 cap only reaches solvers
    # that list it (see solver_info_defaults and CA's solver_info_fields).
    si = with_declared_step_defaults(si["solver"], si)
    if "MaximumStep" in ca_obs.solver_info_keys(si["solver"]):
        si.setdefault("MaximumStep", settings.get("MaximumStep", 0.0001))
    # No MaximumNumberOfSteps default: CA fills its own for the backends that use it.
    return si


def _mle_obs_path(config, cost_type: str) -> str:
    """Write a copy of the obs_data with every data_item's ``cost_type`` set to an
    MLE cost. MCMC / Laplace require ``ln L = -cost``, and the per-observable cost
    is read from the data_items at construction (defaults to MSE otherwise).
    The items are edited in place and the whole document written back.
    """
    obs = json.loads(Path(config["obs_path"]).read_text())
    for item in data_items_of(obs):
        if isinstance(item, dict):
            item["cost_type"] = cost_type
    # An input of the run, so it is stored with the working dir's inputs as a version of
    # its own.
    import working_dir  # noqa: E402 (shipped into runners/ too)

    return str(working_dir.store(config["output_dir"], "obs_data",
                                 json.dumps(obs).encode("utf-8"), "uq_obs_data.json"))


#: CA's ia_options method whose result is a Gaussian posterior.
LAPLACE = "Laplace"


def _ia_options(settings: dict) -> dict:
    """CA's ``ia_options`` from the UI settings: ``settings['ia_options']`` (built
    from CA's descriptors) without blanks, defaulting the method to Laplace."""
    opts = {k: v for k, v in (settings.get("ia_options") or {}).items()
            if v is not None and v != ""}
    opts.setdefault("method", LAPLACE)
    return opts


def _make_param_id(config, settings, obs_path, *, mcmc, options_key, options):
    """Construct a CVS0DParamID (no run). ``options_key`` is 'optimiser_options' or
    'UQ_options'; ``mcmc`` toggles mcmc_instead."""
    from ca_imports import ca_from  # noqa: E402 (shipped into runners/ too)

    CVS0DParamID = ca_from("param_id.paramID", "CVS0DParamID")

    kwargs = dict(
        model_path=config["model_path"],
        model_type=config.get("model_type", "cellml"),
        param_id_method=settings.get("param_id_method") or default_method(),
        mcmc_instead=mcmc,
        file_name_prefix=config.get("file_prefix", "model"),
        params_for_id_path=config["params_path"],
        param_id_obs_path=obs_path,
        sim_time=float(settings.get("sim_time", 2.0)),
        pre_time=float(settings.get("pre_time", 0.0)),
        dt=float(settings.get("dt", 0.01)),
        solver_info=_solver_info(config, settings),
        DEBUG=bool(settings.get("DEBUG", False)),
        param_id_output_dir=config["output_dir"],
        resources_dir=os.path.dirname(config["params_path"]),
        # CUFLynx-authored operation/cost funcs loaded from external files (CA #303).
        operation_funcs_external_path=config.get("operation_funcs_external_path"),
        cost_funcs_external_path=config.get("cost_funcs_external_path"),
        # On the trained emulator when the user asked for it, so a posterior is
        # sampled from the same forward model the calibration used (CA #333).
        **emulator_config.engine_kwargs(config),
    )
    kwargs[options_key] = options
    return CVS0DParamID(**kwargs)


def _flat_param_names(param_id):
    """Representative qname per parameter group (first of each list), matching the
    column order of best-fit vectors / samples."""
    return [grp[0] if isinstance(grp, (list, tuple)) else grp for grp in param_id.get_param_names()]


def _best_from_reuse(param_id, best_params: dict):
    import numpy as np

    return np.array(
        [float(best_params[name]) for name in _flat_param_names(param_id)], dtype=float
    )


def _laplace_samples(mean, covariance, qnames):
    """Draws ``(LAPLACE_SAMPLES, P)`` from the Laplace approximation.

    A parameter whose variance is not a positive finite number is not identified (CA gives
    NaN for its row and column): its column is NaN, and the others are drawn from their own
    block of the covariance. Raises when no parameter is identified.
    """
    import numpy as np

    mean = np.asarray(mean, dtype=float)
    covariance = np.atleast_2d(np.asarray(covariance, dtype=float))
    variances = np.diag(covariance)
    identified = np.isfinite(variances) & (variances > 0)
    left_out = [name for name, ok in zip(qnames, identified) if not ok]
    if not identified.any():
        raise RuntimeError(
            "the Laplace approximation does not identify any parameter "
            f"({', '.join(left_out)}), so there is no posterior to sample. Fix some of the "
            "parameters, add data that depends on them, or use MCMC.")
    if left_out:
        print(f"WARNING: not identified by the Laplace approximation: {', '.join(left_out)}. "
              "They have no standard deviation; only the other parameters are sampled.",
              flush=True)
    flat = np.full((LAPLACE_SAMPLES, mean.size), np.nan)
    flat[:, identified] = np.random.multivariate_normal(
        mean[identified], covariance[np.ix_(identified, identified)], size=LAPLACE_SAMPLES)
    return flat


def _predictive_draws(flat, best, qnames):
    """``flat`` with each parameter that has no samples held at its best fit, and the names
    of those parameters."""
    import numpy as np

    held = np.isnan(flat).all(axis=0)
    if not held.any():
        return flat, []
    names = [name for name, h in zip(qnames, held) if h]
    print(f"Posterior predictive: {', '.join(names)} held at the best fit (not identified), so the "
          "check leaves out their uncertainty.", flush=True)
    return np.where(held, best, flat), names


def run(config: dict) -> dict:
    _ensure_ca_on_path()
    config = with_ca_obs_path(config)
    import numpy as np

    from ca_imports import ca_from, ca_import  # noqa: E402 (shipped into runners/ too)

    pid = ca_import("param_id.paramID")
    ensure_mle_cost_type_for_bayesian_inner = ca_from(
        "param_id.paramID", "ensure_mle_cost_type_for_bayesian_inner")
    IdentifiabilityAnalysis = ca_from(
        "identifiabilty_analysis.identifiabilityAnalysis", "IdentifiabilityAnalysis")

    settings = config.get("settings", {})
    method = settings.get("method", "mcmc")
    output_dir = config["output_dir"]
    os.makedirs(output_dir, exist_ok=True)

    # Global random seed (Settings popup). When set, seed numpy's legacy global RNG
    # so the MCMC walker initialisation / Laplace sampling (which draw from np.random
    # directly) and any emcee sampling are repeatable, and forward it into CA's
    # option dicts. None => leave every random process non-deterministic.
    seed = config.get("seed")
    if seed is not None:
        np.random.seed(int(seed))
    optimiser_options = _optimiser_options(settings, seed)
    uq_options = _uq_options(settings, seed)
    # Minimal inp_data_dict so ensure_mle_cost_type_for_bayesian_inner can pick the
    # MLE cost from our option dicts (required for ln L = -cost in MCMC / Laplace).
    inp = {
        "DEBUG": bool(settings.get("DEBUG", False)),
        "optimiser_options": optimiser_options,
        "UQ_options": uq_options,
    }

    run_calib = bool(settings.get("run_calibration_first", False))
    reuse_best = config.get("best_params")
    obs_path = _mle_obs_path(config, settings.get("cost_type", "gaussian_MLE"))

    print(
        f"Starting {method} UQ "
        f"({'fresh calibration' if run_calib else 'reusing calibration best fit'})",
        flush=True,
    )

    # ---- best-fit point ----------------------------------------------------
    ga = None
    if run_calib:
        ga = _make_param_id(
            config, settings, obs_path, mcmc=False, options_key="optimiser_options",
            options=optimiser_options,
        )
        ga.run()
        best = np.asarray(ga.get_best_param_vals(), dtype=float)
    elif not reuse_best:
        raise RuntimeError("no best_params supplied and run_calibration_first is false")

    # ---- run the chosen method --------------------------------------------
    if method == "mcmc":
        # Reuse the calibration engine when one was just built: CA's run_UQ
        # promotes it in place (MCMC.from_param_id), so the model
        # compiled for the GA is the one UQ samples with.
        mcmc = ga if run_calib else _make_param_id(
            config, settings, obs_path, mcmc=True, options_key="UQ_options",
            options=uq_options,
        )
        best = best if run_calib else _best_from_reuse(mcmc, reuse_best)
        mcmc.set_best_param_vals(best)
        ensure_mle_cost_type_for_bayesian_inner(pid.mcmc_object, inp)
        mcmc.run_UQ(uq_options)
        rank = getattr(mcmc, "rank", 0)
        if rank != 0:
            return {"rank": rank}
        flat = mcmc.get_mcmc_samples()[0]
        qnames = _flat_param_names(mcmc)
        engine = mcmc
    elif method == "laplace":
        cvs = ga or _make_param_id(
            config, settings, obs_path, mcmc=False, options_key="optimiser_options",
            options=optimiser_options,
        )
        best = best if run_calib else _best_from_reuse(cvs, reuse_best)
        ia = IdentifiabilityAnalysis(
            config["model_path"], config.get("model_type", "cellml"), config.get("file_prefix", "model"),
            param_id_output_dir=output_dir,
            resources_dir=os.path.dirname(config["params_path"]),
            param_id=cvs.param_id,
        )
        ia.set_best_param_vals(best)
        ensure_mle_cost_type_for_bayesian_inner(cvs.param_id, inp)
        ia_opts = _ia_options(settings)
        ia.run(ia_opts)
        rank = getattr(ia, "rank", 0)
        if rank != 0:
            return {"rank": rank}
        if ia_opts["method"] != LAPLACE:
            # Profile likelihood: CA wrote the profiles under output_dir, and they
            # are the result; there is no posterior to sample.
            print(META_MARKER + json.dumps(
                {"method": method, "ia_method": ia_opts["method"]}), flush=True)
            return {"rank": 0, "method": method}
        # CA renamed the misspelt `mean_Lapalace` -> `mean_Laplace`; read the
        # corrected name but fall back to the old one so we work against any CA.
        laplace_mean = getattr(ia, "mean_Laplace", None)
        if laplace_mean is None:
            laplace_mean = ia.mean_Lapalace
        qnames = _flat_param_names(cvs)
        flat = _laplace_samples(laplace_mean, ia.covariance_matrix_Laplace, qnames)
        engine = cvs
    else:
        raise RuntimeError(f"unknown UQ method: {method!r}")

    # The samples *are* the result, so they are what is persisted -- numeric, in
    # CA's own .npy idiom, rather than a CUFLynx-shaped results.json (#210). The
    # manager summarises them into histograms from there, with the same bin count.
    import ca_run_history  # noqa: E402 (CA output formats live in one place)

    laplace = method == "laplace"
    ca_run_history.write_uq_samples(output_dir, np.asarray(flat), qnames,
                                    best=laplace_mean if laplace else None, method=method)

    # A Laplace approximation has no chain: its check draws from the samples above and is
    # saved beside them, in output_dir, which the meta line names for the manager.
    check = {}
    if laplace and settings.get("posterior_predictive", True):
        draws, held = _predictive_draws(flat, laplace_mean, qnames)
        check = {"samples": draws, "output_dir": output_dir}
    coverage = _posterior_predictive(settings, engine, **check)
    meta = {"method": method}
    if laplace and coverage is not None:
        meta["predictive_dir"] = output_dir
        ca_run_history.write_predictive_held(output_dir, held)
    print(META_MARKER + json.dumps(meta), flush=True)
    result = {"rank": 0, "method": method,
              "params": ca_run_history.uq_distributions(output_dir)}
    if coverage is not None:
        result["coverage"] = coverage
    return result


def _posterior_predictive(settings, engine, samples=None, output_dir=None):
    """Push posterior draws back through the model and report coverage.

    A chain says what the parameters could be; it does not say whether the model
    at those parameters reproduces what was measured. Run here rather than left
    to the user because the engine is already built and the chain is already on
    disk -- the check costs one sweep and answers the question the chain cannot.

    ``samples`` (with ``output_dir``, where the check is saved) are the draws of a
    posterior with no chain (Laplace); without them CA reads the MCMC chain from, and
    saves the check into, the MCMC run's own directory. An MCMC engine built without a
    calibration has no ``param_id``; CA's check evaluates it through ``engine_of``.

    Returns None, quietly, when the engine predates the check or the user turned
    it off. A UQ run that produced a posterior has not failed because it could
    not also score it.
    """
    if not settings.get("posterior_predictive", True):
        return None

    # Imported here for the same reason every other CA import in this file is:
    # the runner is shipped into runners/ and resolves CA at call time.
    from ca_imports import CaImportError, ca_from  # noqa: PLC0415

    try:
        run_check = ca_from(
            "param_id.posterior_predictive", "posterior_predictive")
    except CaImportError:
        print("This circulatory_autogen has no posterior predictive check; "
              "skipping coverage.", flush=True)
        return None

    num_samples = int(settings.get("posterior_predictive_samples", 100))
    print(f"Posterior predictive: {num_samples} draws through the model",
          flush=True)
    try:
        if samples is None:
            # No output_dir: CA reads the chain from, and saves the check into, the MCMC
            # run's own directory.
            result = run_check(client=engine, num_samples=num_samples, save=True)
        else:
            result = run_check(client=engine, num_samples=num_samples, save=True,
                               samples=samples, output_dir=output_dir)
    except Exception as exc:  # noqa: BLE001 - the posterior is still the result
        print(f"WARNING: posterior predictive check failed: {exc}", flush=True)
        return None

    print(result.summary(), flush=True)
    return {
        "coverage": result.coverage,
        "num_samples": int(result.predictions.shape[0]),
        "used_emulator": bool(result.used_emulator),
        "samples_that_failed_to_simulate": int(result.failures),
    }


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(f"{FAIL_MARKER} usage: uq_runner.py <config.json>", flush=True)
        return 2
    config = json.loads(Path(argv[1]).read_text())
    try:
        result = run(config)
    except Exception as exc:  # surface to the captured stdout for the UI
        print(f"{FAIL_MARKER} {exc}", flush=True)
        traceback.print_exc()
        _abort_mpi()
        return 1
    if result.get("rank", 0) == 0:
        print(DONE_MARKER, flush=True)
    return 0


def _abort_mpi() -> None:
    """Abort all MPI ranks so a failure on one rank doesn't hang the others."""
    try:
        from mpi4py import MPI

        if MPI.COMM_WORLD.Get_size() > 1:
            MPI.COMM_WORLD.Abort(1)
    except Exception:
        pass


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
