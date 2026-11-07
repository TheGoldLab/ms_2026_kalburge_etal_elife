"""Add each subject-block's guess share to the stopping-model fit tables used with the edge-fit rule.

pigeon.stopping.get_pivot_edge_fit counts a pivot bound above the screen edge as an edge
fit only when most of that block's commits were guesses (pigeon.stopping.get_guess_share:
the fitted model's posterior share of guessed commits; wall-censored trials count as
bound commits). This script computes the share for every subject-group of

    stopping_fits_main.pkl       (OL blocks 1-6, MX blocks 1-3; groups by block)
    stopping_fits_mx_by_snr.pkl  (MX; groups by block x SNR, as in run_stopping_fits.py)

on the trials they were fit to (pigeon.stopping.get_stopping_model_trials) and writes it
into each table as a ``guess_share`` column (in place). Rerun after refitting either
table. Run from the project root (a few minutes):

    uv run python scripts/add_guess_share.py
"""

import time
from pathlib import Path

import numpy as np
import pandas as pd

from pigeon.stopping import get_guess_share, get_stopping_model_trials

DATA_DIR = Path("data/processed")
DATASETS = {"OL": [1, 2, 3, 4, 5, 6], "MX": [1, 2, 3]}
TABLES = {"main": ("condition", ["OL", "MX"]), "mx_by_snr": ("condition_snr", ["MX"])}


def log(msg):
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {msg}", flush=True)


def main():
    trials = {task: get_stopping_model_trials(task, blocks) for task, blocks in DATASETS.items()}
    for d in trials.values():
        # As in run_stopping_fits.py: the lowest |snr| in the dataset is 'lo'.
        lo = np.isclose(d["snr"].abs(), d["snr"].abs().min())
        d["condition_snr"] = d["condition"] + "_" + np.where(lo, "lo", "hi")
    for name, (group_col, tasks) in TABLES.items():
        path = DATA_DIR / f"stopping_fits_{name}.pkl"
        fits = pd.read_pickle(path).drop(columns="guess_share", errors="ignore")
        shares = []
        for task in tasks:
            f = fits[fits["task"] == task]
            shares.append(get_guess_share(trials[task], f, group_col=group_col).reset_index().assign(task=task))
        fits = fits.merge(pd.concat(shares), on=["task", "subject_index", "group"], how="left", validate="1:1")
        n_missing = int(fits["guess_share"].isna().sum())
        fits.to_pickle(path)
        log(f"{path}: guess_share for {len(fits) - n_missing} subject-groups ({n_missing} without trials)")


if __name__ == "__main__":
    main()
