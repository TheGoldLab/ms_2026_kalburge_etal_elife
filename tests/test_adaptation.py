"""
Tests for pigeon.adaptation: trial-to-trial structure of the bound and the adaptation curves.

Each test builds a small synthetic data table whose answer is known by construction (independent
vs. autocorrelated bounds, a planted post-error change, trials the quality filter should drop) and
checks that the statistic recovers it. All run in well under a second.
"""

import numpy as np
import pandas as pd

from pigeon.adaptation import (
    between_block_significance,
    compute_per_subject_curves_with_nulls,
    fit_group_adaptation_tau,
    fit_subject_adaptation_amplitude,
    get_amplitude_split_half_reliability,
    get_post_error_bound_effect,
    get_sequential_bound_stats,
)


def test_sequential_bound_stats_independent_vs_autocorrelated():
    """
    Lag-1 correlation and the slope of the next change on the current bound separate independent from AR(1)
    bounds; rows are shuffled, so trials must be ordered by trial_number.
    """
    rng = np.random.default_rng(0)
    n = 4000
    iid = rng.normal(0.4, 0.1, n)
    ar = np.empty(n)
    ar[0] = 0.4
    for i in range(1, n):  # AR(1) with coefficient 0.6 around 0.4
        ar[i] = 0.4 + 0.6 * (ar[i - 1] - 0.4) + rng.normal(0, 0.08)
    # Rows shuffled: the statistics must order trials by trial_number, not by row.
    d = pd.concat(
        [
            pd.DataFrame({"subject_index": s, "block_index": 1, "trial_number": np.arange(n), "abs_bound": v})
            for s, v in ((1, iid), (2, ar))
        ]
    ).sample(frac=1, random_state=1)
    st = get_sequential_bound_stats(d)
    assert abs(st.loc[(1, 1), "delta_slope"] + 1) < 0.05 and abs(st.loc[(1, 1), "lag1_r"]) < 0.05
    assert abs(st.loc[(2, 1), "lag1_r"] - 0.6) < 0.05 and abs(st.loc[(2, 1), "delta_slope"] + 0.4) < 0.05
    assert abs(st.loc[(1, 1), "sd"] - 0.1) < 0.01


def test_sequential_bound_stats_min_trials():
    """Subject-blocks with fewer than min_trials report their count but NaN statistics."""
    d = pd.DataFrame(
        {"subject_index": 1, "block_index": 1, "trial_number": range(5), "abs_bound": [0.1, 0.2, 0.3, 0.2, 0.1]}
    )
    st = get_sequential_bound_stats(d, min_trials=20)
    assert st.loc[(1, 1), "n_trials"] == 5 and np.isnan(st.loc[(1, 1), "delta_slope"])


def _post_error_sequence(rng, n, effect, carry=0.5):
    """Bounds with carryover; errors more likely after low bounds; optional post-error boost."""
    v, correct = np.empty(n), np.empty(n)
    v[0], correct[0] = 1.0, 1
    for i in range(1, n):
        v[i] = 1 + carry * (v[i - 1] - 1) + effect * (1 - correct[i - 1]) + rng.normal(0, 0.2)
        correct[i] = rng.random() < np.clip(0.8 + 0.5 * (v[i] - 1), 0.05, 0.95)
    return v, correct


def test_post_error_bound_effect_recovers_boost_despite_carryover():
    """
    A planted post-error increase is recovered, and no effect is found without one, even though errors follow low
    bounds and bounds carry over between trials.
    """
    rng = np.random.default_rng(2)
    rows = []
    for s, effect in ((1, 0.0), (2, 0.2)):
        v, correct = _post_error_sequence(rng, 20000, effect)
        v[rng.random(len(v)) < 0.2] = np.nan  # unmeasured trials: previous value imputed
        rows.append(
            pd.DataFrame(
                {
                    "subject_index": s,
                    "block_index": 1,
                    "trial_number": np.arange(len(v)),
                    "abs_bound": v,
                    "correct": correct,
                }
            )
        )
    st = get_post_error_bound_effect(pd.concat(rows).sample(frac=1, random_state=0))
    med = {s: np.nanmedian(r.abs_bound) for s, r in zip((1, 2), rows)}
    assert abs(st.loc[(1, 1), "post_error_effect"]) < 0.02
    assert abs(st.loc[(2, 1), "post_error_effect"] * med[2] - 0.2) < 0.03
    assert st.loc[(1, 1), "n_prev_imputed"] > 0


def test_post_error_bound_effect_needs_previous_trial_and_errors():
    """Trials whose previous trial is missing are not used, and with no errors the effect is NaN."""
    d = pd.DataFrame(
        {"subject_index": 1, "block_index": 1, "trial_number": [1, 2, 4, 5, 6] * 4, "abs_bound": 1.0, "correct": 1}
    )
    d["trial_number"] += np.repeat([0, 10, 20, 30], 5)
    st = get_post_error_bound_effect(d, min_post_error=1, min_trials=1)
    assert st.loc[(1, 1), "n_trials"] == 12 and st.loc[(1, 1), "n_post_error"] == 0
    assert np.isnan(st.loc[(1, 1), "post_error_effect"])


def test_apply_quality_filter_keeps_wall_hits_and_short_trials():
    """
    apply_quality_filter=False keeps wall hits and DT = 1 trials (as the PD analysis needs), so a change carried
    only by those trials becomes detectable.
    """
    # One subject, two blocks; every other trial is a wall hit with DT = 1, and only those trials carry the
    # between-block change. The standard filter drops them; apply_quality_filter=False keeps them.
    n = 40
    rows = []
    for block, shift in ((1, 0.0), (2, 0.3)):
        l_odd = np.arange(n) % 2 == 1
        rows.append(
            pd.DataFrame(
                {
                    "subject_index": 1,
                    "block_index": block,
                    "trial_number": np.arange(1, n + 1),
                    "abs_bound": np.where(l_odd, 0.3 + shift, 0.3) + np.linspace(0, 0.01, n),
                    "DT": np.where(l_odd, 1, 3),
                    "wall_hit": l_odd,
                }
            )
        )
    d = pd.concat(rows, ignore_index=True)
    p_std, _ = between_block_significance(d, [1, 2])
    p_all, sig_all = between_block_significance(d, [1, 2], apply_quality_filter=False)
    assert p_std[0, 1] > 0.05 and p_all[0, 1] < 0.05 and sig_all[0, 1]
    _, curves_std, _, _ = compute_per_subject_curves_with_nulls(d, 10, [1], n_perm=2)
    _, curves_all, _, _ = compute_per_subject_curves_with_nulls(d, 10, [1], n_perm=2, apply_quality_filter=False)
    # The z-scored curves differ because the kept trials differ.
    assert not np.allclose(curves_std, curves_all, equal_nan=True)


def _decay_table(rng, tau, A, n_subj=40, n_trials=60, drop=0.1):
    """Single-trial values A*exp(-t/tau) + N(0, 1) per subject (block 1), with some trials missing."""
    rows = []
    for subj in range(n_subj):
        t = np.arange(1, n_trials + 1)
        t = t[rng.random(n_trials) > drop]
        rows.append(
            pd.DataFrame(
                {
                    "subject_index": subj,
                    "block_index": 1,
                    "trial_number": t,
                    "abs_bound": A * np.exp(-t / tau) + rng.standard_normal(len(t)),
                }
            )
        )
    return pd.concat(rows, ignore_index=True)


def _single_trial_curves(d, max_trial=40):
    trial_nums, curves, _, _ = compute_per_subject_curves_with_nulls(
        d, max_trial, [1], half_win=0, min_win=1, n_perm=1, zscore=False, apply_quality_filter=False
    )
    return trial_nums, curves


def test_fit_group_adaptation_tau_recovers_tau():
    """The pooled single-trial fit recovers a planted tau, and its bootstrap interval covers it."""
    rng = np.random.default_rng(1)
    for tau in (3.0, 12.0):
        trial_nums, curves = _single_trial_curves(_decay_table(rng, tau, A=1.0))
        assert np.all(np.isfinite(curves[np.isfinite(curves)]))
        fit = fit_group_adaptation_tau(trial_nums, curves, [1], n_boot=200, rng=np.random.default_rng(2)).loc[1]
        assert fit.n_subjects == 40 and fit.n_boot_failed == 0
        assert fit.tau_lo < tau < fit.tau_hi
        assert abs(np.log(fit.tau / tau)) < np.log(1.6)
        assert fit.A_lo > 0


def test_fit_group_adaptation_tau_flat_data():
    """With no adaptation the offset's interval covers 0 (tau is then unconstrained)."""
    rng = np.random.default_rng(3)
    trial_nums, curves = _single_trial_curves(_decay_table(rng, 5.0, A=0.0))
    fit = fit_group_adaptation_tau(trial_nums, curves, [1], n_boot=200, rng=np.random.default_rng(4)).loc[1]
    assert fit.A_lo < 0 < fit.A_hi


def test_fit_group_adaptation_tau_reproducible():
    """Same seed, same interval."""
    rng = np.random.default_rng(5)
    trial_nums, curves = _single_trial_curves(_decay_table(rng, 6.0, A=1.0, n_subj=15))
    a, b = (
        fit_group_adaptation_tau(trial_nums, curves, [1], n_boot=50, rng=np.random.default_rng(6)) for _ in range(2)
    )
    pd.testing.assert_frame_equal(a, b)


def _amplitude_curves(rng, A_true, tau=8.0, n_t=40, noise=1.0, miss=0.1):
    """Single-trial curves C + A*exp(-t/tau) + noise, one block, a fraction of trials missing."""
    t = np.arange(1, n_t + 1)
    C = rng.normal(0, 0.3, len(A_true))
    y = C[:, None] + A_true[:, None] * np.exp(-t / tau) + rng.normal(0, noise, (len(A_true), n_t))
    y[rng.random(y.shape) < miss] = np.nan
    return t, y[:, :, None], C


def test_fit_subject_adaptation_amplitude_matches_lstsq_and_recovers_A():
    """The closed form equals lstsq on each subject's finite trials, and A is unbiased across subjects."""
    rng = np.random.default_rng(1)
    A_true = rng.normal(1.0, 0.5, 400)
    t, y, _ = _amplitude_curves(rng, A_true)
    fit = fit_subject_adaptation_amplitude(t, y, [8.0], [1], list(range(400)))
    for s in (0, 7, 123):
        lok = np.isfinite(y[s, :, 0])
        X = np.column_stack([np.ones(lok.sum()), np.exp(-t[lok] / 8.0)])
        C_ls, A_ls = np.linalg.lstsq(X, y[s, lok, 0], rcond=None)[0]
        assert np.isclose(fit.loc[(s, 1), "A"], A_ls) and np.isclose(fit.loc[(s, 1), "C"], C_ls)
    err = fit["A"].to_numpy() - A_true
    assert abs(err.mean()) < 0.1
    # The regression SE matches the actual spread of the estimates.
    assert 0.8 < err.std() / fit["A_se"].median() < 1.25


def test_fit_subject_adaptation_amplitude_permutation_p():
    """A large planted change gives small p; no change gives roughly uniform p; too few trials gives NaN."""
    rng = np.random.default_rng(2)
    A_true = np.r_[np.full(30, 3.0), np.zeros(200)]
    t, y, _ = _amplitude_curves(rng, A_true, miss=0.0)
    y[-1, 2:, 0] = np.nan  # 2 trials: no fit
    perm = np.stack([rng.permuted(y, axis=1) for _ in range(199)])
    fit = fit_subject_adaptation_amplitude(t, y, [8.0], [1], list(range(230)), perm_curves=perm)
    p = fit["p_perm"].to_numpy()
    assert np.all(p[:30] < 0.05)
    assert 0.02 < np.mean(p[30:-1] < 0.05) < 0.1
    assert np.isnan(fit["A"].iloc[-1]) and np.isnan(p[-1])


def test_amplitude_split_half_reliability_separates_signal_from_noise():
    """Real between-subject spread in A is reliable; equal A for everyone is not."""
    rng = np.random.default_rng(3)
    t, y_sig, _ = _amplitude_curves(rng, rng.normal(0, 2.0, 60), noise=0.5)
    t, y_null, _ = _amplitude_curves(rng, np.ones(60), noise=0.5)
    y = np.concatenate([y_sig, y_null], axis=2)
    rel = get_amplitude_split_half_reliability(t, y, [8.0, 8.0], [1, 2], n_splits=50, rng=np.random.default_rng(0))
    assert rel.loc[1, "reliability"] > 0.8
    assert abs(rel.loc[2, "r_half"]) < 0.2
    assert rel.loc[1, "n_subjects"] == 60
