"""Schematic panels: the task (Figure 1A) and the stopping model, drawn with the model's own time-course code.

- Figure 1A (the pigeon task): ``draw_task_schematic`` stacks a few frames of one trial, offset diagonally along a
  time arrow, using the task's own pigeon and seed-pile images (``task/OL-MX-PD/Resources``). The pigeon positions
  (``TASK_POSITIONS``) are illustrative.

The remaining panels illustrate the trial-level stopping model (``pigeon.stopping``) at the top of two figures:

- Figure 2 (panels A-E, the main model): ``draw_bound_anatomy`` (bound over a trial:
  starting level, pivot bound at the knee, late slope, trial-to-trial spread), ``draw_one_trial`` (true vs. perceived
  path, commit at the first perceived crossing, key press NDT steps later), and ``draw_other_commits`` (pure
  guess, early guess, lapse).
- Figure 5 Supplement 1 (the change-point model set): ``draw_cp_models`` (level only; step at switch + D; step +
  ramp; step + late collapse), each against the matched fixed block's bound.

The bound comes from ``bound_time_course`` and the ramp from ``_pre_cp_offsets``, so the drawings follow the
fitted model's parameterization. **Values are illustrative** (``SCHEMATIC_FIT`` and the constants below are
round numbers chosen so every feature is visible), not fitted; typical fitted ranges belong in the captions.

Example trials are found by a seeded search (``find_example_trial``) for a path whose first event is of the
requested kind, so the panels are reproducible.
"""

import matplotlib.image as mpimg
import numpy as np
import pandas as pd
import scipy.stats

from pigeon.path_defaults import PROJECT_ROOT
from pigeon.plotting import FS, FS_INSET, GUESS_COLOR, MODEL_COLOR
from pigeon.stopping import _pre_cp_offsets, bound_time_course

SCHEMATIC_FIT = pd.Series({"bound_scale": 0.15, "log_h_start": 0.7, "knee": 5.0, "late_slope": -0.015})
SCHEMATIC_CV = 0.35
SENSORY_STD = 0.04
SCHEMATIC_NDT = 2
STEP_MEAN, STEP_STD = 0.02, 0.05
CP_STEP, POST_FACTOR, RAMP_LENGTH, RAMP_SLOPE, EXTRA_SLOPE = 12, 1.6, 5, 0.08, -0.04
N_STEPS = 26
STEPS = np.arange(N_STEPS)
LAPSE_COLOR = "0.3"
FIXED_COLOR = "0.6"
TITLE_KW = {"fontsize": FS_INSET + 1, "pad": 4}

# Figure 1A (task schematic). Lengths are in units of the path's half-width (center to seed pile).
TASK_RESOURCES = PROJECT_ROOT / "task" / "OL-MX-PD" / "Resources"
TASK_POSITIONS = (0.0, 0.18, 0.05, 0.30, 0.50)  # pigeon position on each frame, matching the original drawing
FRAME_SHIFT = (0.33, -0.47)  # offset of each frame from the one before (right, down)
PIGEON_HEIGHT = 0.30
SEEDS_HEIGHT = 0.30
MARK_HEIGHT = 0.43  # height of the vertical bars marking the path and pigeon midpoints


def get_schematic_bound(post=1.0, cp=None, ramp=0.0, extra=0.0, level=1.0):
    """
    Mean bound of the schematic model at each step.

    Parameters
    ----------
    post : float
        Multiplicative step of the bound from step ``cp`` on.
    cp : int or None
        Step at which the bound steps; None for no change point.
    ramp : float
        Log-linear slope of the bound over the ``RAMP_LENGTH`` steps before ``cp``.
    extra : float
        Extra log slope per step after the knee.
    level : float
        Overall multiplier (the "level only" change-point model).

    Returns
    -------
    numpy.ndarray
        Mean bound at ``STEPS``.
    """
    th = level * bound_time_course(SCHEMATIC_FIT, STEPS)
    if cp is not None:
        th = np.where(STEPS >= cp, th * post, th)
        th = th * np.exp(ramp * _pre_cp_offsets(STEPS, [cp], RAMP_LENGTH)[0])
    return th * np.exp(extra * np.maximum(STEPS - SCHEMATIC_FIT["knee"], 0.0))


def draw_bound(ax, th, color=MODEL_COLOR, **kwargs):
    """
    Draw a symmetric bound (±th) from step 1 on (no bound at step 0).

    Parameters
    ----------
    ax : matplotlib.axes.Axes
    th : numpy.ndarray
        Mean bound at ``STEPS``.
    color : color
    **kwargs
        Passed to ``ax.plot``.
    """
    th = np.where(STEPS >= 1, th, np.nan)
    ax.plot(STEPS, th, color=color, **kwargs)
    ax.plot(STEPS, -th, color=color, **kwargs)


def setup_schematic_axes(ax, ylim=0.45, xlabel=True):
    """
    Shared axes for the schematic panels: zero line, step range, position ticks at 0 and ±0.3.

    Parameters
    ----------
    ax : matplotlib.axes.Axes
    ylim : float
        Symmetric position limit.
    xlabel : bool
        Label the x axis "Step".
    """
    ax.axhline(0, color="k", lw=0.5, ls=":")
    ax.set_xlim(0, N_STEPS - 1)
    ax.set_ylim(-ylim, ylim)
    ax.set_yticks([-0.3, 0, 0.3])
    if xlabel:
        ax.set_xlabel("Step")


def find_example_trial(kind, seed0=0):
    """
    Seeded example path whose first event is of the requested kind.

    Parameters
    ----------
    kind : {'crossing', 'guess', 'lapse'}
        'crossing': first perceived crossing at steps 9-12, upward. 'guess': no crossing by step 9 and a
        perceived position at step 7 above 0 but well inside the bound (the guess is drawn at step 7).
        'lapse': first crossing at steps 7-10, upward.
    seed0 : int
        First seed tried; seeds are tried in order, so the result is reproducible.

    Returns
    -------
    x, y : numpy.ndarray
        True and perceived positions at ``STEPS``.
    k : int
        Commit step.
    """
    th = get_schematic_bound()
    for seed in range(seed0, seed0 + 5000):
        rng = np.random.default_rng(seed)
        x = np.concatenate([[0], np.cumsum(rng.normal(STEP_MEAN, STEP_STD, N_STEPS - 1))])
        y = x + rng.normal(0, SENSORY_STD, N_STEPS)
        cross = np.flatnonzero((np.abs(y) >= th) & (STEPS >= 1))
        k = cross[0] if cross.size else None
        if kind == "crossing" and k is not None and 9 <= k <= 12 and y[k] > 0:
            return x, y, k
        if kind == "guess" and (k is None or k > 9) and 0.02 < y[7] < th[7] * 0.6:
            return x, y, 7
        if kind == "lapse" and k is not None and 7 <= k <= 10 and y[k] > 0:
            return x, y, k
    raise RuntimeError(f"no example trial of kind {kind!r}")


def draw_example_trial(ax, x, y, k, color, note=""):
    """
    Draw one trial: perceived positions (gray circles) up to the commit, the true path (black) up to the key
    press, the commit marker and the key press bar ``SCHEMATIC_NDT`` steps later.

    Parameters
    ----------
    ax : matplotlib.axes.Axes
    x, y : numpy.ndarray
        True and perceived positions.
    k : int
        Commit step.
    color : color
        Commit marker color (by commit type).
    note : str
        In-panel note at the lower right.
    """
    ax.plot(STEPS[1 : k + 1], y[1 : k + 1], "o", ms=2.5, mfc="w", mec="0.45", mew=0.6, zorder=3)
    ax.plot(STEPS[: k + SCHEMATIC_NDT + 1], x[: k + SCHEMATIC_NDT + 1], color="k", lw=1.2, zorder=4)
    ax.plot(k + SCHEMATIC_NDT, x[k + SCHEMATIC_NDT], "|", ms=10, mew=2, color="k", zorder=6)  # key press
    ax.plot(k, y[k], "o", ms=7, color=color, mec="k", mew=0.6, zorder=5)  # commit
    if note:
        ax.text(0.97, 0.05, note, transform=ax.transAxes, ha="right", va="bottom", fontsize=FS_INSET)


def _annotate(ax, text, xy, xytext, **kwargs):
    color = kwargs.pop("color", "k")
    relpos = kwargs.pop("relpos", (0.5, 0.5))  # where on the text box the leader starts
    ax.annotate(
        text,
        xy,
        xytext,
        fontsize=FS_INSET,
        color=color,
        arrowprops={"arrowstyle": "-", "lw": 0.6, "color": color, "relpos": relpos, "shrinkB": 0},
        **kwargs,
    )


def draw_task_schematic(ax, positions=TASK_POSITIONS, time_label="Time (steps)", frame_shift=FRAME_SHIFT):
    """
    Figure 1A: frames of one pigeon-task trial, stacked diagonally along a time arrow.

    Each frame shows the path between the two seed piles, the pigeon, and two vertical bars: the midpoint of the
    path (dotted) and the midpoint of the pigeon (solid), as on the task screen. The pigeon faces the direction
    of its last step (left on the first frame, as in the task image).

    Parameters
    ----------
    ax : matplotlib.axes.Axes
        Axes to draw in; its aspect is set to equal and its frame is turned off.
    positions : sequence of float
        Pigeon position on each frame, relative to the path's midpoint, in units of the path's half-width.
    time_label : str
        Label along the time arrow.
    frame_shift : tuple of float
        Offset (right, down) of each frame from the one before, in units of the path's half-width. A larger
        downward shift spreads the frames out vertically.

    Returns
    -------
    None
    """
    pigeon = mpimg.imread(TASK_RESOURCES / "pigeon.png")
    seeds = mpimg.imread(TASK_RESOURCES / "seeds.png")
    pigeon_width = PIGEON_HEIGHT * pigeon.shape[1] / pigeon.shape[0]
    seeds_width = SEEDS_HEIGHT * seeds.shape[1] / seeds.shape[0]
    dx, dy = frame_shift
    for k, pos in enumerate(positions):
        cx, y = k * dx, k * dy
        ax.plot([cx - 1, cx + 1], [y, y], color="k", lw=1.0, solid_capstyle="butt", zorder=1)
        ax.plot([cx, cx], [y, y + MARK_HEIGHT], color="k", lw=1.0, ls=(0, (2, 2)), zorder=1)
        ax.plot([cx + pos, cx + pos], [y, y + MARK_HEIGHT], color="k", lw=1.0, zorder=1)
        for side in (-1, 1):
            # Seed piles sit on the ends of the path, slightly overlapping it as on the task screen.
            sx = cx + side * (1 - seeds_width / 4)
            extent = (sx - seeds_width / 2, sx + seeds_width / 2, y - 0.03, y - 0.03 + SEEDS_HEIGHT)
            ax.imshow(seeds, extent=extent, interpolation="antialiased", zorder=2)
        facing_right = k > 0 and pos > positions[k - 1]
        image = pigeon[:, ::-1] if facing_right else pigeon
        extent = (cx + pos - pigeon_width / 2, cx + pos + pigeon_width / 2, y, y + PIGEON_HEIGHT)
        ax.imshow(image, extent=extent, interpolation="antialiased", zorder=3)

    # Time arrow, parallel to the stacking direction, to the left of the frames.
    n = len(positions)
    start = np.array([-1.55, -0.55])
    end = start + (n - 2) * np.array(frame_shift) * 1.15
    ax.annotate(
        "",
        xy=tuple(end),
        xytext=tuple(start),
        arrowprops={"arrowstyle": "-|>", "lw": 1.2, "color": "k", "mutation_scale": 14, "shrinkA": 0, "shrinkB": 0},
        annotation_clip=False,
    )
    angle = np.degrees(np.arctan2(dy, dx))
    mid = (start + end) / 2
    normal = np.array([-dy, dx]) / np.hypot(dx, dy)  # points up and to the right of the arrow
    ax.text(
        *(mid + 0.12 * normal),
        time_label,
        rotation=angle,
        rotation_mode="anchor",
        ha="center",
        va="bottom",
        fontsize=FS,
    )

    ax.set_xlim(-1.75, (n - 1) * dx + 1 + seeds_width / 2 + 0.02)
    ax.set_ylim((n - 1) * dy - 0.08, MARK_HEIGHT + 0.05)
    ax.set_aspect("equal")
    ax.axis("off")


def draw_bound_anatomy(ax):
    """
    Bound over a trial with no change point: starting level, pivot bound at the knee, then late slope, and the
    interquartile range of the trial-to-trial bound multiplier (gamma, mean 1, CV = ``SCHEMATIC_CV``).

    Parameters
    ----------
    ax : matplotlib.axes.Axes
    """
    th = get_schematic_bound()
    kappa = 1 / SCHEMATIC_CV**2
    q = scipy.stats.gamma.ppf([0.25, 0.75], kappa, scale=1 / kappa)
    for s in (1, -1):
        ax.fill_between(STEPS[1:], s * q[0] * th[1:], s * q[1] * th[1:], color=MODEL_COLOR, alpha=0.18, lw=0)
    draw_bound(ax, th, lw=2)
    setup_schematic_axes(ax)
    kn = int(SCHEMATIC_FIT["knee"])
    _annotate(ax, "starting level", (1, th[1]), (3.2, 0.39))
    _annotate(ax, "pivot bound (knee)", (SCHEMATIC_FIT["knee"], th[kn]), (7, 0.27))
    ax.text(17, th[17] + 0.03, "late slope", fontsize=FS_INSET)
    _annotate(ax, "trial-to-trial\nspread (CV)", (20, -q[1] * th[20]), (13, -0.43))
    ax.set_title("Bound over a trial", **TITLE_KW)


def draw_one_trial(ax):
    """
    One trial: Petey's position, the perceived positions (sensory noise), the commit at the first perceived
    crossing, and the key press ``SCHEMATIC_NDT`` steps later.

    Parameters
    ----------
    ax : matplotlib.axes.Axes
    """
    x, y, k = find_example_trial("crossing")
    draw_bound(ax, get_schematic_bound(), lw=1.5)
    draw_example_trial(ax, x, y, k, MODEL_COLOR)
    setup_schematic_axes(ax)
    yb = x[k + SCHEMATIC_NDT] + 0.09
    ax.annotate(
        "",
        (k, yb),
        (k + SCHEMATIC_NDT, yb),
        arrowprops={"arrowstyle": "<->,head_length=0.25,head_width=0.12", "lw": 0.6, "shrinkA": 0, "shrinkB": 0},
    )
    ax.text(k + SCHEMATIC_NDT / 2, yb + 0.02, "NDT", ha="center", fontsize=FS_INSET)
    _annotate(ax, "key press", (k + SCHEMATIC_NDT, x[k + SCHEMATIC_NDT]), (k + SCHEMATIC_NDT + 2, yb + 0.02))
    _annotate(ax, "commit", (k, y[k]), (k + 2.5, 0.0))
    # Leaders end where the line and the circles are clearly apart (step 1.5 on the line, the step-1 circle), so
    # it is unambiguous that the line is the real position and the circles the perceived ones; the line's label
    # is black, the circles' label the circles' gray.
    _annotate(ax, "Pigeon position", (1.5, (x[1] + x[2]) / 2), (0.8, -0.40), relpos=(0.1, 1))
    _annotate(ax, "perceived", (1, y[1]), (2.2, 0.31), color="0.5")
    ax.set_title("One trial", **TITLE_KW)


def draw_cp_models(axes):
    """
    The change-point model set, one panel each: level only; step at switch + D (D = -2 to +2); step + ramp
    over the ``RAMP_LENGTH`` steps before the step; step + extra late slope. Change block solid blue, matched
    fixed block dotted gray, switch dashed.

    Parameters
    ----------
    axes : sequence of 4 matplotlib.axes.Axes
    """
    th = get_schematic_bound()
    models = [
        ("Level only", get_schematic_bound(level=1.3)),
        ("Step (lag D)", get_schematic_bound(post=POST_FACTOR, cp=CP_STEP)),
        ("Step + ramp", get_schematic_bound(post=POST_FACTOR, cp=CP_STEP, ramp=RAMP_SLOPE)),
        ("Step + collapse", get_schematic_bound(post=POST_FACTOR, cp=CP_STEP, extra=EXTRA_SLOPE)),
    ]
    for i, (ax, (title, thm)) in enumerate(zip(axes, models)):
        draw_bound(ax, th, color=FIXED_COLOR, lw=1, ls=":")
        if i == 1:
            ax.axvspan(CP_STEP - 2.5, CP_STEP + 2.5, color="0.9", lw=0)
            ax.text(CP_STEP, -0.42, "D = −2 to +2", ha="center", fontsize=FS_INSET - 1)
        if i == 2:
            ax.axvspan(CP_STEP - RAMP_LENGTH - 0.5, CP_STEP - 0.5, color="0.9", lw=0)
            ax.text(CP_STEP - 3, -0.42, "5 steps", ha="center", fontsize=FS_INSET - 1)
        ax.axvline(CP_STEP, color="k", lw=0.8, ls="--")
        draw_bound(ax, thm, lw=1.5)
        setup_schematic_axes(ax)
        ax.set_title(title, **TITLE_KW)
        if i:
            ax.set_yticklabels([])
    axes[0].text(CP_STEP + 0.5, 0.38, "change-point", fontsize=FS_INSET - 1)
    axes[0].text(14, 0.03, "fixed", fontsize=FS_INSET - 1, color="0.45")
    axes[0].text(13, 0.23, "change", fontsize=FS_INSET - 1, color=MODEL_COLOR)


def draw_other_commits(axes):
    """
    The other commit types, one example trial each: a pure guess (a key press on the first frame, random
    choice), an early guess (a commit inside the bound, on the side of the perceived position) and a lapse (a
    commit, here a crossing, whose choice is random).

    Parameters
    ----------
    axes : sequence of 3 matplotlib.axes.Axes
    """
    th = get_schematic_bound()
    for i, ax in enumerate(axes):
        draw_bound(ax, th, lw=1, alpha=0.6)
        setup_schematic_axes(ax)
        if i:
            ax.set_yticklabels([])
    axes[0].plot(0, 0, "|", ms=10, mew=2, color="k", clip_on=False, zorder=6)
    axes[0].plot(0, 0, "o", ms=6, color="w", mec="k", mew=0.6, clip_on=False, zorder=5)
    _annotate(axes[0], "key press on\nfirst frame", (0.3, 0.02), (3, 0.24))
    axes[0].text(0.97, 0.05, "random side", transform=axes[0].transAxes, ha="right", va="bottom", fontsize=FS_INSET)
    axes[0].set_title("Pure guess", **TITLE_KW)
    x, y, k = find_example_trial("guess")
    draw_example_trial(axes[1], x, y, k, GUESS_COLOR, "perceived side")
    axes[1].set_title("Early guess", **TITLE_KW)
    x, y, k = find_example_trial("lapse")
    draw_example_trial(axes[2], x, y, k, LAPSE_COLOR, "random side")
    axes[2].set_title("Lapse", **TITLE_KW)
