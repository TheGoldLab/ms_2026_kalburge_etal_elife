"""Tests for pigeon.cp_reweighting and simulate_stopping_trials' ``post_gain`` (Figure 7 reweighting test).

The simulator tests check that ``post_gain`` = 1 changes nothing, and that with no sensory noise
the commit step and choice follow the reweighted decision variable recomputed from the on-screen
steps. The analysis tests check the regression rows of a hand-made trial, that the
group-intercept logistic fit recovers known coefficients, and that the rises-minus-falls weight
ratio separates simulated reweighting from a position bound in the expected direction.
"""

import numpy as np
import pandas as pd
import pytest

from pigeon.cp_reweighting import (
    _fit_logit_group_intercepts,
    get_reweighting_bootstrap,
    get_reweighting_design,
    get_reweighting_stats,
)
from pigeon.stopping import simulate_stopping_trials

SIM = {"generative_std": 0.05, "bound_scale": 0.25, "bound_cv": 0.2, "ndt_probs": (1.0, 0.0, 0.0), "max_steps": 60}


def test_post_gain_one_changes_nothing():
    kw = {**SIM, "num_trials": 300, "generative_mean": 0.01, "change_point": 4, "generative_mean_post": 0.03}
    a = simulate_stopping_trials(**kw, sensory_std=0.02, rng=np.random.default_rng(1))
    b = simulate_stopping_trials(**kw, sensory_std=0.02, post_gain=1.0, rng=np.random.default_rng(1))
    pd.testing.assert_frame_equal(a.drop(columns="steps"), b.drop(columns="steps"))


def test_post_gain_bound_and_choice_use_reweighted_position():
    cp, gain = 5, 3.0
    sim = simulate_stopping_trials(
        **{**SIM, "bound_cv": 0.3},
        num_trials=400,
        generative_mean=0.01,
        change_point=cp,
        generative_mean_post=0.03,
        post_gain=gain,
        rng=np.random.default_rng(2),
    )
    sim = sim[sim["commit_type"] == "bound"]
    assert len(sim) > 300
    for steps, k, mult, choice in sim[["steps", "commit_step", "bound_multiplier", "choice"]].itertuples(index=False):
        x = np.asarray(steps)
        # trials that commit before the change point have no post-change positions to reweight
        dv = x if k < cp else np.where(np.arange(len(x)) >= cp, x[cp - 1] + gain * (x - x[cp - 1]), x)
        theta = SIM["bound_scale"] * mult
        assert abs(dv[k]) >= theta - 1e-12
        assert np.all(np.abs(dv[1:k]) < theta)
        assert choice == (dv[k] > 0)


def test_design_rows_of_a_hand_made_trial():
    trials = pd.DataFrame(
        {
            "subject_index": [7, 7, 7],
            "block_index": [3, 3, 3],
            "steps": [[0, 0.1, 0.2, 0.1, -0.3, -0.4, -0.5], [0, 0.1, 0.2, 0.3], [0, 0.1, 0.2]],
            "RT": [7, 4, 3],
            "choice": [0.0, 1.0, 1.0],
            "change_point": [3, 3, 0],  # trial 2 decides at step 2 < cp; trial 3 has no change point
        }
    )
    hz, ch = get_reweighting_design(trials, pd.Series({7: 1}))
    # decision step k = RT - 1 - NDT = 5; x_pre = x[2] = 0.2; post-change steps j = 3, 4, 5
    np.testing.assert_allclose(hz["a"], [0.1, 0.3, 0.4])
    np.testing.assert_allclose(hz["p"], [0.2, -0.2, -0.2])  # signed by the current side
    assert hz["t"].tolist() == [0, 1, 2] and hz["stop"].tolist() == [False, False, True]
    assert len(ch) == 1 and ch.loc[0, "x"] == -0.4 and ch.loc[0, "p"] == 0.2


def test_logit_fit_recovers_coefficients():
    rng = np.random.default_rng(3)
    n = 30_000
    groups = rng.integers(0, 3, n)
    X = rng.normal(size=(n, 2))
    eta = np.array([-1.0, 0.0, 1.0])[groups] + X @ [1.5, -0.5]
    y = (rng.random(n) < 1 / (1 + np.exp(-eta))).astype(float)
    np.testing.assert_allclose(_fit_logit_group_intercepts(X, y, groups), [1.5, -0.5], atol=0.06)


def _sim_blocks(gains, rng):
    out = []
    for block, (m0, m1) in ((3, (0.01, 0.03)), (4, (0.03, 0.01))):
        s = simulate_stopping_trials(
            **SIM,
            num_trials=3000,
            generative_mean=m0,
            sensory_std=0.02,
            change_point=rng.integers(3, 10, 3000),
            generative_mean_post=m1,
            post_gain=gains[block],
            rng=rng,
        )
        out.append(s.assign(subject_index=0, block_index=block))
    return get_reweighting_design(pd.concat(out, ignore_index=True), pd.Series({0: 1}))


def test_rises_minus_falls_ratio_detects_reweighting():
    rng = np.random.default_rng(4)
    diffs = {}
    for name, gains in (("bound", {3: 1.0, 4: 1.0}), ("reweight", {3: 3.0, 4: 1 / 3})):
        hz, ch = _sim_blocks(gains, rng)
        r = {b: get_reweighting_stats(hz, ch, b) for b in (3, 4)}
        diffs[name] = {k: r[3][k] - r[4][k] for k in ("r_stop", "r_choice")}
    for k in ("r_stop", "r_choice"):
        assert abs(diffs["bound"][k]) < 0.3
        assert diffs["reweight"][k] < diffs["bound"][k] - 0.5


def test_bootstrap_rows_and_diff():
    hz, ch = _sim_blocks({3: 1.0, 4: 1.0}, np.random.default_rng(5))
    # two pseudo-subjects so resampling has something to vary
    ch["subj"] = np.arange(len(ch)) % 2
    hz["subj"] = np.random.default_rng(6).integers(0, 2, len(hz))
    boot = get_reweighting_bootstrap(hz, ch, n_boot=3, rng=np.random.default_rng(7))
    assert len(boot) == 9 and set(boot["block"].astype(str)) == {"3", "4", "diff"}
    wide = boot.set_index(["boot", "block"])["r_stop"].unstack()
    np.testing.assert_allclose(wide["diff"], wide[3] - wide[4])


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
