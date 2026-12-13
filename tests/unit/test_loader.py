import csv
from datetime import date

import pytest

from stuck_tool.loader import LoaderError, load_csv
from stuck_tool.models import Flag, Status
from conftest import ROOT

SAMPLE = ROOT / "data" / "sample.csv"
HEADER = "Candidate Name,Email,Job Title,Hiring Manager,Status,Status Date,Assessment Score"


def write(tmp_path, text, name="in.csv", encoding="utf-8"):
    p = tmp_path / name
    p.write_bytes(text.encode(encoding))
    return p


def codes(result):
    return [n.code for n in result.notes]


# --- sample.csv facts ---------------------------------------------------------

def test_sample_loads_every_row():
    r = load_csv(SAMPLE)
    assert r.rows_read == len(r.rows) == 47
    assert [x.row_number for x in r.rows] == list(range(2, 49))
    assert r.notes == []


def test_sample_rows_read_matches_independent_csv_count():
    with SAMPLE.open(newline="") as f:
        records = [rec for rec in csv.reader(f) if rec]
    assert load_csv(SAMPLE).rows_read == len(records) - 1


def test_sample_facts():
    rows = {x.row_number: x for x in load_csv(SAMPLE).rows}
    assert {n for n, x in rows.items() if Flag.BLANK_DATE in x.flags} == {3, 4, 20, 45, 46}
    assert {n for n, x in rows.items() if Flag.AMBIGUOUS_DATE in x.flags} == {9}
    no_mgr = [x for x in rows.values() if Flag.NO_HIRING_MANAGER in x.flags]
    assert len(no_mgr) == 10 and {x.job_title for x in no_mgr} == {"Electrician"}
    assert rows[2].status is Status.INTERVIEW_SCHEDULED and rows[2].status_date == date(2026, 11, 10)
    assert rows[5].status_date == date(2026, 11, 12)      # "12 Nov 2026"
    assert rows[22].status_date == date(2026, 11, 18)     # "11/18/2026"


# --- columns ---------------------------------------------------------------

def test_reordered_columns(tmp_path):
    p = write(tmp_path, "Status Date,Status,Hiring Manager,Email,Assessment Score,Job Title,Candidate Name\n"
                        "2026-11-20,Offer Sent,Dana Wu,a@x.com,85,Plumber,Ann Lee\n")
    (row,) = load_csv(p).rows
    assert (row.candidate_name, row.email, row.job_title, row.hiring_manager) == ("Ann Lee", "a@x.com", "Plumber", "Dana Wu")
    assert row.status is Status.OFFER_SENT and row.status_date == date(2026, 11, 20)
    assert row.assessment_score == 85


def test_header_name_variants(tmp_path):
    p = write(tmp_path, " candidate_name ,EMAIL,job_title,Hiring_Manager,STATUS,status_date,AssessmentScore\n"
                        "Ann Lee,a@x.com,Plumber,Dana Wu,Rejected,2026-11-20,70\n")
    r = load_csv(p)
    (row,) = r.rows
    assert row.candidate_name == "Ann Lee" and row.hiring_manager == "Dana Wu"
    assert row.status is Status.REJECTED and row.assessment_score == 70
    assert r.notes == []


def test_unknown_column_ignored_and_reported(tmp_path):
    p = write(tmp_path, HEADER + ",Source,Notes\nAnn Lee,a@x.com,Plumber,Dana Wu,Rejected,2026-11-20,70,Indeed,call back\n")
    r = load_csv(p)
    assert r.rows_read == 1 and r.rows[0].candidate_name == "Ann Lee"
    (note,) = r.notes
    assert note.code == "unknown_columns" and '"Source"' in note.message and '"Notes"' in note.message


@pytest.mark.parametrize("drop", ["Status", "Status Date"])
def test_missing_required_column_stops_with_plain_error(tmp_path, drop):
    cols = [c for c in HEADER.split(",") if c != drop]
    p = write(tmp_path, ",".join(cols) + "\n" + ",".join("x" for _ in cols) + "\n")
    with pytest.raises(LoaderError) as e:
        load_csv(p)
    msg = str(e.value)
    assert f'no "{drop}" column' in msg and "Columns found:" in msg and "Candidate Name" in msg


def test_missing_manager_column_all_unassigned(tmp_path):
    p = write(tmp_path, "Candidate Name,Email,Job Title,Status,Status Date\n"
                        "Ann Lee,a@x.com,Plumber,Rejected,2026-11-20\nBo Kim,b@x.com,Plumber,Offer Sent,2026-11-20\n")
    r = load_csv(p)
    assert "no_hiring_manager_column" in codes(r)
    assert all(Flag.NO_HIRING_MANAGER in x.flags for x in r.rows)


def test_duplicate_column_uses_first(tmp_path):
    p = write(tmp_path, HEADER + ",Email\nAnn Lee,a@x.com,Plumber,Dana Wu,Rejected,2026-11-20,70,other@x.com\n")
    r = load_csv(p)
    assert r.rows[0].email == "a@x.com"
    assert "duplicate_columns" in codes(r)


# --- empty files -------------------------------------------------------------

@pytest.mark.parametrize("text", ["", "\n", "\n\n  \n"])
def test_zero_byte_or_blank_file(tmp_path, text):
    r = load_csv(write(tmp_path, text))
    assert r.rows == [] and r.rows_read == 0
    assert codes(r) == ["empty_file"]


@pytest.mark.parametrize("text", [HEADER, HEADER + "\n", HEADER + "\r\n\r\n"])
def test_header_only_file(tmp_path, text):
    r = load_csv(write(tmp_path, text))
    assert r.rows == [] and r.rows_read == 0
    assert "header_only" in codes(r)


def test_missing_file_is_plain_error(tmp_path):
    with pytest.raises(LoaderError, match="Can't find"):
        load_csv(tmp_path / "nope.csv")


# --- ragged and blank rows ---------------------------------------------------

def test_wrong_cell_count_flagged(tmp_path):
    p = write(tmp_path, HEADER + "\n"
              "Ann Lee,a@x.com,Plumber,Dana Wu,Rejected\n"                      # too few
              "Bo Kim,b@x.com,Plumber,Dana Wu,Rejected,2026-11-20,70,surprise\n"  # extra with data
              "Cy Ng,c@x.com,Plumber,Dana Wu,Rejected,2026-11-20,70,,\n")         # extra but blank
    rows = load_csv(p).rows
    assert Flag.WRONG_CELL_COUNT in rows[0].flags and rows[0].status_date is None
    assert Flag.WRONG_CELL_COUNT in rows[1].flags and rows[1].assessment_score == 70
    assert Flag.WRONG_CELL_COUNT not in rows[2].flags


def test_blank_row_is_read_and_flagged(tmp_path):
    p = write(tmp_path, HEADER + "\n,,,,,,\nAnn Lee,a@x.com,Plumber,Dana Wu,Rejected,2026-11-20,70\n")
    r = load_csv(p)
    assert r.rows_read == 2
    assert r.rows[0].flags == (Flag.BLANK_ROW,) and r.rows[0].row_number == 2


def test_empty_lines_skipped_and_reported_numbering_kept(tmp_path):
    p = write(tmp_path, HEADER + "\nAnn Lee,a@x.com,Plumber,Dana Wu,Rejected,2026-11-20,70\n\n"
                                 "Bo Kim,b@x.com,Plumber,Dana Wu,Rejected,2026-11-20,70\n")
    r = load_csv(p)
    assert r.rows_read == 2 and [x.row_number for x in r.rows] == [2, 4]
    assert "empty_lines_skipped" in codes(r)


# --- encodings, quoting, line endings ------------------------------------------

def test_bom_stripped(tmp_path):
    p = write(tmp_path, "﻿" + HEADER + "\nAnn Lee,a@x.com,Plumber,Dana Wu,Rejected,2026-11-20,70\n")
    r = load_csv(p)
    assert r.rows[0].candidate_name == "Ann Lee" and r.notes == []


def test_windows_1252_fallback(tmp_path):
    p = write(tmp_path, HEADER + "\nJosé Peña,j@x.com,Plumber,Dana Wu,Rejected,2026-11-20,70\n", encoding="cp1252")
    r = load_csv(p)
    assert r.rows[0].candidate_name == "José Peña"
    assert "not_utf8" in codes(r)


def test_quoted_comma_crlf_no_trailing_newline(tmp_path):
    p = write(tmp_path, HEADER + '\r\n"Smith, Jr.",s@x.com,Plumber,Dana Wu,Rejected,2026-11-20,70\r\n'
                                 'Ann Lee,a@x.com,Plumber,Dana Wu,Rejected,2026-11-20,70')
    r = load_csv(p)
    assert r.rows_read == 2 and r.rows[0].candidate_name == "Smith, Jr."
    assert r.rows[1].assessment_score == 70


def test_nul_bytes_removed_and_reported(tmp_path):
    p = write(tmp_path, HEADER + "\nAnn\x00 Lee,a@x.com,Plumber,Dana Wu,Rejected,2026-11-20,70\n")
    r = load_csv(p)
    assert r.rows[0].candidate_name == "Ann Lee" and "nul_bytes_removed" in codes(r)


# --- decisions after stage 2 -------------------------------------------------

def test_day_first_dates_warn_for_whole_file(tmp_path):
    p = write(tmp_path, HEADER + "\nAnn Lee,a@x.com,Plumber,Dana Wu,Offer Sent,11/12/2026,\n"
                                 "Bo Kim,b@x.com,Plumber,Dana Wu,Offer Sent,18/11/2026,\n")
    r = load_csv(p)
    assert r.rows[1].status_date == date(2026, 11, 18) and Flag.DAY_FIRST_DATE in r.rows[1].flags
    (note,) = [n for n in r.notes if n.code == "day_first_dates"]
    assert "row 3" in note.message and '"18/11/2026"' in note.message


def test_no_day_first_warning_on_sample():
    assert "day_first_dates" not in codes(load_csv(SAMPLE))


def test_trailing_blank_column_dropped_without_note(tmp_path):
    p = write(tmp_path, HEADER + ",\nAnn Lee,a@x.com,Plumber,Dana Wu,Rejected,2026-11-20,70,\n")
    r = load_csv(p)
    assert r.notes == [] and r.rows[0].flags == ()


def test_unnamed_column_with_values_is_reported(tmp_path):
    p = write(tmp_path, HEADER + ",\nAnn Lee,a@x.com,Plumber,Dana Wu,Rejected,2026-11-20,70,oops\n"
                                 "Bo Kim,b@x.com,Plumber,Dana Wu,Rejected,2026-11-20,70,\n")
    r = load_csv(p)
    (note,) = r.notes
    assert note.code == "unnamed_column_data" and note.message.startswith("1 row(s)")
