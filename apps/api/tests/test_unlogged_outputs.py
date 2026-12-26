"""Outputs a protocol run does not log are read through the helper (T-0312).

Myokit logs no variable of constants only. A steady-state study's feature is one: the
oxyhaemoglobin study's `Hb/S_eq` is computed from each sub-experiment's params_to_change, so
the live run returned nothing for it -- no trace, no model value beside the data, no live
cost -- while CA's calibration, which reads it through `get_results`, scored it. The live run
now asks the executor for it the same way.
"""

from __future__ import annotations

import engine as engine_mod
import numpy as np
import pytest
import sim_worker_runner
from conftest import SN_MODEL_PATH, upload_model

# Two sub-experiments of 1 s, three samples each; S_eq is 0.2 in the first, 0.7 in the second.
PROTOCOL = {"pre_times": [0.0], "sim_times": [[1.0, 1.0]], "params_to_change": {}}
TIMES = {0: np.array([0.0, 0.5, 1.0]), 1: np.array([1.0, 1.5, 2.0])}
S_EQ = {0: 0.2, 1: 0.7}


class _Helper:
    def get_all_variable_names(self):
        return ["comp/x"]

    def get_results(self, names, sub):
        out = []
        for name in names:
            if name == "time":
                out.append([TIMES[sub]])
            elif name == "comp/S_eq":
                out.append([S_EQ[sub]])  # a constant: one value, as CA's helper gives
            else:
                raise KeyError(name)
        return out


class _Executor:
    def __init__(self, helper):
        self.helper = helper
        self.extra_requests = []

    def run_protocol(self, protocol_info, result_variables=None, extra_result_variables=None,
                     id_param_names=None, id_param_vals=None):
        self.extra_requests.append(list(extra_result_variables or []))
        results = {(0, s): [TIMES[s] * 10] for s in (0, 1)}
        extra = {(0, s): self.helper.get_results(extra_result_variables, s) for s in (0, 1)}
        return True, results, extra, [np.array([0.0, 0.5, 1.0, 1.5, 2.0])]


class _Runner:
    def __init__(self):
        self.sim_helper = _Helper()
        self._executor = _Executor(self.sim_helper)
        self.variable_names = self.sim_helper.get_all_variable_names()

    def get_var2idx_dict(self):
        return {name: idx for idx, name in enumerate(self.variable_names)}


MODULES = pytest.mark.parametrize("mod", [engine_mod, sim_worker_runner], ids=["engine", "worker"])


@MODULES
def test_only_unlogged_outputs_are_evaluated(mod):
    assert mod._unlogged_outputs({"comp/x": 0}, ["comp/x", "time", "comp/S_eq"]) == ["comp/S_eq"]


@MODULES
def test_a_constant_is_spread_over_its_segment_and_joined(mod):
    runner = _Runner()
    *_, extra, evaluated = mod._run_protocol_evaluating(runner, PROTOCOL, None, None, ["comp/S_eq"])
    assert evaluated == ["comp/S_eq"]
    by_sub, by_exp = mod._evaluated_outputs(extra, PROTOCOL, evaluated, 0.5)
    assert by_sub[(0, 0)] == {"comp/S_eq": [0.2, 0.2, 0.2]}
    assert by_sub[(0, 1)] == {"comp/S_eq": [0.7, 0.7, 0.7]}
    # Each later segment's first sample is dropped, as the logged traces are joined.
    assert by_exp == [{"comp/S_eq": [0.2, 0.2, 0.2, 0.7, 0.7]}]


@MODULES
def test_the_evaluated_join_is_libcuflynxs(mod, monkeypatch):
    """The joined series come from libcuflynx's join_segments, told each sub-experiment's
    padded series (None for one with no results), its sim_times and dt."""
    calls = []

    def join_segments(segments, sim_times, dt):
        calls.append((segments, sim_times, dt))
        return [[9.0]]

    real = mod.ca_from if mod is engine_mod else mod._ca_from
    fake = lambda name, attr: join_segments if attr == "join_segments" else real(name, attr)  # noqa: E731
    monkeypatch.setattr(mod, "ca_from" if mod is engine_mod else "_ca_from", fake)
    extra = {(0, 1): [TIMES[1], S_EQ[1]]}
    by_sub, by_exp = mod._evaluated_outputs(extra, PROTOCOL, ["comp/S_eq"], 0.5)
    assert calls == [([None, [[0.7, 0.7, 0.7]]], [1.0, 1.0], 0.5)]
    assert by_exp == [{"comp/S_eq": [9.0]}]


@MODULES
def test_a_name_the_helper_cannot_read_costs_only_its_own_trace(mod):
    runner = _Runner()
    results, _t, _extra, evaluated = mod._run_protocol_evaluating(
        runner, PROTOCOL, None, None, ["comp/typo"]
    )
    assert evaluated == []
    assert results is not None
    assert runner._executor.extra_requests == [["time", "comp/typo"], ["time"]]


def test_the_live_run_returns_an_unlogged_output(client):
    """Through the route: the plot gets a trace and the cost a series per sub-experiment."""
    model_id = upload_model(client, SN_MODEL_PATH)["model_id"]
    engine_mod.engine.runner_factory = lambda **kwargs: _Runner()
    resp = client.post(
        "/api/protocol/run",
        json={"model_id": model_id, "protocol_info": PROTOCOL, "params": {},
              "outputs": ["comp/x", "comp/S_eq"]},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    exp = body["experiments"][0]
    assert exp["outputs"]["comp/S_eq"] == [0.2, 0.2, 0.2, 0.7, 0.7]
    assert exp["outputs"]["comp/x"] == [0.0, 5.0, 10.0, 15.0, 20.0]
    subs = {(s["experiment_idx"], s["subexperiment_idx"]): s["outputs"] for s in body["subexperiments"]}
    assert subs[(0, 1)]["comp/S_eq"] == [0.7, 0.7, 0.7]
    assert subs[(0, 1)]["time"] == [1.0, 1.5, 2.0]
