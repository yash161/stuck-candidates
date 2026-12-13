"""On-screen and email wording found in the five-file demo rehearsal
(evidence/demo_rehearsal.txt): singular/plural agreement, notes that say only
what is true for the row, no empty Unassigned list, one short note for broken
quotes, and thousands separators in every count a person reads."""
import subprocess
import sys
from datetime import date

from conftest import ROOT, run_pipeline
from stuck_tool.config import Settings
from stuck_tool.emails import build_manager_email
from stuck_tool.models import Bucket, Summary
from stuck_tool.pipeline import run_bytes
from stuck_tool.report import UNASSIGNED, build_report, reconciliation_sentence

H = "Candidate Name,Email,Job Title,Hiring Manager,Status,Status Date,Assessment Score\n"
S = Settings(as_of=date(2026, 12, 1))


def report_for(text):
    return build_report(run_bytes(text.encode(), S), source_name="t.csv")


def lists(report):
    return {m.name: m for m in report.managers}


def stuck_rows(n, manager="Dana Wu"):
    return "".join(f"P{i} Doe,p{i}@example.com,Plumber,{manager},New candidate,2026-11-01,\n" for i in range(n))


# --- "needs" vs "need" -----------------------------------------------------------------

def test_one_stuck_candidate_needs_a_next_step():
    dana = lists(report_for(H + stuck_rows(1)))["Dana Wu"]
    assert "1 candidate needs a next step" in dana.html
    assert "need a next step" not in dana.html.replace("needs a next step", "")


def test_two_stuck_candidates_need_a_next_step():
    assert "2 candidates need a next step" in lists(report_for(H + stuck_rows(2)))["Dana Wu"].html


def test_email_body_agrees_with_one_candidate():
    dana = lists(report_for(H + stuck_rows(1)))["Dana Wu"]
    msg = build_manager_email(dana, S.as_of, to="dana@example.com")
    assert "1 of your candidates has been waiting and needs\na next step." in msg.text
    assert "1 of your candidates has been waiting and needs a next step." in msg.html
    assert "have been waiting" not in msg.text + msg.html


def test_email_body_agrees_with_many_candidates():
    dana = lists(report_for(H + stuck_rows(3)))["Dana Wu"]
    msg = build_manager_email(dana, S.as_of, to="dana@example.com")
    assert "3 of your candidates have been waiting and need\na next step." in msg.text
    assert "3 of your candidates have been waiting and need a next step." in msg.html


# --- notes say only what is true for the row -------------------------------------------

def test_rejected_blank_date_note_does_not_say_waiting():
    report = build_report(run_pipeline(ROOT / "fixtures" / "blank_date.csv"))
    rejected = [l.message for l in report.lines if l.candidate == "Blank Rejected"]
    assert rejected, report.lines
    assert not any("wait" in m.lower() for m in rejected), rejected
    assert any("blank" in m.lower() and "rejected" in m.lower() for m in rejected), rejected
    # The open-status rows with a blank date still say why they are under Check these.
    offer = [l.message for l in report.lines if l.candidate == "Blank Offer"]
    assert any("Can't tell how long they've waited" in m for m in offer), offer


def test_no_manager_note_says_unassigned_only_when_the_row_is_listed_there():
    report = report_for(H + "Ann Lee,ann@example.com,Plumber,,New candidate,2026-11-01,\n"
                            "Rob Roy,rob@example.com,Plumber,,Rejected,2026-11-01,\n")
    notes = {l.candidate: l.message for l in report.lines}
    assert notes["Ann Lee"] == "No hiring manager. Listed under Unassigned."
    assert notes["Rob Roy"] == "No hiring manager."


# --- no empty Unassigned list ------------------------------------------------------------

def test_unassigned_list_hidden_when_it_has_nothing_to_show():
    report = report_for(H + stuck_rows(1) + "Rob Roy,rob@example.com,Plumber,,Rejected,2026-11-01,\n"
                            "Sam Fry,sam@example.com,Plumber,,Offer Sent,2026-11-30,\n")
    assert list(lists(report)) == ["Dana Wu"]
    assert UNASSIGNED not in report.index_html.split("Data-quality report")[0]


def test_unassigned_list_kept_when_it_only_has_something_to_check():
    report = report_for(H + "Ann Lee,ann@example.com,Plumber,,Offer Sent,,\n")
    un = lists(report)[UNASSIGNED]
    assert not un.stuck and un.check_count == 1


def test_named_manager_with_nothing_stuck_still_gets_a_list():
    report = report_for(H + "Ann Lee,ann@example.com,Plumber,Dana Wu,Rejected,2026-11-01,\n")
    assert list(lists(report)) == ["Dana Wu"]


def test_malformed_quote_fixture_has_no_empty_unassigned_tab():
    report = build_report(run_pipeline(ROOT / "fixtures" / "malformed_quote.csv"))
    assert sorted(lists(report)) == ["Dana Wu", "Mike Torres"]


# --- one short note for broken quotes ------------------------------------------------------

def test_broken_quotes_give_one_short_file_note_and_no_row_notes():
    report = build_report(run_pipeline(ROOT / "fixtures" / "malformed_quote.csv"))
    quote_notes = [n.message for n in report.file_notes if "quote" in n.message.lower()]
    assert len(quote_notes) == 1, report.file_notes
    (msg,) = quote_notes
    assert "line 3" in msg and "No rows were dropped" in msg
    assert len(msg) <= 160, (len(msg), msg)
    assert not [l for l in report.lines if "quote" in l.message.lower()], report.lines


# --- thousands separators ------------------------------------------------------------------

def test_reconciliation_sentence_uses_thousands_separators():
    s = Summary(rows_read=20000, counts={Bucket.STUCK: 13927, Bucket.NOT_STUCK: 5663, Bucket.UNKNOWN_AGE: 6,
                                        Bucket.UNCLASSIFIED: 4, Bucket.DUPLICATE_REMOVED: 400})
    assert reconciliation_sentence(s) == ("All 20,000 rows are accounted for: 13,927 stuck + 5,663 not stuck + "
                                          "6 unknown age + 4 unclassified + 400 duplicates removed = 20,000.")


def test_large_counts_on_pages_and_in_email(tmp_path):
    report = report_for(H + stuck_rows(1200))
    dana = lists(report)["Dana Wu"]
    assert "1,200 candidates need a next step" in dana.html
    assert ">1,200<" in report.index_html          # counts table and the lists table
    assert "All 1,200 rows are accounted for" in report.index_html
    assert "1,200 of your candidates" in build_manager_email(dana, S.as_of, to="dana@example.com").text


def test_cli_prints_thousands_separators(tmp_path):
    f = tmp_path / "big.csv"
    f.write_text(H + stuck_rows(1200))
    r = subprocess.run([sys.executable, str(ROOT / "stuck.py"), str(f), "--as-of", "2026-12-01",
                        "--out", str(tmp_path / "out")], capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0, r.stderr
    assert "All 1,200 rows are accounted for" in r.stdout
    assert "Dana Wu: 1,200 stuck, 0 to check" in r.stdout
