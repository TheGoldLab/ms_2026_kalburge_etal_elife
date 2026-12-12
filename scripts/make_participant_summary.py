"""Participant counts and demographics of every cohort, de-identified, for Table 1 and the Methods.

Reads, from the raw-data directory (../Data/Raw/Human; not public, since they hold
Prolific IDs):

- demographics/demographics_<task>.csv: the Prolific study export of each cohort,
  one row per person who started;
- participant_key.csv: the de-identification key, which links each task file in the
  raw archive to its Prolific ID.

Finished participants (trials in every block) are counted from the raw data with
get_data_table. Writes data/participant_summary.csv (tracked, public): one row per
cohort with the number of task files, the counts by Prolific status (pigeon.participants.summarize_recruitment)
and the age and sex of the finished participants (summarize_demographics).
make_table1.py reads its "n started / finished" column from that file.

Run from the project root:

    uv run python scripts/make_participant_summary.py
"""

import pandas as pd

from pigeon.data import get_data_table
from pigeon.participants import get_finished_subjects, summarize_demographics, summarize_recruitment
from pigeon.path_defaults import PROJECT_ROOT, RAW_DATA_DIR

OUT_FILE = PROJECT_ROOT / "data" / "participant_summary.csv"
KEY_FILE = RAW_DATA_DIR / "participant_key.csv"

# (cohort, task code, the cohort's label in participant_key.csv, blocks in the task). The key's MXSC folder
# also lists the 2025 SNR change-point cohort (archived as MXSC_OLD, not analyzed).
COHORTS = [
    (1, "OL", "OL", 6),
    (2, "MX", "MX", 6),
    (3, "PD", "PD", 6),
    (4, "RC", "reward change-point 2026", 4),
    (5, "MXSC", "change-point 2026", 4),
]


def get_prolific_ids(key, task, key_cohort):
    """
    Prolific ID of each subject_index of a task, as get_data_table numbers them.

    get_data_table numbers a task's files in sorted order, so the key is matched to the
    files by name rather than by its own subject_index. The raw folder holds either the
    original file names (the lab's copy) or the de-identified ones (the public archive);
    the key has both. The ID is the key's PROLIFIC_PID, or its ``participant`` (the ID
    typed into the task) where PROLIFIC_PID is blank. A participant who restarted the
    task has more than one file, so an ID can repeat (cohort 5: one participant, whose
    first file has block 1 only).
    """
    files = sorted(p.name for p in (RAW_DATA_DIR / task).glob("*.csv"))
    k = key[key["cohort"] == key_cohort]
    name_col = next((c for c in ("original_file", "deidentified_file") if set(k[c]) == set(files)), None)
    if name_col is None:
        raise ValueError(f"{task}: the raw folder's files match neither the key's original nor de-identified names")
    k = k.set_index(name_col)
    ids = k["PROLIFIC_PID"].fillna(k["participant"]).reindex(files)
    if ids.isna().any():
        raise ValueError(f"{task}: {int(ids.isna().sum())} files without an ID")
    return pd.Series(ids.to_numpy(), index=range(1, len(files) + 1), name="prolific_id")


def main():
    key = pd.read_csv(KEY_FILE, dtype=str)
    rows = []
    for cohort, task, key_cohort, n_blocks in COHORTS:
        export = pd.read_csv(RAW_DATA_DIR / "demographics" / f"demographics_{task}.csv", dtype=str)
        ids = get_prolific_ids(key, task, key_cohort)
        finished = ids.loc[get_finished_subjects(get_data_table(task_type=task, combine_snr=False), n_blocks)]
        if ids.duplicated().any():
            print(f"{task}: {len(ids)} task files from {ids.nunique()} participants (restarts)")
        row = {"cohort": cohort, "task": task, "n_task_files": len(ids)}
        row.update(summarize_recruitment(export, ids, finished))
        row.update({f"finished_{k}": v for k, v in summarize_demographics(export, finished).items()})
        rows.append(row)
    summary = pd.DataFrame(rows).drop(columns="finished_n")  # same as n_finished
    OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    summary.to_csv(OUT_FILE, index=False)
    print(summary.to_string(index=False))
    print(f"Saved {OUT_FILE}")


if __name__ == "__main__":
    main()
