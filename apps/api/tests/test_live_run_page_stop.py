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


def _long_live_run(eng, run, **kwargs):
    """Start ``run`` in a thread; return it and its outcome box once the run is in flight."""
    box: dict = {}

    def go():
        try:
            box["result"] = run(**kwargs)
        except Exception as exc:  # noqa: BLE001 - the test reads it
            box["error"] = exc

    t = threading.Thread(target=go, daemon=True)
    t.start()
    deadline = time.monotonic() + 60
    while eng._live_stop is None and t.is_alive() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert eng._live_stop is not None, box
    return t, box


@pytest.fixture
def slow_engine(requires_simulation):
    eng = engine_mod.SimulationEngine()
    eng.solver_info = {**eng.solver_info, "MaximumStep": 1e-3}
    return eng


def test_a_long_warm_up_stops_when_its_page_asks(slow_engine):
    eng = slow_engine
    t, box = _long_live_run(
        eng, eng.simulate, model_id="lv", model_path=str(LV_MODEL_PATH), params={},
        sim_time=1.0, pre_time=LONG_WARM_UP, outputs=["Lotka_Volterra_module/x"],
        live=True, page="tab-a",
    )
    assert eng.cancel_live(page="tab-b") is False, "another page's leave must not stop it"
    time.sleep(0.2)
    assert t.is_alive()

    asked = time.monotonic()
    assert eng.cancel_live(page="tab-a") is True
    t.join(10)
    assert not t.is_alive() and time.monotonic() - asked < 10
    assert isinstance(box.get("error"), engine_mod.LiveRunStopped), box
    assert box["error"].reason == "cancelled"
    assert eng._live_stop is None

    # The cached helper still runs normally afterwards.
    result = eng.simulate(
        model_id="lv", model_path=str(LV_MODEL_PATH), params={}, sim_time=1.0,
        pre_time=0.0, outputs=["Lotka_Volterra_module/x"], live=True, page="tab-a",
    )
    assert len(result["time"]) > 1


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


def test_a_run_still_waiting_when_its_page_leaves_never_starts(slow_engine):
    """A run queued behind another (or still building its model) when its page leaves
    would otherwise start afterwards and hold the app for minutes."""
    eng = slow_engine
    eng._lock.acquire()
    try:
        t, box = _in_thread(
            eng.simulate, model_id="lv", model_path=str(LV_MODEL_PATH), params={},
            sim_time=1.0, pre_time=LONG_WARM_UP, outputs=["Lotka_Volterra_module/x"],
            live=True, page="tab-a",
        )
        eng.page_left("tab-a")
    finally:
        eng._lock.release()
    t.join(30)
    assert not t.is_alive(), "the left page's run started"
    assert isinstance(box.get("error"), engine_mod.LiveRunStopped), box
    assert box["error"].reason == "cancelled"

    # Another page's run, and the same page's run not marked live, still run.
    for page in ("tab-b", None):
        result = eng.simulate(
            model_id="lv", model_path=str(LV_MODEL_PATH), params={}, sim_time=1.0,
            pre_time=0.0, outputs=["Lotka_Volterra_module/x"], live=page is not None, page=page,
        )
        assert len(result["time"]) > 1


def _in_thread(fn, **kwargs):
    box: dict = {}

    def go():
        try:
            box["result"] = fn(**kwargs)
        except Exception as exc:  # noqa: BLE001 - the test reads it
            box["error"] = exc

    t = threading.Thread(target=go, daemon=True)
    t.start()
    time.sleep(0.3)  # let it reach the lock
    return t, box
