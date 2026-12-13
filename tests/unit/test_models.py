"""Stage 1 tests: shared types. Date *text* parsing is stream A, so these tests
pass date objects or blank dates only."""
import csv
from datetime import date

import pytest
from pydantic import ValidationError

from conftest import ROOT
from stuck_tool.models import (
    CLOSED_STATUSES,
    SPECIFIC_CASE,
    STALE_STATUSES,
    Bucket,
    CandidateRow,
    Case,
    ClassifiedRow,
    DuplicateRecord,
    Flag,
    Status,
    Summary,
    case_for_status,
    match_status,
)

SAMPLE = ROOT / "data" / "sample.csv"
D = date(2026, 11, 20)


def row(**kw):
    base = dict(
        row_number=2,
        candidate_name="Kai Lopez",
        email="kai@example.com",
        job_title="Plumber",
        hiring_manager="Dana Wu",
        status="Offer Sent",
        status_date=D,
        assessment_score="",
    )
    base.update(kw)
    return CandidateRow(**base)


# --- status mapping -------------------------------------------------------

def test_status_groups_partition_every_status():
    groups = [set(SPECIFIC_CASE), set(STALE_STATUSES), set(CLOSED_STATUSES)]
    assert set().union(*groups) == set(Status)
    assert sum(len(g) for g in groups) == len(Status)  # no overlap


def test_case_for_status_matches_definition():
    assert case_for_status(Status.ASSESSMENT_COMPLETED) is Case.ASSESSMENT_NO_CALL
    assert case_for_status(Status.INTERVIEW_REQUESTED) is Case.INTERVIEW_NOT_BOOKED
    for s in (Status.NEW_CANDIDATE, Status.SEND_ASSESSMENT, Status.INTERVIEW_SCHEDULED, Status.OFFER_SENT):
        assert case_for_status(s) is Case.STALE_STATUS
    assert case_for_status(Status.REJECTED) is None


def test_specific_statuses_never_stale():
    assert Status.ASSESSMENT_COMPLETED not in STALE_STATUSES
    assert Status.INTERVIEW_REQUESTED not in STALE_STATUSES


def test_every_sample_status_is_known():
    with SAMPLE.open(newline="") as f:
        statuses = {r["Status"] for r in csv.DictReader(f)}
    assert len(statuses) == 7
    for s in statuses:
        assert match_status(s) is not None, s


@pytest.mark.parametrize("text", ["interview requested", "  INTERVIEW   Requested ", "\tInterview Requested\n"])
def test_status_match_ignores_case_and_spaces(text):
    r = row(status=text)
    assert r.status is Status.INTERVIEW_REQUESTED
    assert r.status_raw == text.strip()
    assert Flag.UNKNOWN_STATUS not in r.flags


def test_unknown_status_kept_and_flagged():
    r = row(status="On Hold")
    assert r.status is None
    assert r.status_raw == "On Hold"
    assert Flag.UNKNOWN_STATUS in r.flags


def test_blank_status_flagged():
    r = row(status="   ")
    assert r.status is None and r.status_raw is None
    assert Flag.BLANK_STATUS in r.flags and Flag.UNKNOWN_STATUS not in r.flags


def test_status_enum_passed_directly():
    r = row(status=Status.REJECTED)
    assert r.status is Status.REJECTED and r.status_raw == "Rejected"


# --- blanks, email, identity ------------------------------------------------

@pytest.mark.parametrize("field", ["candidate_name", "email", "job_title", "hiring_manager"])
@pytest.mark.parametrize("blank", ["", "   ", "\t", None])
def test_blank_strings_become_none(field, blank):
    assert getattr(row(**{field: blank}), field) is None


def test_text_trimmed_and_email_lowercased():
    r = row(candidate_name="  Kai Lopez ", email="  Kai.Lopez@Example.COM ")
    assert r.candidate_name == "Kai Lopez"
    assert r.email == "kai.lopez@example.com"


def test_bad_email_kept_not_rejected():
    assert row(email="not-an-email").email == "not-an-email"


def test_no_hiring_manager_flagged():
    r = row(hiring_manager="")
    assert r.hiring_manager is None and Flag.NO_HIRING_MANAGER in r.flags


def test_no_name_no_email_flagged_not_rejected():
    r = row(candidate_name="", email=" ")
    assert Flag.NO_IDENTITY in r.flags
    assert r.dedupe_key is None


def test_clean_row_has_no_flags():
    assert row().flags == ()


def test_unknown_extra_keys_ignored():
    assert row(source="Indeed", notes="x").candidate_name == "Kai Lopez"


# --- dates (no text parsing in stage 1) --------------------------------------

@pytest.mark.parametrize("blank", ["", "  ", None])
def test_blank_date_is_none_and_flagged(blank):
    r = row(status_date=blank)
    assert r.status_date is None and r.date_raw is None
    assert Flag.BLANK_DATE in r.flags


def test_date_object_passes_through():
    r = row(status_date=D)
    assert r.status_date == D and r.date_raw == "2026-11-20" and not r.date_ambiguous


def test_date_text_is_parsed_by_dates_module():
    r = row(status_date="20 Nov 2026")
    assert r.status_date == D and r.date_raw == "20 Nov 2026"


# --- score ----------------------------------------------------------------

@pytest.mark.parametrize("raw,expected", [("85", 85.0), (" 72% ", 72.0), ("91.5", 91.5), (64, 64.0)])
def test_score_parsed(raw, expected):
    r = row(assessment_score=raw)
    assert r.assessment_score == expected and Flag.BAD_SCORE not in r.flags


@pytest.mark.parametrize("blank", ["", "  ", None])
def test_blank_score_is_none_no_flag(blank):
    r = row(assessment_score=blank)
    assert r.assessment_score is None and Flag.BAD_SCORE not in r.flags


@pytest.mark.parametrize("bad", ["n/a", "eighty", "--"])
def test_bad_score_is_none_and_flagged(bad):
    r = row(assessment_score=bad)
    assert r.assessment_score is None and r.score_raw == bad
    assert Flag.BAD_SCORE in r.flags


# --- blank row, flags --------------------------------------------------------

def test_entirely_blank_row_gets_only_blank_row_flag():
    r = CandidateRow(row_number=9, candidate_name="", email="", job_title="",
                     hiring_manager="", status="", status_date="", assessment_score="")
    assert r.flags == (Flag.BLANK_ROW,)


def test_blank_row_keeps_wrong_cell_count_from_loader():
    r = CandidateRow(row_number=9, flags=[Flag.WRONG_CELL_COUNT])
    assert set(r.flags) == {Flag.BLANK_ROW, Flag.WRONG_CELL_COUNT}


def test_loader_flags_are_kept():
    assert Flag.WRONG_CELL_COUNT in row(flags=[Flag.WRONG_CELL_COUNT]).flags


def test_with_flags_adds_without_repeats():
    r = row().with_flags(Flag.EXACT_DUPLICATE, Flag.EXACT_DUPLICATE)
    assert r.flags == (Flag.EXACT_DUPLICATE,)


def test_row_number_must_be_data_line():
    with pytest.raises(ValidationError):
        row(row_number=1)


def test_rows_are_frozen():
    with pytest.raises(ValidationError):
        row().email = "x"


# --- dedupe key ----------------------------------------------------------

def test_dedupe_key_ignores_email_case_and_job_case():
    a = row(email="Rosa.Lopez@example.com", job_title="Plumber")
    b = row(email=" rosa.lopez@EXAMPLE.com", job_title="  plumber ")
    assert a.dedupe_key == b.dedupe_key == ("rosa.lopez@example.com", "plumber")


def test_dedupe_key_differs_by_job():
    assert row(job_title="Plumber").dedupe_key != row(job_title="Electrician").dedupe_key


def test_dedupe_key_falls_back_to_name():
    assert row(email="", candidate_name="Rosa Lopez").dedupe_key == ("rosa lopez", "plumber")


# --- classified row, summary --------------------------------------------------

def test_stuck_requires_case():
    with pytest.raises(ValidationError):
        ClassifiedRow(row=row(), bucket=Bucket.STUCK)


def test_non_stuck_must_not_have_case():
    with pytest.raises(ValidationError):
        ClassifiedRow(row=row(), bucket=Bucket.NOT_STUCK, case=Case.STALE_STATUS)


def test_all_flags_merges_row_and_extra():
    c = ClassifiedRow(row=row(hiring_manager=""), bucket=Bucket.UNKNOWN_AGE,
                      extra_flags=(Flag.FUTURE_DATE,))
    assert c.all_flags == (Flag.NO_HIRING_MANAGER, Flag.FUTURE_DATE)


def _classified(bucket, n):
    case = Case.STALE_STATUS if bucket is Bucket.STUCK else None
    return [ClassifiedRow(row=row(row_number=i + 2), bucket=bucket, case=case) for i in range(n)]


def test_summary_reconciles():
    classified = (_classified(Bucket.STUCK, 3) + _classified(Bucket.NOT_STUCK, 2)
                  + _classified(Bucket.UNKNOWN_AGE, 1) + _classified(Bucket.UNCLASSIFIED, 1))
    dup = DuplicateRecord(kept=row(row_number=47), removed=row(row_number=5),
                          conflicting=False, reason="identical")
    s = Summary.build(rows_read=8, classified=classified, duplicates=[dup])
    assert s.counts[Bucket.DUPLICATE_REMOVED] == 1
    assert s.bucket_total == 8 and s.reconciles


def test_summary_detects_lost_row():
    s = Summary.build(rows_read=5, classified=_classified(Bucket.STUCK, 4), duplicates=[])
    assert not s.reconciles and s.bucket_total == 4


def test_empty_summary_reconciles():
    s = Summary.build(rows_read=0, classified=[], duplicates=[])
    assert s.reconciles and all(v == 0 for v in s.counts.values())
