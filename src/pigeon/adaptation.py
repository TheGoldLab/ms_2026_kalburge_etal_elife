"""
Within-block adaptation curves and time constants (tau), and trial-to-trial structure of the bound.

The curves and group tau fits give panels D-F of Figure03_RRvsBound and
Figure03S02_RRvsBoundPD.

Pipeline
--------
1. ``compute_per_subject_curves_with_nulls`` — per-subject, per-block z-scored
   |bound| curve over the first ``max_trial`` trials (optionally smoothed),
   plus an optional bank of trial-order permutation nulls (same subject, same
   block, shuffled order; the figures use none).
2. ``fit_group_adaptation_tau`` — one ``A*exp(-t/tau)+C`` per block from all
   subjects' single trials (curves from step 1 with ``half_win=0, min_win=1``),
   with a subject bootstrap. Per-subject taus are not recoverable at the
   task's effect sizes (see its docstring), so no per-subject fits are made.
3. ``zscore_to_reference_block`` — alternative to step 1's per-block z-score:
   every block z-scored by the subject's mean and SD in one reference block,
   so between-block shifts stay visible (pass the result with ``zscore=False``).

Also ``get_sequential_bound_stats``: per-sequence trial-to-trial structure of
|bound| (regression of the change on the previous value, SD, lag-1
autocorrelation), and ``get_post_error_bound_effect``: the change in |bound|
after an error, controlling for the previous trial's |bound|; used by Figure 3
Supplement 2 and Figure 3 Supplement 1, respectively.
"""

import numpy as np
import pandas as pd
import scipy.stats
from scipy.optimize import curve_fit

from .data import get_good_trial_array


def _build_window_matrix(t_vals, trial_nums, half_win, min_win):
    """
    Precompute the trial-window averaging weights for one subject x block.
    These weights only depend on which raw trial numbers exist (t_vals), not on the
    bound values themselves, so the same matrix can be reused for the real curve and
    for every permutation of that subject's z values.
    """
    n_bins = len(trial_nums)
    W = np.zeros((n_bins, len(t_vals)))
    lvalid = np.zeros(n_bins, dtype=bool)
    for ti, t in enumerate(trial_nums):
        mask = (t_vals >= t - half_win) & (t_vals <= t + half_win)
        cnt = mask.sum()
        if cnt >= min_win:
            W[ti, mask] = 1.0 / cnt
            lvalid[ti] = True
    return W, lvalid


def _exp_decay(t, A, tau, C):
    return A * np.exp(-t / tau) + C


def _fit_pooled_exp(t, y, tau_max, tau_starts=(1.0, 5.0, 20.0, 100.0)):
    """Least-squares A*exp(-t/tau)+C on pooled points, best of several starting taus (or NaNs)."""
    late = y[t > np.median(t)]
    C0 = float(np.mean(late)) if late.size else float(np.mean(y))
    A0 = float(np.mean(y[t <= np.min(t) + 2]) - C0)
    best_sse, best = np.inf, np.full(3, np.nan)
    for tau0 in tau_starts:
        try:
            p, _ = curve_fit(
                _exp_decay,
                t,
                y,
                p0=[A0, min(tau0, tau_max), C0],
                bounds=([-np.inf, 0.5, -np.inf], [np.inf, tau_max, np.inf]),
                maxfev=5000,
            )
        except (RuntimeError, ValueError, np.linalg.LinAlgError):
            continue
        sse = float(np.sum((y - _exp_decay(t, *p)) ** 2))
        if sse < best_sse:
            best_sse, best = sse, p
    return best


def fit_group_adaptation_tau(trial_nums, curves, blocks, n_boot=1000, tau_max=400.0, ci=95.0, rng=None):
    """
    Fit one adaptation time constant per block to all subjects' single trials, with a subject bootstrap.

    Per-subject tau fits are not recoverable at this task's effect sizes (an
    initial offset of ~0.5-1 SD of the trial-to-trial spread, 40 trials): on
    synthetic data a fit to the ±3-trial smoothed curve returns tau near 5
    whatever the true value, a fit to single trials is wide and biased low, and
    either hits the 40-trial window for a quarter of subjects, whose exclusion
    then selects fast fits. Pooling the subjects' single trials and fitting
    ``A*exp(-t/tau) + C`` once per block avoids both the smoothing and the
    selection; the subject bootstrap gives its uncertainty.

    Parameters
    ----------
    trial_nums : (max_trial,) array
        Trial numbers (x-values) of ``curves``.
    curves : (n_subjects, max_trial, n_blocks) array
        Single-trial values per subject: compute_per_subject_curves_with_nulls with
        ``half_win=0, min_win=1`` (z-scored per subject x block by default). NaN =
        no trial at that trial number.
    blocks : list of int
        Block labels of the last axis of ``curves`` (index of the output).
    n_boot : int
        Subject-resampling bootstraps per block. Default 1000.
    tau_max : float
        Upper limit on tau (trials). Default 400 (10x a 40-trial window): a decay
        that slow is a straight line over the window, so a tau at the limit means
        "no curvature resolved", not a measurement.
    ci : float
        Width of the percentile bootstrap interval (%). Default 95.
    rng : np.random.Generator or None
        Generator for the bootstrap; default ``np.random.default_rng()``.

    Returns
    -------
    pd.DataFrame indexed by block, with columns
        ``n_subjects``, ``n_trials``  : subjects and single trials in the fit
        ``A``, ``tau``, ``C``          : the pooled fit (A = offset at t = 0 above the asymptote C)
        ``A_lo``, ``A_hi``, ``tau_lo``, ``tau_hi`` : percentile bootstrap interval
        ``tau_at_limit``              : fraction of bootstraps with tau at ``tau_max``
        ``n_boot_failed``             : bootstraps whose fit failed (left out of the interval)
    """
    rng = np.random.default_rng() if rng is None else rng
    t_grid = np.broadcast_to(np.asarray(trial_nums, float), curves.shape[:2])
    q = [(100 - ci) / 2, 100 - (100 - ci) / 2]
    rows = []
    for bi, block in enumerate(blocks):
        y_b = curves[:, :, bi]
        lhas = np.any(np.isfinite(y_b), axis=1)
        y_b, t_b = y_b[lhas], t_grid[lhas]
        lok = np.isfinite(y_b)
        A, tau, C = _fit_pooled_exp(t_b[lok], y_b[lok], tau_max)
        boots = np.full((n_boot, 3), np.nan)
        for kk in range(n_boot):
            idx = rng.integers(len(y_b), size=len(y_b))
            yb, tb = y_b[idx], t_b[idx]
            lb = np.isfinite(yb)
            boots[kk] = _fit_pooled_exp(tb[lb], yb[lb], tau_max)
        lgood = np.isfinite(boots[:, 1])
        A_lo, A_hi = np.percentile(boots[lgood, 0], q) if lgood.any() else (np.nan, np.nan)
        tau_lo, tau_hi = np.percentile(boots[lgood, 1], q) if lgood.any() else (np.nan, np.nan)
        rows.append(
            {
                "block": block,
                "n_subjects": int(lhas.sum()),
                "n_trials": int(lok.sum()),
                "A": A,
                "tau": tau,
                "C": C,
                "A_lo": A_lo,
                "A_hi": A_hi,
                "tau_lo": tau_lo,
                "tau_hi": tau_hi,
                "tau_at_limit": float(np.mean(boots[lgood, 1] >= tau_max - 1e-6)) if lgood.any() else np.nan,
                "n_boot_failed": int((~lgood).sum()),
            }
        )
    return pd.DataFrame(rows).set_index("block")


def compute_per_subject_curves_with_nulls(
    data_table,
    max_trial,
    blocks,
    half_win=3,
    min_win=3,
    n_perm=1000,
    seed=123,
    value_col="abs_bound",
    zscore=True,
    apply_quality_filter=True,
):
    """
    For every subject x block, computes the real smoothed z-scored bound curve plus
    a bank of permutation-null curves (trial order shuffled within that subject's own
    block, so each null preserves the subject's own noise level but has no time-locked
    structure). The same null bank is used downstream both for per-subject significance
    testing and for the group-level null band.

    Parameters
    ----------
    data_table : pd.DataFrame
        Output of get_data_table.
    max_trial : int
        Number of trial-number x-values to compute the curve over (1..max_trial).
    blocks : list of int
        Block indices to compute curves for.
    half_win : int
        Half-width (in trials) of the smoothing window. Default 3.
    min_win : int
        Minimum number of trials required within a smoothing window for that
        x-value to be valid (not NaN). Default 3.
    n_perm : int
        Number of trial-order permutation nulls per subject/block. Default 1000.
    seed : int
        Seed for the permutation RNG. Default 123.
    value_col : str
        Per-trial quantity to average. Default 'abs_bound'; e.g. a residual
        from the stopping model (``pigeon.stopping.get_bound_residuals``) or
        a guess probability. Trials with a non-finite value are skipped.
    zscore : bool
        z-score the values within each subject x block before smoothing
        (default). False keeps their units (e.g. a log ratio, whose
        steady-state value is already ~0).
    apply_quality_filter : bool
        If True (default), use only trials passing get_good_trial_array's
        standard filter (without its trial-number floor). False uses every
        trial with a finite value, e.g. for the predefined-bound task, whose
        bound is set rather than measured.

    Returns
    -------
    trial_nums  : (max_trial,) int array
    real_curves : (n_subjects, max_trial, n_blocks)
    perm_curves : (n_perm, n_subjects, max_trial, n_blocks)
    subjects    : list of subject indices
    """
    subjects = sorted(data_table["subject_index"].dropna().unique())
    trial_nums = np.arange(1, max_trial + 1)
    rng = np.random.default_rng(seed)

    real_curves = np.full((len(subjects), max_trial, len(blocks)), np.nan)
    perm_curves = np.full((n_perm, len(subjects), max_trial, len(blocks)), np.nan)

    for bi, block in enumerate(blocks):
        # Standard DT >= 2 quality filter (project default). min_trial_number
        # is intentionally left at None (not the standard >= 10 floor): trial_number
        # *is* the x-axis of the curve being fit here, so a floor of 10 would
        # remove the first 9 trials of every block and make it impossible to see
        # the early-trial settling dynamics this curve exists to characterize.
        if apply_quality_filter:
            lg = get_good_trial_array(data_table, min_trial_number=None, block_index=block)
        else:
            lg = data_table["block_index"] == block
        block_data = data_table[lg]

        for si, subj in enumerate(subjects):
            sd = block_data[block_data["subject_index"] == subj]
            sd = sd[np.isfinite(sd[value_col].to_numpy(float))]
            if sd.shape[0] < 2:
                continue
            if zscore:
                mu = sd[value_col].mean()
                sigma = sd[value_col].std()
                if sigma < 1e-10:
                    continue
                z = (sd[value_col].to_numpy(float) - mu) / sigma
            else:
                z = sd[value_col].to_numpy(float)
            t_vals = sd["trial_number"].values

            W, lvalid = _build_window_matrix(t_vals, trial_nums, half_win, min_win)

            curve = W @ z
            curve[~lvalid] = np.nan
            real_curves[si, :, bi] = curve

            z_tiled = np.broadcast_to(z, (n_perm, len(z))).copy()
            z_shuf = rng.permuted(z_tiled, axis=1)
            perm = z_shuf @ W.T
            perm[:, ~lvalid] = np.nan
            perm_curves[:, si, :, bi] = perm

    return trial_nums, real_curves, perm_curves, subjects


def get_sequential_bound_stats(
    data_table, group_cols=("subject_index", "block_index"), value_col="abs_bound", min_trials=20
):
    """
    Trial-to-trial structure of the bound within each sequence of trials.

    For each group (by default one subject's block), trials are ordered by
    ``trial_number`` and three statistics of the value sequence are computed:

    - ``delta_slope``: slope of the regression of the change from one trial to
      the next on the earlier trial's value (-1 = independent draws around a
      constant mean, i.e. pure regression to the mean; values above -1 mean
      the value carries over to the next trial);
    - ``sd``: standard deviation of the values (ddof = 1);
    - ``lag1_r``: Pearson correlation between consecutive values.

    Trial selection is the caller's job (pass only the trials to use, in any
    order); rows with a non-finite value are dropped, and groups with fewer
    than ``min_trials`` remaining trials get NaN statistics.

    Parameters
    ----------
    data_table : pd.DataFrame
        Trials with ``trial_number``, ``value_col`` and ``group_cols``.
    group_cols : sequence of str
        Columns defining one sequence (e.g. add ``'rep'`` for simulated
        repetitions).
    value_col : str
    min_trials : int

    Returns
    -------
    pd.DataFrame indexed by ``group_cols`` with ``n_trials``, ``delta_slope``,
    ``sd``, ``lag1_r``.
    """
    rows = {}
    for key, g in data_table.groupby(list(group_cols)):
        v = g.sort_values("trial_number")[value_col].to_numpy(float)
        v = v[np.isfinite(v)]
        stats = {"n_trials": len(v), "delta_slope": np.nan, "sd": np.nan, "lag1_r": np.nan}
        if len(v) >= min_trials and np.ptp(v[:-1]) > 0 and np.ptp(v[1:]) > 0:
            prev, nxt = v[:-1], v[1:]
            stats["delta_slope"] = scipy.stats.linregress(prev, nxt - prev).slope
            stats["sd"] = np.std(v, ddof=1)
            stats["lag1_r"] = np.corrcoef(prev, nxt)[0, 1]
        rows[key] = stats
    out = pd.DataFrame.from_dict(rows, orient="index")
    out.index = (
        pd.MultiIndex.from_tuples(out.index, names=list(group_cols))
        if len(group_cols) > 1
        else pd.Index(out.index, name=group_cols[0])
    )
    return out


def get_post_error_bound_effect(
    data_table, group_cols=("subject_index", "block_index"), value_col="abs_bound", min_post_error=3, min_trials=10
):
    """
    Relative change in the bound on the trial after an error.

    Within each group (by default one subject's block), trials are ordered by
    ``trial_number`` and the value is divided by the group's median, so effects
    are fractions of the subject's typical bound. For every trial n with a
    finite value whose immediately preceding trial (trial_number n - 1) is in
    the table, the least-squares regression

        value(n) / median = b0 + b_error * error(n-1) + b_prev * prev(n-1)

    is fit, where ``error`` = 1 - ``correct`` of the previous trial and ``prev``
    is the previous trial's relative value minus its group mean. When the
    previous trial has no finite value (e.g. a one-step guess, whose bound
    cannot be measured), ``prev`` is set to 0, i.e. the mean is imputed; the
    regressor is there so that carryover of the bound (errors are more common
    after low bounds) is not counted as a post-error effect.

    Pass every trial of each sequence (so that previous trials are found), with
    ``value_col`` set to NaN on trials that should not serve as trial n.

    Parameters
    ----------
    data_table : pd.DataFrame
        Trials with ``trial_number``, ``correct``, ``value_col`` and
        ``group_cols``.
    group_cols : sequence of str
        Columns defining one sequence (add ``'rep'`` for simulated repetitions).
    value_col : str
    min_post_error : int
        Groups with fewer usable post-error trials get NaN coefficients.
    min_trials : int
        Groups with fewer usable trials in all get NaN coefficients.

    Returns
    -------
    pd.DataFrame indexed by ``group_cols`` with ``n_trials``, ``n_post_error``,
    ``n_prev_imputed``, ``post_error_effect`` (b_error) and ``prev_coef``
    (b_prev).
    """
    rows = {}
    for key, g in data_table.groupby(list(group_cols)):
        g = g.sort_values("trial_number")
        v = g[value_col].to_numpy(float)
        v = v / np.nanmedian(v) if np.isfinite(v).any() else v
        tn = g["trial_number"].to_numpy()
        lprev = np.r_[False, np.diff(tn) == 1]
        prev_v = np.r_[np.nan, v[:-1]]
        prev_err = np.r_[np.nan, 1.0 - g["correct"].to_numpy(float)[:-1]]
        lu = lprev & np.isfinite(v) & np.isfinite(prev_err)
        prev_c = prev_v[lu] - np.nanmean(prev_v[lu]) if np.isfinite(prev_v[lu]).any() else prev_v[lu]
        limp = ~np.isfinite(prev_c)
        prev_c[limp] = 0.0
        err = prev_err[lu]
        stats = {
            "n_trials": int(lu.sum()),
            "n_post_error": int(err.sum()),
            "n_prev_imputed": int(limp.sum()),
            "post_error_effect": np.nan,
            "prev_coef": np.nan,
        }
        if (
            stats["n_trials"] >= min_trials
            and stats["n_post_error"] >= min_post_error
            and stats["n_post_error"] < stats["n_trials"]
        ):
            X = np.column_stack([np.ones(len(err)), err, prev_c])
            b = np.linalg.lstsq(X, v[lu], rcond=None)[0]
            stats["post_error_effect"], stats["prev_coef"] = b[1], b[2]
        rows[key] = stats
    out = pd.DataFrame.from_dict(rows, orient="index")
    out.index = (
        pd.MultiIndex.from_tuples(out.index, names=list(group_cols))
        if len(group_cols) > 1
        else pd.Index(out.index, name=group_cols[0])
    )
    return out


def zscore_to_reference_block(data_table, value_col, ref_block, lg=None):
    """
    z-score a per-trial value in every block by each subject's mean and SD in one reference block.

    Unlike the per-subject x block z-score of ``compute_per_subject_curves_with_nulls``,
    which removes each block's own mean and so hides any between-block shift,
    this keeps the blocks on a common scale: block-to-block changes appear as
    offsets in units of the subject's reference-block SD.

    Parameters
    ----------
    data_table : pd.DataFrame
        Trials with ``subject_index``, ``block_index`` and ``value_col``.
    value_col : str
        Per-trial value to z-score (e.g. a bound residual).
    ref_block : int
        ``block_index`` whose trials give each subject's mean and SD.
    lg : array of bool or None
        Trials used for the reference mean and SD (e.g. the standard quality
        filter). None uses every trial with a finite value.

    Returns
    -------
    pd.Series (index of data_table): (value - subject's reference mean) /
    subject's reference SD. NaN for subjects with fewer than two reference
    trials or zero reference SD, and wherever the value is not finite.
    """
    values = data_table[value_col].astype(float)
    lr = (data_table["block_index"] == ref_block) & np.isfinite(values)
    if lg is not None:
        lr &= np.asarray(lg, dtype=bool)
    ref = values[lr].groupby(data_table.loc[lr, "subject_index"]).agg(["mean", "std", "count"])
    ref = ref[(ref["count"] >= 2) & (ref["std"] > 1e-10)]
    mu = data_table["subject_index"].map(ref["mean"])
    sigma = data_table["subject_index"].map(ref["std"])
    return ((values - mu) / sigma).rename(f"{value_col}_z_ref")
