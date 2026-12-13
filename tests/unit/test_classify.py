from datetime import date, timedelta

import pytest

from stuck_tool.classify import classify, classify_all
from stuck_tool.config import Settings
from stuck_tool.dedupe import dedupe
from stuck_tool.loader import load_csv
from stuck_tool.models import Bucket, CandidateRow, Case, Flag, Summary
from conftest import ROOT

SAMPLE = ROOT / "data" / "sample.csv"
AS_OF = date(2026, 12, 1)
S = Settings(as_of=AS_OF)


def row(status, days_ago=None, **kw):
    base = dict(row_number=2, candidate_name="Ann Lee", email="ann@x.com", job_title="Plumber",
                hiring_manager="Dana Wu", status=status,
                status_date=(AS_OF - timedelta(days=days_ago)) if days_ago is not None else "")
    base.update(kw)
    return CandidateRow(**base)


# --- thresholds: strict "more than" ------------------------------------------

@pytest.mark.parametrize("status,case,limit", [
    ("Assessment Completed", Case.ASSESSMENT_NO_CALL, 3),
    ("Interview Requested", Case.INTERVIEW_NOT_BOOKED, 5),
    ("New candidate", Case.STALE_STATUS, 7),
    ("Send Assessment", Case.STALE_STATUS, 7),
    ("Interview Scheduled", Case.STALE_STATUS, 7),
    ("Offer Sent", Case.STALE_STATUS, 7),
])
def test_boundary_at_limit_not_stuck_one_more_stuck(status, case, limit):
    at = classify(row(status, limit), S)
    assert at.bucket is Bucket.NOT_STUCK and at.case is None and at.days_stuck == limit
    over = classify(row(status, limit + 1), S)
    assert over.bucket is Bucket.STUCK and over.case is case and over.days_stuck == limit + 1


def test_same_day_not_stuck():
    assert classify(row("Offer Sent", 0), S).bucket is Bucket.NOT_STUCK


def test_specific_status_never_stale():
    c = classify(row("Assessment Completed", 40), S)
    assert c.case is Case.ASSESSMENT_NO_CALL
    c = classify(row("Interview Requested", 40), S)
    assert c.case is Case.INTERVIEW_NOT_BOOKED


def test_custom_thresholds_respected():
    s = Settings(as_of=AS_OF, assessment_days=10, interview_days=1, stale_days=30)
    assert classify(row("Assessment Completed", 10), s).bucket is Bucket.NOT_STUCK
    assert classify(row("Interview Requested", 2), s).bucket is Bucket.STUCK
    assert classify(row("Offer Sent", 29), s).bucket is Bucket.NOT_STUCK


# --- closed, unknown, blank ----------------------------------------------------

def test_rejected_never_stuck():
    c = classify(row("Rejected", 300), S)
    assert c.bucket is Bucket.NOT_STUCK and c.days_stuck == 300


def test_rejected_without_date_not_stuck():
    c = classify(row("Rejected"), S)
    assert c.bucket is Bucket.NOT_STUCK and Flag.BLANK_DATE in c.all_flags


def test_unknown_status_unclassified():
    c = classify(row("On Hold", 30), S)
    assert c.bucket is Bucket.UNCLASSIFIED and '"On Hold"' in c.reason


def test_blank_status_unclassified():
    c = classify(row("", 30), S)
    assert c.bucket is Bucket.UNCLASSIFIED and "blank" in c.reason


def test_blank_row_unclassified():
    c = classify(CandidateRow(row_number=5), S)
    assert c.bucket is Bucket.UNCLASSIFIED and c.all_flags == (Flag.BLANK_ROW,)


# --- unknown age --------------------------------------------------------------

def test_blank_date_is_unknown_age():
    c = classify(row("Interview Requested"), S)
    assert c.bucket is Bucket.UNKNOWN_AGE and c.days_stuck is None
    assert "Interview Requested" in c.reason and "blank" in c.reason
    assert c.next_action == "Fix the status date in Discovered."


def test_unreadable_date_is_unknown_age_with_raw_text():
    c = classify(row("Offer Sent", status_date="Nov 12th"), S)
    assert c.bucket is Bucket.UNKNOWN_AGE and '"Nov 12th"' in c.reason


def test_future_date_is_unknown_age():
    c = classify(row("Offer Sent", -35), S)
    assert c.bucket is Bucket.UNKNOWN_AGE and Flag.FUTURE_DATE in c.all_flags
    assert "5 Jan 2027" in c.reason and "1 Dec 2026" in c.reason


def test_future_date_rejected_still_not_stuck_but_flagged():
    c = classify(row("Rejected", -3), S)
    assert c.bucket is Bucket.NOT_STUCK and Flag.FUTURE_DATE in c.all_flags


# --- reasons and next actions (DESIGN.md section 2) ------------------------------

@pytest.mark.parametrize("status,days,reason,action", [
    ("Assessment Completed", 4, "Finished the assessment 4 days ago (score 85). Nobody has called yet.",
     "Call to go over the result and invite to interview, or reject."),
    ("Interview Requested", 6, "Invited to interview 6 days ago and hasn't booked a time.",
     "Send a reminder with the booking link, or call."),
    ("New candidate", 8, "New applicant for 8 days, not reviewed.",
     "Review the application. Send the assessment or reject."),
    ("Send Assessment", 9, 'At "Send Assessment" for 9 days.',
     "Check the assessment went out. Resend it or follow up."),
    ("Interview Scheduled", 10, "Interview set 10 days ago and no outcome recorded.",
     "Record the outcome: move forward or reject."),
    ("Offer Sent", 11, "Offer out for 11 days with no answer.", "Follow up for a yes or no."),
])
def test_reason_and_next_action(status, days, reason, action):
    c = classify(row(status, days, assessment_score="85"), S)
    assert (c.reason, c.next_action) == (reason, action)


def test_assessment_reason_without_score():
    c = classify(row("Assessment Completed", 4), S)
    assert c.reason == "Finished the assessment 4 days ago (no score recorded). Nobody has called yet."


def test_assessment_reason_keeps_decimal_score():
    assert "(score 72.5)" in classify(row("Assessment Completed", 4, assessment_score="72.5"), S).reason


def test_not_stuck_has_no_action():
    c = classify(row("Offer Sent", 2), S)
    assert c.next_action == ""


# --- whole sample ---------------------------------------------------------------

def test_sample_reconciles():
    loaded = load_csv(SAMPLE)
    kept, dups = dedupe(loaded.rows)
    classified = classify_all(kept, S)
    summary = Summary.build(loaded.rows_read, classified, dups)
    assert summary.rows_read == 47 and summary.reconciles
    assert summary.counts[Bucket.DUPLICATE_REMOVED] == 3
    assert summary.counts[Bucket.UNCLASSIFIED] == 0


def test_sample_unknown_age_rows():
    kept, _ = dedupe(load_csv(SAMPLE).rows)
    unknown = {c.row.row_number for c in classify_all(kept, S) if c.bucket is Bucket.UNKNOWN_AGE}
    assert unknown == {3, 4, 20, 45, 46}
