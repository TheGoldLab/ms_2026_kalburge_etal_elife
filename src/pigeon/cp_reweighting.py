"""
Bound change or evidence reweighting after a change point (Figure 7, SNR-change task).

In the SNR-change task the step mean changes within a trial (0.01 -> 0.03 in B3, 0.03 -> 0.01
in B4), so one unit of position after the change carries ``w`` = 3 (B3) or 1/3 (B4) times the
log-likelihood ratio (LLR) it carried before. An observer with a fixed threshold on the LLR then
uses, in position units, the decision variable

    DV = x_pre + w (x_j - x_pre) = w x_j + (1 - w) x_pre,

x_j = position at step j and x_pre = the last position before the change (index
``change_point - 1``; ``change_point`` is the first position drawn with the new step mean). On
average that acts like a position bound divided by w, so the step model of the change-point
model set (pigeon.cp_models) would fit it as a bound step. The two differ trial by trial: a
position bound ignores x_pre, and the LLR observer does not. This module measures how much x_pre
matters, holding the current position fixed, for stopping and for choice:

- Stopping (discrete-time hazard): rows = post-change steps j = cp .. min(k, cp + max_post_steps)
  of trials whose decision step k is at or after cp; ``stop`` = (j == k).
  logit P(stop at j) ~ subject intercepts + b_a |x_j| + b_p x_pre sign(x_j) + t + t^2 + log j,
  t = j - cp. ``r_stop`` = b_p / b_a.
- Choice: one row per such trial. logit P(right) ~ subject intercepts + c_x x_k + c_p x_pre.
  ``r_choice`` = c_p / c_x.

Each ratio is the weight of the pre-change position relative to the current one. Pure LLR
reweighting gives (1 - w) / w: -2/3 in B3 and +2 in B4. A pure position bound does not give 0,
because trial-to-trial bound variability selects (a trial that went far without stopping
probably has a high bound), so the data are compared with simulations from each subject's
fitted step model (the null) and from the same fits with the bound applied to the reweighted DV
(scripts/run_cp_reweighting_test.py, via simulate_stopping_trials' ``post_gain``). The test is
the B3 - B4 difference of each ratio: reweighting moves the two blocks in opposite directions,
and anything common to both (selection, recency, the NDT rule) cancels. The RC task, with no
change in evidence quality, is the control.

The decision step is k = RT - 1 - NDT, with NDT per subject the value the subject's fit makes
most likely (``ndt_p<v>`` columns; ties go to the shorter NDT); the same rule is applied to data
and simulations.
"""

import numpy as np
import pandas as pd
import scipy.optimize
import scipy.special

MAX_POST_STEPS = 15  # post-change steps per trial in the stopping regression
CHANGE_BLOCK_GAINS = {3: 3.0, 4: 1 / 3}  # SNR-change task: post / pre step mean (0.03/0.01, 0.01/0.03)
STATS = ("r_stop", "r_choice")


def get_decision_ndt(fits: pd.DataFrame) -> pd.Series:
    """
    Per-subject NDT (steps) used to find the decision step: the most likely fitted NDT value.

    Parameters
    ----------
    fits : pd.DataFrame
        Stopping-model fit rows with ``subject_index`` and ``ndt_p<v>`` columns (e.g. get_best_step_fits).

    Returns
    -------
    pd.Series of int indexed by subject_index (ties go to the shorter NDT).
    """
    from .stopping import get_ndt_probs

    return get_ndt_probs(fits).idxmax(axis=1).astype(int)


def get_reweighting_design(
    data_table: pd.DataFrame, ndt: pd.Series, max_post_steps: int = MAX_POST_STEPS
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Hazard and choice regression rows for change-point trials decided at or after the change.

    Trials are skipped if they have no change point, a change point below 2 (no pre-change
    position after the start), or a decision step before the change point.

    Parameters
    ----------
    data_table : pd.DataFrame
        Trials with ``subject_index``, ``block_index``, ``steps``, ``RT``, ``choice`` (0/1) and
        ``change_point`` (0 or NaN = none), as from get_stopping_model_trials or
        simulate_stopping_trials.
    ndt : pd.Series
        Per-subject NDT in steps (get_decision_ndt).
    max_post_steps : int
        Last post-change step offset (t = j - cp) included in the hazard rows.

    Returns
    -------
    hazard : pd.DataFrame
        One row per post-change step: ``subj``, ``block``, ``a`` = |x_j|, ``p`` = x_pre sign(x_j)
        (sign(0) taken as +1), ``t`` = j - cp, ``j``, ``stop`` (bool).
    choice : pd.DataFrame
        One row per trial: ``subj``, ``block``, ``x`` = x_k, ``p`` = x_pre, ``choice``.
    """
    hz, ch = [], []
    cols = ["subject_index", "block_index", "steps", "RT", "choice", "change_point"]
    for subj, block, steps, rt, choice, cp in data_table[cols].itertuples(index=False):
        if not np.isfinite(cp) or cp < 2:
            continue
        cp = int(cp)
        k = int(rt) - 1 - int(ndt[subj])
        if k < cp:
            continue
        x = np.asarray(steps, float)
        x_pre = x[cp - 1]
        js = np.arange(cp, min(k, cp + max_post_steps) + 1)
        sgn = np.sign(x[js])
        sgn[sgn == 0] = 1
        hz.append(
            pd.DataFrame(
                {
                    "subj": subj,
                    "block": block,
                    "a": np.abs(x[js]),
                    "p": x_pre * sgn,
                    "t": js - cp,
                    "j": js,
                    "stop": js == k,
                }
            )
        )
        ch.append((subj, block, x[k], x_pre, choice))
    hazard = (
        pd.concat(hz, ignore_index=True) if hz else pd.DataFrame(columns=["subj", "block", "a", "p", "t", "j", "stop"])
    )
    return hazard, pd.DataFrame(ch, columns=["subj", "block", "x", "p", "choice"])


def _fit_logit_group_intercepts(X: np.ndarray, y: np.ndarray, groups: np.ndarray) -> np.ndarray:
    """Maximum-likelihood logistic regression with one intercept per group; returns the shared coefficients."""
    g = pd.factorize(groups)[0]
    Z = np.column_stack([np.eye(g.max() + 1)[g], X])

    def nll(b):
        eta = Z @ b
        return np.sum(np.logaddexp(0, eta) - y * eta), Z.T @ (scipy.special.expit(eta) - y)

    b = scipy.optimize.minimize(nll, np.zeros(Z.shape[1]), jac=True, method="L-BFGS-B").x
    return b[g.max() + 1 :]


def get_reweighting_stats(hazard: pd.DataFrame, choice: pd.DataFrame, block: int) -> dict:
    """
    Pre-change weight ratios for one block (see the module docstring for the regressions).

    Parameters
    ----------
    hazard, choice : pd.DataFrame
        From get_reweighting_design.
    block : int
        block_index of the change block (3 or 4).

    Returns
    -------
    dict with the coefficients ``b_a``, ``b_p``, ``c_x``, ``c_p``, the ratios ``r_stop`` = b_p / b_a
    and ``r_choice`` = c_p / c_x, and the row counts ``n_hazard``, ``n_stop``, ``n_choice``.
    """
    h = hazard[hazard["block"] == block]
    t = h["t"].to_numpy(float)
    X = np.column_stack([h["a"], h["p"], t, t**2, np.log(h["j"].to_numpy(float))])
    bh = _fit_logit_group_intercepts(X, h["stop"].to_numpy(float), h["subj"].to_numpy())
    c = choice[choice["block"] == block]
    bc = _fit_logit_group_intercepts(c[["x", "p"]].to_numpy(float), c["choice"].to_numpy(float), c["subj"].to_numpy())
    return {
        "b_a": bh[0],
        "b_p": bh[1],
        "r_stop": bh[1] / bh[0],
        "c_x": bc[0],
        "c_p": bc[1],
        "r_choice": bc[1] / bc[0],
        "n_hazard": len(h),
        "n_stop": int(h["stop"].sum()),
        "n_choice": len(c),
    }


def get_reweighting_bootstrap(
    hazard: pd.DataFrame, choice: pd.DataFrame, blocks=(3, 4), n_boot: int = 300, rng=None
) -> pd.DataFrame:
    """
    Subject bootstrap of the weight ratios and of their first-minus-second-block difference.

    Subjects are resampled with replacement; a subject drawn twice gets two intercepts.

    Parameters
    ----------
    hazard, choice : pd.DataFrame
        From get_reweighting_design.
    blocks : (int, int)
        The two change blocks; the difference is blocks[0] - blocks[1] (B3 rises - B4 falls).
    n_boot : int
    rng : np.random.Generator or None

    Returns
    -------
    pd.DataFrame, one row per resample x block (``block`` = each block, or 'diff'), with
    ``boot``, ``block``, ``r_stop``, ``r_choice``.
    """
    if rng is None:
        rng = np.random.default_rng()
    subs = np.unique(choice["subj"])
    hz_by = dict(tuple(hazard.groupby("subj")))
    ch_by = dict(tuple(choice.groupby("subj")))
    out = []
    for bb in range(n_boot):
        pick = rng.choice(subs, len(subs))
        hb = pd.concat([hz_by[s].assign(subj=i) for i, s in enumerate(pick) if s in hz_by], ignore_index=True)
        cb = pd.concat([ch_by[s].assign(subj=i) for i, s in enumerate(pick)], ignore_index=True)
        r = {b: get_reweighting_stats(hb, cb, b) for b in blocks}
        for b in blocks:
            out.append({"boot": bb, "block": b, **{k: r[b][k] for k in STATS}})
        out.append({"boot": bb, "block": "diff", **{k: r[blocks[0]][k] - r[blocks[1]][k] for k in STATS}})
    return pd.DataFrame(out)


def summarize_reweighting_test(results: pd.DataFrame, boot: pd.DataFrame, blocks=(3, 4)) -> pd.DataFrame:
    """
    Data (with bootstrap 95% CI) next to the null and reweighting simulations, per ratio and block.

    Parameters
    ----------
    results : pd.DataFrame
        One row per source x rep x block with ``source`` ('data', 'null', 'reweight'), ``rep``,
        ``block`` and the STATS columns (scripts/run_cp_reweighting_test.py).
    boot : pd.DataFrame
        get_reweighting_bootstrap on the data.
    blocks : (int, int)

    Returns
    -------
    pd.DataFrame indexed by (stat, block) with ``data``, ``ci_low``, ``ci_high``, ``null_mean``,
    ``null_sd``, ``reweight_mean``, ``reweight_sd`` (block 'diff' = blocks[0] - blocks[1], per rep
    for the simulations).
    """
    rows = []
    for stat in STATS:
        piv = results.pivot_table(index=["source", "rep"], columns="block", values=stat)
        piv["diff"] = piv[blocks[0]] - piv[blocks[1]]
        for b in (*blocks, "diff"):
            v = piv[b]
            ci = np.percentile(boot.loc[boot["block"].astype(str) == str(b), stat], [2.5, 97.5])
            rows.append(
                {
                    "stat": stat,
                    "block": b,
                    "data": v.loc["data"].iloc[0],
                    "ci_low": ci[0],
                    "ci_high": ci[1],
                    "null_mean": v.loc["null"].mean(),
                    "null_sd": v.loc["null"].std(),
                    "reweight_mean": v.loc["reweight"].mean(),
                    "reweight_sd": v.loc["reweight"].std(),
                }
            )
    return pd.DataFrame(rows).set_index(["stat", "block"])
