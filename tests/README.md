# Tests

One file per module of `src/pigeon/`, plus one for the change-point design checks in `data.py`. Most tests build a small
data set whose answer is known by construction (a hand-made table, a deterministic walk, or trials simulated from known
parameters) and check that the function returns it. Each file's docstring describes its tests in more detail.

| Command | Runs | Time |
|---|---|---|
| `uv run pytest` | the 94 fast tests | under a minute |
| `uv run pytest -m slow` | the 18 slow tests: 16 stopping-model fits and 2 ideal-observer checks | about an hour |
| `uv run pytest -m ""` | all 112 | about an hour |

Run the fast tests after any change to the package, and the slow ones after a change to the stopping model's likelihood,
fitting, or simulation.

| File | Module | Tests (slow) | What it checks |
|---|---|---|---|
| `test_data.py` | `data` | 4 | Steps before the decision, the bias-correction inversion, the per-subject bound summary, and the RC task's block numbering |
| `test_cp_calibration_checks.py` | `data` | 4 | Change-point step means are read from the fixed blocks, and a calibration simulated at other SNRs is refused |
| `test_stopping.py` | `stopping` | 42 (16) | The stopping model: the likelihood sums to one and matches simulated outcome frequencies, it prefers the true parameters, fits recover them (time courses, change-point terms, warm starts, profiles), the seed-pile (wall) term, and the edge-fit and commit-source helpers |
| `test_adaptation.py` | `adaptation` | 8 | Trial-to-trial structure of the bound (independent vs. autocorrelated, post-error change) and the adaptation curves |
| `test_simulation.py` | `simulation` | 4 | The fixed-bound simulator: the RT convention, NDT draws, per-SNR bounds, the step budget, and coin rules |
| `test_ideal_observer.py` | `ideal_observer` | 25 (2) | Reward-rate-optimal bounds: invariances, the effect of trial cost, beating nearby flat bounds, and agreement with simulation |
| `test_incentives.py` | `incentives` | 8 | Reward-rate moments of bound policies (exact trial accounting on deterministic walks) and their discriminability |
| `test_cp_models.py` | `cp_models` | 11 | The change-point model set's summaries: best lag, pooled gain, likelihood-ratio test and AIC difference, block ratios, profile intervals, and the step-ratio null |
| `test_schematic.py` | `schematic` | 3 | The illustrative bound and the seeded example-trial search |
| `test_plotting.py` | `plotting` | 3 | Formatting of p values and correlations, and off-scale points |

The slow tests are marked `@pytest.mark.slow`; `pyproject.toml` skips them by default.
