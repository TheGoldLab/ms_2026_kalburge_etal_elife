"""Fast 2D reward-rate grid over the step model's pre- and post-switch levels (Figures 6 and 7 heatmaps), per subject.

Companion to run_cp_model_incentives.py, which gives two 1D slices through each subject's reward-rate surface (level:
pre-switch level varied, post level at its fit; step: post level varied, pre level at its fit). This script evaluates
the whole surface: for each subject and change block (B3, B4) it simulates the subject's own step-model fit
(pigeon.cp_models.get_best_step_fits, same setup as the 1D script) with the pre-switch level set to ``pre`` x and the
post-switch level to ``post`` x the matched fixed block's level (B1 for B3, B2 for B4), over a ``GRID`` x ``GRID``
log-spaced grid of ratios. Both axes share the fixed-block denominator, so the diagonal is "no step" and
post / pre is the step ratio. The fitted model is also simulated (``kind`` 'fit').

The grid is coarse (``GRID`` = 31 over RATIO_LIM = 0.1-10, the 1D script's range) and each cell uses
``NUM_TRIALS`` = 15,000 trials (the 1D script: 83 cells x 40,000; this: 961 x 15,000, roughly 4x more, ~25 min). All cells of a subject and block share
one seed (common random numbers), so differences between neighboring cells are smooth even with fewer trials. Lower
``--trials`` / ``--grid`` for a quick look. Progress and an ETA are logged.

Writes data/processed/<cp|rc>_model_incentives_2d.pkl, one row per subject x block x cell (``subject_index``,
``group``, ``condition``, ``kind`` 'grid' or 'fit', ``pre_ratio``, ``post_ratio``, ``rr`` in coins per 1000 steps,
``level_ratio``, ``step_ratio``, ``lag``, ``switch_step``). Run from the project root after
run_stopping_fits_cp_models.py:

    uv run python scripts/run_cp_model_incentives_2d.py --task RC > data/processed/rc_model_incentives_2d.log 2>&1
"""

import argparse
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
from run_cp_model_incentives import CHARGES, DESIGNS, STEP_STD, log

from pigeon.cp_models import CHANGE_BLOCKS, CONDITIONS, FILE_PREFIX, get_best_step_fits, load_cp_model_fits
from pigeon.ideal_observer import MAX_STEPS, RC_STEP_STD
from pigeon.incentives import score_rc_trials
from pigeon.path_defaults import RAW_DATA_DIR
from pigeon.stopping import KNEE_PARAMS, get_fit_ndt, get_stopping_model_trials, simulate_stopping_trials

OUT_DIR = Path("data/processed")
RATIO_LIM = (0.1, 10.0)  # same range as the 1D script, so its step slices (post = pre x ratio) stay on the grid
GRID = 31
NUM_TRIALS = 15_000


def _reward_rate(task, group, f, cp, lag, bound_scale, bound_scale_post, seed, num_trials):
    pre, post, reward = DESIGNS[task][group]
    sim = simulate_stopping_trials(
        num_trials,
        pre,
        RC_STEP_STD if task == "RC" else STEP_STD,
        bound_scale,
        f["bound_cv"],
        f["guess_rate"],
        f["lapse_rate"],
        f["anticipation_rate"],
        f["sensory_std"],
        knee_shape=tuple(f[c] for c in KNEE_PARAMS),
        **get_fit_ndt(f),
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
    task, subj, group, f, fixed_level, cp, seed, ratios, num_trials = args
    lag, pre, post = int(f["lag"]), f["bound_scale"], f["bound_scale_post"]
    base = {
        "subject_index": subj,
        "group": group,
        "condition": CONDITIONS[group],
        "level_ratio": pre / fixed_level,
        "step_ratio": post / pre,
        "lag": lag,
        "switch_step": cp,
    }
    rr = lambda b, bp: _reward_rate(task, group, f, cp, lag, b, bp, seed, num_trials)
    rows = [
        {**base, "kind": "fit", "pre_ratio": pre / fixed_level, "post_ratio": post / fixed_level, "rr": rr(pre, post)}
    ]
    rows += [
        {**base, "kind": "grid", "pre_ratio": a, "post_ratio": b, "rr": rr(fixed_level * a, fixed_level * b)}
        for a in ratios
        for b in ratios
    ]
    return rows


def main(task, data_dir=RAW_DATA_DIR, out_dir=OUT_DIR, grid=GRID, num_trials=NUM_TRIALS):
    ratios = np.exp(np.linspace(*np.log(RATIO_LIM), grid))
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
                    (
                        task,
                        int(subj),
                        group,
                        f,
                        fits.loc[(subj, fixed), "bound_scale"],
                        cp,
                        int(subj) * 10 + int(blk),
                        ratios,
                        num_trials,
                    )
                )
    log(f"{task}: {len(jobs)} subject x block jobs")
    t0 = time.time()
    rows = []
    with ProcessPoolExecutor() as ex:
        for k, out in enumerate(ex.map(_one, jobs), 1):
            rows += out
            # jobs cost about the same, so elapsed / done x remaining is a fair ETA (ex.map yields in order, so it
            # can lag behind a slow early job)
            if k == len(jobs) or k % max(1, len(jobs) // 20) == 0:
                el = time.time() - t0
                log(
                    f"{k}/{len(jobs)} jobs ({100 * k / len(jobs):.0f}%), elapsed {el / 60:.1f} min, ETA {el / k * (len(jobs) - k) / 60:.1f} min"
                )
    log(f"done in {(time.time() - t0) / 60:.1f} min")
    out = Path(out_dir) / f"{FILE_PREFIX[task]}_model_incentives_2d.pkl"
    pd.DataFrame(rows).to_pickle(out)
    log(f"wrote {out}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--task", choices=("MXSC", "RC"), required=True)
    parser.add_argument("--data-dir", type=Path, default=RAW_DATA_DIR)
    parser.add_argument("--grid", type=int, default=GRID)
    parser.add_argument("--trials", type=int, default=NUM_TRIALS)
    parser.add_argument("--out-dir", type=Path, default=OUT_DIR)
    args = parser.parse_args()
    main(args.task, args.data_dir, args.out_dir, args.grid, args.trials)
