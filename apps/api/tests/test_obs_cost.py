"""What the current parameters cost, against the loaded obs_data (issue #159).

Manual exploration had no number attached: you moved a slider, the trace moved,
and whether it moved *towards* the data was left to the eye.
"""

from __future__ import annotations

import obs_cost
import math
import threading
import time
import pytest


def _item(**over):
    item = {
        "data_item_name": "pressure",
        "trace_name_for_plotting": "u_{AR}",
        "operation": "max",
        "operands": ["a/u"],
        "value": 10.0,
        "std": 1.0,
        "weight": 1.0,
        "cost_type": "MSE",
    }
    item.update(over)
    return item


# A stand-in for CA's MSE. Its parameters are named as CA names them, because
# that is now load-bearing: since CA #370 a cost func is handed ``std``/``weight``
# only when its signature declares them by those names, so a fake with
# abbreviated parameters would not be exercising the call CA makes.
def _mse(output, desired_mean, std, weight):
    return weight * (output - desired_mean) ** 2


def _funcs(monkeypatch, *, ops=None, costs=None):
    monkeypatch.setattr(obs_cost, "get_operation_funcs", lambda _d=None: ops if ops is not None else {"max": max})
    monkeypatch.setattr(
        obs_cost,
        "get_cost_funcs",
        lambda _d=None: costs if costs is not None else {"MSE": _mse},
    )


def test_it_scores_the_run_against_the_data(monkeypatch):
    _funcs(monkeypatch)
    out = obs_cost.evaluate([_item()], {0: {"a/u": [1.0, 9.0, 3.0]}})
    assert out["cost"] == pytest.approx(1.0)
    (entry,) = out["items"]
    assert entry["model"] == 9.0
    assert entry["observed"] == 10.0


def test_the_errors_match_what_a_calibration_saves(monkeypatch):
    """percent_error_vec.npy and std_error_vec.npy, so a manual perturbation and
    a best fit can be put on the same axes."""
    _funcs(monkeypatch)
    (entry,) = obs_cost.evaluate([_item(std=2.0)], {0: {"a/u": [9.0]}})["items"]
    assert entry["percent_error"] == pytest.approx(-10.0)
    assert entry["std_error"] == pytest.approx(-0.5)


def test_each_item_is_scored_in_its_own_experiment(monkeypatch):
    """A data_item names the experiment it belongs to; scoring it against
    another one's trace would be quietly wrong."""
    _funcs(monkeypatch)
    items = [_item(value=1.0), _item(value=5.0, experiment_idx=1)]
    out = obs_cost.evaluate(items, {0: {"a/u": [1.0]}, 1: {"a/u": [5.0]}})
    assert out["cost"] == pytest.approx(0.0)


def test_time_resolves_to_the_run_time_vector(monkeypatch):
    """`time` is an operand of every windowed or peak-timing operation, and it is
    returned beside the outputs rather than in them. Missed, every such
    observable goes unscored -- which looked like a better fit than it was."""
    _funcs(monkeypatch, ops={"first": lambda t, y: t[0]})
    item = _item(operation="first", operands=["time", "a/u"], value=0.0)
    (entry,) = obs_cost.evaluate([item], {0: {"a/u": [1.0], "time": [7.0]}})["items"]
    assert entry["model"] == 7.0


def test_the_weight_counts(monkeypatch):
    _funcs(monkeypatch)
    light = obs_cost.evaluate([_item(weight=1.0)], {0: {"a/u": [9.0]}})["cost"]
    heavy = obs_cost.evaluate([_item(weight=4.0)], {0: {"a/u": [9.0]}})["cost"]
    assert heavy == pytest.approx(4 * light)


def test_an_unrecorded_operand_leaves_that_item_unscored(monkeypatch):
    """Reported as unscored rather than as zero: an observable nobody measured
    must not look like a perfect one."""
    _funcs(monkeypatch)
    out = obs_cost.evaluate([_item(), _item(operands=["a/missing"])], {0: {"a/u": [9.0]}})
    assert [i["cost"] is None for i in out["items"]] == [False, True]
    # 1.0 over the two weighted observables: the unscorable one still counts in
    # the denominator, because CA scores it (#181).
    assert out["cost"] == pytest.approx(0.5)


def test_nothing_scorable_is_none_not_zero(monkeypatch):
    """"Perfect fit" and "could not tell" must not look the same."""
    _funcs(monkeypatch)
    assert obs_cost.evaluate([_item(operands=["a/missing"])], {0: {}}) is None


def test_no_data_items_is_none(monkeypatch):
    _funcs(monkeypatch)
    assert obs_cost.evaluate([], {0: {"a/u": [1.0]}}) is None


def test_without_ca_there_is_no_cost(monkeypatch):
    """The cost has to be CA's own function; inventing one here would look
    authoritative while ranking parameter sets differently."""
    monkeypatch.setattr(obs_cost, "get_cost_funcs", lambda _d=None: None)
    monkeypatch.setattr(obs_cost, "get_operation_funcs", lambda _d=None: {"max": max})
    assert obs_cost.evaluate([_item()], {0: {"a/u": [9.0]}}) is None


# ---------------------------------------------------------------------------
# cost_kwargs (CA #370 / issue #201). A cost func no longer has one fixed
# signature: it is handed std/weight only when it declares them, plus whatever the
# data_item's `cost_kwargs` says. This panel has to call it the way the
# calibration will, or it goes back to being a second, disagreeing cost (#159).
# ---------------------------------------------------------------------------
def _requires_cost_kwargs():
    if obs_cost._ca_call_cost_func() is None:
        pytest.skip("circulatory_autogen without the cost_kwargs contract (pre-#370)")


def test_a_data_items_cost_kwargs_reach_its_cost_func(monkeypatch):
    _requires_cost_kwargs()
    seen = {}

    def tolerant(output, desired_mean, std, weight, tolerance=0.0):
        seen["tolerance"] = tolerance
        return abs(output - desired_mean) - tolerance

    _funcs(monkeypatch, costs={"tolerant": tolerant})
    out = obs_cost.evaluate(
        [_item(value=10.0, cost_type="tolerant", cost_kwargs={"tolerance": 1.5})],
        {0: {"a/u": [8.0]}},
    )
    assert seen["tolerance"] == 1.5
    assert out["cost"] == pytest.approx(0.5)


def test_a_cost_func_that_takes_no_std_is_not_handed_one(monkeypatch):
    """`multimodal_gaussian` is CA's example: it has nowhere to put a std, and a
    fixed four-argument call here would fail on it while the calibration works."""
    _requires_cost_kwargs()

    def no_std(output, desired_mean, weight):
        return weight * abs(output - desired_mean)

    _funcs(monkeypatch, costs={"no_std": no_std})
    out = obs_cost.evaluate([_item(value=10.0, cost_type="no_std")], {0: {"a/u": [8.0]}})
    assert out["cost"] == pytest.approx(2.0)


def _obs_data(**over):
    item = {
        "data_item_name": "a/u", "trace_name_for_plotting": "u", "operation": "max",
        "operands": ["a/u"], "unit": "dimensionless", "value": 10.0, "std": 1.0,
        "weight": 1.0, "experiment_idx": 0, "subexperiment_idx": 0,
        "data_type": "constant", "cost_type": "tolerant",
    }
    item.update(over)
    return {"protocol_info": {"pre_times": [0.0], "sim_times": [[1.0]]},
            "data_items": [item]}


@pytest.fixture
def ca_cost():
    """CA's cost engine can be built here. Skips only when circulatory_autogen's ParamID
    cannot be imported (the light unit-test job lacks pint, ...): CA refusing a test's
    obs_data is then a failure, so the next schema change fails loudly instead of skipping."""
    try:
        from ca_imports import ca_first_of, ensure_ca_path

        ensure_ca_path()
        ca_first_of("param_id.paramID", "ParamID")
    except ImportError as exc:
        pytest.skip(f"circulatory_autogen's ParamID cannot be imported here ({exc})")


def _refused(obs):
    return f"circulatory_autogen refused this obs_data: {obs}"


def test_cost_kwargs_survive_cas_own_parser_and_change_the_cost(tmp_path, ca_cost):
    """End to end on the path the panel actually takes: a user cost func with a
    keyword argument, CA's parser, CA's registry, CA's cost. If the kwarg did not
    reach the func the editor would be offering an input that changes nothing --
    the same class of silent no-op as a dropped key on save.
    """
    _requires_cost_kwargs()
    import user_funcs

    out_dir = str(tmp_path)
    user_funcs.save_user_func(
        "cost", "tolerant",
        "def tolerant(output, desired_mean, weight, tolerance=0.0):\n"
        "    return float(np.abs(output - desired_mean) - tolerance) * weight\n",
        base_dir=out_dir,
    )
    run = {0: {"a/u": [1.0, 8.0]}}  # max -> 8, observed 10, so |err| = 2

    plain = obs_cost._ca_evaluate(_obs_data(), run, out_dir, 0.01)
    assert plain is not None, _refused(_obs_data())
    assert plain["cost"] == pytest.approx(2.0)  # the kwarg's default, 0

    tuned = obs_cost._ca_evaluate(
        _obs_data(cost_kwargs={"tolerance": 1.5}), run, out_dir, 0.01)
    assert tuned["cost"] == pytest.approx(0.5)
    # The per-item column is computed from the same call, so it has to move too.
    assert tuned["items"][0]["cost"] == pytest.approx(0.5)


def _tolerant(out_dir, body="float(np.abs(output - desired_mean) - tolerance) * weight"):
    import user_funcs

    user_funcs.save_user_func(
        "cost", "tolerant",
        f"def tolerant(output, desired_mean, weight, tolerance=0.0):\n    return {body}\n",
        base_dir=out_dir)


@pytest.fixture
def parses(monkeypatch, ca_cost):
    """How many times CA has parsed an obs_data, from an empty engine cache (#335)."""
    from ca_imports import ca_from

    monkeypatch.setattr(obs_cost, "_ENGINES", {}, raising=False)
    parser = ca_from("parsers.PrimitiveParsers", "ObsAndParamDataParser")
    calls = []
    real = parser.parse_obs_data_json

    def counted(self, *args, **kwargs):
        calls.append(1)
        return real(self, *args, **kwargs)

    monkeypatch.setattr(parser, "parse_obs_data_json", counted)
    return calls


def test_the_obs_data_is_parsed_once_however_often_the_cost_is_evaluated(tmp_path, parses):
    """Every slider move evaluates the cost; the obs_data it scores against has not changed,
    so CA parses it once (#335). A changed document is parsed again and scored as written."""
    _requires_cost_kwargs()
    out_dir = str(tmp_path)
    _tolerant(out_dir)
    for top in (8.0, 9.0, 7.0):
        out = obs_cost._ca_evaluate(_obs_data(), {0: {"a/u": [1.0, top]}}, out_dir, 0.01)
        assert out["cost"] == pytest.approx(10.0 - top)
    assert len(parses) == 1
    out = obs_cost._ca_evaluate(_obs_data(value=12.0), {0: {"a/u": [1.0, 8.0]}}, out_dir, 0.01)
    assert out["cost"] == pytest.approx(4.0)
    assert len(parses) == 2


def test_an_edited_cost_func_is_used_at_once(tmp_path, parses):
    """The engine holds the user's funcs, so an edit to their file is a new engine."""
    _requires_cost_kwargs()
    out_dir = str(tmp_path)
    _tolerant(out_dir)
    run = {0: {"a/u": [1.0, 8.0]}}
    assert obs_cost._ca_evaluate(_obs_data(), run, out_dir, 0.01)["cost"] == pytest.approx(2.0)
    _tolerant(out_dir, body="float(np.abs(output - desired_mean)) * weight * 3")
    assert obs_cost._ca_evaluate(_obs_data(), run, out_dir, 0.01)["cost"] == pytest.approx(6.0)


def test_a_reused_engine_scores_a_solver_run_after_an_emulator_one(tmp_path, parses):
    """An emulator's evaluation marks the engine's operands as features; the next, from the
    solver, must not inherit that."""
    _requires_cost_kwargs()
    out_dir = str(tmp_path)
    _tolerant(out_dir)
    run = {0: {"a/u": [1.0, 8.0]}}
    assert obs_cost._ca_evaluate(_obs_data(), run, out_dir, 0.01)["cost"] == pytest.approx(2.0)
    (engine,) = obs_cost._ENGINES.values()
    engine.emulates_features = True  # as an emulator evaluation leaves it
    assert obs_cost._ca_evaluate(_obs_data(), run, out_dir, 0.01)["cost"] == pytest.approx(2.0)
    assert engine.emulates_features is False


# ---------------------------------------------------------------------------
# A data_item referencing an item in another sub-experiment (#521). CA's cost loop keeps
# one table of computed items across the protocol; this panel walks the same segments,
# so it has to keep it too, or the reference is "not computed yet" and there is no cost.
# ---------------------------------------------------------------------------
def _cross_segment_obs():
    """A weight-0 reference mean in sub-experiment 0, divided into in sub-experiment 1."""
    common = {"operands": ["a/u"], "unit": "dimensionless", "std": 1.0,
              "experiment_idx": 0, "data_type": "constant", "cost_type": "MSE"}
    return {"protocol_info": {"pre_times": [0.0], "sim_times": [[1.0, 1.0]]}, "data_items": [
        {**common, "data_item_name": "ref", "operation": "mean", "value": 1.0,
         "weight": 0.0, "subexperiment_idx": 0},
        {**common, "data_item_name": "ratio", "operation": "ratio_to", "value": 0.5,
         "weight": 1.0, "subexperiment_idx": 1, "operation_kwargs": {"denominator": "ref"}},
    ]}


def _cross_segment_run(ref, ratio):
    return {(0, 0): {"a/u": [ref, ref]}, (0, 1): {"a/u": [ref * ratio, ref * ratio]}}


@pytest.fixture
def cross_segment(tmp_path, monkeypatch, ca_cost):
    """An output dir holding the ``ratio_to`` operation, and an empty engine cache."""
    import user_funcs
    from ca_imports import ca_first_of

    if not hasattr(ca_first_of("param_id.paramID", "ParamID"), "accumulating_temp_results"):
        pytest.skip("circulatory_autogen without cross-segment references (pre-#466)")
    monkeypatch.setattr(obs_cost, "_ENGINES", {})
    user_funcs.save_user_func(
        "operation", None,
        "def ratio_to(x, denominator=1.0):\n    return float(np.mean(x)) / float(denominator)\n",
        base_dir=str(tmp_path))
    return str(tmp_path)


def test_a_reference_to_another_sub_experiment_is_scored_by_ca(cross_segment):
    obs = _cross_segment_obs()
    out = obs_cost.evaluate(obs["data_items"], _cross_segment_run(8.0, 0.25),
                            cross_segment, obs_data=obs, dt=0.01)
    assert out is not None and out["computed_by"] == "circulatory_autogen"
    ref, ratio = out["items"]
    assert ref["model"] == pytest.approx(8.0)
    assert ratio["model"] == pytest.approx(0.25)
    assert out["cost"] == pytest.approx((0.25 - 0.5) ** 2)  # MSE of the one weighted item


def test_a_missing_operation_func_names_itself_on_the_fallback_cost(tmp_path, monkeypatch, ca_cost):
    """#628: without the study's operation file CA raised KeyError, the panel fell back with
    no reason, and every item whose kwargs named another item lost its model value."""
    monkeypatch.setattr(obs_cost, "_ENGINES", {})
    obs = _cross_segment_obs()
    obs["data_items"].append({**obs["data_items"][0], "data_item_name": "peak",
                              "operation": "max", "weight": 1.0})
    out = obs_cost.evaluate(obs["data_items"], _cross_segment_run(8.0, 0.25),
                            str(tmp_path), obs_data=obs, dt=0.01)
    assert out["computed_by"] == "cuflynx" and out["incomplete"]
    assert "no operation 'ratio_to'" in out["ca_why"]


def test_concurrent_evaluations_of_one_study_each_get_their_own_values(cross_segment):
    """One engine serves every request for an obs_data, and the routes run in a threadpool.
    With the table kept across segments, an unlocked evaluation read the other's reference."""
    import sys
    import threading

    obs = _cross_segment_obs()
    got = []
    # Switch threads as often as the interpreter will, so the two evaluations interleave
    # inside the walk rather than only between calls.
    interval = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)

    def evaluate_many(ref, ratio):
        for _ in range(100):
            out = obs_cost.evaluate(obs["data_items"], _cross_segment_run(ref, ratio),
                                    cross_segment, obs_data=obs, dt=0.01)
            got.append((None if out is None else [i["model"] for i in out["items"]],
                        [ref, ratio]))

    threads = [threading.Thread(target=evaluate_many, args=run)
               for run in ((10.0, 0.2), (1000.0, 0.7))]
    try:
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    finally:
        sys.setswitchinterval(interval)
    assert len(got) == 200  # a thread that raised would otherwise pass by saying nothing
    assert [models for models, want in got if models != pytest.approx(want)] == []
    (engine,) = obs_cost._ENGINES.values()
    assert not engine._accumulating_temp_results


def test_the_positional_call_is_kept_for_a_ca_without_the_contract(monkeypatch):
    """Pre-#370 every cost func had the fixed (output, gt, std, weight) signature
    and there were no cost_kwargs to pass, so the panel must still score there."""
    monkeypatch.setattr(obs_cost, "_ca_call_cost_func", lambda: None)
    _funcs(monkeypatch)
    out = obs_cost.evaluate([_item(value=10.0)], {0: {"a/u": [8.0]}})
    assert out["cost"] == pytest.approx(4.0)


def test_a_cost_func_that_raises_does_not_lose_the_others(monkeypatch):
    def angry(*_a, **_k):
        raise ValueError("no")

    _funcs(monkeypatch, costs={"MSE": lambda output, desired_mean, std, weight: 1.0, "bad": angry})
    out = obs_cost.evaluate([_item(), _item(cost_type="bad")], {0: {"a/u": [9.0]}})
    assert out["cost"] == pytest.approx(0.5)  # 1.0 / 2 weighted observables (#181)
    assert out["items"][1]["cost"] is None


def test_a_series_returning_operation_is_not_scored(monkeypatch):
    """It has no single value to compare with an observation."""
    _funcs(monkeypatch, ops={"identity": lambda y: y})
    assert obs_cost.evaluate([_item(operation="identity")], {0: {"a/u": [1.0, 2.0]}}) is None


def test_a_non_finite_result_is_not_scored(monkeypatch):
    """A parameter driven somewhere absurd produces nan, and nan sorts oddly and
    formats worse; better no number than a meaningless one."""
    _funcs(monkeypatch, ops={"nan": lambda y: float("nan")})
    assert obs_cost.evaluate([_item(operation="nan")], {0: {"a/u": [1.0]}}) is None


@pytest.mark.integration
def test_the_run_routes_report_a_cost(client, requires_simulation):
    """End to end, with circulatory_autogen's real operation and cost functions."""
    import json

    from conftest import SN_MODEL_PATH, SN_OBS_DATA_PATH, upload_model

    model_id = upload_model(client, SN_MODEL_PATH)["model_id"]
    obs = json.loads(SN_OBS_DATA_PATH.read_text())
    assert client.post(
        "/api/obs_data/upload", json={"model_id": model_id, "obs_data": obs}
    ).status_code == 200

    resp = client.post(
        "/api/protocol/run",
        json={"model_id": model_id, "params": {}, "outputs": ["soma_SN/V"]},
    )
    assert resp.status_code == 200, resp.text
    cost = resp.json()["cost"]
    assert cost and cost["cost"] > 0
    # Every observable is scored, not only the ones that happened to be plotted:
    # the run asks for the obs operands too.
    assert all(item["cost"] is not None for item in cost["items"])


@pytest.mark.integration
def test_moving_a_parameter_moves_the_cost(client, requires_simulation):
    """The point of the number: it has to respond to the slider."""
    import json

    from conftest import SN_MODEL_PATH, SN_OBS_DATA_PATH, upload_model

    model_id = upload_model(client, SN_MODEL_PATH)["model_id"]
    client.post(
        "/api/obs_data/upload",
        json={"model_id": model_id, "obs_data": json.loads(SN_OBS_DATA_PATH.read_text())},
    )

    def cost_for(params):
        resp = client.post(
            "/api/protocol/run",
            json={"model_id": model_id, "params": params, "outputs": ["soma_SN/V"]},
        )
        assert resp.status_code == 200, resp.text
        return resp.json()["cost"]["cost"]

    base = cost_for({})
    # g_Na, not g_M: the protocol's params_to_change sets g_M per sub-experiment,
    # so a slider value for it is overridden by the protocol -- correctly, and
    # the first version of this test read that as "the cost does not respond".
    moved = cost_for({"soma_SN/g_Na": 6.0})
    assert moved != pytest.approx(base)


# ---------------------------------------------------------------------------
# The number must be the same number the calibration reports (issue #181)
#
# Reported as: after a calibration, "Reset to best fit" puts the calibration's
# own parameters on the sliders, and the output-plots cost still disagrees with
# the calibration panel's. Same parameters, same data, two different numbers --
# so one of them is computed differently, and it was this one.
#
# circulatory_autogen aggregates in paramID.get_cost_obs_and_pred_from_params:
#
#     cost += sub_cost                       # over experiments x subexperiments
#     ...
#     cost = cost / float(weighted_obs_denominator)
#
# i.e. the *mean* contribution per weighted observable, where the denominator
# counts every observable with a non-zero weight. This summed instead, so it was
# larger by exactly the number of observables -- which is why it looked like a
# plausible cost rather than an obviously broken one.
# ---------------------------------------------------------------------------
def test_the_cost_is_the_mean_per_observable_not_the_sum(monkeypatch):
    """The reported mismatch, at its smallest: two observables, each off by 2."""
    _funcs(monkeypatch)
    items = [_item(value=10.0), _item(value=10.0, operands=["a/v"])]
    out = obs_cost.evaluate(items, {0: {"a/u": [8.0], "a/v": [8.0]}})
    # Each contributes (8-10)^2 = 4. CA divides by the 2 weighted observables.
    assert out["cost"] == pytest.approx(4.0)
    assert [e["cost"] for e in out["items"]] == [pytest.approx(4.0)] * 2


def test_one_observable_is_unaffected_by_the_normalisation(monkeypatch):
    """Which is why the bug survived: the single-observable case is exact, and
    every hand-checked example was a single observable."""
    _funcs(monkeypatch)
    out = obs_cost.evaluate([_item(value=10.0)], {0: {"a/u": [8.0]}})
    assert out["cost"] == pytest.approx(4.0)


def test_a_zero_weighted_observable_is_excluded_entirely(monkeypatch):
    """CA skips weight == 0 rather than scoring it: `if weight_entry != 0`. It
    must leave the denominator too, or turning an observable off would change
    the cost of the ones left on."""
    _funcs(monkeypatch)
    items = [_item(value=10.0), _item(value=0.0, weight=0.0, operands=["a/v"])]
    out = obs_cost.evaluate(items, {0: {"a/u": [8.0], "a/v": [1e6]}})
    assert out["cost"] == pytest.approx(4.0)
    assert out["items"][1]["cost"] is None


def test_a_zero_weight_is_not_read_as_a_default(monkeypatch):
    """`item.get("weight") or 1.0` turns a deliberate 0 into a 1 -- the one
    coercion that silently reverses the user's intent."""
    _funcs(monkeypatch)
    out = obs_cost.evaluate([_item(value=10.0, weight=0.0)], {0: {"a/u": [8.0]}})
    assert out is None  # nothing weighted, so nothing to report


def test_the_denominator_spans_experiments(monkeypatch):
    """CA's denominator is global -- summed over every experiment and
    subexperiment -- not per experiment."""
    _funcs(monkeypatch)
    items = [_item(value=10.0), _item(value=10.0, experiment_idx=1)]
    out = obs_cost.evaluate(items, {0: {"a/u": [8.0]}, 1: {"a/u": [8.0]}})
    assert out["cost"] == pytest.approx(4.0)


def test_an_unscorable_observable_still_counts_against_the_mean(monkeypatch):
    """It counts in CA's denominator, because CA scores it. Dropping it from
    ours as well would report a *better* cost than the calibration for the same
    parameters -- the same class of disagreement, in the flattering direction."""
    _funcs(monkeypatch)
    items = [_item(value=10.0), _item(value=10.0, operands=["not/recorded"])]
    out = obs_cost.evaluate(items, {0: {"a/u": [8.0]}})
    assert out["cost"] == pytest.approx(2.0)  # 4 / 2, not 4 / 1
    assert out["incomplete"] is True


def test_a_complete_score_is_not_flagged_incomplete(monkeypatch):
    _funcs(monkeypatch)
    out = obs_cost.evaluate([_item(value=10.0)], {0: {"a/u": [8.0]}})
    assert out["incomplete"] is False



def _lv(client):
    """The Lotka-Volterra study loaded, returning (model_id, obs_data dict)."""
    import json

    from conftest import LV_MODEL_PATH, LV_OBS_DATA_PATH, upload_model

    model_id = upload_model(client, LV_MODEL_PATH)["model_id"]
    obs = json.loads(LV_OBS_DATA_PATH.read_text())
    assert client.post(
        "/api/obs_data/upload", json={"model_id": model_id, "obs_data": obs}
    ).status_code == 200
    return model_id, obs


# ---------------------------------------------------------------------------
# The number is circulatory_autogen's, not a reproduction of it
# ---------------------------------------------------------------------------
@pytest.mark.integration
def test_the_cost_is_computed_by_ca(client, requires_simulation):
    """The panel used to reproduce CA's cost by walking the data_items here, which
    is how the two came to disagree (#181, #182). It now asks CA."""
    import engine as engine_mod

    engine_mod.engine.reset()
    engine_mod.engine.model_type, engine_mod.engine.solver = "cellml", "CVODE_myokit"
    model_id, _ = _lv(client)

    r = client.post("/api/protocol/run", json={"model_id": model_id, "params": {}})
    assert r.status_code == 200, r.text
    cost = r.json()["cost"]
    assert cost["computed_by"] == "circulatory_autogen"


@pytest.mark.integration
def test_it_matches_cas_own_cost_path(client, requires_simulation):
    """Asserted against CA directly, so a divergence shows up here rather than as
    a calibration panel and an output panel quietly disagreeing."""
    import numpy as np
    import tempfile
    import engine as engine_mod
    from ca_imports import ca_first_of, ca_from

    ObsAndParamDataParser, scriptFunctionParser = ca_from(
        "parsers.PrimitiveParsers", "ObsAndParamDataParser", "scriptFunctionParser")
    ParamID = ca_first_of("param_id.paramID", "ParamID")

    engine_mod.engine.reset()
    engine_mod.engine.model_type, engine_mod.engine.solver = "cellml", "CVODE_myokit"
    model_id, obs = _lv(client)

    r = client.post("/api/protocol/run", json={"model_id": model_id, "params": {}})
    body = r.json()
    ours = body["cost"]["cost"]

    scored_by = {e: {**x.get("outputs", {}), "time": x.get("time", [])}
                 for e, x in enumerate(body.get("experiments", []))}
    for s in body.get("subexperiments") or []:
        scored_by[(s["experiment_idx"], s["subexperiment_idx"])] = s.get("outputs", {})

    parser = ObsAndParamDataParser()
    parsed = parser.parse_obs_data_json(obs_data_dict=obs)
    with tempfile.TemporaryDirectory() as d:
        obs_info = parser.process_obs_info(gt_df=parsed["gt_df"], output_dir=d,
                                           dt=engine_mod.engine.dt)
    proto = parser.process_protocol_and_weights(
        gt_df=parsed["gt_df"], protocol_info=parsed["protocol_info"],
        dt=engine_mod.engine.dt)

    pid = ParamID.__new__(ParamID)
    pid.obs_info, pid.protocol_info = obs_info, proto
    pid.cost_type = obs_info["cost_type"]
    pid.dt = engine_mod.engine.dt
    pid.model_type = "cellml"
    sfp = scriptFunctionParser()
    pid.cost_funcs_dict = pid.cost_funcs_dict_symbolic = sfp.get_cost_funcs_dict("numpy")
    pid.operation_funcs_dict = pid.operation_funcs_dict_symbolic = \
        sfp.get_operation_funcs_dict("numpy")
    pid._num_weighted_obs_by_exp_sub = None
    pid._refresh_num_weighted_obs_tables()

    total, denom = 0.0, 0
    # One table of computed items across the protocol, as CA's own cost loop keeps it (#521).
    with pid.accumulating_temp_results():
        for exp in range(len(proto["sim_times"])):
            for sub in range(proto["num_sub_per_exp"][exp]):
                seg = scored_by.get((exp, sub)) or scored_by.get(exp) or {}
                operands = [[np.asarray(seg.get(n, []), dtype=float)
                             for n in obs_info["operands"][JJ]]
                            for JJ in range(obs_info["num_obs"])]
                total += pid.get_cost_from_operands(operands, exp_idx=exp, sub_idx=sub)
                denom += pid._num_weighted_obs_by_exp_sub[exp][sub]

    assert ours == pytest.approx(total / float(denom))


def test_without_ca_the_panel_still_reports(monkeypatch):
    """A CA that cannot be reached must not lose the panel -- it degrades to the
    local walk, and says so, rather than showing nothing."""
    import obs_cost

    monkeypatch.setattr(obs_cost, "_ca_engine", lambda *a, **k: None)
    monkeypatch.setattr(obs_cost, "get_operation_funcs", lambda _d=None: {"max": max})
    monkeypatch.setattr(
        obs_cost, "get_cost_funcs", lambda _d=None: {"MSE": _mse})

    item = {"data_item_name": "x", "operation": "max", "operands": ["a/u"], "value": 1.0,
            "std": 1.0, "weight": 1.0, "cost_type": "MSE"}
    out = obs_cost.evaluate([item], {0: {"a/u": [3.0]}},
                            obs_data={"protocol_info": {}, "data_items": [item]})
    assert out["computed_by"] == "cuflynx"
    assert out["cost"] == pytest.approx(4.0)


# ---------------------------------------------------------------------------
# The emulator's cost, beside the solver's (#333)
#
# A calibration with "use the emulator" on minimises the *emulator's* cost while
# the Output plots show the solver's, and the two were never on screen together
# -- so a user comparing the reported best cost with the number above the plots
# was comparing two different functions with nothing to say so. Showing both is
# only defensible if they are the same arithmetic over different features, which
# is what these pin.
# ---------------------------------------------------------------------------
def _ca_labels(obs):
    """CA's own feature labels for an obs_data (use with the ``ca_cost`` fixture).

    Taken from CA rather than written out here on purpose: the emulator records
    these strings when it is trained, and the match has to be against *those*.
    """
    pid = obs_cost._ca_engine(obs, None, 0.01)
    assert pid is not None, _refused(obs)
    labels = obs_cost._ca_feature_labels(pid.obs_info)
    if labels is None:
        pytest.skip("this circulatory_autogen has no emulator feature labels")
    return labels


def test_the_emulator_cost_is_the_solver_cost_when_the_features_agree(ca_cost):
    """The strong form of "same arithmetic": feed the emulated path the very
    values the run produced and every number must come back identical -- cost,
    denominator, per-observable rows and all. Anything less and the gap between
    the two figures would be partly the implementation rather than wholly the
    surrogate's error."""
    obs = _obs_data(cost_type="MSE")
    solver = obs_cost._ca_evaluate(obs, {0: {"a/u": [1.0, 8.0]}}, None, 0.01)
    assert solver is not None, _refused(obs)
    (label,) = _ca_labels(obs)

    emulated = obs_cost.evaluate_features({label: solver["items"][0]["model"]}, obs)
    assert emulated == solver


def test_a_prediction_that_differs_scores_differently(ca_cost):
    """...and by exactly the cost func's own amount: MSE of 6 against 10 is 16,
    where the run's 8 was 4. A number that did not move with the prediction would
    be describing something other than the emulator."""
    obs = _obs_data(cost_type="MSE")
    (label,) = _ca_labels(obs)
    out = obs_cost.evaluate_features({label: 6.0}, obs)
    assert out["cost"] == pytest.approx(16.0)
    assert out["items"][0]["model"] == pytest.approx(6.0)
    assert out["items"][0]["percent_error"] == pytest.approx(-40.0)


def test_predictions_are_matched_by_cas_own_labels_not_the_plotting_name(ca_cost):
    """A plotting name can repeat across experiments; CA labels each feature by its
    item's own `data_item_name`, which may not. Matching on the plotting name would
    score one experiment's prediction against another's data -- silently, and only
    for the studies where it matters most."""
    item = _obs_data(cost_type="MSE")["data_items"][0]
    obs = {
        "protocol_info": {"pre_times": [0.0, 0.0], "sim_times": [[1.0], [1.0]]},
        "data_items": [dict(item, data_item_name="u exp 0"),
                       dict(item, data_item_name="u exp 1", experiment_idx=1, value=4.0)],
    }
    labels = _ca_labels(obs)
    assert labels == ["u exp 0", "u exp 1"]

    both = obs_cost.evaluate_features({labels[0]: 8.0, labels[1]: 3.0}, obs)
    # CA's mean per weighted observable over both experiments: (16 + 1) / 2 is
    # not it -- 8 against 10 is 4, 3 against 4 is 1, so 2.5.
    assert both["cost"] == pytest.approx(2.5)
    # The shared plotting name matches nothing, and nothing is scored at all.
    assert obs_cost.evaluate_features({"u": 8.0}, obs) is None


def test_a_feature_the_emulator_has_no_value_for_scores_nothing(ca_cost):
    """Not a partial cost: an unscored observable in a mean would read as a
    better fit than the solver's over the same data."""
    obs = _obs_data(cost_type="MSE")
    _ca_labels(obs)
    assert obs_cost.evaluate_features({"not a feature of this study": 8.0}, obs) is None
    assert obs_cost.evaluate_features({}, obs) is None
    assert obs_cost.evaluate_features({"x": 1.0}, None) is None


def test_without_ca_there_is_no_emulator_cost(monkeypatch):
    """`evaluate` degrades to the local walk when CA cannot be reached; this must
    not. The two figures sit side by side, so one computed by CA and the other by
    CUFLynx's approximation would be a comparison of engines dressed as a
    comparison of the model with its surrogate."""
    monkeypatch.setattr(obs_cost, "_ca_engine", lambda *a, **k: None)
    monkeypatch.setattr(obs_cost, "get_operation_funcs", lambda _d=None: {"max": max})
    monkeypatch.setattr(obs_cost, "get_cost_funcs", lambda _d=None: {"MSE": _mse})
    assert obs_cost.evaluate_features({"u (max a/u)": 8.0}, _obs_data(cost_type="MSE")) is None


def test_the_solver_cost_is_untouched_by_the_emulated_path(ca_cost):
    """The default call is byte-for-byte the call it always was: no features, no
    change. `evaluate` is what every run route uses, and the emulator being off
    must leave it exactly as it was."""
    obs = _obs_data(cost_type="MSE")
    run = {0: {"a/u": [1.0, 8.0]}}
    direct = obs_cost._ca_evaluate(obs, run, None, 0.01)
    assert direct is not None, _refused(obs)
    assert obs_cost.evaluate(obs["data_items"], run, None, obs_data=obs) == direct


# ---------------------------------------------------------------------------
# Why there is no em cost, when there is none
# ---------------------------------------------------------------------------
# The predicted features still draw their dotted overlay, so returning a bare
# None left the user with lines on the plot, no number beside them, and no way
# to tell a stale bundle from an edited obs_data from a series observable.
def _six_labels():
    """CA's feature labels for :func:`_six_item_obs`, in the emulator's output order.

    Since CA #466 a feature is labelled by the item's **identity** -- its
    `data_item_name` -- not by a label composed from `name_for_plotting` and the
    operation (`'mean(T_{p1}) (mean heat/T_p1)'`). The composed form could not be an
    identity: two items on one trace shared it, which is the collision #466 was opened
    for. Written out rather than derived from the fixture so that a change in CA's
    labelling fails here, which is the whole point of matching by label.
    """
    return [f'probe {i} {op}' for i in (1, 2, 3) for op in ('mean', 'min')]


def _six_item_obs():
    return {"protocol_info": {"pre_times": [0.0], "sim_times": [[1.0]]}, "data_items": [
        {"data_item_name": f"probe {i} {op}",
         "trace_name_for_plotting": f"{op}(T_{{p{i}}})",
         "data_type": "constant", "operation": op, "operands": [f"heat/T_p{i}"],
         "unit": "dimensionless", "weight": 1.0, "value": 0.4, "std": 0.05,
         "cost_type": "gaussian_MLE"}
        for i in (1, 2, 3) for op in ("mean", "min")
    ]}


@pytest.mark.integration
def test_a_missing_feature_names_the_observable_and_says_to_retrain(requires_ca, tmp_path):
    """The reported case: an obs_data item the emulator was not trained on."""
    labels = _six_labels()
    why = []
    result = obs_cost.evaluate_features(
        {lab: 0.4 for lab in labels[:-1]},   # one observable added since training
        _six_item_obs(), str(tmp_path), dt=0.02, why=why)
    assert result is None
    assert why, 'the failure must say why'
    assert labels[-1] in why[0], 'it must name the observable that has no prediction'
    assert 'retrain' in why[0].lower()


@pytest.mark.integration
def test_a_complete_prediction_scores_and_says_nothing(requires_ca, tmp_path):
    why = []
    result = obs_cost.evaluate_features(
        {lab: 0.4 for lab in _six_labels()}, _six_item_obs(), str(tmp_path), dt=0.02, why=why)
    # 0.0 here is a legitimate cost: the predictions equal the ground truth, so this
    # is a perfect fit rather than a failure -- which is exactly why "could not tell"
    # must never be reported as a number.
    assert result is not None and math.isfinite(result["cost"])
    assert len(result["items"]) == 6
    assert why == [], 'a cost that could be computed has nothing to explain'


@pytest.mark.unit
def test_no_obs_data_says_so_rather_than_naming_a_label():
    why = []
    assert obs_cost.evaluate_features({'a': 1.0}, None, None, why=why) is None
    assert 'obs_data' in why[0]


# ---------------------------------------------------------------------------
# The emulator's feature labels come from CA, through the resolver
# ---------------------------------------------------------------------------
# ``_ca_feature_labels`` used to spell the flat name outright:
#
#     from param_id.paramID import emulated_feature_labels
#
# which resolves on a 0.4.x CA only through the deprecation shim -- it is the line
# that emits ``DeprecationWarning: param_id is now libcuflynx.param_id`` in the
# unit run -- and stops resolving in 0.5.0, when the shim is deleted.
#
# The import sits inside ``except Exception: return None`` by design (a CA
# predating emulators has no such function). So the breakage would have been
# silent and total: None for every study, ``_emulated_operands`` gives up, and the
# emulator's "EM COST" disappears from the panel with a generic reason, no error,
# no log line and no failing test.
def _namespaced_only(monkeypatch, flat_name, module):
    """Register ``module`` under its ``libcuflynx.`` name and *only* that one.

    The post-shim CA of 0.5.0: the flat spelling is set to None, which is the
    idiom for "importing this raises ImportError".
    """
    import sys
    import types

    import ca_imports

    ca_imports.reset_cache()
    monkeypatch.setitem(sys.modules, ca_imports.NAMESPACE,
                        types.ModuleType(ca_imports.NAMESPACE))
    monkeypatch.setitem(sys.modules, f"{ca_imports.NAMESPACE}.{flat_name}", module)
    monkeypatch.setitem(sys.modules, flat_name, None)


def test_feature_labels_resolve_on_a_ca_with_no_flat_spelling_left(monkeypatch):
    import types

    fake = types.SimpleNamespace(
        emulated_feature_labels=lambda obs_info: ["u_{AR} [max]", "q_{LV} [min]"]
    )
    _namespaced_only(monkeypatch, "param_id.paramID", fake)

    assert obs_cost._ca_feature_labels({"num_obs": 2}) == ["u_{AR} [max]", "q_{LV} [min]"]


def test_feature_labels_are_none_on_a_ca_that_has_no_such_function(monkeypatch):
    """The case the swallowing ``except`` is *for*: a CA predating emulators. It
    must still degrade rather than raise -- the caller reports "cannot label"."""
    import types

    _namespaced_only(monkeypatch, "param_id.paramID", types.SimpleNamespace())

    assert obs_cost._ca_feature_labels({"num_obs": 2}) is None


def test_no_module_spells_a_ca_import_flat_outside_the_resolver():
    """A grep, deliberately: this is the rule CLAUDE.md states and the one that
    keeps being broken by a lazy import written inside a ``try``.

    ``param_id.paramID`` is the module that got it wrong; the sweep covers every
    flat CA top-level so the next one is caught in the same place.
    """
    import ast
    from pathlib import Path

    import ca_imports

    api_dir = Path(__file__).resolve().parents[1]
    # sim_worker_runner and export_pipeline carry the deliberate duplicates
    # (tests/test_ca_import_parity.py pins those); ca_imports is the resolver.
    exempt = {"ca_imports.py", "sim_worker_runner.py", "export_pipeline.py"}
    offenders = []
    for path in sorted(api_dir.glob("*.py")):
        if path.name in exempt:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""] if node.level == 0 else []
            else:
                continue
            for name in names:
                top = name.split(".", 1)[0]
                if top in ca_imports.CA_PACKAGES or top in ca_imports.RELOCATED_MODULES:
                    offenders.append(f"{path.name}:{node.lineno} imports {name!r}")

    assert offenders == [], (
        "circulatory_autogen must be reached through ca_imports.ca_import / "
        "ca_from, never by a literal import: " + "; ".join(offenders)
    )


class _SlowDict(dict):
    """A dict whose membership test and pop give way to other threads, so the races in a
    cache that checks, then reads, then evicts without a lock show up in a short run."""

    def __contains__(self, key):
        found = super().__contains__(key)
        time.sleep(0.0005)
        return found

    def pop(self, *args):
        time.sleep(0.0005)
        return super().pop(*args)


def test_the_engine_cache_is_safe_across_threads(monkeypatch):
    # Cost requests run in FastAPI's thread pool. Eight threads over six obs_data documents
    # and a cache of four keep evicting: an unlocked cache raises KeyError (a key evicted
    # between the check and the read, or popped twice) (#523).
    import ca_imports

    monkeypatch.setattr(ca_imports, "ensure_ca_path", lambda: None)
    monkeypatch.setattr(ca_imports, "ca_first_of", lambda *_a: object)
    monkeypatch.setattr(obs_cost, "_build_engine", lambda obs, _out, _dt: {"engine": obs["n"]})
    monkeypatch.setattr(obs_cost, "_ENGINES", _SlowDict())
    errors = []

    def work(start):
        try:
            for i in range(60):
                n = (start + i) % 6
                assert obs_cost._ca_engine({"n": n}, None, 0.01) == {"engine": n}
        except Exception as exc:  # noqa: BLE001 - collected and reported below
            errors.append(repr(exc))

    threads = [threading.Thread(target=work, args=(s,)) for s in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert len(obs_cost._ENGINES) <= obs_cost._ENGINES_LIMIT
