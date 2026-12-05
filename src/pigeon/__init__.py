"""
Pigeon — Python analysis package for the Pigeon task.

Modules
-------
data
    Load trial data from the raw CSV files; the direct (per-trial) bound
    measure, its NDT and DT, the standard trial filter, and per-subject summaries.

stopping
    The trial-level stopping model (time-varying bound with trial-to-trial
    variability, sensory noise, guesses, anticipations and lapses; NDT
    marginalized): likelihood, fitting, simulation, and the paper's
    stopping-model trial selection. The basis of Figure 2 and its supplements,
    Figure 7, and the change-point model set (Figures 5 and 6).

cp_models
    Load and summarize the change-point model set (Figures 5 and 6 and their
    supplements): model comparison, step timing, block parameters, incentives,
    and the step-ratio null. Imported directly.

cp_reweighting
    Whether the Figure 6 bound step could instead be evidence reweighting
    (post-change movement weighted by the change in step mean): weight of the
    pre-change position in stopping and choice, compared with simulations
    (scripts/run_cp_reweighting_test.py). Imported directly.

adaptation
    Within-block adaptation curves and group tau (Figure 3) and the
    trial-to-trial structure of the bound (Figure 3 Supplements 1 and 2).

simulation
    Fixed-bound simulations of the task (reward-rate benchmarks).

ideal_observer
    Reward-rate-optimal bounds by dynamic programming, including a reward that
    switches at a fixed step of every trial (design of the RC task; used by
    Design_rcTask), zero-SNR mixtures (Figure 4 Supplement 3) and the
    change-point ideal observers (Figures 5 and 6). Imported directly
    (`from pigeon.ideal_observer import ...`).

incentives
    Reward-rate moments of bound policies for an ideal participant and their
    discriminability from the best policy (Figure 7). Imported directly.

schematic
    Schematic panels of the stopping model and the change-point models
    (Figure 2, Figure 5 Supplement 1). Imported directly.

plotting
    Shared figure style (fonts, sizes, colors, panel letters, p and rho
    formatting). Imported directly (`from pigeon.plotting import ...`).

path_defaults
    All project-wide file and directory paths.

Public API
----------
get_data_table           Load real participant data as a DataFrame.
get_bounds               Infer per-trial bound and DT from step sequences.
get_good_trial_array     Boolean mask for the standard trial filter.
get_bound_summary        Mean |bound| per subject/block/SNR/DT bin.
get_performance_summary  Accuracy and DT stats per subject/block/SNR.
simulate_trials          Fixed-bound simulation engine (returns raw arrays).
get_simulated_data_table Simulated blocks in get_data_table format.
fit_stopping_model       Maximum-likelihood fit of the stopping model to one subject.
fit_stopping_models      The same for every subject in a data table.
simulate_stopping_trials Simulate trials from the stopping model.
stopping_model_nll       Negative log-likelihood under given stopping-model parameters.
get_stopping_model_trials Trials for stopping-model fits (the paper's trial selection).
"""

from .data import get_bound_summary, get_bounds, get_data_table, get_good_trial_array, get_performance_summary
from .simulation import get_simulated_data_table, simulate_trials
from .stopping import (
    fit_stopping_model,
    fit_stopping_models,
    get_stopping_model_trials,
    simulate_stopping_trials,
    stopping_model_nll,
)

__all__ = [
    "fit_stopping_model",
    "fit_stopping_models",
    "get_bound_summary",
    "get_bounds",
    "get_data_table",
    "get_good_trial_array",
    "get_performance_summary",
    "get_simulated_data_table",
    "get_stopping_model_trials",
    "simulate_stopping_trials",
    "simulate_trials",
    "stopping_model_nll",
]
