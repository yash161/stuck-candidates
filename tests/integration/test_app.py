import logging

import pytest
from fastapi.testclient import TestClient

from app.main import MAX_BYTES, app
from conftest import ROOT

SAMPLE = ROOT / "data" / "sample.csv"
HEADER = "Candidate Name,Email,Job Title,Hiring Manager,Status,Status Date,Assessment Score\n"
client = TestClient(app)


def post(data: bytes, filename="export.csv", **params):
    params = {"filename": filename, "as_of": "2026-12-01", **params}
    return client.post("/api/run", params=params, content=data, headers={"Content-Type": "text/csv"})


# --- the page --------------------------------------------------------------------

def test_page_served():
    r = client.get("/")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    assert "Your file is processed in memory and not stored." in r.text
    assert 'type="file"' in r.text and 'type="date"' in r.text


# --- sample ----------------------------------------------------------------------

def test_sample_counts_per_manager():
    r = post(SAMPLE.read_bytes(), filename="sample.csv")
    assert r.status_code == 200
    j = r.json()
    assert {m["name"]: m["stuck_count"] for m in j["managers"]} == {"Dana Wu": 12, "Mike Torres": 4, "Unassigned": 5}
    assert j["summary"]["rows_read"] == 47 and j["summary"]["reconciles"] is True
    assert j["summary"]["counts"] == {"STUCK": 21, "NOT_STUCK": 18, "UNKNOWN_AGE": 5,
                                      "UNCLASSIFIED": 0, "DUPLICATE_REMOVED": 3}
    assert j["summary"]["source"] == "sample.csv"
    assert "Stuck candidates: Dana Wu" in j["managers"][0]["html"]
    assert len(j["data_quality"]["duplicates"]) == 3


def test_thresholds_are_used():
    j = post(SAMPLE.read_bytes(), assessment_days="30", interview_days="30", stale_days="30").json()
    assert j["summary"]["counts"]["STUCK"] == 0
    assert j["summary"]["settings"] == {"assessment_days": 30, "interview_days": 30, "stale_days": 30}


def test_as_of_defaults_to_today():
    r = client.post("/api/run", params={"filename": "x.csv"}, content=SAMPLE.read_bytes())
    from datetime import date
    assert r.status_code == 200 and r.json()["summary"]["as_of"] == date.today().isoformat()


# --- empty and bad input -----------------------------------------------------------

def test_empty_file():
    r = post(b"")
    assert r.status_code == 200
    j = r.json()
    assert j["summary"]["rows_read"] == 0 and j["summary"]["reconciles"] and j["managers"] == []
    assert [n["code"] for n in j["data_quality"]["file_notes"]] == ["empty_file"]


def test_header_only_file():
    j = post(HEADER.encode()).json()
    assert j["summary"]["rows_read"] == 0 and j["managers"] == []


def test_too_large_file():
    r = post(HEADER.encode() + b"x" * MAX_BYTES)
    assert r.status_code == 413
    assert r.json()["error"] == ("This file is larger than 4 MB. Please export a shorter date range "
                                 "or split the file, then try again.")


def test_too_large_by_content_length_header_rejected_before_reading():
    r = client.post("/api/run", params={"filename": "x.csv"}, content=b"a,b\n",
                    headers={"Content-Length": str(MAX_BYTES + 1)})
    assert r.status_code == 413


def test_exactly_4mb_is_allowed():
    body = HEADER.encode()
    body += b"\n" * (MAX_BYTES - len(body))
    assert len(body) == MAX_BYTES
    assert post(body).status_code == 200


@pytest.mark.parametrize("filename,data,phrase", [
    ("export.xlsx", b"PK\x03\x04rest-of-zip", "Excel"),
    ("export.csv", b"PK\x03\x04rest-of-zip", "Excel"),            # renamed spreadsheet
    ("old.xls", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1rest", "Excel"),
    ("report.pdf", b"%PDF-1.7 rest", "not a CSV"),
    ("photo.png", b"\x89PNG\r\n\x1a\nrest", "not a CSV"),
    ("data.csv", bytes(range(256)) * 20, "not a CSV"),             # binary junk with a .csv name
])
def test_non_csv_rejected_with_plain_message(filename, data, phrase):
    r = post(data, filename=filename)
    assert r.status_code == 415
    assert phrase in r.json()["error"]


def test_missing_status_column_plain_message():
    r = post(b"Candidate Name,Email,Status Date\nAnn,a@x.com,2026-11-20\n")
    assert r.status_code == 400
    assert r.json()["error"].startswith('Can\'t run: this file has no "Status" column.')


@pytest.mark.parametrize("params,phrase", [
    ({"as_of": "12/01/2026"}, "As-of date"),
    ({"as_of": "2026-02-30"}, "As-of date"),
    ({"stale_days": "-1"}, "whole number"),
    ({"assessment_days": "three"}, "whole number"),
    ({"interview_days": "2.5"}, "whole number"),
])
def test_bad_settings_plain_message(params, phrase):
    r = post(SAMPLE.read_bytes(), **params)
    assert r.status_code == 400 and phrase in r.json()["error"]


def test_get_on_api_not_allowed():
    assert client.get("/api/run").status_code == 405


# --- escaping and privacy -------------------------------------------------------------

def test_html_escaping_in_response():
    evil = HEADER + '"<script>alert(1)</script>",a@x.com,Plumber,"<img src=x onerror=alert(1)>",Offer Sent,2026-11-01,\n'
    j = post(evil.encode()).json()
    (m,) = j["managers"]
    assert m["name"] == "<img src=x onerror=alert(1)>"     # JSON text, rendered with textContent by the page
    assert "<script>" not in m["html"] and "<img" not in m["html"]
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in m["html"]
    assert m["filename"] == "img-src-x-onerror-alert-1.html"


def test_file_contents_never_logged(caplog):
    secret = "Zebediah Quux"
    body = (HEADER + f"{secret},zq@secret.example,Plumber,Dana Wu,Offer Sent,2026-11-01,\n").encode()
    with caplog.at_level(logging.DEBUG):
        post(body)
        post(body + b"\x00" * 10, filename="bad.csv")
        post(b"Candidate Name\n" + secret.encode())
    logged = "\n".join(rec.getMessage() for rec in caplog.records)
    assert secret not in logged and "zq@secret" not in logged


def test_nothing_written_to_disk(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    post(SAMPLE.read_bytes())
    assert list(tmp_path.iterdir()) == []


def test_share_unassigned_parameter_is_ignored():
    j = post(SAMPLE.read_bytes(), share_unassigned="true").json()
    assert {m["name"]: m["stuck_count"] for m in j["managers"]} == {"Dana Wu": 12, "Mike Torres": 4, "Unassigned": 5}
    assert "unassigned_shared" not in [n["code"] for n in j["data_quality"]["file_notes"]]


def test_unassigned_marked_and_kept_by_default():
    j = post(SAMPLE.read_bytes()).json()
    assert {m["name"]: m["unassigned"] for m in j["managers"]} == {"Dana Wu": False, "Mike Torres": False, "Unassigned": True}


def test_page_has_no_random_assignment():
    page = client.get("/").text
    for text in ("Randomly assign", "share_unassigned", "Undo", "unassigned_shared"):
        assert text not in page, text


def test_mike_torres_check_these():
    j = post(SAMPLE.read_bytes(), filename="sample.csv").json()
    mike = next(m for m in j["managers"] if m["name"] == "Mike Torres")
    assert mike["check_count"] == 4
    section = mike["html"].split("Check these (4)", 1)[1]
    for name in ("Lena Lee", "Carla Nguyen", "Tara Reyes", "Rosa Lopez"):
        assert name in section, name


def test_malformed_quotes_reported_over_http():
    data = (b"Candidate Name,Email,Job Title,Hiring Manager,Status,Status Date,Assessment Score\n"
            b'"Ann Lee,ann@x.com,Plumber,Dana Wu,New candidate,2026-11-01,\n'
            b"Ben Ode,ben@x.com,Plumber,Dana Wu,New candidate,2026-11-02,\n")
    r = client.post("/api/run", params={"filename": "q.csv", "as_of": "2026-12-01"}, content=data)
    assert r.status_code == 200
    j = r.json()
    assert j["summary"]["rows_read"] == 2 and j["summary"]["reconciles"]
    assert any(n["code"] == "malformed_quotes" and "line 2" in n["message"] for n in j["data_quality"]["file_notes"])
    assert j["managers"][0]["stuck_count"] == 2


def test_page_clears_results_and_disables_email_after_rejected_upload():
    page = client.get("/").text
    script = page.split("<script>", 1)[1]
    clear = script.split("function clearResults()", 1)[1].split("\n  }\n", 1)[0]
    for must in ('$("results").hidden = true', "emailBoxes = []", "last = null", "setEmailEnabled(false)",
                 '$("panels").textContent = ""'):
        assert must in clear, must
    failure = script.split("if (!res.ok)", 1)[1].split("\n", 1)[0]
    assert "clearResults()" in failure
    network = script.split(".catch(function () { showError(\"Could not reach the tool.", 1)[1].split("\n", 1)[0]
    assert "clearResults()" in network
    enable = script.split("function setEmailEnabled(", 1)[1].split("\n  }\n", 1)[0]
    assert '#email-card' in enable and "disabled" in enable


def test_utf16_upload_is_accepted():
    data = SAMPLE.read_bytes().decode("utf-8-sig").encode("utf-16")
    j = post(data, filename="sample-utf16.csv").json()
    assert j["summary"]["rows_read"] == 47
    assert {m["name"]: m["stuck_count"] for m in j["managers"]} == {"Dana Wu": 12, "Mike Torres": 4, "Unassigned": 5}


def test_oversized_cell_upload_gives_400_with_clear_message():
    from stuck_tool.loader import MAX_FIELD_CHARS
    big = b"x" * (MAX_FIELD_CHARS + 1)
    r = post(HEADER.encode() + b"Ann,a@x.com,Plumber,Dana Wu," + big + b",2026-11-01,\n")
    assert r.status_code == 400 and "longer than" in r.json()["error"] and "xxxxxxxxxx" not in r.text


def test_long_values_wrap_on_the_page():
    page = client.get("/").text
    css = page.split("<style>", 1)[1].split("</style>", 1)[0]
    assert "overflow-wrap:anywhere" in css.replace(" ", "")
