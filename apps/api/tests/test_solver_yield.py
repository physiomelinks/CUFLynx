"""An in-process Myokit solve pauses between its chunks while another request is served (#780)."""

import contextlib
import inspect
import os
import sys
import threading
import time
import types

import pytest

import solver_yield


@pytest.fixture(autouse=True)
def no_requests(monkeypatch):
    monkeypatch.setattr(solver_yield, "_in_flight", 0)
    monkeypatch.setattr(solver_yield, "_solving", 0)


@pytest.fixture
def fake_myokit(monkeypatch):
    """A myokit whose Simulation.run records the reporter it is given and whether another
    request was waiting while it ran."""
    seen = []

    class ProgressReporter:
        pass

    class Simulation:
        def run(self, duration, log=None, log_interval=None, log_times=None, sensitivities=None,
                apd_variable=None, apd_threshold=None, progress=None, msg="Running simulation"):
            seen.append({"progress": progress, "others_waiting": solver_yield.others_waiting()})
            return duration

        def pre(self, duration, progress=None, msg="Pre-pacing simulation"):
            seen.append({"progress": progress, "others_waiting": solver_yield.others_waiting(),
                         "pre": True})
            return duration

    fake = types.SimpleNamespace(ProgressReporter=ProgressReporter, Simulation=Simulation)
    monkeypatch.setitem(sys.modules, "myokit", fake)
    return fake, seen


@pytest.fixture
def clock(monkeypatch):
    """solver_yield's clock, moved by hand, and the pauses it asks for."""
    now, pauses = [100.0], []
    monkeypatch.setattr(solver_yield.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(solver_yield.time, "sleep", pauses.append)
    return now, pauses


def test_a_request_is_counted_while_it_is_served():
    assert not solver_yield.others_waiting()
    with solver_yield.request():
        assert solver_yield.others_waiting()
    assert not solver_yield.others_waiting()


def test_the_solve_pauses_only_while_another_request_waits(clock):
    now, pauses = clock
    pause = solver_yield.Pause()
    now[0] += 1.0
    assert pause.update(0.5) is True and pauses == []  # nobody waiting: no pause, however long
    with solver_yield.request():
        now[0] += solver_yield.RUN_S / 2
        pause.update(0.6)
        assert pauses == []  # ran less than RUN_S since the last pause
        now[0] += 0.02
        pause.update(0.7)
        assert pauses == [pytest.approx(0.02 + solver_yield.RUN_S / 2)]  # as long as it ran
        now[0] += 5.0
        pause.update(0.8)
        assert pauses[-1] == solver_yield.PAUSE_MAX_S


def test_install_gives_each_run_a_reporter_once(fake_myokit):
    fake, seen = fake_myokit
    solver_yield.install()
    solver_yield.install()
    assert fake.Simulation().run(2.0, log="log") == 2.0
    reporter = seen[-1]["progress"]
    assert isinstance(reporter, solver_yield.Pause) and isinstance(reporter, fake.ProgressReporter)
    assert reporter.update(0.5) is True
    assert fake.Simulation.run.__wrapped__.__name__ == "run"  # wrapped once


def test_an_offline_warm_up_shares_the_server_too(fake_myokit):
    """A protocol's offline_pre_time warms up through Simulation.pre, not run."""
    fake, seen = fake_myokit
    solver_yield.install()

    class Stop:
        def update(self, progress):
            return False

    for pre in (lambda sim, stop: sim.pre(1.0, progress=stop),
                lambda sim, stop: sim.pre(1.0, stop, "msg")):
        with solver_yield.request():  # the warm-up's own request is not another one
            assert pre(fake.Simulation(), Stop()) == 1.0
        assert seen[-1]["pre"] and seen[-1]["others_waiting"] is False
        reporter = seen[-1]["progress"]
        assert isinstance(reporter, solver_yield.Pause)
        assert reporter.update(0.5) is False  # the caller's stop still stops it
    assert fake.Simulation.pre.__wrapped__.__name__ == "pre"


def test_a_solve_calling_another_is_counted_once(fake_myokit, monkeypatch):
    """A Simulation whose pre calls run (a subclass might) is one solve: one reporter, counted
    once, so it still sees another request being served."""
    fake, seen = fake_myokit
    counts = []
    monkeypatch.setattr(fake.Simulation, "pre",
                        lambda self, duration, progress=None, msg="": (
                            counts.append(solver_yield._solving), self.run(duration))[1])
    solver_yield.install()
    held, done = threading.Event(), threading.Event()

    def another_request():
        with solver_yield.request():
            held.set()
            done.wait(5)

    other = threading.Thread(target=another_request)
    other.start()
    held.wait(5)
    try:
        with solver_yield.request():
            fake.Simulation().pre(1.0)
    finally:
        done.set()
        other.join()
    assert counts == [1]
    assert seen[-1]["progress"] is None  # run, inside pre, gets no second reporter
    assert seen[-1]["others_waiting"] is True


def test_a_reporter_the_caller_gave_still_hears_every_call(fake_myokit):
    """The engine stops a live run with a reporter of its own (#735): it is kept, inside."""
    fake, seen = fake_myokit
    solver_yield.install()
    calls = []

    class Stop:
        def enter(self, msg=None):
            calls.append(("enter", msg))

        def exit(self):
            calls.append(("exit",))

        def update(self, progress):
            calls.append(("update", progress))
            return False  # stop the run

    for run in (lambda sim, stop: sim.run(1.0, progress=stop),
                lambda sim, stop: sim.run(1.0, None, None, None, None, None, None, stop, "msg")):
        calls.clear()
        run(fake.Simulation(), Stop())
        reporter = seen[-1]["progress"]
        assert isinstance(reporter, solver_yield.Pause)
        reporter.enter("job")
        assert reporter.update(0.5) is False
        reporter.exit()
        assert calls == [("enter", "job"), ("update", 0.5), ("exit",)]


@pytest.mark.parametrize("engine_first", [False, True])
def test_a_live_run_stops_and_pauses_under_both_wrappers(fake_myokit, clock, monkeypatch,
                                                         engine_first):
    """The engine's stop hook (#735) and the pause are both laid over Simulation.run: in
    either order the solve is given a reporter that pauses while another request is served
    and stops once the live run is stopped."""
    import engine  # noqa: PLC0415

    fake, seen = fake_myokit
    now, pauses = clock
    steps = [lambda: engine._hook_stop(fake.Simulation), solver_yield.install]
    for step in (steps if engine_first else steps[::-1]):
        step()
    stop = threading.Event()
    monkeypatch.setattr(engine._thread_live_stop, "event", stop, raising=False)
    fake.Simulation().run(1.0)
    reporter = seen[-1]["progress"]
    reporter.enter("job")
    now[0] += 0.01
    monkeypatch.setattr(solver_yield, "_in_flight", 1)
    assert reporter.update(0.5) is True
    assert pauses == [pytest.approx(0.01)]
    stop.set()
    assert reporter.update(0.6) is False


def test_a_solve_waits_for_other_requests_only(fake_myokit):
    fake, seen = fake_myokit
    solver_yield.install()
    with solver_yield.request():  # the request the solve serves is not another one
        fake.Simulation().run(1.0)
    assert seen[-1]["others_waiting"] is False

    held, done = threading.Event(), threading.Event()

    def another_request():
        with solver_yield.request():
            held.set()
            done.wait(5)

    other = threading.Thread(target=another_request)
    other.start()
    held.wait(5)
    try:
        with solver_yield.request():  # a solve serving a request, another being served
            fake.Simulation().run(1.0)
        assert seen[-1]["others_waiting"] is True
        # a solve serving no request (a background thread) never hides one being served
        background = threading.Thread(target=lambda: fake.Simulation().run(1.0))
        background.start()
        background.join()
        assert seen[-1]["others_waiting"] is True
    finally:
        done.set()
        other.join()


def test_a_request_waiting_for_the_lock_is_not_counted():
    """A request queued behind the solve (on the engine's lock) cannot use a pause."""
    lock = threading.Lock()
    with solver_yield.holding(lock):  # free: taken at once
        assert lock.locked()
    assert not lock.locked()

    lock.acquire()  # the solve holds it
    waiting, got = threading.Event(), threading.Event()

    def queued_request():
        with solver_yield.request():
            waiting.set()
            with solver_yield.holding(lock):
                got.set()

    queued = threading.Thread(target=queued_request)
    queued.start()
    waiting.wait(5)
    time.sleep(0.05)
    try:
        assert not got.is_set()
        assert not solver_yield.others_waiting()
    finally:
        lock.release()
        queued.join(5)
    assert got.is_set() and not solver_yield.others_waiting()


def test_a_second_live_run_queued_behind_a_solve_does_not_slow_it(fake_myokit, monkeypatch):
    """Two in-process live runs: the first solves while the second waits for the engine;
    the first sees no other request, so it never pauses for the second."""
    import engine as engine_mod  # noqa: PLC0415
    from conftest import FakeHelper  # noqa: PLC0415

    fake, seen = fake_myokit
    solver_yield.install()
    solving, release = threading.Event(), threading.Event()

    class BlockingHelper(FakeHelper):
        def run(self):  # the first run solves once the second is queued
            if not solving.is_set():
                solving.set()
                release.wait(5)
            fake.Simulation().run(1.0)
            return True

    eng = engine_mod.SimulationEngine()
    monkeypatch.setattr(eng, "_worker_call", lambda *a, **k: None)
    monkeypatch.setattr(eng, "live_backend", lambda: ("cellml", "CVODE_myokit", False))
    monkeypatch.setattr(eng, "_drop_if_model_changed", lambda *a: None)
    eng.helper_factory = lambda **kwargs: BlockingHelper()

    def live_run():
        with solver_yield.request():
            eng.simulate(model_id="m", model_path="p", params={}, sim_time=1.0,
                         pre_time=0.0, outputs=["a"], live=True)

    first = threading.Thread(target=live_run)
    first.start()
    solving.wait(5)
    second = threading.Thread(target=live_run)
    second.start()
    time.sleep(0.1)  # the second is now waiting for the engine
    release.set()
    first.join(5)
    second.join(5)
    assert [run["others_waiting"] for run in seen] == [False, False]


def test_every_request_is_counted_while_served(client, monkeypatch):
    counted = []

    class Recording:
        def __enter__(self):
            counted.append(solver_yield._in_flight)

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(solver_yield, "request", Recording)
    assert client.get("/api/health").status_code == 200
    assert counted == [0]


@pytest.mark.integration
def test_file_calls_answer_at_once_while_an_in_process_solve_runs(requires_simulation):
    """The blocking calls of a request (stats here; GET /api/workflow makes thousands) each
    waited a whole Myokit chunk of the solve another request runs: a few a second here, minutes
    for a describe on a large model. Counted over one second of the solve, without the reporter
    (Myokit's own run, unwrapped), with it, and during an offline warm-up (pre)."""
    import myokit

    import engine  # noqa: PLC0415

    solver_yield.install()
    engine._hook_stop(myokit.Simulation)  # laid over the pause, as after any live run (#735)
    model = myokit.Model()
    comp = model.add_component("c")
    t = comp.add_variable("t")
    t.set_rhs(0)
    t.set_binding("time")
    # one state whose right-hand side costs ~20000 sines, so each 100-step chunk is long
    groups = 200
    for g in range(groups):
        comp.add_variable(f"s{g}").set_rhs(" + ".join(
            f"sin({n} * t) / {n * n}" for n in range(g * 100 + 1, g * 100 + 101)))
    x = comp.add_variable("x")
    x.promote(0.0)
    x.set_rhs("-x + " + " + ".join(f"s{g}" for g in range(groups)))
    sim = myokit.Simulation(model)
    sim.set_max_step_size(1e-4)

    def stats_during_solve(solve):
        """os.stat calls another request makes over one second of ``solve``, which runs until
        they are counted, however fast the machine, then is stopped by its reporter."""
        sim.reset()
        counted, deadline = threading.Event(), time.monotonic() + 60.0

        class StopWhenCounted(myokit.ProgressReporter):
            def enter(self, msg=None):
                pass

            def exit(self):
                pass

            def update(self, progress):  # stops after 60 s too, so a test that fails ends
                return not counted.is_set() and time.monotonic() < deadline

        def serve_a_live_run():
            with solver_yield.request():
                with contextlib.suppress(myokit.SimulationCancelledError):
                    solve(sim, 1000.0, StopWhenCounted())

        thread = threading.Thread(target=serve_a_live_run)
        thread.start()
        time.sleep(0.5)
        with solver_yield.request():
            done, end = 0, time.monotonic() + 1.0
            while time.monotonic() < end:
                os.stat(os.path.dirname(__file__))
                done += 1
        assert thread.is_alive(), "the solve ended before the calls were timed"
        counted.set()
        thread.join()
        return done

    def run(solve):
        return lambda sim, duration, stop: solve(sim, duration, log=myokit.LOG_NONE,
                                                 progress=stop)

    unshared = stats_during_solve(run(inspect.unwrap(myokit.Simulation.run)))  # Myokit's own
    shared = stats_during_solve(run(myokit.Simulation.run))
    warm_up = stats_during_solve(  # a protocol's offline warm-up
        lambda sim, duration, stop: myokit.Simulation.pre(sim, duration, progress=stop))
    assert shared > 4 * unshared, (shared, unshared)
    assert warm_up > 4 * unshared, (warm_up, unshared)
