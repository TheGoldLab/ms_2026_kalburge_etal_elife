"""
Tests for pigeon.participants: recruitment counts and demographics on small hand-built Prolific exports.
"""

import numpy as np
import pandas as pd
import pytest

from pigeon.participants import get_finished_subjects, summarize_demographics, summarize_recruitment


def _export():
    return pd.DataFrame(
        {
            "Participant id": ["a", "b", "c", "d", "e", "f"],
            "Status": ["APPROVED", "APPROVED", "AWAITING REVIEW", "RETURNED", "RETURNED", "TIMED-OUT"],
            "Age": ["20", "30", "DATA_EXPIRED", "40", "50", "60"],
            "Sex": ["Male", "Female", "CONSENT_REVOKED", "Male", "Female", "Male"],
        }
    )


def test_recruitment_counts_by_status():
    """Everyone in the export started; a participant with two task files (a restart) counts once."""
    row = summarize_recruitment(_export(), ids_with_data=["a", "b", "c", "d", "a"], ids_finished=["a", "b", "c"])
    assert row == {
        "n_started": 6,
        "n_approved": 2,
        "n_awaiting_review": 1,
        "n_returned": 2,
        "n_timed_out": 1,
        "n_rejected": 0,
        "n_with_data": 4,
        "n_finished": 3,
    }


@pytest.mark.parametrize(
    "with_data, finished",
    [
        (["a", "z"], ["a"]),  # data from someone not in the export
        (["a"], ["a", "b"]),  # finished without data
    ],
)
def test_recruitment_rejects_inconsistent_groups(with_data, finished):
    """Each group must be contained in the one before."""
    with pytest.raises(ValueError):
        summarize_recruitment(_export(), with_data, finished)


def test_recruitment_rejects_unknown_status():
    export = _export().assign(Status=lambda d: d.Status.replace("TIMED-OUT", "SCREENED-OUT"))
    with pytest.raises(ValueError, match="unknown Prolific status"):
        summarize_recruitment(export, ["a"], ["a"])


def test_demographics_counts_missing_values():
    """Non-numeric ages are counted, not dropped; any sex other than Male/Female is not given."""
    row = summarize_demographics(_export(), ["a", "b", "c"])
    assert row == {
        "n": 3,
        "age_min": 20,
        "age_median": 25,
        "age_max": 30,
        "n_age_not_given": 1,
        "n_men": 1,
        "n_women": 1,
        "n_sex_not_given": 1,
    }


def test_demographics_rejects_missing_participant():
    with pytest.raises(ValueError):
        summarize_demographics(_export(), ["a", "z"])


def test_finished_subjects_have_every_block():
    d = pd.DataFrame({"subject_index": [1, 1, 2, 3, 3, 3], "block_index": [1, 2, 1, 1, 2, 2]})
    np.testing.assert_array_equal(get_finished_subjects(d, n_blocks=2), [1, 3])
