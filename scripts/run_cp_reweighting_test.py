"""Bound change or evidence reweighting after the change point (Figure 7 Results and Methods).

Asks whether the bound step the step model finds after an SNR change could instead be a fixed
threshold on the log-likelihood ratio, with post-change movement weighted by the change in step
mean (w = 3 in B3, 1/3 in B4). Method and statistics: pigeon.cp_reweighting.

For each task: the pre-change weight ratios (``r_stop``, ``r_choice``) of the real change-block
trials, a subject bootstrap of them (--n-boot resamples), and --reps replicate simulations per
source, each from every subject's best-lag step fit (run_stopping_fits_cp_models.py) with the
subject's real trials, change points and step means (run_cp_model_recovery.simulate_subject):

    null      the step model as fit (a bound on position)
    reweight  the same fits, with the bound and choice applied to the reweighted decision
              variable (simulate_stopping_trials' ``post_gain`` = CHANGE_BLOCK_GAINS). For RC,
              whose evidence quality does not change, the same gains are only a reference.

Simulated trials longer than the task's timeout are dropped, as in the data. Writes
data/processed/<cp|rc>_reweighting_test.pkl, a dict with ``results`` (one row per source x rep x
block), ``boot`` (get_reweighting_bootstrap) and ``summary`` (summarize_reweighting_test), and
prints the summary. About 2 min per task; run from the project root:

    uv run python scripts/run_cp_reweighting_test.py --task MXSC
    uv run python scripts/run_cp_reweighting_test.py --task RC
"""

import argparse
import time
from pathlib import Path

import numpy as np
import pandas as pd
from run_cp_model_recovery import BLOCKS, FILE_PREFIX, simulate_subject

from pigeon.cp_models import get_best_step_fits, load_cp_model_fits
from pigeon.cp_reweighting import (
    CHANGE_BLOCK_GAINS,
    get_decision_ndt,
    get_reweighting_bootstrap,
    get_reweighting_design,
    get_reweighting_stats,
    summarize_reweighting_test,
)
from pigeon.path_defaults import RAW_DATA_DIR
from pigeon.stopping import get_stopping_model_trials

OUT_DIR = Path("data/processed")
SEED = 20261117
CHANGE_BLOCKS = (3, 4)


def log(msg):
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {msg}", flush=True)


def main(task, reps=40, n_boot=300, seed=SEED, data_dir=RAW_DATA_DIR, out_dir=OUT_DIR):
    fits = get_best_step_fits(load_cp_model_fits(task, processed_dir=out_dir))
    lags = fits.groupby("subject_index")["lag"].first().astype(int)
    ndt = get_decision_ndt(fits)
    d = get_stopping_model_trials(task, BLOCKS, data_dir=data_dir)
    d = d[d["subject_index"].isin(lags.index)]

    hz, ch = get_reweighting_design(d, ndt)
    n_cp = int((d["change_point"].fillna(0) > 0).sum())
    log(f"{task}: {len(ch):,} of {n_cp:,} change-point trials decided at or after the change; {len(hz):,} hazard rows")
    results = [{"source": "data", "rep": 0, "block": b, **get_reweighting_stats(hz, ch, b)} for b in CHANGE_BLOCKS]
    boot = get_reweighting_bootstrap(hz, ch, CHANGE_BLOCKS, n_boot, rng=np.random.default_rng([seed, 0]))
    log(f"{task}: bootstrap done ({n_boot} resamples)")

    for rep in range(reps):
        for si, (source, gain) in enumerate((("null", None), ("reweight", CHANGE_BLOCK_GAINS))):
            sims = []
            for subj, lag in lags.items():
                rng = np.random.default_rng([seed, 1 + rep, si, int(subj)])
                rows, trials = fits[fits["subject_index"] == subj], d[d["subject_index"] == subj]
                sim, _ = simulate_subject(task, "step", rows, trials, lag, rng, post_gain=gain)
                sims.append(sim[sim["change_point"] > 0].assign(subject_index=subj))
            hz_s, ch_s = get_reweighting_design(pd.concat(sims, ignore_index=True), ndt)
            results += [
                {"source": source, "rep": rep, "block": b, **get_reweighting_stats(hz_s, ch_s, b)}
                for b in CHANGE_BLOCKS
            ]
        log(f"{task}: rep {rep + 1}/{reps}")

    results = pd.DataFrame(results).assign(task=task)
    summary = summarize_reweighting_test(results, boot, CHANGE_BLOCKS)
    out_file = Path(out_dir) / f"{FILE_PREFIX[task]}_reweighting_test.pkl"
    pd.to_pickle({"results": results, "boot": boot, "summary": summary}, out_file)
    with pd.option_context("display.width", 200, "display.float_format", "{:+.3f}".format):
        print(summary)
    log(f"wrote {out_file}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--task", choices=list(FILE_PREFIX), required=True)
    parser.add_argument("--reps", type=int, default=40)
    parser.add_argument("--n-boot", type=int, default=300)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--data-dir", type=Path, default=RAW_DATA_DIR)
    parser.add_argument("--out-dir", type=Path, default=OUT_DIR)
    args = parser.parse_args()
    main(args.task, args.reps, args.n_boot, args.seed, args.data_dir, args.out_dir)
