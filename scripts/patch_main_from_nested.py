"""Refit main for the subjects whose nested variants reach a lower penalized objective than main.

``knee_flat`` (late slope fixed at 0) and ``no_noise`` (sensory_std fixed at 0) are nested in
main, so main's penalized objective should never be higher than theirs. It was in a few
subjects (by up to ~2 units; e.g. OL subject 2, whose main fit settled on a different knee
with every pivot bound ~2.4x larger), because main's three starting knees missed the
better minimum. For each such subject x task, this script refits main from the nested fit
(a single warm start, main's other settings unchanged) and keeps the result if its
objective beats main's. Other subjects are untouched.

Writes data/processed/stopping_fits_main.pkl in place, after copying the original to
data/processed/backup_<date>_before_nested_patch/. Rerun scripts/add_guess_share.py
afterwards. Run from the project root:

    uv run python scripts/patch_main_from_nested.py
"""

import shutil
import time
from pathlib import Path

import numpy as np
import pandas as pd

from pigeon.stopping import fit_stopping_models, get_stopping_model_trials

OUT_DIR = Path("data/processed")
DATASETS = {"OL": [1, 2, 3, 4, 5, 6], "MX": [1, 2, 3]}
NESTED = ("knee_flat", "no_noise")
SMOOTH_PENALTY = 2.0  # fit_stopping_model's default, used by every variant compared here
TOL = 1e-3  # objective units; smaller gaps are optimizer noise


def log(msg):
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {msg}", flush=True)


def get_objective(fits):
    """Per (task, subject) penalized objective of knee-form fits (older pickles lack ``objective``)."""
    s = fits.groupby(["task", "subject_index"]).first()
    if "objective" in s and s["objective"].notna().all():
        return s["objective"]
    return s["nll"] + SMOOTH_PENALTY * (s["log_h_start"] ** 2 + (10 * s["late_slope"]) ** 2)


def main():
    main_path = OUT_DIR / "stopping_fits_main.pkl"
    fits = pd.read_pickle(main_path)
    obj_main = get_objective(fits)

    # Best nested fit per (task, subject) where it beats main.
    best = {}
    for name in NESTED:
        nested = pd.read_pickle(OUT_DIR / f"stopping_fits_{name}.pkl")
        gap = get_objective(nested) - obj_main
        for key, g in gap[gap < -TOL].items():
            if key not in best or g < best[key][1]:
                best[key] = (name, g, nested[(nested.task == key[0]) & (nested.subject_index == key[1])])
    log(
        f"{len(best)} subject x task fits where a nested variant beats main: "
        + ", ".join(f"{t} {s} ({n} {g:.2f})" for (t, s), (n, g, _) in sorted(best.items()))
    )

    backup = OUT_DIR / f"backup_{time.strftime('%Y-%m-%d')}_before_nested_patch"
    backup.mkdir(exist_ok=True)
    shutil.copy2(main_path, backup / main_path.name)

    for task, blocks in DATASETS.items():
        todo = {s: rows for (t, s), (_, _, rows) in best.items() if t == task}
        if not todo:
            continue
        d = get_stopping_model_trials(task, blocks, verbose=False)
        d = d[d["subject_index"].isin(todo)]
        t0 = time.time()
        # knee_starts=() leaves the warm start from the nested fit as the only start.
        new = fit_stopping_models(
            d,
            group_col="condition",
            knee_starts=(),
            subject_kwargs={s: {"start_fit": rows} for s, rows in todo.items()},
        ).assign(task=task)
        log(f"{task}: refit {len(todo)} subjects in {(time.time() - t0) / 60:.1f} min")
        new_obj = new.groupby("subject_index")["objective"].first()
        for s in todo:
            old = obj_main[(task, s)]
            keep = bool(new_obj[s] < old - TOL)
            nb = fits.loc[(fits.task == task) & (fits.subject_index == s)].set_index("group")["bound_scale"]
            na = new[new.subject_index == s].set_index("group")["bound_scale"]
            ratio = (na / nb).reindex(nb.index).to_numpy()
            log(
                f"  {task} subject {s}: objective {old:.2f} -> {new_obj[s]:.2f} "
                f"({'replaced' if keep else 'kept main'}); pivot ratio new/old {np.round(ratio, 2)}"
            )
            if keep:
                fits = pd.concat(
                    [fits[~((fits.task == task) & (fits.subject_index == s))], new[new.subject_index == s]],
                    ignore_index=True,
                )
    fits = fits.sort_values(["task", "subject_index", "group"], ignore_index=True)
    fits.to_pickle(main_path)
    log(f"wrote {main_path} (backup in {backup})")


if __name__ == "__main__":
    main()
