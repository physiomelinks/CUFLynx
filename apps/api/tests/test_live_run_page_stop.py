"""A page's live run stops when that page leaves or reloads (#735, Q-0775).

A warm-up of 1e6 s at a 1e-3 step holds the app for many minutes; reloading the
page used to wait for it. An in-process Myokit live run now stops through Myokit's
progress reporter, and only the page that asked for it stops it.
"""

from __future__ import annotations

import threading
import time

import engine as engine_mod
import main
import pytest
from conftest import LV_MODEL_PATH, upload_model

LONG_WARM_UP = 1e6  # s of model time: minutes of solving at MaximumStep 1e-3


def _in_thread(run, /, **kwargs):
    """Start ``run`` in a thread; return it and its outcome box."""
    box: dict = {}

    def go():
        try:
            box["result"] = run(**kwargs)
        except Exception as exc:  # noqa: BLE001 - the test reads it
            box["error"] = exc

    t = threading.Thread(target=go, daemon=True)
    t.start()
    return t, box


def _wait_for(cond, what):
    deadline = time.monotonic() + 60
    while not cond():
        assert time.monotonic() < deadline, what
        time.sleep(0.02)


def _live(eng, page, pre_time=LONG_WARM_UP, run=None):
    return _in_thread(
        eng.simulate, model_id="lv", model_path=str(LV_MODEL_PATH), params={},
        sim_time=1.0, pre_time=pre_time, outputs=["Lotka_Volterra_module/x"],
        live=True, page=page, run=run,
    )


def _solving(eng):
    """True once the engine has taken its lock for a run (it then builds and solves)."""
    return eng._lock.locked() and eng._live_requests


def _stopped(t, box, within=10):
    t.join(within)
    assert not t.is_alive(), "the run went on"
    assert isinstance(box.get("error"), engine_mod.LiveRunStopped), box
    assert box["error"].reason == "cancelled"


def _runs(eng, page="tab-a"):
    result = eng.simulate(
        model_id="lv", model_path=str(LV_MODEL_PATH), params={}, sim_time=1.0,
        pre_time=0.0, outputs=["Lotka_Volterra_module/x"], live=page is not None, page=page,
    )
    assert len(result["time"]) > 1


@pytest.fixture
def slow_engine(requires_simulation):
    eng = engine_mod.SimulationEngine()
    eng.solver_info = {**eng.solver_info, "MaximumStep": 1e-3}
    return eng


def test_a_long_warm_up_stops_when_its_page_asks(slow_engine):
    eng = slow_engine
    _runs(eng)  # the model is built: the next run solves at once
    t, box = _live(eng, "tab-a")
    _wait_for(lambda: _solving(eng), "the run never started")
    time.sleep(0.5)
    assert eng.cancel_live(page="tab-b") is False, "another page's leave must not stop it"
    time.sleep(0.2)
    assert t.is_alive()

    asked = time.monotonic()
    assert eng.cancel_live(page="tab-a") is True
    _stopped(t, box)
    assert time.monotonic() - asked < 10
    assert eng._live_requests == []

    # The cached helper still runs normally afterwards.
    _runs(eng)


def test_a_run_still_waiting_when_its_page_leaves_never_starts(slow_engine):
    """Queued behind another run when its page leaves, it would otherwise start afterwards
    and hold the app for minutes. A page restored by the Back button keeps its id, so only
    the runs in progress are stopped, not the page's later ones."""
    eng = slow_engine
    eng._lock.acquire()
    try:
        t, box = _live(eng, "tab-a")
        _wait_for(lambda: eng._live_requests, "the run never arrived")
        assert eng.cancel_live(page="tab-a") is True
    finally:
        eng._lock.release()
    _stopped(t, box, within=30)
    for page in ("tab-a", "tab-b", None):
        _runs(eng, page)


def test_a_run_whose_model_is_still_building_never_starts(slow_engine, monkeypatch):
    eng = slow_engine
    building = threading.Event()
    build = eng.helper_factory

    def slow_build(**kwargs):
        building.set()
        time.sleep(1.0)
        return build(**kwargs)

    monkeypatch.setattr(eng, "helper_factory", slow_build)
    t, box = _live(eng, "tab-a")
    assert building.wait(30)
    assert eng.cancel_live(page="tab-a") is True
    _stopped(t, box, within=30)


def test_leaving_stops_a_pages_queued_runs_and_not_another_pages(slow_engine):
    """Each slider move queues a run: the page's runs all stop; another page's queued run,
    behind them, goes on."""
    eng = slow_engine
    _runs(eng)
    first = _live(eng, "tab-a")
    _wait_for(lambda: _solving(eng), "the first run never started")
    second = _live(eng, "tab-a")
    other = _live(eng, "tab-b", pre_time=0.0)
    _wait_for(lambda: len(eng._live_requests) == 3, "the runs never queued")
    assert eng.cancel_live(page="tab-a") is True
    _stopped(*first)
    _stopped(*second)
    other[0].join(30)
    assert len(other[1]["result"]["time"]) > 1, other[1]


def test_an_offline_warm_up_stops_and_is_run_again_next_time(slow_engine):
    """The protocol's offline warm-up runs through Myokit's pre(), not run(). Stopped part
    way, libcuflynx holds no warm-up end state, so the next run warms up again."""
    eng = slow_engine
    protocol = {"sim_times": [[1.0]], "pre_times": [0.0], "offline_pre_time": LONG_WARM_UP}
    t, box = _in_thread(
        eng.run_protocol, model_id="lv", model_path=str(LV_MODEL_PATH), protocol_info=protocol,
        params={}, outputs=["Lotka_Volterra_module/x"], live=True, page="tab-a",
    )
    _wait_for(lambda: _solving(eng), "the run never started")
    time.sleep(1.5)  # past the build, into the warm-up
    assert t.is_alive(), box
    assert eng.cancel_live(page="tab-a") is True
    _stopped(t, box)
    (runner,) = eng._runners.values()
    assert not runner.sim_helper.has_offline_default_state()


def test_a_run_that_is_not_live_is_never_stopped(slow_engine):
    """Analyses and cost runs are not the plots' run: no page owns them."""
    eng = slow_engine
    result = eng.simulate(
        model_id="lv", model_path=str(LV_MODEL_PATH), params={}, sim_time=1.0,
        pre_time=0.0, outputs=["Lotka_Volterra_module/x"],
    )
    assert len(result["time"]) > 1
    assert eng.cancel_live() is False


def test_a_page_leaving_stops_its_run_and_the_routes_pass_the_page(client, monkeypatch):
    stopped = []
    monkeypatch.setattr(main.engine, "cancel_live", lambda page=None: stopped.append(page) or True)
    assert client.post("/api/presence/leave", params={"client": "tab-a"}).json() == {"ok": True}
    assert stopped == ["tab-a"]
    assert client.post("/api/simulate/cancel", params={"page": "tab-b"}).json() == {"cancelled": True}
    assert stopped == ["tab-a", "tab-b"]

    seen = {}

    def run(**kwargs):
        seen[kwargs.get("live")] = kwargs.get("page")
        raise engine_mod.LiveRunStopped("cancelled")

    model_id = upload_model(client, LV_MODEL_PATH)["model_id"]
    monkeypatch.setattr(main.engine, "simulate", run)
    monkeypatch.setattr(main.engine, "run_protocol", run)
    resp = client.post("/api/simulate", json={"model_id": model_id, "params": {}, "page": "tab-a"})
    assert resp.status_code == 409 and seen == {True: "tab-a"}
    resp = client.post(
        "/api/protocol/run",
        json={"model_id": model_id, "params": {}, "page": "tab-c",
              "protocol_info": {"sim_times": [[1.0]], "pre_times": [0.0]}},
    )
    assert resp.status_code == 409 and seen == {True: "tab-c"}


def test_a_left_tabs_waiting_run_is_dropped_and_a_solving_one_goes_on(slow_engine):
    """Q-0806: another workflow tab opened drops the page's named runs that wait to solve. The
    run solving, a waiting run not named (Target's) and another page's go on."""
    eng = slow_engine
    _runs(eng)
    solving = _live(eng, "tab-a", run=1)
    _wait_for(lambda: any(r.solving for r in eng._live_requests), "the first run never solved")
    left = _live(eng, "tab-a", pre_time=0.0, run=2)
    target = _live(eng, "tab-a", pre_time=0.0, run=3)
    other = _live(eng, "tab-b", pre_time=0.0, run=2)
    _wait_for(lambda: len(eng._live_requests) == 4, "the runs never queued")

    assert eng.drop_waiting("tab-a", [1, 2]) == [2]
    time.sleep(0.5)
    assert solving[0].is_alive(), solving[1]

    (first,) = [r for r in eng._live_requests if r.run == 1]
    first.stop.set()  # the user's Cancel, so the test need not wait for the warm-up
    _stopped(*solving)
    _stopped(*left, within=30)
    for t, box in (target, other):
        t.join(30)
        assert len(box["result"]["time"]) > 1, box


def test_the_routes_name_the_run_and_drop_the_waiting_ones(client, monkeypatch):
    seen = {}

    def run(**kwargs):
        seen["run"] = kwargs.get("run")
        raise engine_mod.LiveRunStopped("cancelled")

    monkeypatch.setattr(main.engine, "run_protocol", run)
    monkeypatch.setattr(main.engine, "drop_waiting",
                        lambda page, runs: seen.update(page=page, runs=runs) or [5])
    model_id = upload_model(client, LV_MODEL_PATH)["model_id"]
    client.post("/api/protocol/run",
                json={"model_id": model_id, "params": {}, "page": "tab-a", "run": 7,
                      "protocol_info": {"sim_times": [[1.0]], "pre_times": [0.0]}})
    resp = client.post("/api/simulate/drop_waiting", json={"page": "tab-a", "runs": [5, 7]})
    assert resp.json() == {"dropped": [5]}
    assert seen == {"run": 7, "page": "tab-a", "runs": [5, 7]}
