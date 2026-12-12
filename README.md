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
   The archive holds all five cohorts (`OL`, `MX`, `PD`, `RC`, `MXSC`; see Cohorts) and is
   de-identified: each participant is a code (`OL-S001`, `RC-S001`, `CP26-S012`, ...) in the file name and
   the `participant` column, and Prolific, study and session IDs are removed. Codes follow the loader's
   sorted file order, so `subject_index` is the same as in the original files.
3. **Run the model fits** (below), then the figure notebooks.

**Tests** (`tests/`, one file per package module; each file's docstring says what it covers):

- `uv run pytest`: the fast tests (about 10 s). Run after any change to the package.
- `uv run pytest -m slow`: the 19 slow tests (17 stopping-model fits, which simulate data from known
  parameters and check that the fits recover them, and 2 ideal-observer checks; about an hour).
- `uv run pytest -m ""`: everything.

`tests/README.md` lists what each test file covers.

Lint and format the package, scripts and tests only: `uv run ruff check --fix src scripts tests`,
`uv run ruff format src scripts tests`. Without the paths, ruff also rewrites the notebooks and the task code.

---

## Cohorts

Each cohort's task code is also the name of its raw-data folder, its file prefix and the `task_type` of
`get_data_table`. Cohort numbers are the manuscript's (Table 1).

| Cohort | Code | Task | Figures |
|---|---|---|---|
| 1 | `OL` | Blocked SNR (main task) | 1, 1S1, 2, 2S1–2S5, 3, 3S1, 4, 4S1, 7A–C |
| 2 | `MX` | Mixed SNR within blocks | 1S1, 2S5, 4, 4S1, 7A–C (and text only in 2S1) |
| 3 | `PD` | Predefined bound | 3S2, 4S2 |
| 4 | `RC` | Reward (outcome) change point | 5, 5S1, 7D–E |
| 5 | `MXSC` | SNR change point | 6, 6S1, 7F–G |

---

## Pipeline

Figures 1S1 and 2–7 rest on a trial-level **stopping model** (`src/pigeon/stopping.py`): a bound that
falls from a high start to a pivot bound and then declines slowly, varies from trial to trial, and is
compared with the perceived (noisy) position, plus guesses, anticipations and lapses; the
non-decision time (1, 2 or 3 steps) is marginalized. The change-point tasks (Figures 5 and 6) use a
set of models built on it (`src/pigeon/cp_models.py`). Fits and simulations take minutes to hours, so
they run as scripts and are cached in `data/processed/` (not tracked by git); the notebooks only load
them. Figures 1, 3S2 and 4S2 need no cached results.

`scripts/run_overnight_ndt3.sh` runs steps 1–7 in order (one or two nights; `START_AT=<step>` resumes,
and the current results are first copied to a backup folder). Run it, or any single script, from the
project root, detached, e.g.
`nohup caffeinate -i bash scripts/run_overnight_ndt3.sh > data/processed/run_overnight_ndt3.log 2>&1 &`.

| Step | Script | Output (`data/processed/`) | Used by |
|---|---|---|---|
| 1 | `run_stopping_fits.py main knee_flat no_noise` | `stopping_fits_<variant>.pkl` | `main`: Figs 1S1, 2, 2S1–2S5, 3, 3S1, 4, 4S1, 4S3, 7 and steps 2–6 |
| 2 | `patch_main_from_nested.py`, then `add_guess_share.py` | updates `stopping_fits_main.pkl` in place | (main fit) |
| 3 | `run_stopping_fits.py <alternatives> mx_by_snr no_penalty`, then `add_guess_share.py` | `stopping_fits_<variant>.pkl` | alternatives: Fig 2S1; `mx_by_snr`: Figs 4, 4S1, 7 |
| 4 | `run_stopping_fits.py --cv-only <models>` | `stopping_cv_<variant>.pkl` | Fig 2S1 |
| 5 | `run_stopping_fits_cp_models.py --task RC` / `--task MXSC` (`--refit --cv`) | `stopping_fits_<rc\|cp>_models_<name>.pkl`, `stopping_cv_<rc\|cp>_models_<name>.pkl` | Figs 5, 5S1, 6, 6S1, 7 and steps 6–7 |
| 6 | `run_stopping_bootstrap.py` | `stopping_bootstrap.pkl` | Figs 2S1, 3 |
| 6 | `run_stopping_late_slope.py` | `stopping_late_slope.pkl` | Fig 4S1 |
| 6 | `run_optimal_collapse.py` | `optimal_collapse.pkl` | Fig 4S3 |
| 6 | `run_rc_ideal_observer.py`, `run_cp_ideal_observer.py` | `rc_ideal_observer.pkl`, `cp_ideal_observer.pkl` | Figs 5, 6 |
| 6 | `run_cp_model_incentives.py --task RC` / `MXSC` | `<rc\|cp>_model_incentives.pkl` | Figs 5, 6 |
| 6 | `run_cp_step_null.py --task RC` / `MXSC` | `<rc\|cp>_step_null.pkl` | Figs 5, 6 |
| 6 | `run_cp_reweighting_test.py --task MXSC` / `RC` | `<cp\|rc>_reweighting_test.pkl` | Fig 6 Results and Methods (no panel) |
| 6 | `run_reward_incentives.py` | `reward_incentives.pkl` | Fig 7 |
| 7 | `run_cp_model_recovery.py`, `run_cp_profiles.py` (`--task RC` / `MXSC`) | `<rc\|cp>_model_recovery.pkl`, `<rc\|cp>_profiles.pkl` | Methods (no panel) |
| – | `run_cp_model_incentives_2d.py --task RC` / `MXSC` (after 5; not in the overnight script) | `<rc\|cp>_model_incentives_2d.pkl` | Figs 5, 6 (heatmaps) |
| – | `run_cv_floor.sh` (after the overnight script) | reruns the step-4 and RC step-5 CV with the held-out likelihood floor | Fig 2S1, Fig 5S1 |

Figure 4's reward-rate surfaces are computed by its notebook and cached in `Figure04_rr_matrices.pkl`
(reused only if the settings match). The RC task design (`Design_rcTask`) uses
`run_stopping_fits_cp.py cp_pivot_pair` and `run_rc_power.py`; no figure needs them.

Run a notebook in place, e.g.
`OMP_NUM_THREADS=1 uv run jupyter nbconvert --to notebook --execute --inplace notebooks/figures/Figure02_boundSummary.ipynb`.
Figures are saved (PDF and PNG) to `../Figures`.

Table 1 (task settings of every cohort and block, n started and finished) is built by
`uv run python scripts/make_table1.py`, which writes `../Figures/Table01.xlsx`. Its participant counts come from
`data/participant_summary.csv`: per cohort, the participants who started (everyone in the Prolific export),
their Prolific statuses, those who left a task file and those who finished every block, and the age and sex of
those who finished (the Methods' numbers). `uv run python scripts/make_participant_summary.py` builds it from
the Prolific exports and the de-identification key, which hold Prolific IDs and so are not public; the
summary itself is de-identified.

---

## Notebooks

In `notebooks/figures/` (`Figure` notebooks), `notebooks/explore/` (`Explore_`) and `notebooks/design/` (`Design_`).

| Notebook | Contents |
|---|---|
| `Figure01_taskAndPerformance` | Task schematic; example trials; accuracy vs. median RT with the ideal observer (cohort 1) |
| `Figure01S01_RRSummary` | Reward rate as % of the best fixed bound's, all blocks of both cohorts |
| `Figure02_boundSummary` | The direct bound measure vs. the stopping model's bound; bound shape; sources of commitments |
| `Figure02S01_modelComparison` | Model comparison (held-out log-likelihood, 5-fold cross-validation, vs. alternative stopping models) and parameter recovery (bootstrap) |
| `Figure02S02_modelFitQuality` | RT distributions and accuracy vs. RT, data vs. model |
| `Figure02S03_suboptimalBehavior` | Trial-by-trial choice prediction vs. guess + lapse fraction; incongruent choices and premature crossings, data vs. model, and their sources in the model |
| `Figure02S04_stepsBeforeDecision` | Last and penultimate steps before the decision, data vs. model |
| `Figure02S05_conditionalAccuracy` | Conditional accuracy functions, data vs. model |
| `Figure03_RRvsBound` | Pivot bound vs. reward rate with the fixed-bound optimum; within-block adaptation (bound residuals z-scored to block 1) |
| `Figure03S01_postErrorBound` | The bound after an error vs. after a correct trial, data vs. model |
| `Figure03S02_RRvsBoundPD` | The same as Figure 3 for the predefined-bound task |
| `Figure04_mixedVsBlockedSNR` | Low- vs. high-SNR pivot bounds, blocked vs. mixed SNR, on reward-rate surfaces |
| `Figure04S01_collapseByCondition` | Late bound slope (after the transition) in every condition |
| `Figure04S02_blockedSNRPD` | Low- vs. high-SNR bounds in the predefined-bound task (Figure 4's top row for PD) |
| `Figure04S03_optimalCollapse` | Optimal bound over the trial with zero-SNR trials mixed in, and its gain over the best flat bound (data: `scripts/run_optimal_collapse.py`) |
| `Figure05_rcSummary` | Bound changes around a reward switch (reward-change task), with reward-rate surfaces |
| `Figure05S01_rcModels` | Change-point model set; reward-change model comparison, step timing, ramp and collapse |
| `Figure06_scSummary` | Bound changes around an SNR switch (SNR-change task), with reward-rate surfaces |
| `Figure06S01_scModels` | SNR-change model comparison, step timing, ramp and collapse |
| `Figure07_rewardRateIncentives` | How many blocks an ideal participant would need to tell each bound policy from the best, with participants' bounds (penalty, mixed-SNR and change-point blocks) |
| `Explore_NDT` | How `get_bounds` estimates the NDT |
| `Explore_boundDefinition` | How `get_bounds` defines the bound at the commit step (peak-step rule) |
| `Explore_trialQuality` | Congruence vs. RT: why the shortest trials are filtered from the direct bound measure |
| `Explore_subjectRawData` | One change-point subject's bounds and step trajectories, all four blocks |
| `Design_cpSNRs` | How the SNRs of the 2026 change-point cohort (0.2 and 0.6) were chosen |
| `Design_rcTask` | Ideal-observer bounds for the reward-change (RC) task design |

Superseded notebooks are deleted rather than archived; the tag `pre-cleanup-2026-11-09` marks the last
commit with the old `notebooks/archive/`.

---

## Repository layout

| Directory | Contents |
|---|---|
| `src/pigeon/` | The analysis package (below) |
| `notebooks/` | `figures/` (one notebook per figure), `explore/` (analyses behind methods choices, data exploration), `design/` (task design) |
| `scripts/` | Model-fitting and simulation scripts (Pipeline), `make_table1.py`, `make_participant_summary.py` and `unpack_data.sh` |
| `tests/` | Tests of the package (Setup) |
| `data/` | The raw-data archive, the participant summary (`participant_summary.csv`), and processed outputs in `data/processed/` |
| `task/` | Task code participants ran: `OL-MX-PD/` (cohorts 1–3), `RC/` (cohort 4, reward change point), `MXSC/` (cohort 5, SNR change point); see each folder's README |

Raw data (unpacked into `../Data/Raw/Human/`): one folder of per-subject CSVs per cohort, named by its
code (`OL`, `MX`, `PD`, `RC`, `MXSC`; see Cohorts). `get_data_table(task_type=...)` reads the folder of
that name. Files are de-identified: each participant is a code (`OL-S001`, ...) in the file name and the
`participant` column.

---

## Package (`src/pigeon/`)

| Module | Contents |
|---|---|
| `data.py` | `get_data_table` (load trials), `get_bounds` (direct bound measure, NDT, DT, RT cutoffs), `get_good_trial_array` (standard trial filter), crossing diagnostics and steps before the decision (Fig 2 supplements), summaries |
| `stopping.py` | The stopping model: likelihood, `fit_stopping_model(s)`, simulation, `get_stopping_model_trials` (the trial selection for all fits) and helpers for the Figure 2 comparisons |
| `adaptation.py` | Within-block adaptation curves and group time constants (τ), reference-block z-scoring, and trial-to-trial structure of the bound (Fig 3 and its supplements) |
| `simulation.py` | Fixed-bound simulations: the random walk (`simulate_trials`) and whole blocks under the task's rules (`get_simulated_data_table`; reward-rate benchmarks) |
| `ideal_observer.py` | Reward-rate-optimal policies by dynamic programming: zero-SNR mixtures (Fig 4S3), the change-point ideal observers (Figs 5, 6) and the RC task design |
| `cp_models.py` | Loading and summarizing the change-point model set (level, step, ramp, collapse) and its ideal-observer reference (Figs 5, 6 and their supplements) |
| `cp_reweighting.py` | Bound change vs. evidence reweighting after an SNR change point (Fig 6 Results and Methods) |
| `incentives.py` | Reward-rate moments of bound policies (ideal participant) and their discriminability from the best policy within a block |
| `schematic.py` | Schematic panels: the task (Fig 1A), the stopping model (Fig 2A–E) and the change-point models (Fig 5S1A–D) |
| `participants.py` | De-identified participant counts (started, with data, finished, by Prolific status) and demographics for Table 1 and the Methods |
| `plotting.py` | Shared figure style: fonts and sizes, color roles, panel letters, p and ρ formatting |
| `path_defaults.py` | All file and directory paths |
