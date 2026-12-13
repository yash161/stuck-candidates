from datetime import date

import pytest
from pydantic import ValidationError

from stuck_tool.config import Settings
from stuck_tool.models import Case


def test_defaults_match_definition():
    s = Settings(as_of=date(2026, 12, 1))
    assert (s.assessment_days, s.interview_days, s.stale_days) == (3, 5, 7)


def test_as_of_defaults_to_today():
    assert Settings().as_of == date.today()


def test_threshold_for_each_case():
    s = Settings(assessment_days=1, interview_days=2, stale_days=10)
    assert s.threshold_for(Case.ASSESSMENT_NO_CALL) == 1
    assert s.threshold_for(Case.INTERVIEW_NOT_BOOKED) == 2
    assert s.threshold_for(Case.STALE_STATUS) == 10


def test_every_case_has_a_threshold():
    s = Settings()
    for case in Case:
        assert isinstance(s.threshold_for(case), int)


def test_as_of_accepts_iso_text():
    assert Settings(as_of="2026-12-01").as_of == date(2026, 12, 1)


@pytest.mark.parametrize("field", ["assessment_days", "interview_days", "stale_days"])
def test_negative_threshold_rejected(field):
    with pytest.raises(ValidationError):
        Settings(**{field: -1})


def test_unknown_setting_rejected():
    with pytest.raises(ValidationError):
        Settings(stale_dayz=7)


def test_settings_are_frozen():
    s = Settings()
    with pytest.raises(ValidationError):
        s.stale_days = 1
