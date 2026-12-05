"""
Trial-level stopping model: variable, time-varying bound with sensory noise,
plus guesses, anticipations, and choice lapses.

Fits *when* a subject commits and *which* side they choose from the pigeon's
full on-screen path on every trial, instead of inferring one bound per trial
and filtering out the trials that don't fit (DT cutoffs). The model of
Figure 2 and its supplements and Figure 7, and the base of the change-point
model set (Figures 5 and 6); fits are made by the scripts in scripts/ (see the README).

Generative model (per trial)
----------------------------
Positions ``x_0 = 0, x_1, x_2, ...`` are the pigeon's on-screen positions (the
``steps`` column of ``get_data_table``; clamped at +/-WALL by the task). Each
position is shown for 200 ms (``UPDATE_INTERVAL`` in the task code).

1. **Anticipation.** With probability ``anticipation_rate`` the key is pressed
   during the trial's first frame (RT = 1), before anything shown could have
   been processed. The choice is random.
2. **Bound.** The bound at step j is ``b_j = m * theta(j)``. The trial's
   multiplier ``m`` is gamma-distributed with mean 1 and coefficient of
   variation ``bound_cv``. The time course ``theta(j)`` is
   ``bound_scale * h(j)``. Default ('knee' form): ``log h`` falls (or rises)
   linearly from ``log_h_start`` at step 1 to 0 at a free, continuous knee
   step, then changes by ``late_slope`` per step, so ``bound_scale`` is the
   mean bound at the knee (the paper's single bound measure). Alternative
   ('knots' form): ``log h`` piecewise linear in j through ``knots``
   (constant outside them) with ``h(anchor) = 1``, so ``bound_scale`` is the
   mean bound at the anchor step (default 6). ``h`` is shared by
   all of a subject's groups (``time_course='shared'``, the default), separate
   per group (``'per_group'``), flat (``'flat'``), or separate per value of
   another column (``time_course_col``, e.g. one shape per SNR while the
   other parameters stay per block). On change-point trials, positions
   j >= change_point use ``bound_scale_post`` (if fit), and optionally
   ``log theta`` changes by an extra ``slope_post`` per step from the change
   point on (``post_params`` 'slope'; 0 at the change point itself).
   Optionally (``post_params`` 'pre_slope') ``log theta`` also changes by
   ``slope_pre`` per step before the change point, anchored at it
   (``slope_pre * (j - change_point)`` for j < change_point), so an
   anticipatory tilt and the step at the change point
   (``bound_scale_post / bound_scale``) are fit together. With
   ``pre_slope_anchor='start'`` the tilt is ``slope_pre * (j - 1)`` instead:
   a function of elapsed steps only, as a subject who cannot know the
   coming change point must use (the change-point anchor makes the early
   bound depend on when the change will happen). With an integer
   ``pre_slope_anchor`` L the slope is a ramp over the last L steps before the
   change point only (``slope_pre * k`` at step change_point - L - 1 + k,
   k = 1..L; 0 earlier), so ``bound_scale`` is the bound before the ramp.
   Optionally (``post_params`` 'extra_late_slope') ``log theta`` changes by an
   extra ``extra_late_slope`` per step after the knee on every trial of the
   group: a group-specific collapse on elapsed time, the alternative to a ramp
   tied to the change point. Post-change parameters are free only for groups
   with change-point trials.
3. **Sensory noise.** The subject sees ``y_j = x_j + e_j`` with independent
   ``e_j ~ N(0, sensory_std^2)``, and commits at the first j >= 1 with
   ``|y_j| >= b_j``, choosing the side crossed. ``sensory_std = 0`` gives exact
   crossings of the on-screen position.
4. **Guess.** If the bound isn't crossed at step j, the subject commits anyway
   with probability ``guess_rate`` (regardless of the evidence), choosing the
   side of the perceived position ``y_j``. This includes step 0, the start frame
   (pigeon at center, so the choice is random; RT = NDT + 1).
   Optionally (``guess_time_course``) the guess rate varies over the trial:
   ``expit(logit(guess_rate) + log_g(j))``, with ``log_g`` piecewise linear
   through the same knots as ``log h`` and 0 at the anchor, so ``guess_rate``
   is the rate at the anchor step. This is the alternative to a collapsing
   bound for time-dependent stopping (e.g. more guessing early in the trial).
5. **Lapse.** With probability ``lapse_rate`` the choice is random instead.
6. **NDT.** The response comes NDT + 1 frames after the commit step,
   ``RT = k + NDT + 1`` (the ``DT = RT - NDT - 1`` convention of
   ``get_bounds``). Default support NDT in {1, 2, 3}: 200-400 / 400-600 /
   600-800 ms from the commit position appearing to the key press. Three-step
   delays are rare in the fits and neither improve nor worsen held-out prediction
   over {1, 2} (Figure02S01 and Methods); they are kept as a small slow tail, as
   the descriptive NDT of ``get_bounds`` already allows 1-3.

Likelihood
----------
Given m, steps are independent: with ``q_j = P(|y_j| < b_j)`` and up/down
crossing probabilities ``r_j^+ = P(y_j >= b_j)``, ``r_j^- = P(y_j <= -b_j)``, the
probability of no commit through step k is
``S_k = (1 - anticipation_rate) * prod_{j=1..k} q_j (1 - guess_rate_j)``, and
P(commit at k, right) = ``S_{k-1} [r_k^+ + guess_rate_k P(0 < y_k < b_k)]``
(left analogously): a guess happens only when the bound isn't crossed, so its
side is that of a perceived position inside the bound. The integral over m is restricted, per trial, to the
window where the integrand varies (see ``_trial_likelihood_padded``); outside
it the integrand is ~0 (bound crossed earlier) or constant (only guesses can
commit). Lapses mix the choice with 1/2; each trial's likelihood
averages over NDT.

**Wall-hit trials.** The task clamps the displayed position at +/-WALL while
the underlying walk continues, so once the pigeon reaches the wall (first step
w with |x_w| >= WALL) it sits at the edge until the walk turns back (in ~5% of
OL/MX wall trials it leaves the edge again before the key press). Wall trials
answered within the NDT window (RT <= w + WALL_WINDOW, i.e. w + 4) use the ordinary
likelihood. For a wall trial answered later than that, only the part of the
trial up to the wall is used: it contributes ``S_{w-1}`` (no commit before the
wall) times the choice probability at the wall, and the wait at the wall is
ignored. Such long waits fall outside the model: once the pigeon reaches the
wall nearly every bound in the fitted range is crossed, so the model predicts a
response within NDT steps. The exact probability of the late response,
sum over NDT d of p_d * S_{w+max(ndt_values)-d}, was a median 5-10x smaller
than ``S_{w-1}`` at the NDT {1, 2} fits (some ~0; summed over subjects about -520 OL
and -330 MX log-likelihood units), so using it would let these trials pull the
bound and its CV upward. With the NDT {1, 2} window (w + 3), censored trials
were 0.55% of OL and 1.1% of MX trials and ~0.1% of MXSC/RC trials; the
fit scripts log the counts for the current window. The window is fixed at the main model's NDT support
(``WALL_WINDOW``) rather than following ``ndt_values``, so every variant
(including one with a narrower NDT support) scores the same trials the same
way. It matters: moving the window from w + 3 to w + 4 changed the summed
log-likelihood by about 310 OL and 180 MX units at fixed parameters, so fits
with different windows cannot be compared.

Fitting
-------
``fit_stopping_model`` maximizes the penalized likelihood over all trials of
one subject with L-BFGS-B on transformed scales, run from several starting
knees (``KNEE_STARTS``) because the knee likelihood can have more than one
local minimum; the best is kept. By default ``bound_scale``,
``bound_cv``, ``guess_rate``, ``lapse_rate``, ``anticipation_rate`` (and any
``post_params``) are per group, and the bound's time-course shape,
``sensory_std`` and the NDT probabilities are shared by the subject's groups
(the split chosen by model comparison, Figure02S01); ``shared_params`` and
``time_course`` change that. A penalty on adjacent differences of ``log h``
(``smooth_penalty``; Gaussian prior SD ``1/sqrt(2 * smooth_penalty)`` on each
log change, 0.5 by default) keeps the time course near flat unless the data
say otherwise: with ~50-150 trials per block, an unpenalized per-block curve
trades an extreme early bound against a steep collapse.

Units: ``bound_scale`` and ``sensory_std`` are in position units on *raw*
positions (no bias correction; the likelihood accounts for overshoot).
"""

from __future__ import annotations

import functools

import numpy as np
import pandas as pd
import scipy.optimize
import scipy.special
import scipy.stats

from .data import WALL, get_bounds, get_data_table, get_good_trial_array
from .path_defaults import RAW_DATA_DIR

NDT_VALUES = (1, 2, 3)
# Steps after the first wall step within which a response uses the ordinary likelihood (see module docstring).
# Fixed by the main model's NDT support, not by a fit's ndt_values, so every variant scores the same trials.
WALL_WINDOW = max(NDT_VALUES) + 1
KNOTS = (1, 6, 16)
ANCHOR = 6  # knot where h = 1, so bound_scale is the mean bound there
GROUP_PARAMS = ("bound_scale", "bound_cv", "guess_rate", "lapse_rate", "anticipation_rate")
POST_PARAMS = ("bound_scale", "guess_rate")
POST_SLOPE = "slope"  # post_params entry for the extra post-change-point slope of log theta (``slope_post``)
PRE_SLOPE = "pre_slope"  # post_params entry for the pre-change-point slope of log theta (``slope_pre``)
# post_params entry for an extra per-group late slope after the knee, whole trial (``extra_late_slope``)
EXTRA_LATE_SLOPE = "extra_late_slope"
# Per-group parameters that exist only for groups with change-point trials (see _Layout).
_POST_ONLY = ("slope_post", "slope_pre", "extra_late_slope")
SHARED_PARAMS = ()  # default: every per-group parameter is separate per group
TIME_COURSES = ("flat", "shared", "per_group")
TIME_COURSE_FORMS = ("knots", "knee")
KNEE_PARAMS = ("log_h_start", "knee", "late_slope")
# Starting knees for the multi-start fit: the knee likelihood can have separate minima near 2 and 6-8
# steps, and a single start at 4 missed the better one by up to 10 log-likelihood units (MXSC profiles).
KNEE_STARTS = (2.0, 4.0, 7.0)

# Optimizer limits on the transformed scales.
_LOG_POS_LIMITS = (np.log(0.002), np.log(2.0))
_LOG_CV_LIMITS = (np.log(0.03), np.log(2.0))
_LOG_SENSORY_LIMITS = (np.log(1e-3), np.log(1.0))
_LOGIT_LIMITS = (-14.0, 8.5)
_NDT_LOGIT_LIMITS = (-10.0, 10.0)
_LOG_H_LIMITS = (-3.0, 3.0)
_LOG_G_LIMITS = (-6.0, 6.0)  # logit-scale shift of the guess rate
_KNEE_LIMITS = (1.5, 15.0)  # step of the knee (continuous); any knee in (1, 2] gives the same shape at whole steps
PRE_SLOPE_ANCHORS = ("change_point", "start")
_LATE_SLOPE_LIMITS = (-0.15, 0.15)  # change in log h per step after the knee
_MIN_LIK = 1e-300
_TINY = 1e-300


def _gamma_ppf(u, cv):
    """Quantiles of a mean-1 gamma with coefficient of variation cv (broadcastable)."""
    shape = 1.0 / np.asarray(cv, float) ** 2
    return scipy.stats.gamma.ppf(u, a=shape, scale=1.0 / shape)


@functools.cache
def _gauss_legendre_01(n_quad):
    """Gauss-Legendre nodes and weights on [0, 1] (cached: computing them is a costly eigenproblem)."""
    gl_x, gl_w = np.polynomial.legendre.leggauss(n_quad)
    return (gl_x + 1) / 2, gl_w / 2


def _log_h(log_h_knots, knots, num_steps):
    """(..., num_steps) log time course: piecewise linear in step through the knots."""
    j = np.arange(num_steps)
    log_h_knots = np.atleast_2d(log_h_knots)
    return np.stack([np.interp(j, knots, row) for row in log_h_knots])


def _knee_log_h(log_h_start, knee, late_slope, steps):
    """
    (n_shapes, len(steps)) log time course of the knee form.

    Linear in step from ``log_h_start`` at step 1 to 0 at ``knee``, then
    ``late_slope`` per step; steps before 1 take the step-1 value.
    """
    a, k, sl = (np.atleast_1d(np.asarray(v, float))[:, None] for v in (log_h_start, knee, late_slope))
    j = np.maximum(np.asarray(steps, float)[None, :], 1.0)
    return np.where(j < k, a * (k - j) / (k - 1.0), sl * (j - k))


def get_log_h(fits, steps, knots=KNOTS):
    """
    Fitted log bound time course, log h(j), for each row of a fit table.

    Handles both forms: the knee form (``log_h_start``, ``knee``,
    ``late_slope`` columns) and the knots form (``log_h_k<knot>`` columns;
    missing columns mean flat).

    Parameters
    ----------
    fits : pd.DataFrame or pd.Series
        Rows of fit_stopping_model(s) output.
    steps : array-like of int
    knots : sequence of int
        Knots of the knots form.

    Returns
    -------
    (n_rows, len(steps)) array.
    """
    f = fits.to_frame().T if isinstance(fits, pd.Series) else fits
    steps = np.asarray(steps, float)
    out = np.zeros((len(f), len(steps)))
    lk = np.isfinite(f["knee"].to_numpy(float)) if "knee" in f else np.zeros(len(f), bool)
    if lk.any():
        out[lk] = _knee_log_h(*(f.loc[lk, c].to_numpy(float) for c in KNEE_PARAMS), steps)
    if (~lk).any():
        lh = np.stack(
            [f[f"log_h_k{k}"].to_numpy(float) if f"log_h_k{k}" in f else np.zeros(len(f)) for k in knots], axis=1
        )[~lk]
        out[~lk] = np.stack([np.interp(steps, knots, np.nan_to_num(row)) for row in lh])
    return out


def _pre_cp_offsets(steps, cp, anchor="change_point"):
    """
    (n, len(steps)) multipliers of ``slope_pre`` in log theta.

    ``j - change_point`` (anchor 'change_point'), ``j - 1`` (anchor 'start'), or,
    for an integer anchor L, a ramp over the last L steps before the change point:
    0 up to step change_point - L - 1, then 1, 2, ..., L at steps
    change_point - L, ..., change_point - 1 (cut short when the change point is
    earlier than step L + 1). Nonzero only at steps before a trial's change point,
    and 0 on trials without one (cp <= 0).
    """
    is_ramp = isinstance(anchor, (int, np.integer)) and not isinstance(anchor, bool)
    if not is_ramp and anchor not in PRE_SLOPE_ANCHORS:
        raise ValueError(f"pre_slope_anchor must be one of {PRE_SLOPE_ANCHORS} or an int; got {anchor!r}.")
    if is_ramp and anchor < 1:
        raise ValueError(f"a ramp pre_slope_anchor must be >= 1 step; got {anchor}.")
    j = np.asarray(steps, float)[None, :]
    cp = np.asarray(cp, float)[:, None]
    if is_ramp:
        off = np.maximum(j - cp + anchor + 1, 0.0)
    else:
        off = j - cp if anchor == "change_point" else np.maximum(j - 1.0, 0.0)
    return np.where((cp > 0) & (j < cp), off, 0.0)


def _shift_logit(rate, shift):
    """expit(logit(rate) + shift), keeping rate = 0 at 0 (the guess-rate time course)."""
    with np.errstate(divide="ignore"):
        return scipy.special.expit(scipy.special.logit(rate) + shift)


COMMIT_SOURCES = ("guess", "lapse", "timing", "sensory noise", "measurement", "collapsing bound")


def get_commit_sources(sim_table):
    """
    Which model mechanism produced each simulated trial's commitment and choice.

    For trials simulated by simulate_stopping_trials and run through the
    real-data bound pipeline (infer_bounds_like_data), each trial gets the
    first matching source, in this order:

    1. ``'guess'``: the commit was a guess (including start-frame guesses) or
       an anticipation, not a bound crossing;
    2. ``'lapse'``: the choice was random (lapse);
    3. ``'timing'``: the pipeline placed the commit at the wrong step
       (inferred ``DT`` differs from the true ``commit_step``, i.e. the
       NDT assumed by get_bounds was not the one that occurred);
    4. ``'sensory noise'``: a bound commit triggered by the perceived position
       while the on-screen position had not reached the bound on that side
       (``true_crossed`` False);
    5. ``'measurement'``: the pigeon crossed zero between steps ``DT - 1``
       and ``DT``, so the midpoint used by get_bounds and
       get_crossing_diagnostics can fall on the other side from the position
       at the commit;
    6. ``'collapsing bound'``: none of the above. Applied to premature
       crossings, these are trials where the pigeon had been farther out at
       an earlier step, when the falling bound was still higher, than where
       the subject committed.

    Parameters
    ----------
    sim_table : pd.DataFrame
        Simulated trials with ``steps``, ``commit_type``, ``lapse``,
        ``true_crossed``, ``commit_step`` and the pipeline's ``DT``.

    Returns
    -------
    pd.Series of labels from COMMIT_SOURCES (index of sim_table).
    """
    t = sim_table

    def _zero_crossing(steps, dt):
        dt = int(dt) if np.isfinite(dt) else -1
        return 1 <= dt < len(steps) and np.sign(steps[dt - 1]) * np.sign(steps[dt]) < 0

    zero_cross = np.array([_zero_crossing(np.asarray(st, float), dt) for st, dt in zip(t["steps"], t["DT"])])
    src = np.select(
        [
            t["commit_type"].isin(["guess", "anticipation"]).to_numpy(),
            t["lapse"].to_numpy(bool),
            (t["DT"] != t["commit_step"]).to_numpy(),
            ~t["true_crossed"].to_numpy(bool),
            zero_cross,
        ],
        list(COMMIT_SOURCES[:5]),
        COMMIT_SOURCES[5],
    )
    return pd.Series(src, index=t.index, name="source")


def get_pivot_at_limit(fits, rtol=0.02):
    """
    Flag fits whose pivot bound sits at a fit limit (no evidence-based stopping).

    ``bound_scale`` is bounded to [0.002, 2.0] during fitting. At the upper
    limit the bound is never what triggers a commit (the subject responds
    essentially at random: high guess and lapse rates); at the lower limit
    any movement triggers one. Either way the pivot bound is not a bound
    estimate, and figures exclude these subject-blocks from statistics (with
    counts reported).

    Parameters
    ----------
    fits : pd.DataFrame
        Output of fit_stopping_models (``bound_scale`` column).
    rtol : float
        Relative distance from a limit that counts as at the limit.

    Returns
    -------
    pd.Series of bool (index of fits); NaN pivot bounds are False.
    """
    lo, hi = np.exp(_LOG_POS_LIMITS)
    b = fits["bound_scale"]
    return (b <= lo * (1 + rtol)) | (b >= hi * (1 - rtol))


# The pigeon cannot pass the screen edge, so a pivot bound above it is reached only by sensory noise or not at all.
PIVOT_EDGE_MAX = WALL
# A pivot bound above the screen edge is an edge fit only if most of the block's commits were guesses (see get_guess_share).
MAX_GUESS_SHARE = 0.5


def get_guess_share(data_table, fits, group_col="condition", **kwargs):
    """
    Share of each subject-group's commits that the fitted model attributes to guesses.

    The mean over the group's trials of get_commit_type_probabilities's ``p_guess``
    (guesses, start-frame guesses and anticipations, as opposed to bound crossings).
    Wall-censored trials (answered after the pigeon reached the screen edge) count as
    bound commits: they are what a bound beyond the edge produces.

    Parameters
    ----------
    data_table : pd.DataFrame
        The trials the model was fit to (``subject_index``, ``group_col``, ``steps``,
        ``choice``).
    fits : pd.DataFrame
        Output of fit_stopping_models with the same grouping.
    group_col : str
    **kwargs
        Passed to get_commit_type_probabilities.

    Returns
    -------
    pd.Series ``guess_share`` indexed by (subject_index, group); subjects without a
    fit are left out.
    """
    pg = get_commit_type_probabilities(data_table, fits, group_col=group_col, **kwargs)
    l_fit = data_table["subject_index"].isin(fits["subject_index"])
    d = data_table.loc[l_fit, ["subject_index", group_col]].assign(guess_share=pg[l_fit].fillna(0.0))
    return d.groupby(["subject_index", group_col])["guess_share"].mean().rename_axis(["subject_index", "group"])


def get_pivot_edge_fit(fits, edge_max=PIVOT_EDGE_MAX, rtol=0.02, max_guess_share=MAX_GUESS_SHARE):
    """
    Flag edge fits: subject-blocks whose choices do not come from bound crossings.

    Two cases. (1) The pivot bound sits at a fit limit (get_pivot_at_limit): the bound
    is not identified. (2) The pivot bound is above the screen edge (``edge_max``) and most
    of the block's commits were guesses (``guess_share`` > ``max_guess_share``; see
    get_guess_share), so the subject responded without waiting for the bound. A
    pivot bound above the edge whose commits are mostly bound crossings is NOT an edge
    fit: the subject waited for the evidence, and the screen edge cut the bound off
    (responses often come when the pigeon reaches the edge); its pivot bound is a
    censored value. Figures draw edge fits at the panel edge and leave them out of
    statistics (with counts reported). One rule for Figures 2-4 and 7A-C (penalty
    blocks); the change-point figures (5, 6, 7D-G) exclude no fits.

    Parameters
    ----------
    fits : pd.DataFrame
        Output of fit_stopping_models (``bound_scale``), with a ``guess_share``
        column (scripts/add_guess_share.py) wherever a pivot bound is above ``edge_max``
        and below the upper fit limit.
    edge_max : float
        Screen edge (default WALL).
    rtol : float
        Passed to get_pivot_at_limit.
    max_guess_share : float
        Above the edge, an edge fit has a guess share above this.

    Returns
    -------
    pd.Series of bool (index of fits); NaN pivot bounds are False.
    """
    l_limit = get_pivot_at_limit(fits, rtol=rtol)
    l_above = (fits["bound_scale"] > edge_max) & ~l_limit
    if l_above.any():
        if "guess_share" not in fits or fits.loc[l_above, "guess_share"].isna().any():
            raise ValueError(
                "pivot bounds above the screen edge need a guess_share column (run scripts/add_guess_share.py)."
            )
        l_above &= fits["guess_share"] > max_guess_share
    return l_limit | l_above


def bound_time_course(fit_row, steps, knots=KNOTS, post=False):
    """
    Mean bound at each step for one fitted group.

    Parameters
    ----------
    fit_row : mapping
        A row of fit_stopping_model's ``params`` table (or fit_stopping_models'
        output), with ``bound_scale`` and the time-course entries (see get_log_h).
    steps : array-like of int
        Steps at which to evaluate theta(j).
    knots : sequence of int
    post : bool
        Use ``bound_scale_post`` instead of ``bound_scale``.

    Returns
    -------
    np.ndarray of mean bounds (position units).
    """
    scale = fit_row["bound_scale_post" if post else "bound_scale"]
    return scale * np.exp(get_log_h(pd.Series(fit_row), steps, knots)[0])


def _pad_steps(steps_list):
    """Stack variable-length position sequences into an (n, max_len) NaN-padded array."""
    lens = np.array([np.sum(np.isfinite(np.asarray(s, float))) for s in steps_list])
    x = np.full((len(steps_list), int(lens.max())), np.nan)
    for tt, s in enumerate(steps_list):
        s = np.asarray(s, float)
        s = s[np.isfinite(s)]
        x[tt, : len(s)] = s
    return x, lens


def get_wall_censored(data_table, wall=WALL):
    """
    Trials the likelihood censors at the wall: the pigeon reached the screen edge and the key press came more than
    WALL_WINDOW steps later (see the module docstring).

    Parameters
    ----------
    data_table : pd.DataFrame
        Trials with ``steps`` (on-screen positions).
    wall : float

    Returns
    -------
    pd.Series of bool (index of data_table).
    """
    x, lens = _pad_steps(list(data_table["steps"]))
    at_wall = np.abs(np.nan_to_num(x)) >= wall - 1e-9
    wall_step = np.where(at_wall.any(axis=1), at_wall.argmax(axis=1), x.shape[1])
    return pd.Series(lens > wall_step + WALL_WINDOW, index=data_table.index, name="wall_censored")


def _trial_likelihood(
    x,
    lens,
    choice_pm,
    group_idx,
    post_mask,
    p,
    knots,
    ndt_values,
    ndt_probs,
    n_quad=24,
    wall=WALL,
    n_buckets=4,
    return_parts=False,
    shape_idx=None,
    pre_slope_anchor="change_point",
):
    """
    Per-trial likelihood, computed in length buckets.

    Trials range from 1 to ~50 steps, so a single NaN-padded (n, L, n_quad)
    array is mostly padding; sorting trials by length and padding each bucket
    only to its own maximum gives the same result much faster. With
    ``return_parts``, also returns the parts of each likelihood from guesses
    and from wall censoring (see _trial_likelihood_padded). ``pre_slope_anchor``
    sets the form of the pre-change-point slope (see _pre_cp_offsets).
    """
    # Steps to the change point come from the full-width mask: a bucket of trials that all end before
    # the change point has no post positions left after slicing, so it can't recover the change point.
    has_cp = post_mask.any(axis=1)
    cp_idx = np.where(has_cp, post_mask.argmax(axis=1), 0)
    steps_to_cp = _pre_cp_offsets(np.arange(post_mask.shape[1]), np.where(has_cp, cp_idx, 0), pre_slope_anchor)
    order = np.argsort(lens, kind="stable")
    out = np.empty((3, len(lens)))
    for idx in np.array_split(order, min(n_buckets, len(order))):
        if idx.size == 0:
            continue
        L = int(lens[idx].max())
        out[:, idx] = _trial_likelihood_padded(
            x[idx, :L],
            lens[idx],
            choice_pm[idx],
            group_idx[idx],
            post_mask[idx, :L],
            p,
            knots,
            ndt_values,
            ndt_probs,
            n_quad=n_quad,
            wall=wall,
            return_parts=True,
            shape_idx=None if shape_idx is None else shape_idx[idx],
            steps_to_cp=steps_to_cp[idx, :L],
        )
    return out if return_parts else out[0]


def _trial_likelihood_padded(
    x,
    lens,
    choice_pm,
    group_idx,
    post_mask,
    p,
    knots,
    ndt_values,
    ndt_probs,
    n_quad=24,
    wall=WALL,
    return_parts=False,
    shape_idx=None,
    steps_to_cp=None,
):
    """
    Per-trial likelihood of (RT, choice) under the stopping model.

    Parameters
    ----------
    x : (n, L) array
        On-screen positions, NaN-padded; ``x[:, 0] = 0``.
    lens : (n,) int array
        Number of recorded positions per trial (= RT).
    choice_pm : (n,) array
        Choices coded -1 (left) / +1 (right).
    group_idx : (n,) int array
        Index into the per-group parameter arrays.
    post_mask : (n, L) bool array
        True for positions governed by the post-change-point parameters.
    p : dict
        Natural-scale parameters: per-group arrays for GROUP_PARAMS and
        ``<name>_post`` for POST_PARAMS, ``log_h`` of shape (n_shapes, len(knots))
        with n_shapes 1 or n_groups, scalar ``sensory_std``.
    knots, ndt_values, ndt_probs, n_quad, wall
        See module docstring.
    shape_idx : (n,) int array or None
        Index into the time-course shapes per trial (fit_stopping_model's
        ``time_course_col``); None = shape per group if there are several,
        else the single shape.
    steps_to_cp : (n, L) array or None
        Multipliers of ``slope_pre`` (see _pre_cp_offsets): nonzero only at
        positions before a trial's change point; needed only for ``slope_pre``.

    Returns
    -------
    (n,) array of likelihoods; with ``return_parts``, a (3, n) array of the
    likelihood, its part from guess commits (including start-frame guesses
    and anticipations), and its part from wall-censored trials (commit type
    unknown).

    Notes
    -----
    The integral over the bound multiplier m is split per trial (and per
    target step k). Below ``a = max_{j<k} (|x_j| - 5 sd) / theta_j`` the bound
    was almost surely crossed earlier, so the integrand is ~0. Above
    ``c = max_{j<=k} (|x_j| + 5 sd) / theta_j`` the bound was almost surely
    never reached, so only guesses commit and the integrand is constant (closed
    form). Only [a, c] needs quadrature: ``n_quad`` Gauss-Legendre nodes in the
    gamma CDF scale (24 nodes: within ~0.15 log-likelihood units of a 128-node
    reference over 1500 trials at any sensory_std). With sd = 0 this is exact. (Fixed nodes over the whole
    distribution truncate its upper tail and give near-zero likelihood to
    trials where the pigeon wandered far before committing.)
    """
    n, L = x.shape
    xx = np.nan_to_num(x, nan=0.0)
    ax = np.abs(xx)
    sig = float(p["sensory_std"])
    rows = np.arange(n)

    if "knee" in p:
        log_h = _knee_log_h(p["log_h_start"], p["knee"], p["late_slope"], np.arange(L))
    else:
        log_h = _log_h(p["log_h"], knots, L)
    if shape_idx is None:
        shape_idx = group_idx if log_h.shape[0] > 1 else np.zeros(n, int)
    scale = np.where(
        post_mask,
        np.asarray(p["bound_scale_post"])[group_idx][:, None],
        np.asarray(p["bound_scale"])[group_idx][:, None],
    )
    theta = scale * np.exp(log_h[shape_idx])  # (n, L)
    if "slope_post" in p and np.any(np.asarray(p["slope_post"]) != 0):
        steps_since_cp = np.maximum(np.cumsum(post_mask, axis=1) - 1, 0)  # j - change_point on post positions
        theta = theta * np.exp(np.asarray(p["slope_post"])[group_idx][:, None] * steps_since_cp)
    if "slope_pre" in p and np.any(np.asarray(p["slope_pre"]) != 0):
        if steps_to_cp is None:
            raise ValueError("slope_pre needs steps_to_cp (see _pre_cp_offsets).")
        theta = theta * np.exp(np.asarray(p["slope_pre"])[group_idx][:, None] * steps_to_cp)
    if "extra_late_slope" in p and np.any(np.asarray(p["extra_late_slope"]) != 0):
        knee = np.asarray(p["knee"], float)[shape_idx][:, None]
        theta = theta * np.exp(
            np.asarray(p["extra_late_slope"])[group_idx][:, None] * np.maximum(np.arange(L) - knee, 0.0)
        )
    kappa = (1.0 / np.asarray(p["bound_cv"], float) ** 2)[group_idx]  # gamma shape, mean 1

    gr = np.where(
        post_mask, np.asarray(p["guess_rate_post"])[group_idx][:, None], np.asarray(p["guess_rate"])[group_idx][:, None]
    )
    log_g = _log_h(p.get("log_g", np.zeros((1, len(knots)))), knots, L)
    if np.any(log_g != 0):
        gshape_idx = group_idx if log_g.shape[0] > 1 else np.zeros(n, int)
        gr = _shift_logit(gr, log_g[gshape_idx])
    lapse = np.asarray(p["lapse_rate"])[group_idx]
    antic = np.asarray(p["anticipation_rate"])[group_idx]
    log_guess_surv = np.log1p(-antic)[:, None] + np.cumsum(np.log1p(-gr), axis=1)  # no guess through k
    if sig > 0:
        p_right = scipy.special.ndtr(xx / sig)
        lo, hi = (ax - 5 * sig) / theta, (ax + 5 * sig) / theta
    else:
        p_right = np.where(xx > 0, 1.0, np.where(xx < 0, 0.0, 0.5))
        lo = hi = ax / theta
    lo[:, 0] = hi[:, 0] = 0.0
    run_lo = np.maximum.accumulate(np.maximum(lo, 0.0), axis=1)
    run_hi = np.maximum.accumulate(hi, axis=1)
    nodes, weights = _gauss_legendre_01(n_quad)

    def integrate(k, commit):
        """Integral over m of S_{k-1} (survive) or S_{k-1} * commit-at-k terms (right, left)."""
        a = run_lo[rows, k - 1]
        c = run_hi[rows, k] if commit else run_hi[rows, k - 1]
        c = np.maximum(c, a)
        # Mean-1 gamma (shape kappa, scale 1/kappa) CDF and quantiles, called directly: the scipy.stats
        # wrappers' argument checks cost more than the functions on these small per-call arrays.
        ua = scipy.special.gammainc(kappa, kappa * a)
        uc = scipy.special.gammainc(kappa, kappa * c)
        u = ua[:, None] + (uc - ua)[:, None] * nodes[None, :]
        m = scipy.special.gammaincinv(kappa[:, None], u) / kappa[:, None]  # (n, Q)
        kmax = int(k.max())
        b = theta[:, : kmax + 1, None] * m[:, None, :]  # (n, kmax+1, Q)
        xb = xx[:, : kmax + 1, None]
        if sig > 0:
            up = scipy.special.ndtr((xb - b) / sig)
            dn = scipy.special.ndtr((-b - xb) / sig)
        else:
            up = (xb >= b).astype(float)
            dn = (xb <= -b).astype(float)
        up[:, 0, :] = dn[:, 0, :] = 0.0
        q = np.clip(1.0 - up - dn, 0.0, 1.0)
        log_q = np.cumsum(np.log(np.maximum(q, _TINY)), axis=1)
        s_prev_guess = np.exp(log_guess_surv[rows, k - 1])
        s_prev = s_prev_guess[:, None] * np.exp(log_q[rows, k - 1, :])  # (n, Q)
        width = uc - ua
        if not commit:
            return width * (s_prev @ weights) + (1 - uc) * s_prev_guess
        g_k = gr[rows, k][:, None]
        pr_k = p_right[rows, k][:, None]
        up_k, dn_k = up[rows, k, :], dn[rows, k, :]
        # A guess at k happens only if the bound wasn't crossed there, so its side is that of a
        # perceived position inside the bound: P(0 < y < b) = P(y > 0) - P(y >= b), and likewise left.
        in_r = np.clip(pr_k - up_k, 0.0, None)
        in_l = np.clip(1 - pr_k - dn_k, 0.0, None)
        pr_b = width * ((s_prev * up_k) @ weights)
        pl_b = width * ((s_prev * dn_k) @ weights)
        pr_g = width * ((s_prev * g_k * in_r) @ weights) + (1 - uc) * s_prev_guess * g_k[:, 0] * pr_k[:, 0]
        pl_g = width * ((s_prev * g_k * in_l) @ weights) + (1 - uc) * s_prev_guess * g_k[:, 0] * (1 - pr_k[:, 0])
        return pr_b + pr_g, pl_b + pl_g, pr_g, pl_g

    at_wall = ax >= wall - 1e-9
    wall_step = np.where(at_wall.any(axis=1), at_wall.argmax(axis=1), L)
    lw = lens > wall_step + WALL_WINDOW

    lik = np.zeros(n)
    if lw.any():
        w = np.where(lw, wall_step, 1)
        s_wall = integrate(w, commit=False)
        same = np.sign(xx[rows, np.minimum(w, L - 1)]) == choice_pm
        lik[lw] = (s_wall * np.where(same, 1 - lapse / 2, lapse / 2))[lw]

    lik_wall = lik.copy()
    lant = lens == 1  # first-frame press: anticipation only
    lik[lant] = antic[lant] * 0.5
    lik_guess = np.where(lant, lik, 0.0)
    for ndt, p_ndt in zip(ndt_values, ndt_probs):
        k = lens - ndt - 1
        term = np.zeros(n)
        term_g = np.zeros(n)
        l0 = ~lw & ~lant & (k == 0)  # guess on the start frame (no evidence)
        term[l0] = term_g[l0] = (1 - antic[l0]) * gr[l0, 0] * 0.5
        lk = ~lw & ~lant & (k >= 1)  # k < 0 is impossible for this NDT
        if lk.any():
            kk = np.where(lk, k, 1)
            pr, pl, pr_g, pl_g = integrate(kk, commit=True)
            p_c = np.where(choice_pm > 0, pr, pl)
            term[lk] = ((1 - lapse) * p_c + lapse / 2 * (pr + pl))[lk]
            p_cg = np.where(choice_pm > 0, pr_g, pl_g)
            term_g[lk] = ((1 - lapse) * p_cg + lapse / 2 * (pr_g + pl_g))[lk]
        lik += p_ndt * np.maximum(term, 0.0)
        lik_guess += p_ndt * np.maximum(term_g, 0.0)
    if return_parts:
        return np.stack([lik, lik_guess, lik_wall])
    return lik


class _Layout:
    """Bookkeeping between the transformed parameter vector and named parameters."""

    def __init__(
        self,
        n_groups,
        post_params,
        n_ndt,
        time_course,
        n_knots,
        fixed,
        shared_params=(),
        anchor_idx=0,
        guess_time_course="flat",
        time_course_form="knots",
        n_tc_groups=None,
        post_groups=None,
    ):
        self.n_groups, self.n_ndt, self.time_course = n_groups, n_ndt, time_course
        self.knee = time_course_form == "knee" and time_course != "flat"
        self.post_params = tuple(q for q in POST_PARAMS if q in post_params)
        self.post_slope = POST_SLOPE in post_params
        self.pre_slope = PRE_SLOPE in post_params
        self.extra_late_slope = EXTRA_LATE_SLOPE in post_params
        if self.extra_late_slope and not self.knee:
            raise ValueError("extra_late_slope needs the knee time-course form.")
        # Post-change parameters are free only for groups with change-point trials; elsewhere they would
        # not touch the likelihood (they report NaN), so they would only slow the fit and inflate n_params.
        self.post_idx = np.arange(n_groups) if post_groups is None else np.flatnonzero(post_groups)
        n_post = len(self.post_idx)
        self.fixed = dict(fixed or {})
        if "ndt_probs" in self.fixed:
            # Fixed NDT probabilities are held as fixed logits relative to the first NDT value.
            pr = np.asarray(self.fixed.pop("ndt_probs"), float)
            if len(pr) != n_ndt:
                raise ValueError(f"fixed ndt_probs needs {n_ndt} values; got {len(pr)}.")
            self.fixed["ndt_logits"] = np.log(np.maximum(pr[1:], 1e-12)) - np.log(max(pr[0], 1e-12))
        self.shared = tuple(q for q in GROUP_PARAMS if q in shared_params)
        self.n_shapes = {"flat": 0, "shared": 1, "per_group": n_groups}[time_course]
        if n_tc_groups is not None:
            self.n_shapes = n_tc_groups
        self.n_gshapes = {"flat": 0, "shared": 1, "per_group": n_groups}[guess_time_course]
        self.n_free_h = n_knots - 1
        self.anchor_idx = anchor_idx
        spec = []  # (name, size, limits)
        G = n_groups
        size = lambda name: 1 if name in self.shared else G
        spec += [
            ("bound_scale", size("bound_scale"), _LOG_POS_LIMITS),
            ("bound_cv", size("bound_cv"), _LOG_CV_LIMITS),
            ("guess_rate", size("guess_rate"), _LOGIT_LIMITS),
            ("lapse_rate", size("lapse_rate"), _LOGIT_LIMITS),
            ("anticipation_rate", size("anticipation_rate"), _LOGIT_LIMITS),
        ]
        for name in self.post_params:
            spec.append((f"{name}_post", n_post, _LOGIT_LIMITS if name == "guess_rate" else _LOG_POS_LIMITS))
        if self.post_slope:
            spec.append(("slope_post", n_post, _LATE_SLOPE_LIMITS))
        if self.pre_slope:
            spec.append(("slope_pre", n_post, _LATE_SLOPE_LIMITS))
        if self.extra_late_slope:
            spec.append(("extra_late_slope", n_post, _LATE_SLOPE_LIMITS))
        spec.append(("sensory_std", 1, _LOG_SENSORY_LIMITS))
        spec.append(("ndt_logits", n_ndt - 1, _NDT_LOGIT_LIMITS))
        if self.knee:
            spec += [
                ("log_h_start", self.n_shapes, _LOG_H_LIMITS),
                ("knee", self.n_shapes, _KNEE_LIMITS),
                ("late_slope", self.n_shapes, _LATE_SLOPE_LIMITS),
            ]
        else:
            spec.append(("log_h", self.n_shapes * self.n_free_h, _LOG_H_LIMITS))
        spec.append(("log_g", self.n_gshapes * self.n_free_h, _LOG_G_LIMITS))
        self.spec = [s for s in spec if s[0] not in self.fixed and s[1] > 0]

    def limits(self):
        return [lim for _, size, lim in self.spec for _ in range(size)]

    def is_post(self, name):
        """Whether ``name`` is a per-group parameter that exists only for groups with change-point trials."""
        return name.endswith("_post") or name in _POST_ONLY

    def pack(self, start):
        """Transformed-scale vector from per-name starting values (per-group entries of length n_groups)."""
        return np.concatenate(
            [
                np.asarray(start[name])[self.post_idx] if self.is_post(name) else start[name][:size]
                for name, size, _ in self.spec
            ]
        )

    def index_of(self, name, group):
        """Position of free parameter ``name`` for group index ``group`` in the transformed vector."""
        i = 0
        for n, size, _ in self.spec:
            if n == name:
                if self.is_post(n):
                    hit = np.flatnonzero(self.post_idx == group)
                    if not hit.size:
                        raise ValueError(f"{name} is not free for group {group} (no change-point trials).")
                    return i + int(hit[0])
                return i + (0 if size == 1 else group)
            i += size
        raise ValueError(f"{name} is not a free parameter of this model.")

    def owners(self, per_group_shapes):
        """Group each free parameter belongs to (-1: it affects every group's trials)."""
        owner = []
        for name, size, _ in self.spec:
            if self.is_post(name):
                owner += list(self.post_idx)
            elif size == self.n_groups and (name in GROUP_PARAMS or (name in KNEE_PARAMS and per_group_shapes)):
                owner += list(range(self.n_groups))
            elif (name == "log_h" and per_group_shapes and self.n_shapes == self.n_groups) or (
                name == "log_g" and self.n_gshapes == self.n_groups
            ):
                owner += list(np.repeat(np.arange(self.n_groups), self.n_free_h))
            else:
                owner += [-1] * size
        return np.array(owner)

    def unpack(self, theta):
        out, i = {}, 0
        for name, size, _ in self.spec:
            out[name] = theta[i : i + size]
            i += size
        p = {}
        for name in GROUP_PARAMS + tuple(f"{q}_post" for q in self.post_params):
            if name in self.fixed:
                p[name] = np.broadcast_to(np.asarray(self.fixed[name], float), (self.n_groups,))
                continue
            to_natural = scipy.special.expit if name.startswith(("guess", "lapse", "anticipation")) else np.exp
            if self.is_post(name):
                # Groups without change-point trials keep the pre value (never used by the likelihood).
                p[name] = np.array(p[name.removesuffix("_post")], float)
                p[name][self.post_idx] = to_natural(out[name])
            else:
                p[name] = np.broadcast_to(to_natural(out[name]), (self.n_groups,))
        for name in POST_PARAMS:
            p.setdefault(f"{name}_post", p[name])
        for name in _POST_ONLY:
            p[name] = np.zeros(self.n_groups)
            if name in out:
                p[name][self.post_idx] = out[name]
        p["sensory_std"] = (
            float(self.fixed["sensory_std"]) if "sensory_std" in self.fixed else float(np.exp(out["sensory_std"][0]))
        )
        logits = np.r_[
            0.0, self.fixed["ndt_logits"] if "ndt_logits" in self.fixed else out.get("ndt_logits", np.zeros(0))
        ]
        p["ndt_probs"] = np.exp(logits - scipy.special.logsumexp(logits))
        free_h = (
            out.get("log_h", np.zeros(0)).reshape(max(self.n_shapes, 1), -1)
            if self.n_shapes and not self.knee
            else np.zeros((1, self.n_free_h))
        )
        p["log_h"] = np.insert(free_h, self.anchor_idx, 0.0, axis=1)
        if self.knee:
            for name in KNEE_PARAMS:
                p[name] = (
                    np.broadcast_to(np.asarray(self.fixed[name], float), (self.n_shapes,))
                    if name in self.fixed
                    else np.asarray(out[name], float)
                )
        free_g = (
            out.get("log_g", np.zeros(0)).reshape(max(self.n_gshapes, 1), -1)
            if self.n_gshapes
            else np.zeros((1, self.n_free_h))
        )
        p["log_g"] = np.insert(free_g, self.anchor_idx, 0.0, axis=1)
        return p


def _prepare(data_table, group_col):
    """Arrays the likelihood needs, from a get_data_table-style DataFrame."""
    x, lens = _pad_steps(list(data_table["steps"]))
    choice_pm = data_table["choice"].to_numpy(float) * 2 - 1
    groups = np.asarray(data_table[group_col]) if group_col is not None else np.zeros(len(data_table))
    group_values, group_idx = np.unique(groups, return_inverse=True)
    cp = (
        data_table["change_point"].fillna(0).to_numpy(float)
        if "change_point" in data_table
        else np.zeros(len(data_table))
    )
    # Wide enough to hold every change point, so it can be recovered for trials that end before it.
    width = max(x.shape[1], int(cp.max()) + 1)
    post_mask = (cp[:, None] > 0) & (np.arange(width)[None, :] >= cp[:, None])
    return x, lens, choice_pm, group_values, group_idx, post_mask


def _start_from_fit(fit_rows, group_values, tc_values, knots, anchor_idx, ndt_values=None):
    """
    Transformed-scale starting values (fit_stopping_model's ``start`` entries) from one subject's earlier fit rows.

    Per-group values follow ``group_values``; shapes follow ``tc_values`` when the
    earlier fit has one row per (group, time-course value); an earlier fit with one
    shared shape starts every time-course value at that shape, else its groups' shapes
    are used. NDT values of ``ndt_values`` that the earlier fit lacks start at a
    negligible probability (the lower limit of their logit), so a fit with a wider NDT
    support starts at the earlier fit's likelihood. Entries the earlier fit lacks are
    left out, so the caller's defaults stand.
    """
    f = fit_rows.drop_duplicates("group").set_index("group").reindex(group_values)
    if f["bound_scale"].isna().any():
        raise ValueError("start_fit has no fitted parameters for some groups.")
    to_theta = {
        "bound_scale": np.log,
        "bound_cv": np.log,
        "guess_rate": scipy.special.logit,
        "lapse_rate": scipy.special.logit,
        "anticipation_rate": scipy.special.logit,
    }
    start = {name: fn(f[name].to_numpy(float)) for name, fn in to_theta.items()}
    for name in POST_PARAMS:
        post = f[f"{name}_post"].fillna(f[name]) if f"{name}_post" in f else f[name]
        start[f"{name}_post"] = to_theta[name](post.to_numpy(float))
    for name in _POST_ONLY:
        if name in f:
            start[name] = np.nan_to_num(f[name].to_numpy(float))
    # A no-noise fit has sensory_std = 0; the caller clips its log to the lower limit.
    start["sensory_std"] = np.log(np.maximum(f["sensory_std"].to_numpy(float)[:1], 1e-300))
    ndt_cols = sorted((c for c in f.columns if c.startswith("ndt_p")), key=lambda c: int(c[5:]))
    if ndt_values is None:
        ndt_values = [int(c[5:]) for c in ndt_cols]
    ndt_p = np.array([f[f"ndt_p{v}"].iloc[0] if f"ndt_p{v}" in f else 0.0 for v in ndt_values], float)
    if ndt_p[0] <= 0:
        raise ValueError("start_fit has no probability on the first NDT value.")
    # Missing (or zero) NDT values get the lowest logit the fit allows; the caller clips to the limits.
    start["ndt_logits"] = np.log(np.maximum(ndt_p[1:], 1e-300)) - np.log(ndt_p[0])
    if tc_values is not None and "time_course_group" in fit_rows:
        shapes = fit_rows.drop_duplicates("time_course_group").set_index("time_course_group").reindex(tc_values)
    elif (
        tc_values is not None and all(c in f for c in KNEE_PARAMS) and len(f[list(KNEE_PARAMS)].drop_duplicates()) == 1
    ):
        shapes = f.iloc[[0] * len(tc_values)]
    else:
        shapes = f
    if all(c in shapes for c in KNEE_PARAMS) and shapes["knee"].notna().all():
        start.update({name: shapes[name].to_numpy(float) for name in KNEE_PARAMS})
    # Guess-rate shapes are per group (or shared), never per time-course value.
    for prefix, name, rows in (("log_h_k", "log_h", shapes), ("log_g_k", "log_g", f)):
        cols = [f"{prefix}{k}" for k in knots]
        if all(c in rows for c in cols) and rows[cols].notna().all().all():
            start[name] = np.delete(rows[cols].to_numpy(float), anchor_idx, axis=1).ravel()
    return start


def stopping_model_nll(
    data_table,
    params,
    group_col="block_index",
    knots=KNOTS,
    ndt_values=NDT_VALUES,
    n_quad=24,
    wall=WALL,
    pre_slope_anchor="change_point",
):
    """
    Negative log-likelihood of a data table under given stopping-model parameters.

    Parameters
    ----------
    data_table : pd.DataFrame
        get_data_table-style rows (``steps``, ``choice``, optionally
        ``change_point`` and ``group_col``).
    params : dict
        Natural-scale parameters: GROUP_PARAMS (scalar or one per group, in
        sorted group order), optional ``<name>_post`` and ``slope_post``, ``sensory_std``,
        ``ndt_probs`` (one per ndt value), optional ``log_h`` (values at the
        knots, 0 at the anchor; shape (len(knots),) or (n_groups, len(knots));
        default flat), optional ``log_g`` (guess-rate time course, same shape;
        default flat). For the knee form give ``log_h_start``, ``knee`` and
        ``late_slope`` (scalars, or one per group) instead of ``log_h``.
    group_col, knots, ndt_values, n_quad, wall, pre_slope_anchor
        See fit_stopping_model.

    Returns
    -------
    float
    """
    x, lens, choice_pm, group_values, group_idx, post_mask = _prepare(data_table, group_col)
    G = len(group_values)
    p = {name: np.broadcast_to(np.asarray(params[name], float), (G,)) for name in GROUP_PARAMS}
    for name in POST_PARAMS:
        p[f"{name}_post"] = np.broadcast_to(np.asarray(params.get(f"{name}_post", params[name]), float), (G,))
    for name in _POST_ONLY:
        p[name] = np.broadcast_to(np.asarray(params.get(name, 0.0), float), (G,))
    p["sensory_std"] = params["sensory_std"]
    p["log_h"] = np.atleast_2d(params.get("log_h", np.zeros(len(knots))))
    p["log_g"] = np.atleast_2d(params.get("log_g", np.zeros(len(knots))))
    if "knee" in params:
        for name in KNEE_PARAMS:
            p[name] = np.atleast_1d(np.asarray(params[name], float))
    lik = _trial_likelihood(
        x,
        lens,
        choice_pm,
        group_idx,
        post_mask,
        p,
        knots,
        ndt_values,
        np.asarray(params["ndt_probs"], float),
        n_quad=n_quad,
        wall=wall,
        pre_slope_anchor=pre_slope_anchor,
    )
    return float(-np.sum(np.log(np.maximum(lik, _MIN_LIK))))


def fit_stopping_model(
    data_table,
    group_col="block_index",
    post_params=(),
    time_course="shared",
    shared_params=SHARED_PARAMS,
    knots=KNOTS,
    ndt_values=NDT_VALUES,
    fixed=None,
    smooth_penalty=2.0,
    anchor=ANCHOR,
    n_quad=24,
    wall=WALL,
    x0=None,
    max_evals=200_000,
    guess_time_course="flat",
    time_course_form="knee",
    time_course_col=None,
    knee_starts=KNEE_STARTS,
    pre_slope_anchor="change_point",
    group_gradient=True,
    start_fit=None,
    profile=None,
    holdout=None,
):
    """
    Maximum-likelihood fit of the stopping model to one subject's trials.

    Parameters
    ----------
    data_table : pd.DataFrame
        One subject's trials in get_data_table format: ``steps`` (on-screen
        positions, ``steps[0] = 0``), ``choice`` (0 = left, 1 = right), and
        optionally ``change_point`` (step index; 0 or NaN = none). Trial
        selection is the caller's job; rows with a missing choice raise.
    group_col : str or None
        Column whose values get separate per-group parameters.
    post_params : sequence of str
        Subset of POST_PARAMS with separate post-change-point values, plus
        optionally 'slope' (POST_SLOPE): a per-group ``slope_post``, the extra
        change in log theta per step from the change point on, on top of the
        time course (same limits and penalty as ``late_slope``; 0 = the
        pivot-bound-only post-change model), and optionally 'pre_slope'
        (PRE_SLOPE): a per-group ``slope_pre``, the change in log theta per
        step before the change point (same limits and penalty; anchored at the
        change point or at step 1, or a ramp, see ``pre_slope_anchor``), and
        optionally 'extra_late_slope' (EXTRA_LATE_SLOPE): a per-group extra
        change in log theta per step after the knee, on all of the group's
        trials (knee form; same limits and penalty). All of these are free
        only for groups with change-point trials (others report NaN).
    time_course : {'flat', 'shared', 'per_group'}
        Bound time course across steps (see module docstring). Default
        'shared': one shape per subject (Figure02S01: per-block shapes fit
        worse by AIC).
    shared_params : sequence of str
        Subset of GROUP_PARAMS with one value shared by all groups. Default
        none: bound scale and CV, guess, lapse and anticipation rates are all
        per group (Figure02S01: sharing the three rates fits much worse).
        Sensory noise and NDT are always shared.
    knots : sequence of int
        Steps at which log h is free (the first is fixed at 0).
    ndt_values : sequence of int
        NDT support; probabilities are fit and shared across groups.
    fixed : dict or None
        Parameters held fixed at natural-scale values, e.g.
        ``{'sensory_std': 0.0}`` (exact crossings) or ``{'guess_rate': 0.0}``;
        ``'ndt_probs'`` (one probability per ndt value) fixes the NDT
        distribution, and the knee-form parameters can be fixed too (one value
        for all shapes, or one per shape). Group parameters take one value or
        one per group (sorted group order).
    smooth_penalty : float
        Weight on squared adjacent differences of log h (0 = none). Default 2
        (prior SD 0.5 on each log change).
    anchor : int
        Knot at which h = 1 (bound_scale is the mean bound there).
    n_quad : int
        Quadrature nodes for the bound multiplier.
    wall : float
        Screen-edge position (see module docstring on wall-hit trials).
    x0 : array or None
        Starting point on the transformed scale; default is data-driven.
        A given x0 is a single start (``knee_starts`` is then ignored).
    max_evals : int
        Limit on objective evaluations (and iterations) for L-BFGS-B. With
        finite-difference gradients each iteration costs n_params + 1
        evaluations, so scipy's default (15,000) stops 40+-parameter fits
        after ~330 iterations, before convergence.
    guess_time_course : {'flat', 'shared', 'per_group'}
        Guess-rate time course: the guess rate at step j is
        ``expit(logit(guess_rate) + log_g(j))``, with ``log_g`` piecewise linear
        through ``knots``, 0 at ``anchor`` (so ``guess_rate`` is the rate at
        the anchor step), constant outside the knots (step 0 takes the first
        knot's value), and the same smoothing penalty as ``log h``. Default
        'flat' (constant guess rate).
    time_course_form : {'knee', 'knots'}
        Form of the bound time course (default 'knee', chosen by model
        comparison, Figure02S01). 'knots': ``log h`` piecewise linear
        through ``knots``, 0 at ``anchor``. 'knee': linear from
        ``log_h_start`` at step 1 to 0 at a free knee step (``knee``, 1.5-15,
        continuous), then ``late_slope`` per step; ``bound_scale`` is then the
        bound at the knee. The penalty is ``smooth_penalty * (log_h_start**2 +
        (10 * late_slope)**2)`` (prior SD 0.5 on the early change and on the
        change over 10 late steps); the knee is unpenalized. Fix the late
        slope with ``fixed={'late_slope': 0.0}`` for a flat bound after the knee.
    time_course_col : str or None
        Column whose values get separate time-course shapes, independent of
        ``group_col`` (e.g. one shape per SNR while scale, CV and rates stay
        per block; a group may then mix shapes, as in mixed-SNR blocks).
        Overrides ``time_course`` ('flat' is not allowed). The output then
        has one row per (group, time-course value) present, with a
        ``time_course_group`` column; group parameters repeat across a
        group's rows, ``n_trials`` counts that row's trials. Such tables are
        for inspecting the fit (simulation and trial-level helpers reject them).
    knee_starts : sequence of float
        Starting knees for the knee form (default KNEE_STARTS): the fit runs
        from each and keeps the lowest penalized objective, since the knee
        likelihood can have more than one local minimum. Unused when the knee
        is fixed, for other forms, or when ``x0`` is given.
    pre_slope_anchor : {'change_point', 'start'} or int
        Form of ``slope_pre``: ``slope_pre * (j - change_point)`` (default; the
        bound at the change point is ``bound_scale * h``), ``slope_pre * (j - 1)``
        (the bound at step 1 is ``bound_scale * h``; depends on elapsed steps
        only), or, for an int L, a ramp over the last L steps before the change
        point (see _pre_cp_offsets; ``bound_scale * h`` is the bound before it).
    group_gradient : bool
        Compute the finite-difference gradient group by group (default): a
        parameter that belongs to one group changes only that group's trials,
        so only they are recomputed. The same forward differences as scipy's
        default (step ``sqrt(eps) * max(1, |x|)``), at a fraction of the cost
        when there are several groups. False lets scipy difference the whole
        objective.
    start_fit : pd.DataFrame or None
        Warm start: this subject's rows of an earlier fit_stopping_models
        output (e.g. a nested or neighboring model), added to the
        ``knee_starts`` starts (pass ``knee_starts=()`` for the warm start
        alone; it stays in the earlier fit's basin, which on real data can be
        worse than the multi-start fit by up to ~0.5 log-likelihood units).
        Parameters are matched by name; any the earlier fit lacks (e.g.
        ``slope_pre``) keep the default start, and ``bound_scale_post``
        defaults to that group's ``bound_scale``. Ignored when ``x0`` is given.
    profile : dict or None
        Profile-likelihood constraint: one free parameter is held at a value
        on the transformed scale (log for scales, logit for rates, natural
        for slopes), optionally relative to another free parameter, and the
        rest are refit. Keys: ``name``, ``group`` (group value), ``value``,
        and optionally ``ref_name``, ``ref_group``; the constraint is
        ``theta[name, group] = value + theta[ref_name, ref_group]``. E.g.
        ``{'name': 'bound_scale', 'group': 'B3', 'ref_name': 'bound_scale',
        'ref_group': 'B1', 'value': np.log(1.5)}`` holds the B3 / B1 level
        ratio at 1.5. A held value may lie outside the parameter's search
        limits (it is not clipped; ``profile_in_limits`` in the output says
        whether it did). ``x0``, when given, is the full vector (including
        the held parameter, whose entry is ignored).
    holdout : array of bool or None
        Cross-validation: rows of ``data_table`` left out of the fit. The fit
        uses the other rows only, and the held-out rows are scored at the
        fitted parameters (``heldout_nll``, without the penalty). Every group
        (and time-course value) needs training rows. None = fit all rows.

    Returns
    -------
    dict with keys
        ``params``      : pd.DataFrame, one row per group: natural-scale group
                          parameters, ``n_trials``, ``sensory_std``, ``ndt_p<v>``,
                          ``log_h_k<knot>`` (that group's bound time course;
                          ``log_h_start``, ``knee``, ``late_slope`` for the knee form)
                          and ``log_g_k<knot>`` (guess-rate time course)
        ``nll``         : float, negative log-likelihood (without the penalty)
        ``objective``   : float, ``nll`` plus the smoothing penalty (what is minimized)
        ``n_trials``    : int, trials fit (the training trials with ``holdout``)
        ``n_params``    : int, number of free parameters (a profiled one excluded)
        ``heldout_nll`` : float, only with ``holdout``: negative log-likelihood
                          of the held-out trials at the fitted parameters, each
                          trial's likelihood floored at CV_LIK_FLOOR
        ``heldout_lik`` : array, only with ``holdout``: the held-out trials'
                          unfloored likelihoods (in row order), for rescoring
                          at another floor
        ``n_heldout``   : int, only with ``holdout``
        ``success``     : bool
        ``message``     : str
        ``theta``       : array, transformed-scale optimum
        ``profile_in_limits`` : bool, only with ``profile``: the held value
                          is within that parameter's search limits
    """
    if data_table["choice"].isna().any():
        raise ValueError("fit_stopping_model: rows with missing choice; select trials first.")
    allowed = POST_PARAMS + (POST_SLOPE, PRE_SLOPE, EXTRA_LATE_SLOPE)
    unknown = set(post_params) - set(allowed)
    if unknown:
        raise ValueError(f"post_params must be a subset of {allowed}; got {sorted(unknown)}.")
    if time_course not in TIME_COURSES or guess_time_course not in TIME_COURSES:
        raise ValueError(f"time_course and guess_time_course must be one of {TIME_COURSES}.")
    if time_course_form not in TIME_COURSE_FORMS:
        raise ValueError(f"time_course_form must be one of {TIME_COURSE_FORMS}.")

    x, lens, choice_pm, group_values, group_idx, post_mask = _prepare(data_table, group_col)
    G = len(group_values)
    if holdout is None:
        train = np.arange(len(lens))
        test = None
    else:
        holdout = np.asarray(holdout, bool)
        if holdout.shape != (len(lens),):
            raise ValueError("holdout needs one bool per row of data_table.")
        train, test = np.flatnonzero(~holdout), np.flatnonzero(holdout)
        if np.any(np.bincount(group_idx[train], minlength=G) == 0):
            raise ValueError("holdout leaves a group with no training trials.")
    if anchor not in knots:
        raise ValueError(f"anchor {anchor} must be one of the knots {tuple(knots)}.")
    tc_values, tc_idx = None, None
    if time_course_col is not None:
        if time_course == "flat":
            raise ValueError("time_course_col needs a bound time course (time_course != 'flat').")
        tc_values, tc_idx = np.unique(np.asarray(data_table[time_course_col]), return_inverse=True)
    lay = _Layout(
        G,
        post_params,
        len(ndt_values),
        time_course,
        len(knots),
        fixed,
        shared_params,
        anchor_idx=list(knots).index(anchor),
        guess_time_course=guess_time_course,
        time_course_form=time_course_form,
        n_tc_groups=None if tc_values is None else len(tc_values),
        post_groups=np.bincount(group_idx, weights=post_mask.any(axis=1), minlength=G) > 0,
    )

    if x0 is None:
        k = np.clip(lens[train] - 2, 0, x.shape[1] - 1)
        ax_k = np.abs(x[train][np.arange(len(k)), k])[k > 0]
        med = float(np.clip(np.nanmedian(ax_k) if ax_k.size else 0.1, 0.02, 1.0))
        step_sd = np.nanstd(np.diff(x[train], axis=1))
        start = {
            "bound_scale": np.full(G, np.log(med)),
            "bound_cv": np.full(G, np.log(0.4)),
            "guess_rate": np.full(G, scipy.special.logit(0.02)),
            "lapse_rate": np.full(G, scipy.special.logit(0.03)),
            "anticipation_rate": np.full(G, scipy.special.logit(max(np.mean(lens[train] <= 2), 0.005))),
            "bound_scale_post": np.full(G, np.log(med)),
            "guess_rate_post": np.full(G, scipy.special.logit(0.02)),
            "slope_post": np.zeros(G),
            "slope_pre": np.zeros(G),
            "extra_late_slope": np.zeros(G),
            "sensory_std": np.array([np.log(max(0.3 * step_sd, 2e-3))]),
            "ndt_logits": np.zeros(len(ndt_values) - 1),
            "log_h": np.zeros(lay.n_shapes * lay.n_free_h),
            "log_g": np.zeros(lay.n_gshapes * lay.n_free_h),
            "log_h_start": np.zeros(lay.n_shapes),
            "knee": np.full(lay.n_shapes, 4.0),
            "late_slope": np.zeros(lay.n_shapes),
        }
        x0s = []
        multi = lay.knee and "knee" not in lay.fixed
        for knee0 in knee_starts if multi else knee_starts[:1]:
            start["knee"] = np.full(lay.n_shapes, float(knee0))
            x0s.append(lay.pack(start))
        if start_fit is not None:
            start.update(
                _start_from_fit(start_fit, group_values, tc_values, knots, list(knots).index(anchor), ndt_values)
            )
            lo, hi = np.array(lay.limits()).T
            x0s.append(np.clip(lay.pack(start), lo, hi))
        if not x0s:
            raise ValueError("no starting point: knee_starts is empty and no start_fit was given.")
    else:
        x0s = [x0]

    def lik_of(p, idx):
        """Per-trial likelihood of the trials in ``idx`` (unfloored)."""
        return _trial_likelihood(
            x[idx],
            lens[idx],
            choice_pm[idx],
            group_idx[idx],
            post_mask[idx],
            p,
            knots,
            ndt_values,
            p["ndt_probs"],
            n_quad=n_quad,
            wall=wall,
            shape_idx=None if tc_idx is None else tc_idx[idx],
            pre_slope_anchor=pre_slope_anchor,
        )

    def nll_of(p, idx=None):
        """Negative log-likelihood of the training trials (all trials without ``holdout``), or of the trials in ``idx``."""
        return -np.sum(np.log(np.maximum(lik_of(p, train if idx is None else idx), _MIN_LIK)))

    def penalty_of(p):
        if lay.knee:
            tc_pen = np.sum(p["log_h_start"] ** 2) + np.sum((10 * p["late_slope"]) ** 2)
        else:
            tc_pen = np.sum(np.diff(p["log_h"], axis=1) ** 2)
        # The post- and pre-change slopes and the extra late slope get the late slope's prior (SD 0.5 on the change over 10 steps).
        penalty = (
            tc_pen
            + np.sum(np.diff(p["log_g"], axis=1) ** 2)
            + np.sum((10 * p["slope_post"]) ** 2)
            + np.sum((10 * p["slope_pre"]) ** 2)
            + np.sum((10 * p["extra_late_slope"]) ** 2)
        )
        return smooth_penalty * penalty

    def objective(theta):
        p = lay.unpack(theta)
        nll = nll_of(p)
        return nll + penalty_of(p), nll

    owner = lay.owners(per_group_shapes=time_course == "per_group" and tc_idx is None)
    group_rows = [train[group_idx[train] == g] for g in range(G)]
    upper = np.array([hi for _, hi in lay.limits()])
    fd_step = np.sqrt(np.finfo(float).eps)

    def objective_and_gradient(theta):
        """Objective and its forward-difference gradient, recomputing only the trials a parameter affects."""
        p = lay.unpack(theta)
        nll_g = np.array([nll_of(p, rows) for rows in group_rows])
        nll_all, pen = nll_g.sum(), penalty_of(p)
        grad = np.empty(len(theta))
        for i in range(len(theta)):
            h = fd_step * max(1.0, abs(theta[i]))
            if theta[i] + h > upper[i]:
                h = -h
            t2 = theta.copy()
            t2[i] += h
            p2 = lay.unpack(t2)
            g = owner[i]
            d_nll = nll_of(p2, group_rows[g]) - nll_g[g] if g >= 0 else nll_of(p2) - nll_all
            grad[i] = (d_nll + penalty_of(p2) - pen) / h
        return nll_all + pen, grad

    use_groups = bool(group_gradient and G > 1 and np.any(owner >= 0))
    bounds = lay.limits()
    expand, reduce_grad = (lambda t: t), (lambda g: g)
    if profile is not None:
        # Eliminate the held parameter: theta[i_fix] = value (+ theta[i_ref]); its gradient flows to i_ref.
        gv = list(group_values)
        i_fix = lay.index_of(profile["name"], gv.index(profile["group"]))
        i_ref = lay.index_of(profile["ref_name"], gv.index(profile["ref_group"])) if profile.get("ref_name") else None
        if i_ref == i_fix:
            raise ValueError("profile: the reference is the held parameter itself.")
        value = float(profile["value"])

        def expand(free):
            full = np.insert(free, i_fix, 0.0)
            full[i_fix] = value + (full[i_ref] if i_ref is not None else 0.0)
            return full

        def reduce_grad(g):
            out = np.delete(g, i_fix)
            if i_ref is not None:
                out[i_ref - int(i_ref > i_fix)] += g[i_fix]
            return out

        fix_limits = bounds[i_fix]
        bounds = bounds[:i_fix] + bounds[i_fix + 1 :]
        x0s = [np.delete(x, i_fix) for x in x0s]

    def objective_free(t):
        if use_groups:
            f, g = objective_and_gradient(expand(t))
            return f, reduce_grad(g)
        return objective(expand(t))[0]

    res = min(
        (
            scipy.optimize.minimize(
                objective_free,
                x,
                method="L-BFGS-B",
                jac=use_groups,
                bounds=bounds,
                options={"maxfun": max_evals, "maxiter": max_evals},
            )
            for x in x0s
        ),
        key=lambda r: r.fun,
    )
    theta_hat = expand(res.x)
    p = lay.unpack(theta_hat)

    slope_cols = [
        name
        for name, used in zip(_POST_ONLY, (lay.post_slope, lay.pre_slope, lay.extra_late_slope), strict=True)
        if used
    ]
    cols = list(GROUP_PARAMS) + [f"{q}_post" for q in lay.post_params] + slope_cols
    table = pd.DataFrame({c: p[c] for c in cols})
    table.insert(0, "group", group_values)
    table["n_trials"] = np.bincount(group_idx[train], minlength=G)
    has_post = np.bincount(group_idx, weights=post_mask.any(axis=1), minlength=G) > 0
    for q in [f"{q}_post" for q in lay.post_params] + slope_cols:
        table.loc[~has_post, q] = np.nan
    table["sensory_std"] = p["sensory_std"]
    for v, pv in zip(ndt_values, p["ndt_probs"]):
        table[f"ndt_p{v}"] = pv
    lg = np.broadcast_to(p["log_g"], (G, len(knots)))
    if tc_values is not None:
        pass  # shapes are attached per (group, time-course value) row below
    elif lay.knee:
        for name in KNEE_PARAMS:
            table[name] = np.broadcast_to(p[name], (G,))
    else:
        lh = np.broadcast_to(p["log_h"], (G, len(knots)))
        for ki, kn in enumerate(knots):
            table[f"log_h_k{kn}"] = lh[:, ki]
    for ki, kn in enumerate(knots):
        table[f"log_g_k{kn}"] = lg[:, ki]
    if tc_values is not None:
        # One row per (group, time-course value) present, carrying that shape.
        pairs = pd.DataFrame({"g": group_idx, "s": tc_idx}).value_counts().sort_index()
        gi, si = (pairs.index.get_level_values(c).to_numpy() for c in ("g", "s"))
        table = table.iloc[gi].reset_index(drop=True)
        table.insert(1, "time_course_group", tc_values[si])
        table["n_trials"] = pairs.to_numpy()  # all rows of the group x shape (with holdout, not just training)
        shape_cols = list(KNEE_PARAMS) if lay.knee else [f"log_h_k{kn}" for kn in knots]
        shapes = (
            np.stack([p[c] for c in KNEE_PARAMS], axis=1)
            if lay.knee
            else np.broadcast_to(p["log_h"], (lay.n_shapes, len(knots)))
        )
        table[shape_cols] = pd.DataFrame(shapes[si], columns=shape_cols)
    obj, nll = objective(theta_hat)
    extra = {}
    if profile is not None:
        extra["profile_in_limits"] = bool(fix_limits[0] <= theta_hat[i_fix] <= fix_limits[1])
    if test is not None:
        heldout_lik = np.asarray(lik_of(p, test), float)
        extra["heldout_lik"] = heldout_lik
        extra["heldout_nll"] = _floored_nll(heldout_lik)
        extra["n_heldout"] = len(test)
    return {
        **extra,
        "params": table,
        "nll": float(nll),
        "objective": float(obj),
        "n_trials": len(train),
        "n_params": len(res.x),
        "success": bool(res.success),
        "message": str(res.message),
        "theta": theta_hat,
    }


def simulate_stopping_trials(
    num_trials,
    generative_mean,
    generative_std,
    bound_scale,
    bound_cv,
    guess_rate=0.0,
    lapse_rate=0.0,
    anticipation_rate=0.0,
    sensory_std=0.0,
    log_h=None,
    knots=KNOTS,
    ndt_values=NDT_VALUES,
    ndt_probs=None,
    change_point=0,
    generative_mean_post=None,
    bound_scale_post=None,
    guess_rate_post=None,
    max_steps=200,
    wall=WALL,
    rng=None,
    log_g=None,
    knee_shape=None,
    slope_post=0.0,
    slope_pre=0.0,
    pre_slope_anchor="change_point",
    extra_late_slope=0.0,
    bound_change_point=None,
    post_gain=1.0,
):
    """
    Simulate trials from the stopping model (the generative model fit by fit_stopping_model).

    Parameters
    ----------
    num_trials : int
    generative_mean, generative_std : float
        Step mean magnitude (sign drawn 50/50 per trial) and SD.
    bound_scale, bound_cv : float
        Mean bound at the anchor knot (position units) and the coefficient of
        variation of the per-trial bound multiplier.
    guess_rate, lapse_rate, anticipation_rate, sensory_std : float
        See module docstring.
    log_h : sequence or None
        log h at the knots (0 at the anchor knot); None = flat.
    knots : sequence of int
    ndt_values, ndt_probs : sequences
        NDT support and probabilities (``ndt_probs`` None: always the first value).
    change_point : int or (num_trials,) array
        Position index from which post values apply (0 = none). As in the task,
        the step that produces position ``change_point`` is the first drawn
        with ``generative_mean_post``.
    generative_mean_post, bound_scale_post, guess_rate_post : float or None
        Post-change-point values (None = same as pre).
    max_steps : int
        Walk length; trials with no commit by ``max_steps - max(ndt_values) - 1``
        commit there (``commit_type = 'cap'``).
    wall : float
        Displayed positions are clamped to +/-wall, as in the task.
    rng : np.random.Generator or None
    log_g : sequence or None
        Guess-rate time course at the knots (logit-scale shift, 0 at the
        anchor knot; see fit_stopping_model); None = constant.
    knee_shape : (log_h_start, knee, late_slope) or None
        Knee-form bound time course (see fit_stopping_model); overrides log_h.
    slope_post : float
        Extra change in log theta per step from the change point on (0 = none).
    slope_pre : float
        Change in log theta per step before the change point, anchored at it
        (``slope_pre * (j - change_point)`` for j < change_point; 0 = none).
    pre_slope_anchor : {'change_point', 'start'} or int
        Form of ``slope_pre`` (see fit_stopping_model).
    extra_late_slope : float
        Extra change in log theta per step after the knee, on every trial
        (knee form only; 0 = none).
    bound_change_point : int, (num_trials,) array or None
        Position index from which the post bound, guess rate and slopes apply,
        and the anchor of ``slope_pre``, when it differs from the step-mean
        change (a fitted bound lag: change_point + D, as in the change-point
        model set's shifted ``change_point`` column); None = ``change_point``.
        Trials with ``change_point`` 0 have no change of either kind.
    post_gain : float
        Weight of perceived movement from ``change_point`` on, relative to
        before it (1 = none). The bound and the choice then use the decision
        variable x_pre + post_gain * (x_j - x_pre), x_pre = the perceived
        position at ``change_point - 1``: an observer that tracks the
        log-likelihood ratio when the step mean changes by a factor
        ``post_gain`` (used by pigeon.cp_reweighting as the alternative to a
        bound change). ``true_crossed`` still compares the on-screen position
        with the bound.

    Returns
    -------
    pd.DataFrame with get_data_table-style columns ``steps``, ``RT``, ``choice``
    (0/1), ``correct``, ``change_point``, ``wall_hit``, plus ground truth:
    ``commit_step``, ``ndt``, ``commit_type`` ('anticipation', 'bound',
    'guess', 'cap'), ``bound_multiplier``, ``lapse``, and ``true_crossed``
    (the on-screen position, not only the perceived one, was at or beyond
    the trial's bound at the commit step, on the side the perceived position
    was on; False for anticipations).
    """
    if rng is None:
        rng = np.random.default_rng()
    n = int(num_trials)
    post = lambda v, d: d if v is None else v
    cp = np.broadcast_to(np.asarray(change_point, int), (n,))
    j = np.arange(max_steps + 1)[None, :]
    lpost = (cp[:, None] > 0) & (j >= cp[:, None])
    if bound_change_point is None:
        bcp, lbpost = cp, lpost
    else:
        bcp = np.where(cp > 0, np.broadcast_to(np.asarray(bound_change_point, int), (n,)), 0)
        if np.any(bcp[cp > 0] < 1):
            raise ValueError("bound_change_point must be >= 1 where change_point > 0.")
        lbpost = (bcp[:, None] > 0) & (j >= bcp[:, None])

    sgn = rng.choice([-1.0, 1.0], n)
    means = np.where(lpost[:, 1:], post(generative_mean_post, generative_mean), generative_mean) * sgn[:, None]
    walk = np.concatenate([np.zeros((n, 1)), np.cumsum(rng.normal(means, generative_std), axis=1)], axis=1)
    shown = np.clip(walk, -wall, wall)
    perceived = shown + (rng.normal(0, sensory_std, shown.shape) if sensory_std > 0 else 0.0)
    if post_gain != 1.0:
        x_pre = np.broadcast_to(perceived, shown.shape)[np.arange(n), np.maximum(cp - 1, 0)][:, None]
        perceived = np.where(lpost, x_pre + post_gain * (perceived - x_pre), perceived)

    if knee_shape is not None:
        h = np.exp(_knee_log_h(*knee_shape, np.arange(max_steps + 1)))
    else:
        lh = np.zeros(len(knots)) if log_h is None else np.asarray(log_h, float)
        h = np.exp(np.interp(np.arange(max_steps + 1), knots, lh))[None, :]
    theta = np.where(lbpost, post(bound_scale_post, bound_scale), bound_scale) * h
    if slope_post:
        theta = theta * np.exp(np.where(lbpost, slope_post * (j - bcp[:, None]), 0.0))
    if slope_pre:
        theta = theta * np.exp(slope_pre * _pre_cp_offsets(j[0], bcp, pre_slope_anchor))
    if extra_late_slope:
        if knee_shape is None:
            raise ValueError("extra_late_slope needs knee_shape.")
        theta = theta * np.exp(extra_late_slope * np.maximum(j - knee_shape[1], 0.0))
    mult = _gamma_ppf(rng.random(n), bound_cv)
    hit_bound = np.abs(perceived) >= theta * mult[:, None]
    gr = np.where(lbpost, post(guess_rate_post, guess_rate), guess_rate)
    if log_g is not None:
        gr = _shift_logit(gr, np.interp(np.arange(max_steps + 1), knots, np.asarray(log_g, float))[None, :])
    hit_guess = rng.random((n, max_steps + 1)) < gr
    hit_bound[:, 0] = False  # no evidence at the start frame; guesses there are allowed

    last = max_steps - max(ndt_values) - 1
    big = max_steps + 10
    kb = np.where(hit_bound.any(1), hit_bound.argmax(1), big)
    kg = np.where(hit_guess.any(1), hit_guess.argmax(1), big)
    k = np.minimum(kb, kg)
    ctype = np.where(kb <= kg, "bound", "guess").astype(object)
    ctype[k > last] = "cap"
    k = np.minimum(k, last)

    if ndt_probs is None:
        ndt_probs = np.eye(len(ndt_values))[0]
    ndt = rng.choice(np.asarray(ndt_values), n, p=np.asarray(ndt_probs) / np.sum(ndt_probs))
    rows = np.arange(n)
    side = np.sign(perceived[rows, k])
    lapse = rng.random(n) < lapse_rate
    rand_side = rng.choice([-1.0, 1.0], n)
    choice = np.where(lapse | (side == 0), rand_side, side)
    rt = k + ndt + 1

    lant = rng.random(n) < anticipation_rate
    rt[lant] = 1  # key pressed during the first frame
    choice[lant] = rand_side[lant]
    k[lant] = 0
    ctype[lant] = "anticipation"

    # Whether the on-screen position itself had reached the bound at the commit step, on the side the
    # perceived position crossed (a bound commit without it was triggered by sensory noise, including
    # noise that put the perceived position across the bound on the other side).
    theta_k = np.broadcast_to(theta, (n, max_steps + 1))[rows, k] * mult
    true_crossed = (shown[rows, k] * side >= theta_k) & (k > 0) & ~lant
    steps = [shown[tt, : rt[tt]] for tt in range(n)]
    return pd.DataFrame(
        {
            "steps": steps,
            "RT": rt,
            "choice": (choice > 0).astype(float),
            "correct": (choice == sgn).astype(float),
            "change_point": cp.astype(float),
            "wall_hit": [bool(np.any(np.abs(s) >= wall - 1e-9)) for s in steps],
            "commit_step": k,
            "ndt": ndt,
            "commit_type": ctype,
            "bound_multiplier": mult,
            "lapse": lapse & ~lant,
            "true_crossed": true_crossed,
        }
    )


def get_ndt_values(fits):
    """
    NDT support of a fit table, from its ``ndt_p<v>`` columns.

    Parameters
    ----------
    fits : pd.DataFrame
        Output of fit_stopping_models (or one subject's rows of it).

    Returns
    -------
    tuple of int, sorted
    """
    values = tuple(sorted(int(c[5:]) for c in fits.columns if c.startswith("ndt_p")))
    if not values:
        raise ValueError("fits have no ndt_p<v> columns.")
    return values


def get_fit_ndt(fit_row):
    """
    NDT support and probabilities of one fit row (``ndt_p<v>`` entries), for simulate_stopping_trials.

    Parameters
    ----------
    fit_row : pd.Series
        One row of a fit_stopping_models table.

    Returns
    -------
    dict with ``ndt_values`` (tuple of int, sorted) and ``ndt_probs`` (tuple of float), to
    pass as keyword arguments.
    """
    cols = sorted((c for c in fit_row.index if str(c).startswith("ndt_p")), key=lambda c: int(c[5:]))
    if not cols:
        raise ValueError("fit row has no ndt_p<v> entries.")
    return {"ndt_values": tuple(int(c[5:]) for c in cols), "ndt_probs": tuple(float(fit_row[c]) for c in cols)}


def get_ndt_probs(fits):
    """
    Per-subject NDT probabilities from a fit table.

    Parameters
    ----------
    fits : pd.DataFrame
        Output of fit_stopping_models (``subject_index`` and ``ndt_p<v>`` columns).

    Returns
    -------
    pd.DataFrame indexed by ``subject_index``, one column per NDT value (int),
    rows summing to 1. Subjects whose fit failed (NaN) are left out.
    """
    values = get_ndt_values(fits)
    probs = fits.groupby("subject_index")[[f"ndt_p{v}" for v in values]].first().dropna()
    probs.columns = list(values)
    return probs


def get_mean_ndt_probs(fits):
    """
    NDT probabilities averaged over subjects (the cohort's NDT distribution used by the simulations).

    Parameters
    ----------
    fits : pd.DataFrame
        Output of fit_stopping_models.

    Returns
    -------
    dict {ndt value (int): probability}, summing to 1.
    """
    mean = get_ndt_probs(fits).mean()
    mean = mean / mean.sum()
    return {int(v): float(p) for v, p in mean.items()}


def _params_from_fits(fit_rows, knots=KNOTS):
    """Natural-scale parameter dict (stopping_model_nll format) from one subject's fit rows, sorted by group."""
    if "time_course_group" in fit_rows:
        raise ValueError("Fits with time_course_col (one row per group x time-course value) are not supported here.")
    f = fit_rows.sort_values("group")
    params = {name: f[name].to_numpy(float) for name in GROUP_PARAMS}
    for name in POST_PARAMS:
        if f"{name}_post" in f:
            params[f"{name}_post"] = np.where(np.isfinite(f[f"{name}_post"]), f[f"{name}_post"], f[name])
    for name in _POST_ONLY:
        if name in f:
            params[name] = np.nan_to_num(f[name].to_numpy(float), nan=0.0)
    params["sensory_std"] = float(f["sensory_std"].iloc[0])
    ndt_cols = sorted((c for c in f.columns if c.startswith("ndt_p")), key=lambda c: int(c[5:]))
    params["ndt_probs"] = f[ndt_cols].iloc[0].to_numpy(float)
    if "knee" in f and np.isfinite(f["knee"]).all():
        for name in KNEE_PARAMS:
            params[name] = f[name].to_numpy(float)
    else:
        params["log_h"] = np.stack(
            [f.get(f"log_h_k{k}", pd.Series(0.0, index=f.index)).to_numpy(float) for k in knots], axis=1
        )
    if f"log_g_k{knots[0]}" in f and np.isfinite(f[f"log_g_k{knots[0]}"]).all():
        params["log_g"] = np.stack([f[f"log_g_k{k}"].to_numpy(float) for k in knots], axis=1)
    return params


def get_commit_type_probabilities(
    data_table,
    fits,
    group_col="condition",
    knots=KNOTS,
    ndt_values=None,
    n_quad=24,
    wall=WALL,
    pre_slope_anchor="change_point",
):
    """
    Posterior probability that each trial's commit was a guess, under the fitted model.

    For each trial, the likelihood of its (RT, choice) splits into a part from
    bound crossings and a part from guesses (including start-frame guesses
    and anticipations), averaged over NDT; ``p_guess`` is the guess part's
    share. Wall-censored trials (answered later than any NDT allows after the
    pigeon reached the wall) have no defined commit type and get NaN.

    Parameters
    ----------
    data_table : pd.DataFrame
        Trials (``subject_index``, ``group_col``, ``steps``, ``choice``,
        optional ``change_point``). Trials need not be the ones fit.
    fits : pd.DataFrame
        Output of fit_stopping_models with the same grouping.
    group_col, knots, ndt_values, n_quad, wall, pre_slope_anchor
        As in fit_stopping_model; ``pre_slope_anchor`` must be the one the
        fits were made with (fit tables do not record it).
        ``ndt_values`` None (default) takes the NDT support from the fits'
        ``ndt_p<v>`` columns.

    Returns
    -------
    pd.Series ``p_guess`` (index of data_table); NaN for wall-censored trials
    and subjects or groups without a fit.
    """
    out = pd.Series(np.nan, index=data_table.index, name="p_guess")
    ndt_values = get_ndt_values(fits) if ndt_values is None else ndt_values
    for d, args, kwargs in _subject_likelihood_inputs(data_table, fits, group_col, knots, pre_slope_anchor):
        lik, lik_guess, lik_wall = _trial_likelihood(
            *args, **kwargs, ndt_values=ndt_values, n_quad=n_quad, wall=wall, return_parts=True
        )
        with np.errstate(invalid="ignore", divide="ignore"):
            pg = np.where(lik_wall > 0, np.nan, lik_guess / lik)
        out.loc[d.index] = pg
    return out


def _subject_likelihood_inputs(data_table, fits, group_col, knots, pre_slope_anchor="change_point"):
    """Per subject with fits: (trials, positional args, keyword args) for _trial_likelihood."""
    for subject, d in data_table.groupby("subject_index"):
        f = fits[(fits["subject_index"] == subject) & fits["bound_scale"].notna()]
        d = d[d[group_col].isin(f["group"])]
        if d.empty:
            continue
        f = f[f["group"].isin(d[group_col])]
        p = _params_from_fits(f, knots)
        x, lens, choice_pm, group_values, group_idx, post_mask = _prepare(d, group_col)
        G = len(group_values)
        q = {name: np.broadcast_to(np.asarray(p[name], float), (G,)) for name in GROUP_PARAMS}
        for name in POST_PARAMS:
            q[f"{name}_post"] = np.broadcast_to(np.asarray(p.get(f"{name}_post", p[name]), float), (G,))
        for name in _POST_ONLY:
            q[name] = np.broadcast_to(np.asarray(p.get(name, 0.0), float), (G,))
        q["sensory_std"] = p["sensory_std"]
        q["log_h"] = np.atleast_2d(p.get("log_h", np.zeros(len(knots))))
        q["log_g"] = np.atleast_2d(p.get("log_g", np.zeros(len(knots))))
        if "knee" in p:
            for name in KNEE_PARAMS:
                q[name] = p[name]
        yield (
            d,
            (x, lens, choice_pm, group_idx, post_mask, q, knots),
            {"ndt_probs": p["ndt_probs"], "pre_slope_anchor": pre_slope_anchor},
        )


def get_choice_probabilities(
    data_table,
    fits,
    group_col="condition",
    knots=KNOTS,
    ndt_values=None,
    n_quad=24,
    wall=WALL,
    pre_slope_anchor="change_point",
):
    """
    Model probability of a rightward choice on each trial, given its trajectory and RT.

    P(right | steps, RT) = L(RT, right) / (L(RT, right) + L(RT, left)) under the
    subject's fitted parameters: the model's prediction of the choice once the
    trial's positions up to the key press and its timing are known (it uses the
    positions only up to the press, so it does not peek at anything the
    subject could not have seen).

    Parameters
    ----------
    data_table : pd.DataFrame
        Trials (``subject_index``, ``group_col``, ``steps``, ``choice``,
        optional ``change_point``).
    fits : pd.DataFrame
        Output of fit_stopping_models with the same grouping.
    group_col, knots, ndt_values, n_quad, wall, pre_slope_anchor
        As in fit_stopping_model; ``pre_slope_anchor`` must be the one the
        fits were made with (fit tables do not record it).
        ``ndt_values`` None (default) takes the NDT support from the fits'
        ``ndt_p<v>`` columns.

    Returns
    -------
    pd.Series ``p_right`` (index of data_table); NaN for subjects or groups
    without a fit.
    """
    out = pd.Series(np.nan, index=data_table.index, name="p_right")
    ndt_values = get_ndt_values(fits) if ndt_values is None else ndt_values
    for d, (x, lens, _, group_idx, post_mask, q, knots_), kwargs in _subject_likelihood_inputs(
        data_table, fits, group_col, knots, pre_slope_anchor
    ):
        common = dict(ndt_values=ndt_values, n_quad=n_quad, wall=wall, **kwargs)
        ones = np.ones(len(lens))
        lik_r = _trial_likelihood(x, lens, ones, group_idx, post_mask, q, knots_, **common)
        lik_l = _trial_likelihood(x, lens, -ones, group_idx, post_mask, q, knots_, **common)
        with np.errstate(invalid="ignore", divide="ignore"):
            out.loc[d.index] = lik_r / (lik_r + lik_l)
    return out


def _fit_one_subject(args):
    """Worker for fit_stopping_models (module level so it can run in a process pool)."""
    subject, table, kwargs = args
    try:
        fit = fit_stopping_model(table, **kwargs)
    except Exception as err:  # noqa: BLE001 -- report per-subject failures instead of losing the whole run
        return subject, None, repr(err)
    return subject, fit, None


def fit_stopping_models(data_table, max_workers=None, subject_kwargs=None, **kwargs):
    """
    Fit the stopping model separately to every subject in a data table.

    Parameters
    ----------
    data_table : pd.DataFrame
        Selected trials (``subject_index``, ``steps``, ``choice``, optional
        ``change_point``, and the grouping column).
    max_workers : int or None
        Processes for the per-subject fits (None = all cores; 1 = no pool).
    subject_kwargs : dict or None
        {subject_index: dict} of per-subject overrides of ``kwargs``, e.g.
        ``{'knee_starts': (k,)}`` to start each subject at a knee found by an
        earlier fit.
    **kwargs
        Passed to fit_stopping_model (group_col, post_params, time_course,
        shared_params, knots, anchor, ndt_values, fixed, smooth_penalty, n_quad, wall, profile).

    Returns
    -------
    pd.DataFrame, one row per (subject, group): ``subject_index`` plus
    fit_stopping_model's ``params`` columns, and per-subject ``nll``,
    ``objective``, ``n_params``, ``success``, ``error`` (message if the fit raised; such
    subjects have NaN parameters and are never dropped).
    """
    subject_kwargs = subject_kwargs or {}
    jobs = [(s, g, {**kwargs, **subject_kwargs.get(s, {})}) for s, g in data_table.groupby("subject_index")]
    if max_workers == 1:
        results = [_fit_one_subject(job) for job in jobs]
    else:
        from concurrent.futures import ProcessPoolExecutor

        with ProcessPoolExecutor(max_workers=max_workers) as pool:
            results = list(pool.map(_fit_one_subject, jobs))

    rows = []
    for subject, fit, err in results:
        if fit is None:
            rows.append(pd.DataFrame({"subject_index": [subject], "success": [False], "error": [err]}))
            continue
        t = fit["params"].copy()
        t.insert(0, "subject_index", subject)
        t["nll"], t["objective"], t["n_params"], t["success"], t["message"], t["error"] = (
            fit["nll"],
            fit["objective"],
            fit["n_params"],
            fit["success"],
            fit["message"],
            None,
        )
        rows.append(t)
    return pd.concat(rows, ignore_index=True)


CV_FOLDS = 5
# Floor on each held-out trial's likelihood when scoring cross-validation. A fold refit on fewer
# trials can drive a block's bound to the deterministic limit (bound_cv at its lower limit, lapse and
# anticipation near 0), and the model then gives some held-out trials exactly zero likelihood; at the
# fitting floor (_MIN_LIK) each such trial would cost 691 log-likelihood units, more than the real
# differences between models. At 1e-4 a floored trial costs 9.2 (a typical trial costs about 1.5).
CV_LIK_FLOOR = 1e-4


def _floored_nll(lik, lik_floor=CV_LIK_FLOOR):
    """Negative log-likelihood of per-trial likelihoods, each floored at ``lik_floor``."""
    return float(-np.sum(np.log(np.maximum(np.asarray(lik, float), lik_floor))))


def get_cv_folds(data_table, n_folds=CV_FOLDS, group_col="condition"):
    """
    Interleaved cross-validation folds: within each subject x group, trials in order are dealt to folds 0, 1, ..., n_folds - 1, 0, ...

    Dealing in trial order puts every part of a block (early, adapting trials
    and late ones) in every fold, and every group in every training set, so
    per-group parameters stay identified when a fold is held out.

    Parameters
    ----------
    data_table : pd.DataFrame
        Trials (``subject_index``, ``group_col``; ordered by ``trial_number`` if
        present, else by row order).
    n_folds : int
    group_col : str

    Returns
    -------
    pd.Series of int (index of data_table), the fold of each trial.
    """
    order = data_table.sort_values("trial_number", kind="stable") if "trial_number" in data_table else data_table
    rank = order.groupby(["subject_index", group_col], sort=False).cumcount()
    return (rank % n_folds).reindex(data_table.index).astype(int).rename("fold")


def _cv_one(args):
    """Worker for cross_validate_stopping_models: one subject, one held-out fold."""
    subject, fold, table, holdout, kwargs = args
    try:
        fit = fit_stopping_model(table, holdout=holdout, **kwargs)
    except Exception as err:  # noqa: BLE001 -- report per-fold failures instead of losing the whole run
        return {"subject_index": subject, "fold": fold, "success": False, "error": repr(err)}
    return {
        "subject_index": subject,
        "fold": fold,
        "heldout_nll": fit["heldout_nll"],
        "heldout_lik": fit["heldout_lik"],
        "n_heldout": fit["n_heldout"],
        "n_floored": int(np.sum(fit["heldout_lik"] < CV_LIK_FLOOR)),
        "train_nll": fit["nll"],
        "train_objective": fit["objective"],
        "n_params": fit["n_params"],
        "success": fit["success"],
        "error": None,
    }


def cross_validate_stopping_models(
    data_table, fits, n_folds=CV_FOLDS, max_workers=None, subject_kwargs=None, multi_start=False, **kwargs
):
    """
    K-fold cross-validated likelihood of the stopping model, per subject.

    Each subject is refit ``n_folds`` times, each time without one fold of
    trials (get_cv_folds), and the held-out fold is scored at the refit
    parameters. Summed over folds, the held-out negative log-likelihood scores
    how well the model predicts choices and RTs of trials it was not fit to;
    differences between models need no parameter-count correction (unlike AIC)
    and are unaffected by the smoothing prior, which is used for fitting only.

    Each fold's fit starts from the subject's full-data fit (``fits``), which
    makes it fast; the full-data fit has seen the held-out trials, but it is
    only a starting point, and the fold's fit runs to its own optimum.

    Parameters
    ----------
    data_table : pd.DataFrame
        The trials the fits were made on.
    fits : pd.DataFrame
        Output of fit_stopping_models for the same model and trials.
    n_folds : int
    max_workers : int or None
        Processes (None = all cores; 1 = no pool).
    subject_kwargs : dict or None
        {subject_index: dict} of per-subject overrides of ``kwargs``.
    multi_start : bool
        Also run each fold from fit_stopping_model's starting knees (slower;
        default False: the warm start only).
    **kwargs
        The model's fit_stopping_model settings (as given to fit_stopping_models
        for ``fits``), including ``group_col``.

    Returns
    -------
    pd.DataFrame, one row per (subject, fold): ``heldout_nll`` (floored at
    CV_LIK_FLOOR), ``heldout_lik`` (array of unfloored per-trial likelihoods),
    ``n_heldout``, ``n_floored`` (held-out trials below CV_LIK_FLOOR),
    ``train_nll``, ``train_objective``, ``n_params``, ``success``, ``error``.
    """
    subject_kwargs = subject_kwargs or {}
    group_col = kwargs.get("group_col", "block_index")
    folds = get_cv_folds(data_table, n_folds, group_col)
    jobs = []
    for subject, d in data_table.groupby("subject_index"):
        rows = fits[(fits["subject_index"] == subject) & fits["bound_scale"].notna()]
        if rows.empty:
            continue
        kw = {**kwargs, **subject_kwargs.get(subject, {}), "start_fit": rows}
        if not multi_start:
            kw["knee_starts"] = ()
        for fold in range(n_folds):
            jobs.append((subject, fold, d, (folds.loc[d.index] == fold).to_numpy(), kw))
    if max_workers == 1:
        results = [_cv_one(job) for job in jobs]
    else:
        from concurrent.futures import ProcessPoolExecutor

        with ProcessPoolExecutor(max_workers=max_workers) as pool:
            results = list(pool.map(_cv_one, jobs))
    return pd.DataFrame(results)


def _fold_nll(cv, lik_floor):
    """Per-fold held-out NLL, rescored from ``heldout_lik`` at ``lik_floor`` when the table has it."""
    if "heldout_lik" not in cv:
        if lik_floor != CV_LIK_FLOOR:
            raise ValueError("This CV table has no heldout_lik column, so it cannot be rescored at another floor.")
        return cv["heldout_nll"] if "heldout_nll" in cv else pd.Series(np.nan, index=cv.index)
    return (
        cv["heldout_lik"]
        .map(lambda lik: _floored_nll(lik, lik_floor) if isinstance(lik, np.ndarray) else np.nan)
        .astype(float)
    )


def get_cv_nll(cv, lik_floor=CV_LIK_FLOOR):
    """
    Cross-validated negative log-likelihood per subject (summed over folds).

    Parameters
    ----------
    cv : pd.DataFrame
        Output of cross_validate_stopping_models (optionally with a ``task``
        column, which is kept in the index).
    lik_floor : float
        Floor on each held-out trial's likelihood (default CV_LIK_FLOOR). A
        table without ``heldout_lik`` (made before the floor was introduced)
        can only be read at the default, and its ``heldout_nll`` was floored
        at the fitting floor (1e-300), not at CV_LIK_FLOOR.

    Returns
    -------
    pd.Series indexed by ``subject_index`` (or (``task``, ``subject_index``));
    NaN for a subject with a fold whose fit raised (no ``heldout_nll``). Folds
    whose optimizer reported non-convergence are kept (``success`` says which).
    """
    keys = ["task", "subject_index"] if "task" in cv else ["subject_index"]
    g = cv.assign(_nll=_fold_nll(cv, lik_floor)).groupby(keys)["_nll"]
    return g.sum(min_count=1).where(g.count() == g.size()).rename("cv_nll")


def get_cv_n_floored(cv, lik_floor=CV_LIK_FLOOR):
    """
    Number of held-out trials per subject whose likelihood is below ``lik_floor`` (scored at the floor by get_cv_nll).

    Parameters
    ----------
    cv : pd.DataFrame
        Output of cross_validate_stopping_models (needs ``heldout_lik``).
    lik_floor : float

    Returns
    -------
    pd.Series of int indexed like get_cv_nll.
    """
    keys = ["task", "subject_index"] if "task" in cv else ["subject_index"]
    n = cv["heldout_lik"].map(lambda lik: int(np.sum(lik < lik_floor)) if isinstance(lik, np.ndarray) else 0)
    return cv.assign(_n=n).groupby(keys)["_n"].sum().rename("n_floored")


def simulate_stopping_data_table(
    data_table,
    fits,
    group_col="block_index",
    post_generative_mean=None,
    knots=KNOTS,
    ndt_values=None,
    num_reps=1,
    max_steps=200,
    wall=WALL,
    rng=None,
    pre_slope_anchor="change_point",
):
    """
    Simulate each subject's trials from their fitted stopping-model parameters.

    Every real trial is replaced by ``num_reps`` simulated trials with the
    same subject, group, generative step mean and SD (``|snr| * step_std``,
    ``step_std``) and change point, so trial counts and SNR mix match the data.

    Parameters
    ----------
    data_table : pd.DataFrame
        The trials the fits were made on (``subject_index``, ``group_col``,
        ``snr``, ``step_std``, ``block_index``, optional ``change_point``).
    fits : pd.DataFrame
        Output of fit_stopping_models.
    group_col : str
        Column the fits were grouped by.
    post_generative_mean : dict or None
        {block_index: post-change step mean magnitude} for change-point
        blocks; required if any trial has a change point.
    knots : sequence
        Must match the fits.
    ndt_values : sequence or None
        NDT support; None (default) takes it from the fits' ``ndt_p<v>`` columns.
    num_reps : int
    max_steps, wall : see simulate_stopping_trials.
    rng : np.random.Generator or None
    pre_slope_anchor : {'change_point', 'start'} or int
        Form of ``slope_pre``; must be the one the fits were made with (fit
        tables do not record it).

    Returns
    -------
    pd.DataFrame from simulate_stopping_trials plus ``subject_index``,
    ``group_col``, ``block_index``, ``snr`` (abs), ``rep``, and
    ``trial_number`` (that of the real trial each simulated trial replaces,
    if data_table has one; within a repetition, trials keep the real order).
    """
    if "time_course_group" in fits:
        raise ValueError("Fits with time_course_col (one row per group x time-course value) are not supported here.")
    if rng is None:
        rng = np.random.default_rng()
    ndt_values = get_ndt_values(fits) if ndt_values is None else ndt_values
    d = data_table.copy()
    d["_mean"] = (d["snr"].abs() * d["step_std"]).round(6)
    d["_cp"] = d["change_point"].fillna(0).astype(int) if "change_point" in d else 0
    fits = fits.set_index(["subject_index", "group"])
    out = []
    for (subject, group, block, mean, std), cell in d.groupby(
        ["subject_index", group_col, "block_index", "_mean", "step_std"]
    ):
        f = fits.loc[(subject, group)]
        if not np.isfinite(f["bound_scale"]):
            continue
        cps = np.tile(cell["_cp"].to_numpy(), num_reps)
        post = {}
        if np.any(cps > 0):
            post = {"generative_mean_post": post_generative_mean[block]}
            for name in POST_PARAMS:
                if f"{name}_post" in f and np.isfinite(f[f"{name}_post"]):
                    post[f"{name}_post"] = f[f"{name}_post"]
            for name in _POST_ONLY:
                if name in f and np.isfinite(f[name]):
                    post[name] = f[name]
        sim = simulate_stopping_trials(
            len(cps),
            mean,
            std,
            f["bound_scale"],
            f["bound_cv"],
            f["guess_rate"],
            f["lapse_rate"],
            f["anticipation_rate"],
            f["sensory_std"],
            log_h=[f.get(f"log_h_k{kn}", 0.0) for kn in knots],
            knots=knots,
            ndt_values=ndt_values,
            knee_shape=(tuple(f[c] for c in KNEE_PARAMS) if np.isfinite(f.get("knee", np.nan)) else None),
            # Fits made without a guess time course have no (or NaN) log_g columns: constant guessing.
            log_g=([f[f"log_g_k{kn}"] for kn in knots] if np.isfinite(f.get(f"log_g_k{knots[0]}", np.nan)) else None),
            ndt_probs=[f[f"ndt_p{v}"] for v in ndt_values],
            change_point=cps,
            max_steps=max_steps,
            wall=wall,
            rng=rng,
            pre_slope_anchor=pre_slope_anchor,
            **post,
        )
        sim.insert(0, "subject_index", subject)
        sim[group_col], sim["block_index"], sim["snr"] = group, block, mean / std
        sim["rep"] = np.repeat(np.arange(num_reps), len(cell))
        if "trial_number" in cell:
            # Each repetition replays the cell's trials in their real order, so sequential analyses can
            # use the real trial numbers.
            sim["trial_number"] = np.tile(cell["trial_number"].to_numpy(), num_reps)
        out.append(sim)
    return pd.concat(out, ignore_index=True)


def infer_bounds_like_data(sim_table, max_ndt=5, peak_step_bound=True):
    """
    Run the real-data bound inference on simulated trials.

    Calls ``get_bounds`` once per subject, with the same arguments
    ``get_data_table`` uses for OL/MX/MXSC (NDT estimated by congruence,
    per-block/SNR RT cutoffs), so simulated trials get ``bound``, ``DT``,
    ``rt_below_cutoff`` and ``abs_bound`` exactly as real ones do.

    Parameters
    ----------
    sim_table : pd.DataFrame
        Output of simulate_stopping_data_table (``subject_index``, ``steps``,
        ``choice``, ``snr``, ``block_index``; ``rep`` if present is treated as a
        separate subject-session).
    max_ndt, peak_step_bound
        Passed to get_bounds (get_data_table's defaults).

    Returns
    -------
    Copy of sim_table with ``bound``, ``abs_bound``, ``DT``, ``rt_cutoff`` and
    ``rt_below_cutoff`` added.
    """
    out = sim_table.copy()
    keys = ["subject_index", "rep"] if "rep" in out else ["subject_index"]
    for col in ("bound", "DT", "rt_cutoff"):
        out[col] = np.nan
    for _, g in out.groupby(keys):
        bounds, dts, _, _, cutoffs = get_bounds(
            list(g["steps"]),
            g["choice"].to_numpy(float),
            snr=np.abs(g["snr"].to_numpy(float)),
            block_ids=g["block_index"].to_numpy(float),
            ndt=None,
            max_ndt=max_ndt,
            peak_step_bound=peak_step_bound,
        )
        out.loc[g.index, "bound"] = bounds
        out.loc[g.index, "DT"] = dts
        out.loc[g.index, "rt_cutoff"] = cutoffs
    out["abs_bound"] = out["bound"].abs()
    out["rt_below_cutoff"] = out["RT"] < out["rt_cutoff"]
    return out


def get_stopping_model_trials(task_type, blocks, min_trial_number=10, verbose=True, data_dir=RAW_DATA_DIR):
    """
    Trials for stopping-model fits, following the paper's trial conventions.

    Loads the raw block numbering (``combine_snr=False``; OL and MX each have
    six blocks run in order 1-6) and keeps ``trial_number >= min_trial_number``
    (leaving out the start-of-block adaptation transient) and trials with a
    recorded choice (trials without one ran out of the block's step budget).
    No DT cutoff, no wall-hit exclusion, and positions are raw (no bias
    correction).

    Parameters
    ----------
    task_type : str
        'OL', 'MX', 'MXSC' or 'RC'.
    blocks : sequence of int
        Raw block_index values to keep, in presentation order (for 'RC', the
        block numbering of ``get_data_table``).
    min_trial_number : int
    verbose : bool
        Print the number of trials excluded by each criterion.
    data_dir : str or Path
        Top-level raw-data directory (see ``get_data_table``).

    Returns
    -------
    pd.DataFrame (get_data_table columns plus ``condition`` = 'B<block>' and
    ``task``).
    """
    blocks = list(blocks)
    d = get_data_table(task_type=task_type, data_dir=data_dir, combine_snr=False)
    d = d[d["block_index"].isin(blocks)]
    l_early = d["trial_number"] < min_trial_number
    l_nochoice = d["choice"].isna()
    if verbose:
        print(
            f"{task_type}: {len(d):,} trials in blocks {blocks}; excluded {l_early.sum():,} with "
            f"trial_number < {min_trial_number}, {(l_nochoice & ~l_early).sum():,} more with no choice; "
            f"{d['subject_index'].nunique()} subjects"
        )
    d = d[~l_early & ~l_nochoice].copy()
    d["condition"] = [f"B{b:.0f}" for b in d["block_index"]]
    d["task"] = task_type
    return d


def get_bound_residuals(
    data_table,
    fits,
    group_col="condition",
    num_reps=20,
    max_dt=10,
    min_sim_trials=20,
    knots=KNOTS,
    ndt_values=NDT_VALUES,
    rng=None,
):
    """
    Trial-by-trial deviation of the measured bound from the model's expected measured bound.

    Each subject x group is simulated ``num_reps`` times over its trials from
    its fitted (steady-state) parameters, and the simulated trials are run
    through the real-data bound inference (``infer_bounds_like_data``: same
    ``get_bounds`` call, congruence-based NDT and DT). The expected measured
    |bound| (and log |bound|) at each DT is the mean over simulated trials
    that pass the standard filter without a trial-number floor
    (``get_good_trial_array(min_trial_number=None)``: DT >= 2, no wall hit,
    RT cutoff) and have a nonzero bound. Overshoot, the DT assignment and the
    bound's within-trial time course are thus in the expectation, so the
    residual isolates deviations from the subject's steady state (e.g.
    adaptation at the start of a block).

    Parameters
    ----------
    data_table : pd.DataFrame
        Real trials with get_bounds' ``bound`` and ``DT`` (from ``get_data_table``), plus
        ``group_col``, ``snr``, ``step_std``, ``block_index``.
    fits : pd.DataFrame
        Output of fit_stopping_models with the same grouping.
    group_col : str
    num_reps : int
        Simulated repetitions of each real trial.
    max_dt : int
        DT values >= max_dt are pooled.
    min_sim_trials : int
        Expected values from fewer simulated trials are NaN (and so are those
        trials' residuals).
    knots, ndt_values : sequences
        Must match the fits.
    rng : np.random.Generator or None

    Returns
    -------
    pd.DataFrame (index of data_table) with ``expected_abs_bound``,
    ``expected_log_abs_bound``, ``bound_residual`` (|bound| - expected) and
    ``log_bound_residual`` (log |bound| - expected log |bound|). NaN where the
    trial's bound is missing or zero, or the expectation is undetermined.
    """
    if rng is None:
        rng = np.random.default_rng()
    have_fit = data_table.set_index(["subject_index", group_col]).index.isin(
        fits.loc[fits["bound_scale"].notna()].set_index(["subject_index", "group"]).index
    )
    d = data_table[have_fit & data_table["choice"].notna()]
    sim = simulate_stopping_data_table(
        d, fits, group_col=group_col, knots=knots, ndt_values=ndt_values, num_reps=num_reps, rng=rng
    )
    sim = infer_bounds_like_data(sim)
    ls = get_good_trial_array(sim, min_trial_number=None) & np.isfinite(sim["bound"]) & (sim["bound"] != 0)
    sim = sim[ls].assign(dt_bin=lambda t: t["DT"].clip(upper=max_dt), log_abs=lambda t: np.log(t["bound"].abs()))
    g = sim.groupby(["subject_index", group_col, "dt_bin"])
    expect = pd.DataFrame(
        {"expected_abs_bound": g["abs_bound"].mean(), "expected_log_abs_bound": g["log_abs"].mean(), "n_sim": g.size()}
    )
    expect.loc[expect["n_sim"] < min_sim_trials, ["expected_abs_bound", "expected_log_abs_bound"]] = np.nan

    key = pd.MultiIndex.from_arrays(
        [data_table["subject_index"], data_table[group_col], data_table["DT"].clip(upper=max_dt)]
    )
    e = expect.reindex(key)
    out = pd.DataFrame(
        {
            "expected_abs_bound": e["expected_abs_bound"].to_numpy(),
            "expected_log_abs_bound": e["expected_log_abs_bound"].to_numpy(),
        },
        index=data_table.index,
    )
    ab = data_table["bound"].abs().where(data_table["bound"] != 0)
    out["bound_residual"] = ab - out["expected_abs_bound"]
    with np.errstate(divide="ignore"):
        out["log_bound_residual"] = np.log(ab) - out["expected_log_abs_bound"]
    return out
