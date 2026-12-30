"""Tests for the UQ job manager + endpoints.

Unit tests inject fake runner scripts (no Myokit). Reuse-mode UQ depends on a
completed calibration, so those tests drive a fake calibration first.
"""

import json
import time

import calibration as calibration_mod
import numpy as np
import pytest
import uq as uq_mod
from conftest import (
    WRITE_CA_RESULTS_SRC,
    LV_MODEL_PATH,
    LV_OBS_DATA_PATH,
    LV_PARAMS_CSV_PATH,
    upload_model,
)

# A fake UQ runner: writes a results.json with two per-parameter posteriors.
# The fakes persist what the real runners persist: posterior *samples* for UQ and
# circulatory_autogen's own best-fit files for calibration. The manager derives
# the histograms and the best fit from those (#210), so a fake writing a
# CUFLynx-shaped results.json would be testing a format nothing produces.
FAKE_UQ_RUNNER = """
import csv, json, sys
import numpy as np
from pathlib import Path
cfg = json.loads(Path(sys.argv[1]).read_text())
print("starting fake uq", flush=True)
out = Path(cfg["output_dir"])
out.mkdir(parents=True, exist_ok=True)
rng = np.random.default_rng(0)
samples = np.column_stack([rng.normal(1.0, 0.1, 200), rng.normal(2.0, 0.2, 200)])
np.save(str(out / "uq_posterior_samples.npy"), samples)
with open(out / "uq_param_names.csv", "w", newline="") as fh:
    csv.writer(fh).writerows([["a/x"], ["a/y"]])
print("__UQ_META__ " + json.dumps(
    {"method": cfg["settings"].get("method", "mcmc")}), flush=True)
print("__UQ_DONE__", flush=True)
"""

# A fake calibration runner that completes with best params (for reuse-mode UQ).
FAKE_CALIB_RUNNER = """
import json, sys
from pathlib import Path
""" + WRITE_CA_RESULTS_SRC + """
cfg = json.loads(Path(sys.argv[1]).read_text())
write_ca_results(cfg["output_dir"], [["a/x"], ["a/y"]], [1.5, 2.0], 0.25)
print("__CALIBRATION_DONE__", flush=True)
"""


def _install_uq_runner(tmp_path, src=FAKE_UQ_RUNNER) -> None:
    path = tmp_path / "fake_uq_runner.py"
    path.write_text(src)
    uq_mod.uq.runner_path = str(path)


def _install_calib_runner(tmp_path, src=FAKE_CALIB_RUNNER) -> None:
    path = tmp_path / "fake_calib_runner.py"
    path.write_text(src)
    calibration_mod.calibration.runner_path = str(path)


def _setup_model_obs_params(client, model_path, obs_path, params_path) -> str:
    model_id = upload_model(client, model_path)["model_id"]
    obs = json.loads(obs_path.read_text())
    assert client.post(
        "/api/obs_data/upload", json={"model_id": model_id, "obs_data": obs}
    ).status_code == 200
    with open(params_path, "rb") as fh:
        assert client.post(
            f"/api/params_for_id/upload?model_id={model_id}",
            files={"file": (params_path.name, fh, "text/csv")},
        ).status_code == 200
    return model_id


def _wait(client, prefix, job_id, timeout=15):
    offset = 0
    lines: list[str] = []
    deadline = time.time() + timeout
    while time.time() < deadline:
        s = client.get(f"/api/{prefix}/{job_id}/status?offset={offset}").json()
        lines += s["lines"]
        offset = s["next_offset"]
        if s["state"] != "running":
            return s, lines
        time.sleep(0.05)
    raise AssertionError("job did not finish; lines:\n" + "\n".join(lines))


def _run_calibration_to_completion(client, model_id, working_dir):
    r = client.post("/api/calibration/run",
                    json={"model_id": model_id, "settings": {"working_dir": working_dir}})
    assert r.status_code == 200, r.text
    status, _ = _wait(client, "calibration", r.json()["job_id"])
    assert status["state"] == "done"


# ---------------------------------------------------------------------------
def test_uq_defaults(client):
    body = client.get("/api/uq/defaults").json()
    assert body["method"] == "mcmc"
    assert body["methods"] == ["mcmc", "laplace"]
    assert body["run_calibration_first"] is False
    assert body["cost_type"] == "gaussian_MLE"


def test_uq_build_command_single_vs_mpiexec(monkeypatch):
    monkeypatch.setattr(
        uq_mod.shutil,
        "which",
        lambda name, *a, **k: "/usr/bin/mpiexec" if name == "mpiexec" else None,
    )
    mgr = uq_mod.UQManager()
    single = mgr.build_command({"num_cores": 1}, "/tmp/c.json")
    assert "mpiexec" not in single[0]
    parallel = mgr.build_command({"num_cores": 3}, "/tmp/c.json")
    assert "mpiexec" in parallel[0] and parallel[1:3] == ["-n", "3"]


def test_uq_build_command_falls_back_to_single_core_without_mpiexec(monkeypatch):
    monkeypatch.setattr(uq_mod.shutil, "which", lambda *a, **k: None)
    mgr = uq_mod.UQManager()
    cmd = mgr.build_command({"num_cores": 3}, "/tmp/c.json")
    assert "mpiexec" not in " ".join(cmd)
    assert "-n" not in cmd


def test_uq_requires_obs_and_params_422(client, tmp_path):
    _install_uq_runner(tmp_path)
    model_id = upload_model(client, LV_MODEL_PATH)["model_id"]  # no obs/params
    resp = client.post("/api/uq/run", json={"model_id": model_id, "settings": {}})
    assert resp.status_code == 422


def test_uq_reuse_without_calibration_422(client, tmp_path):
    """Default (reuse) mode errors informatively when no calibration has completed."""
    _install_uq_runner(tmp_path)
    model_id = _setup_model_obs_params(
        client, LV_MODEL_PATH, LV_OBS_DATA_PATH, LV_PARAMS_CSV_PATH
    )
    resp = client.post("/api/uq/run", json={"model_id": model_id, "settings": {}})
    assert resp.status_code == 422
    assert "calibration" in resp.json()["detail"].lower()


def test_uq_run_calibration_first_completes(client, tmp_path):
    """Self-contained mode needs no prior calibration."""
    _install_uq_runner(tmp_path)
    model_id = _setup_model_obs_params(
        client, LV_MODEL_PATH, LV_OBS_DATA_PATH, LV_PARAMS_CSV_PATH
    )
    resp = client.post(
        "/api/uq/run",
        json={"model_id": model_id, "settings": {"working_dir": str(tmp_path), "run_calibration_first": True}},
    )
    assert resp.status_code == 200, resp.text
    status, lines = _wait(client, "uq", resp.json()["job_id"])
    assert status["state"] == "done", lines
    assert status["method"] == "mcmc"
    assert [p["qname"] for p in status["params"]] == ["a/x", "a/y"]
    # Binned by the manager from the samples the run persisted, so the histogram
    # is derived rather than round-tripped: edges = counts + 1, and the summary
    # matches the distribution the fake sampled from.
    posterior = status["params"][0]
    assert len(posterior["bins"]) == len(posterior["counts"]) + 1
    assert posterior["mean"] == pytest.approx(1.0, abs=0.05)
    assert posterior["std"] == pytest.approx(0.1, abs=0.03)


def test_uq_reuse_after_calibration_completes(client, tmp_path):
    _install_calib_runner(tmp_path)
    _install_uq_runner(tmp_path)
    model_id = _setup_model_obs_params(
        client, LV_MODEL_PATH, LV_OBS_DATA_PATH, LV_PARAMS_CSV_PATH
    )
    _run_calibration_to_completion(client, model_id, str(tmp_path))

    resp = client.post(
        "/api/uq/run",
        json={"model_id": model_id, "settings": {"working_dir": str(tmp_path), "method": "laplace"}},
    )
    assert resp.status_code == 200, resp.text
    status, lines = _wait(client, "uq", resp.json()["job_id"])
    assert status["state"] == "done", lines
    assert status["method"] == "laplace"


def test_uq_unknown_model_404(client):
    assert client.post(
        "/api/uq/run", json={"model_id": "nope", "settings": {}}
    ).status_code == 404


def test_uq_status_unknown_job_404(client):
    assert client.get("/api/uq/nope/status").status_code == 404


def test_a_cancelled_run_keeps_the_posterior_it_had_sampled(tmp_path, monkeypatch):
    """Cancelling used to discard the run: the posterior comes from a file the runner writes
    only on a clean finish, so Analysis stayed empty with thousands of usable draws on disk.
    Since CA #418 writes the chain as it samples, a cancelled run has one -- shorter than asked
    for, which is a reason to label it, not to throw it away."""
    import numpy as np

    import uq as uq_mod

    run_dir = tmp_path / "mcmc_model_obs"
    run_dir.mkdir()
    chain = np.cumsum(np.random.default_rng(0).normal(size=(400, 4, 2)) * 0.1, axis=0)
    np.save(run_dir / "mcmc_chain.npy", chain)

    job = uq_mod.UQJob("j1", str(tmp_path))
    job.state = "cancelled"
    job.burn_in = 0.5
    job.target_steps = 400

    uq_mod.uq._salvage_partial(job)

    assert job.params, "a cancelled run's chain was thrown away"
    assert len(job.params) == 2
    assert "partial chain" in (job.warning or "")


def test_a_cancel_with_no_chain_is_still_a_clean_cancel(tmp_path):
    import uq as uq_mod

    job = uq_mod.UQJob("j2", str(tmp_path))
    job.state = "cancelled"
    uq_mod.uq._salvage_partial(job)          # must not raise
    assert job.params is None


def test_the_uq_engine_is_built_with_ca_uq_options(monkeypatch, tmp_path):
    """The runner passes ``UQ_options=`` to CVS0DParamID, with no signature probe."""
    import types

    import uq_runner
    from conftest import set_ca_module

    seen = {}

    class FakeParamID:
        def __init__(self, **kwargs):
            seen.update(kwargs)

    set_ca_module(monkeypatch, "param_id.paramID", types.SimpleNamespace(CVS0DParamID=FakeParamID))
    config = {"model_path": "m.cellml", "params_path": str(tmp_path / "p.json"),
              "output_dir": str(tmp_path)}
    uq_runner._make_param_id(config, {}, "obs.json", mcmc=True,
                             options_key="UQ_options", options={"num_steps": 5})

    assert seen["UQ_options"] == {"num_steps": 5}
    assert "mcmc_options" not in seen
    assert not hasattr(uq_runner, "uq_options_kwarg")


def test_the_posterior_predictive_check_is_left_to_find_the_mcmc_runs_dir(monkeypatch):
    """CA reads the chain from, and saves the check into, the MCMC run's own directory
    (``mcmc_<prefix>_<obs>``) when no output_dir is given; the working dir holds no chain."""
    import types

    import uq_runner
    from conftest import set_ca_module

    seen = {}

    def check(**kwargs):
        seen.update(kwargs)
        return types.SimpleNamespace(
            summary=lambda: "", coverage={}, predictions=types.SimpleNamespace(shape=(3,)),
            used_emulator=False, failures=0)

    set_ca_module(monkeypatch, "param_id.posterior_predictive",
                  types.SimpleNamespace(posterior_predictive=check))
    engine = object()
    assert uq_runner._posterior_predictive({}, engine) is not None
    assert seen["client"] is engine
    assert seen.get("output_dir") is None
    assert seen.get("samples") is None

    # A Laplace approximation has no chain: its check draws from its samples and is saved
    # where the runner says (CA raised "no mcmc_chain.npy" for it before).
    seen.clear()
    draws = [[1.0, 2.0], [1.1, 2.1]]
    assert uq_runner._posterior_predictive({}, engine, samples=draws,
                                           output_dir="/w") is not None
    assert seen["samples"] is draws and seen["output_dir"] == "/w"


def _run_laplace(monkeypatch, tmp_path, covariance, check):
    """``uq_runner.run`` of a Laplace approximation on a fake CA giving ``covariance``."""
    import types

    import uq_runner
    from conftest import set_ca_module

    class FakeParamID:
        param_id = object()

        def get_param_names(self):
            return [["m/a"], ["m/b"], ["m/c"]]

    class FakeIA:
        rank = 0

        def __init__(self, *args, **kwargs):
            pass

        def set_best_param_vals(self, best):
            self.mean_Laplace = best

        def run(self, options):
            self.covariance_matrix_Laplace = np.array(covariance, dtype=float)

    set_ca_module(monkeypatch, "param_id.paramID", types.SimpleNamespace(
        ensure_mle_cost_type_for_bayesian_inner=lambda *args: None))
    set_ca_module(monkeypatch, "identifiabilty_analysis.identifiabilityAnalysis",
                  types.SimpleNamespace(IdentifiabilityAnalysis=FakeIA))
    set_ca_module(monkeypatch, "param_id.posterior_predictive",
                  types.SimpleNamespace(posterior_predictive=check))
    monkeypatch.setattr(uq_runner, "_ensure_ca_on_path", lambda: None)
    monkeypatch.setattr(uq_runner, "with_ca_obs_path", lambda config: config)
    monkeypatch.setattr(uq_runner, "_mle_obs_path", lambda *args: "obs.json")
    monkeypatch.setattr(uq_runner, "_make_param_id", lambda *args, **kwargs: FakeParamID())
    monkeypatch.setattr(uq_runner, "_ia_options", lambda settings: {"method": uq_runner.LAPLACE})
    return uq_runner.run({
        "model_path": "m.cellml", "params_path": str(tmp_path / "p.json"), "seed": 1,
        "output_dir": str(tmp_path), "settings": {"method": "laplace"},
        "best_params": {"m/a": 1.0, "m/b": 2.0, "m/c": 3.0}})


def _saved_check(seen):
    """A fake CA posterior predictive check that saves its predictions where CA does."""
    import types

    def check(**kwargs):
        seen.update(kwargs)
        np.savez(f"{kwargs['output_dir']}/posterior_predictive.npz",
                 predictions=np.random.normal(size=(3, 1)), ground_truth=[0.0], std=[1.0],
                 labels=["obs"])
        return types.SimpleNamespace(
            summary=lambda: "", coverage={"levels": {}},
            predictions=types.SimpleNamespace(shape=(3,)), used_emulator=False, failures=0)

    return check


def test_a_laplace_covariance_with_nan_samples_the_identified_parameters(
        client, monkeypatch, tmp_path, capsys):
    """CA gives NaN for the row and column of a parameter the data does not identify; numpy
    cannot sample that covariance ("SVD did not converge")."""
    import ca_run_history

    seen = {}
    nan = float("nan")
    result = _run_laplace(monkeypatch, tmp_path,
                          [[0.04, nan, 0.03], [nan, nan, nan], [0.03, nan, 0.09]],
                          _saved_check(seen))

    a, b, c = result["params"]
    assert a["std"] == pytest.approx(0.2, rel=0.05) and c["std"] == pytest.approx(0.3, rel=0.05)
    assert b["std"] is None and b["mean"] == 2.0 and b["not_identifiable"]
    assert ca_run_history.uq_distributions(str(tmp_path)) == [a, b, c]
    json.dumps(result, allow_nan=False)

    # The model is run with the parameter at its best fit, never at NaN, and the log says so.
    draws = seen["samples"]
    assert np.isfinite(draws).all() and (draws[:, 1] == 2.0).all()
    assert np.cov(draws[:, 0], draws[:, 2])[0, 1] == pytest.approx(0.03, rel=0.1)
    out = capsys.readouterr().out
    assert "not identified by the Laplace approximation: m/b" in out
    assert "m/b held at the best fit" in out

    # ... and so does the reopened check, until a run identifies every parameter
    def reopened():
        found = client.get("/api/working-dir/load", params={"dir": str(tmp_path)}).json()
        return found["uq"]["posterior_predictive"]

    assert reopened()["held"] == ["m/b"]
    _run_laplace(monkeypatch, tmp_path, np.eye(3) * 0.04, _saved_check(seen))
    assert reopened()["available"] and reopened()["held"] == []


def test_a_reopened_run_says_which_method_it_was(client, monkeypatch, tmp_path):
    """Nothing in the folder said it, so every reopened run was headed MCMC."""
    import ca_run_history

    def reopened():
        return client.get("/api/working-dir/load", params={"dir": str(tmp_path)}).json()["uq"]

    _run_laplace(monkeypatch, tmp_path, np.eye(3) * 0.04, None)
    assert reopened()["params"] and reopened()["method"] == "laplace"
    # an MCMC run after it, in the same working dir
    ca_run_history.write_uq_samples(str(tmp_path), np.ones((4, 1)), ["m/a"], method="mcmc")
    assert reopened()["method"] == "mcmc"
    # a folder from before the method was recorded: not guessed
    (tmp_path / ca_run_history.UQ_METHOD_FILE).unlink()
    assert reopened()["params"] and reopened()["method"] is None


def test_a_laplace_covariance_that_identifies_nothing_stops_and_says_so(monkeypatch, tmp_path):
    with pytest.raises(RuntimeError, match="does not identify any parameter.*m/a, m/b, m/c"):
        _run_laplace(monkeypatch, tmp_path, np.full((3, 3), np.nan), None)
    assert not list(tmp_path.glob("uq_*"))


@pytest.mark.integration
def test_a_real_calibration_then_mcmc_is_read_back_from_the_working_dir(
    client, requires_simulation, tmp_path
):
    """Both run through the real runners into one working dir: the chain, its parameter
    names and the posterior are read back whichever directory this CA put the MCMC run in
    (``mcmc_<prefix>_<obs>`` with CA #650, the calibration's before it)."""
    import os

    import ca_run_history
    from conftest import RESOURCES_DIR

    model_id = _setup_model_obs_params(
        client, RESOURCES_DIR / "3compartment_flat.cellml",
        RESOURCES_DIR / "3compartment_obs_data.json",
        RESOURCES_DIR / "3compartment_params_for_id.csv")
    out = str(tmp_path / "work")
    os.makedirs(out)
    r = client.post("/api/calibration/run", json={"model_id": model_id, "settings": {
        "param_id_method": "genetic_algorithm", "num_calls_to_function": 30,
        "DEBUG": True, "dt": 0.01, "config_outputs_dir": out}})
    assert r.status_code == 200, r.text
    status, lines = _wait(client, "calibration", r.json()["job_id"], timeout=300)
    assert status["state"] == "done", "\n".join(lines)

    r = client.post("/api/uq/run", json={"model_id": model_id, "settings": {
        "method": "mcmc", "num_steps": 40, "num_walkers": 8, "DEBUG": True, "dt": 0.01,
        "posterior_predictive": False, "config_outputs_dir": out}})
    assert r.status_code == 200, r.text
    status, lines = _wait(client, "uq", r.json()["job_id"], timeout=300)
    assert status["state"] == "done", "\n".join(lines)

    uq_dir = ca_run_history.uq_run_dir(out)
    assert uq_dir and os.path.isfile(os.path.join(uq_dir, ca_run_history.MCMC_CHAIN_FILE))
    if ca_run_history.uq_case_method() == "mcmc" and os.path.basename(uq_dir).startswith("mcmc_"):
        assert ca_run_history.find_run_dir(out) != uq_dir, "the calibration keeps its own dir"
    assert [p["qname"] for p in ca_run_history.uq_distributions(out)]
    assert status.get("params"), "the posterior reached the UQ status"
