"""
De-identified participant counts and demographics for each cohort.

Every cohort was recruited on Prolific. The study export (one row per person who
started the study, with a ``Status`` such as APPROVED, AWAITING REVIEW, RETURNED or
TIMED-OUT, and their ``Age`` and ``Sex``) holds Prolific IDs, so it stays outside
the public repository; scripts/make_participant_summary.py reduces it to counts
with these functions and writes data/participant_summary.csv, which Table 1 and
the Methods' participant numbers are taken from.

Three groups of participants, each contained in the one before:

- started: every row of the Prolific export;
- with data: those who left a task file in the raw archive (some who returned the
  study did, most did not);
- finished: those with trials in every block of the task (counted from the raw data).

Demographics are summarized over the participants who finished, the ones analyzed.
"""

import numpy as np
import pandas as pd

# Prolific statuses, as written in the export, and the summary column each is counted in.
STATUS_COLUMNS = {
    "APPROVED": "n_approved",
    "AWAITING REVIEW": "n_awaiting_review",
    "RETURNED": "n_returned",
    "TIMED-OUT": "n_timed_out",
    "REJECTED": "n_rejected",
}


def summarize_recruitment(export, ids_with_data, ids_finished):
    """
    Count the participants who started, left data and finished, by Prolific status.

    Parameters
    ----------
    export : pd.DataFrame
        The Prolific study export (``Participant id``, ``Status``), one row per participant.
    ids_with_data : collection of str
        Prolific IDs of the participants with a task file in the raw archive.
    ids_finished : collection of str
        Prolific IDs of the participants with trials in every block.

    Returns
    -------
    dict with ``n_started``, one count per status in STATUS_COLUMNS, ``n_with_data`` and ``n_finished``.

    Raises
    ------
    ValueError
        If the export repeats a participant or has a status not in STATUS_COLUMNS, if a participant with
        data is missing from the export, or if a finished participant has no data.
    """
    ids = export["Participant id"]
    if ids.duplicated().any():
        raise ValueError(f"{int(ids.duplicated().sum())} participants appear more than once in the export")
    unknown = set(export["Status"]) - set(STATUS_COLUMNS)
    if unknown:
        raise ValueError(f"unknown Prolific status: {sorted(unknown)}")
    ids_with_data, ids_finished = set(ids_with_data), set(ids_finished)
    if not ids_with_data <= set(ids):
        raise ValueError(f"{len(ids_with_data - set(ids))} participants with data are not in the export")
    if not ids_finished <= ids_with_data:
        raise ValueError(f"{len(ids_finished - ids_with_data)} finished participants have no data")
    counts = export["Status"].value_counts()
    row = {"n_started": len(export)}
    row.update({col: int(counts.get(status, 0)) for status, col in STATUS_COLUMNS.items()})
    row.update({"n_with_data": len(ids_with_data), "n_finished": len(ids_finished)})
    return row


def summarize_demographics(export, ids):
    """
    Age range and sex counts of a set of participants (the ones who finished).

    Prolific gives age in years and sex as Male, Female or a code for a missing value
    (CONSENT_REVOKED, DATA_EXPIRED, Prefer not to say); every value other than Male and
    Female counts as not given, and every non-numeric age is counted, not dropped.

    Parameters
    ----------
    export : pd.DataFrame
        The Prolific study export (``Participant id``, ``Age``, ``Sex``).
    ids : collection of str
        Prolific IDs of the participants to summarize; each must be in the export.

    Returns
    -------
    dict with ``n``, ``age_min``, ``age_median``, ``age_max`` (years), ``n_age_not_given``,
    ``n_men``, ``n_women`` and ``n_sex_not_given``.
    """
    ids = set(ids)
    d = export[export["Participant id"].isin(ids)]
    if len(d) != len(ids):
        raise ValueError(f"{len(ids) - len(d)} participants are not in the export")
    age = pd.to_numeric(d["Age"], errors="coerce")
    sex = d["Sex"]
    return {
        "n": len(d),
        "age_min": age.min(),
        "age_median": age.median(),
        "age_max": age.max(),
        "n_age_not_given": int(age.isna().sum()),
        "n_men": int((sex == "Male").sum()),
        "n_women": int((sex == "Female").sum()),
        "n_sex_not_given": int((~sex.isin(["Male", "Female"])).sum()),
    }


def get_finished_subjects(data_table, n_blocks):
    """
    Subjects with trials in every block.

    Parameters
    ----------
    data_table : pd.DataFrame
        Output of get_data_table (``subject_index``, ``block_index``).
    n_blocks : int
        Number of blocks in the task.

    Returns
    -------
    np.ndarray of the subject indices that finished, sorted.
    """
    n = data_table.groupby("subject_index")["block_index"].nunique()
    return np.sort(n.index[n == n_blocks].to_numpy())
