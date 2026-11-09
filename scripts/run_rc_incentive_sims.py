"""Reward-rate incentives for adjusting the bound around a reward change (RC task), per subject.

Superseded: the earlier matched-block analysis of the change-point tasks, whose figures are now in
notebooks/archive/ (Figures 6 and 7 use run_stopping_fits_cp_models.py). Kept for reference.

The RC counterpart of run_cp_incentive_sims.py (Figure 7), for Figure 6. For each
subject and change block (B3 rising reward, +1/-1 then +3/-3; B4 falling, the
reverse), simulates the subject's own fitted stopping model for the MATCHED FIXED
block (stage 1 of the matched-block analysis: stopping_fits_rc_pivot_pair, block
B1 for rising and B2 for falling, with that block's pivot bound, CV, rates and its
pair's knee time course) in the change block, at the subject's switch step. The
reference policy is therefore the subject's fixed-block bound, which ignores the
reward change, matching the figure's measures (change block vs. matched fixed
block). Three manipulations:

- level: the pre-switch pivot bound set to ``ratio`` x the reference pivot bound, the
  post-switch pivot bound unchanged (``RATIOS``);
- step: the post-switch pivot bound set to ``ratio`` x the reference, the pre-switch
  pivot bound unchanged;
- slope: an anticipatory tilt of log theta before the switch,
  ``slope * (j - cp / 2)``, which keeps the mean pre-switch log bound
  (``SLOPES``), with the post-switch pivot bound unchanged; as in Figure 7 this is
  pigeon.stopping's change-point-anchored ``slope_pre`` with the pivot bound scaled by
  ``exp(slope * cp / 2)``. Each slope is also simulated with the fixed block's
  reward throughout ('base'), so the change-specific incentive,
  (RR_cp(s) - RR_cp(0)) - (RR_base(s) - RR_base(0)), removes the part of the gain
  that the same tilt would bring without a reward change.

Reward rate is the task's (pigeon.incentives.score_rc_trials): coins per step, with
1 step to start each trial, 15 more per error and a 50-step timeout with no coins;
saved as coins per 1000 steps (``rr``). There is one SNR (step mean 0.01, SD 0.05).
All simulations of a subject and block share one seed (common random numbers), so
the curves are smooth in the manipulated parameter.

Writes data/processed/rc_incentive_level.pkl, rc_incentive_step.pkl and
rc_incentive_slope.pkl. Run from the project root after run_stopping_fits_cp.py
--task RC (a few minutes):

    uv run python scripts/run_rc_incentive_sims.py > data/processed/rc_incentive_sims.log 2>&1

``--data-dir`` and ``--out-dir`` re-point the raw and processed folders.
"""

import argparse
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from pigeon.ideal_observer import MAX_STEPS, RC_STEP_MEAN, RC_STEP_STD
from pigeon.incentives import score_rc_trials
from pigeon.path_defaults import RAW_DATA_DIR
from pigeon.stopping import KNEE_PARAMS, get_stopping_model_trials, simulate_stopping_trials

OUT_DIR = Path("data/processed")
BASE = "rc_pivot_pair"
LOW, HIGH = (1, 1), (3, 3)
# condition: (change block, matched fixed block, reward before and after the switch)
DESIGNS = {"Rising": (3, "B1", LOW, HIGH), "Falling": (4, "B2", HIGH, LOW)}
RATIOS = np.exp(np.linspace(np.log(0.1), np.log(10.0), 41))
SLOPES = np.round(np.linspace(-0.3, 0.3, 31), 4)
NUM_TRIALS = 40_000


def log(msg):
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {msg}", flush=True)


def _reward_rate(f, cp, reward, bound_scale, bound_scale_post, slope, seed):
    sim = simulate_stopping_trials(
        NUM_TRIALS,
        RC_STEP_MEAN,
        RC_STEP_STD,
        bound_scale,
        f["bound_cv"],
        f["guess_rate"],
        f["lapse_rate"],
        f["anticipation_rate"],
        f["sensory_std"],
        knee_shape=tuple(f[c] for c in KNEE_PARAMS),
        ndt_probs=[f["ndt_p1"], f["ndt_p2"]],
        change_point=cp,
        bound_scale_post=bound_scale_post,
        slope_pre=slope,
        max_steps=MAX_STEPS + 3,  # a commit after step 50 ('cap') is a timeout
        rng=np.random.default_rng(seed),
    )
    s = score_rc_trials(sim, cp, reward)
    return 1000 * s["coins"].sum() / s["steps_used"].sum()


def _one_subject(args):
    subj, cond, f, cp, seed = args
    _, _, pre, post = DESIGNS[cond]
    b = f["bound_scale"]
    level = [(subj, cond, r, _reward_rate(f, cp, (pre, post), b * r, b, 0.0, seed)) for r in RATIOS]
    step = [(subj, cond, r, _reward_rate(f, cp, (pre, post), b, b * r, 0.0, seed)) for r in RATIOS]
    slope = [
        (subj, cond, kind, s, _reward_rate(f, cp, reward, b * np.exp(s * cp / 2), b, s, seed))
        for kind, reward in (("cp", (pre, post)), ("base", (pre, pre)))
        for s in SLOPES
    ]
    return level, step, slope


def main(data_dir=RAW_DATA_DIR, out_dir=OUT_DIR):
    fits = pd.read_pickle(Path(out_dir) / f"stopping_fits_{BASE}.pkl")
    d = get_stopping_model_trials("RC", [3, 4], verbose=False, data_dir=data_dir)
    cps = d.groupby(["subject_index", "block_index"]).change_point.agg(["first", "nunique"])
    if (cps["nunique"] != 1).any():
        raise ValueError("expected one switch step per subject and change block.")
    jobs = []
    for cond, (blk, fixed_group, *_) in DESIGNS.items():
        for _, f in fits[fits.group == fixed_group].iterrows():
            key = (f["subject_index"], float(blk))
            if key in cps.index:
                jobs.append(
                    (f["subject_index"], cond, f, int(cps.loc[key, "first"]), int(f["subject_index"]) * 10 + blk)
                )
    t0 = time.time()
    with ProcessPoolExecutor() as ex:
        res = list(ex.map(_one_subject, jobs))
    log(f"{len(jobs)} subject x block simulations in {(time.time() - t0) / 60:.1f} min")
    tables = {
        "level": pd.DataFrame([r for x, _, _ in res for r in x], columns=["subject_index", "condition", "ratio", "rr"]),
        "step": pd.DataFrame([r for _, x, _ in res for r in x], columns=["subject_index", "condition", "ratio", "rr"]),
        "slope": pd.DataFrame(
            [r for _, _, x in res for r in x], columns=["subject_index", "condition", "kind", "slope", "rr"]
        ),
    }
    for name, t in tables.items():
        out = Path(out_dir) / f"rc_incentive_{name}.pkl"
        t.to_pickle(out)
        log(f"wrote {out}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data-dir", type=Path, default=RAW_DATA_DIR)
    parser.add_argument("--out-dir", type=Path, default=OUT_DIR)
    args = parser.parse_args()
    main(args.data_dir, args.out_dir)
