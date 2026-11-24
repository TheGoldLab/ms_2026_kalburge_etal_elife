"""Tests for pigeon.schematic: the illustrative bound and the seeded example-trial search."""

import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from pigeon import schematic as sc


def test_schematic_bound_step_ramp_and_collapse():
    """The step multiplies the bound from the switch on; the ramp changes only the steps before it; the extra slope only after the knee."""
    base = sc.get_schematic_bound()
    step = sc.get_schematic_bound(post=2.0, cp=sc.CP_STEP)
    np.testing.assert_allclose(step[sc.CP_STEP :], 2 * base[sc.CP_STEP :])
    np.testing.assert_allclose(step[: sc.CP_STEP], base[: sc.CP_STEP])
    ramp = sc.get_schematic_bound(post=2.0, cp=sc.CP_STEP, ramp=0.1)
    np.testing.assert_allclose(ramp[sc.CP_STEP :], step[sc.CP_STEP :])
    assert not np.allclose(
        ramp[sc.CP_STEP - sc.RAMP_LENGTH : sc.CP_STEP], step[sc.CP_STEP - sc.RAMP_LENGTH : sc.CP_STEP]
    )
    knee = int(sc.SCHEMATIC_FIT["knee"])
    late = sc.get_schematic_bound(extra=-0.05)
    np.testing.assert_allclose(late[: knee + 1], base[: knee + 1])
    assert np.all(late[knee + 1 :] < base[knee + 1 :])


def test_find_example_trial_meets_its_criteria():
    """Each example trial's commit step matches the kind requested, and the search is reproducible."""
    th = sc.get_schematic_bound()
    _, y, k = sc.find_example_trial("crossing")
    assert 9 <= k <= 12 and y[k] >= th[k] and np.all(np.abs(y[1:k]) < th[1:k])
    _, y2, _ = sc.find_example_trial("crossing")
    np.testing.assert_array_equal(y, y2)
    _, y, k = sc.find_example_trial("guess")
    assert k == 7 and 0 < y[k] < th[k]


def test_draw_panels_run():
    """The panel-drawing functions run on fresh axes."""
    fig, axes = plt.subplots(3, 4)
    sc.draw_bound_anatomy(axes[0, 0])
    sc.draw_one_trial(axes[0, 1])
    sc.draw_cp_models(axes[1])
    sc.draw_other_commits(axes[2, :3])
    plt.close(fig)


def test_task_schematic_draws_every_frame():
    """One pigeon and two seed piles per frame; the pigeon faces its last step's direction."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots()
    sc.draw_task_schematic(ax, positions=(0.0, 0.2, 0.1), time_label="Time (steps)")
    images = ax.get_images()
    assert len(images) == 3 * 3
    pigeons = [im for im in images if im.get_zorder() == 3]
    # Frame 2 stepped right (flipped image), frame 3 stepped left (original, left-facing image).
    assert (pigeons[1].get_array()[:, ::-1] == pigeons[2].get_array()).all()
    assert any(t.get_text() == "Time (steps)" for t in ax.texts)
    plt.close(fig)
