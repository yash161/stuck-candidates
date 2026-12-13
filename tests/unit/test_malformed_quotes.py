"""Batch 1: malformed CSV quoting must never hide a row.

A quote that opens a field and is never closed (or closes lines later) makes the
csv module swallow the following lines into one cell. Every affected record must
still come back as its own row, flagged, with the file line reported.
"""
from datetime import date

from stuck_tool.config import Settings
from stuck_tool.loader import load_bytes
from stuck_tool.models import Bucket, Flag
from stuck_tool.pipeline import run_bytes
from stuck_tool.report import build_report

H = "Candidate Name,Email,Job Title,Hiring Manager,Status,Status Date,Assessment Score\n"
ANN_BROKEN = '"Ann Lee,ann@x.com,Plumber,Dana Wu,New candidate,2026-11-01,\n'
BEN = "Ben Ode,ben@x.com,Plumber,Dana Wu,New candidate,2026-11-02,\n"
AS_OF = Settings(as_of=date(2026, 12, 1))


def load(text):
    return load_bytes(text.encode())


def names(result):
    return [r.candidate_name for r in result.rows]


def note(result):
    found = [n for n in result.notes if n.code == "malformed_quotes"]
    assert len(found) == 1, result.notes
    return found[0].message


def test_unclosed_quote_does_not_hide_the_valid_candidate_after_it():
    r = load(H + ANN_BROKEN + BEN)
    assert r.rows_read == 2
    assert names(r) == ["Ann Lee", "Ben Ode"]
    ben = r.rows[1]
    assert (ben.row_number, ben.email, ben.hiring_manager, ben.status_raw, ben.date_raw) == \
        (3, "ben@x.com", "Dana Wu", "New candidate", "2026-11-02")
    assert all(Flag.MALFORMED_QUOTING in row.flags for row in r.rows)
    assert "line 2" in note(r)


def test_quote_closed_lines_later_recovers_every_record():
    cal = 'Cal Poe,cal@x.com",Plumber,Dana Wu,New candidate,2026-11-03,\n'
    dee = "Dee Ray,dee@x.com,Plumber,Dana Wu,New candidate,2026-11-04,\n"
    r = load(H + ANN_BROKEN + BEN + cal + dee)
    assert names(r) == ["Ann Lee", "Ben Ode", "Cal Poe", "Dee Ray"]
    assert [x.row_number for x in r.rows] == [2, 3, 4, 5]
    assert r.rows[2].email == "cal@x.com"
    assert Flag.MALFORMED_QUOTING not in r.rows[3].flags      # after the damage: untouched
    assert "line 2" in note(r)


def test_quote_closed_right_after_a_name_on_the_next_line():
    # Strict parsing accepts this, and the cell count even matches: only the content gives it away.
    cal = 'Cal Poe",cal@x.com,Plumber,Dana Wu,New candidate,2026-11-03,\n'
    r = load(H + ANN_BROKEN + cal + BEN)
    assert names(r) == ["Ann Lee", "Cal Poe", "Ben Ode"]
    assert r.rows[1].email == "cal@x.com"


def test_text_after_closing_quote_is_flagged_on_its_line():
    r = load(H + '"Ann" Lee,ann@x.com,Plumber,Dana Wu,New candidate,2026-11-01,\n' + BEN)
    assert names(r) == ["Ann Lee", "Ben Ode"]
    assert Flag.MALFORMED_QUOTING in r.rows[0].flags
    assert Flag.MALFORMED_QUOTING not in r.rows[1].flags
    assert "line 2" in note(r)


def test_legit_multiline_quoted_field_is_one_row_and_not_flagged():
    r = load(H + '"Ann\nLee",ann@x.com,Plumber,Dana Wu,New candidate,2026-11-01,\n' + BEN)
    assert names(r) == ["Ann\nLee", "Ben Ode"]
    assert [x.row_number for x in r.rows] == [2, 3]
    assert not any(Flag.MALFORMED_QUOTING in x.flags for x in r.rows)
    assert not [n for n in r.notes if n.code == "malformed_quotes"]


def test_quoted_commas_still_work():
    r = load(H + '"Lee, Ann",ann@x.com,Plumber,"Wu, Dana",New candidate,2026-11-01,\n')
    assert r.rows[0].candidate_name == "Lee, Ann" and r.rows[0].hiring_manager == "Wu, Dana"
    assert not r.rows[0].flags or Flag.MALFORMED_QUOTING not in r.rows[0].flags


def test_swallow_longer_than_the_csv_field_limit_recovers_every_row():
    many = "".join(f"P{i} Doe,p{i}@x.com,Plumber,Dana Wu,New candidate,2026-11-02,\n" for i in range(3000))
    r = load(H + ANN_BROKEN + many)
    assert r.rows_read == 3001
    assert r.rows[-1].candidate_name == "P2999 Doe" and r.rows[-1].row_number == 3002


def test_broken_record_is_accounted_for_and_valid_candidate_reaches_the_list():
    result = run_bytes((H + ANN_BROKEN + BEN).encode(), AS_OF)
    assert result.summary.rows_read == 2 and result.summary.reconciles
    report = build_report(result)
    (dana,) = report.managers
    assert sorted(c.row.candidate_name for c in dana.stuck) == ["Ann Lee", "Ben Ode"]
    # One file note names the line; the rows are not repeated in the data-quality table.
    assert [n for n in report.file_notes if "line 2" in n.message and "quote" in n.message.lower()]
    assert not [l for l in report.lines if "quote" in l.message.lower()]
    assert Flag.MALFORMED_QUOTING in next(c for c in result.classified if c.row.row_number == 3).all_flags
    assert all(c.bucket in Bucket for c in result.classified)
