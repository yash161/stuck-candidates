"""Run settings: the as-of date and the three "stuck" limits (DEFINITION.md)."""
from datetime import date
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from stuck_tool.models import Case


class Settings(BaseModel):
    """Thresholds are in calendar days. "More than N" is strict: day N is not stuck."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    as_of: date = Field(default_factory=date.today)
    assessment_days: int = Field(default=3, ge=0)  # assumption, customer to confirm
    interview_days: int = Field(default=5, ge=0)  # assumption, customer to confirm
    stale_days: int = Field(default=7, ge=0)  # customer: "more than a week"

    def threshold_for(self, case: Case) -> int:
        limits = {
            Case.ASSESSMENT_NO_CALL: self.assessment_days,
            Case.INTERVIEW_NOT_BOOKED: self.interview_days,
            Case.STALE_STATUS: self.stale_days,
        }
        if case not in limits:
            raise ValueError(f"{case.value} has no time limit")
        return limits[case]


def parse_settings(as_of: Optional[str], assessment: Optional[str], interview: Optional[str],
                   stale: Optional[str]) -> Settings:
    """Raises ValueError with a plain-English message."""
    kwargs = {}
    if as_of and as_of.strip():
        try:
            kwargs["as_of"] = date.fromisoformat(as_of.strip())
        except ValueError:
            raise ValueError("As-of date must be a real date written like 2026-12-01.") from None
    for key, value in (("assessment_days", assessment), ("interview_days", interview), ("stale_days", stale)):
        if value is None or not value.strip():
            continue
        try:
            n = int(value.strip())
        except ValueError:
            n = -1
        if n < 0:
            raise ValueError("Each limit must be a whole number of days, 0 or more.")
        kwargs[key] = n
    try:
        return Settings(**kwargs)
    except ValidationError:
        raise ValueError("Each limit must be a whole number of days, 0 or more.") from None
