"""
Reward-rate-optimal (ideal-observer) bounds for the pigeon task, by dynamic programming.

Used to design the RC (reward change) task (task/RC; notebooks/design/Design_rcTask.ipynb):
which bound, step by step within a trial, maximizes coins per step in a step-budgeted
block whose reward may switch at a fixed step of every trial.

Observer
--------
Sees Petey's exact position x_t (no sensory noise), knows the step mean ``mu`` and SD
``sigma`` but not the direction (left/right equally likely), so after any path ending
at x_t

    P(the correct pile is right | x_t) = 1 / (1 + exp(-2 mu x_t / sigma^2)),

and x_t is a sufficient statistic. At each shown position t = 0..max_steps-1 it either
responds now (choosing the likelier side) or waits one more step; at t = max_steps the
trial times out (no choice, no coins). There is no non-decision time, and the wall at
+/-0.75 is ignored (the optimal bounds stay well inside it).

Rewards and costs
-----------------
A response made while position t is shown earns ``reward_pre`` = (gain, loss) if
t < switch_step and ``reward_post`` otherwise, the task's rule (a response is scored
with the coin values in force on the step it is made). Costs are in steps: one per
waited step, ``start_cost`` per trial, ``error_cost`` more after an error.

Objective
---------
A block is a step budget, so the objective is the long-run reward rate rho (coins per
step). By renewal-reward, rho is the rate at which a new trial is worth exactly nothing
once every step is charged rho: backward induction on V_t(x) = max(respond, wait) with

    respond_t(x) = g_t P_c(x) - (l_t + rho * error_cost) (1 - P_c(x)),
    wait_t(x)    = -rho + E[V_{t+1}(x') | x],

V_{max_steps} = 0, and rho found by bisection so that V_0(0) = rho * start_cost. The
optimal bound at step t is the smallest |x| at which responding is at least as good as
waiting (NaN where waiting is better at every position).

Transitions use a fixed position grid with the predictive step density (a mixture of
N(+mu, sigma) and N(-mu, sigma) weighted by the posterior), renormalized per row.

Mixtures of step means (``get_optimal_bounds_mixture``)
-------------------------------------------------------
For trials whose step mean is drawn from a known set {mu_k} (with probabilities w_k, each
direction equally likely; mu = 0 allowed, its correct side a coin flip), the posterior
after t steps ending at x is

    P(mu_k, +/- | x, t) proportional to w_k exp((+/- mu_k x - mu_k^2 t / 2) / sigma^2),

so it depends on (x, t), and the optimal policy is a bound that may change with t.
The predictive density of the next step mixes fixed Gaussian kernels N(+/- mu_k, sigma)
with these weights, so E[V_{t+1}(x') | x, t] needs only one product per signed mean.
Costs are those of Figure05S03's simulation: rho per waited step (the opportunity cost
of time; no other cost per step), ``start_cost`` steps per trial (the trial start plus
the mean non-decision time), ``error_cost`` more after an error; a trial still running
at ``max_steps`` ends with a forced response (the likelier side). ``evaluate_bound``
gives the reward rate of any given bound sequence with the same machinery, so the
optimal policy can be compared exactly with, e.g., the best flat bound
(``get_best_flat_bound``).

Known step-mean schedules (``get_optimal_bounds_schedule``)
-----------------------------------------------------------
For MXSC's SNR switches (Figure 6) the step mean changes at a known step (the countdown bar
shows it) while the direction stays, so the log posterior odds L_t = sum_k 2 mu_k s_k / sigma^2
weights each step by its own mean and the position is no longer sufficient. The program runs
on L instead (rules as in get_optimal_bounds; MXSC's are +1 / -1 coin, 1 start step, no error
step charge), giving a bound on |L|, i.e. on posterior accuracy. ``evaluate_schedule_bound``
gives the reward rate of a bound on position (what the stopping model fits) or on L under
the same schedule.

RC reward switches with a non-decision time (``get_best_rc_switch_bounds``)
--------------------------------------------------------------------------
For Figure 7, a decision at position k pays the post-switch reward when k + NDT >= switch_step
(the key press lands after the switch). ``get_rc_reward_schedule`` turns that rule, with the
subject's NDT distribution, into an expected (gain, loss) per decision step, which the dynamic
program takes in place of a single switch step (the observer is risk-neutral). As for SNR
switches, ``get_best_rc_switch_bounds`` compares the optimal policy with the best flat bound
and the best bound of the change-point stopping model's form at each lag.
"""

from __future__ import annotations

import functools

import numpy as np
import scipy.optimize
import scipy.stats

RC_STEP_MEAN = 0.01  # RC task: one difficulty for every block (MXSC's low SNR)
RC_STEP_STD = 0.05
RC_START_COST = 1  # steps charged to start each trial (as in MXSC)
RC_ERROR_COST = 15  # extra steps charged per error: the one cost that sets the optimal bound (Design_rcTask)
MAX_STEPS = 50  # trial length (timeout) in the task
X_HALF_WIDTH, X_POINTS = 1.2, 1201


def get_fixed_time_accuracy(step_mean, step_std, num_steps):
    """
    Accuracy of an ideal observer that chooses the side of the pigeon after a fixed number of steps.

    The position after n steps is N(n * mu, n * sigma^2), so P(correct) = Phi(mu * sqrt(n) / sigma).
    The paper's "ideal accuracy after 1 s" is this at 5 steps (200 ms per step in cohorts 1-3).

    Parameters
    ----------
    step_mean : float or array-like
        |Step mean| (mu).
    step_std : float or array-like
        Step SD (sigma).
    num_steps : int or array-like
        Steps observed.

    Returns
    -------
    float or numpy.ndarray
        P(correct).
    """
    return scipy.stats.norm.cdf(np.asarray(step_mean) * np.sqrt(num_steps) / np.asarray(step_std))


def _transition(x, mu, sigma):
    """Row-stochastic matrix of P(x' | x) on the grid, mixing the two drift directions by the posterior."""
    dx = x[1] - x[0]
    p_right = 1 / (1 + np.exp(-2 * mu * x / sigma**2))
    off = x[None, :] - x[:, None]
    trans = (
        p_right[:, None] * scipy.stats.norm.pdf(off, mu, sigma)
        + (1 - p_right)[:, None] * scipy.stats.norm.pdf(off, -mu, sigma)
    ) * dx
    return trans / trans.sum(1, keepdims=True), np.maximum(p_right, 1 - p_right)


def _backward_induction(rho, p_correct, trans, rewards, error_cost, max_steps, stop_given=None):
    """
    Value of a new trial at x = 0 (before the start cost) and the stop mask, for one reward rate rho.
    ``rewards`` is (max_steps, 2): (gain, loss) of a response at each shown position. With
    ``stop_given`` ((max_steps, n_x) bool) the policy is fixed instead of optimized.
    """
    v = np.zeros(p_correct.size)  # t = max_steps: timeout, no coins
    stop = np.zeros((max_steps, p_correct.size), bool)
    for tt in range(max_steps - 1, -1, -1):
        gain, loss = rewards[tt]
        respond = gain * p_correct - (loss + rho * error_cost) * (1 - p_correct)
        wait = -rho + trans @ v
        stop[tt] = respond >= wait if stop_given is None else stop_given[tt]
        v = np.where(stop[tt], respond, wait)
    return v[p_correct.size // 2], stop


@functools.lru_cache(maxsize=8)
def _rc_grid(step_mean, step_std):
    x = np.linspace(-X_HALF_WIDTH, X_HALF_WIDTH, X_POINTS)
    trans, p_correct = _transition(x, step_mean, step_std)
    return x, trans, p_correct


def get_rc_reward_schedule(
    reward_pre: tuple[float, float],
    reward_post: tuple[float, float] | None = None,
    switch_step: int | None = None,
    ndt_probs: dict | None = None,
    max_steps: int = MAX_STEPS,
) -> np.ndarray:
    """
    Expected (gain, loss) of a response decided at each position, for a reward switch.

    The task pays the post-switch reward for a key press at RT >= switch_step + 1, i.e. for a
    decision at position k with k + NDT >= switch_step. With no non-decision time (``ndt_probs``
    None) that is k >= switch_step, the rule of get_optimal_bounds; with an NDT distribution the
    reward of a decision at k is the mixture P(k + NDT >= switch_step) post + the rest pre. The
    ideal observer is risk-neutral, so the expected reward is all its dynamic program needs (the
    NDT's steps themselves go into the start cost).

    Parameters
    ----------
    reward_pre, reward_post : (gain, loss)
        Coins before and from the switch; ``reward_post`` None = no switch.
    switch_step : int or None
        The task's switch step (first shown position at which a press earns ``reward_post``).
    ndt_probs : dict or None
        {NDT in steps: probability}, e.g. {1: p, 2: 1 - p}; None = no NDT.
    max_steps : int
        Trial length.

    Returns
    -------
    (max_steps, 2) array
        Expected gain and loss of a response decided at positions 0..max_steps-1.
    """
    pre = np.asarray(reward_pre, float)
    if reward_post is None or switch_step is None:
        return np.tile(pre, (max_steps, 1))
    ndt_probs = {0: 1.0} if ndt_probs is None else ndt_probs
    k = np.arange(max_steps)
    p_post = sum(p * (k + ndt >= switch_step) for ndt, p in ndt_probs.items())
    return (1 - p_post)[:, None] * pre + p_post[:, None] * np.asarray(reward_post, float)


def _bound_to_stop(x, bound):
    """Stop mask of 'respond when |x| >= bound[t]' (NaN = never respond at that step)."""
    b = np.where(np.isnan(bound), np.inf, np.asarray(bound, float))
    return np.abs(x)[None, :] >= b[:, None] - 1e-12


def get_optimal_bounds(
    reward_pre: tuple[float, float],
    reward_post: tuple[float, float] | None = None,
    switch_step: int | None = None,
    step_mean: float = RC_STEP_MEAN,
    step_std: float = RC_STEP_STD,
    start_cost: float = RC_START_COST,
    error_cost: float = RC_ERROR_COST,
    max_steps: int = MAX_STEPS,
    n_bisect: int = 60,
    reward_schedule=None,
) -> tuple[float, np.ndarray]:
    """
    Reward-rate-maximizing bound at each step of a trial (see module docstring).

    Parameters
    ----------
    reward_pre : (gain, loss)
        Coins gained for a correct response and lost for an error before the switch.
    reward_post : (gain, loss) or None
        The same from ``switch_step`` on; None = no switch (``reward_pre`` throughout).
    switch_step : int or None
        First shown position index that earns ``reward_post``; None = no switch.
    step_mean, step_std : float
        Magnitude of Petey's step mean (direction unknown) and its SD, in screen units.
    start_cost, error_cost : float
        Steps charged to start each trial and, additionally, after each error.
    max_steps : int
        Trial length; a trial with no response by then times out with no coins.
    n_bisect : int
        Bisection iterations on the reward rate (60 halvings: machine precision).
    reward_schedule : (max_steps, 2) array or None
        (gain, loss) at each position (get_rc_reward_schedule, e.g. with a non-decision time);
        overrides ``reward_pre``, ``reward_post`` and ``switch_step``.

    Returns
    -------
    rho : float
        Optimal reward rate, coins per step.
    bound : (max_steps,) array
        Optimal bound (|position| at which to respond) at shown positions 0..max_steps-1,
        NaN where waiting is optimal at every position.
    """
    if reward_schedule is None:
        reward_schedule = get_rc_reward_schedule(reward_pre, reward_post, switch_step, max_steps=max_steps)
    rewards = np.asarray(reward_schedule, float)
    x, trans, p_correct = _rc_grid(step_mean, step_std)
    args = (p_correct, trans, rewards, error_cost, max_steps)
    lo, hi = 0.0, float(rewards[:, 0].max())  # rho can't exceed the largest gain per step
    for _ in range(n_bisect):
        rho = (lo + hi) / 2
        v0, _ = _backward_induction(rho, *args)
        lo, hi = (rho, hi) if v0 - rho * start_cost > 0 else (lo, rho)
    _, stop = _backward_induction(rho, *args)
    right = x >= 0
    bound = np.array([x[right][s[right]].min() if s[right].any() else np.nan for s in stop])
    return rho, bound


def evaluate_rc_bound(
    bound,
    reward_pre: tuple[float, float],
    reward_post: tuple[float, float] | None = None,
    switch_step: int | None = None,
    step_mean: float = RC_STEP_MEAN,
    step_std: float = RC_STEP_STD,
    start_cost: float = RC_START_COST,
    error_cost: float = RC_ERROR_COST,
    max_steps: int = MAX_STEPS,
    n_bisect: int = 60,
    reward_schedule=None,
) -> float:
    """
    Reward rate (coins per step) of a given bound policy under the rules of get_optimal_bounds.

    Parameters
    ----------
    bound : float or (max_steps,) array
        Respond when |position| >= bound[t] (a scalar is a flat bound; NaN = never respond at t).
    reward_pre, reward_post, switch_step, step_mean, step_std, start_cost, error_cost, max_steps, n_bisect
        As in get_optimal_bounds.
    reward_schedule : (max_steps, 2) array or None
        As in get_optimal_bounds.

    ``n_bisect`` is accepted for compatibility and unused: the rate of a fixed policy is solved exactly.

    Returns
    -------
    float
        Reward rate, coins per step (negative if the policy loses coins on average).
    """
    if reward_schedule is None:
        reward_schedule = get_rc_reward_schedule(reward_pre, reward_post, switch_step, max_steps=max_steps)
    rewards = np.asarray(reward_schedule, float)
    x, trans, p_correct = _rc_grid(step_mean, step_std)
    stop = _bound_to_stop(x, np.broadcast_to(np.asarray(bound, float), (max_steps,)))
    args = (p_correct, trans, rewards, error_cost, max_steps, stop)
    # With the policy fixed, the value of a new trial is linear in rho, V0(rho) = A - rho * B (A: expected
    # coins, B: expected steps charged after the start), so two passes give the root of V0 = rho * start_cost
    # exactly; the bisection of get_optimal_bounds is needed only when the policy depends on rho.
    a, _ = _backward_induction(0.0, *args)
    a_minus_b, _ = _backward_induction(1.0, *args)
    return float(a / (a - a_minus_b + start_cost))


def get_rc_policy_outcomes(
    bound,
    step_mean: float = RC_STEP_MEAN,
    step_std: float = RC_STEP_STD,
    start_cost: float = RC_START_COST,
    error_cost: float = RC_ERROR_COST,
    max_steps: int = MAX_STEPS,
    budget: int = 1000,
) -> dict:
    """
    Outcomes of a bound policy: accuracy, steps per trial and trials per step budget.

    Propagates the density of Petey's position (drifting toward the correct side) through the
    policy on the same grid as get_optimal_bounds; a response at shown position t has waited t
    steps, a timeout max_steps.

    Parameters
    ----------
    bound : float or (max_steps,) array
        As in evaluate_rc_bound.
    step_mean, step_std, start_cost, error_cost, max_steps
        As in get_optimal_bounds.
    budget : int
        Steps per block.

    Returns
    -------
    dict with ``p_correct``, ``p_error``, ``p_timeout`` (per trial), ``accuracy`` (correct among
    responses), ``steps_waited`` (mean), ``steps_per_trial`` (waited + start + error charge),
    ``trials_per_block`` (budget / steps_per_trial) and ``p_respond_by_step`` ((max_steps,) cumulative
    probability of having responded by each shown position).
    """
    x, _, _ = _rc_grid(step_mean, step_std)
    stop = _bound_to_stop(x, np.broadcast_to(np.asarray(bound, float), (max_steps,)))
    kernel = scipy.stats.norm.pdf(x[None, :] - x[:, None], step_mean, step_std)
    kernel /= kernel.sum(1, keepdims=True)
    p = np.zeros(x.size)
    p[x.size // 2] = 1.0
    p_correct = p_error = steps = 0.0
    p_stop = np.zeros(max_steps)
    for tt in range(max_steps):
        m = p * stop[tt]
        tie = 0.5 * m[x == 0].sum()  # a response at the midpoint is a coin flip
        p_correct += m[x > 0].sum() + tie
        p_error += m[x < 0].sum() + tie
        p_stop[tt] = m.sum()
        steps += tt * p_stop[tt]
        p = (p - m) @ kernel
    p_timeout = p.sum()
    steps += max_steps * p_timeout
    steps_per_trial = steps + start_cost + error_cost * p_error
    return {
        "p_correct": p_correct,
        "p_error": p_error,
        "p_timeout": p_timeout,
        "accuracy": p_correct / max(p_correct + p_error, 1e-300),
        "steps_waited": steps,
        "steps_per_trial": steps_per_trial,
        "trials_per_block": budget / steps_per_trial,
        "p_respond_by_step": np.cumsum(p_stop),
    }


# Mixtures of step means (zero-SNR trials allowed); defaults are Figure05S03's task.
MIX_STEP_STD = 0.15
MIX_MAX_STEPS = 300
MIX_X_HALF_WIDTH, MIX_DX = 4.0, 0.01


class _MixtureModel:
    """Grid, kernels and per-step posterior quantities for a mixture of step means."""

    def __init__(self, step_means, weights, step_std, max_steps, x_half_width, dx):
        means = np.asarray(step_means, float)
        w = np.asarray(weights, float)
        if means.shape != w.shape or np.any(means < 0) or np.any(w < 0):
            raise ValueError("step_means and weights must be non-negative and the same length.")
        w = w / w.sum()
        # integer multiples of dx, so x = 0 is on the grid exactly (a bound of 0: respond at once)
        n_half = round(x_half_width / dx)
        self.x = dx * np.arange(-n_half, n_half + 1)
        self.max_steps = max_steps
        # Signed means: (+mu, weight w/2) and (-mu, w/2); mu = 0 once with weight w.
        signed, sw = [], []
        for mu, wk in zip(means, w):
            if mu == 0:
                signed.append(0.0)
                sw.append(wk)
            else:
                signed += [mu, -mu]
                sw += [wk / 2, wk / 2]
        self.signed = np.array(signed)
        self.sw = np.array(sw)
        off = self.x[None, :] - self.x[:, None]
        self.kernels = []
        for m in self.signed:
            k = scipy.stats.norm.pdf(off, m, step_std)
            self.kernels.append(k / k.sum(1, keepdims=True))  # renormalized: mass beyond the grid edge
        self.var = step_std**2
        self.post = np.stack([self.posterior(t) for t in range(max_steps + 1)])
        self.pc = np.stack([self.p_correct(p) for p in self.post])

    def posterior(self, t):
        """(n_signed, n_x) posterior over signed means after t steps, at each grid position."""
        logp = (
            np.log(np.maximum(self.sw, 1e-300))[:, None]
            + (self.signed[:, None] * self.x[None, :] - 0.5 * self.signed[:, None] ** 2 * t) / self.var
        )
        logp -= logp.max(0, keepdims=True)
        p = np.exp(logp)
        return p / p.sum(0, keepdims=True)

    def p_correct(self, post):
        """P(the likelier side is correct): mu > 0 favors right, mu < 0 left, mu = 0 is a coin flip."""
        right = post[self.signed > 0].sum(0) + 0.5 * post[self.signed == 0].sum(0)
        return np.maximum(right, 1 - right)


def _mixture_values(model, rho, gain, loss, error_cost, bound=None):
    """
    Backward induction for one reward rate rho: value of a new trial at x = 0 (before the start
    cost) and the stop mask. With ``bound`` given, the policy is fixed (respond when |x| >= bound[t]).
    """
    n = model.x.size
    stop = np.ones((model.max_steps + 1, n), bool)  # forced response at max_steps
    v = gain * model.pc[-1] - (loss + rho * error_cost) * (1 - model.pc[-1])
    for tt in range(model.max_steps - 1, -1, -1):
        pc = model.pc[tt]
        respond = gain * pc - (loss + rho * error_cost) * (1 - pc)
        wait = -rho + sum(p * (k @ v) for p, k in zip(model.post[tt], model.kernels))
        s = respond >= wait if bound is None else np.abs(model.x) >= bound[tt]
        if tt == 0:
            s = np.zeros(n, bool)  # no response before the first step
        stop[tt] = s
        v = np.where(s, respond, wait)
    return v[n // 2], stop


def _solve_rho(model, gain, loss, error_cost, start_cost, bound=None, n_bisect=45):
    lo, hi = -float(loss) - 1e-9, float(gain)  # a fixed policy can lose coins on average
    for _ in range(n_bisect):
        rho = (lo + hi) / 2
        v0, _ = _mixture_values(model, rho, gain, loss, error_cost, bound)
        lo, hi = (rho, hi) if v0 - rho * start_cost > 0 else (lo, rho)
    return (lo + hi) / 2


def get_optimal_bounds_mixture(
    step_means,
    weights,
    gain: float = 1.0,
    loss: float = 0.0,
    error_cost: float = 0.0,
    start_cost: float = 1.0,
    step_std: float = MIX_STEP_STD,
    max_steps: int = MIX_MAX_STEPS,
    x_half_width: float = MIX_X_HALF_WIDTH,
    dx: float = MIX_DX,
) -> tuple[float, np.ndarray]:
    """
    Reward-rate-optimal bound at each step when the step mean is drawn from a mixture.

    Parameters
    ----------
    step_means, weights : sequences of float
        Magnitudes of the possible step means (0 allowed: zero-SNR trials) and their
        probabilities (normalized); each direction is equally likely.
    gain, loss : float
        Coins gained for a correct response and lost for an error.
    error_cost : float
        Extra steps charged after an error (the step penalty).
    start_cost : float
        Steps charged per trial besides the decision steps: the trial start (1 in the task)
        plus the mean non-decision time.
    step_std : float
        SD of each step, in screen units.
    max_steps : int
        Steps after which the observer must respond.
    x_half_width, dx : float
        Position grid (screen units).

    Returns
    -------
    rho : float
        Optimal reward rate, coins per step.
    bound : (max_steps + 1,) array
        Optimal bound (|position| at which to respond) at steps 0..max_steps; NaN where
        waiting is optimal at every position on the grid (always at step 0).
    """
    model = _MixtureModel(step_means, weights, step_std, max_steps, x_half_width, dx)
    rho = _solve_rho(model, gain, loss, error_cost, start_cost)
    _, stop = _mixture_values(model, rho, gain, loss, error_cost)
    right = model.x >= 0
    bound = np.array([model.x[right][s[right]].min() if s[right].any() else np.nan for s in stop])
    return rho, bound


def evaluate_bound(
    bound,
    step_means,
    weights,
    gain: float = 1.0,
    loss: float = 0.0,
    error_cost: float = 0.0,
    start_cost: float = 1.0,
    step_std: float = MIX_STEP_STD,
    max_steps: int = MIX_MAX_STEPS,
    x_half_width: float = MIX_X_HALF_WIDTH,
    dx: float = MIX_DX,
) -> float:
    """
    Reward rate (coins per step) of responding at the first step t >= 1 with |x| >= bound[t]
    (forced response at ``max_steps``), on the same grid and rules as get_optimal_bounds_mixture.

    ``bound`` is a scalar (flat bound) or an array over steps 0..max_steps (step 0 is ignored:
    no response before the first step).
    """
    model = _MixtureModel(step_means, weights, step_std, max_steps, x_half_width, dx)
    b = np.broadcast_to(np.asarray(bound, float), (max_steps + 1,)).copy()
    b[0] = np.inf
    return _solve_rho(model, gain, loss, error_cost, start_cost, bound=b)


def get_best_flat_bound(
    step_means,
    weights,
    gain: float = 1.0,
    loss: float = 0.0,
    error_cost: float = 0.0,
    start_cost: float = 1.0,
    step_std: float = MIX_STEP_STD,
    max_steps: int = MIX_MAX_STEPS,
    x_half_width: float = MIX_X_HALF_WIDTH,
    dx: float = MIX_DX,
    bound_min: float = 0.0,
    bound_max: float = 1.2,
    n_coarse: int = 13,
    n_golden: int = 16,
) -> tuple[float, float]:
    """
    Best flat bound and its reward rate, on the same grid and rules as get_optimal_bounds_mixture.

    A coarse scan of ``n_coarse`` bounds between ``bound_min`` and ``bound_max`` brackets the
    best one, and ``n_golden`` golden-section steps refine it within the neighboring scan
    points (the reward rate of a flat bound is unimodal in the cases checked; the scan guards
    against a poor bracket).

    Returns
    -------
    bound : float
        Best flat bound (|position|).
    rho : float
        Its reward rate, coins per step.
    """
    model = _MixtureModel(step_means, weights, step_std, max_steps, x_half_width, dx)

    def rate(b):
        seq = np.full(max_steps + 1, b)
        seq[0] = np.inf
        return _solve_rho(model, gain, loss, error_cost, start_cost, bound=seq)

    grid = np.linspace(bound_min, bound_max, n_coarse)
    rates = np.array([rate(b) for b in grid])
    i = int(np.argmax(rates))
    lo, hi = grid[max(i - 1, 0)], grid[min(i + 1, n_coarse - 1)]
    g = (np.sqrt(5) - 1) / 2
    x1, x2 = hi - g * (hi - lo), lo + g * (hi - lo)
    f1, f2 = rate(x1), rate(x2)
    for _ in range(n_golden):
        if f1 < f2:
            lo, x1, f1 = x1, x2, f2
            x2 = lo + g * (hi - lo)
            f2 = rate(x2)
        else:
            hi, x2, f2 = x2, x1, f1
            x1 = hi - g * (hi - lo)
            f1 = rate(x1)
    best = max([(rates[i], grid[i]), (f1, x1), (f2, x2)])
    return float(best[1]), float(best[0])


# Known step-mean schedules (MXSC's SNR switches): the mean changes at a fixed step, direction kept.
MXSC_STEP_MEANS = (0.01, 0.03)  # low, high SNR (task/MXSC/Resources/PigeonTaskConditions.xlsx)
MXSC_STEP_STD = 0.05
MXSC_START_COST = 1  # steps charged to start each trial; no coin or step charge for starting otherwise
MXSC_ERROR_COST = 0  # MXSC charges an error 1 coin, no steps
LOG_ODDS_HALF_WIDTH, DLOG_ODDS = 8.0, 0.01


def get_switch_step_means(step_mean_pre, step_mean_post, switch_step, max_steps=MAX_STEPS):
    """
    Step-mean schedule of an SNR-switch trial, as in the MXSC task.

    The task draws step k (the step that produces shown position k, k = 1..max_steps) with the
    post-switch mean once k >= ``switch_step`` (the stopping model's ``change_point``), keeping
    the trial's direction.

    Parameters
    ----------
    step_mean_pre, step_mean_post : float
        |Step mean| before and from the switch on.
    switch_step : int or None
        First step drawn with ``step_mean_post``; None = no switch.
    max_steps : int
        Trial length.

    Returns
    -------
    (max_steps,) array
        Mean of steps 1..max_steps (entry t is the step from shown position t to t + 1).
    """
    k = np.arange(1, max_steps + 1)
    if switch_step is None:
        return np.full(max_steps, float(step_mean_pre))
    return np.where(k >= switch_step, float(step_mean_post), float(step_mean_pre))


def _log_odds_grid(half_width, dl):
    n_half = round(half_width / dl)
    return dl * np.arange(-n_half, n_half + 1)  # L = 0 exactly on the grid


def _increment_moments(step_mean, step_std, scale):
    """Mean and SD of one step of the tracked variable (toward the correct side): position or log odds."""
    if scale == "position":
        return step_mean, step_std
    return 2 * step_mean**2 / step_std**2, 2 * step_mean / step_std


def _schedule_kernel(z, drift, sd, p_right=None):
    """Row-stochastic P(z' | z) on the grid: drift toward the right (or mixed by ``p_right``); sd 0 = stay."""
    if sd == 0:
        return np.eye(z.size)
    off = z[None, :] - z[:, None]
    if p_right is None:
        k = scipy.stats.norm.pdf(off, drift, sd)
    else:
        k = p_right[:, None] * scipy.stats.norm.pdf(off, drift, sd) + (1 - p_right)[:, None] * scipy.stats.norm.pdf(
            off, -drift, sd
        )
    return k / k.sum(1, keepdims=True)  # renormalized: mass beyond the grid edge


@functools.lru_cache(maxsize=4)
def _drift_kernel(scale, step_mean, step_std, half_width, dz):
    """Cached _schedule_kernel toward the right (the forward evaluator's only kernels)."""
    return _schedule_kernel(_log_odds_grid(half_width, dz), *_increment_moments(step_mean, step_std, scale))


def get_optimal_bounds_schedule(
    step_means,
    step_std: float = MXSC_STEP_STD,
    gain: float = 1.0,
    loss: float = 1.0,
    start_cost: float = MXSC_START_COST,
    error_cost: float = MXSC_ERROR_COST,
    n_bisect: int = 60,
    log_odds_half_width: float = LOG_ODDS_HALF_WIDTH,
    dlog_odds: float = DLOG_ODDS,
) -> tuple[float, np.ndarray]:
    """
    Reward-rate-optimal bound, in log posterior odds, for a known schedule of step means.

    The observer sees Petey's exact position, knows the step SD and the mean of every step
    (e.g. an SNR switch at a known step: ``get_switch_step_means``) but not the direction,
    which is the same for the whole trial. With step k drawn from N(+/- mu_k, sigma), the log
    odds that the correct side is right after t steps is

        L_t = sum_k 2 mu_k s_k / sigma^2,

    a mu-weighted sum, so once the mean changes the position x_t = sum_k s_k is no longer
    sufficient but L_t is. Each step adds N(+/- 2 mu_k^2 / sigma^2, 2 mu_k / sigma) to L, with
    P(right | L) = 1 / (1 + exp(-L)), so the dynamic program of get_optimal_bounds runs on L
    instead of x (same rules: respond at shown position t = 0..max_steps-1 or wait; timeout at
    max_steps with no coins; one step per wait, ``start_cost`` per trial, ``error_cost`` more
    after an error; rho by bisection). A constant schedule reproduces get_optimal_bounds, whose
    bound is x* = sigma^2 L* / (2 mu).

    Parameters
    ----------
    step_means : (max_steps,) array-like
        |Mean| of steps 1..max_steps (entry t moves the shown position from t to t + 1); 0 allowed.
    step_std : float
        Step SD, screen units.
    gain, loss : float
        Coins gained for a correct response and lost for an error.
    start_cost, error_cost : float
        Steps charged to start each trial (add the mean non-decision time to model it as a
        per-trial delay) and, additionally, after each error.
    n_bisect : int
        Bisection iterations on the reward rate.
    log_odds_half_width, dlog_odds : float
        Log-odds grid.

    Returns
    -------
    rho : float
        Optimal reward rate, coins per step.
    bound : (max_steps,) array
        Optimal bound on |L| at shown positions 0..max_steps-1 (NaN = wait at every L). The
        posterior accuracy at the bound is 1 / (1 + exp(-bound)); before any change of the step
        mean it equals the position bound sigma^2 bound / (2 mu).
    """
    step_means = np.asarray(step_means, float)
    log_odds = _log_odds_grid(log_odds_half_width, dlog_odds)
    p_right = 1 / (1 + np.exp(-log_odds))
    kernels = {
        m: _schedule_kernel(log_odds, *_increment_moments(m, step_std, "log_odds"), p_right=p_right)
        for m in np.unique(step_means)
    }
    p_correct = np.maximum(p_right, 1 - p_right)
    n_mid = log_odds.size // 2

    def values(rho):
        v = np.zeros(log_odds.size)  # timeout: no coins
        stop = np.zeros((step_means.size, log_odds.size), bool)
        respond = gain * p_correct - (loss + rho * error_cost) * (1 - p_correct)
        for tt in range(step_means.size - 1, -1, -1):
            wait = -rho + kernels[step_means[tt]] @ v
            stop[tt] = respond >= wait
            v = np.where(stop[tt], respond, wait)
        return v[n_mid], stop

    lo, hi = 0.0, float(gain)
    for _ in range(n_bisect):
        rho = (lo + hi) / 2
        v0, _ = values(rho)
        lo, hi = (rho, hi) if v0 - rho * start_cost > 0 else (lo, rho)
    _, stop = values(rho)
    right = log_odds >= 0
    bound = np.array([log_odds[right][s[right]].min() if s[right].any() else np.nan for s in stop])
    return rho, bound


def evaluate_schedule_bound(
    bound,
    step_means,
    scale: str = "position",
    step_std: float = MXSC_STEP_STD,
    gain: float = 1.0,
    loss: float = 1.0,
    start_cost: float = MXSC_START_COST,
    error_cost: float = MXSC_ERROR_COST,
    half_width: float | None = None,
    dz: float | None = None,
) -> dict:
    """
    Outcomes and reward rate of a bound policy for a known schedule of step means.

    Propagates the density of the tracked variable (drifting toward the correct side) through
    the policy "respond at shown position t once |z_t| >= bound[t]", z = position or log odds
    (see get_optimal_bounds_schedule); timeout at max_steps with no coins. The reward rate is
    the renewal ratio coins per trial / steps per trial. A position bound is what the stopping
    model fits; a log-odds bound is what the ideal observer uses, so its rate here reproduces
    get_optimal_bounds_schedule's rho.

    Parameters
    ----------
    bound : float or (max_steps,) array
        Bound on |z| at shown positions 0..max_steps-1 (scalar = flat; NaN = never respond at t).
    step_means : (max_steps,) array-like
        As in get_optimal_bounds_schedule.
    scale : {'position', 'log_odds'}
        What the bound applies to.
    step_std, gain, loss, start_cost, error_cost
        As in get_optimal_bounds_schedule.
    half_width, dz : float or None
        Grid of z; None = (1.2, 0.001) for position, (LOG_ODDS_HALF_WIDTH, DLOG_ODDS) for log odds.

    Returns
    -------
    dict with ``reward_rate`` (coins per step), ``p_correct``, ``p_error``, ``p_timeout`` (per
    trial), ``accuracy`` (correct among responses), ``steps_waited`` (mean), ``steps_per_trial``
    (waited + start + error charge) and ``p_respond_by_step`` ((max_steps,) cumulative).
    """
    if scale not in ("position", "log_odds"):
        raise ValueError("scale must be 'position' or 'log_odds'.")
    step_means = np.asarray(step_means, float)
    max_steps = step_means.size
    if half_width is None:
        half_width = X_HALF_WIDTH if scale == "position" else LOG_ODDS_HALF_WIDTH
    if dz is None:
        dz = 2 * X_HALF_WIDTH / (X_POINTS - 1) if scale == "position" else DLOG_ODDS
    z = _log_odds_grid(half_width, dz)
    kernels = {m: _drift_kernel(scale, float(m), step_std, half_width, dz) for m in np.unique(step_means)}
    # Fraction of each grid cell that stops: 1 at |z| >= bound, 0 one cell inside, linear between, so the
    # rate is continuous in an off-grid bound (an on-grid bound gives the hard rule of _bound_to_stop).
    b = np.where(np.isnan(np.broadcast_to(np.asarray(bound, float), (max_steps,))), np.inf, bound)
    stop = np.clip((np.abs(z)[None, :] - b[:, None]) / dz + 1, 0.0, 1.0)
    p = np.zeros(z.size)
    p[z.size // 2] = 1.0
    p_correct = p_error = steps = 0.0
    p_stop = np.zeros(max_steps)
    for tt in range(max_steps):
        m = p * stop[tt]
        tie = 0.5 * m[z == 0].sum()  # a response at the midpoint is a coin flip
        p_correct += m[z > 0].sum() + tie
        p_error += m[z < 0].sum() + tie
        p_stop[tt] = m.sum()
        steps += tt * p_stop[tt]
        p = (p - m) @ kernels[step_means[tt]]
    p_timeout = p.sum()
    steps += max_steps * p_timeout
    steps_per_trial = steps + start_cost + error_cost * p_error
    return {
        "reward_rate": (gain * p_correct - loss * p_error) / steps_per_trial,
        "p_correct": p_correct,
        "p_error": p_error,
        "p_timeout": p_timeout,
        "accuracy": p_correct / max(p_correct + p_error, 1e-300),
        "steps_waited": steps,
        "steps_per_trial": steps_per_trial,
        "p_respond_by_step": np.cumsum(p_stop),
    }


def get_switch_form_bound(level, slope, level_post, step_at, ramp_steps=5, max_steps=MAX_STEPS):
    """
    Position bound in the stopping model's change-point form (no elapsed-time shape).

    ``level`` up to a ramp over the last ``ramp_steps`` positions before ``step_at``, multiplied
    there by exp(slope * 1), ..., exp(slope * ramp_steps) (the offsets of pigeon.stopping's
    integer ``pre_slope_anchor``, cut short when ``step_at`` <= ``ramp_steps``), then
    ``level_post`` from position ``step_at`` on.

    Parameters
    ----------
    level, slope, level_post : float
        Pre-switch level, ramp slope of the log bound per step, post-switch level.
    step_at : int
        First position with ``level_post`` (the switch step plus a lag).
    ramp_steps : int
        Ramp length; 0 = no ramp.
    max_steps : int
        Trial length.

    Returns
    -------
    (max_steps,) array
        Bound at shown positions 0..max_steps-1.
    """
    j = np.arange(max_steps)
    off = np.maximum(j - step_at + ramp_steps + 1, 0) if ramp_steps > 0 else np.zeros(max_steps)
    return np.where(j < step_at, level * np.exp(slope * off), level_post)


def get_best_flat_schedule_bound(
    step_means,
    step_std: float = MXSC_STEP_STD,
    gain: float = 1.0,
    loss: float = 1.0,
    start_cost: float = MXSC_START_COST,
    error_cost: float = MXSC_ERROR_COST,
    level_min: float = 1e-3,
) -> tuple[float, float]:
    """
    Best flat position bound for a known step-mean schedule, and its reward rate.

    Bounded scalar search on the log bound, in [``level_min``, 1.2], with
    evaluate_schedule_bound (the grid and rules of get_optimal_bounds_schedule). A constant
    schedule gives the fixed-block reference for a switch block.

    Parameters
    ----------
    step_means : (max_steps,) array-like
        Step-mean schedule (get_switch_step_means; a constant array for no switch).
    step_std, gain, loss, start_cost, error_cost : float
        As in get_optimal_bounds_schedule.
    level_min : float
        Smallest bound searched.

    Returns
    -------
    bound : float
        Best flat bound (|position|).
    rho : float
        Its reward rate, coins per step.
    """
    kw = {"step_std": step_std, "gain": gain, "loss": loss, "start_cost": start_cost, "error_cost": error_cost}
    step_means = np.asarray(step_means, float)
    res = scipy.optimize.minimize_scalar(
        lambda lb: -evaluate_schedule_bound(np.exp(lb), step_means, **kw)["reward_rate"],
        bounds=(np.log(level_min), np.log(1.2)),
        method="bounded",
        options={"xatol": 1e-4},
    )
    return float(np.exp(res.x)), -float(res.fun)


def get_best_switch_bounds(
    step_means,
    switch_step: int,
    lags=(-2, -1, 0, 1, 2),
    ramp_steps: int = 5,
    step_std: float = MXSC_STEP_STD,
    gain: float = 1.0,
    loss: float = 1.0,
    start_cost: float = MXSC_START_COST,
    error_cost: float = MXSC_ERROR_COST,
    level_min: float = 1e-3,
) -> dict:
    """
    Ideal observer around a known switch: optimal policy, best flat and best stopping-model-form bound.

    For an observer that sees Petey's exact position, compares (1) the reward-rate-optimal policy
    (get_optimal_bounds_schedule, a bound on log odds), (2) the best flat position bound and
    (3) the best position bound of the change-point stopping model's form
    (get_switch_form_bound: level, ramp over the last ``ramp_steps`` steps, post level), with the
    step at ``switch_step`` + lag for each lag; level, slope and post level by Nelder-Mead on
    log levels from the best flat bound.

    Parameters
    ----------
    step_means : (max_steps,) array-like
        Step-mean schedule (get_switch_step_means).
    switch_step : int
        Switch step (first post-switch position).
    lags : sequence of int
        Lags of the bound step relative to ``switch_step``.
    ramp_steps : int
        Ramp length of the form bound.
    step_std, gain, loss, start_cost, error_cost
        As in get_optimal_bounds_schedule.
    level_min : float
        Smallest level searched (screen units; a bound of 0 means respond at once).

    Returns
    -------
    dict with ``rho_optimal``, ``bound_log_odds`` (optimal policy), ``bound_optimal_position``
    (its position equivalent, exact before the switch, NaN from it on), ``rho_flat``,
    ``flat_bound``, ``form`` (DataFrame-ready list of dicts per lag: ``lag``, ``level``,
    ``slope``, ``level_post``, ``rho``) and ``best_lag``.
    """
    step_means = np.asarray(step_means, float)
    max_steps = step_means.size
    kw = {"step_std": step_std, "gain": gain, "loss": loss, "start_cost": start_cost, "error_cost": error_cost}
    rho_opt, bound_l = get_optimal_bounds_schedule(step_means, **kw)
    pre = np.arange(max_steps) < switch_step
    bound_x = np.where(pre, step_std**2 * bound_l / (2 * step_means[0]), np.nan)

    def rate(bound):
        return evaluate_schedule_bound(bound, step_means, **kw)["reward_rate"]

    flat, rho_flat = get_best_flat_schedule_bound(step_means, level_min=level_min, **kw)
    form = _best_form_bounds(rate, flat, switch_step, lags, ramp_steps, level_min, max_steps)
    return {
        "rho_optimal": rho_opt,
        "bound_log_odds": bound_l,
        "bound_optimal_position": bound_x,
        "rho_flat": rho_flat,
        "flat_bound": flat,
        "form": form,
        "best_lag": max(form, key=lambda f: f["rho"])["lag"],
    }


def _best_form_bounds(rate, flat, switch_step, lags, ramp_steps, level_min, max_steps):
    """Best stopping-model-form bound (level, ramp slope, post level) at each lag, by Nelder-Mead on log levels."""
    form = []
    for lag in lags:
        step_at = switch_step + lag

        def neg(p, step_at=step_at):
            lv, sl, lp = np.maximum(p[0], np.log(level_min)), p[1], np.maximum(p[2], np.log(level_min))
            return -rate(get_switch_form_bound(np.exp(lv), sl, np.exp(lp), step_at, ramp_steps, max_steps))

        best = None
        for slope0 in (-0.2, 0.0, 0.2):  # Nelder-Mead is local: start below, at and above a flat ramp
            r = scipy.optimize.minimize(
                neg,
                [np.log(flat), slope0, np.log(flat)],
                method="Nelder-Mead",
                options={"xatol": 1e-4, "fatol": 1e-9, "maxiter": 2000},
            )
            best = r if best is None or r.fun < best.fun else best
        lv, sl, lp = best.x
        form.append(
            {
                "lag": lag,
                "level": float(np.exp(max(lv, np.log(level_min)))),
                "slope": float(sl),
                "level_post": float(np.exp(max(lp, np.log(level_min)))),
                "rho": float(-best.fun),
            }
        )
    return form


def get_best_flat_rc_bound(
    reward_schedule,
    step_mean: float = RC_STEP_MEAN,
    step_std: float = RC_STEP_STD,
    start_cost: float = RC_START_COST,
    error_cost: float = RC_ERROR_COST,
    level_min: float = 1e-3,
) -> tuple[float, float]:
    """
    Best flat position bound under an RC reward schedule, and its reward rate.

    Bounded scalar search on the log bound, in [``level_min``, 1.2], with evaluate_rc_bound.

    Parameters
    ----------
    reward_schedule : (max_steps, 2) array
        From get_rc_reward_schedule (constant for a fixed block).
    step_mean, step_std, start_cost, error_cost : float
        As in get_optimal_bounds.
    level_min : float
        Smallest bound searched.

    Returns
    -------
    bound : float
        Best flat bound (|position|).
    rho : float
        Its reward rate, coins per step.
    """
    rewards = np.asarray(reward_schedule, float)
    kw = {
        "step_mean": step_mean,
        "step_std": step_std,
        "start_cost": start_cost,
        "error_cost": error_cost,
        "max_steps": len(rewards),
        "reward_schedule": rewards,
    }
    res = scipy.optimize.minimize_scalar(
        lambda lb: -evaluate_rc_bound(np.exp(lb), None, **kw),
        bounds=(np.log(level_min), np.log(1.2)),
        method="bounded",
        options={"xatol": 1e-4},
    )
    return float(np.exp(res.x)), -float(res.fun)


def get_best_rc_switch_bounds(
    reward_schedule,
    switch_step: int,
    lags=(-2, -1, 0, 1, 2),
    ramp_steps: int = 5,
    step_mean: float = RC_STEP_MEAN,
    step_std: float = RC_STEP_STD,
    start_cost: float = RC_START_COST,
    error_cost: float = RC_ERROR_COST,
    level_min: float = 1e-3,
) -> dict:
    """
    Ideal observer around a known reward switch (RC): optimal, best flat and best model-form bound.

    The RC counterpart of get_best_switch_bounds: the step mean is constant, so position is
    sufficient and the optimal policy is a position bound (get_optimal_bounds); the form bound
    (get_switch_form_bound: level, ramp over the last ``ramp_steps`` steps, post level) steps at
    decision step ``switch_step`` + lag, for each lag, as the change-point stopping model does.

    Parameters
    ----------
    reward_schedule : (max_steps, 2) array
        Expected (gain, loss) per decision step (get_rc_reward_schedule, with the subject's NDT).
    switch_step : int
        The task's switch step (the stopping model's ``change_point``).
    lags : sequence of int
        Lags of the bound step relative to ``switch_step``.
    ramp_steps : int
        Ramp length of the form bound.
    step_mean, step_std, start_cost, error_cost : float
        As in get_optimal_bounds.
    level_min : float
        Smallest level searched.

    Returns
    -------
    dict with ``rho_optimal``, ``bound_optimal_position`` (the optimal bound at every position),
    ``rho_flat``, ``flat_bound``, ``form`` (list of dicts per lag: ``lag``, ``level``, ``slope``,
    ``level_post``, ``rho``) and ``best_lag``.
    """
    rewards = np.asarray(reward_schedule, float)
    max_steps = len(rewards)
    kw = {
        "step_mean": step_mean,
        "step_std": step_std,
        "start_cost": start_cost,
        "error_cost": error_cost,
        "max_steps": max_steps,
        "reward_schedule": rewards,
    }
    rho_opt, bound_x = get_optimal_bounds(None, **kw)

    def rate(bound):
        return evaluate_rc_bound(bound, None, **kw)

    flat, rho_flat = get_best_flat_rc_bound(rewards, step_mean, step_std, start_cost, error_cost, level_min=level_min)
    form = _best_form_bounds(rate, flat, switch_step, lags, ramp_steps, level_min, max_steps)
    return {
        "rho_optimal": rho_opt,
        "bound_optimal_position": bound_x,
        "rho_flat": rho_flat,
        "flat_bound": flat,
        "form": form,
        "best_lag": max(form, key=lambda f: f["rho"])["lag"],
    }
