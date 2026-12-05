"""Reward-rate moments of bound policies for an ideal participant (Figure 7).

Simulates, with pigeon.incentives.get_reward_moments (no sensory noise, bound
variability, guesses or lapses), the per-trial coin and step moments that give
each policy's reward rate and how well one block of it can be told from the
best policy's:

- penalty: flat bounds BOUNDS in the online task (step SD 0.15) at each SNR
  (step means 0.05 and 0.15), scored with each penalty rule (BLOCK_DEFAULTS
  1-3: none, 4 coins, 30 steps), with each cohort's NDT distribution (mean
  fitted P(NDT = 1) in stopping_fits_main.pkl: OL blocked, MX mixed SNR).
  Mixed-SNR blocks are the half-and-half mixture of the two SNRs' moments
  (done in the notebook).
- change_point: the change blocks of the reward-change (RC: +1/-1 -> +3/-3 or
  the reverse, 15 steps per error) and SNR-change (MXSC: step mean 0.01 -> 0.03
  or the reverse, +/-1 coin) tasks (step SD 0.05, 1000-step blocks), at every
  switch step a participant had. The policies are the step model's (Figures 5
  and 6) for an ideal participant: a flat bound before the switch and another
  from position cp + lag on. The pre-switch bound is ``level`` x the best flat
  bound of the matched fixed block (B1 for B3, B2 for B4; also simulated here),
  the post-switch bound is ``step`` x the pre-switch bound, for every level in
  LEVELS, step in STEPS and lag in LAGS. A response pays the post-switch reward
  (RC) when its last shown position (position at the bound + NDT) is at or after
  cp, and the step mean changes (MXSC) from the step producing position cp on,
  as in pigeon.stopping.simulate_stopping_trials. A trial costs RT steps (which
  include the trial-start step) + 15 per RC error, as in the tasks. NDT: mean
  fitted P(NDT = 1) of the best-lag step fits (pigeon.cp_models.get_best_step_fits).

Writes data/processed/reward_incentives.pkl. Run from the project root (penalty
part about 25 minutes, change-point part about 20 minutes on 18 cores):

    uv run python scripts/run_reward_incentives.py > data/processed/reward_incentives.log 2>&1

``--part penalty`` or ``--part change_point`` reruns one part and keeps the other
from the existing file.
"""

import argparse
import pickle
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from pigeon.cp_models import CHANGE_BLOCKS, get_best_step_fits, load_cp_model_fits
from pigeon.incentives import get_reward_moments, get_reward_rate_dprime
from pigeon.simulation import BLOCK_DEFAULTS
from pigeon.stopping import get_mean_ndt_probs, get_stopping_model_trials

OUT = Path("data/processed/reward_incentives.pkl")
SEED = 20261018
MAX_STEPS = 50

# Online task (cohorts 1 and 2)
STEP_STD = 0.15
SNR_MEANS = {"low": 0.05, "high": 0.15}
BOUNDS = np.round(np.arange(0.01, 0.82, 0.01), 2)  # to Figure 7's axis edge
PENALTY_RULES = [BLOCK_DEFAULTS[b] for b in (1, 2, 3)]
NUM_TRIALS = 500_000

# Change-point tasks (cohorts 4 and 5)
CP_STEP_STD = 0.05
CP_STEPS_PER_BLOCK = 1000
_RC_LOW, _RC_HIGH = {"coins_gained": 1, "coins_lost": 1}, {"coins_gained": 3, "coins_lost": 3}
_SC = {"coins_gained": 1, "coins_lost": 1, "steps_lost": 0}
# task: {block: (step mean pre, step mean post, reward rule)}; fixed blocks have no switch
CP_DESIGNS = {
    "RC": {
        "B1": (0.01, 0.01, {**_RC_LOW, "steps_lost": 15}),
        "B2": (0.01, 0.01, {**_RC_HIGH, "steps_lost": 15}),
        "B3": (0.01, 0.01, {**_RC_LOW, "steps_lost": 15, "coins_gained_post": 3, "coins_lost_post": 3}),
        "B4": (0.01, 0.01, {**_RC_HIGH, "steps_lost": 15, "coins_gained_post": 1, "coins_lost_post": 1}),
    },
    "MXSC": {"B1": (0.01, 0.01, _SC), "B2": (0.03, 0.03, _SC), "B3": (0.01, 0.03, _SC), "B4": (0.03, 0.01, _SC)},
}
FIXED_BOUNDS = np.round(np.arange(0.005, 0.8, 0.005), 3)  # for the fixed blocks' best flat bound
LEVELS = 2.0 ** np.arange(-5, 6.01, 0.25)  # pre-switch bound / fixed-block best bound, 1/32 to 64
STEPS = 2.0 ** np.arange(-6, 5.01, 0.25)  # post-switch / pre-switch bound, 1/64 to 32
LAGS = (-2, -1, 0, 1, 2)
NUM_TRIALS_CP = 200_000


def log(msg):
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {msg}", flush=True)


def _penalty(args):
    task, snr, ndt_probs, seed = args
    m = get_reward_moments(
        SNR_MEANS[snr], BOUNDS, STEP_STD, ndt_probs, PENALTY_RULES, NUM_TRIALS, MAX_STEPS, np.random.default_rng(seed)
    )
    return (task, snr), m


def _fixed_block(args):
    task, block, ndt_probs, seed = args
    mean, _, rule = CP_DESIGNS[task][block]
    m = get_reward_moments(
        mean, FIXED_BOUNDS, CP_STEP_STD, ndt_probs, [rule], NUM_TRIALS_CP, MAX_STEPS, np.random.default_rng(seed)
    )[0]
    rho, _ = get_reward_rate_dprime(m, CP_STEPS_PER_BLOCK)
    return (task, block), float(FIXED_BOUNDS[np.argmax(rho)])


def _change_point(args):
    task, block, cp, fixed_bound, ndt_probs, seed = args
    pre, post, rule = CP_DESIGNS[task][block]
    j = np.arange(1, MAX_STEPS)  # positions 1..MAX_STEPS - 1
    means = np.where(j < cp, pre, post)  # the step producing position cp is the first post-switch step
    b_pre = fixed_bound * LEVELS[:, None, None, None]
    b_post = b_pre * STEPS[None, :, None, None]
    after = j[None, None, None, :] >= cp + np.asarray(LAGS)[None, None, :, None]
    bounds = np.where(after, b_post, b_pre).reshape(-1, len(j))
    m = get_reward_moments(
        means,
        bounds,
        CP_STEP_STD,
        ndt_probs,
        [rule],
        NUM_TRIALS_CP,
        MAX_STEPS,
        np.random.default_rng(seed),
        switch_position=cp if task == "RC" else None,
    )[0]
    return (task, block, cp), m.reshape(len(LEVELS), len(STEPS), len(LAGS), 5).astype(np.float32)


def _ndt_probs(fits):
    """Cohort-mean NDT probabilities for NDT = 1, 2, ... (simulate_reward_incentives draws NDT from 1 up)."""
    ndt = get_mean_ndt_probs(fits)
    if sorted(ndt) != list(range(1, len(ndt) + 1)):
        raise ValueError(f"NDT support must be 1..n; got {sorted(ndt)}")
    return tuple(ndt[v] for v in sorted(ndt))


def run_penalty(ex):
    main_fits = pd.read_pickle("data/processed/stopping_fits_main.pkl")
    ndt = {task: _ndt_probs(main_fits[main_fits.task == task]) for task in ("OL", "MX")}
    log(f"penalty P(NDT = 1, 2, ...): {ndt}")
    jobs = [(task, snr, ndt[task], SEED + k) for k, (task, snr) in enumerate((t, s) for t in ndt for s in SNR_MEANS)]
    t0 = time.time()
    penalty = dict(ex.map(_penalty, jobs))
    log(f"penalty blocks: {len(jobs)} jobs ({(time.time() - t0) / 60:.1f} min)")
    return {
        "penalty": penalty,
        "bounds": BOUNDS,
        "steps_per_block": BLOCK_DEFAULTS[1]["steps_per_block"],
        "ndt_probs": ndt,
    }


def run_change_point(ex):
    ndt, switch_steps = {}, []
    for task in CP_DESIGNS:
        fits = get_best_step_fits(load_cp_model_fits(task))
        ndt[task] = _ndt_probs(fits)
        d = get_stopping_model_trials(task, [3, 4], verbose=False)
        s = d.groupby(["subject_index", "block_index"]).change_point.first().rename("switch_step").reset_index()
        switch_steps.append(s.assign(task=task, group="B" + s.block_index.astype(int).astype(str)))
    switch_steps = pd.concat(switch_steps, ignore_index=True)[["task", "group", "subject_index", "switch_step"]]
    log(f"change-point P(NDT = 1, 2, ...): {ndt}")

    t0 = time.time()
    fixed_jobs = [
        (task, fb, ndt[task], SEED + 7 * k)
        for k, (task, fb) in enumerate((t, b) for t in CP_DESIGNS for b in ("B1", "B2"))
    ]
    fixed = dict(ex.map(_fixed_block, fixed_jobs))
    log(f"fixed-block best flat bounds: {fixed}")
    jobs = []
    for task in CP_DESIGNS:
        for k, (cb, fb) in enumerate(CHANGE_BLOCKS.items()):
            for cp in sorted(switch_steps.query("task == @task and group == @cb").switch_step.unique()):
                seed = SEED + 10_000 * (task == "RC") + 1000 * k + int(cp)
                jobs.append((task, cb, int(cp), fixed[(task, fb)], ndt[task], seed))
    moments = {}
    for key, m in ex.map(_change_point, jobs):
        moments[key] = m
        if len(moments) % 10 == 0:
            log(f"  {len(moments)} / {len(jobs)} (task, block, switch step) jobs ({(time.time() - t0) / 60:.1f} min)")
    log(f"change-point blocks: {len(jobs)} jobs ({(time.time() - t0) / 60:.1f} min)")
    return {
        "change_point": moments,
        "switch_steps": switch_steps,
        "fixed_bound": fixed,
        "levels": LEVELS,
        "steps": STEPS,
        "lags": LAGS,
        "cp_steps_per_block": CP_STEPS_PER_BLOCK,
        "cp_ndt_probs": ndt,
    }


def main(part):
    out = {}
    if part != "all" and OUT.exists():
        with open(OUT, "rb") as f:
            out = pickle.load(f)
    with ProcessPoolExecutor() as ex:
        if part in ("all", "penalty"):
            out.update(run_penalty(ex))
        if part in ("all", "change_point"):
            for stale in ("cp_designs", "bounds_cp", "ratios", "slopes", "change_points"):  # old change-point layout
                out.pop(stale, None)
            out.update(run_change_point(ex))
    with open(OUT, "wb") as f:
        pickle.dump(out, f)
    log(f"wrote {OUT}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--part", choices=("all", "penalty", "change_point"), default="all")
    main(parser.parse_args().part)
