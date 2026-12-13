from datetime import date

import pytest

from stuck_tool.dates import parse_date
from stuck_tool.models import CandidateRow, Flag


@pytest.mark.parametrize(
    "text,expected",
    [
        ("2026-11-10", date(2026, 11, 10)),
        ("2026-1-5", date(2026, 1, 5)),
        ("12 Nov 2026", date(2026, 11, 12)),
        ("1 nov 2026", date(2026, 11, 1)),
        ("12 November 2026", date(2026, 11, 12)),
        ("12 Sept 2026", date(2026, 9, 12)),
        ("11/18/2026", date(2026, 11, 18)),
        ("1/13/2026", date(2026, 1, 13)),
        ("  2026-11-10  ", date(2026, 11, 10)),
    ],
)
def test_three_date_formats_parse(text, expected):
    r = parse_date(text)
    assert r.value == expected and not r.ambiguous and r.flag is None


@pytest.mark.parametrize("text,month_first", [("11/12/2026", date(2026, 11, 12)), ("01/02/2026", date(2026, 1, 2)), ("1/5/2026", date(2026, 1, 5))])
def test_ambiguous_slash_date_flagged_month_first(text, month_first):
    r = parse_date(text)
    assert r.value == month_first
    assert r.ambiguous and r.flag is Flag.AMBIGUOUS_DATE


@pytest.mark.parametrize("text", ["11/11/2026", "11/13/2026", "11/30/2026"])
def test_unambiguous_slash_dates_not_flagged(text):
    r = parse_date(text)
    assert r.value is not None and not r.ambiguous and r.flag is None


@pytest.mark.parametrize(
    "text",
    [
        "Nov 12th",          # no year
        "2026/13/45",        # wrong shape
        "2026-02-30",        # impossible day
        "13/45/2026",        # impossible either way
        "12 Foo 2026",       # unknown month
        "11/12/26",          # two-digit year
        "yesterday",
        "2026-11-10T09:00",  # timestamp not supported
    ],
)
def test_unreadable_date_returns_none_and_flag(text):
    r = parse_date(text)
    assert r.value is None and not r.ambiguous and r.flag is Flag.UNREADABLE_DATE


@pytest.mark.parametrize("text,expected", [("18/11/2026", date(2026, 11, 18)), ("31/1/2026", date(2026, 1, 31))])
def test_day_first_only_date_parsed_and_flagged(text, expected):
    r = parse_date(text)
    assert r.value == expected and not r.ambiguous and r.flag is Flag.DAY_FIRST_DATE


def test_unreadable_date_keeps_raw_text_on_row():
    row = CandidateRow(row_number=2, status="Offer Sent", status_date=" Nov 12th ")
    assert row.status_date is None
    assert row.date_raw == "Nov 12th"
    assert Flag.UNREADABLE_DATE in row.flags


def test_row_with_ambiguous_date():
    row = CandidateRow(row_number=9, status="Send Assessment", status_date="11/12/2026")
    assert row.status_date == date(2026, 11, 12)
    assert row.date_ambiguous and Flag.AMBIGUOUS_DATE in row.flags


def test_parse_date_never_raises_on_junk():
    for junk in ["", "   ", "//", "0/0/0", "99999-99-99", "\x00", "12  Nov  2026x", "-1/-1/2026"]:
        parse_date(junk)  # must not raise


def test_format_date():
    from stuck_tool.dates import format_date
    assert format_date(date(2026, 1, 5)) == "5 Jan 2026"
    assert format_date(date(2026, 11, 28)) == "28 Nov 2026"
