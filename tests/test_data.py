"""
Tests for pigeon.data: trial-level helpers on small hand-built tables with known answers.

Covers the steps before the decision (signed toward the choice), the bias-correction inversion
(``apply_bias_corrections``; no figure uses it, but it stays available), the per-subject bound
summary, and the RC task's block numbering in ``get_data_table``.
"""

import numpy as np
import pandas as pd

from pigeon.data import get_data_table, get_steps_before_decision


def test_steps_before_decision_signed_toward_choice():
    """
    Steps before the decision step are taken in reverse order and signed toward the choice; missing steps and
    missing DT give NaN.
    """
    d = pd.DataFrame(
        {
            "steps": [
                np.array([0, 0.1, 0.3, 0.2, 0.6]),
                np.array([0, -0.2, -0.5]),
                np.array([0, 0.4]),
                np.array([0, 0.1, 0.2]),
            ],
            "choice": [1, 0, 1, 1],
            "DT": [4, 2, 1, np.nan],
        }
    )
    s = get_steps_before_decision(d, num_steps=3)
    np.testing.assert_allclose(s.loc[0], [0.4, -0.1, 0.2])  # steps[4]-steps[3], [3]-[2], [2]-[1]
    np.testing.assert_allclose(s.loc[1, ["step_0", "step_1"]], [0.3, 0.2])  # left choice: sign flipped
    assert np.isnan(s.loc[1, "step_2"])
    assert s.loc[2, "step_0"] == 0.4 and np.isnan(s.loc[2, "step_1"])
    assert s.loc[3].isna().all()


def test_bias_correction_inverts_the_calibration_curve(tmp_path):
    """
    A measured bound maps back to the true bound through the calibration curve of its DT and SNR bin, with linear
    extrapolation beyond the grid; trials without a DT are left uncorrected.
    """
    import scipy.io

    from pigeon.data import apply_bias_corrections

    # Calibration: measured = 1.5 x true in SNR bin 0 (|snr| < 0.5), measured = true in bin 1, 2 DT bins.
    sim_bounds = np.array([0.1, 0.2, 0.4])
    summary = np.stack([np.stack([1.5 * sim_bounds, sim_bounds], axis=1)] * 2, axis=1)  # (bounds, DT, SNR)
    path = tmp_path / "calib.mat"
    scipy.io.savemat(path, {"boundSummary": summary, "simBounds": sim_bounds, "snrBinEdges": np.array([0.5])})
    d = pd.DataFrame(
        {
            "bound": [0.3, -0.3, 0.9, 0.3, 0.3, 0.3],
            "DT": [1, 1, 2, 7, 1, np.nan],
            "snr": [0.2, -0.2, 0.2, 0.2, 0.8, 0.2],
        }
    )
    out = apply_bias_corrections(d, path)
    np.testing.assert_allclose(out["bound"][:5], [0.2, -0.2, 0.6, 0.2, 0.3])  # 0.9 -> 0.6: extrapolated
    assert out["bound"][5] == 0.3  # no DT: left uncorrected
    np.testing.assert_allclose(out["abs_bound"], np.abs(out["bound"]))


def test_bound_summary_by_block_snr_and_dt():
    """Mean, SD and count of |bound| per subject, block, |SNR| and DT, and pooled over SNR and DT."""
    from pigeon.data import get_bound_summary

    d = pd.DataFrame(
        {
            "subject_index": [1, 1, 1, 2],
            "block_index": [1, 1, 1, 1],
            "bound": [0.2, -0.4, 0.3, 0.5],
            "DT": [2, 2, 3, 2],
            "snr": [0.3, 0.3, -1.0, 0.3],
            "correct": [1, 0, 1, 1],
            "trial_number": [10, 11, 12, 10],
            "wall_hit": False,
            "rt_below_cutoff": False,
        }
    )
    s = get_bound_summary(d, max_rt=3)
    assert s.shape == (2, 1, 2, 3, 3)  # subjects, blocks, |snr| (0.3, 1.0), DT 1-3, stats
    np.testing.assert_allclose(s[0, 0, 0, 1], [0.3, np.std([0.2, 0.4], ddof=1), 2])
    np.testing.assert_allclose(s[0, 0, 1, 2], [0.3, np.nan, 1])
    pooled = get_bound_summary(d, split_by_snr=False, max_rt="all")
    np.testing.assert_allclose(pooled[0, 0, 0, 0, [0, 2]], [0.3, 3])


def test_rc_blocks_are_numbered_by_reward_schedule(tmp_path):
    """
    RC blocks run in random order get MXSC's numbering from their reward schedule; the switch step is the change
    point in the change blocks only, and rows without a trial (the conditions-file rows) are skipped.
    """
    rng = np.random.default_rng(0)
    # presented order: fixed high, fixed low, falling, rising (coins per correct before, after the switch)
    schedules = [(3, 3, None), (1, 1, None), (3, 1, 12), (1, 3, 12)]
    rows = []
    for presented, (pre, post, switch) in enumerate(schedules, start=1):
        rows.append({"tc_block_type": "x"})
        for tt in range(1, 31):
            sign = rng.choice([-1, 1])
            steps = np.round(np.cumsum(rng.normal(0.01 * sign, 0.05, int(rng.integers(5, 20)))), 4)
            choice = "right" if steps[-1] > 0 else "left"
            row = {
                "block_number": presented,
                "trial_number": tt,
                "pigeon_steps": str(steps.tolist()),
                "choice": choice,
                "correct": "right" if sign > 0 else "left",
                "steps_count": 0,
                "step_mean_val": 0.01 * sign,
                "step_std_val": 0.05,
                "coins_count": 0,
                "coins_gained_pre": pre,
                "coins_gained_post": post,
            }
            if switch:
                row["switch_time"] = switch
            rows.append(row)
    (tmp_path / "RC").mkdir()
    pd.DataFrame(rows).to_csv(tmp_path / "RC" / "s1.csv", index=False)

    d = get_data_table("RC", data_dir=tmp_path, combine_snr=False)
    cols = ["block_index", "reward_pre", "reward_post", "change_point"]
    assert (d.groupby("presented_block")[cols].nunique() == 1).all().all()
    blocks = d.groupby("presented_block")[cols].first()
    assert blocks.to_numpy().tolist() == [[2, 3, 3, 0], [1, 1, 1, 0], [4, 3, 1, 12], [3, 1, 3, 12]]
    assert len(d) == 120
    assert get_data_table("RC", data_dir=tmp_path, blocks=[3], combine_snr=False)["presented_block"].eq(4).all()
