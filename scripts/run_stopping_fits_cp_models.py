"""Fit the change-point model set (Figures 5 and 6) to the MXSC (SNR change) or RC (reward change) cohort.

Every subject with all four blocks is fit jointly over them (blocks 1/2 fixed,
3/4 change; see run_stopping_fits_cp.py). The core model is the same in every
fit: per-block bound level and CV, guess, lapse and anticipation rates; one
knee-form shape per block pair (1 + 3, 2 + 4), so each change block shares its
matched fixed block's elapsed-time collapse; shared sensory noise and NDT
{1, 2, 3} (pigeon.stopping.NDT_VALUES). The models differ only in what the change blocks do around the change
point ``cp`` (the decision step at which the change is visible):

    none            (a) one level for the whole change block
    step_lag<D>     (b) the level steps to a post-change value at decision step
                        cp + D, for D in LAGS (each its own fit; the best D per
                        subject estimates when the bound changes)
    ramp            (d) (b) at the subject's best D, plus a ramp over the last
                        RAMP_STEPS decision steps before the step (a fixed
                        percentage change per step; ``pre_slope_anchor`` = L)
    collapse        (e) (b) at the subject's best D, plus the change block's own
                        extra late slope after the knee on every trial (a
                        change-block collapse on elapsed time, the alternative
                        to the ramp)

(d) and (e) add one parameter per change block each. The step and the ramp are
placed by shifting the change blocks' ``change_point`` column by D; the
on-screen positions (and so the SNR change in MXSC) are untouched.

Search: every fit runs from the three starting knees (pigeon.stopping.KNEE_STARTS)
plus a warm start from the model nested in it (b from a; d and e from b at the
best D), keeping the best, so no model's penalized objective is worse than its
nested one's and all D values get the same search. (The NLL alone can be: the
fits minimize NLL plus the smoothing penalty on the slopes, so a richer model
can trade a little NLL for a smaller penalty; see pigeon.cp_models.)

Writes data/processed/stopping_fits_<cp|rc>_models_<model>.pkl (one row per
subject x block; ``lag`` column; ramp fits with a non-default length are named
ramp<L>). Models whose file exists are loaded, not refit (``--refit`` forces),
so a run can be split over several nights. Run from the project root, detached:

    nohup caffeinate -i uv run python scripts/run_stopping_fits_cp_models.py --task RC \\
        > data/processed/stopping_fits_rc_models.log 2>&1 &

``--models`` picks a subset (in dependency order: none, step, ramp, collapse),
``--ramp-steps 10`` runs the robustness ramp, and ``--data-dir``/``--out-dir``
re-point the raw and processed folders.

``--cv`` also cross-validates every model fit here (pigeon.stopping.
cross_validate_stopping_models; each fold refit from the full-data fit) and writes
stopping_cv_<cp|rc>_models_<model>.pkl (one row per subject x fold; existing files
are loaded unless ``--refit`` or ``--redo-cv``, which reruns the CV but loads the fits). Each step lag is cross-validated separately, so the
step model's held-out likelihood can choose the lag on each fold's training trials
(pigeon.cp_models.get_cv_step_nll); ramp and collapse are cross-validated at the
full-data best lag, so they are compared with the step model scored at that same lag
(pigeon.cp_models.get_cv_step_nll_at_lag), not with the lag-per-fold step score, which
would credit them with the full-data lag choice.
"""

import argparse
import time
from pathlib import Path

import numpy as np
import pandas as pd

from pigeon.path_defaults import RAW_DATA_DIR
from pigeon.stopping import cross_validate_stopping_models, fit_stopping_models, get_stopping_model_trials

OUT_DIR = Path("data/processed")
BLOCKS = [1, 2, 3, 4]
FILE_PREFIX = {"MXSC": "cp", "RC": "rc"}
LAGS = (-2, -1, 0, 1, 2)
RAMP_STEPS = 5
MODELS = ("none", "step", "ramp", "collapse")
COMMON = {"group_col": "condition", "time_course_col": "pair"}


def log(msg):
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {msg}", flush=True)


def get_out_file(out_dir, task, name, kind="fits"):
    """stopping_<fits|cv>_<cp|rc>_models_<name>.pkl."""
    return Path(out_dir) / f"stopping_{kind}_{FILE_PREFIX[task]}_models_{name}.pkl"


def shift_change_points(data_table, lags):
    """Copy with each change-block trial's change_point moved by its subject's lag (int or {subject: lag})."""
    d = data_table.copy()
    lc = d["change_point"] > 0
    shift = d.loc[lc, "subject_index"].map(lags) if isinstance(lags, dict) else lags
    d.loc[lc, "change_point"] = d.loc[lc, "change_point"] + shift
    if (d.loc[lc, "change_point"] < 1).any():
        raise ValueError("a lag moved a change point before step 1.")
    return d


def get_best_lags(step_fits):
    """{subject: lag} with the lowest NLL over the step_lag fits (same parameter count at every lag)."""
    nll = step_fits.groupby(["subject_index", "lag"])["nll"].first().unstack()
    return nll.idxmin(axis=1).astype(int).to_dict()


def fit_model(data_table, task, name, warm=None, lag=0, **kwargs):
    """fit_stopping_models with the common settings and a per-subject warm start from ``warm`` (or None)."""
    subject_kwargs = None
    if warm is not None:
        subject_kwargs = {s: {"start_fit": rows} for s, rows in warm.groupby("subject_index")}
    t0 = time.time()
    f = fit_stopping_models(data_table, subject_kwargs=subject_kwargs, **COMMON, **kwargs)
    f = f.assign(task=task, model=name, lag=f["subject_index"].map(lag) if isinstance(lag, dict) else lag)
    n_bad = int((~f.groupby("subject_index").success.first()).sum())
    log(f"{name}: {f.subject_index.nunique()} subjects in {(time.time() - t0) / 60:.1f} min; {n_bad} did not converge")
    return f


def main(
    task="MXSC",
    models=MODELS,
    ramp_steps=RAMP_STEPS,
    refit=False,
    data_dir=RAW_DATA_DIR,
    out_dir=OUT_DIR,
    cv=False,
    redo_cv=False,
):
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

    def get_fits(name, fit, data=None, **kwargs):
        """Load or fit model ``name``; with ``cv``, also load or run its cross-validation (``data``, ``kwargs``)."""
        out = get_out_file(out_dir, task, name)
        if out.exists() and not refit:
            log(f"{name}: loaded {out}")
            f = pd.read_pickle(out)
        else:
            f = fit()
            f.to_pickle(out)
            log(f"wrote {out}")
        if cv:
            cv_out = get_out_file(out_dir, task, name, kind="cv")
            if cv_out.exists() and not (refit or redo_cv):
                log(f"{name} CV: loaded {cv_out}")
            else:
                t0 = time.time()
                c = cross_validate_stopping_models(data, f, **COMMON, **kwargs).assign(task=task, model=name)
                c["lag"] = c["subject_index"].map(f.groupby("subject_index")["lag"].first())
                c.to_pickle(cv_out)
                log(
                    f"{name} CV: {c.subject_index.nunique()} subjects in {(time.time() - t0) / 60:.1f} min; "
                    f"{int(c.heldout_nll.isna().sum())} folds failed, {int(c.n_floored.sum())} of "
                    f"{int(c.n_heldout.sum())} held-out trials at the likelihood floor; wrote {cv_out}"
                )
        return f

    # Each model needs the one it is warm-started from, so earlier models are loaded (or fit) as needed.
    none = get_fits("none", lambda: fit_model(d, task, "none"), data=d)
    if not {"step", "ramp", "collapse"} & set(models):
        return
    steps = pd.concat(
        [
            get_fits(
                f"step_lag{lag}",
                lambda lag=lag: fit_model(
                    shift_change_points(d, lag),
                    task,
                    f"step_lag{lag}",
                    warm=none,
                    lag=lag,
                    post_params=("bound_scale",),
                ),
                data=shift_change_points(d, lag),
                post_params=("bound_scale",),
            )
            for lag in LAGS
        ],
        ignore_index=True,
    )
    best = get_best_lags(steps)
    log(f"best lag per subject: {pd.Series(best).value_counts().sort_index().to_dict()}")
    step_best = pd.concat([g for (s, lag), g in steps.groupby(["subject_index", "lag"]) if best[s] == lag])
    d_best = shift_change_points(d, best)
    if "ramp" in models:
        name = "ramp" if ramp_steps == RAMP_STEPS else f"ramp{ramp_steps}"
        get_fits(
            name,
            lambda: fit_model(
                d_best,
                task,
                name,
                warm=step_best,
                lag=best,
                post_params=("bound_scale", "pre_slope"),
                pre_slope_anchor=ramp_steps,
            ),
            data=d_best,
            post_params=("bound_scale", "pre_slope"),
            pre_slope_anchor=ramp_steps,
        )
    if "collapse" in models:
        get_fits(
            "collapse",
            lambda: fit_model(
                d_best, task, "collapse", warm=step_best, lag=best, post_params=("bound_scale", "extra_late_slope")
            ),
            data=d_best,
            post_params=("bound_scale", "extra_late_slope"),
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--task", default="MXSC", choices=list(FILE_PREFIX))
    parser.add_argument("--models", nargs="*", default=list(MODELS), choices=list(MODELS))
    parser.add_argument("--ramp-steps", type=int, default=RAMP_STEPS)
    parser.add_argument("--refit", action="store_true")
    parser.add_argument("--data-dir", type=Path, default=RAW_DATA_DIR)
    parser.add_argument("--out-dir", type=Path, default=OUT_DIR)
    parser.add_argument("--cv", action="store_true")
    parser.add_argument("--redo-cv", action="store_true", help="rerun the CV of existing fits (implies --cv)")
    args = parser.parse_args()
    main(
        args.task,
        args.models,
        args.ramp_steps,
        args.refit,
        args.data_dir,
        args.out_dir,
        args.cv or args.redo_cv,
        args.redo_cv,
    )
