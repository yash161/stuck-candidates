"""Put one row in exactly one bucket (DEFINITION.md rules, DESIGN.md sections 2 and 3).

Order: blank row -> blank/unknown status -> Rejected -> no usable date ->
over the limit (STUCK) or not (NOT_STUCK). "More than N days" is strict.
"""
from typing import List, Optional, Tuple

from stuck_tool.config import Settings
from stuck_tool.dates import format_date
from stuck_tool.models import (
    Bucket,
    CandidateRow,
    Case,
    ClassifiedRow,
    Flag,
    Status,
    case_for_status,
)

FIX_DATE = "Fix the status date in Discovered."

# Stale statuses: (reason template, next action). {d} is "8 days".
_STALE_TEXT = {
    Status.NEW_CANDIDATE: ("New applicant for {d}, not reviewed.",
                           "Review the application. Send the assessment or reject."),
    Status.SEND_ASSESSMENT: ('At "Send Assessment" for {d}.',
                             "Check the assessment went out. Resend it or follow up."),
    Status.INTERVIEW_SCHEDULED: ("Interview set {d} ago and no outcome recorded.",
                                 "Record the outcome: move forward or reject."),
    Status.OFFER_SENT: ("Offer out for {d} with no answer.", "Follow up for a yes or no."),
}


def _days(n: int) -> str:
    return f"{n} day" if n == 1 else f"{n} days"


def _score(value: Optional[float]) -> str:
    if value is None:
        return "no score recorded"
    return f"score {int(value)}" if value.is_integer() else f"score {value:g}"


def _stuck_text(row: CandidateRow, case: Case, days: int) -> Tuple[str, str]:
    d = _days(days)
    if case is Case.ASSESSMENT_NO_CALL:
        return (f"Finished the assessment {d} ago ({_score(row.assessment_score)}). Nobody has called yet.",
                "Call to go over the result and invite to interview, or reject.")
    if case is Case.INTERVIEW_NOT_BOOKED:
        return (f"Invited to interview {d} ago and hasn't booked a time.",
                "Send a reminder with the booking link, or call.")
    reason, action = _STALE_TEXT[row.status]
    return reason.format(d=d), action


def classify(row: CandidateRow, settings: Settings) -> ClassifiedRow:
    def out(bucket: Bucket, **kw) -> ClassifiedRow:
        return ClassifiedRow(row=row, bucket=bucket, **kw)

    if Flag.BLANK_ROW in row.flags:
        return out(Bucket.UNCLASSIFIED, reason="Row is empty.")
    if row.status is None:
        if row.status_raw is None:
            return out(Bucket.UNCLASSIFIED, reason="Status is blank, so the tool can't judge this row.")
        return out(Bucket.UNCLASSIFIED,
                   reason=f'Status "{row.status_raw}" is not one the tool knows, so it can\'t judge this row.')

    future = row.status_date is not None and row.status_date > settings.as_of
    extra = (Flag.FUTURE_DATE,) if future else ()
    days = None if row.status_date is None or future else (settings.as_of - row.status_date).days

    if row.status is Status.REJECTED:
        return out(Bucket.NOT_STUCK, days_stuck=days, reason="Rejected.", extra_flags=extra)

    if days is None:
        if future:
            problem = (f"the status date {format_date(row.status_date)} is after "
                       f"the as-of date {format_date(settings.as_of)}")
        elif row.date_raw is None:
            problem = "the status date is blank"
        else:
            problem = f'the status date "{row.date_raw}" can\'t be read'
        return out(Bucket.UNKNOWN_AGE, extra_flags=extra, next_action=FIX_DATE,
                   reason=f'Status is "{row.status.value}", but {problem}, '
                          "so we can't tell how long they've waited.")

    case = case_for_status(row.status)
    assert case is not None  # every open status has a case (tested in test_models)
    limit = settings.threshold_for(case)
    if days > limit:
        reason, action = _stuck_text(row, case, days)
        return out(Bucket.STUCK, case=case, days_stuck=days, reason=reason, next_action=action)
    return out(Bucket.NOT_STUCK, days_stuck=days,
               reason=f"{_days(days)} in this status, within the {limit}-day limit.")


def classify_all(rows: List[CandidateRow], settings: Settings) -> List[ClassifiedRow]:
    return [classify(r, settings) for r in rows]
