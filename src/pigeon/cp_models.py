"""
Load and summarize the change-point model set (Figures 5 and 6) and its ideal-observer reference.

The model set is fit by scripts/run_stopping_fits_cp_models.py, one file per model,
data/processed/stopping_fits_<cp|rc>_models_<name>.pkl (``cp`` = MXSC, SNR change; ``rc`` =
RC, reward change), each one row per subject x block (B1, B2 fixed; B3, B4 change), with the
per-subject ``nll`` and ``n_params`` repeated on every row. In every model each change block
shares its matched fixed block's elapsed-time bound shape (B3 with B1, B4 with B2), so a level
ratio between them, or between a change block's post- and pre-change levels, is a ratio of
bounds at any one step. The models differ only around the change point:

    none           one level per change block
    step_lag<D>    the level steps to ``bound_scale_post`` at decision step cp + D,
                   D = -2..+2 (each its own fit; the best D per subject = when the bound changes)
    ramp           step at the best D, plus a ramp over the last ``RAMP_STEPS`` steps before
                   it: log bound + slope_pre * (1, ..., L), so the bound just before the step is
                   bound_scale * exp(L * slope_pre)
    collapse       step at the best D, plus the change block's own ``extra_late_slope`` (per
                   step after the knee, on every trial)

Per subject, get_cp_model_comparison collects each model's NLL (``step`` = the step_lag fit at
the best lag; picking the best of five lags makes the step model look slightly better than one
fixed lag would, so the ramp and collapse comparisons, which are made at that same lag, are
fair to each other but the none-vs-step gain is optimistic), get_pooled_ll_gain sums an LL gain
over subjects with a subject bootstrap, and get_cp_block_params gives the parameters of
interest per change block. get_step_null_comparison tests the step ratio against each
subject's own no-change null (scripts/run_cp_step_null.py), which removes any bias in the
step-ratio estimate. summarize_cp_ideal_observer puts the ideal observer's best bound of
the same form (scripts/run_cp_ideal_observer.py) into the same units. get_profile_ci turns the
profile-likelihood sweeps of scripts/run_cp_profiles.py into per-subject intervals. Whether
the MXSC step could instead be evidence reweighting is tested in pigeon.cp_reweighting.

Cross-validation (``--cv`` in the fit script; stopping_cv_<cp|rc>_models_<name>.pkl) gives
each model's held-out NLL: load_cp_model_cv, get_cv_step_nll (lag chosen per fold on the
training trials, so the lag choice is validated too) and get_cp_cv_comparison.
"""

from pathlib import Path

import numpy as np
import pandas as pd
import scipy.stats

from pigeon.path_defaults import DATA_DIR

FILE_PREFIX = {"MXSC": "cp", "RC": "rc"}
LAGS = (-2, -1, 0, 1, 2)
RAMP_STEPS = 5
CHANGE_BLOCKS = {"B3": "B1", "B4": "B2"}  # change block: its matched fixed block
CONDITIONS = {"B3": "LowHigh", "B4": "HighLow"}  # change block: condition name (MXSC SNR; RC reward)
MODEL_NAMES = ("none", *(f"step_lag{lag}" for lag in LAGS), "ramp", "collapse")


def get_cp_model_file(task: str, name: str, processed_dir: Path = DATA_DIR) -> Path:
    """
    Path of one model-set fit file.

    Parameters
    ----------
    task : {'MXSC', 'RC'}
    name : str
        Model name (MODEL_NAMES, or ``ramp<L>`` for a non-default ramp length).
    processed_dir : Path

    Returns
    -------
    Path
        ``processed_dir / stopping_fits_<cp|rc>_models_<name>.pkl``.
    """
    return Path(processed_dir) / f"stopping_fits_{FILE_PREFIX[task]}_models_{name}.pkl"


def load_cp_model_fits(task: str, names=MODEL_NAMES, processed_dir: Path = DATA_DIR) -> dict:
    """
    Load the model-set fits that exist.

    Parameters
    ----------
    task : {'MXSC', 'RC'}
    names : sequence of str
        Models to look for.
    processed_dir : Path

    Returns
    -------
    dict
        {name: fit table} for each model whose file exists (missing models are left out, so a
        run still in progress can be summarized).
    """
    files = {name: get_cp_model_file(task, name, processed_dir) for name in names}
    return {name: pd.read_pickle(f) for name, f in files.items() if f.exists()}


def get_cp_model_comparison(model_fits: dict) -> pd.DataFrame:
    """
    Per-subject NLL of each model, with the step model at each subject's best lag.

    Parameters
    ----------
    model_fits : dict
        {name: fit table} as from load_cp_model_fits; ``step_lag<D>`` entries are combined
        into ``step``.

    Returns
    -------
    pd.DataFrame, indexed by subject_index
        ``nll_<model>`` and ``n_params_<model>`` for none / step / ramp / collapse (those
        present), ``best_lag`` (lowest step NLL; ties go to the smaller |lag|, then the
        earlier lag) and ``converged`` (every present fit converged).
    """
    step = [f for name, f in model_fits.items() if name.startswith("step_lag")]
    tables = {name: f for name, f in model_fits.items() if not name.startswith("step_lag")}
    out = {}
    if step:
        s = pd.concat(step, ignore_index=True).groupby(["subject_index", "lag"])[["nll", "n_params", "success"]].first()
        nll = s["nll"].unstack()
        # Order columns by |lag| so idxmin breaks ties toward the smallest shift.
        nll = nll[sorted(nll.columns, key=lambda lag: (abs(lag), lag))]
        out["best_lag"] = nll.idxmin(axis=1).astype(int)
        best = pd.MultiIndex.from_arrays([out["best_lag"].index, out["best_lag"].to_numpy()])
        out["nll_step"] = pd.Series(s["nll"].reindex(best).to_numpy(), index=nll.index)
        out["n_params_step"] = pd.Series(s["n_params"].reindex(best).to_numpy(), index=nll.index)
        out["converged_step"] = s["success"].groupby("subject_index").all()
    for name in ("none", "ramp", "collapse"):
        if name in tables:
            g = tables[name].groupby("subject_index")[["nll", "n_params", "success"]].first()
            out[f"nll_{name}"], out[f"n_params_{name}"], out[f"converged_{name}"] = (
                g["nll"],
                g["n_params"],
                g["success"],
            )
    table = pd.DataFrame(out)
    conv = [c for c in table.columns if c.startswith("converged_")]
    table["converged"] = table[conv].astype(bool).all(axis=1)
    return table.drop(columns=conv)


def load_cp_model_cv(task: str, names=MODEL_NAMES, processed_dir: Path = DATA_DIR) -> dict:
    """
    Load the model-set cross-validation results that exist (scripts/run_stopping_fits_cp_models.py --cv).

    Parameters
    ----------
    task : {'MXSC', 'RC'}
    names : sequence of str
    processed_dir : Path

    Returns
    -------
    dict
        {name: CV table} (one row per subject x fold, as from
        pigeon.stopping.cross_validate_stopping_models) for each model whose
        ``stopping_cv_<cp|rc>_models_<name>.pkl`` exists.
    """
    files = {name: Path(processed_dir) / f"stopping_cv_{FILE_PREFIX[task]}_models_{name}.pkl" for name in names}
    return {name: pd.read_pickle(f) for name, f in files.items() if f.exists()}


def get_cv_step_nll(model_cv: dict) -> pd.DataFrame:
    """
    Held-out NLL of the step model with the lag chosen on each fold's training trials.

    For each subject and fold, the lag (of the ``step_lag<D>`` fits) with the lowest
    training NLL is chosen, and that lag's held-out NLL is the fold's score, so choosing
    the lag is part of what is cross-validated (unlike AIC, which ignores the choice).

    Parameters
    ----------
    model_cv : dict
        {name: CV table} as from load_cp_model_cv (needs the ``step_lag<D>`` entries).

    Returns
    -------
    pd.DataFrame, one row per (subject_index, fold): ``heldout_nll``, ``lag`` (chosen),
    ``success``, and ``heldout_lik`` when the CV tables have it. Ties in training NLL go
    to the smaller |lag|, then the earlier lag.
    """
    steps = pd.concat([c for name, c in model_cv.items() if name.startswith("step_lag")], ignore_index=True)
    steps = steps.assign(_order=steps["lag"].abs() * 10 + steps["lag"]).sort_values(
        ["subject_index", "fold", "train_nll", "_order"]
    )
    best = steps.groupby(["subject_index", "fold"], as_index=False).first()
    cols = ["subject_index", "fold", "lag", "heldout_nll", "success"]
    return best[cols + (["heldout_lik"] if "heldout_lik" in best else [])]


def get_cv_step_nll_at_lag(model_cv: dict, lags: pd.Series) -> pd.DataFrame:
    """
    Held-out NLL of the step model at a given lag per subject (no lag choice inside the folds).

    Ramp and collapse are cross-validated at each subject's full-data best lag, a lag chosen
    with the held-out trials included. Scoring the step model at that same lag gives both
    sides of a ramp/collapse-vs-step comparison the same benefit from that choice, so it
    cancels; comparing them with get_cv_step_nll (lag chosen per fold) would credit
    ramp/collapse with the in-sample lag choice (~125-165 LL in RC).

    Parameters
    ----------
    model_cv : dict
        {name: CV table} as from load_cp_model_cv (needs the ``step_lag<D>`` entries).
    lags : pd.Series
        Lag per subject, indexed by subject_index.

    Returns
    -------
    pd.DataFrame, one row per (subject_index, fold), columns as in get_cv_step_nll.
    """
    steps = pd.concat([c for name, c in model_cv.items() if name.startswith("step_lag")], ignore_index=True)
    steps = steps[steps["lag"] == steps["subject_index"].map(lags)]
    cols = ["subject_index", "fold", "lag", "heldout_nll", "success"]
    return steps[cols + (["heldout_lik"] if "heldout_lik" in steps else [])].reset_index(drop=True)


def get_cp_cv_comparison(model_cv: dict, lik_floor: float | None = None) -> pd.DataFrame:
    """
    Per-subject cross-validated NLL (summed over folds) of each model in the set.

    Compare ramp and collapse with ``cv_nll_step_at_lag`` (step at the same full-data
    lag), not with ``cv_nll_step``: see get_cv_step_nll_at_lag. ``cv_nll_step`` (lag
    chosen per fold) is the score for testing the step against none or a fixed lag.

    Parameters
    ----------
    model_cv : dict
        {name: CV table} as from load_cp_model_cv; ``step_lag<D>`` entries are combined into
        ``step`` by get_cv_step_nll.
    lik_floor : float or None
        Floor on each held-out trial's likelihood (None = pigeon.stopping.CV_LIK_FLOOR).

    Returns
    -------
    pd.DataFrame indexed by subject_index: ``cv_nll_<model>`` for none / step / ramp /
    collapse (those present), plus ``cv_nll_step_at_lag`` when ramp or collapse is
    present; NaN where a fold's fit raised or a subject's lag was not cross-validated.
    """
    from pigeon.stopping import CV_LIK_FLOOR, get_cv_nll

    lik_floor = CV_LIK_FLOOR if lik_floor is None else lik_floor
    out = {}
    if any(name.startswith("step_lag") for name in model_cv):
        out["cv_nll_step"] = get_cv_nll(get_cv_step_nll(model_cv), lik_floor)
        lagged = [model_cv[name] for name in ("ramp", "collapse") if name in model_cv]
        if lagged:
            lags = lagged[0].groupby("subject_index")["lag"].first()
            if any(not c.groupby("subject_index")["lag"].first().equals(lags) for c in lagged[1:]):
                raise ValueError("ramp and collapse CV tables use different lags.")
            at_lag = get_cv_nll(get_cv_step_nll_at_lag(model_cv, lags), lik_floor)
            out["cv_nll_step_at_lag"] = at_lag.reindex(lags.index)
    for name in ("none", "ramp", "collapse"):
        if name in model_cv:
            out[f"cv_nll_{name}"] = get_cv_nll(model_cv[name].drop(columns="task", errors="ignore"), lik_floor)
    return pd.DataFrame(out)


def get_cp_cv_gains(model_cv: dict, lik_floor: float | None = None) -> pd.DataFrame:
    """
    Per-subject held-out log-likelihood gain of each term, as reported in the text and figure supplements.

    step: the step fixed at the change-point (``step_lag0``) versus no step (``none``); a fixed
    lag, so no lag choice is credited. ramp, collapse: versus the step at the same full-data
    lag (see get_cv_step_nll_at_lag).

    Parameters
    ----------
    model_cv : dict
        {name: CV table} as from load_cp_model_cv (needs ``none``, ``step_lag<D>``, ``ramp``, ``collapse``).
    lik_floor : float or None
        Floor on each held-out trial's likelihood (None = pigeon.stopping.CV_LIK_FLOOR).

    Returns
    -------
    pd.DataFrame indexed by subject_index with columns step, ramp, collapse
    (held-out log-likelihood gain summed over folds; > 0 favors the term).
    """
    from pigeon.stopping import CV_LIK_FLOOR, get_cv_nll

    lik_floor = CV_LIK_FLOOR if lik_floor is None else lik_floor
    comp = get_cp_cv_comparison(model_cv, lik_floor)
    step_lag0 = get_cv_nll(model_cv["step_lag0"].drop(columns="task", errors="ignore"), lik_floor)
    return pd.DataFrame(
        {
            "step": comp["cv_nll_none"] - step_lag0,
            "ramp": comp["cv_nll_step_at_lag"] - comp["cv_nll_ramp"],
            "collapse": comp["cv_nll_step_at_lag"] - comp["cv_nll_collapse"],
        }
    )


def get_best_step_fits(model_fits: dict, comparison: pd.DataFrame | None = None) -> pd.DataFrame:
    """
    The step model's fit rows at each subject's best lag.

    Parameters
    ----------
    model_fits : dict
        {name: fit table} as from load_cp_model_fits (needs the ``step_lag<D>`` entries).
    comparison : pd.DataFrame or None
        From get_cp_model_comparison (its ``best_lag``); None = computed from model_fits.

    Returns
    -------
    pd.DataFrame
        One row per subject x block, the ``step_lag<best D>`` fit (``lag`` column = D).
    """
    if comparison is None:
        comparison = get_cp_model_comparison(model_fits)
    steps = pd.concat([f for name, f in model_fits.items() if name.startswith("step_lag")], ignore_index=True)
    best = comparison["best_lag"].rename("lag").reset_index()
    return steps.merge(best, on=["subject_index", "lag"]).sort_values(["subject_index", "group"], ignore_index=True)


def get_pooled_ll_gain(comparison: pd.DataFrame, model: str, reference: str, n_boot: int = 10000, rng=None) -> dict:
    """
    Log-likelihood gain of one model over another, summed over subjects, with a subject bootstrap.

    Parameters
    ----------
    comparison : pd.DataFrame
        From get_cp_model_comparison.
    model, reference : str
        Model names (``none``, ``step``, ``ramp``, ``collapse``); gain = NLL(reference) - NLL(model).
    n_boot : int
        Bootstrap resamples of subjects.
    rng : np.random.Generator or None
        Default np.random.default_rng().

    Returns
    -------
    dict
        ``gain`` (summed LL gain), ``ci`` (2.5th and 97.5th bootstrap percentiles), ``n``,
        ``n_better`` (subjects with gain > 0), ``extra_params`` (per subject),
        ``aic_gain`` (summed AIC difference, 2 * (gain - extra parameters): > 0 favors ``model``) and
        ``per_subject`` (the gains).
    """
    if rng is None:
        rng = np.random.default_rng()
    d = (comparison[f"nll_{reference}"] - comparison[f"nll_{model}"]).dropna()
    extra = (comparison[f"n_params_{model}"] - comparison[f"n_params_{reference}"]).loc[d.index]
    v = d.to_numpy()
    boot = v[rng.integers(0, len(v), (n_boot, len(v)))].sum(axis=1)
    return {
        "gain": float(v.sum()),
        "ci": tuple(np.percentile(boot, [2.5, 97.5])),
        "n": len(v),
        "n_better": int((v > 0).sum()),
        "extra_params": float(extra.median()),
        "aic_gain": float(2 * (v - extra.to_numpy()).sum()),
        "per_subject": d,
    }


def get_cp_block_params(fits: pd.DataFrame, ramp_steps: int = RAMP_STEPS) -> pd.DataFrame:
    """
    Parameters of interest per subject and change block, from one model's fit table.

    Parameters
    ----------
    fits : pd.DataFrame
        One model's fit table (step_lag, ramp or collapse; ``none`` gives only the level).
    ramp_steps : int
        Ramp length of a ramp fit (the bound just before the step is
        bound_scale * exp(ramp_steps * slope_pre)).

    Returns
    -------
    pd.DataFrame, one row per subject x change block
        ``subject_index``, ``group`` (B3, B4), ``condition``, ``lag``; ``level_ratio`` =
        change-block pre-change level / matched fixed-block level; ``pre_at_step`` (bound just
        before the step, relative to bound_scale: exp(ramp_steps * slope_pre), 1 without a
        ramp); ``step_ratio`` = post level / bound just before the step; ``post_ratio`` = post
        level / fixed-block level; ``slope_pre`` and ``extra_late_slope`` (NaN if not in the
        model); ``bound_scale``, ``bound_scale_post``, ``bound_scale_fixed``.
    """
    w = fits.set_index(["subject_index", "group"])
    rows = []
    for cb, fb in CHANGE_BLOCKS.items():
        c = w.xs(cb, level="group")
        f = w.xs(fb, level="group")
        slope = c["slope_pre"] if "slope_pre" in c else pd.Series(np.nan, index=c.index)
        pre = np.exp(ramp_steps * slope.fillna(0.0))
        post = c["bound_scale_post"] if "bound_scale_post" in c else pd.Series(np.nan, index=c.index)
        rows.append(
            pd.DataFrame(
                {
                    "group": cb,
                    "condition": CONDITIONS[cb],
                    "lag": c.get("lag", 0),
                    "level_ratio": c["bound_scale"] / f["bound_scale"].reindex(c.index),
                    "pre_at_step": pre,
                    "step_ratio": post / (c["bound_scale"] * pre),
                    "post_ratio": post / f["bound_scale"].reindex(c.index),
                    "slope_pre": slope,
                    "extra_late_slope": c.get("extra_late_slope", np.nan),
                    "bound_scale": c["bound_scale"],
                    "bound_scale_post": post,
                    "bound_scale_fixed": f["bound_scale"].reindex(c.index),
                },
                index=c.index,
            )
        )
    return pd.concat(rows).reset_index()


def get_step_null_comparison(params: pd.DataFrame, null_fits: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Compare each subject's step ratio with the same subject's null replicates.

    The null comes from scripts/run_cp_step_null.py: data simulated from each subject's ``none``
    fit (no bound change), refit with the step model at the subject's real best lag, ``rep``
    times. Comparing against a subject's own null, rather than against 1, removes any estimator
    bias. The null lag is fixed at the real lag, so the null leaves out the selection of the
    best of five lags and is slightly narrower than it would be otherwise.

    Parameters
    ----------
    params : pd.DataFrame
        get_cp_block_params of the real best-lag step fits (``subject_index``, ``group``,
        ``condition``, ``step_ratio``).
    null_fits : pd.DataFrame
        The null pickle: step-model fit rows with a ``rep`` column.

    Returns
    -------
    per_subject : pd.DataFrame, one row per subject x change block
        ``step_ratio`` (real), ``null_median`` (median over reps), ``log_diff`` = log real -
        median log null, ``n_reps``, ``below_all`` / ``above_all`` (real below / above every
        null rep; chance 1 / (n_reps + 1) each when the subject has no step).
    summary : pd.DataFrame, one row per change block
        ``n``, ``real_median``, ``null_median`` (median over subjects of their null medians),
        ``real_over_null`` = exp(median log_diff), ``p`` (Wilcoxon signed-rank on log_diff),
        ``n_below_all``, ``n_above_all``, ``chance`` (expected count on each side).
    """
    null = pd.concat([get_cp_block_params(f).assign(rep=rep) for rep, f in null_fits.groupby("rep")], ignore_index=True)
    log_null = np.log(null["step_ratio"]).groupby([null["subject_index"], null["group"]])
    real = params.set_index(["subject_index", "group"])
    per_subject = pd.DataFrame(
        {
            "condition": real["condition"],
            "step_ratio": real["step_ratio"],
            "null_median": np.exp(log_null.median()).reindex(real.index),
            "n_reps": log_null.size().reindex(real.index),
            "below_all": np.log(real["step_ratio"]) < log_null.min().reindex(real.index),
            "above_all": np.log(real["step_ratio"]) > log_null.max().reindex(real.index),
        }
    ).dropna(subset=["null_median"])
    per_subject["log_diff"] = np.log(per_subject["step_ratio"] / per_subject["null_median"])
    per_subject = per_subject.reset_index()

    rows = []
    for g, s in per_subject.groupby("group"):
        rows.append(
            {
                "group": g,
                "condition": s["condition"].iloc[0],
                "n": len(s),
                "real_median": s["step_ratio"].median(),
                "null_median": s["null_median"].median(),
                "real_over_null": np.exp(s["log_diff"].median()),
                "p": scipy.stats.wilcoxon(s["log_diff"]).pvalue,
                "n_below_all": int(s["below_all"].sum()),
                "n_above_all": int(s["above_all"].sum()),
                "chance": float((1 / (s["n_reps"] + 1)).sum()),
            }
        )
    return per_subject, pd.DataFrame(rows)


def summarize_cp_ideal_observer(
    ideal: pd.DataFrame, ramp_steps: int = RAMP_STEPS, with_fixed: bool = True, pre_step_means=None
) -> pd.DataFrame:
    """
    The ideal observer's best stopping-model-form bound per subject and change block.

    Parameters
    ----------
    ideal : pd.DataFrame
        data/processed/cp_ideal_observer.pkl (scripts/run_cp_ideal_observer.py) or
        rc_ideal_observer.pkl (scripts/run_rc_ideal_observer.py): one row per subject x
        condition x lag.
    ramp_steps : int
        Ramp length used there.
    with_fixed : bool
        Also give the fixed-block reference: the best flat bound when the pre-switch step mean
        holds for the whole trial (same subject's start cost; ~0.1 s per row), or the
        ``fixed_bound`` column of ``ideal`` when it has one (RC).
    pre_step_means : dict or None
        {condition: pre-switch step mean}; default MXSC's (LowHigh 0.01, HighLow 0.03).

    Returns
    -------
    pd.DataFrame, one row per subject x condition (at the best lag)
        ``subject_index``, ``condition``, ``group`` (B3, B4), ``switch_step``, ``lag``,
        ``level``, ``slope`` (= ``slope_pre``), ``level_post``; ``pre_at_step`` (level *
        exp(ramp_steps * slope), the bound just before the step, position units);
        ``step_ratio`` = level_post / pre_at_step; ``flat_bound`` (best flat bound for the
        switch schedule); ``gain_optimal``, ``gain_form`` (reward-rate gain over that flat
        bound, fraction) and ``form_share`` (gain_form / gain_optimal). With ``with_fixed``:
        ``fixed_bound`` and, as in get_cp_block_params, ``level_ratio`` = level / fixed_bound
        and ``post_ratio`` = level_post / fixed_bound.
    """
    from pigeon.ideal_observer import MAX_STEPS, MXSC_STEP_MEANS, get_best_flat_schedule_bound

    if pre_step_means is None:
        pre_step_means = {"LowHigh": MXSC_STEP_MEANS[0], "HighLow": MXSC_STEP_MEANS[1]}
    b = ideal[ideal["is_best_lag"]].copy()
    group = {v: k for k, v in CONDITIONS.items()}
    b["group"] = b["condition"].map(group)
    b["slope_pre"] = b["slope"]
    b["pre_at_step"] = b["level"] * np.exp(ramp_steps * b["slope"])
    b["step_ratio"] = b["level_post"] / b["pre_at_step"]
    b["gain_optimal"] = b["rho_optimal"] / b["rho_flat"] - 1
    b["gain_form"] = b["rho"] / b["rho_flat"] - 1
    b["form_share"] = b["gain_form"] / b["gain_optimal"]
    cols = [
        "subject_index",
        "condition",
        "group",
        "switch_step",
        "lag",
        "level",
        "slope",
        "slope_pre",
        "level_post",
        "pre_at_step",
        "step_ratio",
        "flat_bound",
        "gain_optimal",
        "gain_form",
        "form_share",
    ]
    if with_fixed and "fixed_bound" in b:
        b["level_ratio"] = b["level"] / b["fixed_bound"]
        b["post_ratio"] = b["level_post"] / b["fixed_bound"]
        cols += ["fixed_bound", "level_ratio", "post_ratio"]
    elif with_fixed:
        b["fixed_bound"] = [
            get_best_flat_schedule_bound(np.full(MAX_STEPS, pre_step_means[c]), start_cost=sc)[0]
            for c, sc in zip(b["condition"], b["start_cost"], strict=True)
        ]
        b["level_ratio"] = b["level"] / b["fixed_bound"]
        b["post_ratio"] = b["level_post"] / b["fixed_bound"]
        cols += ["fixed_bound", "level_ratio", "post_ratio"]
    return b[cols].reset_index(drop=True)


def get_bound_ratio_course(params: pd.DataFrame, rel_steps, ramp_steps: int = RAMP_STEPS, knees=None) -> np.ndarray:
    """
    Change-block / fixed-block bound at each decision step relative to the switch.

    The two blocks share the elapsed-time shape, so the ratio is the change block's own
    adjustment: ``level_ratio`` times the ramp, exp(slope_pre * (1..ramp_steps)) over the last
    ``ramp_steps`` steps before the bound step (switch + lag), then ``post_ratio`` from the bound
    step on; with ``extra_late_slope`` (the collapse model) also exp(extra_late_slope *
    max(step - knee, 0)) at every step.

    Parameters
    ----------
    params : pd.DataFrame
        One row per subject x change block with ``level_ratio``, ``post_ratio``, ``lag`` and
        optionally ``slope_pre``, ``extra_late_slope`` (get_cp_block_params or
        summarize_cp_ideal_observer), and ``switch_step`` (the change point) when steps before
        step 1 must be masked or ``extra_late_slope`` is used.
    rel_steps : array-like of int
        Decision steps relative to the switch (0 = the switch step).
    ramp_steps : int
    knees : array-like or None
        Per-row knee (decision steps), needed for ``extra_late_slope``.

    Returns
    -------
    (len(params), len(rel_steps)) array
        The ratio; NaN at absolute steps < 1 when ``switch_step`` is given.
    """
    r = np.asarray(rel_steps, float)[None, :]
    lag = params["lag"].to_numpy(float)[:, None]
    slope = params.get("slope_pre", pd.Series(0.0, index=params.index)).fillna(0.0).to_numpy()[:, None]
    off = np.maximum(r - lag + ramp_steps + 1, 0.0) if ramp_steps > 0 else np.zeros_like(r)
    pre = params["level_ratio"].to_numpy()[:, None] * np.exp(slope * off)
    out = np.where(r < lag, pre, params["post_ratio"].to_numpy()[:, None])
    if "switch_step" in params:
        step = params["switch_step"].to_numpy(float)[:, None] + r
        out = np.where(step >= 1, out, np.nan)
        extra = params.get("extra_late_slope", pd.Series(0.0, index=params.index)).fillna(0.0).to_numpy()[:, None]
        if np.any(extra != 0):
            if knees is None:
                raise ValueError("extra_late_slope needs knees.")
            out = out * np.exp(extra * np.maximum(step - np.asarray(knees, float)[:, None], 0.0))
    return out


def get_profile_ci(profiles: pd.DataFrame, level: float = 0.95, col: str = "objective") -> pd.DataFrame:
    """
    Per-subject profile-likelihood intervals from the sweeps of scripts/run_cp_profiles.py.

    The estimate is the swept value with the lowest ``col``; each limit is where ``col`` first
    rises chi2(1, level) / 2 above that minimum on its side, interpolated linearly between the
    two bracketing points. A side whose sweep never rises that far (it stopped at its last
    offset or at a search limit) is censored: the limit is the last value reached, flagged in
    ``lo_censored`` / ``hi_censored``.

    Parameters
    ----------
    profiles : pd.DataFrame
        Rows of run_cp_profiles.py: ``subject_index``, ``model``, ``param``, ``group``,
        ``direction``, ``value``, and ``col``.
    level : float
        Coverage of the interval.
    col : str
        Profiled quantity, ``objective`` (penalized, the default) or ``nll``.

    Returns
    -------
    pd.DataFrame, one row per subject x model x param x group
        ``estimate``, ``lo``, ``hi``, ``lo_censored``, ``hi_censored``, ``se`` (interval half-width /
        the normal quantile, for inverse-variance weighting; censored sides use the reached value),
        ``n_points``.
    """
    crit = scipy.stats.chi2.ppf(level, 1) / 2
    z = scipy.stats.norm.ppf(0.5 + level / 2)
    rows = []
    for key, g in profiles.groupby(["subject_index", "model", "param", "group"]):
        g = g.drop_duplicates("value").sort_values("value")
        v, f = g["value"].to_numpy(float), g[col].to_numpy(float)
        i0 = int(np.argmin(f))
        rise = f - f[i0]
        limits, censored = [], []
        for side in (-1, 1):
            idx = np.arange(i0, -1, -1) if side < 0 else np.arange(i0, len(v))
            above = np.flatnonzero(rise[idx] > crit)
            if above.size:
                j, k = idx[above[0] - 1], idx[above[0]]
                limits.append(v[j] + (crit - rise[j]) / (rise[k] - rise[j]) * (v[k] - v[j]))
                censored.append(False)
            else:
                limits.append(v[idx[-1]])
                censored.append(True)
        rows.append(
            dict(
                zip(("subject_index", "model", "param", "group"), key),
                estimate=v[i0],
                lo=limits[0],
                hi=limits[1],
                lo_censored=censored[0],
                hi_censored=censored[1],
                se=(limits[1] - limits[0]) / (2 * z),
                n_points=len(v),
            )
        )
    return pd.DataFrame(rows)
