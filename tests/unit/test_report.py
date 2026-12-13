import re
from datetime import date

import pytest

from conftest import ROOT, run_pipeline
from stuck_tool.config import Settings
from stuck_tool.models import Bucket
from stuck_tool.pipeline import run_bytes
from stuck_tool.report import UNASSIGNED, build_report, report_to_json, safe_filename, write_report

SAMPLE = ROOT / "data" / "sample.csv"
HEADER = "Candidate Name,Email,Job Title,Hiring Manager,Status,Status Date,Assessment Score\n"
S = Settings(as_of=date(2026, 12, 1))


@pytest.fixture(scope="module")
def sample_report():
    return build_report(run_pipeline(SAMPLE), source_name="sample.csv")


def by_name(report):
    return {m.name: m for m in report.managers}


def report_for(csv_text):
    return build_report(run_bytes(csv_text.encode(), S), source_name="t.csv")


# --- grouping and counts (golden README: stuck lists) ----------------------------

def test_sample_stuck_lists_per_manager(sample_report):
    m = by_name(sample_report)
    assert [x.name for x in sample_report.managers] == ["Dana Wu", "Mike Torres", UNASSIGNED]
    assert sorted(c.row.row_number for c in m["Dana Wu"].stuck) == [2, 9, 15, 33, 34, 36, 37, 39, 41, 42, 43, 44]
    assert sorted(c.row.row_number for c in m["Mike Torres"].stuck) == [7, 13, 26, 47]
    assert sorted(c.row.row_number for c in m[UNASSIGNED].stuck) == [10, 18, 21, 22, 32]


def test_stuck_sorted_longest_first(sample_report):
    days = [c.days_stuck for c in by_name(sample_report)["Dana Wu"].stuck]
    assert days == sorted(days, reverse=True) and days[0] == 21


def test_check_these_unknown_age(sample_report):
    m = by_name(sample_report)
    assert [c.row.row_number for c in m["Mike Torres"].unknown_age] == [3, 4]
    assert [c.row.row_number for c in m["Dana Wu"].unknown_age] == [20, 46]
    assert [c.row.row_number for c in m[UNASSIGNED].unknown_age] == [45]


def test_check_these_conflicting_duplicates_with_both_rows(sample_report):
    mike = by_name(sample_report)["Mike Torres"]
    assert {e.kept.row.row_number: [d.removed.row_number for d in e.replaced] for e in mike.conflicts} == {24: [25], 48: [6]}
    html = mike.html
    assert "Rosa Lopez" in html and "Interview Scheduled" in html and "New candidate" in html
    assert "Kept row 48: latest status date (28 Nov 2026)." in html
    assert mike.check_count == 4  # rows 3, 4 + conflicts 48, 24
    assert by_name(sample_report)["Dana Wu"].conflicts == []


def test_totals_unchanged_by_check_these(sample_report):
    s = sample_report.summary
    assert s.reconciles and s.counts[Bucket.STUCK] == 21


def test_also_applied_note(sample_report):
    html = by_name(sample_report)["Mike Torres"].html
    # Lena Lee applied for 3 jobs: row 3 (HVAC, Check these) and row 26 (Plumber, stuck) are on this list.
    assert "Also applied for: Electrician, Plumber." in html
    assert "Also applied for: Electrician, HVAC Technician." in html


def test_manager_html_has_reason_and_action(sample_report):
    html = by_name(sample_report)["Dana Wu"].html
    assert "Interview set 21 days ago and no outcome recorded." in html
    assert "Record the outcome: move forward or reject." in html


def test_unassigned_explains_itself(sample_report):
    assert "no hiring manager" in by_name(sample_report)[UNASSIGNED].html.lower()


def test_manager_html_uses_inline_styles_only(sample_report):
    for m in sample_report.managers:
        assert "<style" not in m.html and "class=" not in m.html and "<script" not in m.html
        assert 'style="' in m.html


# --- index summary and data-quality report -------------------------------------------

def test_index_summary_reconciliation_sentence(sample_report):
    html = sample_report.index_html
    assert "All 47 rows are accounted for: 21 stuck + 18 not stuck + 5 unknown age + 0 unclassified + 3 duplicates removed = 47." in html
    for name in ("dana-wu.html", "mike-torres.html", "unassigned.html"):
        assert f'href="{name}"' in html


def test_data_quality_lines(sample_report):
    lines = {(l.row, l.message) for l in sample_report.lines}
    assert (9, 'Date "11/12/2026" could be 12 Nov 2026 or 11 Dec 2026. Read as 12 Nov 2026 (month first).') in lines
    assert (3, "Status date is blank. Can't tell how long they've waited.") in lines
    # Row 8 (Rosa Smith, Offer Sent 2 days ago) has no manager but is on no list
    # (golden README: Unassigned is rows 10, 18, 21, 22, 32 and 45), so the note
    # must not say it is listed there.
    assert (8, "No hiring manager.") in lines
    assert [l.row for l in sample_report.lines] == sorted(l.row for l in sample_report.lines)


def test_duplicates_section_shows_both_rows_in_full(sample_report):
    html = sample_report.index_html
    assert "Rows 6 and 48 (Rosa Lopez, Plumber) disagree. Kept row 48: latest status date (28 Nov 2026)." in html
    assert "Rows 5 and 47 (Hana Lee, HVAC Technician) are identical. Kept row 47." in html
    assert html.count("rosa.lopez@example.com") >= 2


@pytest.mark.parametrize("csv_text,expected", [
    ("", "File is empty: 0 rows read."),
    (HEADER, "File has a header but no candidates: 0 rows read."),
])
def test_empty_report(csv_text, expected):
    r = report_for(csv_text)
    assert r.managers == [] and expected in r.index_html
    assert "All 0 rows are accounted for" in r.index_html


def test_every_flag_has_a_message():
    text = HEADER + "\n".join([
        "A,a@x.com,Plumber,Dana Wu,Offer Sent,Nov 12th,n/a",
        "B,b@x.com,Plumber,Dana Wu,Offer Sent,2027-01-05,",
        "C,c@x.com,Plumber,Dana Wu,Offer Sent,18/11/2026,",
        "D,d@x.com,Plumber,Dana Wu,On Hold,2026-11-20,",
        "E,e@x.com,Plumber,Dana Wu,,2026-11-20,",
        ",,Plumber,Dana Wu,Offer Sent,2026-11-20,",
        ",,,,,,",
        "F,f@x.com,Plumber,Dana Wu,Offer Sent",
    ]) + "\n"
    msgs = " | ".join(l.message for l in report_for(text).lines)
    for part in ['"Nov 12th" could not be read', '"n/a" is not a number', "is after the as-of date 1 Dec 2026",
                 "only makes sense day first", '"On Hold" is not one the tool knows', "Status is blank",
                 "No name and no email", "Row is empty", "different number of cells"]:
        assert part in msgs, part


# --- escaping -----------------------------------------------------------------

def test_html_escaping_everywhere():
    evil = '<script>alert(1)</script>'
    text = HEADER + f'"{evil}","x@y.com"" onmouseover=""bad",<b>Job</b>,"Ann <img src=x onerror=1>",On Hold <i>,2026-11-01,"<85>"\n' \
                    f'"{evil}",z@y.com,Plumber,"Ann <img src=x onerror=1>",Offer Sent,2026-11-01,\n'
    r = report_for(text)
    everything = r.index_html + "".join(m.html for m in r.managers)
    assert "<script>" not in everything and "<img" not in everything and "<b>Job" not in everything
    assert "<i>" not in everything and '" onmouseover="' not in everything
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in everything
    assert "Ann &lt;img src=x onerror=1&gt;" in everything


# --- file names ---------------------------------------------------------------

@pytest.mark.parametrize("name,expected", [
    ("Dana Wu", "dana-wu.html"),
    ("../../etc/passwd", "etc-passwd.html"),
    ("Zoë O'Brien", "zoe-o-brien.html"),
    ("CON", "con.html"),
    ("index", "index-manager.html"),
    ("<>:|?*", "manager.html"),
    ("", "manager.html"),
    ("x" * 200, "x" * 60 + ".html"),
])
def test_safe_filename(name, expected):
    assert safe_filename(name, set()) == expected


def test_safe_filename_collisions():
    taken = set()
    assert [safe_filename(n, taken) for n in ["Dana Wu", "dana wu", "Dana-Wu"]] == \
        ["dana-wu.html", "dana-wu-2.html", "dana-wu-3.html"]


def test_safe_filename_never_leaves_folder():
    for n in ["../a", "..\\b", "/abs/path", "C:\\x", "....", "a/../../b"]:
        f = safe_filename(n, set())
        assert re.fullmatch(r"[a-z0-9-]+\.html", f), f


def test_write_report_files(sample_report, tmp_path):
    out = tmp_path / "out"
    paths = write_report(sample_report, out)
    assert sorted(p.name for p in paths) == ["dana-wu.html", "index.html", "mike-torres.html", "unassigned.html"]
    assert all(p.parent == out for p in paths)
    page = (out / "dana-wu.html").read_text(encoding="utf-8")
    assert page.startswith("<!DOCTYPE html>") and '<meta charset="utf-8">' in page


# --- JSON for the web page ------------------------------------------------------

def test_report_to_json(sample_report):
    j = report_to_json(sample_report)
    assert j["summary"]["rows_read"] == 47 and j["summary"]["reconciles"] is True
    assert {m["name"]: m["stuck_count"] for m in j["managers"]} == {"Dana Wu": 12, "Mike Torres": 4, UNASSIGNED: 5}
    assert {m["name"]: m["check_count"] for m in j["managers"]} == {"Dana Wu": 2, "Mike Torres": 4, UNASSIGNED: 1}
    assert len(j["data_quality"]["duplicates"]) == 3
    dup = next(d for d in j["data_quality"]["duplicates"] if d["removed_row"] == 6)
    assert dup["kept"]["status"] == "New candidate" and dup["removed"]["status"] == "Interview Scheduled"


# --- random assignment was removed --------------------------------------------------

def test_random_assignment_is_gone(sample_report):
    import inspect
    assert "share_unassigned" not in inspect.signature(build_report).parameters
    assert not [n for n in sample_report.file_notes if n.code == "unassigned_shared"]
    assert "by the tool" not in sample_report.index_html
    assert "by the tool" not in "".join(m.html for m in sample_report.managers)
    assert (10, "No hiring manager. Listed under Unassigned.") in {(l.row, l.message) for l in sample_report.lines}
    assert [m.name for m in sample_report.managers] == ["Dana Wu", "Mike Torres", UNASSIGNED]


def test_write_report_removes_only_its_own_stale_pages(tmp_path, sample_report):
    write_report(sample_report, tmp_path)
    (tmp_path / "keep.html").write_text("<p>not ours</p>")
    (tmp_path / "notes.txt").write_text("x")
    small = build_report(run_bytes((HEADER + "Ann,a@x.com,Plumber,Dana Wu,Offer Sent,2026-11-01,\n").encode(), S))
    paths = write_report(small, tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["dana-wu.html", "index.html", "keep.html", "notes.txt"]
    assert [p.name for p in paths] == ["index.html", "dana-wu.html"]


def test_long_values_wrap_in_report_and_email():
    from stuck_tool.emails import build_manager_email
    long_name = "A" * 300
    r = build_report(run_bytes((HEADER + f"{long_name},a@x.com,Plumber,Dana Wu,Offer Sent,2026-11-01,\n").encode(), S))
    (dana,) = r.managers
    assert "overflow-wrap:anywhere" in dana.html and "overflow-wrap:anywhere" in r.index_html
    msg = build_manager_email(dana, S.as_of, "d@example.com")
    assert "overflow-wrap:anywhere" in msg.html
