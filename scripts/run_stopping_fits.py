"""Fit the stopping model (pigeon.stopping) to the OL and MX blocks.

Writes data/processed/stopping_fits_<variant>.pkl (one row per subject x
condition, with a ``task`` column). ``main`` is the model of Figures 2-4;
the other variants are the alternatives compared in Figure02S01 (OL), and
``mx_by_snr`` gives the per-SNR pivot bounds of Figure 4 (MX). Fits take minutes
per subject, so they run here rather than in the notebooks.

Trials come from pigeon.stopping.get_stopping_model_trials: raw block
numbering (OL blocks 1-6, each a single SNR; MX blocks 1-3, mixed SNR),
trial_number >= 10 and a recorded choice. Exclusions are printed.

Run from the project root, detached:

    nohup caffeinate -i uv run python scripts/run_stopping_fits.py [--cv | --cv-only] [variant ...] \
        > data/processed/stopping_fits.log 2>&1 &

``--cv`` also cross-validates each variant after fitting it (pigeon.stopping.
cross_validate_stopping_models: CV_FOLDS interleaved folds per subject x block, each
fold refit from the subject's full-data fit) and writes
data/processed/stopping_cv_<variant>.pkl (one row per subject x fold, ``task``
column); ``--cv-only`` loads the existing fit instead of refitting. The held-out
likelihood is the model comparison of Figure02S01.

Variants (default: main):
    main            pivot bound and CV, guess, lapse and anticipation rates per
                    block; knee-form time course, sensory noise and NDT {1, 2, 3}
                    shared (fit_stopping_model's defaults)
    knots           as main but the time course through fixed knots at steps 1/6/16
    per_block_tc    time course per block
    flat            no time course (constant bound)
    shared_rates    guess, lapse and anticipation rates shared across blocks
    ndt12           NDT {1, 2} (the main model before 2026-11-17; nested in main)
    no_noise        sensory_std fixed at 0
    flat_guess_tc   constant bound; guess rate varies over the trial (shared
                    shape per subject, fixed knots, same penalty as the bound)
    knee_flat       bound flat after the knee
    fixed_cv        no trial-to-trial bound variability: bound_cv fixed at the
                    fit's lower limit (0.03), so the variant nests in main
    mx_by_snr       MX only: every per-block parameter separate per block x SNR
                    (groups 'B<block>_lo' / 'B<block>_hi')
    tc_by_snr       as main but one time-course shape per SNR (column
                    'snr_level', lo/hi; OL blocks 1-3 vs 4-6, MX trials by
                    SNR within the mixed blocks)
    no_penalty      as main but no prior on the time course (smooth_penalty 0), to
                    test whether the penalty changes the fitted bounds

Variants that contain main (tc_by_snr, per_block_tc) or are close to it (ndt12, nested
in main) also start from each subject's main fit (``warm_from``;
data/processed/stopping_fits_main.pkl must exist), on top of the three starting knees.
Without it, the NDT {1, 2, 3} model ended worse than the NDT {1, 2} model it contains
in about half the subjects (by up to 24 log-likelihood units). Every variant uses the
main model's wall-censoring window (stopping.WALL_WINDOW), so all score the same trials.

After ``main``, run scripts/patch_main_from_nested.py once knee_flat and no_noise
exist (refits main from a nested fit where that reaches a better objective), then
the other variants (some warm-start from main). run_overnight_ndt3.sh does it in order.
"""

import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

from pigeon.stopping import (
    cross_validate_stopping_models,
    fit_stopping_models,
    get_stopping_model_trials,
    get_wall_censored,
)

OUT_DIR = Path("data/processed")
DATASETS = {"OL": [1, 2, 3, 4, 5, 6], "MX": [1, 2, 3]}
VARIANTS = {
    "main": {},
    "knots": {"time_course_form": "knots"},
    "per_block_tc": {"time_course": "per_group", "warm_from": "main"},
    "flat": {"time_course": "flat"},
    "shared_rates": {"shared_params": ("guess_rate", "lapse_rate", "anticipation_rate")},
    "ndt12": {"ndt_values": (1, 2), "warm_from": "main"},
    "no_noise": {"fixed": {"sensory_std": 0.0}},
    "flat_guess_tc": {"time_course": "flat", "guess_time_course": "shared"},
    "knee_flat": {"time_course_form": "knee", "fixed": {"late_slope": 0.0}},
    # 0.03 is the lower limit of the fitted CV (stopping._LOG_CV_LIMITS); smaller values make the gamma
    # quadrature degenerate, and at 3% of the bound the variability is far below one pigeon step.
    "fixed_cv": {"fixed": {"bound_cv": 0.03}},
    "mx_by_snr": {"group_col": "condition_snr", "tasks": ["MX"]},
    "tc_by_snr": {"time_course_col": "snr_level", "warm_from": "main"},
    "no_penalty": {"smooth_penalty": 0.0, "warm_from": "main"},
}


def log(msg):
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {msg}", flush=True)


def main(variants, cv=False, cv_only=False):
    tables = {task: get_stopping_model_trials(task, blocks) for task, blocks in DATASETS.items()}
    for task, d in tables.items():
        # Lowest |snr| in the dataset is 'lo'; OL raw blocks have one SNR each.
        lo = np.isclose(d["snr"].abs(), d["snr"].abs().min())
        d["snr_level"] = np.where(lo, "lo", "hi")
        d["condition_snr"] = d["condition"] + "_" + d["snr_level"]
        lw = get_wall_censored(d)
        log(
            f"{task}: {lw.sum()} of {len(d)} trials ({100 * lw.mean():.2f}%) censored at the wall, "
            f"{d.loc[lw, 'subject_index'].nunique()} of {d.subject_index.nunique()} subjects with any"
        )
    for variant in variants:
        kwargs = dict(VARIANTS[variant])
        tasks = kwargs.pop("tasks", list(tables))
        warm_from = kwargs.pop("warm_from", None)
        kwargs.setdefault("group_col", "condition")
        out = OUT_DIR / f"stopping_fits_{variant}.pkl"
        if cv_only:
            fits = pd.read_pickle(out)
            log(f"loaded {out}")
        else:
            warm = pd.read_pickle(OUT_DIR / f"stopping_fits_{warm_from}.pkl") if warm_from else None
            parts = []
            for task in tasks:
                d = tables[task]
                t0 = time.time()
                subject_kwargs = None
                if warm is not None:
                    w = warm[warm["task"] == task]
                    subject_kwargs = {s: {"start_fit": rows} for s, rows in w.groupby("subject_index")}
                f = fit_stopping_models(d, subject_kwargs=subject_kwargs, **kwargs).assign(task=task)
                n_bad = int((~f.groupby("subject_index").success.first()).sum())
                log(
                    f"{variant} {task}: {f.subject_index.nunique()} subjects in {(time.time() - t0) / 60:.1f} min; "
                    f"{n_bad} did not converge"
                )
                parts.append(f)
            fits = pd.concat(parts, ignore_index=True)
            fits.to_pickle(out)
            log(f"wrote {out}")
        if cv or cv_only:
            parts = []
            for task in tasks:
                t0 = time.time()
                c = cross_validate_stopping_models(tables[task], fits[fits["task"] == task], **kwargs).assign(task=task)
                log(
                    f"{variant} {task} CV: {c.subject_index.nunique()} subjects x {c.fold.nunique()} folds in "
                    f"{(time.time() - t0) / 60:.1f} min; {int(c.heldout_nll.isna().sum())} folds failed, "
                    f"{int((~c.success.astype(bool)).sum())} did not converge, "
                    f"{int(c.n_floored.sum())} of {int(c.n_heldout.sum())} held-out trials at the likelihood floor"
                )
                parts.append(c)
            cv_out = OUT_DIR / f"stopping_cv_{variant}.pkl"
            pd.concat(parts, ignore_index=True).to_pickle(cv_out)
            log(f"wrote {cv_out}")


if __name__ == "__main__":
    args = sys.argv[1:]
    flags = {a for a in args if a.startswith("--")}
    unknown = flags - {"--cv", "--cv-only"}
    if unknown:
        sys.exit(f"unknown option(s): {sorted(unknown)}")
    main([a for a in args if not a.startswith("--")] or ["main"], cv="--cv" in flags, cv_only="--cv-only" in flags)
