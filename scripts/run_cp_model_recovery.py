"""Model recovery for the change-point model set (Figures 6 and 7): can the fits tell none, step, ramp and collapse apart?

For each generating model (none, step, ramp, collapse) and each subject, simulates a data set
from that subject's own fit of the model (run_stopping_fits_cp_models.py; step = the best-lag
fit) with the subject's real trial count per block and real switch steps: blocks 1 and 2 fixed,
3 and 4 with the switch (MXSC: step mean 0.01 -> 0.03 in B3, 0.03 -> 0.01 in B4; RC: step mean
0.01 throughout, reward switch only, which the model sees only through the bound). The bound
steps at cp + D with the subject's fitted lag D (none: no step). Simulated trials longer than
the task's 50-step timeout are dropped, as timeouts are in the data.

Every candidate model (the same four) is then fit to every simulated data set at the
generating subject's best lag (lag is known, not re-estimated). To keep this to one night each
fit is a single L-BFGS-B run warm-started from the generating parameters (parameters a
candidate lacks are dropped; ones it adds start at their defaults: no step, zero slopes), the
same start for every candidate, rather than the model set's three knee starts plus nested warm
starts.

Writes data/processed/<cp|rc>_model_recovery.pkl: fit_stopping_models rows plus ``task``,
``gen_model``, ``fit_model``, ``lag``, ``n_timeouts`` (simulated trials dropped for that
subject). Finished (gen_model, fit_model) pairs already in the file are skipped on a rerun.
Run from the project root, detached (~3 h per task on 18 cores):

    nohup caffeinate -i uv run python scripts/run_cp_model_recovery.py --task RC \\
        > data/processed/rc_model_recovery.log 2>&1 &
"""

import argparse
import time
from pathlib import Path

import numpy as np
import pandas as pd

from pigeon.cp_models import FILE_PREFIX, RAMP_STEPS, get_best_step_fits, load_cp_model_fits
from pigeon.ideal_observer import MAX_STEPS
from pigeon.path_defaults import RAW_DATA_DIR
from pigeon.stopping import (
    KNEE_PARAMS,
    fit_stopping_models,
    get_fit_ndt,
    get_stopping_model_trials,
    simulate_stopping_trials,
)

OUT_DIR = Path("data/processed")
BLOCKS = [1, 2, 3, 4]
SEED = 20261104
MODELS = ("none", "step", "ramp", "collapse")
COMMON = {"group_col": "condition", "time_course_col": "pair"}
FIT_KWARGS = {
    "none": {},
    "step": {"post_params": ("bound_scale",)},
    "ramp": {"post_params": ("bound_scale", "pre_slope"), "pre_slope_anchor": RAMP_STEPS},
    "collapse": {"post_params": ("bound_scale", "extra_late_slope")},
}
# task: {block: post-switch step mean} (pre-switch means are the data's)
POST_MEAN = {"MXSC": {3: 0.03, 4: 0.01}, "RC": {3: 0.01, 4: 0.01}}


def log(msg):
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {msg}", flush=True)


def simulate_subject(task, gen_model, rows, trials, lag, rng, post_gain=None):
    """One subject's simulated trials (all four blocks) from one generating model's fit rows.

    ``post_gain`` ({block: gain} or None) reweights perceived movement after the change point in
    the change blocks (simulate_stopping_trials' ``post_gain``; used by run_cp_reweighting_test.py).
    """
    f_by_group = rows.set_index("group")
    out = []
    for (cond, block), cell in trials.groupby(["condition", "block_index"]):
        f = f_by_group.loc[cond]
        cp = cell["change_point"].fillna(0).astype(int).to_numpy()
        means = (cell["snr"].abs() * cell["step_std"]).round(6).unique()
        if len(means) != 1:
            raise ValueError(f"expected one step mean in {cond}; got {means}.")
        extra = {}
        if (cp > 0).any():
            extra["generative_mean_post"] = POST_MEAN[task][int(block)]
            if post_gain is not None:
                extra["post_gain"] = post_gain[int(block)]
            if gen_model != "none":
                extra["bound_scale_post"] = f["bound_scale_post"]
                extra["bound_change_point"] = np.where(cp > 0, cp + lag, 0)
            if gen_model == "ramp":
                extra.update(slope_pre=f["slope_pre"], pre_slope_anchor=RAMP_STEPS)
            if gen_model == "collapse":
                extra["extra_late_slope"] = f["extra_late_slope"]
        sim = simulate_stopping_trials(
            len(cell),
            float(means[0]),
            float(cell["step_std"].iloc[0]),
            f["bound_scale"],
            f["bound_cv"],
            f["guess_rate"],
            f["lapse_rate"],
            f["anticipation_rate"],
            f["sensory_std"],
            knee_shape=tuple(f[c] for c in KNEE_PARAMS),
            **get_fit_ndt(f),
            change_point=cp,
            max_steps=MAX_STEPS + 3,
            rng=rng,
            **extra,
        )
        sim["condition"], sim["block_index"] = cond, block
        sim["pair"] = "low" if block in (1, 3) else "high"
        out.append(sim)
    sim = pd.concat(out, ignore_index=True)
    return sim[sim["RT"] <= MAX_STEPS].copy(), int((sim["RT"] > MAX_STEPS).sum())


def main(task, models=MODELS, seed=SEED, max_workers=None, data_dir=RAW_DATA_DIR, out_dir=OUT_DIR):
    out_file = Path(out_dir) / f"{FILE_PREFIX[task]}_model_recovery.pkl"
    done = pd.read_pickle(out_file) if out_file.exists() else pd.DataFrame()
    finished = set(map(tuple, done[["gen_model", "fit_model"]].drop_duplicates().to_numpy())) if len(done) else set()

    model_fits = load_cp_model_fits(task, processed_dir=out_dir)
    gen_fits = {
        "none": model_fits["none"],
        "step": get_best_step_fits(model_fits),
        "ramp": model_fits["ramp"],
        "collapse": model_fits["collapse"],
    }
    lags = gen_fits["step"].groupby("subject_index")["lag"].first().astype(int)
    d = get_stopping_model_trials(task, BLOCKS, data_dir=data_dir)
    d = d[d["subject_index"].isin(lags.index)]
    results = [done] if len(done) else []
    for gi, gen in enumerate(models):
        if all((gen, fm) in finished for fm in models):
            continue
        sims, n_timeouts = [], {}
        for subj, lag in lags.items():
            rng = np.random.default_rng([seed, gi, int(subj)])
            rows = gen_fits[gen][gen_fits[gen]["subject_index"] == subj]
            sim, n_timeouts[subj] = simulate_subject(task, gen, rows, d[d["subject_index"] == subj], lag, rng)
            # The fits see the bound change at cp + lag, as the model set does (on-screen switch untouched).
            lc = sim["change_point"] > 0
            sim.loc[lc, "change_point"] = sim.loc[lc, "change_point"] + lag
            sims.append(sim.assign(subject_index=subj))
        sim = pd.concat(sims, ignore_index=True)
        log(f"{task} gen {gen}: {len(sim):,} simulated trials, {sum(n_timeouts.values())} timeouts dropped")
        warm = {s: {"start_fit": r, "knee_starts": ()} for s, r in gen_fits[gen].groupby("subject_index")}
        for fm in models:
            if (gen, fm) in finished:
                continue
            t0 = time.time()
            f = fit_stopping_models(sim, max_workers=max_workers, subject_kwargs=warm, **COMMON, **FIT_KWARGS[fm])
            f = f.assign(task=task, gen_model=gen, fit_model=fm, lag=f["subject_index"].map(lags))
            f["n_timeouts"] = f["subject_index"].map(n_timeouts)
            n_bad = int((~f.groupby("subject_index").success.first()).sum())
            log(f"  fit {fm}: {(time.time() - t0) / 60:.1f} min, {n_bad} did not converge")
            results.append(f)
            pd.concat(results, ignore_index=True).to_pickle(out_file)
    log(f"wrote {out_file}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--task", choices=list(FILE_PREFIX), required=True)
    parser.add_argument("--models", nargs="*", default=list(MODELS), choices=list(MODELS))
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--max-workers", type=int, default=None)
    parser.add_argument("--data-dir", type=Path, default=RAW_DATA_DIR)
    parser.add_argument("--out-dir", type=Path, default=OUT_DIR)
    args = parser.parse_args()
    main(args.task, args.models, args.seed, args.max_workers, args.data_dir, args.out_dir)
