"""Fit the stopping model (pigeon.stopping) to the change-point (MXSC) or reward-change (RC) cohort.

Superseded: the earlier matched-block analysis of the change-point tasks, whose figures are now in
notebooks/archive/ (Figures 6 and 7 use run_stopping_fits_cp_models.py). Kept for reference and
because its cp_pivot_pair fits feed run_rc_power.py (Design_rcTask).

Writes data/processed/stopping_fits_cp_<variant>.pkl (one row per subject x
block) for the matched-block analysis; with ``--task RC``, stopping_fits_rc_<variant>.pkl
(RC blocks numbered as MXSC's: 1/2 fixed low/high reward, 3/4
rising/falling; see pigeon.data.get_data_table). Every subject with all four blocks is fit
jointly over them: block 1 (fixed low SNR), block 2 (fixed high SNR), block 3
(LowHigh change point) and block 4 (HighLow change point). As in the OL/MX
main model, pivot bound and CV, guess, lapse and anticipation rates are per
block, and the knee-form time course, sensory noise and NDT {1, 2} are shared,
so the fixed blocks anchor the subject's within-trial collapse and any
post-change-point term measures change beyond it.

Trials come from pigeon.stopping.get_stopping_model_trials (trial_number >= 10,
recorded choice). Exclusions are printed.

Run from the project root, detached:

    nohup caffeinate -i uv run python scripts/run_stopping_fits_cp.py [variant ...] [--task RC] \
        > data/processed/stopping_fits_cp.log 2>&1 &

(log to stopping_fits_rc.log for RC). ``--data-dir`` and ``--out-dir`` re-point the raw and
processed folders (e.g. to test the pipeline on simulated data).

Variants (default: cp_pivot_pair):
    cp_pivot_pair   post-change-point pivot bound (bound_scale_post) in blocks 3 and 4, and one
                      time-course shape per block pair (column 'pair': blocks 1 + 3 start at low
                      SNR or reward, 2 + 4 at high), so each change-point block is measured against its
                      matched fixed block's shape. Stage 1 of Figure 7
                      (scripts/run_stopping_fits_cp_matched.py is stage 2); about 3 h.
    cp_none           no post-change-point parameters and one shape for all four blocks (the
                      bound ignores the change point); a baseline for model comparison.

Fits run from several starting knees (pigeon.stopping.KNEE_STARTS) and keep the best.
"""

import argparse
import time
from pathlib import Path

import numpy as np

from pigeon.path_defaults import RAW_DATA_DIR
from pigeon.stopping import fit_stopping_models, get_stopping_model_trials

OUT_DIR = Path("data/processed")
FILE_PREFIX = {"MXSC": "cp", "RC": "rc"}
BLOCKS = [1, 2, 3, 4]
VARIANTS = {
    "cp_pivot_pair": {"post_params": ("bound_scale",), "time_course_col": "pair"},
    "cp_none": {},
}


def log(msg):
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {msg}", flush=True)


def get_out_file(out_dir, task, variant):
    """stopping_fits_<variant>.pkl, with the variant's 'cp_' prefix naming the task ('rc_' for RC)."""
    return Path(out_dir) / f"stopping_fits_{FILE_PREFIX[task]}_{variant.removeprefix('cp_')}.pkl"


def main(variants, task="MXSC", data_dir=RAW_DATA_DIR, out_dir=OUT_DIR):
    d = get_stopping_model_trials(task, BLOCKS, data_dir=data_dir)
    n_blocks = d.groupby("subject_index")["block_index"].nunique()
    l_complete = d["subject_index"].isin(n_blocks.index[n_blocks == len(BLOCKS)])
    log(
        f"{l_complete.groupby(d['subject_index']).first().sum()} subjects with all {len(BLOCKS)} blocks; "
        f"{(~l_complete.groupby(d['subject_index']).first()).sum()} subjects without them not fit"
    )
    d = d[l_complete].copy()
    # Blocks 1 (fixed low) and 3 (LowHigh) start at low SNR (RC: reward); 2 (fixed high) and 4 (HighLow) at high.
    d["pair"] = np.where(d["block_index"].isin([1, 3]), "low", "high")
    for variant in variants:
        t0 = time.time()
        f = fit_stopping_models(d, group_col="condition", **VARIANTS[variant]).assign(task=task, variant=variant)
        n_bad = int((~f.groupby("subject_index").success.first()).sum())
        log(
            f"{variant}: {f.subject_index.nunique()} subjects in {(time.time() - t0) / 60:.1f} min; "
            f"{n_bad} did not converge"
        )
        out = get_out_file(out_dir, task, variant)
        f.to_pickle(out)
        log(f"wrote {out}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("variants", nargs="*", default=["cp_pivot_pair"], choices=list(VARIANTS))
    parser.add_argument("--task", default="MXSC", choices=list(FILE_PREFIX))
    parser.add_argument("--data-dir", type=Path, default=RAW_DATA_DIR)
    parser.add_argument("--out-dir", type=Path, default=OUT_DIR)
    args = parser.parse_args()
    main(args.variants, args.task, args.data_dir, args.out_dir)
