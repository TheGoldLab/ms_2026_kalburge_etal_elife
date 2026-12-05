"""Profile likelihoods of the change-point model set's parameters of interest (Figures 5 and 6), per subject.

For each subject with a change-point model-set fit (run_stopping_fits_cp_models.py) and each
change block (B3, B4), sweeps one parameter of interest outward from its fitted value in both
directions, refitting every other parameter at each value (pigeon.stopping.fit_stopping_model's
``profile`` constraint), until the penalized objective has risen by more than ``STOP`` above
the fitted optimum or the sweep reaches its last offset:

    model     param             held quantity (transformed scale)
    step      level             log(change-block level / matched fixed-block level)
    step      step              log(post-switch level / pre-switch level), change block
    ramp      slope_pre         ramp slope (change in log bound per step), change block
    collapse  extra_late_slope  extra late slope after the knee, change block

The step model is the subject's best-lag fit; ramp and collapse are fit at that lag (as in the
model set), with the same change-point shift. Each point is a single L-BFGS-B run warm-started
from the previous point's fit (the first from the model-set fit itself), so a sweep follows
one basin. ``pigeon.cp_models.get_profile_ci`` turns the sweeps into intervals. A sweep also
ends when the held parameter would leave its search limits (an edge fit, e.g. a level at the
bound-scale limit): the fits never go beyond them, so that side is censored there.

The objective profiled is the penalized one the fits minimize (``objective``); ``nll`` is
stored too. Slopes carry the smoothing prior (SD 0.5 on the change over 10 steps), so their
penalized profile is a little narrower than the plain likelihood's.

Writes data/processed/<cp|rc>_profiles.pkl, one row per point: ``task``, ``subject_index``,
``model``, ``param``, ``group``, ``direction`` (-1, +1), ``offset`` (from the fitted value),
``value``, ``objective``, ``nll``, ``success``, ``in_limits`` (False only for an offset-0 point
of a fit already at a limit). Partial results are saved as jobs finish, and a
rerun skips the (subject, model, param, group, direction) sweeps already in the file. Run from
the project root, detached (both tasks ~ one night on 18 cores):

    nohup caffeinate -i uv run python scripts/run_cp_profiles.py --task RC \\
        > data/processed/rc_profiles.log 2>&1 &
"""

import argparse
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import pandas as pd

from pigeon.cp_models import CHANGE_BLOCKS, FILE_PREFIX, RAMP_STEPS, get_best_step_fits, load_cp_model_fits
from pigeon.path_defaults import RAW_DATA_DIR
from pigeon.stopping import fit_stopping_model, get_stopping_model_trials

OUT_DIR = Path("data/processed")
BLOCKS = [1, 2, 3, 4]
STOP = 3.0  # objective rise that ends a sweep (the 95% interval needs 1.92)
LOG_OFFSETS = (0.05, 0.1, 0.2, 0.35, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0)
SLOPE_OFFSETS = (0.002, 0.005, 0.01, 0.02, 0.035, 0.05, 0.075, 0.1, 0.15, 0.2, 0.3)
SLOPE_LIMIT = 0.15  # pigeon.stopping's slope search limits are +-0.15
COMMON = {"group_col": "condition", "time_course_col": "pair"}
MODEL_KWARGS = {
    "step": {"post_params": ("bound_scale",)},
    "ramp": {"post_params": ("bound_scale", "pre_slope"), "pre_slope_anchor": RAMP_STEPS},
    "collapse": {"post_params": ("bound_scale", "extra_late_slope")},
}
PARAMS = (("step", "level"), ("step", "step"), ("ramp", "slope_pre"), ("collapse", "extra_late_slope"))


def log(msg):
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {msg}", flush=True)


def get_constraint(param, group, rows):
    """(profile dict without 'value', fitted value on the transformed scale) for one parameter of interest."""
    r = rows.set_index("group")
    if param == "level":
        fixed = CHANGE_BLOCKS[group]
        prof = {"name": "bound_scale", "group": group, "ref_name": "bound_scale", "ref_group": fixed}
        return prof, float(np.log(r.loc[group, "bound_scale"] / r.loc[fixed, "bound_scale"]))
    if param == "step":
        prof = {"name": "bound_scale_post", "group": group, "ref_name": "bound_scale", "ref_group": group}
        return prof, float(np.log(r.loc[group, "bound_scale_post"] / r.loc[group, "bound_scale"]))
    return {"name": param, "group": group}, float(r.loc[group, param])


def sweep(job):
    """One direction of one profile: list of point rows."""
    task, subj, model, param, group, direction, trials, rows = job
    prof, v_hat = get_constraint(param, group, rows)
    slope = param not in ("level", "step")
    offsets = (0.0, *(SLOPE_OFFSETS if slope else LOG_OFFSETS))
    out, start, best = [], rows, np.inf
    for off in offsets:
        value = v_hat + direction * off
        if slope and abs(value) > SLOPE_LIMIT:
            value = float(np.clip(value, -SLOPE_LIMIT, SLOPE_LIMIT))
            if out and np.isclose(out[-1]["value"], value):
                break
        try:
            fit = fit_stopping_model(
                trials,
                start_fit=start,
                knee_starts=(),
                profile={**prof, "value": value},
                **COMMON,
                **MODEL_KWARGS[model],
            )
        except Exception as err:  # noqa: BLE001 -- keep the sweep's other points
            log(f"{task} {subj} {model} {param} {group} {direction:+d} offset {off}: {err!r}")
            break
        if out and not fit["profile_in_limits"]:
            # The held parameter left its search limits (an edge fit): the fits never go there, so the
            # sweep ends at the last in-limit point and that side is censored.
            break
        best = min(best, fit["objective"])
        out.append(
            {
                "task": task,
                "subject_index": subj,
                "model": model,
                "param": param,
                "group": group,
                "direction": direction,
                "offset": off,
                "value": value,
                "objective": fit["objective"],
                "nll": fit["nll"],
                "success": fit["success"],
                "in_limits": fit["profile_in_limits"],
            }
        )
        start = fit["params"]
        # Relative to the lowest point so far: a model-set fit can sit a little short of its optimum.
        if fit["objective"] - best > STOP or (slope and abs(value) >= SLOPE_LIMIT):
            break
    return out


def shift_change_points(trials, lag):
    """Copy of one subject's trials with the change blocks' change_point moved by ``lag`` (as in the model set)."""
    d = trials.copy()
    lc = d["change_point"] > 0
    d.loc[lc, "change_point"] = d.loc[lc, "change_point"] + lag
    return d


def main(task, max_workers=None, data_dir=RAW_DATA_DIR, out_dir=OUT_DIR, subjects=None):
    out_file = Path(out_dir) / f"{FILE_PREFIX[task]}_profiles.pkl"
    done = pd.read_pickle(out_file) if out_file.exists() else pd.DataFrame()
    key = ["subject_index", "model", "param", "group", "direction"]
    finished = set(map(tuple, done[key].drop_duplicates().to_numpy())) if len(done) else set()

    model_fits = load_cp_model_fits(task, processed_dir=out_dir)
    fits = {"step": get_best_step_fits(model_fits), "ramp": model_fits["ramp"], "collapse": model_fits["collapse"]}
    lags = fits["step"].groupby("subject_index")["lag"].first()
    d = get_stopping_model_trials(task, BLOCKS, data_dir=data_dir)
    d["pair"] = np.where(d["block_index"].isin([1, 3]), "low", "high")
    jobs = []
    for subj, lag in lags.items():
        if subjects is not None and subj not in subjects:
            continue
        trials = shift_change_points(d[d["subject_index"] == subj], int(lag))
        for model, param in PARAMS:
            rows = fits[model][fits[model]["subject_index"] == subj]
            for group in CHANGE_BLOCKS:
                for direction in (-1, 1):
                    if (subj, model, param, group, direction) not in finished:
                        jobs.append((task, int(subj), model, param, group, direction, trials, rows))
    log(f"{task}: {len(jobs)} sweeps to run ({len(finished)} already done)")
    results, t0, last_save = [done] if len(done) else [], time.time(), time.time()
    with ProcessPoolExecutor(max_workers=max_workers) as pool:
        futures = [pool.submit(sweep, job) for job in jobs]
        for n, fut in enumerate(as_completed(futures), 1):
            results.append(pd.DataFrame(fut.result()))
            if time.time() - last_save > 600 or n == len(futures):
                pd.concat(results, ignore_index=True).to_pickle(out_file)
                last_save = time.time()
                log(f"{n}/{len(futures)} sweeps, {(time.time() - t0) / 60:.0f} min; saved {out_file}")
    if not jobs:
        log("nothing to do")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--task", choices=list(FILE_PREFIX), required=True)
    parser.add_argument("--max-workers", type=int, default=None)
    parser.add_argument("--subjects", type=int, nargs="*", default=None, help="subset (for a quick test)")
    parser.add_argument("--data-dir", type=Path, default=RAW_DATA_DIR)
    parser.add_argument("--out-dir", type=Path, default=OUT_DIR)
    args = parser.parse_args()
    main(args.task, args.max_workers, args.data_dir, args.out_dir, args.subjects)
