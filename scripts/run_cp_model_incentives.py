"""Reward-rate incentives for the step model's two change-block parameters (Figures 6 and 7), per subject.

For each subject and change block (B3, B4), simulates the subject's own step-model fit
(pigeon.cp_models.get_best_step_fits: the change-point model set's step model at the
subject's best lag D; the change block's CV, rates, NDT and its pair's knee time course),
with the SNR (MXSC) or reward (RC) switch at the subject's switch step cp and the bound step
at cp + D, as fit. Two manipulations, each over ``RATIOS``:

- level: the pre-switch level set to ``ratio`` x the matched fixed block's level (B1 for B3,
  B2 for B4), the post-switch level kept at its fit; ratio 1 = no adjustment from the fixed
  block (pigeon.cp_models.get_cp_block_params' ``level_ratio``);
- step: the post-switch level set to ``ratio`` x the fitted pre-switch level; ratio 1 = no
  step (``step_ratio``).

The fitted model itself is also simulated (``kind`` 'fit', ``ratio`` NaN), with its
``level_ratio`` and ``step_ratio``.

Reward rate is the task's (pigeon.incentives.score_rc_trials), in coins per 1000 steps:
MXSC +1 / -1 coin, steps = RT (which includes the trial-start step), no error charge; RC
+1 / -1 before and +3 / -3 from the switch on (rising, B3) or the reverse (falling, B4), with
the RC start and error charges. Both have a 50-step timeout with no coins. All simulations
of a subject and block share one seed (common random numbers), so the curves are smooth in
the ratio.

Writes data/processed/<cp|rc>_model_incentives.pkl, one row per subject x block x kind x
ratio (``subject_index``, ``group``, ``condition``, ``kind``, ``ratio``, ``rr``,
``level_ratio``, ``step_ratio``, ``lag``, ``switch_step``). Run from the project root after
run_stopping_fits_cp_models.py (a few minutes):

    uv run python scripts/run_cp_model_incentives.py --task MXSC > data/processed/cp_model_incentives.log 2>&1
"""

import argparse
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from pigeon.cp_models import CHANGE_BLOCKS, CONDITIONS, FILE_PREFIX, get_best_step_fits, load_cp_model_fits
from pigeon.ideal_observer import MAX_STEPS, RC_STEP_MEAN, RC_STEP_STD
from pigeon.incentives import score_rc_trials
from pigeon.path_defaults import RAW_DATA_DIR
from pigeon.stopping import KNEE_PARAMS, get_stopping_model_trials, simulate_stopping_trials

OUT_DIR = Path("data/processed")
RATIOS = np.exp(np.linspace(np.log(0.1), np.log(10.0), 41))
NUM_TRIALS = 40_000
STEP_STD = 0.05
LOW, HIGH = (1, 1), (3, 3)
# task: {change block: (pre-switch step mean, post-switch step mean, (reward pre, reward post))}
DESIGNS = {
    "MXSC": {"B3": (0.01, 0.03, (LOW, LOW)), "B4": (0.03, 0.01, (LOW, LOW))},
    "RC": {"B3": (RC_STEP_MEAN, RC_STEP_MEAN, (LOW, HIGH)), "B4": (RC_STEP_MEAN, RC_STEP_MEAN, (HIGH, LOW))},
}
# task: score_rc_trials charges (start, per error) on top of RT
CHARGES = {"MXSC": {"start_cost": 0, "error_cost": 0}, "RC": {}}


def log(msg):
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {msg}", flush=True)


def _reward_rate(task, group, f, cp, lag, bound_scale, bound_scale_post, seed):
    pre, post, reward = DESIGNS[task][group]
    sim = simulate_stopping_trials(
        NUM_TRIALS,
        pre,
        RC_STEP_STD if task == "RC" else STEP_STD,
        bound_scale,
        f["bound_cv"],
        f["guess_rate"],
        f["lapse_rate"],
        f["anticipation_rate"],
        f["sensory_std"],
        knee_shape=tuple(f[c] for c in KNEE_PARAMS),
        ndt_probs=[f["ndt_p1"], f["ndt_p2"]],
        change_point=cp,
        generative_mean_post=post,
        bound_scale_post=bound_scale_post,
        bound_change_point=cp + lag,
        max_steps=MAX_STEPS + 3,  # a commit after step 50 ('cap') is a timeout
        rng=np.random.default_rng(seed),
    )
    s = score_rc_trials(sim, cp, reward, **CHARGES[task])
    return 1000 * s["coins"].sum() / s["steps_used"].sum()


def _one(args):
    task, subj, group, f, fixed_level, cp, seed = args
    lag, pre = int(f["lag"]), f["bound_scale"]
    base = {
        "subject_index": subj,
        "group": group,
        "condition": CONDITIONS[group],
        "level_ratio": pre / fixed_level,
        "step_ratio": f["bound_scale_post"] / pre,
        "lag": lag,
        "switch_step": cp,
    }
    rr = lambda b, bp: _reward_rate(task, group, f, cp, lag, b, bp, seed)
    rows = [{**base, "kind": "fit", "ratio": np.nan, "rr": rr(pre, f["bound_scale_post"])}]
    rows += [{**base, "kind": "level", "ratio": r, "rr": rr(fixed_level * r, f["bound_scale_post"])} for r in RATIOS]
    rows += [{**base, "kind": "step", "ratio": r, "rr": rr(pre, pre * r)} for r in RATIOS]
    return rows


def main(task, data_dir=RAW_DATA_DIR, out_dir=OUT_DIR):
    fits = get_best_step_fits(load_cp_model_fits(task, processed_dir=out_dir)).set_index(["subject_index", "group"])
    d = get_stopping_model_trials(task, [3, 4], verbose=False, data_dir=data_dir)
    cps = d.groupby(["subject_index", "block_index"]).change_point.agg(["first", "nunique"])
    if (cps["nunique"] != 1).any():
        raise ValueError("expected one switch step per subject and change block.")
    jobs = []
    for group, fixed in CHANGE_BLOCKS.items():
        blk = float(group[1])
        for subj in fits.index.get_level_values(0).unique():
            if (subj, blk) in cps.index:
                f = fits.loc[(subj, group)]
                cp = int(cps.loc[(subj, blk), "first"])
                jobs.append(
                    (task, int(subj), group, f, fits.loc[(subj, fixed), "bound_scale"], cp, int(subj) * 10 + int(blk))
                )
    log(f"{task}: {len(jobs)} subject x block jobs")
    t0 = time.time()
    with ProcessPoolExecutor() as ex:
        rows = [r for out in ex.map(_one, jobs) for r in out]
    log(f"done in {(time.time() - t0) / 60:.1f} min")
    out = Path(out_dir) / f"{FILE_PREFIX[task]}_model_incentives.pkl"
    pd.DataFrame(rows).to_pickle(out)
    log(f"wrote {out}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--task", choices=("MXSC", "RC"), required=True)
    parser.add_argument("--data-dir", type=Path, default=RAW_DATA_DIR)
    parser.add_argument("--out-dir", type=Path, default=OUT_DIR)
    args = parser.parse_args()
    main(args.task, args.data_dir, args.out_dir)
