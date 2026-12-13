"""Email content: templates filled from report data (no sending here)."""
from datetime import date

import pytest

from conftest import ROOT, run_pipeline
from stuck_tool.config import Settings
from stuck_tool.emails import allowed_domain, build_manager_email, is_valid_email, parse_managers_csv
from stuck_tool.pipeline import run_bytes
from stuck_tool.report import build_report

SAMPLE = ROOT / "data" / "sample.csv"
HEADER = "Candidate Name,Email,Job Title,Hiring Manager,Status,Status Date,Assessment Score\n"
AS_OF = date(2026, 12, 1)


@pytest.fixture(scope="module")
def managers():
    return {m.name: m for m in build_report(run_pipeline(SAMPLE)).managers}


def test_templates_exist():
    assert (ROOT / "templates" / "manager_email.txt").is_file()
    assert (ROOT / "templates" / "manager_email.html").is_file()


def test_sample_subjects(managers):
    dana = build_manager_email(managers["Dana Wu"], AS_OF, "dana@example.com", "Office Manager")
    mike = build_manager_email(managers["Mike Torres"], AS_OF, "mike@example.com", "Office Manager")
    assert dana.subject == "12 candidates need follow-up this week (Dana Wu)"
    assert mike.subject == "4 candidates need follow-up this week (Mike Torres)"
    assert dana.to == "dana@example.com"


def test_text_body_follows_template(managers):
    text = build_manager_email(managers["Dana Wu"], AS_OF, "dana@example.com", "Office Manager").text
    assert text.startswith("Hi Dana,\n\nAs of 1 Dec 2026, 12 of your candidates have been waiting and need\na next step.")
    assert "1. Kai Lopez, Office Assistant\n   Why: Interview set 21 days ago and no outcome recorded.\n" \
           "   Waiting: 21 days\n   Next step: Record the outcome: move forward or reject." in text
    assert "12. " in text and "13. " not in text
    assert "Please check these too (the dates or records need a look):" in text
    assert "- Pia Lee, Customer Service Rep: Status is \"Interview Requested\"" in text
    assert text.rstrip().endswith("Thanks,\nOffice Manager")


def test_also_applied_and_conflicts_in_email(managers):
    text = build_manager_email(managers["Mike Torres"], AS_OF, "m@example.com", "OM").text
    assert "Also applied for: Electrician, HVAC Technician." in text   # Lena Lee, Plumber
    assert "- Tara Reyes, HVAC Technician: Appears twice in the export with different details. Kept row 24" in text


def test_no_candidate_emails_or_scores_in_body(managers):
    for name in ("Dana Wu", "Mike Torres", "Unassigned"):
        m = managers[name]
        msg = build_manager_email(m, AS_OF, "x@example.com", "OM")
        for body in (msg.text, msg.html):
            assert "@example.com" not in body.replace("x@example.com", "")
            assert "score" not in body.lower()
        for c in m.stuck:
            assert c.row.email not in msg.text and c.row.email not in msg.html


def test_html_escaping():
    text = HEADER + '"<script>alert(1)</script>",a@x.com,"<b>Job</b>","Ann <img src=x onerror=1>",Offer Sent,2026-11-01,\n'
    (m,) = build_report(run_bytes(text.encode(), Settings(as_of=AS_OF))).managers
    msg = build_manager_email(m, AS_OF, "ann@example.com", '<i>Me</i>')
    assert "<script>" not in msg.html and "<img" not in msg.html and "<b>Job" not in msg.html and "<i>Me" not in msg.html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in msg.html and "&lt;i&gt;Me&lt;/i&gt;" in msg.html
    assert "\n" not in msg.subject and "\r" not in msg.subject


def test_newline_in_manager_name_cannot_inject_headers():
    text = HEADER + 'Ann,a@x.com,Plumber,"Dana\r\nBcc: evil@x.com",Offer Sent,2026-11-01,\n'
    (m,) = build_report(run_bytes(text.encode(), Settings(as_of=AS_OF))).managers
    msg = build_manager_email(m, AS_OF, "d@example.com", "OM")
    assert "\n" not in msg.subject and "\r" not in msg.subject


def test_nothing_stuck_gives_no_email():
    run = run_pipeline(SAMPLE)
    report = build_report(run)
    lax = build_report(run_bytes(SAMPLE.read_bytes(), Settings(as_of=AS_OF, assessment_days=99,
                                                              interview_days=99, stale_days=99)))
    assert all(build_manager_email(m, AS_OF, "x@example.com", "OM") is None for m in lax.managers)
    assert build_manager_email(report.managers[0], AS_OF, "x@example.com", "OM") is not None


def test_singular_subject():
    text = HEADER + "Ann,a@x.com,Plumber,Dana Wu,Offer Sent,2026-11-01,\n"
    (m,) = build_report(run_bytes(text.encode(), Settings(as_of=AS_OF))).managers
    assert build_manager_email(m, AS_OF, "d@example.com", "OM").subject == \
        "1 candidate needs follow-up this week (Dana Wu)"


def test_unassigned_greeting_and_test_prefix(managers):
    msg = build_manager_email(managers["Unassigned"], AS_OF, "me@example.com", "OM", test=True)
    assert msg.subject.startswith("[TEST] ") and msg.text.startswith("Hi there,")


@pytest.mark.parametrize("addr,ok", [
    ("dana@example.com", True), ("dana.wu+hiring@sub.example.co.uk", True),
    ("", False), ("dana", False), ("dana@", False), ("@example.com", False), ("a b@example.com", False),
    ("dana@example", False), ("a@b.com\nBcc: x@y.com", False), ("a@b.com, c@d.com", False),
    ("<a@b.com>", False), ("a" * 250 + "@example.com", False),
    ("dana..wu@example.com", False), (".dana@example.com", False), ("dana.@example.com", False),
    ("dana@example..com", False), ("dana.wu@mail.example.com", True),
])
def test_is_valid_email(addr, ok):
    assert is_valid_email(addr) is ok


def test_allowed_domain():
    assert allowed_domain("a@Example.com", ["example.com"])
    assert not allowed_domain("a@evil.com", ["example.com"])
    assert not allowed_domain("a@example.com.evil.com", ["example.com"])
    assert allowed_domain("a@anything.com", [])   # no list = any domain


def test_parse_managers_csv():
    data = ("Name,Email\nDana Wu,dana@example.com\n mike torres , MIKE@example.com \n"
            "Bad Person,not-an-email\nUnassigned,boss@example.com\n,orphan@example.com\n").encode()
    mapping, problems = parse_managers_csv(data)
    assert mapping == {"dana wu": "dana@example.com", "mike torres": "MIKE@example.com"}
    joined = " | ".join(problems)
    assert "Row 4" in joined and "not-an-email" in joined
    assert "Unassigned" in joined and "Row 6" in joined


def test_parse_managers_csv_needs_columns():
    mapping, problems = parse_managers_csv(b"Who,Address\nDana,d@x.com\n")
    assert mapping == {} and "name" in problems[0] and "email" in problems[0]
