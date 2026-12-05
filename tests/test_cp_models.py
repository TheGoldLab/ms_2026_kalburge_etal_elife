"""Tests for pigeon.cp_models: loading and summarizing the change-point model set (Figures 5 and 6).

Each test builds small hand-made fit tables (two subjects, blocks B1-B4) whose answers are known
by construction, and checks the summaries the figures use: the best step lag and its likelihood,
the pooled likelihood gain with its bootstrap interval, likelihood-ratio test and summed AIC
difference (2 x (gain - added parameters)), the change-block level, ramp and step ratios, the bound
ratio course around the switch, the ideal-observer summary, profile-likelihood intervals (including
censored sides), and each subject's step ratio against their own no-change null.
"""

import numpy as np
import pandas as pd
import pytest

from pigeon.cp_models import (
    get_best_step_fits,
    get_bound_ratio_course,
    get_cp_block_params,
    get_cp_cv_comparison,
    get_cp_cv_gains,
    get_cp_model_comparison,
    get_cp_model_file,
    get_cv_step_nll,
    get_cv_step_nll_at_lag,
    get_pooled_ll_gain,
    get_profile_ci,
    get_step_null_comparison,
    load_cp_model_fits,
    summarize_cp_ideal_observer,
)


def _fit(nll, n_params, lag=0, **cols):
    """Fit table for subjects 1, 2 (nll[i] per subject), blocks B1-B4."""
    rows = []
    for si, subj in enumerate((1, 2)):
        for g, scale in zip(("B1", "B2", "B3", "B4"), (0.2, 0.1, 0.3, 0.05)):
            row = {
                "subject_index": subj,
                "group": g,
                "bound_scale": scale,
                "nll": nll[si],
                "n_params": n_params,
                "success": True,
                "lag": lag,
            }
            for name, v in cols.items():
                row[name] = v if g in ("B3", "B4") else np.nan
            rows.append(row)
    return pd.DataFrame(rows)


def test_comparison_picks_best_lag_and_its_nll():
    fits = {
        "none": _fit([100.0, 200.0], 20),
        "step_lag-1": _fit([90.0, 199.0], 22, lag=-1),
        "step_lag0": _fit([95.0, 199.0], 22, lag=0),  # ties subject 2 with lag -1: smaller |lag| wins
        "step_lag1": _fit([96.0, 201.0], 22, lag=1),
        "ramp": _fit([89.0, 198.0], 24),
    }
    c = get_cp_model_comparison(fits)
    assert c.loc[1, "best_lag"] == -1 and c.loc[2, "best_lag"] == 0
    assert c.loc[1, "nll_step"] == 90.0 and c.loc[2, "nll_step"] == 199.0
    assert c["n_params_ramp"].eq(24).all() and c["converged"].all()
    assert "nll_collapse" not in c


def test_pooled_gain_sum_ci_and_aic():
    c = pd.DataFrame(
        {"nll_none": [100.0, 200.0, 50.0], "nll_step": [90.0, 199.0, 51.0], "n_params_none": 20, "n_params_step": 22},
        index=[1, 2, 3],
    )
    r = get_pooled_ll_gain(c, "step", "none", n_boot=2000, rng=np.random.default_rng(0))
    assert r["gain"] == pytest.approx(10.0)
    assert r["n_better"] == 2 and r["extra_params"] == 2
    assert r["aic_gain"] == pytest.approx(2 * (10.0 - 6))
    assert r["ci"][0] <= 10.0 <= r["ci"][1]


def test_block_params_ramp_step_ratio():
    fits = _fit([1.0, 1.0], 24, lag=-2, bound_scale_post=0.15, slope_pre=0.1)
    p = get_cp_block_params(fits, ramp_steps=5).set_index(["subject_index", "group"])
    b3 = p.loc[(1, "B3")]
    assert b3["level_ratio"] == pytest.approx(0.3 / 0.2)
    assert b3["pre_at_step"] == pytest.approx(np.exp(0.5))
    assert b3["step_ratio"] == pytest.approx(0.15 / (0.3 * np.exp(0.5)))
    assert b3["post_ratio"] == pytest.approx(0.15 / 0.2)
    assert b3["condition"] == "LowHigh" and b3["lag"] == -2
    assert np.isnan(b3["extra_late_slope"])


def test_block_params_none_model_has_only_levels():
    p = get_cp_block_params(_fit([1.0, 1.0], 20))
    assert len(p) == 4
    assert p["step_ratio"].isna().all()
    assert (p["pre_at_step"] == 1).all()


def test_ideal_summary_best_lag_only():
    rows = [
        {
            "subject_index": 1,
            "condition": "LowHigh",
            "switch_step": 10,
            "lag": lag,
            "level": 0.08,
            "slope": 0.2,
            "level_post": 0.13,
            "flat_bound": 0.1,
            "rho": rho,
            "rho_flat": 0.05,
            "rho_optimal": 0.06,
            "is_best_lag": lag == -2,
        }
        for lag, rho in ((-2, 0.052), (0, 0.051))
    ]
    s = summarize_cp_ideal_observer(pd.DataFrame(rows), ramp_steps=5, with_fixed=False)
    assert len(s) == 1 and s.loc[0, "lag"] == -2 and s.loc[0, "group"] == "B3"
    assert s.loc[0, "step_ratio"] == pytest.approx(0.13 / (0.08 * np.e))
    assert s.loc[0, "gain_optimal"] == pytest.approx(0.2)
    assert s.loc[0, "form_share"] == pytest.approx(0.04 / 0.2)


def test_load_skips_missing(tmp_path):
    _fit([1.0, 1.0], 20).to_pickle(get_cp_model_file("RC", "none", tmp_path))
    fits = load_cp_model_fits("RC", processed_dir=tmp_path)
    assert list(fits) == ["none"]


def test_bound_ratio_course_ramp_step_and_mask():
    params = pd.DataFrame(
        {"level_ratio": [2.0], "post_ratio": [0.5], "lag": [-1], "slope_pre": [0.1], "switch_step": [3]}
    )
    rel = np.arange(-4, 3)  # absolute steps -1..5
    v = get_bound_ratio_course(params, rel, ramp_steps=2)[0]
    # bound step at rel -1; ramp offsets 1, 2 at rel -3, -2; absolute steps < 1 masked
    assert np.isnan(v[0]) and np.isnan(v[1])
    assert v[2] == pytest.approx(2.0 * np.exp(0.2))  # rel -2: offset 2
    assert v[3:] == pytest.approx([0.5] * 4)
    ramp = get_bound_ratio_course(params.drop(columns="switch_step"), [-4, -3], ramp_steps=2)[0]
    assert ramp == pytest.approx([2.0, 2.0 * np.exp(0.1)])


def test_bound_ratio_course_collapse_needs_knee():
    params = pd.DataFrame(
        {"level_ratio": [1.0], "post_ratio": [1.0], "lag": [0], "extra_late_slope": [-0.1], "switch_step": [5]}
    )
    with pytest.raises(ValueError):
        get_bound_ratio_course(params, [0])
    v = get_bound_ratio_course(params, [0, 1], knees=[4])[0]
    assert v == pytest.approx(np.exp([-0.1, -0.2]))


def test_best_step_fits_takes_each_subjects_best_lag():
    """The returned rows are each subject's lowest-NLL step lag, every block."""
    fits = {f"step_lag{lag}": _fit([10 + abs(lag), 10 + abs(lag - 1)], 6, lag=lag) for lag in (-1, 0, 1)}
    out = get_best_step_fits(fits)
    assert out.groupby("subject_index").lag.first().to_dict() == {1: 0, 2: 1}
    assert len(out) == 8 and out.groupby("subject_index").group.nunique().eq(4).all()


def test_profile_ci_quadratic_and_censored_sides():
    """A quadratic profile gives estimate +- z * sd; a side that never rises far enough is censored."""
    v = np.linspace(-1, 1, 41)
    sd = 0.2
    quad = pd.DataFrame({"value": v, "objective": 0.5 * ((v - 0.1) / sd) ** 2})
    flat_hi = pd.DataFrame({"value": v, "objective": np.where(v < 0, 0.5 * (v / sd) ** 2, 0.0)})
    rows = pd.concat([quad.assign(param="level"), flat_hi.assign(param="step")], ignore_index=True).assign(
        subject_index=1, model="step", group="B3", direction=1
    )
    ci = get_profile_ci(rows).set_index("param")
    assert ci.loc["level", "estimate"] == pytest.approx(0.1)
    assert ci.loc["level", "lo"] == pytest.approx(0.1 - 1.96 * sd, abs=0.01)
    assert ci.loc["level", "hi"] == pytest.approx(0.1 + 1.96 * sd, abs=0.01)
    assert ci.loc["level", "se"] == pytest.approx(sd, rel=0.03)
    assert not ci.loc["level", ["lo_censored", "hi_censored"]].any()
    assert ci.loc["step", "hi_censored"] and ci.loc["step", "hi"] == 1.0
    assert not ci.loc["step", "lo_censored"]


def test_step_null_comparison_against_own_null():
    # Real step ratios 0.5 (subject 1) and 2.0 (subject 2) in B3 and B4; null reps 0.9, 1.0, 1.1 for both.
    real = get_cp_block_params(_fit([1.0, 1.0], 24, bound_scale_post=0.15))
    real.loc[real.subject_index == 2, "step_ratio"] = 2.0
    real.loc[real.subject_index == 1, "step_ratio"] = 0.5
    null = pd.concat(
        [
            _fit([1.0, 1.0], 24).assign(rep=rep, bound_scale_post=lambda f, r=r: f.bound_scale * r)
            for rep, r in enumerate((0.9, 1.0, 1.1))
        ],
        ignore_index=True,
    )
    per_subject, summary = get_step_null_comparison(real, null)
    s1 = per_subject.set_index(["subject_index", "group"]).loc[(1, "B3")]
    assert s1["null_median"] == pytest.approx(1.0)
    assert s1["log_diff"] == pytest.approx(np.log(0.5))
    assert s1["n_reps"] == 3 and s1["below_all"] and not s1["above_all"]
    b3 = summary.set_index("group").loc["B3"]
    assert b3["n"] == 2 and b3["n_below_all"] == 1 and b3["n_above_all"] == 1
    assert b3["real_over_null"] == pytest.approx(1.0)  # median of log(0.5) and log(2)
    assert b3["chance"] == pytest.approx(2 / 4)


def test_cv_step_nll_chooses_the_lag_on_training_trials():
    """Each fold's step score is the held-out NLL of the lag with the lowest training NLL (ties: smaller |lag|)."""
    rows = []
    for lag, train, held in ((-1, 10.0, 1.0), (0, 10.0, 2.0), (1, 9.0, 5.0)):
        rows.append(
            {"subject_index": 1, "fold": 0, "lag": lag, "train_nll": train, "heldout_nll": held, "success": True}
        )
    for lag, train, held in ((-1, 7.0, 3.0), (0, 8.0, 1.0), (1, 9.0, 1.0)):
        rows.append(
            {"subject_index": 1, "fold": 1, "lag": lag, "train_nll": train, "heldout_nll": held, "success": True}
        )
    cv = pd.DataFrame(rows)
    model_cv = {f"step_lag{lag}": g for lag, g in cv.groupby("lag")}
    best = get_cv_step_nll(model_cv).set_index("fold")
    assert best.loc[0, "lag"] == 1 and best.loc[0, "heldout_nll"] == 5.0  # lowest training NLL, not held-out
    assert best.loc[1, "lag"] == -1
    none = cv[cv.lag == 0].assign(heldout_nll=[4.0, 4.0])
    comp = get_cp_cv_comparison({**model_cv, "none": none})
    assert comp.loc[1, "cv_nll_step"] == 8.0 and comp.loc[1, "cv_nll_none"] == 8.0
    assert "cv_nll_step_at_lag" not in comp  # only with ramp/collapse


def test_cv_comparison_scores_step_at_the_ramp_lag():
    """Ramp/collapse are compared with the step at their own (full-data) lag, not the lag chosen per fold."""
    rows = []
    for subj, ramp_lag in ((1, 0), (2, 1)):
        for fold in (0, 1):
            for lag, train, held in ((-1, 5.0, 9.0), (0, 8.0, 2.0), (1, 9.0, 3.0)):
                rows.append(
                    {
                        "subject_index": subj,
                        "fold": fold,
                        "lag": lag,
                        "train_nll": train,
                        "heldout_nll": held,
                        "success": True,
                    }
                )
    cv = pd.DataFrame(rows)
    model_cv = {f"step_lag{lag}": g for lag, g in cv.groupby("lag")}
    ramp = cv[cv.lag == 0].assign(lag=lambda d: d.subject_index.map({1: 0, 2: 1}), heldout_nll=1.0)
    lags = pd.Series({1: 0, 2: 1})
    at_lag = get_cv_step_nll_at_lag(model_cv, lags)
    assert len(at_lag) == 4 and (at_lag.lag == at_lag.subject_index.map(lags)).all()
    comp = get_cp_cv_comparison({**model_cv, "ramp": ramp})
    assert comp.loc[1, "cv_nll_step"] == 18.0  # lag -1 wins on training NLL in every fold
    assert comp.loc[1, "cv_nll_step_at_lag"] == 4.0 and comp.loc[2, "cv_nll_step_at_lag"] == 6.0
    assert comp.loc[2, "cv_nll_ramp"] == 2.0
    collapse = ramp.assign(lag=0)
    with pytest.raises(ValueError, match="different lags"):
        get_cp_cv_comparison({**model_cv, "ramp": ramp, "collapse": collapse})


def test_cv_gains_step_at_lag0_and_terms_at_the_ramp_lag():
    """Step gain is lag 0 vs none (no lag choice); ramp/collapse gains are vs the step at their own lag."""
    rows = []
    for subj in (1, 2):
        for fold in (0, 1):
            for lag, train, held in ((-1, 5.0, 9.0), (0, 8.0, 2.0), (1, 9.0, 3.0)):
                rows.append(
                    {
                        "subject_index": subj,
                        "fold": fold,
                        "lag": lag,
                        "train_nll": train,
                        "heldout_nll": held,
                        "success": True,
                    }
                )
    cv = pd.DataFrame(rows)
    model_cv = {f"step_lag{lag}": g for lag, g in cv.groupby("lag")}
    none = cv[cv.lag == 0].assign(heldout_nll=5.0)
    ramp = cv[cv.lag == 0].assign(lag=lambda d: d.subject_index.map({1: 0, 2: 1}), heldout_nll=1.0)
    collapse = ramp.assign(heldout_nll=4.0)
    gains = get_cp_cv_gains({**model_cv, "none": none, "ramp": ramp, "collapse": collapse})
    assert gains.loc[1, "step"] == 6.0  # none 10 - lag0 4, though lag -1 wins on training NLL
    assert gains.loc[1, "ramp"] == 2.0 and gains.loc[2, "ramp"] == 4.0  # step at lag 0 = 4, at lag 1 = 6
    assert gains.loc[1, "collapse"] == -4.0 and gains.loc[2, "collapse"] == -2.0
