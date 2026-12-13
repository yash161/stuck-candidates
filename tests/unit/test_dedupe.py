from datetime import date

from stuck_tool.dedupe import conflicts_by_kept_row, dedupe
from stuck_tool.loader import load_csv
from stuck_tool.models import CandidateRow, Flag
from conftest import ROOT

SAMPLE = ROOT / "data" / "sample.csv"


def row(n, **kw):
    base = dict(row_number=n, candidate_name="Ann Lee", email="ann@x.com", job_title="Plumber",
                hiring_manager="Dana Wu", status="Offer Sent", status_date=date(2026, 11, 20))
    base.update(kw)
    return CandidateRow(**base)


def test_no_duplicates_passes_through_in_order():
    rows = [row(2, email="a@x.com"), row(3, email="b@x.com"), row(4, email="c@x.com")]
    kept, dups = dedupe(rows)
    assert kept == rows and dups == []


def test_exact_duplicate_removed_once():
    kept, dups = dedupe([row(5), row(9, email="other@x.com"), row(47)])
    assert [r.row_number for r in kept] == [9, 47]
    (d,) = dups
    assert (d.kept.row_number, d.removed.row_number, d.conflicting) == (47, 5, False)
    assert Flag.EXACT_DUPLICATE in kept[1].flags
    assert "Rows 5 and 47" in d.reason and "identical" in d.reason and "Kept row 47" in d.reason


def test_conflicting_duplicate_keeps_latest_and_shows_both():
    early = row(6, status="Interview Scheduled", status_date=date(2026, 11, 17), assessment_score="85")
    late = row(48, status="New candidate", status_date=date(2026, 11, 28))
    kept, dups = dedupe([early, late])
    assert [r.row_number for r in kept] == [48]
    (d,) = dups
    assert d.conflicting and d.kept.row_number == 48 and d.removed.row_number == 6
    assert d.removed.status_raw == "Interview Scheduled"  # full removed row is kept for the report
    assert Flag.CONFLICTING_DUPLICATE in kept[0].flags
    assert "Kept row 48" in d.reason and "28 Nov 2026" in d.reason


def test_latest_date_wins_even_if_earlier_in_file():
    kept, dups = dedupe([row(24, status="New candidate", status_date=date(2026, 11, 30)),
                         row(25, status="Offer Sent", status_date=date(2026, 11, 24))])
    assert [r.row_number for r in kept] == [24] and dups[0].removed.row_number == 25


def test_conflict_tie_keeps_later_row():
    kept, dups = dedupe([row(2, status="Offer Sent"), row(3, status="Rejected")])
    assert kept[0].row_number == 3
    assert "same status date" in dups[0].reason and "later in the file" in dups[0].reason


def test_dated_row_beats_undated_row():
    kept, _ = dedupe([row(2, status_date=date(2026, 11, 1)), row(3, status="Rejected", status_date="")])
    assert kept[0].row_number == 2


def test_no_usable_dates_keeps_later_row():
    kept, dups = dedupe([row(2, status_date=""), row(3, status="Rejected", status_date="")])
    assert kept[0].row_number == 3 and "no usable status date" in dups[0].reason


def test_same_person_two_jobs_not_duplicate():
    kept, dups = dedupe([row(2, job_title="Plumber"), row(3, job_title="Electrician")])
    assert len(kept) == 2 and dups == []


def test_email_case_dedupe():
    kept, dups = dedupe([row(2, email="Ann@X.com"), row(3, email=" ann@x.COM ")])
    assert len(kept) == 1 and len(dups) == 1


def test_dedupe_falls_back_to_name():
    kept, dups = dedupe([row(2, email="", candidate_name="Ann Lee"), row(3, email="", candidate_name="ann lee")])
    assert len(kept) == 1 and len(dups) == 1


def test_rows_without_identity_never_deduped():
    blank = dict(email="", candidate_name="")
    kept, dups = dedupe([row(2, **blank), row(3, **blank)])
    assert len(kept) == 2 and dups == []


def test_three_copies_give_two_records():
    kept, dups = dedupe([row(2), row(3), row(4, status="Rejected", status_date=date(2026, 11, 21))])
    assert [r.row_number for r in kept] == [4]
    assert sorted(d.removed.row_number for d in dups) == [2, 3]
    assert all(d.kept.row_number == 4 and d.conflicting for d in dups)


def test_every_row_accounted_for():
    rows = [row(i, email=f"p{i % 4}@x.com") for i in range(2, 30)]
    kept, dups = dedupe(rows)
    assert len(kept) + len(dups) == len(rows)
    assert {r.row_number for r in kept} | {d.removed.row_number for d in dups} == set(range(2, 30))


def test_sample_duplicates():
    kept, dups = dedupe(load_csv(SAMPLE).rows)
    pairs = {(d.removed.row_number, d.kept.row_number, d.conflicting) for d in dups}
    assert pairs == {(5, 47, False), (6, 48, True), (25, 24, True)}
    assert len(kept) == 44


def test_conflicts_by_kept_row_for_check_these():
    _, dups = dedupe(load_csv(SAMPLE).rows)
    groups = conflicts_by_kept_row(dups)
    assert set(groups) == {48, 24}  # exact repeat (row 47) has nothing to check
    (rosa,) = groups[48]
    assert rosa.removed.row_number == 6 and rosa.removed.status_raw == "Interview Scheduled"
    assert rosa.kept.status_raw == "New candidate"
