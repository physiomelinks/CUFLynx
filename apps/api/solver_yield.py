"""Let an in-process Myokit solve share the server with the requests it is serving (#780).

Myokit's CVODE loop holds the GIL for 100 steps at a time and gives it up only between those
chunks. While a live run solves in this process, every blocking call another request makes (a
file read, a stat) gives the GIL up and then waits a whole chunk, or CPython's 5 ms switch
interval, to get it back: a request that reads many files (``GET /api/workflow``) waited for the
whole solve.

:func:`install` gives every in-process ``myokit.Simulation.run`` and ``.pre`` (a protocol's
offline warm-up) a progress reporter, around any the caller gave, such as the engine's stop of a
live run. Myokit calls it between chunks. While another request is being served
(:func:`request` counts them, leaving out those waiting for the engine's lock,
:func:`holding`), it pauses the solve for as long as the solve last ran, so each gets about half
the time; with no other request the solve runs as before. The results do not change: Myokit
takes the same steps whether or not a reporter watches them.
"""

from __future__ import annotations

import contextlib
import contextvars
import functools
import threading
import time

#: The solve runs at least this long between pauses, and pauses as long as it ran, up to
#: :data:`PAUSE_MAX_S`. Long enough that a paused request does many blocking calls per pause.
RUN_S = 0.005
PAUSE_MAX_S = 0.1

# the Simulation methods that solve, and where progress comes in their positional arguments
# (counting duration as 0): run(duration, log, log_interval, log_times, sensitivities,
# apd_variable, apd_threshold, progress, msg) and pre(duration, progress, msg), the offline
# warm-up of a protocol's offline_pre_time
_PROGRESS_POSITIONS = {"run": 7, "pre": 1}

_lock = threading.Lock()
_in_flight = 0  # HTTP requests being served
_solving = 0  # of those, the ones inside a Myokit run
# set while a request is served; the endpoint's thread sees it (a copy of the request's context)
_serving = contextvars.ContextVar("serving", default=False)
# set inside a wrapped solve, so a solve that calls another (a subclass's pre calling run) is
# given one reporter and counted once
_in_solve = contextvars.ContextVar("in_solve", default=False)


@contextlib.contextmanager
def request():
    """Count an HTTP request as being served while the block runs."""
    _count("_in_flight", 1)
    token = _serving.set(True)
    try:
        yield
    finally:
        _serving.reset(token)
        _count("_in_flight", -1)


@contextlib.contextmanager
def holding(lock):
    """Hold ``lock`` (the engine's, which a solve keeps while it runs) while the block runs.
    While the request waits for it, the request is not counted as another one: it waits for
    the solve and cannot use the time a pause would give it."""
    if not lock.acquire(blocking=False):
        step = int(_serving.get())
        _count("_in_flight", -step)
        try:
            lock.acquire()
        finally:
            _count("_in_flight", step)
    try:
        yield
    finally:
        lock.release()


def _count(name: str, step: int) -> None:
    with _lock:
        globals()[name] += step


def others_waiting() -> bool:
    """Whether some request is being served besides the ones running a solve."""
    return _in_flight > _solving


class Pause:
    """Myokit's progress reporter (with :class:`myokit.ProgressReporter`, :func:`install`):
    pauses the solve between Myokit's chunks while another request is being served, then
    passes each call on to the reporter the caller gave, if any (whose ``False`` still stops
    the run)."""

    def __init__(self, inner=None):
        self._inner = inner
        self._ran_from = time.monotonic()

    def enter(self, msg=None):
        self._ran_from = time.monotonic()
        if self._inner is not None:
            self._inner.enter(msg)

    def exit(self):
        if self._inner is not None:
            self._inner.exit()

    def update(self, progress):
        ran = time.monotonic() - self._ran_from
        if not others_waiting():
            self._ran_from += ran
        elif ran >= RUN_S:
            time.sleep(min(ran, PAUSE_MAX_S))
            self._ran_from = time.monotonic()
        return True if self._inner is None else self._inner.update(progress)


def install() -> None:
    """Wrap ``myokit.Simulation.run`` and ``.pre`` (once) so every solve's reporter is a
    :class:`Pause` (around the caller's own, if it gave one)."""
    try:
        import myokit  # noqa: PLC0415
    except ImportError:  # nothing to share with: no Myokit solve can run here
        return

    reporter = type("PauseReporter", (Pause, myokit.ProgressReporter), {})
    for name, position in _PROGRESS_POSITIONS.items():
        solve = getattr(myokit.Simulation, name)
        if not getattr(solve, "shares_gil", False):
            setattr(myokit.Simulation, name, _shared(solve, position, reporter))


def _shared(solve, position, reporter):
    @functools.wraps(solve)
    def shared(self, *args, **kwargs):
        if _in_solve.get():
            return solve(self, *args, **kwargs)
        if len(args) > position:
            args = (*args[:position], reporter(args[position]), *args[position + 1:])
        else:
            kwargs["progress"] = reporter(kwargs.get("progress"))
        step = int(_serving.get())  # a solve serving no request leaves the count alone
        _count("_solving", step)
        token = _in_solve.set(True)
        try:
            return solve(self, *args, **kwargs)
        finally:
            _in_solve.reset(token)
            _count("_solving", -step)

    shared.shares_gil = True
    return shared
