"""
Tests for pigeon.stopping: the trial-level stopping model (likelihood, fitting, simulation, helpers).

Most tests simulate trials from known parameters with ``simulate_stopping_trials`` and check that
the likelihood prefers the truth and that ``fit_stopping_model`` recovers it within a tolerance
set by the simulated sample size. The fit tests run real optimizations and take from ~15 s to
~30 min each; they are marked ``slow`` and skipped by default:

    uv run pytest              # fast tests only (seconds)
    uv run pytest -m slow      # only the slow fit tests (about an hour)
    uv run pytest -m ""        # everything

Shared constants: ``TRUE`` (generating parameters), ``NDT_PROBS`` (P(NDT = 1, 2, 3), the default support) and
``COLLAPSE`` (log h at the knots for the 'knots' time-course form).
"""

import numpy as np
import pandas as pd
import pytest

from pigeon.stopping import (
    CV_LIK_FLOOR,
    KNEE_PARAMS,
    KNOTS,
    _knee_log_h,
    _Layout,
    _pre_cp_offsets,
    bound_time_course,
    cross_validate_stopping_models,
    fit_stopping_model,
    fit_stopping_models,
    get_choice_probabilities,
    get_commit_sources,
    get_commit_type_probabilities,
    get_cv_folds,
    get_cv_n_floored,
    get_cv_nll,
    get_guess_share,
    get_pivot_at_limit,
    get_pivot_edge_fit,
    simulate_stopping_data_table,
    simulate_stopping_trials,
    stopping_model_nll,
)

TRUE = {
    "bound_scale": 0.2,
    "bound_cv": 0.3,
    "guess_rate": 0.03,
    "lapse_rate": 0.04,
    "anticipation_rate": 0.03,
    "sensory_std": 0.02,
}
NDT_PROBS = (0.65, 0.3, 0.05)
NDT_PROBS_12 = (0.7, 0.3)  # for the NDT {1, 2} alternative
COLLAPSE = np.array([0.3, 0.0, -0.4])  # log h at KNOTS (1, 6, 16); 0 at the anchor (step 6)


def _sim(n, gm, seed, **kw):
    params = {**TRUE, **kw}
    return simulate_stopping_trials(n, gm, 0.05, ndt_probs=NDT_PROBS, rng=np.random.default_rng(seed), **params)


def test_simulated_trials_follow_rt_convention():
    """
    Simulated trials follow the RT convention: RT = commit step + NDT + 1, anticipations at RT = 1, positions
    start at 0.
    """
    d = _sim(2000, 0.02, 0)
    assert (d["steps"].apply(len) == d["RT"]).all()
    assert (d["steps"].apply(lambda s: s[0]) == 0).all()
    lc = d["commit_type"] != "anticipation"
    assert (d.loc[lc, "RT"] == d.loc[lc, "commit_step"] + d.loc[lc, "ndt"] + 1).all()
    assert (d.loc[~lc, "RT"] == 1).all()
    assert (d.loc[lc, "RT"] >= 2).all()


def test_nll_is_lower_at_truth_than_perturbed():
    """The negative log-likelihood is lowest at the generating parameters compared with each one perturbed."""
    d = _sim(3000, 0.02, 1, log_h=COLLAPSE)
    truth = {**TRUE, "ndt_probs": NDT_PROBS, "log_h": COLLAPSE}
    nll_true = stopping_model_nll(d, truth, group_col=None)
    for name, val in [
        ("bound_scale", 0.28),
        ("bound_cv", 0.1),
        ("guess_rate", 0.1),
        ("sensory_std", 0.08),
        ("log_h", np.zeros(3)),
    ]:
        assert stopping_model_nll(d, {**truth, name: val}, group_col=None) > nll_true


def test_zero_sensory_noise_is_exact_crossing():
    """With no sensory noise (exact crossings), the likelihood stays finite."""
    d = _sim(500, 0.02, 2, sensory_std=0.0)
    nll = stopping_model_nll(d, {**TRUE, "sensory_std": 0.0, "ndt_probs": NDT_PROBS}, group_col=None)
    assert np.isfinite(nll)


def test_ramp_offsets_cover_the_last_steps_before_the_change_point():
    """A ramp of L steps is 1..L over the L steps before the change point, 0 elsewhere, cut short by early ones."""
    off = _pre_cp_offsets(np.arange(10), [8, 2, 0], anchor=3)
    assert np.array_equal(off[0], [0, 0, 0, 0, 0, 1, 2, 3, 0, 0])
    assert np.array_equal(off[1], [2, 3, 0, 0, 0, 0, 0, 0, 0, 0])  # change point 2: only the ramp's end fits
    assert not off[2].any()  # no change point
    with pytest.raises(ValueError):
        _pre_cp_offsets(np.arange(10), [8], anchor=0)


def test_post_parameters_only_for_groups_with_change_points():
    """Groups without change-point trials get no free post parameters and keep their pre values."""
    lay = _Layout(
        3,
        ("bound_scale", "pre_slope"),
        2,
        "shared",
        len(KNOTS),
        None,
        time_course_form="knee",
        post_groups=[False, True, False],
    )
    sizes = {n: k for n, k, _ in lay.spec}
    assert sizes["bound_scale_post"] == 1 and sizes["slope_pre"] == 1
    names = [n for n, k, _ in lay.spec for _ in range(k)]
    assert lay.owners(False)[names.index("bound_scale_post")] == 1
    theta = np.zeros(len(names))
    theta[names.index("bound_scale_post")] = np.log(0.5)
    p = lay.unpack(theta)
    assert np.allclose(p["bound_scale_post"], [p["bound_scale"][0], 0.5, p["bound_scale"][2]])
    assert p["slope_pre"][0] == 0 and p["slope_pre"][2] == 0


def test_nll_prefers_the_generating_ramp_and_extra_late_slope():
    """Trials simulated with a pre-change ramp, or with an extra late slope, are fit best by the generating form."""
    knee = (0.3, 4.0, -0.01)
    cps = np.random.default_rng(40).integers(6, 16, 3000)
    common = {"change_point": cps, "generative_mean_post": 0.02, "bound_scale_post": 0.15, "knee_shape": knee}
    truth = {**TRUE, "ndt_probs": NDT_PROBS, "bound_scale_post": 0.15, **dict(zip(KNEE_PARAMS, knee))}
    ramp = _sim(3000, 0.02, 41, slope_pre=-0.15, pre_slope_anchor=5, **common).assign(block_index=3)
    nll = lambda d, extra, **kw: stopping_model_nll(d, {**truth, **extra}, group_col="block_index", **kw)
    assert nll(ramp, {"slope_pre": -0.15}, pre_slope_anchor=5) < nll(ramp, {"slope_pre": -0.15})
    assert nll(ramp, {"slope_pre": -0.15}, pre_slope_anchor=5) < nll(ramp, {"extra_late_slope": -0.03})
    late = _sim(3000, 0.02, 42, extra_late_slope=-0.03, **common).assign(block_index=3)
    assert nll(late, {"extra_late_slope": -0.03}) < nll(late, {})
    assert nll(late, {"extra_late_slope": -0.03}) < nll(late, {"slope_pre": -0.1}, pre_slope_anchor=5)


@pytest.mark.slow
def test_fit_recovers_parameters_and_time_course():
    """The fit recovers the bound, guess rate, sensory noise, NDT and the 'knots' time course from 4000 trials."""
    d = _sim(4000, 0.02, 3, log_h=COLLAPSE)
    r = fit_stopping_model(d, group_col=None, smooth_penalty=0.0, time_course_form="knots")
    p = r["params"].iloc[0]
    assert r["success"]
    assert abs(p["bound_scale"] - TRUE["bound_scale"]) < 0.02
    assert abs(p["guess_rate"] - TRUE["guess_rate"]) < 0.01
    assert abs(p["sensory_std"] - TRUE["sensory_std"]) < 0.01
    assert abs(p["ndt_p1"] - NDT_PROBS[0]) < 0.06
    fitted = bound_time_course(p, KNOTS)
    true = TRUE["bound_scale"] * np.exp(COLLAPSE)
    assert np.all(np.abs(fitted - true) < 0.03)


@pytest.mark.slow
def test_fit_recovers_change_point_shift():
    """The post-change-point bound is recovered in both directions (LowHigh and HighLow blocks)."""
    d = pd.concat(
        [
            _sim(2500, 0.01, 4, change_point=6, generative_mean_post=0.03, bound_scale_post=0.13).assign(block_index=3),
            _sim(2500, 0.03, 5, change_point=6, generative_mean_post=0.01, bound_scale_post=0.28).assign(block_index=4),
        ],
        ignore_index=True,
    )
    p = fit_stopping_model(d, post_params=("bound_scale",), time_course="flat")["params"].set_index("group")
    assert abs(p.loc[3, "bound_scale_post"] - 0.13) < 0.025
    assert abs(p.loc[4, "bound_scale_post"] - 0.28) < 0.04
    assert abs(p.loc[3, "bound_scale"] - 0.2) < 0.025


@pytest.mark.slow
def test_fit_recovers_post_change_point_slope():
    """An extra post-change-point slope of the bound is recovered, and the likelihood prefers it to no slope."""
    d = _sim(4000, 0.01, 10, change_point=4, generative_mean_post=0.01, bound_scale_post=0.25, slope_post=-0.06).assign(
        block_index=3
    )
    truth = {**TRUE, "ndt_probs": NDT_PROBS, "bound_scale_post": 0.25, "slope_post": -0.06}
    nll_true = stopping_model_nll(d, truth, group_col="block_index")
    assert stopping_model_nll(d, {**truth, "slope_post": 0.0}, group_col="block_index") > nll_true
    p = fit_stopping_model(d, post_params=("bound_scale", "slope"), time_course="flat", smooth_penalty=0.0)[
        "params"
    ].iloc[0]
    assert abs(p["slope_post"] + 0.06) < 0.02
    assert abs(p["bound_scale_post"] - 0.25) < 0.04


@pytest.mark.slow
def test_fit_recovers_pre_change_point_slope_and_step():
    """An anticipatory tilt before the change point and a step at it are recovered together."""
    # Anticipatory tilt anchored at the change point plus a step there: both recovered together.
    d = _sim(4000, 0.01, 11, change_point=10, generative_mean_post=0.03, bound_scale_post=0.14, slope_pre=0.05).assign(
        block_index=3
    )
    truth = {**TRUE, "ndt_probs": NDT_PROBS, "bound_scale_post": 0.14, "slope_pre": 0.05}
    nll_true = stopping_model_nll(d, truth, group_col="block_index")
    assert stopping_model_nll(d, {**truth, "slope_pre": 0.0}, group_col="block_index") > nll_true
    p = fit_stopping_model(d, post_params=("bound_scale", "pre_slope"), time_course="flat", smooth_penalty=0.0)[
        "params"
    ].iloc[0]
    assert abs(p["slope_pre"] - 0.05) < 0.02
    assert abs(p["bound_scale"] - 0.2) < 0.025
    assert abs(p["bound_scale_post"] - 0.14) < 0.025


@pytest.mark.slow
def test_fit_recovers_ramp_and_extra_late_slope_against_a_fixed_block():
    """
    With a fixed block sharing the shape, a change block's pre-change ramp (model d) and its own extra late
    slope (model e) are each recovered, and the fixed block gets no post parameters.
    """
    knee = (0.3, 4.0, -0.01)
    cps = np.random.default_rng(50).integers(6, 16, 3000)
    fixed_block = _sim(3000, 0.02, 51, knee_shape=knee).assign(condition="B1")
    kw = {"group_col": "condition", "smooth_penalty": 0.0}
    for seed, gen, post_param, fit_kw, col, true in [
        (52, {"slope_pre": -0.15, "pre_slope_anchor": 5}, "pre_slope", {"pre_slope_anchor": 5}, "slope_pre", -0.15),
        (53, {"extra_late_slope": -0.03}, "extra_late_slope", {}, "extra_late_slope", -0.03),
    ]:
        change = _sim(
            3000, 0.02, seed, change_point=cps, generative_mean_post=0.02, bound_scale_post=0.15, knee_shape=knee, **gen
        ).assign(condition="B3")
        r = fit_stopping_model(
            pd.concat([fixed_block, change], ignore_index=True),
            post_params=("bound_scale", post_param),
            **fit_kw,
            **kw,
        )
        t = r["params"].set_index("group")
        assert r["n_params"] == 2 * 5 + 3 + 1 + 1 + 2  # post level and slope for B3 only
        assert np.isnan(t.loc["B1", col]) and np.isnan(t.loc["B1", "bound_scale_post"])
        assert abs(t.loc["B3", col] - true) < abs(true) / 3
        assert abs(t.loc["B3", "bound_scale_post"] - 0.15) < 0.03


@pytest.mark.slow
def test_fit_recovers_start_anchored_pre_slope_with_varied_change_points():
    """A tilt in elapsed steps is recovered when change points vary, and the matching anchor fits better."""
    # A tilt in elapsed steps (anchored at step 1) with change points from 4 to 13: the anchor matters only
    # when change points vary, and the matching anchor must fit better than the change-point anchor.
    cps = np.random.default_rng(12).integers(4, 14, 4000)
    d = _sim(
        4000,
        0.01,
        12,
        change_point=cps,
        generative_mean_post=0.03,
        bound_scale_post=0.14,
        slope_pre=0.04,
        pre_slope_anchor="start",
    ).assign(block_index=3)
    truth = {**TRUE, "ndt_probs": NDT_PROBS, "bound_scale_post": 0.14, "slope_pre": 0.04}
    nll = {
        a: stopping_model_nll(d, truth, group_col="block_index", pre_slope_anchor=a) for a in ("start", "change_point")
    }
    assert nll["start"] < nll["change_point"]
    p = fit_stopping_model(
        d, post_params=("bound_scale", "pre_slope"), time_course="flat", smooth_penalty=0.0, pre_slope_anchor="start"
    )["params"].iloc[0]
    assert abs(p["slope_pre"] - 0.04) < 0.015
    assert abs(p["bound_scale"] - 0.2) < 0.025


@pytest.mark.slow
def test_wall_hit_trials_are_censored_not_misfit():
    """Trials that reach the screen edge are censored, so the bound is recovered even when many trials hit the wall."""
    # Large steps: many trials reach the wall; the fit should still recover the bound.
    d = simulate_stopping_trials(
        3000, 0.15, 0.3, 0.4, 0.35, guess_rate=0.02, ndt_probs=NDT_PROBS, rng=np.random.default_rng(6)
    )
    assert d["wall_hit"].mean() > 0.2
    r = fit_stopping_model(d, group_col=None, time_course="flat", fixed={"sensory_std": 0.0})
    assert abs(r["params"]["bound_scale"].iloc[0] - 0.4) < 0.04


@pytest.mark.slow
def test_groups_without_post_data_report_nan_post():
    """Blocks with no change point report NaN post-change parameters instead of an arbitrary value."""
    d = pd.concat(
        [
            _sim(300, 0.01, 7).assign(block_index=1),
            _sim(300, 0.01, 8, change_point=6, generative_mean_post=0.03).assign(block_index=3),
        ],
        ignore_index=True,
    )
    p = fit_stopping_model(d, post_params=("bound_scale",), time_course="flat")["params"].set_index("group")
    assert np.isnan(p.loc[1, "bound_scale_post"]) and np.isfinite(p.loc[3, "bound_scale_post"])


def test_fit_rejects_missing_choices():
    """Trials without a recorded choice raise: trial selection is the caller's job."""
    d = _sim(50, 0.02, 9)
    d.loc[0, "choice"] = np.nan
    with pytest.raises(ValueError, match="missing choice"):
        fit_stopping_model(d, group_col=None)


@pytest.mark.slow
def test_shared_and_per_block_parameters():
    """Per-block and shared parameters give the expected number of free parameters and of distinct fitted values."""
    d = pd.concat(
        [
            _sim(400, 0.01, 10, bound_scale=0.25).assign(block_index=1),
            _sim(400, 0.03, 11, bound_scale=0.15).assign(block_index=2),
        ],
        ignore_index=True,
    )
    # Default: all five group parameters per block; knee time course (3), noise, NDT shared.
    r = fit_stopping_model(d)
    assert r["params"]["guess_rate"].nunique() == 2
    assert r["n_params"] == 2 * 5 + 3 + 1 + 1  # 5 per block; start, knee, late slope; noise; NDT
    # Sharing the three rates.
    r = fit_stopping_model(d, time_course="flat", shared_params=("guess_rate", "lapse_rate", "anticipation_rate"))
    p = r["params"]
    assert p["guess_rate"].nunique() == 1 and p["lapse_rate"].nunique() == 1
    assert p["bound_scale"].nunique() == 2
    assert r["n_params"] == 2 * 2 + 3 + 1 + 1  # scale, cv per block; 3 rates; noise; NDT


@pytest.mark.slow
def test_fit_recovers_guess_time_course_with_flat_bound():
    """
    A guess rate that falls over the trial is recovered with a flat bound, and the likelihood prefers it to a
    constant guess rate.
    """
    early = np.array([1.5, 0.0, -0.5])  # logit-scale guess shift at KNOTS: more guessing early
    d = _sim(4000, 0.02, 12, log_g=early, guess_rate=0.04)
    truth = {**TRUE, "guess_rate": 0.04, "ndt_probs": NDT_PROBS, "log_g": early}
    nll_true = stopping_model_nll(d, truth, group_col=None)
    assert stopping_model_nll(d, {**truth, "log_g": np.zeros(3)}, group_col=None) > nll_true
    r = fit_stopping_model(d, group_col=None, time_course="flat", guess_time_course="shared", smooth_penalty=0.0)
    p = r["params"].iloc[0]
    assert r["success"]
    assert abs(p["bound_scale"] - TRUE["bound_scale"]) < 0.02
    assert abs(p["log_g_k1"] - early[0]) < 0.4
    assert abs(p["log_g_k16"] - early[2]) < 0.5


@pytest.mark.slow
def test_fit_recovers_knee_time_course():
    """
    The knee time course (start height, knee step, late slope) is recovered, and the likelihood prefers the true
    knee.
    """
    knee = (0.8, 3.5, -0.01)  # bound 2.2x higher at step 1, knee at step 3.5, slight late decline
    d = _sim(4000, 0.02, 13, knee_shape=knee)
    truth = {**TRUE, "ndt_probs": NDT_PROBS, **dict(zip(("log_h_start", "knee", "late_slope"), knee))}
    nll_true = stopping_model_nll(d, truth, group_col=None)
    assert stopping_model_nll(d, {**truth, "knee": 7.0}, group_col=None) > nll_true
    r = fit_stopping_model(d, group_col=None, time_course_form="knee", smooth_penalty=0.0)
    p = r["params"].iloc[0]
    assert r["success"]
    assert abs(p["knee"] - knee[1]) < 1.0
    assert abs(p["log_h_start"] - knee[0]) < 0.3
    assert abs(p["bound_scale"] - TRUE["bound_scale"]) < 0.02
    steps = np.arange(1, 20)
    assert np.allclose(
        bound_time_course(p, steps),
        TRUE["bound_scale"]
        * np.exp(np.where(steps < knee[1], knee[0] * (knee[1] - steps) / (knee[1] - 1), knee[2] * (steps - knee[1]))),
        atol=0.04,
    )


@pytest.mark.slow
def test_knee_multi_start_keeps_the_best_start():
    """With a late knee, the multi-start fit is at least as good as every single start and finds the knee."""
    # A late knee (7): the fit from several starting knees must do at least as well as every single start.
    d = _sim(1500, 0.02, 17, knee_shape=(0.8, 7.0, -0.01))
    kw = {"group_col": None, "time_course_form": "knee", "smooth_penalty": 0.0}
    multi = fit_stopping_model(d, knee_starts=(2.0, 4.0, 7.0), **kw)
    singles = [fit_stopping_model(d, knee_starts=(k,), **kw)["nll"] for k in (2.0, 4.0, 7.0)]
    assert multi["nll"] <= min(singles) + 1e-6
    assert abs(multi["params"].iloc[0]["knee"] - 7.0) < 1.5


@pytest.mark.slow
def test_fit_recovers_time_course_per_column_within_a_mixed_group():
    """
    Separate time-course shapes per SNR within one block are recovered from step 3 on, with one set of block
    parameters; trial-level helpers reject such fits.
    """
    # One block (one set of scale/CV/rates) with trials from two SNRs that differ only in time-course shape.
    lo = _sim(3000, 0.02, 15, knee_shape=(0.9, 4.0, -0.01)).assign(snr_level="lo")
    hi = _sim(3000, 0.04, 16, knee_shape=(0.2, 2.5, -0.03)).assign(snr_level="hi")
    d = pd.concat([lo, hi], ignore_index=True).assign(condition="B1")
    r = fit_stopping_model(d, group_col="condition", time_course_col="snr_level", smooth_penalty=0.0)
    t = r["params"].set_index("time_course_group")
    assert r["success"] and list(t.index) == ["hi", "lo"]
    assert (t["n_trials"] == 3000).all() and t["bound_scale"].nunique() == 1
    assert r["n_params"] == 5 + 1 + 1 + 2 * 3
    # Few commits happen at step 1, so log_h_start trades off against the knee (the best of the multi-start
    # fits here has lo start 1.28, knee 3.6, at lower NLL than the truth's basin); check the shape from step 3.
    steps = np.arange(3, 11)
    for tc, (a, k, sl) in {"lo": (0.9, 4.0, -0.01), "hi": (0.2, 2.5, -0.03)}.items():
        fit = _knee_log_h(*(t.loc[tc, c] for c in KNEE_PARAMS), steps)[0]
        assert np.allclose(fit, _knee_log_h(a, k, sl, steps)[0], atol=0.1)
    assert t.loc["lo", "log_h_start"] > t.loc["hi", "log_h_start"] + 0.4
    assert abs(t.loc["lo", "knee"] - 4.0) < 1.2
    with pytest.raises(ValueError):
        get_commit_type_probabilities(
            d.assign(subject_index=1), r["params"].assign(subject_index=1), group_col="condition"
        )


def test_commit_type_probabilities_are_calibrated():
    """
    The posterior probability that a commit was a guess averages to the true guess fraction and separates guesses
    from bound crossings.
    """
    d = _sim(6000, 0.02, 14, guess_rate=0.06, log_h=COLLAPSE).assign(subject_index=1, condition="B1")
    fit = pd.DataFrame(
        [
            {
                "subject_index": 1,
                "group": "B1",
                **TRUE,
                "guess_rate": 0.06,
                "ndt_p1": NDT_PROBS[0],
                "ndt_p2": NDT_PROBS[1],
                "ndt_p3": NDT_PROBS[2],
                **{f"log_h_k{k}": v for k, v in zip(KNOTS, COLLAPSE)},
            }
        ]
    )
    pg = get_commit_type_probabilities(d, fit)
    ok = pg.notna()
    is_guess = d.commit_type.isin(["guess", "anticipation"])
    # Posterior probabilities average to the true fraction, overall and within true types' ordering.
    assert abs(pg[ok].mean() - is_guess[ok].mean()) < 0.015
    assert pg[ok & is_guess].mean() > pg[ok & ~is_guess].mean() + 0.3


def test_pivot_at_limit_flags_both_limits():
    """Pivot bounds at or within 2% of either fit limit are flagged; NaN is not."""
    f = pd.DataFrame({"bound_scale": [0.002, 0.00203, 0.05, 1.5, 1.97, 2.0, np.nan]})
    assert get_pivot_at_limit(f).tolist() == [True, True, False, False, True, True, False]


def test_pivot_edge_fit():
    """
    Edge fits are pivot bounds at a fit limit, or above the screen edge (0.75) with mostly guessed commits; a pivot bound
    above the edge with mostly bound commits is kept; NaN is not an edge fit. Without guess shares, a pivot bound above
    the edge raises.
    """
    f = pd.DataFrame(
        {
            "bound_scale": [0.002, 0.05, 0.75, 0.76, 1.5, 2.0, np.nan],
            "guess_share": [0.9, 0.9, 0.9, 0.9, 0.1, 0.1, np.nan],
        }
    )
    assert get_pivot_edge_fit(f).tolist() == [True, False, False, True, False, True, False]
    assert get_pivot_edge_fit(f, edge_max=0.8).tolist() == [True, False, False, False, False, True, False]
    with pytest.raises(ValueError, match="guess_share"):
        get_pivot_edge_fit(f.drop(columns="guess_share"))
    assert not get_pivot_edge_fit(f.drop(columns="guess_share").iloc[[1, 2]]).any()  # nothing above the edge


def test_guess_share_separates_guessers_from_bound_crossers():
    """
    Under the true model, the guess share matches the simulated fraction of guessed commits: low for a block of
    bound crossings, near 1 for a bound far above the screen edge; grouped by subject and condition.
    """
    rows, parts = [], []
    for si, (scale, guess) in enumerate([(0.2, 0.01), (5.0, 0.3)], start=1):
        parts.append(
            _sim(1500, 0.02, 20 + si, bound_scale=scale, guess_rate=guess).assign(subject_index=si, condition="B1")
        )
        rows.append(
            {
                "subject_index": si,
                "group": "B1",
                **TRUE,
                "bound_scale": scale,
                "guess_rate": guess,
                "ndt_p1": NDT_PROBS[0],
                "ndt_p2": NDT_PROBS[1],
                "ndt_p3": NDT_PROBS[2],
                **{f"log_h_k{k}": 0.0 for k in KNOTS},
            }
        )
    d = pd.concat(parts, ignore_index=True)
    share = get_guess_share(d, pd.DataFrame(rows))
    true_share = d.commit_type.isin(["guess", "anticipation"]).groupby([d.subject_index, d.condition]).mean()
    np.testing.assert_allclose(share.to_numpy(), true_share.to_numpy(), atol=0.03)
    assert share.loc[(1, "B1")] < 0.2 and share.loc[(2, "B1")] > 0.9


def test_choice_probabilities_are_calibrated():
    """Predicted P(right) is calibrated: within bins of the prediction, the fraction of right choices matches."""
    d = _sim(20000, 0.03, 18, log_h=COLLAPSE).assign(subject_index=1, condition="B1")  # bins need n >= ~150
    fit = pd.DataFrame(
        [
            {
                "subject_index": 1,
                "group": "B1",
                **TRUE,
                "ndt_p1": NDT_PROBS[0],
                "ndt_p2": NDT_PROBS[1],
                "ndt_p3": NDT_PROBS[2],
                **{f"log_h_k{k}": v for k, v in zip(KNOTS, COLLAPSE)},
            }
        ]
    )
    pr = get_choice_probabilities(d, fit)
    assert pr.between(0, 1).all()
    # Calibrated: within bins of predicted P(right), the observed fraction of right choices matches.
    b = pd.cut(pr, [0, 0.1, 0.3, 0.7, 0.9, 1.0], include_lowest=True)
    obs = d.choice.groupby(b, observed=True).mean()
    pred = pr.groupby(b, observed=True).mean()
    assert np.allclose(obs, pred, atol=0.05)
    assert np.corrcoef(pr, d.choice)[0, 1] > 0.6


def test_true_crossed_flags_noise_triggered_commits():
    """Without sensory noise every bound commit is a true crossing; with noise some are triggered early."""
    exact = _sim(3000, 0.02, 19, sensory_std=0.0, guess_rate=0.0)
    lb = exact.commit_type == "bound"
    assert exact.loc[lb, "true_crossed"].all()  # no noise: every bound commit is a true crossing
    noisy = _sim(3000, 0.02, 19, sensory_std=0.1, guess_rate=0.0)
    lb = noisy.commit_type == "bound"
    assert 0.05 < 1 - noisy.loc[lb, "true_crossed"].mean() < 0.95  # noise triggers some commits early
    assert not noisy.loc[noisy.commit_type == "anticipation", "true_crossed"].any()


def test_commit_sources_priority():
    """
    Each commit gets one source, in priority order: guess, lapse, timing, sensory noise, measurement, collapsing
    bound.
    """
    up = [0, 0.1, 0.2, 0.3, 0.4, 0.5]
    t = pd.DataFrame(
        {
            "commit_type": ["guess", "bound", "bound", "bound", "bound", "bound", "anticipation"],
            "lapse": [True, True, False, False, False, False, False],
            "DT": [3, 3, 4, 3, 3, 3, 0],
            "commit_step": [3, 3, 3, 3, 3, 3, 0],
            "true_crossed": [False, True, True, False, True, True, False],
            "steps": [up, up, up, up, [0, 0.1, 0.2, -0.1, -0.2, -0.3], up, [0]],
        }
    )
    assert get_commit_sources(t).tolist() == [
        "guess",
        "lapse",
        "timing",
        "sensory noise",
        "measurement",
        "collapsing bound",
        "guess",
    ]


@pytest.mark.slow
def test_fit_with_fixed_shape_noise_and_ndt():
    """
    Fixed parameters stay fixed and are not counted as free; the late slope is recovered, and a flat late segment
    fits worse.
    """
    knee = (0.8, 3.5, -0.03)
    d = _sim(3000, 0.02, 21, knee_shape=knee)
    fixed = {"log_h_start": knee[0], "knee": knee[1], "sensory_std": TRUE["sensory_std"], "ndt_probs": NDT_PROBS}
    r = fit_stopping_model(d, group_col=None, fixed=fixed)
    p = r["params"].iloc[0]
    assert r["success"] and r["n_params"] == 5 + 1  # five group parameters + the late slope
    assert np.isclose(p["ndt_p1"], NDT_PROBS[0]) and np.isclose(p["knee"], knee[1])
    assert abs(p["late_slope"] - knee[2]) < 0.02
    r0 = fit_stopping_model(d, group_col=None, fixed={**fixed, "late_slope": 0.0})
    assert r0["nll"] > r["nll"] + 2  # a flat late segment fits worse


@pytest.mark.slow
def test_warm_start_from_an_earlier_fit():
    """
    A warm start from a fit's own rows begins at that fit and keeps it; one from a nested fit (no post-change
    pivot bound, shapes per pair) reaches the multi-start fit of the larger model.
    """
    d = pd.concat(
        [
            _sim(800, 0.02, 31, knee_shape=(0.5, 4.0, -0.02)).assign(condition="B1", pair="lo"),
            _sim(800, 0.02, 32, change_point=6, bound_scale_post=0.13, knee_shape=(0.5, 4.0, -0.02)).assign(
                condition="B3", pair="lo"
            ),
        ],
        ignore_index=True,
    )
    kw = {"group_col": "condition", "time_course_col": "pair"}
    full = fit_stopping_model(d, post_params=("bound_scale",), **kw)
    at_start = fit_stopping_model(d, post_params=("bound_scale",), start_fit=full["params"], max_evals=1, **kw)
    assert abs(at_start["nll"] - full["nll"]) < 0.01  # max_evals=1 still allows one line search
    nested = fit_stopping_model(d, **kw)
    warm = fit_stopping_model(d, post_params=("bound_scale",), start_fit=nested["params"], **kw)
    assert warm["n_params"] == full["n_params"]
    assert warm["nll"] < full["nll"] + 0.05


def test_simulated_data_table_keeps_trial_order():
    """Simulating from fits keeps each subject's real trial numbers and order, once per repetition."""
    d = pd.DataFrame(
        {
            "subject_index": 1,
            "condition": "B1",
            "block_index": 1,
            "snr": 0.2,
            "step_std": 0.1,
            "trial_number": [12, 10, 11, 15],
        }
    )
    fit = pd.DataFrame(
        [
            {
                "subject_index": 1,
                "group": "B1",
                **TRUE,
                "ndt_p1": NDT_PROBS[0],
                "ndt_p2": NDT_PROBS[1],
                "ndt_p3": NDT_PROBS[2],
            }
        ]
    )
    s = simulate_stopping_data_table(d, fit, group_col="condition", num_reps=2, rng=np.random.default_rng(0))
    assert s.trial_number.tolist() == [12, 10, 11, 15] * 2 and s.rep.tolist() == [0] * 4 + [1] * 4


def test_bound_change_point_moves_only_the_bound():
    """
    bound_change_point = change_point reproduces the default; a separate bound change point moves the bound step
    (with an unreachable pre bound and a zero post bound, every commit lands on it) but not the step-mean change.
    """
    common = {"change_point": 8, "generative_mean_post": 0.03, "bound_scale_post": 0.12}
    a = _sim(500, 0.01, 3, **common)
    b = _sim(500, 0.01, 3, **common, bound_change_point=8)
    pd.testing.assert_frame_equal(a, b)
    rates = {"guess_rate": 0.0, "lapse_rate": 0.0, "anticipation_rate": 0.0, "sensory_std": 0.0, "bound_cv": 0.03}
    for bcp in (6, 8, 10):
        d = _sim(
            300, 0.01, 4, **{**common, **rates, "bound_scale": 1e3, "bound_scale_post": 1e-9}, bound_change_point=bcp
        )
        assert (d["commit_step"] == bcp).all()
    # The walk is the same whatever the bound does (first 12 positions of trials that never commit early).
    slow = {**rates, "bound_scale": 1e3, "bound_scale_post": 1e3, "max_steps": 30}
    x = [
        np.stack(
            [
                s[:12]
                for s in _sim(200, 0.01, 5, change_point=8, generative_mean_post=0.03, bound_change_point=bcp, **slow)[
                    "steps"
                ]
            ]
        )
        for bcp in (6, 10)
    ]
    np.testing.assert_array_equal(x[0], x[1])
    with pytest.raises(ValueError):
        _sim(10, 0.01, 0, change_point=3, bound_change_point=0)


def test_layout_index_of_post_parameters():
    """index_of finds per-group and post-only parameters (post ones only for groups with change points)."""
    lay = _Layout(3, ("bound_scale",), 2, "shared", 3, None, post_groups=np.array([False, True, True]))
    assert lay.index_of("bound_scale", 2) == 2
    assert lay.index_of("bound_scale_post", 1) == 15  # after 5 per-group params x 3 groups
    assert lay.index_of("bound_scale_post", 2) == 16
    with pytest.raises(ValueError):
        lay.index_of("bound_scale_post", 0)


@pytest.mark.slow
def test_profile_holds_a_log_ratio_and_costs_likelihood_away_from_the_fit():
    """
    A profile constraint holds the B3 / B1 level ratio exactly; at the fitted ratio it reproduces the free fit's
    objective, and away from it the objective rises.
    """
    d = pd.concat(
        [
            _sim(800, 0.02, 61).assign(condition="B1"),
            _sim(800, 0.02, 62, bound_scale=0.3).assign(condition="B3"),
        ],
        ignore_index=True,
    )
    kw = {"group_col": "condition", "time_course": "flat"}
    free = fit_stopping_model(d, **kw)
    bs = free["params"].set_index("group")["bound_scale"]
    prof = {"name": "bound_scale", "group": "B3", "ref_name": "bound_scale", "ref_group": "B1"}
    at_fit = fit_stopping_model(d, start_fit=free["params"], profile={**prof, "value": np.log(bs.B3 / bs.B1)}, **kw)
    away = fit_stopping_model(d, start_fit=free["params"], profile={**prof, "value": np.log(1.0)}, **kw)
    assert abs(at_fit["objective"] - free["objective"]) < 0.05
    assert at_fit["n_params"] == free["n_params"] - 1
    q = away["params"].set_index("group")["bound_scale"]
    assert abs(q.B3 / q.B1 - 1.0) < 1e-9
    assert away["objective"] > free["objective"] + 2


# ── Likelihood normalization and agreement with the simulator ────────────────────────────────────

_KNEE_TRUE = {**TRUE, "sensory_std": 0.05, "log_h_start": 0.4, "knee": 4.0, "late_slope": -0.04}


def _path_outcome_liks(path, params, rts, change_point=0, **kw):
    """Likelihood of every (RT, choice) in ``rts`` x {0, 1} for one fixed on-screen path."""
    rows = [
        {"steps": path[:rt], "choice": c, "block_index": 1, "change_point": float(change_point)}
        for rt in rts
        for c in (0.0, 1.0)
    ]
    d = pd.DataFrame(rows)
    return np.array([np.exp(-stopping_model_nll(d.iloc[[i]], params, **kw)) for i in range(len(d))])


def test_likelihood_sums_to_one_over_outcomes():
    """
    For a fixed path that never reaches the wall, the likelihoods of all (RT, choice) outcomes sum to 1
    (to the quadrature error), with and without sensory noise.
    """
    walk = np.concatenate([[0.0], np.cumsum(np.random.default_rng(0).normal(0.02, 0.1, 60))]).clip(-0.7, 0.7)
    for sig in (0.0, 0.05):
        params = {**_KNEE_TRUE, "sensory_std": sig, "ndt_probs": NDT_PROBS}
        total = _path_outcome_liks(walk, params, range(1, len(walk) + 1)).sum()
        assert total == pytest.approx(1.0, abs=2e-4)


@pytest.mark.parametrize(
    "case",
    [
        {},
        {"change_point": 8, "bound_scale_post": 0.12, "guess_rate_post": 0.1},
        {"change_point": 8, "bound_scale_post": 0.14, "slope_pre": 0.1, "pre_slope_anchor": 3},
        {"change_point": 8, "bound_scale_post": 0.14, "extra_late_slope": -0.08},
        {"change_point": 8, "bound_scale_post": 0.16, "slope_post": -0.06},
    ],
    ids=["plain", "step_post_guess", "ramp", "collapse", "slope_post"],
)
def test_likelihood_matches_simulated_outcome_frequencies(case):
    """
    On a deterministic path (step SD 0, rightward walks), the frequencies of (RT, choice) among trials from
    simulate_stopping_trials match the likelihood of each outcome (chi-square over the common cells).
    """
    case = dict(case)
    anchor = case.pop("pre_slope_anchor", "change_point")
    n, mu = 200_000, 0.025
    sim_params = {k: v for k, v in _KNEE_TRUE.items() if k not in KNEE_PARAMS}
    knee_shape = tuple(_KNEE_TRUE[k] for k in KNEE_PARAMS)
    sim = simulate_stopping_trials(
        n,
        mu,
        0.0,
        **sim_params,
        knee_shape=knee_shape,
        ndt_probs=NDT_PROBS,
        max_steps=60,
        pre_slope_anchor=anchor,
        rng=np.random.default_rng(3),
        **case,
    )
    first = np.array([s[1] if len(s) > 1 else 0.0 for s in sim["steps"]])
    # Anticipations (RT 1) have no step to show the walk's sign; half of them belong to rightward walks.
    denom = (first > 0).sum() + (first == 0).sum() / 2
    counts = sim[first > 0].groupby(["RT", "choice"]).size()
    counts = counts[counts.index.get_level_values("RT") <= 30]
    path = np.concatenate([[0.0], np.cumsum(np.full(60, mu))])
    params = {**_KNEE_TRUE, "ndt_probs": NDT_PROBS, **{k: v for k, v in case.items() if k != "change_point"}}
    rts = sorted(set(counts.index.get_level_values("RT")))
    liks = _path_outcome_liks(path, params, rts, case.get("change_point", 0), pre_slope_anchor=anchor)
    expected = pd.Series(liks * denom, index=pd.MultiIndex.from_product([rts, [0.0, 1.0]], names=["RT", "choice"]))
    observed = counts.reindex(expected.index, fill_value=0)
    keep = expected > 20
    chi2 = (((observed - expected) ** 2 / expected)[keep]).sum()
    # About 1 per cell under the null; 2 per cell allows for the tail approximation of the integration window.
    assert chi2 < 2.0 * keep.sum() + 10
    assert observed[keep].sum() / denom == pytest.approx(expected[keep].sum() / denom, abs=0.005)


def test_trial_helpers_keep_ramp_and_extra_late_slope():
    """
    get_choice_probabilities and get_commit_type_probabilities evaluate the same model as stopping_model_nll for
    fits with a ramp (integer pre_slope_anchor) and an extra late slope (fit-table round trip).
    """
    trials = _sim(400, 0.02, 11, change_point=8, bound_scale_post=0.14, knee_shape=(0.3, 4.0, -0.03))
    trials = trials.assign(subject_index=1, condition="B3")
    params = {
        **TRUE,
        "ndt_probs": NDT_PROBS,
        "log_h_start": 0.3,
        "knee": 4.0,
        "late_slope": -0.03,
        "bound_scale_post": 0.14,
        "slope_pre": 0.08,
        "extra_late_slope": -0.06,
    }
    fit_row = {k: v for k, v in params.items() if k != "ndt_probs"}
    fits = pd.DataFrame(
        [
            {
                "subject_index": 1,
                "group": "B3",
                **fit_row,
                "guess_rate_post": TRUE["guess_rate"],
                "ndt_p1": NDT_PROBS[0],
                "ndt_p2": NDT_PROBS[1],
                "ndt_p3": NDT_PROBS[2],
            }
        ]
    )
    kw = {"group_col": "condition", "pre_slope_anchor": 5}
    p_right = get_choice_probabilities(trials, fits, **kw)
    right, left = trials.assign(choice=1.0), trials.assign(choice=0.0)
    lik = lambda d: np.exp(
        [-stopping_model_nll(d.iloc[[i]], params, group_col="condition", pre_slope_anchor=5) for i in range(len(d))]
    )
    np.testing.assert_allclose(
        p_right.to_numpy()[:40], (lik(right[:40]) / (lik(right[:40]) + lik(left[:40]))), rtol=1e-9
    )
    p_guess = get_commit_type_probabilities(trials, fits, **kw)
    assert p_guess.notna().all() and p_guess.between(0, 1).all()


def test_warm_start_into_a_wider_ndt_support_or_more_shapes():
    """
    A warm start from a narrower fit (NDT {1, 2}, one shared shape) begins a fit with NDT {1, 2, 3}, or with one
    shape per value of another column, at that fit's likelihood, so a model that contains it cannot end worse.
    """
    d = pd.concat(
        [
            _sim(300, 0.02, 41).assign(condition="B1", snr_level="lo"),
            _sim(300, 0.04, 42).assign(condition="B2", snr_level="hi"),
        ],
        ignore_index=True,
    )
    knee = {"log_h_start": 0.3, "knee": 4.0, "late_slope": -0.02}
    rows = pd.DataFrame(
        [{"group": g, **TRUE, **knee, "ndt_p1": NDT_PROBS_12[0], "ndt_p2": NDT_PROBS_12[1]} for g in ("B1", "B2")]
    )
    ref = stopping_model_nll(d, {**TRUE, **knee, "ndt_probs": NDT_PROBS_12}, group_col="condition", ndt_values=(1, 2))
    for kw in ({"ndt_values": (1, 2, 3)}, {"time_course_col": "snr_level"}):
        warm = fit_stopping_model(d, group_col="condition", start_fit=rows, knee_starts=(), max_evals=1, **kw)
        assert warm["nll"] < ref + 0.01


def test_narrower_ndt_support_scores_wall_trials_like_the_main_model():
    """
    The wall-censoring window does not follow ndt_values, so the main model (NDT {1, 2, 3}) with no weight on 3 gives
    the NDT {1, 2} alternative's likelihood, including for wall trials answered late after the wall.
    """
    d = simulate_stopping_trials(
        400, 0.15, 0.3, 0.4, 0.35, guess_rate=0.02, ndt_probs=NDT_PROBS, rng=np.random.default_rng(43)
    )
    lw = d["wall_hit"].to_numpy()
    assert lw.sum() > 40
    # Late responses at the wall: hold the last position for 1 or 2 extra frames.
    steps = d["steps"].tolist()
    for i in np.flatnonzero(lw):
        steps[i] = np.append(steps[i], np.repeat(steps[i][-1], 1 + i % 2))
    d["steps"] = pd.Series(steps, index=d.index, dtype=object)
    params = {**TRUE, "bound_scale": 0.4, "bound_cv": 0.35}
    narrow = stopping_model_nll(d, {**params, "ndt_probs": NDT_PROBS_12}, group_col=None, ndt_values=(1, 2))
    main = stopping_model_nll(d, {**params, "ndt_probs": (*NDT_PROBS_12, 0.0)}, group_col=None)
    assert main == pytest.approx(narrow, abs=1e-9)


def test_cv_folds_deal_each_group_in_trial_order():
    """Folds cycle 0..K-1 through each subject x group in trial order, so every group is in every fold."""
    d = pd.DataFrame(
        {
            "subject_index": np.repeat([1, 2], 12),
            "condition": np.tile(np.repeat(["B1", "B2"], 6), 2),
            "trial_number": np.tile(np.r_[6:0:-1, 1:7], 2),  # B1 rows in reverse trial order
        }
    )
    folds = get_cv_folds(d, n_folds=3)
    b1 = d[(d.subject_index == 1) & (d.condition == "B1")].assign(fold=folds).sort_values("trial_number")
    assert b1["fold"].tolist() == [0, 1, 2, 0, 1, 2]
    assert (d.assign(fold=folds).groupby(["subject_index", "condition"])["fold"].nunique() == 3).all()


def test_holdout_fits_training_rows_and_scores_the_rest():
    """With holdout, the fit uses only the training rows, and heldout_nll is the held-out rows' NLL at the fit."""
    d = _sim(600, 0.02, 51, knee_shape=(0.5, 4.0, -0.02))
    fixed = {"log_h_start": 0.5, "knee": 4.0, "late_slope": -0.02, "sensory_std": TRUE["sensory_std"]}
    holdout = np.arange(len(d)) % 5 == 0
    r = fit_stopping_model(d, group_col=None, fixed={**fixed, "ndt_probs": NDT_PROBS}, holdout=holdout)
    assert r["n_trials"] == (~holdout).sum() and r["n_heldout"] == holdout.sum()
    p = r["params"].iloc[0]
    params = {**{k: p[k] for k in TRUE}, **fixed, "ndt_probs": NDT_PROBS}
    assert r["heldout_nll"] == pytest.approx(stopping_model_nll(d[holdout], params, group_col=None), rel=1e-9)
    assert r["nll"] == pytest.approx(stopping_model_nll(d[~holdout], params, group_col=None), rel=1e-9)
    assert r["heldout_lik"].shape == (holdout.sum(),)
    assert r["heldout_nll"] == pytest.approx(-np.log(np.maximum(r["heldout_lik"], CV_LIK_FLOOR)).sum(), rel=1e-12)


def test_cv_nll_floors_each_held_out_trial_and_rescores():
    """get_cv_nll floors each held-out trial's likelihood (a zero costs -log(floor), not 691) and rescores at other floors."""
    lik = [np.array([0.5, 0.0]), np.array([0.25, 1e-5])]
    cv = pd.DataFrame({"subject_index": [1, 1], "fold": [0, 1], "heldout_lik": lik, "heldout_nll": [0.0, 0.0]})
    expected = -np.log(0.5) - 2 * np.log(CV_LIK_FLOOR) - np.log(0.25)
    assert get_cv_nll(cv).loc[1] == pytest.approx(expected)
    assert get_cv_nll(cv, lik_floor=1e-6).loc[1] == pytest.approx(
        -np.log(0.5) - np.log(1e-6) - np.log(0.25) - np.log(1e-5)
    )
    assert get_cv_n_floored(cv).loc[1] == 2 and get_cv_n_floored(cv, 1e-6).loc[1] == 1
    with pytest.raises(ValueError):
        get_cv_nll(cv.drop(columns="heldout_lik"), lik_floor=1e-6)


@pytest.mark.slow
def test_cross_validation_prefers_the_generating_bound_time_course():
    """
    Held-out likelihood favors the generating collapsing bound over a flat one, and get_cv_nll sums the folds.
    """
    d = pd.concat(
        [_sim(500, 0.02, 60 + s, knee_shape=(0.8, 3.0, -0.04)).assign(subject_index=s, condition="B1") for s in (1, 2)],
        ignore_index=True,
    )
    d["trial_number"] = d.groupby("subject_index").cumcount() + 1
    kw = {"group_col": "condition"}
    cvs = {}
    for name, extra in {"knee": {}, "flat": {"time_course": "flat"}}.items():
        fits = fit_stopping_models(d, max_workers=1, **kw, **extra)
        cvs[name] = cross_validate_stopping_models(d, fits, n_folds=3, max_workers=1, **kw, **extra)
        assert len(cvs[name]) == 6 and cvs[name]["heldout_nll"].notna().all()
    nll = {name: get_cv_nll(cv) for name, cv in cvs.items()}
    assert (nll["flat"] > nll["knee"]).all()
    assert nll["knee"].loc[1] == pytest.approx(cvs["knee"].query("subject_index == 1")["heldout_nll"].sum())
