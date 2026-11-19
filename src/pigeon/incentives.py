"""
Reward-rate incentives: how well a participant could tell a bound policy from the best one (Figure 8).

Question
--------
For a block with a given step budget and reward rules, how much does the reward rate
depend on the bound, relative to the block-to-block noise in the reward rate a
participant actually experiences? A policy whose reward rate cannot be told from the
best one's within a block gives the participant no usable signal to move away from it.

Simulation (``get_reward_moments``)
-----------------------------------
An ideal participant: no sensory noise, no trial-to-trial bound variability, guesses
or lapses. Each trial is a 1-D random walk with a known mean at each step (positive:
right is correct); the participant responds at the first position j >= 1 at which
|x_j| >= theta_j (theta is the policy: a flat bound, or any bound sequence over the
trial), choosing the side x_j is on. The trial accounting is simulate_trials's: the
response comes NDT steps later (NDT drawn from ``ndt_probs``, limited so the trial
fits in ``max_steps``), the trial costs RT = j + NDT + 1 steps (including the
trial-start step), and a trial that never reaches the bound ends at ``max_steps``
with no choice and no coins. A correct choice earns ``coins_gained``; an error loses
``coins_lost`` coins and costs ``steps_lost`` more steps. With a reward switch (RC
task, ``switch_position``), a response shown at or after the switch earns the rule's
post-switch coins instead; RT is then the whole cost of a trial, as in the task (its
steps_count grows by RT + steps_lost per trial). The bound walls of the task
(+/-0.75 in the online task) are ignored, as in Figures 4 and 5.

Every policy is applied to the same simulated walks, so differences between policies
are much more precise than each policy's reward rate on its own. The result is, per
policy, the first and second moments of a trial's coins c and steps t:
E[c], E[t], E[c^2], E[ct], E[t^2]. Moments are linear in the trial mixture, so the
moments of a block that interleaves trial types (e.g. two SNRs, half each) are the
weighted average of the types' moments.

Reward rate and discriminability (``get_reward_rate_dprime``)
--------------------------------------------------------------
By renewal-reward, the long-run reward rate is rho = E[c] / E[t] (coins per step).
Over a block of S steps (about S / E[t] trials) the measured reward rate is
approximately normal with variance

    Var(rho_hat) = E[(c - rho t)^2] / (S E[t]),

the delta-method variance of a ratio of sums. Comparing a policy with the best one,
each played for one block,

    d' = (rho_best - rho) / sqrt(Var_best + Var),

so the better policy comes out ahead in a fraction Phi(d') of such comparisons.
d' grows with the square root of experience, so 1 / d'^2 is the number of blocks of
each policy needed to reach d' = 1 (Figure 8's color scale).

RC task scoring (``score_rc_trials``)
-------------------------------------
Scores simulated stopping-model trials (pigeon.stopping.simulate_stopping_trials) under
the reward-change task's rules, for its simulations (scripts/run_rc_power.py): a trial
with no commit by the timeout uses ``max_steps`` steps and earns nothing; otherwise it uses RT + ``start_cost`` steps, plus
``error_cost`` per error, and earns the coins in force at its last shown position
(index RT - 1): the post-switch reward from position ``switch_step`` on.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .ideal_observer import MAX_STEPS, RC_ERROR_COST, RC_START_COST

MOMENT_NAMES = ("c", "t", "c2", "ct", "t2")  # order of the last axis of the moments


def get_reward_moments(
    step_means,
    bounds,
    step_std,
    ndt_probs,
    rules,
    num_trials: int = 200_000,
    max_steps: int = 50,
    rng=None,
    switch_position: int | None = None,
) -> np.ndarray:
    """
    Per-trial coin and step moments of bound policies, by simulation (ideal participant).

    Parameters
    ----------
    step_means : float or (max_steps - 1,) array
        Mean of each step (step j produces position j); positive means right is correct.
        An array gives a mean that changes within the trial (a change point).
    bounds : (n_policies,) or (n_policies, max_steps - 1) array
        Flat bounds, or a bound at each position 1..max_steps - 1 per policy.
    step_std : float
        SD of each step.
    ndt_probs : sequence of float
        Probabilities of a non-decision time of 1, 2, ... steps.
    rules : sequence of dict
        Reward rules (keys ``coins_gained``, ``coins_lost``, ``steps_lost``, as in
        pigeon.simulation.BLOCK_DEFAULTS; with ``switch_position``, also
        ``coins_gained_post`` and ``coins_lost_post``); all are scored on the same trials.
    num_trials : int
        Simulated trials, shared by all policies and rules.
    max_steps : int
        Trial length (steps); a trial still running ends with no choice.
    rng : np.random.Generator or None
    switch_position : int or None
        A reward switch (RC task): a response whose last shown position (RT - 1 =
        position at the bound + NDT) is at or after ``switch_position`` earns the rule's
        ``_post`` coins. None = no switch.

    Returns
    -------
    (n_rules, n_policies, 5) array
        E[c], E[t], E[c^2], E[ct], E[t^2] per rule and policy (coins c and steps t of a
        trial; order MOMENT_NAMES).
    """
    if rng is None:
        rng = np.random.default_rng()
    n_pos = max_steps - 1  # positions 1..max_steps - 1 can trigger a response (simulate_trials)
    means = np.broadcast_to(np.asarray(step_means, float), (n_pos,))
    bounds = np.asarray(bounds, float)
    if bounds.ndim == 1:
        bounds = np.repeat(bounds[:, None], n_pos, axis=1)
    if bounds.shape[1] != n_pos:
        raise ValueError(f"bounds must have {n_pos} positions per policy, not {bounds.shape[1]}.")
    ndt_probs = np.asarray(ndt_probs, float)
    x = np.cumsum(rng.normal(means, step_std, (num_trials, n_pos)), axis=1)
    abs_x = np.abs(x).astype(np.float32)
    right = x > 0
    ndt = rng.choice(np.arange(1, len(ndt_probs) + 1), size=num_trials, p=ndt_probs / ndt_probs.sum())
    rows = np.arange(num_trials)

    out = np.empty((len(rules), len(bounds), 5))
    for pi, theta in enumerate(bounds.astype(np.float32)):
        crossed = abs_x >= theta
        hit = crossed.any(axis=1)
        pos = crossed.argmax(axis=1) + 1  # first position at the bound (meaningful where hit)
        rt = np.where(hit, np.minimum(pos + ndt + 1, max_steps), max_steps)
        correct = hit & right[rows, pos - 1]
        error = hit & ~correct
        post = np.zeros(num_trials, bool) if switch_position is None else hit & (pos + ndt >= switch_position)
        for ri, r in enumerate(rules):
            gain = np.where(post, r.get("coins_gained_post", r["coins_gained"]), r["coins_gained"])
            loss = np.where(post, r.get("coins_lost_post", r["coins_lost"]), r["coins_lost"])
            c = gain * correct - loss * error
            t = rt + r["steps_lost"] * error
            out[ri, pi] = c.mean(), t.mean(), (c * c).mean(), (c * t).mean(), (t * t.astype(float)).mean()
    return out


def get_reward_rate_dprime(moments, steps_per_block: int) -> tuple[np.ndarray, np.ndarray]:
    """
    Reward rate of each policy and its discriminability from the best one within one block.

    Parameters
    ----------
    moments : (..., 5) array
        Output of get_reward_moments (or a mixture of outputs) over any grid of policies.
    steps_per_block : int
        Step budget of a block.

    Returns
    -------
    rho : (...) array
        Reward rate, coins per step.
    dprime : (...) array
        (rho_best - rho) / sqrt(Var_best + Var), with Var the variance of one block's
        measured reward rate; 0 at the best policy (over the whole grid).
    """
    c, t, c2, ct, t2 = np.moveaxis(np.asarray(moments, float), -1, 0)
    rho = c / t
    var = (c2 - 2 * rho * ct + rho**2 * t2) / (steps_per_block * t)
    i_best = np.unravel_index(np.argmax(rho), rho.shape)
    return rho, (rho[i_best] - rho) / np.sqrt(var[i_best] + var)


def get_model_reward_moments(
    fit_row: pd.Series,
    step_mean: float,
    step_std: float,
    bound_scales,
    rule: dict,
    num_trials: int = 50_000,
    max_steps: int = MAX_STEPS,
    seed: int = 0,
) -> np.ndarray:
    """
    Per-trial coin and step moments of pivot bounds for one participant's fitted stopping model.

    The participant counterpart of get_reward_moments (Figure 8–figure supplement 1): each
    pivot bound in ``bound_scales`` replaces the fit's ``bound_scale``, and everything else
    (bound variability, knee time course, guesses, lapses, anticipations, sensory noise, NDT)
    stays at the fit, simulated with pigeon.stopping.simulate_stopping_trials (task walls
    included). Trials are scored as in get_reward_moments: RT steps (which include the
    trial-start step) plus ``steps_lost`` per error; a trial with no commit by ``max_steps``
    uses ``max_steps`` steps and earns nothing.

    Parameters
    ----------
    fit_row : pd.Series
        One row of a stopping-model fit table (e.g. stopping_fits_main.pkl).
    step_mean, step_std : float
        Step mean magnitude (direction drawn 50/50 per trial) and SD.
    bound_scales : (n_policies,) array
        Pivot bounds to simulate.
    rule : dict
        Reward rule (``coins_gained``, ``coins_lost``, ``steps_lost``; as in
        pigeon.simulation.BLOCK_DEFAULTS).
    num_trials : int
        Simulated trials per bound.
    max_steps : int
        Timeout (steps).
    seed : int
        Seed of every bound's simulation: all bounds see the same walks, noise, guesses and
        NDTs (common random numbers), so differences between bounds are precise.

    Returns
    -------
    (n_policies, 5) array
        E[c], E[t], E[c^2], E[ct], E[t^2] per bound (order MOMENT_NAMES).
    """
    from .stopping import KNEE_PARAMS, KNOTS, get_fit_ndt, simulate_stopping_trials

    log_g = tuple(float(fit_row.get(f"log_g_k{k}", 0.0)) for k in KNOTS)
    out = np.empty((len(bound_scales), 5))
    for bi, bound in enumerate(np.asarray(bound_scales, float)):
        sim = simulate_stopping_trials(
            num_trials,
            step_mean,
            step_std,
            bound,
            fit_row["bound_cv"],
            fit_row["guess_rate"],
            fit_row["lapse_rate"],
            fit_row["anticipation_rate"],
            fit_row["sensory_std"],
            knee_shape=tuple(fit_row[c] for c in KNEE_PARAMS),
            log_g=log_g if any(log_g) else None,
            **get_fit_ndt(fit_row),
            max_steps=max_steps + 3,  # a commit after step max_steps ('cap') is a timeout
            rng=np.random.default_rng(seed),
        )
        s = score_rc_trials(
            sim,
            0,
            ((rule["coins_gained"], rule["coins_lost"]),) * 2,
            start_cost=0,
            error_cost=rule["steps_lost"],
            max_steps=max_steps,
        )
        c, t = s["coins"].to_numpy(float), s["steps_used"].to_numpy(float)
        out[bi] = c.mean(), t.mean(), (c * c).mean(), (c * t).mean(), (t * t).mean()
    return out


def score_rc_trials(
    sim_table: pd.DataFrame,
    switch_step: int,
    reward,
    start_cost: float = RC_START_COST,
    error_cost: float = RC_ERROR_COST,
    max_steps: int = MAX_STEPS,
) -> pd.DataFrame:
    """
    Steps used and coins earned by simulated trials under the RC task's rules.

    Parameters
    ----------
    sim_table : pd.DataFrame
        Output of pigeon.stopping.simulate_stopping_trials, simulated with a walk longer
        than ``max_steps`` (e.g. ``max_steps + 3``) so that a 'cap' commit marks a trial
        with no response by the timeout.
    switch_step : int
        Position index from which the post-switch reward applies (0 = never, as in a
        fixed block).
    reward : ((gain_pre, loss_pre), (gain_post, loss_post))
        Coins won per correct and lost per error, before and after the switch.
    start_cost, error_cost : float
        Steps charged to start each trial and per error.
    max_steps : int
        Timeout (steps).

    Returns
    -------
    pd.DataFrame with columns ``timeout``, ``steps_used`` and ``coins``, one row per
    trial (index of ``sim_table``).
    """
    timeout = (sim_table["commit_type"] == "cap").to_numpy()
    rt = sim_table["RT"].to_numpy()
    error = (sim_table["correct"].to_numpy() == 0) & ~timeout
    (gain_pre, loss_pre), (gain_post, loss_post) = reward
    post = (switch_step > 0) & (rt - 1 >= switch_step)
    gain, loss = np.where(post, gain_post, gain_pre), np.where(post, loss_post, loss_pre)
    return pd.DataFrame(
        {
            "timeout": timeout,
            "steps_used": np.where(timeout, max_steps, rt) + start_cost + error_cost * error,
            "coins": np.where(timeout, 0, np.where(error, -loss, gain)),
        },
        index=sim_table.index,
    )
