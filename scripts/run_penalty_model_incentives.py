"""Reward-rate moments of pivot bounds for each participant's own fitted model, penalty blocks (Figure 8–figure supplement 1).

The participant counterpart of the penalty part of run_reward_incentives.py (Figure 8A–C,
ideal participant). For each participant, penalty block (no, coin, step penalty) and SNR,
simulates the participant's fitted stopping model (pigeon.incentives.get_model_reward_moments:
the fit's bound variability, knee time course, guesses, lapses, anticipations, sensory noise
and NDT; task walls included) at every pivot bound in BOUNDS (Figure 8's grid, extended to 1.0), and returns
the per-trial coin and step moments, from which the notebook gets each bound's reward rate
and its d' against the participant's own best bound.

- Blocked SNR (cohort 1, OL): the fit of raw block b (low SNR, b = 1-3) or b + 3 (high SNR)
  in stopping_fits_main.pkl.
- Mixed SNR (cohort 2, MX): the SNR-specific fits B<b>_lo and B<b>_hi in
  stopping_fits_mx_by_snr.pkl, one per SNR; the block is the half-and-half mixture of the
  two SNRs' moments (done in the notebook, as for the ideal participant).

Rules and step SD as in run_reward_incentives.py (BLOCK_DEFAULTS 1-3; step SD 0.15, step
means 0.05 and 0.15; 50-step timeout). All bounds of one participant, block and SNR share a
seed (common random numbers).

Writes data/processed/penalty_model_incentives.pkl: a dict with ``moments``, a DataFrame
with one row per task x block x SNR x subject (``task``, ``block``, ``snr``,
``subject_index``, ``moments``: a (len(BOUNDS), 5) array, order
pigeon.incentives.MOMENT_NAMES), plus ``bounds``, ``steps_per_block`` and ``num_trials``.
Run from the project root (about 15 minutes on 18 cores):

    uv run python scripts/run_penalty_model_incentives.py > data/processed/penalty_model_incentives.log 2>&1
"""

import argparse
import pickle
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from pigeon.incentives import get_model_reward_moments
from pigeon.simulation import BLOCK_DEFAULTS

OUT_DIR = Path("data/processed")
SEED = 20261119
STEP_STD = 0.15
SNR_MEANS = {"low": 0.05, "high": 0.15}
# Figure 8's grid (0.01-0.81) extended to 1.0: with guesses, lapses and bound variability, a participant's own
# best bound can lie beyond 0.81 (the walls are at 0.75, but bound variability lets higher mean bounds be reached).
BOUNDS = np.round(np.arange(0.01, 1.005, 0.01), 2)
BLOCKS = (1, 2, 3)
NUM_TRIALS = 50_000


def log(msg):
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {msg}", flush=True)


def _one(args):
    key, f, seed, num_trials = args
    _, block, snr, _ = key
    m = get_model_reward_moments(
        f, SNR_MEANS[snr], STEP_STD, BOUNDS, BLOCK_DEFAULTS[block], num_trials=num_trials, seed=seed
    )
    return key, m


def get_jobs(main, mx, num_trials=NUM_TRIALS, subjects=None):
    """One job per task x block x SNR x subject with a successful fit."""
    jobs = []
    for task, fits in (("OL", main[main.task == "OL"]), ("MX", mx)):
        for block in BLOCKS:
            for k, snr in enumerate(SNR_MEANS):
                group = f"B{block + 3 * k}" if task == "OL" else f"B{block}_{snr[:2]}"
                for _, f in fits[fits.group == group].iterrows():
                    subj = int(f.subject_index)
                    if (subjects is not None and subj not in subjects) or not np.isfinite(f.bound_scale):
                        continue
                    seed = SEED + 1000 * subj + 100 * (task == "MX") + 10 * block + k
                    jobs.append(((task, block, snr, subj), f, seed, num_trials))
    return jobs


def main(out_dir=OUT_DIR, num_trials=NUM_TRIALS, subjects=None):
    main_fits = pd.read_pickle(Path(out_dir) / "stopping_fits_main.pkl")
    mx = pd.read_pickle(Path(out_dir) / "stopping_fits_mx_by_snr.pkl")
    jobs = get_jobs(main_fits, mx, num_trials, subjects)
    log(f"{len(jobs)} task x block x SNR x subject jobs, {len(BOUNDS)} bounds, {num_trials:,} trials each")
    t0, rows = time.time(), []
    with ProcessPoolExecutor() as ex:
        for i, (key, m) in enumerate(ex.map(_one, jobs, chunksize=4), 1):
            rows.append(dict(zip(("task", "block", "snr", "subject_index"), key), moments=m))
            if i % 100 == 0:
                log(f"  {i} / {len(jobs)} ({(time.time() - t0) / 60:.1f} min)")
    log(f"done in {(time.time() - t0) / 60:.1f} min")
    out = Path(out_dir) / "penalty_model_incentives.pkl"
    with open(out, "wb") as fh:
        pickle.dump(
            {
                "moments": pd.DataFrame(rows),
                "bounds": BOUNDS,
                "steps_per_block": BLOCK_DEFAULTS[1]["steps_per_block"],
                "num_trials": num_trials,
            },
            fh,
        )
    log(f"wrote {out}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out-dir", type=Path, default=OUT_DIR)
    parser.add_argument("--num-trials", type=int, default=NUM_TRIALS)
    parser.add_argument("--subjects", type=int, nargs="*", help="only these subjects (a quick check)")
    args = parser.parse_args()
    main(args.out_dir, args.num_trials, set(args.subjects) if args.subjects else None)
