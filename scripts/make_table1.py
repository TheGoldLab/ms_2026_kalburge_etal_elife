"""Table 1 of the paper: task settings of every cohort and block, as a formatted .xlsx.

One row per block: the cohort (with the code's task name), the participants
who started and who finished every block, the step mean and SD, the reward
rule (coins per correct choice, coins and steps lost per error), steps per
block, and step duration.

Sources: the deployed settings were reconstructed from the raw data's tc_*
and ssc_step_* columns (task/OL-MX-PD/readme.md for cohorts 1-3; the RC and
MXSC files' tc_* columns for cohorts 4 and 5; every file in a cohort agrees). The
reward rules are checked against pigeon.simulation.BLOCK_DEFAULTS /
BLOCK_DEFAULTS_PD, which the analyses use. Step durations are UPDATE_INTERVAL
(200 ms) and PREDEFINED_UPDATE_INTERVAL (100 ms, PD) in the task code. Every
trial costs 1 step to start in every cohort. The participants who started (everyone
in the cohort's Prolific export) and who finished every block are read from
data/participant_summary.csv (scripts/make_participant_summary.py); the count of
those who finished is checked against the raw data.

Writes ../Figures/Table01.xlsx (next to the figures). Run from the project root:

    uv run python scripts/make_table1.py
"""

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Color, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from pigeon.data import get_data_table
from pigeon.participants import get_finished_subjects
from pigeon.path_defaults import FIGURES_DIR, PROJECT_ROOT
from pigeon.simulation import BLOCK_DEFAULTS, BLOCK_DEFAULTS_PD

OUT_FILE = FIGURES_DIR / "Table01.xlsx"

# Participants who started and finished each task, from the Prolific exports (not public) via
# scripts/make_participant_summary.py. The raw archive alone undercounts those who started: it keeps only some of the
# participants who did not finish (none for OL, MX and PD).
PARTICIPANT_SUMMARY = PROJECT_ROOT / "data" / "participant_summary.csv"

# (cohort, task code, description, step duration in ms, rows); each row is
# (block, step mean, step SD, coins gained, coins lost, steps lost, steps per block).
_MIX = "±0.05 or ±0.15 ᵃ"
_PEN = [(1, 0, 0), (1, 4, 0), (1, 0, 30)]  # no penalty, coin penalty, step penalty
COHORTS = [
    (
        1,
        "OL",
        "Blocked SNR",
        200,
        [
            (b, m, 0.15, *_PEN[(b - 1) % 3], 600)
            for b, m in [(1, "±0.05"), (2, "±0.05"), (3, "±0.05"), (4, "±0.15"), (5, "±0.15"), (6, "±0.15")]
        ],
    ),
    (
        2,
        "MX",
        "Mixed SNR",
        200,
        [
            (b, m, 0.15, *_PEN[(b - 1) % 3], 600)
            for b, m in [(1, _MIX), (2, _MIX), (3, _MIX), (4, "±0.10"), (5, "±0.10"), (6, "±0.10")]
        ],
    ),
    (
        3,
        "PD",
        "Predefined bound ᵇ",
        100,
        [
            (b, m, 0.15, *_PEN[(b - 1) % 3], 800)
            for b, m in [(1, "±0.05"), (2, "±0.05"), (3, "±0.05"), (4, "±0.15"), (5, "±0.15"), (6, "±0.15")]
        ],
    ),
    (
        4,
        "RC",
        "Reward change point ᶜ",
        200,
        [
            (1, "±0.01", 0.05, 1, 1, 15, 1000),
            (2, "±0.01", 0.05, 3, 3, 15, 1000),
            (3, "±0.01", 0.05, "1 → 3 ᵈ", "1 → 3 ᵈ", 15, 1000),
            (4, "±0.01", 0.05, "3 → 1 ᵈ", "3 → 1 ᵈ", 15, 1000),
        ],
    ),
    (
        5,
        "MXSC",
        "SNR change point",
        200,
        [
            (1, "±0.01", 0.05, 1, 1, 0, 1000),
            (2, "±0.03", 0.05, 1, 1, 0, 1000),
            (3, "±0.01 → ±0.03 ᵉ", 0.05, 1, 1, 0, 1000),
            (4, "±0.03 → ±0.01 ᵉ", 0.05, 1, 1, 0, 1000),
        ],
    ),
]
FOOTNOTES = [
    "Every trial cost 1 step to start.",
    "ᵃ Each trial's step mean was drawn at random from the two values.",
    "ᵇ Participants set the bound before each trial; the trial ended when the pigeon reached it.",
    (
        "ᶜ Blocks 1 and 2 came first, in random order, then blocks 3 and 4, in random order "
        "(numbered here by reward schedule)."
    ),
    (
        "ᵈ The coins gained per correct choice and lost per error changed together within each trial, at a step "
        "set to the participant's median RT in blocks 1 and 2."
    ),
    (
        "ᵉ The step mean changed within each trial, at a step set to the participant's median RT in the fixed "
        "block with the starting SNR."
    ),
]
FOOTNOTE_HEIGHTS = [18, 18, 18, 18, 30, 20]  # points; the long notes wrap
HEADER = [
    "Cohort",
    "Task (code)",
    "n started / finished",
    "Block",
    "Step mean",
    "Step SD",
    "Coins per correct",
    "Coins lost per error",
    "Steps lost per error",
    "Steps per block",
    "Step duration (ms)",
]


def _check_rules():
    """The reward rules above match the ones the analyses use."""
    for cohort, task, _, _, rows in COHORTS:
        if task in ("MXSC", "RC"):
            continue
        defaults = BLOCK_DEFAULTS_PD if task == "PD" else BLOCK_DEFAULTS
        for block, _, _, gained, lost, steps_lost, steps in rows:
            d = defaults[block]
            assert (gained, lost, steps_lost, steps) == (
                d["coins_gained"],
                d["coins_lost"],
                d["steps_lost"],
                d["steps_per_block"],
            ), (cohort, block)


def get_cohort_counts(task, n_blocks, summary):
    """Participants who started and those with trials in every block (RC presents blocks in random order).

    Both come from ``summary`` (data/participant_summary.csv). Raises if the raw data's count of task files with
    trials in every block differs from the summary's, which would mean the summary is out of date.
    """
    row = summary.loc[task]
    n_finished = len(get_finished_subjects(get_data_table(task_type=task, combine_snr=False), n_blocks))
    if n_finished != row["n_finished"]:
        raise ValueError(
            f"{task}: {n_finished} finished in the raw data but {row['n_finished']} in {PARTICIPANT_SUMMARY}"
        )
    return int(row["n_started"]), n_finished


def _cost(value):
    """Format a cost as a negative number with a typographic minus ("–4"); 0 stays 0.

    Costs are stored as positive amounts (as in BLOCK_DEFAULTS) and only shown as
    negative. A string such as "1 → 3 ᵈ" has every number in it negated.
    """
    if isinstance(value, str):
        return " ".join(f"–{w}" if w.isdigit() and w != "0" else w for w in value.split(" "))
    return f"–{value}" if value else 0


def write_table(counts, out_file=OUT_FILE):
    """Write the formatted table to out_file.

    The table starts in column B, boxed by a thin outer border. Cohorts 1, 3 and 5
    shade their merged cohort cells in darker gray. Within every cohort,
    odd-numbered blocks are light gray, and even-numbered blocks are darker gray
    in the shaded cohorts and white in the others, so neighboring rows always
    differ.
    """
    wb = Workbook()
    ws = wb.active
    ws.title = "Table 1"
    n_cols = len(HEADER)
    c0 = 2  # first column (B)
    cols = range(c0, c0 + n_cols)
    c_last = c0 + n_cols - 1
    none, thin, medium = Side(), Side(style="thin"), Side(style="medium")
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    light = PatternFill("solid", fgColor=Color(theme=0, tint=-0.05))
    dark = PatternFill("solid", fgColor=Color(theme=0, tint=-0.15))
    white = PatternFill("solid", fgColor=Color(theme=0))

    def rule(r, top=none, bottom=none):
        """Set the top/bottom lines of row r, keeping the outer box on the first and last columns."""
        for c in cols:
            ws.cell(r, c).border = Border(
                left=thin if c == c0 else none, right=thin if c == c_last else none, top=top, bottom=bottom
            )

    ws.cell(1, c0, "Table 1: Task settings for each cohort and block").font = Font(bold=True, size=12)
    ws.merge_cells(start_row=1, end_row=1, start_column=c0, end_column=c_last)
    rule(1, top=thin, bottom=medium)
    ws.row_dimensions[1].height = 17
    for c, label in zip(cols, HEADER):
        ws.cell(2, c, label).font = Font(bold=True)
        ws.cell(2, c).alignment = center
    rule(2, top=medium, bottom=thin)
    ws.row_dimensions[2].height = 46  # three-line headers
    for ci, (cohort, task, desc, step_ms, rows) in enumerate(COHORTS):
        shaded = ci % 2 == 0
        first = ws.max_row + 1
        for bi, (block, mean, sd, gained, lost, steps_lost, steps) in enumerate(rows):
            r = first + bi
            values = [cohort, f"{desc} ({task})", "{} / {}".format(*counts[task]), block, mean, sd, gained]
            values += [_cost(lost), _cost(steps_lost), steps, step_ms]
            for c, v in zip(cols, values):
                ws.cell(r, c, v).alignment = center
            fill = light if bi % 2 == 0 else (dark if shaded else None)
            for c in range(c0 + 3, c_last):  # block through steps per block
                if fill:
                    ws.cell(r, c).fill = fill
            ws.row_dimensions[r].height = 16
        last = ws.max_row
        rule(last, bottom=medium if ci == len(COHORTS) - 1 else thin)
        for r in range(first, last):
            rule(r)
        for c in (c0, c0 + 1, c0 + 2, c_last):  # one value per cohort
            if shaded:
                ws.cell(first, c).fill = dark
            ws.merge_cells(start_row=first, end_row=last, start_column=c, end_column=c)
    spacer = ws.max_row + 1
    ws.merge_cells(start_row=spacer, end_row=spacer, start_column=c0, end_column=c_last)
    rule(spacer, top=medium)
    ws.row_dimensions[spacer].height = 7
    for note, height in zip(FOOTNOTES, FOOTNOTE_HEIGHTS):
        r = ws.max_row + 1
        ws.cell(r, c0, note)
        rule(r, bottom=thin if note is FOOTNOTES[-1] else none)
        ws.merge_cells(start_row=r, end_row=r, start_column=c0, end_column=c_last)
        ws.cell(r, c0).alignment = Alignment(wrap_text=True, vertical="top")
        ws.cell(r, c0).fill = white
        ws.row_dimensions[r].height = height
    widths = [7, 15, 10, 6, 17, 7, 9, 9, 9, 8, 9]
    for c, w in zip(cols, widths):
        ws.column_dimensions[get_column_letter(c)].width = w
    out_file.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_file)


def main():
    _check_rules()
    summary = pd.read_csv(PARTICIPANT_SUMMARY, index_col="task")
    counts = {task: get_cohort_counts(task, len(rows), summary) for _, task, _, _, rows in COHORTS}
    for task, (n_started, n_finished) in counts.items():
        print(f"{task}: {n_started} started (Prolific export), {n_finished} with every block")
    write_table(counts)
    print(f"Saved {OUT_FILE}")
    print(pd.DataFrame([r for *_, rows in COHORTS for r in rows]).to_string(header=False, index=False))


if __name__ == "__main__":
    main()
