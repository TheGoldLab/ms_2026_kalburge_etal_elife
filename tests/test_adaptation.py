"""
Tests for pigeon.adaptation: trial-to-trial structure of the bound and the adaptation curves.

Each test builds a small synthetic data table whose answer is known by construction (independent
vs. autocorrelated bounds, a planted post-error change, trials the quality filter should drop) and
checks that the statistic recovers it. All run in well under a second.
"""

import numpy as np
import pandas as pd

from pigeon.adaptation import (
    compute_per_subject_curves_with_nulls,
    fit_group_adaptation_tau,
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
    apply_quality_filter=False keeps wall hits and DT = 1 trials (as the PD analysis needs), so the curves change
    when only those trials carry a signal.
    """
    # One subject, two blocks; every other trial is a wall hit with DT = 1, and only those trials carry the
    # between-block shift. The standard filter drops them; apply_quality_filter=False keeps them.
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


def test_zscore_to_reference_block_keeps_between_block_shift():
    from pigeon.adaptation import zscore_to_reference_block

    rng = np.random.default_rng(0)
    n = 2000
    d = pd.DataFrame(
        {
            "subject_index": np.repeat([1, 2], 2 * n),
            "block_index": np.tile(np.repeat([1, 2], n), 2),
        }
    )
    # Subject 1: block 2 shifted up by 2 reference SDs; subject 2: different scale, no shift.
    sd = np.where(d["subject_index"] == 1, 0.5, 3.0)
    shift = np.where((d["subject_index"] == 1) & (d["block_index"] == 2), 1.0, 0.0)
    d["v"] = 10 + shift + sd * rng.standard_normal(len(d))
    z = zscore_to_reference_block(d, "v", ref_block=1)
    m = z.groupby([d["subject_index"], d["block_index"]]).mean()
    s = z.groupby([d["subject_index"], d["block_index"]]).std()
    assert abs(m[(1, 1)]) < 1e-12 and abs(s[(1, 1)] - 1) < 1e-12
    assert abs(m[(1, 2)] - 2.0) < 0.1
    assert abs(m[(2, 2)]) < 0.1


def test_zscore_to_reference_block_missing_reference():
    from pigeon.adaptation import zscore_to_reference_block

    d = pd.DataFrame({"subject_index": [1, 1, 1, 2, 2], "block_index": [1, 1, 2, 2, 2], "v": [0.0, 2.0, 3.0, 1.0, 2.0]})
    z = zscore_to_reference_block(d, "v", ref_block=1)
    assert np.isclose(z.iloc[2], (3.0 - 1.0) / np.std([0.0, 2.0], ddof=1))
    assert z.iloc[3:].isna().all()  # subject 2 has no block-1 trials
