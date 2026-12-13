"""Shared types. Every other module talks in these (DESIGN.md sections 3 and 4).

CandidateRow is built from one CSV row of raw text. It never raises on messy
values: anything it can't read becomes None and the row gets a Flag. The only
thing that can fail validation is a programming error (e.g. a missing
row_number), not customer data.
"""
import math
from datetime import date
from enum import Enum
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

from pydantic import BaseModel, ConfigDict, Field, computed_field, model_validator


class Status(str, Enum):
    """Known Discovered statuses. Values are the canonical spelling."""

    NEW_CANDIDATE = "New candidate"
    SEND_ASSESSMENT = "Send Assessment"
    ASSESSMENT_COMPLETED = "Assessment Completed"
    INTERVIEW_REQUESTED = "Interview Requested"
    INTERVIEW_SCHEDULED = "Interview Scheduled"
    OFFER_SENT = "Offer Sent"
    REJECTED = "Rejected"


class Case(str, Enum):
    ASSESSMENT_NO_CALL = "ASSESSMENT_NO_CALL"
    INTERVIEW_NOT_BOOKED = "INTERVIEW_NOT_BOOKED"
    STALE_STATUS = "STALE_STATUS"


class Bucket(str, Enum):
    """Every input row lands in exactly one bucket."""

    STUCK = "STUCK"
    NOT_STUCK = "NOT_STUCK"
    UNKNOWN_AGE = "UNKNOWN_AGE"
    UNCLASSIFIED = "UNCLASSIFIED"
    DUPLICATE_REMOVED = "DUPLICATE_REMOVED"


class Flag(str, Enum):
    """Data-quality notes. A row can carry any number; flags never change the bucket count."""

    BLANK_DATE = "blank_date"
    UNREADABLE_DATE = "unreadable_date"
    FUTURE_DATE = "future_date"
    AMBIGUOUS_DATE = "ambiguous_date"
    DAY_FIRST_DATE = "day_first_date"
    BLANK_STATUS = "blank_status"
    UNKNOWN_STATUS = "unknown_status"
    NO_HIRING_MANAGER = "no_hiring_manager"
    NO_IDENTITY = "no_identity"
    BAD_SCORE = "bad_score"
    WRONG_CELL_COUNT = "wrong_cell_count"
    BLANK_ROW = "blank_row"
    EXACT_DUPLICATE = "exact_duplicate"
    CONFLICTING_DUPLICATE = "conflicting_duplicate"
    MALFORMED_QUOTING = "malformed_quoting"
    UNCERTAIN_DUPLICATE = "uncertain_duplicate"   # matched on name + job only (no email)


# Which case a status can become. Rejected is closed and never stuck.
SPECIFIC_CASE: Dict[Status, Case] = {
    Status.ASSESSMENT_COMPLETED: Case.ASSESSMENT_NO_CALL,
    Status.INTERVIEW_REQUESTED: Case.INTERVIEW_NOT_BOOKED,
}
STALE_STATUSES = frozenset(
    {Status.NEW_CANDIDATE, Status.SEND_ASSESSMENT, Status.INTERVIEW_SCHEDULED, Status.OFFER_SENT}
)
CLOSED_STATUSES = frozenset({Status.REJECTED})


def case_for_status(status: Status) -> Optional[Case]:
    """The case a status falls into once over its limit; None for closed statuses."""
    if status in SPECIFIC_CASE:
        return SPECIFIC_CASE[status]
    if status in STALE_STATUSES:
        return Case.STALE_STATUS
    return None


def _squash(text: str) -> str:
    return " ".join(text.split()).casefold()


_STATUS_LOOKUP: Dict[str, Status] = {_squash(s.value): s for s in Status}


def match_status(text: Optional[str]) -> Optional[Status]:
    """Trim, collapse spaces, ignore case. Unknown text returns None."""
    if text is None:
        return None
    return _STATUS_LOOKUP.get(_squash(text))


class DateResult(NamedTuple):
    """What dates.parse_date returns (contract for stream A)."""

    value: Optional[date]
    ambiguous: bool
    flag: Optional[Flag]


_TEXT_FIELDS = ("candidate_name", "email", "job_title", "hiring_manager")


def _blank_to_none(value: Any) -> Any:
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


class CandidateRow(BaseModel):
    """One CSV data row after cleaning. Input keys are the canonical column names
    (loader maps headers to these); values are the raw cell text."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    row_number: int = Field(ge=2)  # CSV line number; header is row 1
    candidate_name: Optional[str] = None
    email: Optional[str] = None
    job_title: Optional[str] = None
    hiring_manager: Optional[str] = None
    status_raw: Optional[str] = None
    status: Optional[Status] = None
    date_raw: Optional[str] = None
    status_date: Optional[date] = None
    date_ambiguous: bool = False
    score_raw: Optional[str] = None
    assessment_score: Optional[float] = None
    flags: Tuple[Flag, ...] = ()

    @model_validator(mode="before")
    @classmethod
    def _clean(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        d = dict(data)
        flags: List[Flag] = list(d.get("flags") or ())

        for name in _TEXT_FIELDS:
            d[name] = _blank_to_none(d.get(name))
        if d["email"] is not None:
            d["email"] = d["email"].lower()

        # Status: keep the original text, match it to the known list.
        if "status_raw" not in d:
            given = d.get("status")
            d["status_raw"] = given.value if isinstance(given, Status) else given
        d["status_raw"] = _blank_to_none(d["status_raw"])
        if isinstance(d.get("status"), Status):
            pass
        else:
            d["status"] = match_status(d["status_raw"])
            if d["status_raw"] is None:
                flags.append(Flag.BLANK_STATUS)
            elif d["status"] is None:
                flags.append(Flag.UNKNOWN_STATUS)

        # Date: date objects pass through; text goes to the custom parser.
        raw_date = d.get("status_date")
        if isinstance(raw_date, date):
            d.setdefault("date_raw", raw_date.isoformat())
        else:
            text = _blank_to_none(raw_date)
            d["date_raw"] = text
            if text is None:
                d["status_date"] = None
                flags.append(Flag.BLANK_DATE)
            else:
                from stuck_tool.dates import parse_date  # stream A fills this in

                result = parse_date(text)
                d["status_date"] = result.value
                d["date_ambiguous"] = result.ambiguous
                if result.flag is not None:
                    flags.append(result.flag)

        # Score: optional number; a trailing % is allowed.
        raw_score = d.get("assessment_score")
        if isinstance(raw_score, (int, float)) and not isinstance(raw_score, bool):
            d.setdefault("score_raw", str(raw_score))
            if not math.isfinite(raw_score):     # NaN or infinity is never a score
                d["assessment_score"] = None
                flags.append(Flag.BAD_SCORE)
        else:
            text = _blank_to_none(raw_score)
            d["score_raw"] = text
            d["assessment_score"] = None
            if text is not None:
                try:
                    value = float(text.rstrip("%").strip())
                except ValueError:
                    value = None
                if value is None or not math.isfinite(value):   # "nan", "inf" parse as floats; reject them
                    flags.append(Flag.BAD_SCORE)
                else:
                    d["assessment_score"] = value

        if d["hiring_manager"] is None:
            flags.append(Flag.NO_HIRING_MANAGER)
        if d["candidate_name"] is None and d["email"] is None:
            flags.append(Flag.NO_IDENTITY)
        if all(
            d.get(k) is None
            for k in (*_TEXT_FIELDS, "status_raw", "date_raw", "score_raw")
        ):
            flags = [Flag.BLANK_ROW] + [f for f in flags if f is Flag.WRONG_CELL_COUNT]

        d["flags"] = tuple(dict.fromkeys(flags))  # de-duplicate, keep order
        return d

    @computed_field  # type: ignore[misc]
    @property
    def dedupe_key(self) -> Optional[Tuple[str, str]]:
        """(email or name, job title), case-folded. None if the row has no identity."""
        who = self.email or (self.candidate_name.casefold() if self.candidate_name else None)
        if who is None:
            return None
        return (who, _squash(self.job_title or ""))

    def with_flags(self, *extra: Flag) -> "CandidateRow":
        return self.model_copy(update={"flags": tuple(dict.fromkeys(self.flags + extra))})


class ClassifiedRow(BaseModel):
    """Classifier output: one row, one bucket."""

    model_config = ConfigDict(frozen=True)

    row: CandidateRow
    bucket: Bucket
    case: Optional[Case] = None  # set only when bucket is STUCK
    days_stuck: Optional[int] = None
    reason: str = ""
    next_action: str = ""
    extra_flags: Tuple[Flag, ...] = ()  # flags that need the as-of date (e.g. future_date)

    @model_validator(mode="after")
    def _case_matches_bucket(self) -> "ClassifiedRow":
        if (self.bucket is Bucket.STUCK) != (self.case is not None):
            raise ValueError("case must be set if and only if bucket is STUCK")
        return self

    @property
    def all_flags(self) -> Tuple[Flag, ...]:
        return tuple(dict.fromkeys(self.row.flags + self.extra_flags))


class DuplicateRecord(BaseModel):
    """One removed row and the row that was kept instead."""

    model_config = ConfigDict(frozen=True)

    kept: CandidateRow
    removed: CandidateRow
    conflicting: bool
    reason: str
    name_only: bool = False   # matched on name + job with no email on either row: may be two people


class FileNote(BaseModel):
    """File-level message, e.g. unknown columns or an empty file."""

    model_config = ConfigDict(frozen=True)

    code: str
    message: str


class Summary(BaseModel):
    """Bucket counts and the reconciliation check (DESIGN.md section 3)."""

    rows_read: int = Field(ge=0)
    counts: Dict[Bucket, int] = Field(default_factory=dict)

    @computed_field  # type: ignore[misc]
    @property
    def bucket_total(self) -> int:
        return sum(self.counts.get(b, 0) for b in Bucket)

    @computed_field  # type: ignore[misc]
    @property
    def reconciles(self) -> bool:
        return self.rows_read == self.bucket_total

    @classmethod
    def build(
        cls, rows_read: int, classified: List[ClassifiedRow], duplicates: List[DuplicateRecord]
    ) -> "Summary":
        counts = {b: 0 for b in Bucket}
        for c in classified:
            counts[c.bucket] += 1
        counts[Bucket.DUPLICATE_REMOVED] += len(duplicates)
        return cls(rows_read=rows_read, counts=counts)
