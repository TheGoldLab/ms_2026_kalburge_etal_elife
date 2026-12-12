# Tests

One file per module of `src/pigeon/`. Most tests build a small
data set whose answer is known by construction (a hand-made table, a deterministic walk, or trials simulated from known
parameters) and check that the function returns it. Each file's docstring describes its tests in more detail.

| Command | Runs | Time |
|---|---|---|
| `uv run pytest` | the 111 fast tests | under a minute |
| `uv run pytest -m slow` | the 19 slow tests: 17 stopping-model fits (one of them cross-validation) and 2 ideal-observer checks | about an hour |
| `uv run pytest -m ""` | all 130 | about an hour |

Run the fast tests after any change to the package, and the slow ones after a change to the stopping model's likelihood,
fitting, or simulation.

| File | Module | Tests (slow) | What it checks |
|---|---|---|---|
| `test_data.py` | `data` | 3 | Steps before the decision, the per-subject bound summary, and the RC task's block numbering |
| `test_stopping.py` | `stopping` | 46 (17) | The stopping model: the likelihood sums to one and matches simulated outcome frequencies, it prefers the true parameters, fits recover them (time courses, change-point terms, warm starts, profiles), the seed-pile (wall) term, NDT {1, 2} nested in {1, 2, 3}, cross-validation folds and held-out scoring, and the edge-fit and commit-source helpers |
| `test_adaptation.py` | `adaptation` | 10 | Trial-to-trial structure of the bound (independent vs. autocorrelated, post-error change), the adaptation curves and group τ fit, and the reference-block z-score (`zscore_to_reference_block`) that keeps between-block shifts |
| `test_simulation.py` | `simulation` | 4 | The fixed-bound simulator: the RT convention, NDT draws, per-SNR bounds, the step budget, and coin rules |
| `test_ideal_observer.py` | `ideal_observer` | 25 (2) | Reward-rate-optimal bounds: invariances, the effect of trial cost, beating nearby flat bounds, and agreement with simulation |
| `test_incentives.py` | `incentives` | 8 | Reward-rate moments of bound policies (exact trial accounting on deterministic walks) and their discriminability |
| `test_cp_reweighting.py` | `cp_reweighting` | 6 | Reweighted simulation (`post_gain`), the regression rows of a hand-made trial, the logistic fit, and that the rises-minus-falls weight ratio detects simulated reweighting |
| `test_cp_models.py` | `cp_models` | 14 | The change-point model set's summaries: best lag, pooled gain, likelihood-ratio test and AIC difference, cross-validated comparison (lag chosen on training folds), block ratios, profile intervals, and the step-ratio null |
| `test_schematic.py` | `schematic` | 4 | The illustrative bound, the seeded example-trial search, and the task schematic (Figure 1A) |
| `test_participants.py` | `participants` | 7 | Recruitment counts by Prolific status (a restart counts once), the nesting checks on started/with data/finished, demographics with missing values counted, and finished subjects |
| `test_plotting.py` | `plotting` | 3 | Formatting of p values and correlations, and off-scale points |

The slow tests are marked `@pytest.mark.slow`; `pyproject.toml` skips them by default.
