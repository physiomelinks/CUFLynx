"""Simulation engine: a thin, cached wrapper over circulatory_autogen.

All Myokit/circulatory_autogen imports are *lazy* — they only happen the first
time a real simulation runs.  This keeps the parsing/upload endpoints (and the
whole unit-test tier) importable without the simulation stack.

Tests inject fakes by replacing :pyattr:`SimulationEngine.helper_factory` /
:pyattr:`SimulationEngine.runner_factory` on the module-level :data:`engine`
singleton (see ``tests/conftest.py``); no Myokit required for the unit tier.
"""

from __future__ import annotations

import contextlib
import functools
import io
import json
import math
import os
import subprocess
import sys
import threading
import warnings as _warnings
from collections import OrderedDict
from pathlib import Path

import ca_imports
import solver_yield
from ca_imports import ca_from
from compiler_check import compiler_hint
from runtime_paths import is_frozen, solver_build_cache_dir
from solver_info_defaults import with_declared_step_defaults


#: How many compiled models the live tier keeps (helpers and protocol runners, each). A
#: large module-array model costs ~60 MB compiled, and every workflow tab is its own model.
MAX_CACHED_MODELS = 8


class _ModelLRU(OrderedDict):
    """A dict of compiled models that keeps the ``max_size`` used last: ``get`` marks a
    model used, and adding one past the cap drops the oldest and calls ``on_evict(key)``."""

    def __init__(self, max_size: int = MAX_CACHED_MODELS, on_evict=None):
        super().__init__()
        self.max_size = max_size
        self.on_evict = on_evict

    def get(self, key, default=None):
        if key in self:
            self.move_to_end(key)
            return self[key]
        return default

    def __setitem__(self, key, value):
        super().__setitem__(key, value)
        self.move_to_end(key)
        while len(self) > self.max_size:
            old, _ = self.popitem(last=False)
            if self.on_evict is not None:
                self.on_evict(old)


DEFAULT_DT = 0.01
DEFAULT_MODEL_TYPE = "cellml"
DEFAULT_SOLVER = "CVODE_myokit"

#: CA's model_type for a user-written solver class (``solver='external'``). It is
#: named here rather than spelled out at each site because it is the one format
#: whose *model file is the user's own program*, which is what every special case
#: below is really about.
EXTERNAL_MODEL_TYPE = "external_python"


def default_solver_info(solver: str = DEFAULT_SOLVER) -> dict:
    """The starting ``solver_info`` for ``solver``, read from CA's schema (#200).

    This used to be the literal ``{"MaximumStep": 0.001}``. That was a partial copy
    of CA's defaults, and it went stale exactly the way a copy does: CA declares
    rtol/atol = 1e-8 for the CVODE family, CUFLynx seeded neither, so the Settings
    popup's Rel./Abs. tol boxes came up empty and the run quietly used Myokit's own
    looser tolerance instead of the one the form claimed to be showing.

    Imported lazily because :mod:`solver_options` imports *this* module, and because
    reading the schema imports CA — neither belongs in a bare ``import engine``.
    """
    from solver_options import default_solver_info as _from_ca  # noqa: PLC0415

    return _from_ca(solver)


class SimulationError(RuntimeError):
    """Raised when the underlying solver fails (maps to HTTP 500)."""


class LiveRunStopped(RuntimeError):
    """A live run stopped on purpose (maps to HTTP 409): ``reason`` is
    ``"superseded"`` (a newer live run took the worker) or ``"cancelled"``."""

    def __init__(self, reason: str):
        super().__init__(f"the live run was {reason}")
        self.reason = reason


def _stop_reporter(stop: threading.Event, inner=None):
    """A Myokit progress reporter that ends the run once ``stop`` is set, passing each call
    on to ``inner`` (a reporter the run was given, such as :mod:`solver_yield`'s pause)."""
    import myokit  # noqa: PLC0415 - only a Myokit run gets here

    class _Stop(myokit.ProgressReporter):
        def enter(self, msg=None):
            if inner is not None:
                inner.enter(msg)

        def exit(self):
            if inner is not None:
                inner.exit()

        def update(self, progress):
            return not stop.is_set() and (inner is None or inner.update(progress))

    return _Stop()


# The stop event of the live request this thread is running (see Engine._live_run).
_thread_live_stop = threading.local()


def _hook_stop(sim_class) -> None:
    """Give ``sim_class``'s ``run`` and ``pre`` a stop reporter while the calling thread runs
    a live request, around any reporter the call names by keyword (:mod:`solver_yield`'s
    pause, when it was laid over first). On the class, because libcuflynx rebuilds a helper's
    simulation part way through a run when a traced input is bound; no other thread or call is
    affected."""
    if sim_class.__dict__.get("_cuflynx_stop_hook"):
        return
    for name in ("run", "pre"):
        original = getattr(sim_class, name)

        @functools.wraps(original)
        def hooked(self, *args, _original=original, _position=solver_yield.PROGRESS_POSITIONS[name],
                   **kwargs):
            stop = getattr(_thread_live_stop, "event", None)
            if stop is not None and len(args) <= _position:
                kwargs["progress"] = _stop_reporter(stop, kwargs.get("progress"))
            return _original(self, *args, **kwargs)

        setattr(sim_class, name, hooked)
    sim_class._cuflynx_stop_hook = True


class _LiveRequest:
    """A page's live run, from the request's arrival until it returns: ``stop`` is set to
    stop it, ``solving`` once it has started to solve, and ``unstoppable`` while it solves in
    a way that cannot be stopped. ``run`` is the page's own number for it."""

    def __init__(self, page: str | None, run: int | None = None):
        self.page = page
        self.run = run
        self.stop = threading.Event()
        self.solving = False
        self.unstoppable = False


def _registers_live_request(method):
    """Turn a run method's ``live``/``page``/``run`` arguments into a registered ``req``
    (:class:`_LiveRequest`, or None for a run that is not live) for the whole call, waiting
    on locks and building the model included, so :meth:`Engine.cancel_live` reaches it."""

    @functools.wraps(method)
    def wrapper(self, *args, live: bool = False, page: str | None = None,
                run: int | None = None, **kwargs):
        if not live:
            return method(self, *args, req=None, **kwargs)
        req = _LiveRequest(page, run)
        with self._live_lock:
            self._live_requests.append(req)
        try:
            return method(self, *args, req=req, **kwargs)
        finally:
            with self._live_lock:
                self._live_requests.remove(req)

    return wrapper


# ---------------------------------------------------------------------------
# Divergence (issue #175)
# ---------------------------------------------------------------------------
# A solver that diverges does not always raise or return False. AADC's rk4 on a
# stiff model walks off to 1e138 and then to NaN, and the helper hands the NaNs
# back as an ordinary result: the API answered 200 with 1998 of 2001 samples
# serialised as JSON null, and the user got an empty plot and no reason for it.
# Whether a run produced numbers is something we can check ourselves, so we do.


def nonfinite_counts(outputs: dict) -> dict:
    """``{variable: (nonfinite, total)}`` for every series with a bad sample."""
    counts = {}
    for name, series in (outputs or {}).items():
        total = len(series or [])
        if not total:
            continue
        bad = sum(1 for v in series if v is None or not math.isfinite(v))
        if bad:
            counts[name] = (bad, total)
    return counts


def divergence_report(outputs: dict) -> tuple:
    """``(fatal, message)`` for a run's outputs; ``(False, "")`` when all finite.

    Fatal only when *nothing* finite came back: a run that diverges partway
    still shows the user where it went wrong, and truncating it for them would
    hide that. A wholly non-finite result has nothing to show and must not be
    reported as a success.
    """
    counts = nonfinite_counts(outputs)
    if not counts:
        return False, ""
    named = sorted(outputs or {})
    total_all = sum(len(outputs[n] or []) for n in named)
    bad_all = sum(bad for bad, _ in counts.values())
    every_series = len(counts) == len([n for n in named if outputs[n]])
    if every_series and bad_all == total_all:
        return True, (
            f"the solver returned no finite values — all {total_all} samples of every "
            f"output are NaN or infinite, so the integration diverged"
        )
    worst = ", ".join(
        f"{name} ({bad} of {total})" for name, (bad, total) in sorted(counts.items())[:4]
    )
    more = "" if len(counts) <= 4 else f", and {len(counts) - 4} more"
    return False, (
        f"The solver returned NaN or infinite values: {worst}{more}. "
        "The integration diverged partway; the plotted trace is incomplete."
    )


def _series_of(result: dict) -> dict:
    """Every series a run produced, whether it was a single run or a protocol.

    A protocol run keeps its outputs per experiment; a diverged experiment is
    just as unplottable as a diverged single run, so both are checked.
    """
    if result.get("outputs") is not None:
        return result.get("outputs") or {}
    series = {}
    for idx, exp in enumerate(result.get("experiments") or []):
        for name, values in (exp.get("outputs") or {}).items():
            series[f"{name} (experiment {idx + 1})"] = values
    return series


# The warning categories a solver uses to say something about the run: CA's
# stiffness check (UserWarning) and numpy's overflow/invalid-value notices
# (RuntimeWarning), which are the first sign of a diverging integration.
#
# Deliberately not every category. A blanket simplefilter("always") also
# un-ignores DeprecationWarning and ResourceWarning, which are ignored by default
# for good reason -- an unclosed-file notice from a dependency would land in the
# user's plot banner next to the reason their model is wrong.
SOLVER_WARNING_CATEGORIES = (UserWarning, RuntimeWarning)


def _force_solver_warnings() -> None:
    """Show solver warnings whatever filters the environment installed.

    Filters are ambient state: CA sets its own, and the app can be started under
    PYTHONWARNINGS=ignore. Neither should decide whether the user can be told
    that their trace is wrong.
    """
    for category in SOLVER_WARNING_CATEGORIES:
        _warnings.simplefilter("always", category)


def _warning_texts(caught) -> list:
    """The distinct warning messages from one run, in the order raised.

    Duplicated as ``sim_worker_runner._warning_texts`` — that file is executed by
    an external interpreter and cannot import this one. Keep the two in step.
    """
    texts: list[str] = []
    for entry in caught or []:
        # By category, not by filter. Which warnings are *raised* depends on
        # ambient state (pytest shows deprecations, a plain run does not), and
        # what the user is shown must not.
        category = getattr(entry, "category", None)
        if not (isinstance(category, type) and issubclass(category, SOLVER_WARNING_CATEGORIES)):
            continue
        text = " ".join(str(entry.message).split())
        if text and text not in texts:
            texts.append(text)
    return texts


# ---------------------------------------------------------------------------
# Sub-experiments (issue #181, second half)
#
# An obs_data data_item names both an experiment *and* a subexperiment, and CA
# scores it against that subexperiment's own trace -- it indexes a flat list
# built as sum(num_sub_per_exp[:exp]) + sub. CUFLynx returned one trace per
# experiment, with the subexperiments concatenated, so every item past the first
# subexperiment was scored against the wrong segment. On SN_simple that put a
# spike-frequency observable expecting 4.0 against the 0.0-spiking segment.
#
# The per-subexperiment results come from CA's own ProtocolExecutor, exactly as
# paramID gets them. Only the *join* is ported, for the plot payload, which
# still shows one trace per experiment.
# ---------------------------------------------------------------------------
def _sub_counts(protocol_info: dict) -> list:
    """num_sub_per_exp, defaulted the way CA defaults it."""
    sim_times = protocol_info.get("sim_times") or []
    n_exp = protocol_info.get("num_experiments") or len(sim_times)
    return protocol_info.get("num_sub_per_exp") or [
        len(sim_times[i]) if i < len(sim_times) else 1 for i in range(n_exp)
    ]


def _subexperiment_outputs(results_by_sub, protocol_info, outputs, key_for, var2idx, time_by_sub=None):
    """``[{experiment_idx, subexperiment_idx, outputs}]`` in CA's flat order."""
    subs = []
    # `time` is an operand of every windowed or peak-timing observable. CA gets
    # it per segment from the helper like any other variable, so it is resolved
    # here the same way -- taking the whole run's time vector instead (which is
    # what the per-experiment payload does) would hand a segment the wrong clock.
    subs = []
    for exp_idx, n_sub in enumerate(_sub_counts(protocol_info)):
        for sub_idx in range(n_sub):
            res = results_by_sub.get((exp_idx, sub_idx))
            values: dict = {}
            for var in outputs:
                key = key_for.get(var)
                if key is None or res is None:
                    continue
                idx = var2idx[key]
                if idx >= len(res):
                    continue
                series = res[idx]
                # A constant subexperiment result is a scalar; the cost's
                # operations expect a series either way.
                values[var] = (
                    [float(v) for v in series]
                    if hasattr(series, "__len__")
                    else [float(series)]
                )
            t_seg = (time_by_sub or {}).get((exp_idx, sub_idx))
            if t_seg is not None and len(t_seg):
                # get_results returns one entry per requested variable; ravel
                # because a helper may hand back a column rather than a row.
                import numpy as _np  # noqa: PLC0415

                values["time"] = [float(v) for v in _np.asarray(t_seg[0]).ravel()]
            subs.append(
                {
                    "experiment_idx": exp_idx,
                    "subexperiment_idx": sub_idx,
                    "outputs": values,
                }
            )
    return subs


def bind_protocol(runner, protocol_info):
    """Bind the protocol onto the helper, then re-read the variable order.

    Binding `pace` rebuilds the simulation, and the rebuilt model has one more
    variable, so every result row shifts: `soma_SN/V` read back as its neighbour
    `E_Na`, 145 mV out. `ProtocolRunner.run_protocols` refreshes `variable_names`
    for exactly this reason -- calling the executor directly means doing it here.
    `_applied_protocol_info` is CA's own marker, set so a later `run_protocols`
    on this runner does not rebuild the simulation again to bind what is bound.
    """
    helper = getattr(runner, "sim_helper", None)
    if helper is None or not hasattr(helper, "set_protocol_info"):
        return
    helper.set_protocol_info(protocol_info)
    runner._applied_protocol_info = protocol_info
    runner.variable_names = helper.get_all_variable_names()


def _unlogged_outputs(var2idx, outputs):
    """Requested outputs the run does not log, to be read through the helper instead.

    Myokit logs no variable that depends on constants only -- a steady-state feature such as
    `Hb/S_eq` computed from each sub-experiment's params_to_change. CA's `get_results`
    evaluates one, which is how a calibration scores it; the live run asks for it the same way.
    """
    return [v for v in outputs if v != "time" and _resolve_output_key(var2idx, v) is None]


def _evaluated_outputs(extra_by_sub, protocol_info, names, dt):
    """The `names` read per sub-experiment after `time` (see :func:`_run_protocol_by_sub`).

    Returns ``(by_sub, by_exp)``: ``{(e, s): {name: series}}``, a constant spread over its
    segment's recorded samples, and one ``{name: series}`` per experiment, its segments joined
    by libcuflynx's ``join_segments``, as :func:`join_subexperiments` joins the logged traces.
    """
    import numpy as np  # noqa: PLC0415 - only on the simulation path

    join_segments = ca_from("protocol_runners.predictions", "join_segments")
    sim_times = protocol_info.get("sim_times") or []
    by_sub = {}
    by_exp = []
    for exp_idx, n_sub in enumerate(_sub_counts(protocol_info)):
        for sub_idx in range(n_sub):
            row = (extra_by_sub or {}).get((exp_idx, sub_idx))
            if not row or len(row) < len(names) + 1:
                continue
            n = np.asarray(row[0], dtype=float).ravel().size
            values = {}
            for name, entry in zip(names, row[1:]):
                series = np.asarray(entry, dtype=float).ravel()
                values[name] = [float(v) for v in (np.full(n, series[0]) if series.size == 1 else series)]
            by_sub[(exp_idx, sub_idx)] = values
        segments = [[by_sub[(exp_idx, s)][name] for name in names] if (exp_idx, s) in by_sub else None
                    for s in range(n_sub)]
        joined = join_segments(segments, sim_times[exp_idx], dt) if exp_idx < len(sim_times) else None
        by_exp.append({name: [float(v) for v in series] for name, series in zip(names, joined or [])})
    return by_sub, by_exp


def _merge_evaluated(experiments, subexperiments, extra_by_sub, protocol_info, names, dt):
    """Add the `names` read through the helper to a protocol run's two payloads.

    A joined trace whose length is not the experiment's clock is left out rather than drawn
    against the wrong times.
    """
    if not names or not extra_by_sub:
        return
    by_sub, by_exp = _evaluated_outputs(extra_by_sub, protocol_info, names, dt)
    for exp, values in zip(experiments, by_exp):
        for name, series in values.items():
            if len(series) == len(exp["time"]):
                exp["outputs"][name] = series
    for sub in subexperiments:
        sub["outputs"].update(by_sub.get((sub["experiment_idx"], sub["subexperiment_idx"]), {}))


def _run_protocol_by_sub(runner, protocol_info, names, vals, evaluate=()):
    """Run the protocol through CA's ProtocolExecutor, keeping the segments.

    ``ProtocolRunner`` builds one of these internally and then throws the
    segments away; this is the same public class, on the same helper, called the
    way paramID calls it.
    """
    # The runner's own executor, never a fresh one: ProtocolRunner builds it once
    # at construction and reuses it, and a second executor over the same helper
    # made repeated runs non-reproducible (run 3 diverged from run 1 by 145 mV).
    # So its absence means a CA too old to have one, and the answer is to fall
    # back to run_protocols -- the joined traces are still right, and obs_cost
    # scores per experiment as it did before -- not to build one here.
    executor = getattr(runner, "_executor", None)
    if executor is None:
        return None, None, None
    success, results_by_sub, extra_by_sub, t_by_exp = executor.run_protocol(
        protocol_info,
        result_variables=None,
        # `time` is an operand of every windowed or peak-timing observable, and
        # it is not a model variable in var2idx -- the per-experiment payload
        # takes it from t_list, which is the *joined* clock and would put a
        # segment's window in the wrong place. CA reads it per segment through
        # get_results; extra_result_variables collects it in the same pass.
        # `evaluate` (see _unlogged_outputs) rides along after it.
        extra_result_variables=["time", *evaluate],
        id_param_names=names,
        id_param_vals=vals,
    )
    if not success:
        # Same failure run_protocols raises, so the message the user sees, and
        # the stdout capture that explains it, are unchanged (#138).
        raise RuntimeError("Protocol simulation failed.")
    return results_by_sub, t_by_exp, extra_by_sub


def _run_protocol_evaluating(runner, protocol_info, names, vals, evaluate):
    """:func:`_run_protocol_by_sub`, reading `evaluate` too when the helper knows them all.

    Returns its result plus the names it read. A name the helper cannot read (a typo in an
    obs_data operand) fails `get_results`; the run then goes again without them, so one bad
    name costs its own trace rather than every plot.
    """
    if evaluate:
        try:
            return (*_run_protocol_by_sub(runner, protocol_info, names, vals, evaluate), list(evaluate))
        except Exception:  # noqa: BLE001 - CA raises whatever its name lookup raises
            pass
    return (*_run_protocol_by_sub(runner, protocol_info, names, vals), [])


def join_subexperiments(results_by_sub, t_by_exp, protocol_info, dt):
    """One result vector per experiment, subexperiments joined end to end.

    libcuflynx's ``join_segments`` per experiment, the join ``run_protocols`` does:
    a scalar result padded to its own segment, and the repeated first sample
    dropped where segments meet. Called here rather than taken from run_protocols
    because that returns only the joined form, and the cost needs the segments.
    """
    join_segments = ca_from("protocol_runners.predictions", "join_segments")
    sim_times = protocol_info.get("sim_times") or []
    counts = _sub_counts(protocol_info)
    return [
        join_segments([results_by_sub.get((exp_idx, sub)) for sub in range(counts[exp_idx])],
                      sim_times[exp_idx], dt)
        for exp_idx in range(len(t_by_exp))
    ]


# ---------------------------------------------------------------------------
# Live-simulation backend availability
#
# Live plots run *in this process*, while calibration / sensitivity / UQ run as
# subprocesses in the interpreter chosen in Settings. So a backend library the
# user installed for analysis is not necessarily importable here -- and picking
# such a format used to make every live simulation fail, including the first one
# after a restart, because the choice is persisted.
#
# The chosen format still governs analysis, which is where it matters. The live
# preview falls back to a backend this process can actually run, and says so, so
# the app stays usable instead of failing on open.
#
# The modules named here are what *this process* must import to run each format;
# that is CUFLynx's own concern (which deps the app bundles), not CA data, so it
# is not introspected from CA.
# ---------------------------------------------------------------------------
_BACKEND_MODULE = {
    "cellml": "myokit",
    "python": "scipy",
    "casadi_python": "casadi",
    "aadc_python": "aadc",
    # The user's own module. Nothing here can say whether *it* imports -- that is
    # the whole of what an external model is -- so the probe stands for the
    # wrapper's own floor: CA's helper hands results back as numpy arrays.
    EXTERNAL_MODEL_TYPE: "numpy",
}

# Tried in order when the chosen format cannot run here. python/solve_ivp last:
# it needs no compiler, so it is the one that works when nothing else does.
_LIVE_FALLBACKS = (
    ("cellml", "CVODE_myokit"),
    ("casadi_python", "casadi_integrator"),
    ("python", "solve_ivp"),
)

# external_python is neither a fallback *source* nor a fallback *target*, and the
# assertion says so where the tuple is, not in a comment that could go stale.
#
# Not a target: the substitute backends all read a CellML/generated model, and
# the file here is the user's program -- Myokit would report it as invalid XML.
# Not a source: substituting anything for it changes which *model* runs, not just
# which integrator, so a preview from a fallback would be a different model's
# plot presented as this one's. It fails instead, with a message that names the
# interpreter (see SimulationEngine.construction_error).
assert EXTERNAL_MODEL_TYPE not in {fmt for fmt, _solver in _LIVE_FALLBACKS}


def backend_importable(model_type: str) -> bool:
    """Whether *this* process can run ``model_type``.

    find_spec rather than import: probing must not pull a heavy (or licensed)
    library into the API process as a side effect.
    """
    module = _BACKEND_MODULE.get(model_type)
    if not module:
        return True  # unknown format: assume the caller knows better than us
    try:
        import importlib.util  # noqa: PLC0415

        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


# ---------------------------------------------------------------------------
# Failure reporting (issue #138)
#
# A failed run used to reach the browser as "Request failed with status code
# 500" and nothing else, which says neither what broke nor what to change. The
# reason does exist, but not where an exception can find it: CA's
# ``myokit_helper.run()`` catches the solver error, *prints* it, and returns
# False, and ``ProtocolRunner.run_protocols`` then raises a bare "Protocol
# simulation failed." So the reason is recovered by watching stdout across the
# call, and the settings that produced it are attached from our own state.
# ---------------------------------------------------------------------------
class _ThreadStdout(io.TextIOBase):
    """The process's ``sys.stdout``: every write passes through to the stream it
    replaced, and is also kept by the recorders the writing thread has open.

    A plain ``redirect_stdout`` would swallow CA's progress lines ("Running
    experiments...", per-experiment completion), which are the only feedback a
    long protocol run gives on the console. Swapping ``sys.stdout`` per call is
    also not thread-safe: a swap that starts while another thread's is active
    (Myokit's compile capture, a warm-up's) restores that thread's stream after
    it has been closed, and the whole process prints to a closed file from then
    on (#610). So the stream is swapped once, and each thread records its own.
    """

    def __init__(self, target):
        self._target = target

    def write(self, s):  # noqa: D102 - TextIOBase interface
        for recorded in getattr(_RECORDING, "stack", ()):
            recorded.append(s)
        try:
            return self._target.write(s)
        except Exception:  # noqa: BLE001 - a closed/absent stdout must not fail a run
            return len(s)

    def flush(self):  # noqa: D102 - TextIOBase interface
        with contextlib.suppress(Exception):
            self._target.flush()

    def fileno(self):  # noqa: D102 - TextIOBase interface
        return self._target.fileno()

    def isatty(self):  # noqa: D102 - TextIOBase interface
        try:
            return self._target.isatty()
        except Exception:  # noqa: BLE001
            return False

    @property
    def encoding(self):  # noqa: D102 - TextIOBase interface
        return getattr(self._target, "encoding", "utf-8")


class _Recorded:
    """What one thread printed while recording."""

    def __init__(self):
        self._chunks: list[str] = []

    def append(self, s: str) -> None:
        """Keep ``s``."""
        self._chunks.append(s)

    def getvalue(self) -> str:
        """Everything kept, in order."""
        return "".join(self._chunks)


_RECORDING = threading.local()
_INSTALL_LOCK = threading.Lock()


def _install_thread_stdout() -> None:
    """Make ``sys.stdout`` a :class:`_ThreadStdout`, unless it is one already.

    Around the stream there now, or the process's own if that one is closed.
    """
    with _INSTALL_LOCK:
        current = sys.stdout
        if isinstance(current, _ThreadStdout):
            return
        if current is None or getattr(current, "closed", False):
            current = sys.__stdout__
        sys.stdout = _ThreadStdout(current)


@contextlib.contextmanager
def _tee_stdout():
    """Yield a recorder of everything this thread prints inside the block,
    which still reaches the console.

    Returns:
        A :class:`_Recorded`; its ``getvalue()`` is the text.
    """
    _install_thread_stdout()
    recorded = _Recorded()
    stack = _RECORDING.__dict__.setdefault("stack", [])
    stack.append(recorded)
    try:
        yield recorded
    finally:
        stack.remove(recorded)


# Lines worth quoting back: CA prefixes its swallowed solver errors this way,
# and CVODE's own flags are the actionable part.
_FAILURE_MARKERS = ("failed", "error", "exception", "cvode", "traceback")

# Enough for a CVODE flag plus its sentence, without pasting a whole run log
# into a browser toast.
_MAX_REASON_CHARS = 600


def _solver_reason(captured: str) -> str:
    """The solver's own words for a failure, pulled out of `captured` stdout.

    Returns "" when nothing there looks like a failure, so the caller can say so
    rather than quoting an unrelated progress line as if it were the cause.
    """
    lines = [ln.strip() for ln in (captured or "").splitlines() if ln.strip()]
    hits = [ln for ln in lines if any(m in ln.lower() for m in _FAILURE_MARKERS)]
    if not hits:
        return ""
    reason = "\n".join(hits[-4:])  # the last failure block, not the whole log
    return reason[:_MAX_REASON_CHARS] + ("..." if len(reason) > _MAX_REASON_CHARS else "")


# Actionable follow-ups keyed by what CVODE actually said. Matching on the flag
# rather than the prose keeps these stable across Sundials wordings.
_UNITS_HINT = (
    "This looks like a unit/conversion problem in the model rather than a solver "
    "setting — check the units of the connected variables."
)

_HINTS = (
    (
        # BE_batched_c builds each model with CMake and a C compiler when it first
        # runs it. Ahead of the Myokit entry, whose needles a CMake log can also hit.
        ("cmake not found", "batchedbuilderror", "cmake --build", "cmake -s"),
        "The BE_batched_c solver builds each model with CMake and a C compiler when "
        "it first runs it, and that build failed or could not start — a toolchain "
        "problem on this machine, not a solver setting. Switch the solver to "
        "CVODE_myokit, or install CMake and a C compiler:\n"
        + compiler_hint(),
    ),
    (
        # BE_batched_c counts MaximumNumberOfSteps per block over the whole run, so
        # this is the setting to raise -- unlike CVODE_myokit, which has none.
        ("too many steps (maximumnumberofsteps)",),
        "The BE_batched_c solver used up its step budget (MaximumNumberOfSteps, "
        "counted per block over the whole run) — raise MaximumNumberOfSteps or "
        "loosen rtol in Settings, or remove a small MaximumStep.",
    ),
    (
        # Before every later entry, because it must win: this message is long,
        # quotes a compiler command line and a whole traceback, and so is wide open
        # to matching a later entry's needles by accident -- a temp path containing
        # "inf", say.
        #
        # CVODE_myokit compiles each model to a native extension *when it runs*, so
        # a failed compile is a toolchain problem and no solver setting can touch
        # it. Without this entry the generic tail advised tightening tolerances,
        # which is advice for a different failure entirely. Both confirmed causes
        # look identical here -- no working compiler behind macOS's /usr/bin/clang
        # shim, and (before the runtime hook shipped the fix) a bundle pointing at
        # the build machine's Python headers -- and both are answered the same way:
        # use a backend that needs no compiler, or repair the toolchain.
        (
            "unable to compile",
            "compilationerror",
            "failed with exit code",
            "python.h",
        ),
        "The CVODE_myokit backend builds each model into a native extension when it "
        "runs, and that build failed — so this is a toolchain problem on this "
        "machine, not a solver setting, and nothing in Settings will change it. "
        "Either switch the model format to python (scipy solve_ivp) or "
        "casadi_python, neither of which needs a compiler, or install one:\n"
        + compiler_hint(),
    ),
    (
        # libcuflynx 0.9.4 (CA #1127): CVODE_myokit refuses a CellML variable the model
        # uses that has no initial_value and no equation, which Myokit would run as 0.
        # The model needs a value, so no solver setting helps. Ahead of the nan/inf,
        # convergence and units entries: the message lists variable names ("inflow").
        ("uses variables that have no value",),
        "A variable the model uses has no value in the CellML (named above) — a "
        "problem in the model, not a solver setting, so nothing in Settings changes it. "
        "Give it an initial_value or an equation in the CellML: that fixes every run. "
        "Setting it as a parameter in params_for_id or a protocol input in the obs_data "
        "runs only the live simulation; calibration and sensitivity runs still need the "
        "value in the CellML.",
    ),
    (
        # A model with no variable of integration (#511). Myokit binds `time` only to
        # the CellML variable of integration, so a libcuflynx without CA #765 builds a
        # simulation with no time and Myokit refuses it. libcuflynx 0.9.0 adds one to
        # the solver's copy; nothing in Settings can stand in for it.
        ("no variable bound to time",),
        "The model has no variable of integration (it is algebraic), and this "
        "libcuflynx cannot run one: Myokit needs a variable bound to time. "
        "libcuflynx 0.9.0 or later gives the solver's copy of the model a time, so "
        "its outputs are constants over the protocol and calibrate like any other. "
        "Update libcuflynx, or point CA dir in Settings at a checkout that has it.",
    ),
    (
        # The same model on a solver that only integrates ODEs: CA's generators say
        # "no variable of integration" (#765); before that, kernel_ir said "the
        # analysed model is algebraic, not an ODE model".
        ("no variable of integration", "is algebraic, not an ode model"),
        "The model has no variable of integration (it is algebraic), and this "
        "solver only integrates ODEs. Switch the solver to CVODE_myokit, which "
        "evaluates the model's outputs at every output time.",
    ),
    (
        # A number with no units fails in libCellML's analyser (the entry below), and
        # is a units problem.
        ("cellml:units",),
        _UNITS_HINT,
    ),
    (
        # The solvers that generate code from the CellML (BE_batched_c, the C++ ones)
        # need libCellML to analyse it first. An algebraic model that still declares
        # a time nothing uses fails there, before the check above can name it
        # (#767): "The type of variable 'time' ... is unknown"; so does a variable
        # nothing defines. Equations first: CVODE_myokit takes an undefined input as
        # time and runs without an error, so it suits only an unused time. Before the
        # nan/inf entry, which a component name such as "inflow" would match.
        ("libcellml analyser errors",),
        "libCellML could not analyse the model, which this solver needs to generate "
        "its code. Give each variable named above that an equation uses an equation "
        "or a value. If the only one named is a time that nothing uses, and no state "
        "has a derivative (the model is algebraic), switch the solver to CVODE_myokit, "
        "which evaluates its outputs.",
    ),
    (
        # A missing backend library is not a solver-settings problem, and the
        # generic "try a smaller MaximumStep" advice sent users to fiddle with
        # numbers that could never have helped. It matters *which* interpreter is
        # missing it: live simulation runs in the app's own Python, while
        # calibration / sensitivity / UQ run in the one chosen in Settings, so a
        # library present in only one gives exactly this -- analysis runs that
        # work and a live plot that does not.
        ("is not installed", "no module named", "importerror", "modulenotfounderror"),
        "That backend's library is missing from the interpreter running live "
        "simulations (the app's own Python) — Settings → Python only affects "
        "calibration / sensitivity / UQ, which run separately. Install it there "
        "too, or pick a model format whose backend is available for live plotting.",
    ),
    (
        ("cv_too_much_acc", "too much accuracy"),
        "The requested tolerance is tighter than the solver can hold — raise rtol/atol "
        "in Settings.",
    ),
    (
        ("cv_too_much_work", "mxstep", "maximum number of steps"),
        # Not "raise MaximumNumberOfSteps": Myokit's integrator has no such knob,
        # so on the default backend that would send the user to an inert control.
        "The solver hit its step budget before reaching the next output point — "
        "lower MaximumStep in Settings, or shorten the simulation time.",
    ),
    (
        ("cv_conv_failure", "cv_err_failure", "convergence"),
        "The solver could not converge — a smaller MaximumStep, or looser rtol/atol, "
        "usually helps; a parameter far outside its physiological range can also make "
        "the model unsolvable.",
    ),
    (
        ("cv_rhsfunc_fail", "nan", "inf", "overflow", "division"),
        "The model produced a non-finite value — check for a parameter at or near "
        "zero (divisions) or otherwise outside its intended range.",
    ),
    (
        ("units", "conversion", "incompatible"),
        _UNITS_HINT,
    ),
    (
        # A solver plugin that will not load is an installation problem, not a
        # numerical one. CasADi ships its integrators as separate shared
        # libraries, and a wheel without libcasadi_integrator_CVODE.so fails here
        # whatever the tolerances are.
        ("cannot load shared library", "load_plugin", "cannot open shared object"),
        "That solver's plugin library could not be loaded, so this backend is not "
        "usable in the Python this app is running — nothing in Settings will fix "
        "it. Switch the model format to cellml with solver CVODE_myokit, or "
        "reinstall the backend's package (for CasADi, a build that includes its "
        "CVODE integrator plugin).",
    ),
    (
        # circulatory_autogen refuses a time-varying protocol input on the CasADi,
        # AADC and solve_ivp backends; only the cellml solvers (CVODE_myokit,
        # BE_batched_c) can drive a variable from a trace. Without this the generic
        # tail advised tightening tolerances, which cannot possibly help and sends
        # the user to the wrong dial.
        ("cannot drive a variable from a time series", "protocol trace name"),
        "This protocol drives a variable over time, which only the cellml solvers "
        "(CVODE_myokit, BE_batched_c) can do — switch the backend to cellml in "
        "Settings, or replace the time-varying input with a constant per "
        "sub-experiment in the obs_data protocol.",
    ),
)


def _n_experiments(protocol_info) -> int | None:
    """How many experiments a protocol run was attempting, for the message."""
    try:
        pre = protocol_info.get("pre_times") if hasattr(protocol_info, "get") else None
        return len(pre) if pre is not None else None
    except Exception:  # noqa: BLE001 - context only; never fail the failure path
        return None


def _failure_hint(reason: str) -> str:
    low = (reason or "").lower()
    for needles, hint in _HINTS:
        if any(n in low for n in needles):
            return hint
    return (
        "Try a smaller MaximumStep or looser rtol/atol in Settings, and check that no "
        "parameter has been driven outside its intended range."
    )


def _circulatory_autogen_src() -> str:
    """Locate the circulatory_autogen ``src`` directory.

    Order: ``CIRCULATORY_AUTOGEN_SRC`` env var, then the conventional sibling
    location next to this repository.

    Returns "" in the packaged app when nothing is configured: there is no
    checkout to be a sibling *of* (paths derived from ``__file__`` point inside
    the bundle), so the sibling guess would yield nonsense like
    ``/circulatory_autogen``. An empty string means "not configured" — callers
    report ca_exists=False and the user picks a directory in Settings.
    """
    env = os.environ.get("CIRCULATORY_AUTOGEN_SRC")
    if env:
        return env
    if is_frozen():
        return ""
    # apps/api/engine.py -> parents[2] == repo root; its parent holds siblings.
    repo_root = Path(__file__).resolve().parents[2]
    return str(repo_root.parent / "circulatory_autogen" / "src")


def _ensure_ca_on_path() -> None:
    src = _circulatory_autogen_src()
    if not src:
        return  # unconfigured; never put "" on sys.path (that means the CWD)
    if src not in sys.path:
        sys.path.insert(0, src)


def model_stamp(model_path) -> tuple:
    """A cheap fingerprint of the model file: ``(path, mtime_ns, size)``.

    The compiled/loaded model in a helper is a snapshot of a file on disk, and
    since "Edit source" that file is one the user opens in their own editor and
    saves behind the app's back. One ``stat`` before each run is what stops the
    next slider drag from silently running the *previous* version of a model the
    user has just changed — the failure "Edit source" exists to prevent.

    The path is part of the stamp, not only its mtime: an external_python study
    moves from the uploaded temp copy to the study's own copy the moment an
    working dir exists, and that is a different file under an unchanged
    cache key. A file that cannot be stat'd stamps as size ``-1`` rather than
    raising: an unreadable model is the run's problem to report, not the cache's.
    """
    path = str(model_path)
    try:
        st = os.stat(path)
    except OSError:
        return (path, 0, -1)
    return (path, st.st_mtime_ns, st.st_size)


def _default_helper_factory(
    *, model_path, dt, sim_time, pre_time, solver_info, model_type=DEFAULT_MODEL_TYPE, solver=DEFAULT_SOLVER
):
    _ensure_ca_on_path()
    get_simulation_helper = ca_from("solver_wrappers", "get_simulation_helper")
    solver_yield.install()

    return get_simulation_helper(
        model_path=str(model_path),
        solver=solver,
        model_type=model_type,
        dt=dt,
        sim_time=sim_time,
        pre_time=pre_time,
        solver_info=solver_info,
    )


def _default_runner_factory(
    *, model_path, dt, solver_info, model_type=DEFAULT_MODEL_TYPE, solver=DEFAULT_SOLVER
):
    _ensure_ca_on_path()
    ProtocolRunner = ca_from("protocol_runners", "ProtocolRunner")
    solver_yield.install()

    return ProtocolRunner(
        str(model_path),
        inp_data_dict={"dt": dt, "solver_info": solver_info, "model_type": model_type},
        solver=solver,
        model_type=model_type,
    )


# path -> sys.prefix, so the probe below costs one subprocess per interpreter
# rather than one per settings change.
_PREFIX_CACHE: dict[str, str] = {}


def _interpreter_prefix(python: str) -> str:
    """``sys.prefix`` of another interpreter, or "" if it cannot be asked."""
    cached = _PREFIX_CACHE.get(python)
    if cached is not None:
        return cached
    try:
        out = subprocess.run(
            [python, "-c", "import sys;print(sys.prefix)"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        prefix = out.stdout.strip() if out.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        prefix = ""
    _PREFIX_CACHE[python] = prefix
    return prefix


def _is_this_interpreter(python: str) -> bool:
    """Whether ``python`` is the *environment* already serving the API.

    Compared by ``sys.prefix``, not by executable path. A venv's ``bin/python``
    is usually a symlink to the base interpreter, so realpath makes a venv look
    identical to the interpreter it was created from -- and the venv is the whole
    point, since that is where the user installed the packages they picked it
    for. The same mistake once made venvs vanish from the interpreter picker.

    Never true in the packaged app: ``sys.executable`` there is the bundle, not
    a Python, so an external choice always differs and always gets a worker.
    """
    if is_frozen():
        return False
    prefix = _interpreter_prefix(python)
    return bool(prefix) and prefix == sys.prefix


def _resolve_output_key(var2idx, name):
    """Resolve an output name against var2idx across CA backends.

    Handles both the separator difference — Myokit uses dotted ``comp.var`` while
    the python / casadi ProtocolRunners use ``comp/var`` — and the ``component``
    vs ``component_module`` vessel convention of circulatory_autogen flat CellML
    models. Local implementation so no CA import is needed (unit/CI safe).
    """
    candidates = [name]
    for sep in ("/", "."):
        if sep in name:
            comp, var = name.split(sep, 1)
            comp_bare = comp[:-7] if comp.endswith("_module") else comp
            for out_sep in (".", "/"):
                candidates.append(f"{comp}{out_sep}{var}")
                candidates.append(f"{comp_bare}{out_sep}{var}")
                candidates.append(f"{comp_bare}_module{out_sep}{var}")
            candidates.append(var)
            break
    seen = set()
    for cand in candidates:
        if cand not in seen:
            seen.add(cand)
            if cand in var2idx:
                return cand
    return None


#: Solvers that build each model with CMake and a C compiler when they first run it,
#: and take the folder to keep those builds in as solver_info ``build_dir``.
BUILD_CACHE_SOLVERS = ("BE_batched_c",)


class SimulationEngine:
    """Caches one compiled helper and one ProtocolRunner per ``model_id``."""

    def __init__(self):
        self.dt = DEFAULT_DT
        #: ``{model_id: {"dt", "solver_info"}}``: a model run with its own output step and
        #: solver settings over the app's (a workflow tab, with its step's). See
        #: :meth:`set_model_settings`.
        self.model_settings: dict[str, dict] = {}
        # Backend solver selection (set from /api/config). model_type is CA's
        # generated_model_format; solver must be compatible with it.
        self.model_type = DEFAULT_MODEL_TYPE
        self.solver = DEFAULT_SOLVER
        # None = not seeded yet; the property fills it from CA's schema on first
        # read. Deferred rather than done here because seeding imports CA, and an
        # engine is constructed at module import.
        self._solver_info: dict | None = None
        self.helper_factory = _default_helper_factory
        self.runner_factory = _default_runner_factory
        # The interpreter live simulation should run in (#167). None/"" keeps the
        # old in-process path, which is the frozen app's default and what a user
        # who never opens Settings gets.
        self.worker_python: str | None = None
        self._worker = None
        self._helpers: dict[str, object] = _ModelLRU()
        # A runner built again must be bound to its protocol again.
        self._runners: dict[str, object] = _ModelLRU(
            on_evict=lambda key: self._runner_protocol_info.pop(key, None))
        # model_id -> last protocol_info object whose pace binding is active on
        # the cached runner's helper (avoids re-binding/recreating every run).
        self._runner_protocol_info: dict[str, object] = {}
        # cache key -> the model_stamp() the cached helper/runner was built from.
        self._model_stamps: dict[tuple, tuple] = {}
        # model_id -> the values file (``external_parameters_file``) an external_python
        # model runs with: a calibration workflow step's values (set_external_parameters).
        self.external_parameters: dict[str, str] = {}
        self._lock = threading.Lock()
        # The live requests in progress (see _registers_live_request): what cancel_live stops.
        self._live_requests: list[_LiveRequest] = []
        self._live_lock = threading.Lock()
        # Starting a worker is serialised apart from running one: two requests
        # that both find the worker stopped must not start two.
        self._worker_start_lock = threading.Lock()

    @property
    def solver_info(self) -> dict:
        """The live solver's tuning — seeded from CA's declared defaults (#200).

        Seeding on first read, not in ``__init__``, keeps ``import engine`` free of
        CA: by the time anything asks for the tuning, the CA directory the user
        chose has been applied.
        """
        if self._solver_info is None:
            self._solver_info = default_solver_info(self.solver)
        return self._solver_info

    @solver_info.setter
    def solver_info(self, value) -> None:
        self._solver_info = dict(value or {})

    def set_model_settings(self, model_id: str, dt: float | None = None,
                           solver_info: dict | None = None) -> None:
        """Run ``model_id`` with its own output step ``dt`` and ``solver_info`` (laid over
        the app's settings), as a workflow tab runs with its step's: a step calibrated at
        1e-6 s has nothing to show at the app's 0.01 s. Neither given: the app's again.
        What was built with the old ones is rebuilt at its next run
        (:meth:`_drop_if_model_changed`), so this never waits for a running solve."""
        own = {key: value for key, value in (("dt", dt), ("solver_info", solver_info)) if value}
        if own:
            self.model_settings[model_id] = own
        else:
            self.model_settings.pop(model_id, None)

    def dt_for(self, model_id: str | None) -> float:
        """The output step ``model_id`` runs with: its own (:meth:`set_model_settings`),
        else the app's."""
        return float(self.model_settings.get(model_id or "", {}).get("dt") or self.dt)

    def solver_info_for(self, model_id: str | None) -> dict:
        """The solver settings with ``model_id``'s own (:meth:`set_model_settings`) over
        them."""
        own = self.model_settings.get(model_id or "", {}).get("solver_info") or {}
        return {**(self.solver_info or {}), **own}

    def run_solver_info(self, solver: str, model_id: str | None = None) -> dict:
        """The solver_info a run of ``solver`` is built with: the settings (with
        ``model_id``'s own over them), over the solver's own declared step defaults, plus
        where a solver that compiles each model keeps its builds, and ``model_id``'s
        values file when it has one. Never stored, so the settings stay what the user
        chose."""
        _ensure_ca_on_path()
        si = with_declared_step_defaults(solver, self.solver_info_for(model_id))
        if solver in BUILD_CACHE_SOLVERS:
            cache = solver_build_cache_dir(solver)
            if cache is not None:
                si.setdefault("build_dir", str(cache))
        return self.with_external_parameters(si, model_id)

    def set_external_parameters(self, model_id: str, path: str | None) -> None:
        """Run ``model_id`` (an external_python model) with the values in ``path`` (CA's
        ``external_parameters_file``) in place of its class defaults; None to stop."""
        if path:
            self.external_parameters[model_id] = str(path)
        else:
            self.external_parameters.pop(model_id, None)

    def with_external_parameters(self, solver_info: dict, model_id: str | None) -> dict:
        """``solver_info`` with ``model_id``'s ``external_parameters_file``, when it has one
        and the backend is external_python: what the live engine and every run of that
        model are given."""
        path = self.external_parameters.get(model_id or "")
        if not path or self.model_type != EXTERNAL_MODEL_TYPE:
            return dict(solver_info)
        return {**solver_info, "external_parameters_file": path}

    def live_backend(self) -> tuple:
        """``(model_type, solver, fell_back_from)`` for a live simulation.

        ``fell_back_from`` is None when the configured format runs here, and the
        configured format otherwise -- so the caller can tell the user the plot
        is a preview from a different backend rather than silently showing one.
        """
        # With a worker, what this process can import is beside the point: the
        # model runs in the chosen interpreter, and the fallback below would
        # swap the backend -- and, through resolve_model_path, hand the worker a
        # model generated for a format it was not configured to read. That is
        # how selecting aadc_python produced "'NoneType' object has no attribute
        # 'loader'": a .cellml path passed to a helper that imports Python.
        if self.uses_worker() or backend_importable(self.model_type):
            return self.model_type, self.solver, None
        # An external_python model is never swapped for another backend: the
        # substitute would run a different model (see _LIVE_FALLBACKS above).
        if self.model_type == EXTERNAL_MODEL_TYPE:
            return self.model_type, self.solver, None
        for fmt, solver in _LIVE_FALLBACKS:
            if backend_importable(fmt):
                return fmt, solver, self.model_type
        # Nothing importable at all: keep the configured choice so the failure
        # names the real problem rather than a substitute we also cannot run.
        return self.model_type, self.solver, None

    def uses_worker(self) -> bool:
        """Whether live simulation will run in a worker rather than here (#167)."""
        python = (self.worker_python or "").strip()
        return bool(python) and not _is_this_interpreter(python)

    def emulator_predict(self, emulator_dir: str, theta) -> dict:
        """A trained emulator's predicted features for ``theta`` (CA #333).

        Runs in the simulation worker when one is configured, because loading the
        bundle needs the autoemulate/torch that CUFLynx does not bundle — the same
        reason analysis runs go to the user's interpreter. With no worker there is
        no interpreter to borrow, so this says so rather than failing on an import
        deep inside a joblib unpickle.

        Returns ``{labels, values, in_box}``; the caller aligns by label rather
        than assuming its obs_data order matches the emulator's.
        """
        theta = [float(v) for v in theta]
        if self.uses_worker():
            remote = self._worker_call(
                "emulator_predict", {}, emulator_dir=emulator_dir, theta=theta
            )
            return remote.get("result") or {}
        try:
            EmulatorBundle = ca_from("emulators.emulator_bundle", "EmulatorBundle")
        except ImportError as exc:
            raise SimulationError(
                "emulator predictions need autoemulate, which CUFLynx does not "
                "bundle. Choose a Python that has it in Settings — the same "
                "interpreter the training run uses."
            ) from exc
        bundle = EmulatorBundle.load(emulator_dir)
        values = bundle.predict(theta, out_of_bounds="warn")
        in_box = all(
            lo <= v <= hi for v, lo, hi in zip(theta, bundle.param_mins, bundle.param_maxs)
        )
        return {
            "labels": list(bundle.feature_labels),
            "values": [float(v) for v in values],
            "in_box": bool(in_box),
        }

    def reset(self, forget_ca: bool = True) -> None:
        """Drop all cached helpers/runners (used between tests).

        ``forget_ca`` False keeps the imported CA modules: a solver or seed change
        needs new helpers, not a new CA, and purging CA under requests that are
        importing it can leave the process with a mix of two checkouts (#583).

        Stops the worker too: its caches are the same caches, and it holds an
        imported copy of CA that a reset is usually trying to be rid of.

        The connected circulatory_autogen goes with them. ``ca_imports.reset_cache()``
        drops the remembered layout (a new directory can be namespaced where the old
        one was flat, CA #437), takes the old directory's ``sys.path`` entries back
        out, and — the part that actually makes a mid-session switch work — removes
        every already-imported CA module, so the next import resolves against the new
        directory instead of returning the old one out of ``sys.modules``.

        What no reset can undo is a CA object that outlives it: a class read out of
        the old CA is still that class, so an ``isinstance`` against the re-imported
        one would fail. Everything in this process that holds one is dropped here (the
        helpers, the runners, the worker) or in ``solver_options`` /
        ``obs_options.reset_cache()``, which the same ``/api/config`` handler calls.
        Anything a caller keeps a reference to across a CA-dir change is its own to
        discard.
        """
        if forget_ca:
            ca_imports.reset_cache()
        with solver_yield.holding(self._lock):
            self._helpers.clear()
            self._runners.clear()
            self._runner_protocol_info.clear()
            self._model_stamps.clear()
            worker, self._worker = self._worker, None
        if worker is not None:
            worker.stop()

    def _drop_if_model_changed(self, cache_key: tuple, model_path) -> None:
        """Forget a cached helper/runner whose model file, or the model's own settings
        (:meth:`set_model_settings`), are no longer the ones it was built from. Call with
        the lock held, before the cache lookup.

        Cheap by design — one ``stat`` — because it runs on every simulation, and
        the alternative (an explicit "reload" the user has to remember to press)
        fails exactly when it matters: silently, in favour of the old model.
        """
        stamp = (model_stamp(model_path),
                 json.dumps(self.model_settings.get(cache_key[0]), sort_keys=True, default=str))
        if self._model_stamps.get(cache_key, stamp) != stamp:
            self._helpers.pop(cache_key, None)
            self._runners.pop(cache_key, None)
            self._runner_protocol_info.pop(cache_key, None)
        self._model_stamps[cache_key] = stamp

    # ------------------------------------------------------------------
    # Worker delegation (#167)
    # ------------------------------------------------------------------
    def _worker_settings(self, model_id: str | None = None) -> dict:
        from sim_worker import worker_settings  # noqa: PLC0415 - optional path

        return worker_settings(
            ca_src=_circulatory_autogen_src(),
            dt=self.dt_for(model_id),
            model_type=self.model_type,
            solver=self.solver,
            solver_info=self.run_solver_info(self.solver, model_id),
        )

    def _acquire_worker(self, model_id: str | None = None):
        with self._worker_start_lock:
            return self._acquire_worker_locked(model_id)

    def _acquire_worker_locked(self, model_id: str | None = None):
        """The live worker for the current settings, starting it if needed.

        Returns None when live simulation should stay in-process: no interpreter
        chosen. Any *failure* to start one is raised rather than silently falling
        back -- a user who picked an interpreter and quietly got a different one
        is exactly the confusion this exists to end.
        """
        python = (self.worker_python or "").strip()
        if not python:
            return None
        if _is_this_interpreter(python):
            # The split only exists when the two tiers differ. Running a worker
            # to reach the interpreter already running costs a process and a
            # model compile and changes nothing about what is importable.
            return None

        from sim_worker import SimWorker, WorkerError  # noqa: PLC0415

        settings = self._worker_settings(model_id)
        worker = self._worker
        if worker is not None and (not worker.alive or not worker.matches(python, settings)):
            worker.stop()
            worker = self._worker = None
            # A settings change invalidates the parent's mirror of the caches too.
            self._helpers.clear()
            self._runners.clear()
            self._runner_protocol_info.clear()
            self._model_stamps.clear()
        if worker is None:
            worker = SimWorker(python, settings)
            try:
                worker.start()
            except WorkerError as exc:
                raise SimulationError(
                    self.failure_message(
                        str(exc)
                        + "\n(Live simulation runs in the interpreter chosen in Settings. "
                        "Pick one that can import circulatory_autogen's simulation stack, "
                        "or clear it to run in the app's own interpreter.)"
                    )
                ) from exc
            self._worker = worker
        return worker

    def _worker_call(self, op: str, extra: dict, live: bool = False,
                     req: _LiveRequest | None = None, **payload) -> dict:
        """One request, with the reply turned back into today's error text.

        The worker returns the captured solver output and a fallback reason and
        leaves the wording here, so the issue #138 error quality lives in one
        place rather than being reimplemented on the far side of a pipe.

        ``live`` marks the plots' own run: a newer one may stop it, and so may
        ``cancel_live`` through ``req`` (``LiveRunStopped``), also before it is sent.
        """
        from sim_worker import (  # noqa: PLC0415
            CALL_ORDER,
            WorkerError,
            WorkerGone,
            WorkerSkipped,
            WorkerStopped,
        )

        order = next(CALL_ORDER)
        while True:
            worker = self._acquire_worker(payload.get("model_id"))
            if worker is None:
                return {}
            try:
                reply = worker.call(op, live=live, stop=req and req.stop, order=order,
                                    begin=req and (lambda: self._begin_solving(req)), **payload)
                break
            except WorkerSkipped as exc:
                raise LiveRunStopped(exc.reason) from exc
            except WorkerStopped as exc:
                self._forget_worker(worker)
                raise LiveRunStopped(exc.reason) from exc
            except WorkerGone:
                # Stopped under the run this one waited behind: start anew, waiting again, as
                # often as the runs ahead are stopped (each stop ends one of them).
                self._forget_worker(worker)
                if req is not None:
                    req.solving = False
            except WorkerError as exc:
                self._forget_worker(worker)
                raise SimulationError(self.failure_message(str(exc), **extra)) from exc

        if reply.get("ok"):
            return {
                "result": reply.get("result") or {},
                "warnings": list(reply.get("warnings") or []),
            }
        reason = _solver_reason(reply.get("captured") or "") or (reply.get("reason") or "")
        raise SimulationError(self.failure_message(reason, **extra))

    def _forget_worker(self, worker) -> None:
        # Only this worker: another request may already have started its successor.
        if self._worker is worker:
            self._worker = None

    def cancel_live(self, page: str | None = None) -> bool:
        """Stop the live runs in progress (with ``page``, only that page's); whether any was.

        A run still waiting (for the engine, its model or the worker) never starts. A worker's
        run is interrupted, and an in-process Myokit run stopped through its progress reporter
        (:meth:`_live_run`); another solver's in-process run cannot be stopped once solving.
        """
        with self._live_lock:
            stoppable = [r for r in self._live_requests
                         if page in (None, r.page) and not r.unstoppable]
            for req in stoppable:
                req.stop.set()
        worker = self._worker
        for req in stoppable:
            if worker is not None:
                worker.interrupt_for(req.stop, "cancelled")
        return bool(stoppable)

    def drop_waiting(self, page: str, runs: list[int]) -> list[int]:
        """Stop those of ``page``'s live ``runs`` that have not started to solve; the ones
        stopped. A run that is solving goes on."""
        with self._live_lock:
            waiting = [r for r in self._live_requests
                       if r.page == page and r.run in runs and not r.solving]
            for req in waiting:
                req.stop.set()
        return [r.run for r in waiting]

    def _begin_solving(self, req: _LiveRequest) -> bool:
        """Mark ``req`` as solving, unless it was stopped while it waited; whether it may."""
        with self._live_lock:
            req.solving = not req.stop.is_set()
            return req.solving

    @contextlib.contextmanager
    def _live_run(self, req: _LiveRequest | None, helper):
        """Solve ``req``'s in-process run so that :meth:`cancel_live` can stop it.

        Raises ``LiveRunStopped`` if it was stopped while waiting. Myokit asks a progress
        reporter whether to go on, and libcuflynx's helper gives ``simulation.run`` and the
        offline warm-up's ``simulation.pre`` none, so one is laid over both (``_hook_stop``);
        the helper catches Myokit's ``SimulationCancelledError`` as a failed run. A warm-up
        stopped part way is run again by the next run: libcuflynx forgets the old end state
        before it starts one. Any other solver's run is marked unstoppable while it solves.
        """
        if req is None:
            yield
            return
        sim = getattr(helper, "simulation", None)
        myokit_run = type(sim).__module__.startswith("myokit")
        with self._live_lock:
            self._raise_if_stopped(req.stop)
            req.solving = True
            req.unstoppable = not myokit_run
        if myokit_run:
            _hook_stop(type(sim))
            _thread_live_stop.event = req.stop
        try:
            yield
        finally:
            _thread_live_stop.event = None
            req.unstoppable = False

    @staticmethod
    def _raise_if_stopped(stop: threading.Event | None) -> None:
        if stop is not None and stop.is_set():
            raise LiveRunStopped("cancelled")

    # ------------------------------------------------------------------
    # Failure reporting (issue #138)
    # ------------------------------------------------------------------
    def settings_summary(self, **extra) -> str:
        """The backend settings a failure should be read against.

        Named explicitly because the same model succeeds or fails depending on
        them: without this the user cannot tell "my MaximumStep is wrong" from
        "my model is wrong".
        """
        bits = [f"solver={self.solver}", f"model format={self.model_type}", f"dt={self.dt}"]
        bits += [f"{k}={v}" for k, v in sorted(self.solver_info.items()) if k != "dt"]
        bits += [f"{k}={v}" for k, v in extra.items() if v is not None]
        return ", ".join(bits)

    def failure_message(self, reason: str, **extra) -> str:
        """Compose the user-facing message for a failed run."""
        head = f"Simulation failed: {reason}" if reason else "Simulation failed."
        parts = [head, f"Settings in force: {self.settings_summary(**extra)}."]
        if not reason:
            parts.insert(
                1,
                "The solver gave no reason — check the server log for output from the "
                "simulation backend.",
            )
        parts.append(_failure_hint(reason))
        return "\n".join(parts)

    def finish_run(self, result: dict, warned: list, **extra) -> dict:
        """Attach a run's warnings and refuse a result that is entirely NaN.

        One place for both paths: the worker collects warnings in the child and
        the in-process path collects them here, but what they *mean* -- and what
        counts as a run worth returning -- must not differ by which interpreter
        happened to run it (#175).
        """
        messages = list(warned or [])
        fatal, note = divergence_report(_series_of(result))
        if fatal:
            raise SimulationError(self.failure_message(note, **extra))
        if note:
            # First: it is the finding about *this* run, and a real one came back
            # behind six lines of AADC licence notice and stiffness detail.
            messages.insert(0, note)
        if messages:
            result["warnings"] = messages
        return result

    def describe_exception(self, exc: BaseException, captured: str = "", **extra) -> str:
        """Message for a run that raised rather than returning a failure flag.

        The exception text alone is often uninformative ("Protocol simulation
        failed."), because CA prints the real cause and raises a summary, so any
        solver output captured alongside it is preferred and the exception is
        kept as a fallback.
        """
        reason = _solver_reason(captured) or f"{type(exc).__name__}: {exc}"
        return self.failure_message(reason, **extra)

    def construction_error(self, exc: BaseException, model_type: str, **extra) -> SimulationError:
        """The error for a helper/runner that could not be *built* at all.

        Building an external_python helper imports the user's own module, so its
        failures are import failures — a missing third-party package, not a
        solver setting. In-process that import happens in the app's interpreter,
        which is not where the user installed anything, so the message has to
        name the setting that moves the run somewhere the imports exist rather
        than sending them to look at tolerances.
        """
        message = self.describe_exception(exc, "", **extra)
        if model_type == EXTERNAL_MODEL_TYPE:
            message += (
                "\nAn external_python model is your own module, and building the solver "
                "imports it. This run imported it in the app's own interpreter; anything "
                "it needs may only be installed in the Python you chose in Settings — "
                "choose one there and live simulation is run in it too."
            )
        return SimulationError(message)

    # ------------------------------------------------------------------
    # Extra figures drawn by an external_python model (CA's get_extra_figures)
    #
    # Only this format has them: a user-written solver class may know something
    # about its own state that no generic trace can show. Both tiers land in the
    # same store -- the worker writes the PNGs into a directory named here and
    # returns their titles, the in-process path saves them itself -- so the
    # response shape cannot depend on which interpreter ran the model.
    # ------------------------------------------------------------------
    def _draws_extra_figures(self) -> bool:
        return self.model_type == EXTERNAL_MODEL_TYPE

    def _new_plot_run(self, model_id: str):
        """``(token, dir)`` for this run's figures, or ``(None, None)``.

        Allocated before the run because the worker has to be told where to
        write. A run that then draws nothing costs one unused token, which is
        cheaper than a second round trip to ask.
        """
        if not self._draws_extra_figures():
            return None, None
        import solver_plots  # noqa: PLC0415 - optional path, keeps `import engine` light

        try:
            token = solver_plots.next_token(model_id)
            return token, str(solver_plots.run_dir(model_id, token))
        except (OSError, ValueError):
            # A temp dir we cannot write is no reason to fail the simulation.
            return None, None

    @staticmethod
    def _attach_remote_plots(result: dict, model_id: str, token) -> None:
        """Turn the worker's ``[{index, title}]`` into the response's URL shape."""
        entries = result.pop("solver_plots", None) if isinstance(result, dict) else None
        if not entries or token is None:
            return
        import solver_plots  # noqa: PLC0415

        meta = solver_plots.metadata(model_id, token, entries)
        if meta:
            result["solver_plots"] = meta

    def _attach_local_plots(self, result: dict, model_id: str, helper, token) -> None:
        """Render the helper's extra figures for the in-process path."""
        if not self._draws_extra_figures() or helper is None or token is None:
            return
        import solver_plots  # noqa: PLC0415

        try:
            figures = solver_plots.figures_from_helper(helper)
            meta = solver_plots.save_figures(model_id, token, figures)
        except Exception:  # noqa: BLE001 - a figure that will not draw is not a failed run
            return
        if meta:
            result["solver_plots"] = meta

    # ------------------------------------------------------------------
    # Single run
    # ------------------------------------------------------------------
    @_registers_live_request
    def simulate(
        self,
        model_id: str,
        model_path: str,
        params: dict[str, float],
        sim_time: float,
        pre_time: float,
        outputs: list[str],
        best_effort_outputs: bool = False,
        req: _LiveRequest | None = None,
    ) -> dict:
        """One run; ``live=True, page=...`` (see _registers_live_request) marks the plots'
        own run, which cancel_live can stop."""
        live = req is not None
        # The worker first, and without live_backend(): its fallback answers
        # "what can *this* process import", which is the wrong question once the
        # model runs somewhere else. The worker gets the configured backend and
        # fails loudly if its interpreter cannot run it -- which is the whole
        # reason for choosing that interpreter.
        plots_token, plots_dir = self._new_plot_run(model_id)
        remote = self._worker_call(
            "simulate",
            {"sim_time": sim_time, "pre_time": pre_time},
            live=live,
            req=req,
            model_id=model_id,
            model_path=str(model_path),
            params=params or {},
            sim_time=float(sim_time),
            pre_time=float(pre_time),
            outputs=list(outputs or []),
            best_effort_outputs=bool(best_effort_outputs),
            solver_plots_dir=plots_dir,
        )
        if remote:
            self._attach_remote_plots(remote["result"], model_id, plots_token)
            return self.finish_run(
                remote["result"], remote.get("warnings"),
                sim_time=sim_time, pre_time=pre_time,
            )

        model_type, solver, fell_back = self.live_backend()
        with solver_yield.holding(self._lock):
            # Key the cache on the backend too: falling back must not hand back a
            # helper compiled for the format we could not run.
            cache_key = (model_id, model_type, solver)
            # ...and drop it outright when the model file itself has changed, so
            # an edit made in the user's own editor takes effect on the next run.
            self._drop_if_model_changed(cache_key, model_path)
            helper = self._helpers.get(cache_key)
            if helper is None:
                try:
                    helper = self.helper_factory(
                        model_path=str(model_path),
                        dt=self.dt_for(model_id),
                        sim_time=float(sim_time),
                        pre_time=float(pre_time),
                        solver_info=self.run_solver_info(solver, model_id),
                        model_type=model_type,
                        solver=solver,
                    )
                except Exception as exc:  # noqa: BLE001 - re-raised with context
                    raise self.construction_error(
                        exc, model_type, sim_time=sim_time, pre_time=pre_time
                    ) from exc
                self._helpers[cache_key] = helper

            helper.reset_and_clear()
            helper.update_times(self.dt_for(model_id), 0.0, float(sim_time), float(pre_time))

            if params:
                names = list(params.keys())
                vals = [params[n] for n in names]
                helper.set_param_vals(names, vals)

            # CA's helper swallows the solver error and returns False, so the
            # only record of *why* is what it printed (issue #138).
            stop = req and req.stop
            try:
                # Warnings are the other half of what CA has to say -- the
                # stiffness check that names a wrong-looking trace as wrong is a
                # warning, not a print (#175).
                with self._live_run(req, helper), \
                        _warnings.catch_warnings(record=True) as caught, _tee_stdout() as tee:
                    _force_solver_warnings()
                    ok = helper.run()
            except Exception as exc:  # noqa: BLE001 - re-raised with context below
                self._raise_if_stopped(stop)
                raise SimulationError(
                    self.describe_exception(
                        exc, tee.getvalue(), sim_time=sim_time, pre_time=pre_time
                    )
                ) from exc
            if ok is False:
                self._raise_if_stopped(stop)
                raise SimulationError(
                    self.failure_message(
                        _solver_reason(tee.getvalue()),
                        sim_time=sim_time,
                        pre_time=pre_time,
                    )
                )

            # Myokit/OpenCOR/python helpers expose get_time; the CasADi helper
            # doesn't, but resolves the logged time vector as the 'time' variable.
            if hasattr(helper, "get_time"):
                time = [float(t) for t in helper.get_time(include_pre_time=False)]
            else:
                time = [float(t) for t in helper.get_results(["time"], flatten=True)[0]]
            out: dict[str, list[float]] = {}
            for var in outputs:
                try:
                    series = helper.get_results([var], flatten=True)[0]
                except (KeyError, ValueError, IndexError):
                    # `best_effort_outputs` means "everything you can give me"
                    # rather than a specific list (saving a run, #148/#150). Some
                    # variables the CellML parser classifies as algebraic are not
                    # resolvable outputs in the solver -- 3compartment's
                    # pvn_module.R_v among them -- and failing the whole request
                    # for one of those turned the wider save into no save at all.
                    # An explicit request still fails loudly: a typo there is a
                    # mistake worth reporting.
                    if best_effort_outputs:
                        continue
                    raise
                out[var] = [float(v) for v in series]

        result = {"time": time, "outputs": out}
        self._attach_local_plots(result, model_id, helper, plots_token)
        if fell_back:
            result["backend_fallback"] = {
                "requested": fell_back,
                "used": model_type,
                "solver": solver,
            }
        return self.finish_run(
            result, _warning_texts(caught), sim_time=sim_time, pre_time=pre_time
        )

    # ------------------------------------------------------------------
    # Multi-experiment protocol
    # ------------------------------------------------------------------
    @_registers_live_request
    def run_protocol(
        self,
        model_id: str,
        model_path: str,
        protocol_info: dict,
        params: dict[str, float],
        outputs: list[str],
        req: _LiveRequest | None = None,
    ) -> dict:
        """Every experiment of ``protocol_info``; ``live``/``page`` as in simulate()."""
        live = req is not None
        # See simulate(): the worker runs the configured backend, and the
        # in-process fallback below is for when there is no worker.
        plots_token, plots_dir = self._new_plot_run(model_id)
        remote = self._worker_call(
            "run_protocol",
            {"experiments": _n_experiments(protocol_info)},
            live=live,
            req=req,
            model_id=model_id,
            model_path=str(model_path),
            protocol_info=protocol_info,
            params=params or {},
            outputs=list(outputs or []),
            solver_plots_dir=plots_dir,
        )
        if remote:
            self._attach_remote_plots(remote["result"], model_id, plots_token)
            return self.finish_run(
                remote["result"], remote.get("warnings"),
                experiments=_n_experiments(protocol_info),
            )

        model_type, solver, fell_back = self.live_backend()
        with solver_yield.holding(self._lock):
            cache_key = (model_id, model_type, solver)
            # See simulate(): an edited model file invalidates what was built
            # from it, protocol binding included.
            self._drop_if_model_changed(cache_key, model_path)
            runner = self._runners.get(cache_key)
            if runner is None:
                try:
                    runner = self.runner_factory(
                        model_path=str(model_path),
                        dt=self.dt_for(model_id),
                        solver_info=self.run_solver_info(solver, model_id),
                        model_type=model_type,
                        solver=solver,
                    )
                except Exception as exc:  # noqa: BLE001 - re-raised with context
                    raise self.construction_error(
                        exc, model_type, experiments=_n_experiments(protocol_info)
                    ) from exc
                self._runners[cache_key] = runner

            # Bind any time-varying protocol traces onto the helper before the
            # run. set_protocol_info recreates the simulation with the `pace`
            # binding, so only call it when the protocol actually changed.
            if self._runner_protocol_info.get(cache_key) is not protocol_info:
                bind_protocol(runner, protocol_info)
                self._runner_protocol_info[cache_key] = protocol_info

            names = list(params.keys()) if params else None
            vals = [params[n] for n in names] if names else None
            evaluate = _unlogged_outputs(runner.get_var2idx_dict(), outputs)
            evaluated: list = []

            # run_protocols raises a bare "Protocol simulation failed." while the
            # helper prints the actual solver error, so without capturing stdout
            # this reached the browser as a bodyless 500 (issue #138).
            stop = req and req.stop
            try:
                # See simulate(): CA's stiffness check is a warning, not a print.
                with self._live_run(req, getattr(runner, "sim_helper", None)), \
                        _warnings.catch_warnings(record=True) as caught, _tee_stdout() as tee:
                    _force_solver_warnings()
                    # CA's own executor rather than run_protocols: it is what
                    # paramID scores from, and it keeps the subexperiments
                    # apart instead of joining them (#181).
                    results_by_sub, t_list, time_by_sub, evaluated = _run_protocol_evaluating(
                        runner, protocol_info, names, vals, evaluate
                    )
                    if results_by_sub is None:
                        t_list, res_list, _sim_times = runner.run_protocols(
                            str(model_path),
                            protocol_info=protocol_info,
                            id_param_names=names,
                            id_param_vals=vals,
                        )
                    else:
                        res_list = join_subexperiments(
                            results_by_sub, t_list, protocol_info,
                            self.dt_for(model_id)
                        )
            except Exception as exc:  # noqa: BLE001 - re-raised with context below
                self._raise_if_stopped(stop)
                raise SimulationError(
                    self.describe_exception(
                        exc, tee.getvalue(), experiments=_n_experiments(protocol_info)
                    )
                ) from exc
            var2idx = runner.get_var2idx_dict()

        # Resolve each requested output name once against var2idx.
        key_for = {var: _resolve_output_key(var2idx, var) for var in outputs}

        experiments = []
        for exp_idx, t in enumerate(t_list):
            res = res_list[exp_idx]
            exp_outputs: dict[str, list[float]] = {}
            for var in outputs:
                key = key_for.get(var)
                if key is None or res is None:
                    continue
                idx = var2idx[key]
                if idx >= len(res):
                    continue
                exp_outputs[var] = [float(v) for v in res[idx]]
            time = [float(v) for v in t] if t is not None else []
            experiments.append({"time": time, "outputs": exp_outputs})

        # The segments, for scoring. The plots still get one trace per
        # experiment; a data_item is scored against the subexperiment it names.
        subexperiments = (
            _subexperiment_outputs(
                results_by_sub, protocol_info, outputs, key_for, var2idx, time_by_sub
            )
            if results_by_sub is not None
            else []
        )
        _merge_evaluated(experiments, subexperiments, time_by_sub, protocol_info, evaluated,
                         self.dt_for(model_id))

        out: dict = {"experiments": experiments}
        if subexperiments:
            out["subexperiments"] = subexperiments
        # The protocol runner drives the same helper the single-run path uses, so
        # the model's own figures come from there.
        self._attach_local_plots(
            out, model_id, getattr(runner, "sim_helper", None), plots_token
        )
        if fell_back:
            out["backend_fallback"] = {
                "requested": fell_back,
                "used": model_type,
                "solver": solver,
            }
        return self.finish_run(
            out, _warning_texts(caught), experiments=_n_experiments(protocol_info)
        )


# Module-level singleton shared by the FastAPI routes.
engine = SimulationEngine()
