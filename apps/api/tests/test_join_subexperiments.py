"""Joining sub-experiment results (libcuflynx's join_segments): every output is as long as the
time vector, however each sub-experiment's result is shaped (an array, or a scalar padded to its
segment). Both callers, engine.join_subexperiments and sim_worker_runner._join_subexperiments, are
checked."""
import numpy as np
import pytest

import engine
import sim_worker_runner

JOINS = [engine.join_subexperiments, sim_worker_runner._join_subexperiments]


def _time(sims, dt):
    """The joined time as CA's helpers build it: int(sim_time / dt) steps per segment."""
    segs = [np.linspace(0, s, int(s / dt) + 1) for s in sims]
    t, start = [segs[0]], sims[0]
    for seg, s in zip(segs[1:], sims[1:]):
        t.append(seg[1:] + start)
        start += s
    return segs, np.concatenate(t)


@pytest.mark.parametrize("join", JOINS)
@pytest.mark.usefixtures("requires_ca")
def test_scalars_pad_to_their_own_segment(join):
    # 0.3 / 0.1 is 2.9999999999999996: int gives 2 steps, as the helpers do
    dt, sims = 0.1, [1.0, 0.3]
    segs, t = _time(sims, dt)
    results = {(0, 0): [np.arange(len(segs[0]), dtype=float), 7.0],
               (0, 1): [5.0, 7.0]}
    out = join(results, [t], {"sim_times": [sims], "pre_times": [0]}, dt)[0]
    assert [len(o) for o in out] == [len(t)] * 2 == [13, 13]
    np.testing.assert_array_equal(out[0][len(segs[0]):], 5.0)
    np.testing.assert_array_equal(out[1], 7.0)


@pytest.mark.parametrize("join", JOINS)
@pytest.mark.usefixtures("requires_ca")
def test_arrays_drop_the_shared_sample(join):
    dt, sims = 0.1, [0.5, 0.3, 0.2]
    segs, t = _time(sims, dt)
    results = {(0, k): [seg + 10 * k] for k, seg in enumerate(segs)}
    out = join(results, [t], {"sim_times": [sims], "pre_times": [0]}, dt)[0]
    assert len(out[0]) == len(t)
    np.testing.assert_allclose(out[0][:len(segs[0])], segs[0])
