"""Batch 6: UTF-16 files, NaN scores, oversized cells."""
import pytest

from stuck_tool.emails import ManagersFileError, parse_managers_csv
from stuck_tool.loader import MAX_FIELD_CHARS, LoaderError, load_bytes
from stuck_tool.models import CandidateRow, Flag

H = "Candidate Name,Email,Job Title,Hiring Manager,Status,Status Date,Assessment Score\n"
TEXT = H + "Łukasz Nowak,l@x.com,Plumber,Dana Wu,Offer Sent,2026-11-01,80\nJosé Núñez,j@x.com,Plumber,李 明,New candidate,2026-11-02,\n"


# --- UTF-16 ------------------------------------------------------------------------------

@pytest.mark.parametrize("encoding", ["utf-16", "utf-16-le", "utf-16-be"])   # "utf-16" writes a BOM
def test_utf16_files_are_read(encoding):
    r = load_bytes(TEXT.encode(encoding))
    assert [x.candidate_name for x in r.rows] == ["Łukasz Nowak", "José Núñez"]
    assert r.rows[1].hiring_manager == "李 明" and r.rows[0].assessment_score == 80
    codes = [n.code for n in r.notes]
    assert "utf16" in codes and "not_utf8" not in codes and "nul_bytes_removed" not in codes


@pytest.mark.parametrize("bom", [b"\xff\xfe", b"\xfe\xff"])
def test_utf16_bom_matches_byte_order(bom):
    enc = "utf-16-le" if bom == b"\xff\xfe" else "utf-16-be"
    r = load_bytes(bom + TEXT.encode(enc))
    assert r.rows[0].candidate_name == "Łukasz Nowak"


def test_utf8_still_plain():
    r = load_bytes(TEXT.encode("utf-8"))
    assert r.rows[0].candidate_name == "Łukasz Nowak" and not [n for n in r.notes if n.code == "utf16"]


def test_managers_csv_in_utf16():
    emails, problems = parse_managers_csv("name,email\nŁukasz Nowak,l@example.com\n".encode("utf-16"))
    assert emails == {"łukasz nowak": "l@example.com"} and problems == []


# --- NaN and infinite scores -----------------------------------------------------------------

@pytest.mark.parametrize("raw", ["nan", "NaN", " NAN ", "inf", "-inf", "Infinity", "nan%"])
def test_nan_and_infinite_scores_are_rejected(raw):
    r = CandidateRow(row_number=2, candidate_name="A", status="Offer Sent", assessment_score=raw)
    assert r.assessment_score is None and Flag.BAD_SCORE in r.flags and r.score_raw == raw.strip()


def test_nan_float_passed_directly_is_rejected():
    r = CandidateRow(row_number=2, candidate_name="A", status="Offer Sent", assessment_score=float("nan"))
    assert r.assessment_score is None and Flag.BAD_SCORE in r.flags


@pytest.mark.parametrize("raw,value", [("85", 85.0), ("85%", 85.0), ("72.5", 72.5), ("0", 0.0)])
def test_normal_scores_still_read(raw, value):
    r = CandidateRow(row_number=2, candidate_name="A", status="Offer Sent", assessment_score=raw)
    assert r.assessment_score == value and Flag.BAD_SCORE not in r.flags


# --- oversized cells ------------------------------------------------------------------------------

def test_oversized_cell_gives_a_clear_error():
    big = "x" * (MAX_FIELD_CHARS + 10)
    with pytest.raises(LoaderError) as e:
        load_bytes((H + "Ann,a@x.com,Plumber,Dana Wu,Offer Sent,2026-11-01,\n"
                    f"Ben,b@x.com,Plumber,Dana Wu,{big},2026-11-01,\n").encode())
    msg = str(e.value)
    assert "row 3" in msg and "line 3" in msg and f"{MAX_FIELD_CHARS:,}" in msg
    assert big[:50] not in msg                                    # never echo the content


def test_oversized_quoted_multiline_cell_gives_a_clear_error():
    big = "\n".join(["note"] * (MAX_FIELD_CHARS // 4))
    with pytest.raises(LoaderError) as e:
        load_bytes((H + f'Ann,a@x.com,Plumber,Dana Wu,Offer Sent,2026-11-01,"{big}"\n').encode())
    assert f"{MAX_FIELD_CHARS:,}" in str(e.value) and "row 2" in str(e.value)


def test_cell_just_under_the_limit_is_fine():
    ok = "x" * (MAX_FIELD_CHARS - 1)
    r = load_bytes((H + f"Ann,a@x.com,Plumber,Dana Wu,Offer Sent,2026-11-01,{ok}\n").encode())
    assert r.rows_read == 1


def test_managers_csv_oversized_cell_gives_a_clear_error():
    with pytest.raises(ManagersFileError) as e:
        parse_managers_csv(("name,email\nDana Wu," + "d" * (MAX_FIELD_CHARS + 1) + "\n").encode())
    assert f"{MAX_FIELD_CHARS:,}" in str(e.value) and "row 2" in str(e.value)
