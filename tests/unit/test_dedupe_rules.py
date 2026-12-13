"""Batch 4: future-dated rows never win, name-only matches are uncertain, and a
duplicate whose rows name different managers is on both managers' Check these."""
from datetime import date

from stuck_tool.config import Settings
from stuck_tool.dedupe import conflicts_by_kept_row, dedupe
from stuck_tool.emails import build_manager_email
from stuck_tool.models import Bucket, CandidateRow, Flag
from stuck_tool.pipeline import run_bytes
from stuck_tool.report import build_report

AS_OF = date(2026, 12, 1)
S = Settings(as_of=AS_OF)
H = "Candidate Name,Email,Job Title,Hiring Manager,Status,Status Date,Assessment Score\n"


def row(n, **kw):
    base = dict(row_number=n, candidate_name="Ann Lee", email="ann@x.com", job_title="Plumber",
                hiring_manager="Dana Wu", status="Offer Sent", status_date=date(2026, 11, 20))
    base.update(kw)
    return CandidateRow(**base)


def lists(text):
    report = build_report(run_bytes((H + text).encode(), S))
    return report, {m.name: m for m in report.managers}


# --- a future-dated row never wins ---------------------------------------------------------

def test_future_dated_row_never_wins_over_a_dated_row():
    kept, (d,) = dedupe([row(2), row(3, status="Interview Scheduled", status_date=date(2026, 12, 20))], as_of=AS_OF)
    assert [r.row_number for r in kept] == [2]
    assert d.removed.row_number == 3
    assert "after the as-of date" in d.reason and "Kept row 2" in d.reason


def test_future_dated_row_never_wins_over_an_undated_row():
    kept, _ = dedupe([row(2, status_date=None), row(3, status_date=date(2027, 1, 5))], as_of=AS_OF)
    assert [r.row_number for r in kept] == [2]


def test_as_of_day_itself_is_not_future():
    kept, _ = dedupe([row(2), row(3, status="Interview Scheduled", status_date=AS_OF)], as_of=AS_OF)
    assert [r.row_number for r in kept] == [3]


def test_every_copy_future_keeps_one_and_accounts_for_all():
    rows = [row(2, status_date=date(2026, 12, 20)), row(3, status="New candidate", status_date=date(2026, 12, 25))]
    kept, dups = dedupe(rows, as_of=AS_OF)
    assert len(kept) == 1 and len(dups) == 1


def test_pipeline_applies_the_rule():
    text = ("Ann Lee,ann@x.com,Plumber,Dana Wu,Assessment Completed,2026-11-20,80\n"
            "Ann Lee,ann@x.com,Plumber,Dana Wu,Interview Requested,2026-12-20,80\n")
    result = run_bytes((H + text).encode(), S)
    (c,) = result.classified
    assert c.row.row_number == 2 and c.bucket is Bucket.STUCK
    assert result.summary.reconciles and result.summary.counts[Bucket.DUPLICATE_REMOVED] == 1


# --- name-only matches are uncertain ----------------------------------------------------------

def test_name_only_match_is_flagged_uncertain():
    kept, (d,) = dedupe([row(2, email=None), row(3, email=None, status="New candidate")], as_of=AS_OF)
    assert d.name_only is True
    assert Flag.UNCERTAIN_DUPLICATE in kept[0].flags and Flag.UNCERTAIN_DUPLICATE in d.removed.flags
    assert "two different people" in d.reason


def test_email_match_is_not_uncertain():
    kept, (d,) = dedupe([row(2), row(3, status="New candidate")], as_of=AS_OF)
    assert d.name_only is False and Flag.UNCERTAIN_DUPLICATE not in kept[0].flags


def test_name_only_exact_copy_still_goes_to_check_these():
    kept, dups = dedupe([row(2, email=None), row(3, email=None)], as_of=AS_OF)
    assert dups[0].conflicting is False and dups[0].name_only is True
    assert list(conflicts_by_kept_row(dups)) == [3]


def test_name_only_match_on_check_these_and_in_email():
    _, m = lists("Ann Lee,,Plumber,Dana Wu,Offer Sent,2026-11-01,\nAnn Lee,,Plumber,Dana Wu,New candidate,2026-11-02,\n")
    dana = m["Dana Wu"]
    assert dana.check_count == 1 and "two different people" in dana.html
    msg = build_manager_email(dana, AS_OF, "d@example.com")
    assert "two different people" in msg.text and "two different people" in msg.html


# --- different managers: on both lists ---------------------------------------------------------

ROSA = ("Rosa Lopez,rosa@x.com,Plumber,Dana Wu,Interview Scheduled,2026-11-17,\n"
        "Rosa Lopez,rosa@x.com,Plumber,Mike Torres,Assessment Completed,2026-11-20,\n")


def test_manager_differs_shows_on_both_check_these():
    report, m = lists(ROSA)
    assert sorted(m) == ["Dana Wu", "Mike Torres"]
    for name in ("Dana Wu", "Mike Torres"):
        (entry,) = m[name].conflicts
        assert entry.kept.row.row_number == 3
        assert "Dana Wu" in m[name].html and "Mike Torres" in m[name].html
        assert "both" in m[name].html
    assert report.summary.counts[Bucket.DUPLICATE_REMOVED] == 1 and report.summary.reconciles
    assert len(m["Mike Torres"].stuck) == 1 and len(m["Dana Wu"].stuck) == 0   # the kept row counts once


def test_manager_differs_in_both_emails():
    _, m = lists(ROSA + "Kai Wu,kai@x.com,Plumber,Dana Wu,Offer Sent,2026-11-01,\n")
    dana = build_manager_email(m["Dana Wu"], AS_OF, "d@example.com")
    mike = build_manager_email(m["Mike Torres"], AS_OF, "m@example.com")
    for msg in (dana, mike):
        assert "Rosa Lopez" in msg.text and "different hiring managers" in msg.text


def test_blank_manager_on_one_copy_shows_on_unassigned_too():
    _, m = lists("Rosa Lopez,rosa@x.com,Plumber,,Interview Scheduled,2026-11-17,\n"
                 "Rosa Lopez,rosa@x.com,Plumber,Mike Torres,Assessment Completed,2026-11-28,\n")
    assert len(m["Unassigned"].conflicts) == 1 and len(m["Mike Torres"].conflicts) == 1


def test_same_manager_shows_once():
    _, m = lists("Rosa Lopez,rosa@x.com,Plumber,Mike Torres,Interview Scheduled,2026-11-17,\n"
                 "Rosa Lopez,rosa@x.com,Plumber,mike torres,Assessment Completed,2026-11-28,\n")
    (only,) = m.values()                     # case-only spelling difference: same manager, one list
    assert only.name.casefold() == "mike torres" and len(only.conflicts) == 1
