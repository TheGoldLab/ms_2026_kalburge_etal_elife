"""Null distribution of the change-point step ratio: the step model fit to data with no bound change.

Model recovery (scripts/run_cp_model_recovery.py) found that the step model, fit to MXSC data
simulated from each subject's ``none`` fit (no bound change at the change point), gives step
ratios below 1 (median ~0.93 in B3), from one simulated data set per subject. This script
repeats that simulation ``--reps`` times per subject, so each subject's real step ratio can be
compared with a null centered where the estimator puts it rather than at 1.

Per replicate and subject: simulate all four blocks from the subject's ``none`` fit (same
trials, change points and step means as the data; pigeon.stopping.simulate_stopping_trials via
run_cp_model_recovery.simulate_subject), shift the change blocks' change_point by the subject's
real best lag, and fit the step model there (post_params ``bound_scale``), warm-started from the
generating fit alone (``knee_starts=()``), as in the recovery fits. The lag is fixed at the
real one, so the null does not include the selection of the best of five lags.

Writes data/processed/<cp|rc>_step_null.pkl (one row per rep x subject x block, ``rep``
column), saved after every replicate; replicates already in the file are skipped, so a run can
be stopped and resumed. Run from the project root, detached:

    nohup caffeinate -i uv run python scripts/run_cp_step_null.py --task MXSC --reps 10 \\
        > data/processed/cp_step_null.log 2>&1 &
"""

import argparse
import time
from pathlib import Path

import numpy as np
import pandas as pd
from run_cp_model_recovery import BLOCKS, COMMON, FILE_PREFIX, simulate_subject

from pigeon.cp_models import get_best_step_fits, load_cp_model_fits
from pigeon.path_defaults import RAW_DATA_DIR
from pigeon.stopping import fit_stopping_models, get_stopping_model_trials

OUT_DIR = Path("data/processed")
SEED = 20261109  # differs from the recovery script's, so replicate 0 is not its data set


def log(msg):
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {msg}", flush=True)


def main(task, reps=10, seed=SEED, max_workers=None, data_dir=RAW_DATA_DIR, out_dir=OUT_DIR):
    out_file = Path(out_dir) / f"{FILE_PREFIX[task]}_step_null.pkl"
    done = pd.read_pickle(out_file) if out_file.exists() else pd.DataFrame()
    done_reps = set(done["rep"].unique()) if len(done) else set()

    model_fits = load_cp_model_fits(task, processed_dir=out_dir)
    gen = model_fits["none"]
    lags = get_best_step_fits(model_fits).groupby("subject_index")["lag"].first().astype(int)
    d = get_stopping_model_trials(task, BLOCKS, data_dir=data_dir)
    d = d[d["subject_index"].isin(lags.index)]
    warm = {s: {"start_fit": r, "knee_starts": ()} for s, r in gen.groupby("subject_index")}
    results = [done] if len(done) else []
    for rep in range(reps):
        if rep in done_reps:
            continue
        t0 = time.time()
        sims, n_timeouts = [], {}
        for subj, lag in lags.items():
            rng = np.random.default_rng([seed, rep, int(subj)])
            rows = gen[gen["subject_index"] == subj]
            sim, n_timeouts[subj] = simulate_subject(task, "none", rows, d[d["subject_index"] == subj], lag, rng)
            # The fit sees the bound change at cp + lag, as the model set does (on-screen switch untouched).
            lc = sim["change_point"] > 0
            sim.loc[lc, "change_point"] = sim.loc[lc, "change_point"] + lag
            sims.append(sim.assign(subject_index=subj))
        sim = pd.concat(sims, ignore_index=True)
        f = fit_stopping_models(
            sim, max_workers=max_workers, subject_kwargs=warm, post_params=("bound_scale",), **COMMON
        )
        f = f.assign(task=task, rep=rep, lag=f["subject_index"].map(lags))
        f["n_timeouts"] = f["subject_index"].map(n_timeouts)
        n_bad = int((~f.groupby("subject_index").success.first()).sum())
        results.append(f)
        pd.concat(results, ignore_index=True).to_pickle(out_file)
        log(
            f"{task} rep {rep}: {len(sim):,} trials, {sum(n_timeouts.values())} timeouts dropped, "
            f"fit {(time.time() - t0) / 60:.1f} min, {n_bad} did not converge"
        )
    log(f"wrote {out_file}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--task", choices=list(FILE_PREFIX), required=True)
    parser.add_argument("--reps", type=int, default=10)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--max-workers", type=int, default=None)
    parser.add_argument("--data-dir", type=Path, default=RAW_DATA_DIR)
    parser.add_argument("--out-dir", type=Path, default=OUT_DIR)
    args = parser.parse_args()
    main(args.task, args.reps, args.seed, args.max_workers, args.data_dir, args.out_dir)
