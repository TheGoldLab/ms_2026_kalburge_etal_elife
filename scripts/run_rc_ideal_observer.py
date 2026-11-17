"""Ideal observer around each subject's reward switch (RC, Figure 6), per subject and change block.

The RC counterpart of run_cp_ideal_observer.py. For each subject and change block (B3 LowHigh:
+1 / -1 coin, then +3 / -3; B4 HighLow: the reverse; step mean 0.01, SD 0.05 throughout), at the
subject's own switch step, pigeon.ideal_observer.get_best_rc_switch_bounds gives, for an observer
that sees Petey's exact position:

- the reward-rate-optimal policy (dynamic programming on position, which is sufficient here
  because the step mean never changes);
- the best flat position bound;
- the best position bound of the change-point stopping model's form: a pre-switch level, a ramp
  of the log bound over the last 5 steps before the bound step, and a post-switch level, with
  the bound step at decision step switch + lag, lag -2..+2 (as in run_stopping_fits_cp_models.py).

The task's rules: a key press at RT >= switch + 1 earns the post-switch reward, i.e. a decision at
step k pays it when k + NDT >= switch, so the reward of a decision at k is the mixture over the
subject's fitted NDT distribution (from the change-point model set's step model at the subject's
best lag; pigeon.ideal_observer.get_rc_reward_schedule). Steps charged per trial besides
the decision steps: 1 (trial start) plus the mean NDT; 15 more per error; a 50-step timeout with no
coins.

Writes data/processed/rc_ideal_observer.pkl: one row per subject x block x lag with the form-bound
parameters and rate (``level``, ``slope``, ``level_post``, ``rho``, ``is_best_lag``), and per
subject x block the optimal and best-flat rates (coins per step), the flat bound, the optimal
bound at every position (``bound_optimal_position``; NaN = wait at every position) and
``fixed_bound``, the best flat bound of the matched fixed block (the same for both fixed blocks:
all costs are in steps, so tripling the coins leaves the best bound unchanged). Run from the
project root (about 10 s per subject and block per worker):

    uv run python scripts/run_rc_ideal_observer.py [n_workers] > data/processed/rc_ideal_observer.log 2>&1
"""

import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pandas as pd

from pigeon.cp_models import get_best_step_fits, load_cp_model_fits
from pigeon.ideal_observer import get_best_flat_rc_bound, get_best_rc_switch_bounds, get_rc_reward_schedule
from pigeon.stopping import get_ndt_probs, get_stopping_model_trials

OUT_DIR = Path("data/processed")
# condition: (group, block, pre-switch (gain, loss), post-switch (gain, loss))
DESIGNS = {"LowHigh": ("B3", 3, (1, 1), (3, 3)), "HighLow": ("B4", 4, (3, 3), (1, 1))}


def log(msg):
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {msg}", flush=True)


def _one(args):
    subj, cond, cp, ndt_probs = args
    _, _, pre, post = DESIGNS[cond]
    start_cost = 1 + sum(v * p for v, p in ndt_probs.items())  # trial start + mean NDT
    r = get_best_rc_switch_bounds(get_rc_reward_schedule(pre, post, cp, ndt_probs), cp, start_cost=start_cost)
    fixed_bound, rho_fixed = get_best_flat_rc_bound(get_rc_reward_schedule(pre), start_cost=start_cost)
    shared = {
        "subject_index": subj,
        "condition": cond,
        "switch_step": cp,
        "start_cost": start_cost,
        "rho_optimal": r["rho_optimal"],
        "rho_flat": r["rho_flat"],
        "flat_bound": r["flat_bound"],
        "bound_optimal_position": r["bound_optimal_position"],
        "fixed_bound": fixed_bound,
        "rho_fixed": rho_fixed,
    }
    return [{**shared, **f, "is_best_lag": f["lag"] == r["best_lag"]} for f in r["form"]]


def main():
    n_workers = int(sys.argv[1]) if len(sys.argv) > 1 else 4
    fits = get_best_step_fits(load_cp_model_fits("RC", processed_dir=OUT_DIR))
    ndt = get_ndt_probs(fits)
    d = get_stopping_model_trials("RC", [3, 4], verbose=False)
    cps = d.groupby(["subject_index", "block_index"]).change_point.agg(["first", "nunique"])
    if (cps["nunique"] != 1).any():
        raise ValueError("a subject's change point varies within a block")
    jobs = [
        (int(s), cond, int(cps.loc[(s, blk), "first"]), {int(v): float(p) for v, p in ndt.loc[s].items()})
        for cond, (_, blk, _, _) in DESIGNS.items()
        for s in ndt.index
        if (s, blk) in cps.index
    ]
    log(f"{len(jobs)} subject x block jobs, {n_workers} workers")
    rows, t0 = [], time.time()
    with ProcessPoolExecutor(n_workers) as ex:
        for i, out in enumerate(ex.map(_one, jobs), 1):
            rows += out
            if i % 10 == 0:
                log(f"{i}/{len(jobs)} done ({time.time() - t0:.0f} s)")
    df = pd.DataFrame(rows)
    df.to_pickle(OUT_DIR / "rc_ideal_observer.pkl")
    log(f"saved {OUT_DIR / 'rc_ideal_observer.pkl'} ({len(df)} rows, {time.time() - t0:.0f} s)")


if __name__ == "__main__":
    main()
