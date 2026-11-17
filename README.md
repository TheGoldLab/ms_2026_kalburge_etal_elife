Analysis code for:

**Human decision-makers terminate evidence accumulation using flexible decision rules**

Kalburge I, Dallstream A, Josić K, Kilpatrick ZP, Ding L, Gold JI

---

## Setup

1. **Install** (Python ≥ 3.13, with [uv](https://github.com/astral-sh/uv)): `uv sync`. This installs
   the `pigeon` package (in `src/pigeon/`, editable), so notebooks and scripts import it from anywhere.
2. **Unpack the raw data**: `scripts/unpack_data.sh`. This extracts the frozen archive
   `data/pigeon_raw_human.tar.gz` into `../Data/Raw/Human` (a `Data/Raw/Human` directory next
   to this repo, not inside it), where `src/pigeon/path_defaults.py` expects it. Safe to re-run.
   The archive is de-identified: each participant is a code (`OL-S001`, `CP26-S012`, ...) in the
   file name and the `participant` column, and Prolific IDs are removed.
3. **Run the model fits** (below), then the figure notebooks.

**Tests** (`tests/`, one file per package module; each file's docstring says what it covers):

- `uv run pytest`: the fast tests (under a minute). Run after any change to the package.
- `uv run pytest -m slow`: the 18 slow tests (16 stopping-model fits, which simulate data from known
  parameters and check that the fits recover them, and 2 ideal-observer checks; about an hour).

`tests/README.md` lists what each test file covers.
- `uv run pytest -m ""`: everything.

Lint and format the package, scripts and tests only: `uv run ruff check --fix src scripts tests`,
`uv run ruff format src scripts tests`. Without the paths, ruff also rewrites the notebooks and the task code.

---

## Pipeline

Figures 2S1–5 and 8 rest on a trial-level **stopping model** (`src/pigeon/stopping.py`): a bound that falls
from a high start to a pivot bound and then declines slowly, varies from trial to trial, and is
compared with the perceived (noisy) position, plus guesses, anticipations and lapses; the
non-decision time (1, 2 or 3 steps since 2026-11-17; previously 1 or 2) is marginalized. The change-point figures (6 and 7) fit a set of
models built on the same likelihood (`src/pigeon/cp_models.py` loads and summarizes them). Fits take hours, so they run as scripts and
are cached in `data/processed/` (not tracked by git). Run scripts from the project root, e.g.
`nohup caffeinate -i uv run python scripts/run_stopping_fits.py > data/processed/stopping_fits.log 2>&1 &`.

| Step | Script | Output (`data/processed/`) | Used by |
|---|---|---|---|
| 1 | `run_stopping_fits.py main` | `stopping_fits_main.pkl` | Figs 2S1, 3, 3S1–3S6, 4, 5, 5S1, 5S3, 8 |
| 1a | `patch_main_from_nested.py`, then `add_guess_share.py` (after 1 and its nested variants `knee_flat`, `no_noise`) | `stopping_fits_main.pkl` (in place) | as step 1 |
| 2 | `run_stopping_fits.py <variants>` (alternatives; see the script) | `stopping_fits_<variant>.pkl` | Fig 3S1 |
| 2 | `run_stopping_fits.py --cv-only main <variants>` (after 1a and 2: 5-fold cross-validation, each fold refit from the full fit) | `stopping_cv_<variant>.pkl` | Fig 3S1 (model comparison) |
| 2 | `run_stopping_fits.py mx_by_snr`, then `add_guess_share.py` | `stopping_fits_mx_by_snr.pkl` | Figs 5, 5S1, 8 |
| 2 | `run_stopping_fits.py no_penalty` | `stopping_fits_no_penalty.pkl` | Methods (robustness of the time-course prior) |
| 3 | `run_stopping_bootstrap.py` (after 1) | `stopping_bootstrap.pkl` | Figs 3S1, 4 |
| 3 | `run_stopping_late_slope.py` (after 1) | `stopping_late_slope.pkl` | Fig 5S1 |
| 3 | `run_optimal_collapse.py` (after 1: reads the mean NDT) | `optimal_collapse.pkl` | Fig 5S3 |
| 4 | `run_stopping_fits_cp_models.py --cv --task RC` and `--task MXSC` | `stopping_fits_<rc\|cp>_models_<model>.pkl`, `stopping_cv_<rc\|cp>_models_<model>.pkl` | Figs 6, 6S1, 7, 7S1 |
| 5 | `run_rc_ideal_observer.py`, `run_cp_ideal_observer.py` (after 4) | `rc_ideal_observer.pkl`, `cp_ideal_observer.pkl` | Figs 6, 7 |
| 5 | `run_cp_model_incentives.py --task RC` and `--task MXSC` (after 4) | `<rc\|cp>_model_incentives.pkl` | Figs 6, 7 |
| 5 | `run_cp_step_null.py --task RC` and `--task MXSC` (after 4) | `<rc\|cp>_step_null.pkl` | Figs 6, 7 (last statistics cell) |
| 5 | `run_cp_model_recovery.py`, `run_cp_profiles.py` (after 4) | `<rc\|cp>_model_recovery.pkl`, `<rc\|cp>_profiles.pkl` | Methods (model checks) |
| 5 | `run_cp_reweighting_test.py --task MXSC` and `--task RC` (after 4; ~2 min each) | `<cp\|rc>_reweighting_test.pkl` | Fig 7 Results, Methods (bound change vs. evidence reweighting) |
| 6 | `run_reward_incentives.py` (after 1 and 4: reads the mean NDTs) | `reward_incentives.pkl` | Fig 8 |

`scripts/run_overnight_ndt3.sh` runs steps 1-6 in order (the NDT {1, 2, 3} refit of 2026-11-17).

The RC task design (`Design_rcTask`) uses two more scripts: `run_stopping_fits_cp.py --task MXSC`
(`stopping_fits_cp_pivot_pair.pkl`), then `run_rc_power.py`.

Superseded notebooks, scripts and the bound bias correction were removed on 2026-11-09; the git tag
`pre-cleanup-2026-11-09` keeps them.

Run a notebook in place, e.g.
`OMP_NUM_THREADS=1 uv run jupyter nbconvert --to notebook --execute --inplace notebooks/figures/Figure03_boundSummary.ipynb`.
Figures are saved (PDF and PNG) to `../Figures`.

Table 1 (task settings of every cohort and block, n started and finished) is built by
`uv run python scripts/make_table1.py`, which writes `../Figures/Table01.xlsx`. Table 2 (the
stopping model's parameters and fit ranges, `../Figures/Table02.xlsx`) is written by hand; its ranges
are the limits in `src/pigeon/stopping.py`.

---

## Notebooks

In `notebooks/figures/` (`Figure` notebooks), `notebooks/explore/` (`Explore_`) and `notebooks/design/` (`Design_`).

| Notebook | Contents |
|---|---|
| `Figure02_performanceSummary` | Example trajectories, NDT congruence, accuracy vs. median DT with the ideal observer (cohort 1) |
| `Figure02S01_RRSummary` | Reward rate as % of the best fixed bound's, all blocks of both cohorts |
| `Figure03_boundSummary` | Stopping-model schematic; the direct bound measure, data vs. model; bound shape; sources of commitments |
| `Figure03S01_modelComparison` | Model comparison (5-fold cross-validated log-likelihood vs. alternative stopping models) and parameter recovery (bootstrap) |
| `Figure03S02_modelFitQuality` | RT distributions and accuracy vs. RT, data vs. model |
| `Figure03S03_suboptimalBehavior` | Trial-by-trial choice prediction vs. guess + lapse fraction; incongruent choices and premature crossings, data vs. model, and their sources in the model |
| `Figure03S04_stepsBeforeDecision` | Last and penultimate steps before the decision, data vs. model |
| `Figure03S05_conditionalAccuracy` | Conditional accuracy functions, data vs. model |
| `Figure04_RRvsBound` | Pivot bound vs. reward rate with the fixed-bound optimum; within-block adaptation |
| `Figure04S01_postErrorBound` | Post-error change in the bound, data vs. model (no trial history); early- vs. late-block test for the text |
| `Figure04S02_RRvsBoundPD` | The same for the predefined-bound task |
| `Figure05_mixedVsBlockedSNR` | Low- vs. high-SNR pivot bounds, blocked vs. mixed SNR, on reward-rate surfaces |
| `Figure05S01_collapseByCondition` | Late bound slope (after the transition) in every condition |
| `Figure05S02_blockedSNRPD` | Low- vs. high-SNR bounds in the predefined-bound task (Figure 5's top row for PD) |
| `Figure05S03_optimalCollapse` | Optimal bound over the trial with zero-SNR trials mixed in, and its gain over the best flat bound (data: `scripts/run_optimal_collapse.py`) |
| `Figure06_rcSummary` | Reward-change task: bound course around the switch (step model) vs. ideal observer and own-model best, with level and step reward-rate incentives |
| `Figure06S01_rcModels` | Change-point model set (schematics), then the reward-change model comparison, step timing, ramp and collapse slopes |
| `Figure07_scSummary` | SNR-change task: bound course around the switch (step model) vs. ideal observer and own-model best, with level and step reward-rate incentives |
| `Figure07S01_scModels` | SNR-change model comparison, step timing, ramp and collapse slopes |
| `Figure08_rewardRateIncentives` | How many blocks an ideal participant would need to tell each bound policy from the best, with participants' bounds (penalty, mixed-SNR, reward-change and SNR-change blocks) |
| `Explore_NDT` | How `get_bounds` estimates the NDT |
| `Explore_boundDefinition` | How `get_bounds` defines the bound at the commit step (peak-step rule) |
| `Explore_trialQuality` | Congruence vs. RT: why the shortest trials are filtered from the direct bound measure |
| `Explore_subjectRawData` | One change-point subject's bounds and step trajectories, all four blocks |
| `Design_cpSNRs` | How the SNRs of the 2026 change-point cohort (0.2 and 0.6) were chosen |
| `Design_rcTask` | Ideal-observer bounds for the reward-change (RC) task design |

---

## Repository layout

| Directory | Contents |
|---|---|
| `src/pigeon/` | The analysis package (below) |
| `notebooks/` | `figures/` (one notebook per figure), `explore/` (analyses behind methods choices, data exploration), `design/` (task design) |
| `scripts/` | Model-fitting and simulation scripts (Pipeline) and `unpack_data.sh` |
| `tests/` | Tests of the package (Setup) |
| `data/` | The raw-data archive, and processed outputs in `data/processed/` |
| `task/` | Task code participants ran: `OL-MX-PD/` (cohorts 1–3: blocked SNR, mixed SNR, predefined bound), `RC/` (cohort 4, reward change), `MXSC/` (cohort 5, SNR change); see each folder's README |

Raw data (unpacked into `../Data/Raw/Human/`): one folder of per-subject CSVs per task: `OL`
(cohort 1, blocked SNR), `MX` (cohort 2, mixed SNR), `PD` (cohort 3, predefined bound), `RC`
(cohort 4, reward change), `MXSC` (cohort 5, SNR change). `get_data_table(task_type=...)` reads the
folder of that name.

---

## Package (`src/pigeon/`)

| Module | Contents |
|---|---|
| `data.py` | `get_data_table` (load trials), `get_bounds` (direct bound measure, NDT, DT, RT cutoffs), `get_good_trial_array` (standard trial filter), summaries |
| `stopping.py` | The stopping model: likelihood, `fit_stopping_model(s)`, simulation, `get_stopping_model_trials` (the trial selection for all fits) and helpers for the Figure 3 comparisons |
| `adaptation.py` | Within-block adaptation time constants (τ) and trial-to-trial structure of the bound |
| `simulation.py` | Fixed-bound simulations of whole blocks (reward-rate benchmarks) and of single trials |
| `ideal_observer.py` | Reward-rate-optimal bounds by dynamic programming: zero-SNR mixtures (Fig 5S3), the change-point ideal observers (Figs 6, 7), RC task design |
| `cp_models.py` | Load and summarize the change-point model set (Figs 6, 7, 6S1, 7S1): model comparison, step timing, block parameters, incentives, step-ratio null |
| `cp_reweighting.py` | Fig 7 check that the post-change bound step is not evidence reweighting: weight of the pre-change position in stopping and choice, subject bootstrap, comparison with simulations |
| `incentives.py` | Reward-rate moments of bound policies (ideal participant) and their discriminability from the best policy within a block |
| `schematic.py` | Schematic panels of the stopping model and the change-point models (Figs 3, 6S1) |
| `plotting.py` | Shared figure style: fonts and sizes, color roles, panel letters, p and ρ formatting |
| `path_defaults.py` | All file and directory paths |
