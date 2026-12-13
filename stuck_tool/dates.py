"""Custom date parser (DESIGN.md section 5).

Three formats, tried in order:
  2026-11-10    ISO
  12 Nov 2026   day, month name (short or full), year
  11/18/2026    slash date, read MONTH FIRST (assumption: US company)

A slash date that is also a valid, different day-first date is flagged as
ambiguous. A slash date that only works day first (18/11/2026) is read day
first and flagged DAY_FIRST_DATE; the loader then warns about the whole file. Anything else returns (None, False, UNREADABLE_DATE); the raw text
stays on the row (CandidateRow.date_raw) for the report. Never raises.
"""
import re
from datetime import date
from typing import Optional

from stuck_tool.models import DateResult, Flag

_ISO = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$")
_DAY_MONTH_YEAR = re.compile(r"^(\d{1,2})\s+([A-Za-z]+)\.?\s+(\d{4})$")
_SLASH = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")

_MONTHS = {}
for _i, _name in enumerate(
    ["january", "february", "march", "april", "may", "june", "july",
     "august", "september", "october", "november", "december"],
    start=1,
):
    _MONTHS[_name] = _i
    _MONTHS[_name[:3]] = _i
_MONTHS["sept"] = 9

_UNREADABLE = DateResult(None, False, Flag.UNREADABLE_DATE)


def _make(year: int, month: int, day: int) -> Optional[date]:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def parse_date(text: str) -> DateResult:
    text = (text or "").strip()

    m = _ISO.match(text)
    if m:
        value = _make(int(m[1]), int(m[2]), int(m[3]))
        return DateResult(value, False, None) if value else _UNREADABLE

    m = _DAY_MONTH_YEAR.match(text)
    if m:
        month = _MONTHS.get(m[2].casefold())
        value = _make(int(m[3]), month, int(m[1])) if month else None
        return DateResult(value, False, None) if value else _UNREADABLE

    m = _SLASH.match(text)
    if m:
        first, second, year = int(m[1]), int(m[2]), int(m[3])
        month_first = _make(year, first, second)
        day_first = _make(year, second, first)
        if month_first is None:
            return DateResult(day_first, False, Flag.DAY_FIRST_DATE) if day_first else _UNREADABLE
        if day_first is not None and day_first != month_first:
            return DateResult(month_first, True, Flag.AMBIGUOUS_DATE)
        return DateResult(month_first, False, None)

    return _UNREADABLE


def format_date(value: date) -> str:
    """12 Nov 2026 style, used in every message (no leading zero, not locale-dependent)."""
    return f"{value.day} {_MONTH_ABBR[value.month - 1]} {value.year}"


_MONTH_ABBR = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
