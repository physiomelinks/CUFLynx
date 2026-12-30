"""A newer live run stops an older one that is still running, and a live run can
be cancelled.

The worker serves one request at a time. A model whose live run takes minutes (an
enterocyte's whole cell: 1100 s of model time at MaximumStep 0.001, ~230 s) used
to hold every later click behind it, so the plots of the next model clicked said
"Simulating..." for minutes. A live run that has waited ``SUPERSEDE_AFTER`` behind
another live run now stops it; the stopped request answers 409 ``superseded``.
"""

from __future__ import annotations

import sys
import textwrap
import threading
import time

import engine as engine_mod
import pytest
import sim_worker
from conftest import LV_MODEL_PATH, upload_model
from sim_worker import SimWorker, WorkerGone, WorkerSkipped, WorkerStopped, worker_settings

SETTINGS = worker_settings(
    ca_src="", dt=0.01, model_type="cellml", solver="CVODE_myokit", solver_info={}
)


@pytest.fixture
def sleepy_worker(tmp_path, monkeypatch):
    """A worker that sleeps ``sleep`` seconds before answering each request."""
    script = tmp_path / "sim_worker_runner.py"
    script.write_text(
        textwrap.dedent(
            '''
            import json, os, sys, time
            wire = os.fdopen(os.dup(sys.stdout.fileno()), "w")
            sys.stdout = sys.stderr
            for line in sys.stdin:
                if not line.strip():
                    continue
                msg = json.loads(line)
                if msg.get("op") == "shutdown":
                    break
                time.sleep(float(msg.get("sleep") or 0))
                wire.write(json.dumps({
                    "id": msg.get("id"), "ok": True,
                    "result": {"model_id": msg.get("model_id"), "pid": os.getpid()},
                    "captured": "",
                }) + "\\n")
                wire.flush()
            '''
        )
    )
    monkeypatch.setattr(sim_worker, "runner_path", lambda name: script)
    monkeypatch.setattr(sim_worker, "SUPERSEDE_AFTER", 0.3)
    return script


def _in_thread(fn, *args, ready=None, **kwargs):
    """Run ``fn`` on a thread; returns (thread, box) with box["value"] or box["error"].

    ``ready``: a condition to wait for (up to 10 s) before returning, such as the run
    being in flight; without one, a short fixed wait. A fixed wait is not enough where
    the call first starts the worker process, which a slow CI runner can take longer
    over."""
    box = {}

    def run():
        try:
            box["value"] = fn(*args, **kwargs)
        except BaseException as exc:  # noqa: BLE001 - handed back to the test
            box["error"] = exc

    t = threading.Thread(target=run, daemon=True)
    t.start()
    if ready is None:
        time.sleep(0.15)  # let it reach the worker before the next request
        return t, box
    deadline = time.monotonic() + 10
    while not ready():
        assert time.monotonic() < deadline, "the call never got to the worker"
        time.sleep(0.01)
    return t, box


def _live_in_flight(get_worker):
    """A ``ready`` condition: the worker ``get_worker()`` returns is running a live call."""
    return lambda: (w := get_worker()) is not None and bool(w._in_flight_live)


def test_a_newer_live_run_stops_a_long_one(sleepy_worker):
    worker = SimWorker(sys.executable, SETTINGS, timeout=30)
    worker.start()
    try:
        t, box = _in_thread(worker.call, "run_protocol", live=True, model_id="whole_cell", sleep=20,
                            ready=_live_in_flight(lambda: worker))
        started = time.monotonic()
        with pytest.raises(WorkerGone):
            worker.call("run_protocol", live=True, model_id="channel", sleep=0)
        t.join(5)
        assert isinstance(box.get("error"), WorkerStopped)
        assert box["error"].reason == "superseded"
        assert time.monotonic() - started < 5, "the newer run must not wait for the old one"
        assert not worker.alive
    finally:
        worker.stop()


def test_a_short_live_run_finishes_and_keeps_the_worker(sleepy_worker):
    """Stopping the worker throws away every compiled model, so a run that ends
    within the grace period is waited for."""
    worker = SimWorker(sys.executable, SETTINGS, timeout=30)
    worker.start()
    try:
        t, box = _in_thread(worker.call, "run_protocol", live=True, model_id="a", sleep=0.1)
        second = worker.call("run_protocol", live=True, model_id="b", sleep=0)
        t.join(5)
        assert box["value"]["ok"] is True
        assert second["result"]["pid"] == box["value"]["result"]["pid"]
        assert worker.alive
    finally:
        worker.stop()


def test_a_stopped_queued_live_run_does_not_supersede_the_one_ahead(sleepy_worker):
    """B waits behind A's live run and its page leaves: when B's wait runs out it is
    skipped, and A's run still finishes on the same worker."""
    worker = SimWorker(sys.executable, SETTINGS, timeout=30)
    worker.start()
    try:
        a, a_box = _in_thread(worker.call, "run_protocol", live=True, model_id="a", sleep=1,
                              ready=_live_in_flight(lambda: worker))
        stop_b = threading.Event()
        b, b_box = _in_thread(worker.call, "run_protocol", live=True, stop=stop_b,
                              model_id="b", sleep=0, ready=lambda: True)
        stop_b.set()
        b.join(5)
        a.join(5)
        assert isinstance(b_box.get("error"), WorkerSkipped)
        assert a_box.get("value", {}).get("ok") is True, a_box
        assert worker.alive
    finally:
        worker.stop()


def test_a_live_run_does_not_stop_other_work(sleepy_worker):
    """A cost-sensitivity loop or an emulator prediction is not a live run: a
    live run waits for it rather than stopping it."""
    worker = SimWorker(sys.executable, SETTINGS, timeout=30)
    worker.start()
    try:
        t, box = _in_thread(worker.call, "simulate", model_id="a", sleep=0.8)
        assert worker.call("run_protocol", live=True, model_id="b", sleep=0)["ok"] is True
        t.join(5)
        assert box["value"]["ok"] is True
        assert worker.alive
    finally:
        worker.stop()


def test_a_live_run_can_be_cancelled(sleepy_worker):
    worker = SimWorker(sys.executable, SETTINGS, timeout=30)
    worker.start()
    try:
        assert worker.interrupt("cancelled") is False, "nothing in flight"
        t, box = _in_thread(worker.call, "run_protocol", live=True, model_id="a", sleep=20,
                            ready=_live_in_flight(lambda: worker))
        assert worker.interrupt("cancelled") is True
        t.join(5)
        assert isinstance(box.get("error"), WorkerStopped)
        assert box["error"].reason == "cancelled"
    finally:
        worker.stop()


@pytest.fixture
def engine_with_worker(sleepy_worker, monkeypatch):
    monkeypatch.setattr(engine_mod, "_interpreter_prefix", lambda p: "/pretend/venv")
    engine_mod.engine.worker_python = sys.executable
    yield engine_mod.engine
    engine_mod.engine._live_requests.clear()  # those _register() made
    engine_mod.engine.worker_python = None
    engine_mod.engine.reset()


def test_the_engine_restarts_the_worker_for_the_newer_run(engine_with_worker):
    eng = engine_with_worker
    t, box = _in_thread(eng._worker_call, "run_protocol", {}, live=True, model_id="whole_cell", sleep=20,
                        ready=_live_in_flight(lambda: eng._worker))
    reply = eng._worker_call("run_protocol", {}, live=True, model_id="channel", sleep=0)
    t.join(5)
    assert reply["result"]["model_id"] == "channel"
    assert isinstance(box.get("error"), engine_mod.LiveRunStopped)
    assert box["error"].reason == "superseded"
    assert eng._worker is not None and eng._worker.alive


def test_cancel_live_stops_the_run_in_flight(engine_with_worker):
    eng = engine_with_worker
    assert eng.cancel_live() is False
    t, box = _in_thread(eng._worker_call, "run_protocol", {}, live=True, req=_register(eng, None),
                        model_id="a", sleep=20, ready=_live_in_flight(lambda: eng._worker))
    assert eng.cancel_live() is True
    t.join(5)
    assert box["error"].reason == "cancelled"
    # The next run gets a fresh worker.
    assert eng._worker_call("run_protocol", {}, live=True, model_id="a", sleep=0)["result"]


def test_a_stopped_live_run_answers_409_naming_why(client, monkeypatch):
    model_id = upload_model(client, LV_MODEL_PATH)["model_id"]

    def stopped(**kwargs):
        assert kwargs.get("live") is True, "the plots' run must be marked live"
        raise engine_mod.LiveRunStopped("superseded")

    monkeypatch.setattr(engine_mod.engine, "run_protocol", stopped)
    resp = client.post(
        "/api/protocol/run",
        json={"model_id": model_id, "params": {}, "protocol_info": {"sim_times": [[1.0]], "pre_times": [0.0]}},
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"]["stopped"] == "superseded"


def test_cancel_with_no_run_in_flight_says_so(client):
    body = client.post("/api/simulate/cancel").json()
    assert body["cancelled"] is False
    assert "No stoppable live run" in body["reason"]


def _register(eng, page, run=None):
    req = engine_mod._LiveRequest(page, run)
    eng._live_requests.append(req)
    return req


def test_a_queued_live_run_of_a_page_that_left_is_never_sent(engine_with_worker):
    eng = engine_with_worker
    busy, _ = _in_thread(eng._worker_call, "run_protocol", {}, model_id="analysis", sleep=1,
                         ready=lambda: eng._worker is not None and eng._worker._lock.locked())
    worker = eng._worker
    t, box = _in_thread(eng._worker_call, "run_protocol", {}, live=True,
                        req=_register(eng, "tab-a"), model_id="whole_cell", sleep=20)
    assert eng.cancel_live(page="tab-a") is True
    busy.join(5)
    t.join(5)
    assert not t.is_alive(), "the left page's run was sent"
    assert isinstance(box.get("error"), engine_mod.LiveRunStopped)
    assert box["error"].reason == "cancelled"
    assert eng._worker is worker and worker.alive, "the worker is kept"


def test_a_page_stops_its_own_worker_run_not_the_one_ahead(engine_with_worker, monkeypatch):
    """B queued behind A: B leaving does not stop A's run, and A leaving does."""
    monkeypatch.setattr(sim_worker, "SUPERSEDE_AFTER", 30)
    eng = engine_with_worker
    a, a_box = _in_thread(eng._worker_call, "run_protocol", {}, live=True,
                          req=_register(eng, "tab-a"), model_id="a", sleep=20,
                          ready=_live_in_flight(lambda: eng._worker))
    b, b_box = _in_thread(eng._worker_call, "run_protocol", {}, live=True,
                          req=_register(eng, "tab-b"), model_id="b", sleep=0)
    assert eng.cancel_live(page="tab-b") is True
    time.sleep(0.3)
    assert a.is_alive(), a_box
    assert eng.cancel_live(page="tab-a") is True
    a.join(5)
    b.join(5)
    assert a_box["error"].reason == "cancelled"
    assert b_box["error"].reason == "cancelled"


def test_dropping_waiting_runs_leaves_the_workers_run_in_flight(engine_with_worker, monkeypatch):
    """A left workflow tab's run waiting for the worker is never sent; one already sent goes on."""
    monkeypatch.setattr(sim_worker, "SUPERSEDE_AFTER", 30)
    eng = engine_with_worker
    a, a_box = _in_thread(eng._worker_call, "run_protocol", {}, live=True,
                          req=_register(eng, "tab-a", 1), model_id="a", sleep=1,
                          ready=_live_in_flight(lambda: eng._worker))
    worker = eng._worker
    b, b_box = _in_thread(eng._worker_call, "run_protocol", {}, live=True,
                          req=_register(eng, "tab-a", 2), model_id="b", sleep=20)
    assert eng.drop_waiting("tab-a", [1, 2]) == [2]
    a.join(10)
    b.join(10)
    assert a_box["value"]["result"]["model_id"] == "a", a_box
    assert b_box["error"].reason == "cancelled"
    assert eng._worker is worker and worker.alive


def test_a_run_waiting_again_after_its_worker_stopped_can_be_dropped(engine_with_worker, monkeypatch):
    """A run whose turn came on a stopped worker waits for the new one, so it is not solving."""
    eng = engine_with_worker
    a, a_box = _in_thread(eng._worker_call, "run_protocol", {}, live=True, model_id="a", sleep=20,
                          ready=_live_in_flight(lambda: eng._worker))
    acquire, taken = eng._acquire_worker, []

    def acquire_busy(model_id):
        worker = acquire(model_id)
        if model_id == "b" and worker is not first and not taken:
            worker._lock.acquire()  # another request is ahead on the new worker
            taken.append(worker)
        return worker

    first = eng._worker
    monkeypatch.setattr(eng, "_acquire_worker", acquire_busy)
    b, b_box = _in_thread(eng._worker_call, "run_protocol", {}, live=True,
                          req=_register(eng, "tab-a", 2), model_id="b", sleep=0,
                          ready=lambda: taken)
    try:
        assert eng.drop_waiting("tab-a", [2]) == [2]
    finally:
        taken[0]._lock.release()
    a.join(5)
    b.join(5)
    assert a_box["error"].reason == "superseded"
    assert b_box["error"].reason == "cancelled"


def _two_waiting(eng, monkeypatch, newer_sleep):
    """``b`` then ``c`` waiting behind ``a``; once ``a`` is stopped, ``c`` is first on the new worker."""
    a = _in_thread(eng._worker_call, "run_protocol", {}, live=True, model_id="a", sleep=20,
                   ready=_live_in_flight(lambda: eng._worker))
    first, acquire = eng._worker, eng._acquire_worker

    def acquire_after_c(model_id):
        worker = acquire(model_id)
        deadline = time.monotonic() + 5
        while model_id == "b" and worker is not first and not worker._in_flight_live:
            if time.monotonic() > deadline or c_box:
                break
            time.sleep(0.01)
        return worker

    c_box = {}
    monkeypatch.setattr(eng, "_acquire_worker", acquire_after_c)
    b = _in_thread(eng._worker_call, "run_protocol", {}, live=True, model_id="b", sleep=0)
    c, c_box = _in_thread(eng._worker_call, "run_protocol", {}, live=True, model_id="c",
                          sleep=newer_sleep)
    return first, a, b, (c, c_box)


def test_an_older_waiting_run_gives_way_to_the_newer_one(engine_with_worker, monkeypatch):
    """Two runs wait when the worker is stopped (#843): the older never stops the newer."""
    monkeypatch.setattr(sim_worker, "SUPERSEDE_AFTER", 0.6)
    _, (a, a_box), (b, b_box), (c, c_box) = _two_waiting(engine_with_worker, monkeypatch, 2)
    for t in (a, b, c):
        t.join(10)
    assert a_box["error"].reason == "superseded"
    assert isinstance(b_box.get("error"), engine_mod.LiveRunStopped), b_box
    assert b_box["error"].reason == "superseded"
    assert c_box["value"]["result"]["model_id"] == "c", c_box


def test_a_waiting_run_starts_however_often_the_run_ahead_is_stopped(engine_with_worker, monkeypatch):
    monkeypatch.setattr(sim_worker, "SUPERSEDE_AFTER", 30)
    eng = engine_with_worker
    first, (a, a_box), (b, b_box), (c, c_box) = _two_waiting(eng, monkeypatch, 20)
    assert first.interrupt("cancelled")
    deadline = time.monotonic() + 5
    while eng._worker in (None, first) or not eng._worker._in_flight_live:
        assert time.monotonic() < deadline, "c never got to the new worker"
        time.sleep(0.01)
    time.sleep(0.3)  # b waits behind it
    assert eng._worker.interrupt("cancelled")
    for t in (a, b, c):
        t.join(10)
    assert a_box["error"].reason == c_box["error"].reason == "cancelled"
    assert b_box["value"]["result"]["model_id"] == "b", b_box


def test_a_stop_that_lands_after_its_run_ended_does_not_stop_the_next(sleepy_worker, monkeypatch):
    """The next run, sent before the worker died, was not the one stopped: it starts again."""
    worker = SimWorker(sys.executable, SETTINGS, timeout=30)
    worker.start()
    try:
        a, a_box = _in_thread(worker.call, "run_protocol", live=True, model_id="a", sleep=0.3,
                              ready=_live_in_flight(lambda: worker))
        kill = worker._proc.kill
        monkeypatch.setattr(worker._proc, "kill", lambda: None)
        assert worker.interrupt("superseded")
        a.join(5)
        assert a_box["value"]["ok"] is True
        b, b_box = _in_thread(worker.call, "run_protocol", live=True, model_id="b", sleep=20,
                              ready=_live_in_flight(lambda: worker))
        kill()
        b.join(5)
        assert isinstance(b_box["error"], WorkerGone), b_box
    finally:
        worker.stop()


@pytest.mark.parametrize("by", ["a waiting run", "its stop event"])
def test_a_stop_leaves_a_newer_run_that_starts_just_before_it_alone(sleepy_worker, monkeypatch, by):
    """The run to stop ends and the newest starts just as the stop is made."""
    worker = SimWorker(sys.executable, SETTINGS, timeout=30)
    worker.start()
    interrupt, newest = worker.interrupt, {}
    stop = threading.Event()
    try:
        a, a_box = _in_thread(worker.call, "run_protocol", live=True, stop=stop, model_id="a",
                              sleep=1, ready=_live_in_flight(lambda: worker))

        def swap_then_interrupt(*args, **kwargs):
            a.join(10)
            newest["run"] = _in_thread(worker.call, "run_protocol", live=True, model_id="c",
                                       sleep=1, ready=_live_in_flight(lambda: worker))
            return interrupt(*args, **kwargs)

        monkeypatch.setattr(worker, "interrupt", swap_then_interrupt)
        if by == "a waiting run":
            with pytest.raises(WorkerSkipped) as skipped:
                worker.call("run_protocol", live=True, model_id="b")
            assert skipped.value.reason == "superseded"
        else:
            assert worker.interrupt_for(stop, "cancelled") is False
        c, c_box = newest["run"]
        c.join(10)
        assert a_box["value"]["ok"] is True
        assert c_box["value"]["result"]["model_id"] == "c", c_box
    finally:
        worker.stop()
