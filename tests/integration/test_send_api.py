"""Preview and send endpoints. A fake mailer captures messages; real email is never sent."""
import base64
import logging
import smtplib
import threading
import uuid

import pytest
from fastapi.testclient import TestClient

import app.main as app_module
from app.main import app, get_mailer
from conftest import ROOT
from stuck_tool.mailer import DryRunMailer, MailerError, SmtpMailer, mailer_from_env

SAMPLE = ROOT / "data" / "sample.csv"
HEADER = "Candidate Name,Email,Job Title,Hiring Manager,Status,Status Date,Assessment Score\n"
SECRET = "hunter2-very-secret-password"
client = TestClient(app)


class FakeMailer:
    name = "fake"

    def __init__(self, fail=None):
        self.messages = []
        self.fail = fail
        self.lock = threading.Lock()

    def send(self, msg):
        if self.fail:
            raise self.fail
        with self.lock:
            self.messages.append(msg)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for var in ("EMAIL_ENABLED", "SEND_ACCESS_CODE", "ALLOWED_EMAIL_DOMAINS", "EMAIL_MAX_RECIPIENTS",
                "SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASSWORD", "SMTP_FROM"):
        monkeypatch.delenv(var, raising=False)
    app_module.SENT_KEYS.clear()
    app.dependency_overrides.clear()
    yield
    app.dependency_overrides.clear()


@pytest.fixture
def fake():
    f = FakeMailer()
    app.dependency_overrides[get_mailer] = lambda: f
    return f


def body(mode="manager", recipients=None, data=None, **extra):
    b = {"csv_base64": base64.b64encode(data if data is not None else SAMPLE.read_bytes()).decode(),
         "filename": "sample.csv", "as_of": "2026-12-01", "sender_name": "Office Manager", "mode": mode,
         "recipients": recipients if recipients is not None else [{"list_id": "m-dana-wu", "to": "dana@example.com"}],
         "idempotency_key": str(uuid.uuid4())}
    if mode in ("manager", "test"):
        b["confirmed"] = True
    b.update(extra)
    return b


def send(b, code=None):
    headers = {"X-Access-Code": code} if code is not None else {}
    return client.post("/api/send", json=b, headers=headers)


# --- default is a dry run ----------------------------------------------------------

def test_default_mailer_is_dry_run():
    assert isinstance(mailer_from_env({}), DryRunMailer)
    assert isinstance(mailer_from_env({"EMAIL_ENABLED": "false"}), DryRunMailer)
    assert isinstance(mailer_from_env({"EMAIL_ENABLED": "TRUE ", "SMTP_HOST": "h", "SMTP_FROM": "f@x.com"}), SmtpMailer)


def test_default_sends_nothing(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("SMTP must not be used in dry run")
    monkeypatch.setattr(smtplib, "SMTP", boom)
    monkeypatch.setattr(smtplib, "SMTP_SSL", boom)
    r = send(body())
    assert r.status_code == 200
    (res,) = r.json()["results"]
    assert res["status"] == "dry_run" and "nothing was sent" in res["message"].lower()
    assert r.json()["dry_run"] is True
    assert client.get("/api/email/status").json()["enabled"] is False


# --- preview -----------------------------------------------------------------------

def test_preview_shows_exact_to_subject_body():
    r = client.post("/api/email/preview", json=body(mode="preview"))
    assert r.status_code == 200
    (e,) = r.json()["emails"]
    assert e["to"] == "dana@example.com"
    assert e["subject"] == "12 candidates need follow-up this week (Dana Wu)"
    assert e["text"].startswith("Hi Dana,") and "<ol" in e["html"]


def test_sample_counts_dana_12_mike_4(fake):
    r = send(body(mode="all", confirmed=True, confirm_count=2, recipients=[
        {"list_id": "m-dana-wu", "to": "dana@example.com"}, {"list_id": "m-mike-torres", "to": "mike@example.com"}]))
    assert r.status_code == 200
    subjects = sorted(m.subject for m in fake.messages)
    assert subjects == ["12 candidates need follow-up this week (Dana Wu)",
                        "4 candidates need follow-up this week (Mike Torres)"]
    assert {m.to for m in fake.messages} == {"dana@example.com", "mike@example.com"}   # only request addresses
    assert all(res["status"] == "sent" and res["sent_at"] for res in r.json()["results"])


# --- refusals --------------------------------------------------------------------------

def test_manager_send_without_tick_box_refused(fake):
    r = send(body(confirmed=False))
    assert r.status_code == 400 and "I have checked this email" in r.json()["error"]
    assert fake.messages == []


def test_test_send_without_confirmation_refused(fake):
    r = send(body(mode="test", confirmed=False, recipients=[{"list_id": "m-dana-wu", "to": "me@example.com"}]))
    assert r.status_code == 400 and "I have checked this email" in r.json()["error"]
    assert fake.messages == []


def test_send_all_needs_matching_count(fake):
    r = send(body(mode="all", confirmed=True, confirm_count=3))
    assert r.status_code == 400 and "1 recipient" in r.json()["error"]
    assert fake.messages == []


def test_access_code_required_when_set(fake, monkeypatch):
    monkeypatch.setenv("SEND_ACCESS_CODE", "letmein")
    assert send(body()).status_code == 403
    assert send(body(), code="wrong").status_code == 403
    assert fake.messages == []
    assert send(body(), code="letmein").status_code == 200 and len(fake.messages) == 1
    assert client.get("/api/email/status").json()["access_code_required"] is True


@pytest.mark.parametrize("addr", ["", "dana", "dana@example", "a@b.com\nBcc: x@y.com", "a@b.com, c@d.com"])
def test_invalid_address_refused(fake, addr):
    r = send(body(recipients=[{"list_id": "m-dana-wu", "to": addr}]))
    assert r.status_code == 400 and "address" in r.json()["error"]
    assert fake.messages == []


def test_allowed_domains(fake, monkeypatch):
    monkeypatch.setenv("ALLOWED_EMAIL_DOMAINS", "acme-homes.com, example.org")
    r = send(body(recipients=[{"list_id": "m-dana-wu", "to": "dana@example.com"}]))
    assert r.status_code == 400 and "allowed" in r.json()["error"] and fake.messages == []
    assert send(body(recipients=[{"list_id": "m-dana-wu", "to": "dana@ACME-homes.com"}])).status_code == 200


def test_recipient_limit(fake, monkeypatch):
    monkeypatch.setenv("EMAIL_MAX_RECIPIENTS", "2")
    recips = [{"list_id": "m-dana-wu", "to": f"d{i}@example.com"} for i in range(3)]
    r = send(body(mode="all", confirmed=True, confirm_count=3, recipients=recips))
    assert r.status_code == 400 and "at most 2" in r.json()["error"] and fake.messages == []


def test_unknown_manager_refused(fake):
    r = send(body(recipients=[{"list_id": "m-nobody", "to": "n@example.com"}]))
    assert r.status_code == 400 and fake.messages == []


def test_missing_idempotency_key_refused(fake):
    r = send(body(idempotency_key=None))
    assert r.status_code == 400 and fake.messages == []


def test_bad_json_not_echoed():
    r = client.post("/api/send", content=b'{"csv_base64": "Zebediah", "mode": 7}',
                    headers={"Content-Type": "application/json"})
    assert r.status_code == 400 and "Zebediah" not in r.text


# --- empty list, test send, unassigned -------------------------------------------------------

def test_empty_manager_list_produces_no_email(fake):
    r = send(body(assessment_days="99", interview_days="99", stale_days="99"))
    (res,) = r.json()["results"]
    assert res["status"] == "skipped" and fake.messages == []
    assert r.json()["results"][0]["sent_at"] is None


def test_send_test_to_me(fake):
    r = send(body(mode="test", recipients=[{"list_id": "m-dana-wu", "to": "me@example.com"}]))
    assert r.status_code == 200
    (msg,) = fake.messages
    assert msg.to == "me@example.com" and msg.subject.startswith("[TEST] 12 candidates")


def test_unassigned_goes_only_to_typed_address(fake):
    r = send(body(recipients=[{"list_id": "unassigned", "to": "office@example.com"}]))
    assert r.status_code == 200
    (msg,) = fake.messages
    assert msg.to == "office@example.com" and "(Unassigned)" in msg.subject


def test_managers_csv_endpoint_never_maps_unassigned():
    r = client.post("/api/managers", content=b"name,email\nDana Wu,dana@example.com\nUnassigned,dana@example.com\n")
    j = r.json()
    assert j["emails"] == {"dana wu": "dana@example.com"}
    assert any("Unassigned" in p for p in j["problems"])


def test_manager_named_unassigned_does_not_collide(fake):
    data = (HEADER + "Ann Lee,ann@x.com,Plumber,Unassigned,New candidate,2026-11-01,\n"
                     "Ben Ode,ben@x.com,Plumber,,New candidate,2026-11-02,\n").encode()
    run = client.post("/api/run", params={"filename": "u.csv", "as_of": "2026-12-01"}, content=data).json()
    ids = {m["id"]: m for m in run["managers"]}
    assert set(ids) == {"m-unassigned", "unassigned"}
    assert ids["unassigned"]["unassigned"] is True and ids["m-unassigned"]["unassigned"] is False
    r = send(body(data=data, mode="all", confirmed=True, confirm_count=2, recipients=[
        {"list_id": "m-unassigned", "to": "boss@example.com"}, {"list_id": "unassigned", "to": "office@example.com"}]))
    assert r.status_code == 200
    by_to = {m.to: m for m in fake.messages}
    assert "Ann Lee" in by_to["boss@example.com"].text and "Ben Ode" not in by_to["boss@example.com"].text
    assert "Ben Ode" in by_to["office@example.com"].text and "Ann Lee" not in by_to["office@example.com"].text
    assert by_to["office@example.com"].text.startswith("Hi there,")
    assert [x["list_id"] for x in r.json()["results"]] == ["m-unassigned", "unassigned"]


def test_list_ids_are_stable_across_runs():
    a = client.post("/api/run", params={"filename": "s.csv", "as_of": "2026-12-01"}, content=SAMPLE.read_bytes()).json()
    b = client.post("/api/run", params={"filename": "s.csv", "as_of": "2026-12-01"}, content=SAMPLE.read_bytes()).json()
    assert [m["id"] for m in a["managers"]] == [m["id"] for m in b["managers"]] == ["m-dana-wu", "m-mike-torres", "unassigned"]


# --- double submit -----------------------------------------------------------------------

def test_double_submit_sends_once(fake):
    b = body()
    first, second = send(b), send(b)
    assert len(fake.messages) == 1
    assert first.json()["results"] == second.json()["results"]
    assert second.json()["duplicate"] is True


def test_concurrent_double_click_sends_once():
    gate = threading.Event()

    class SlowMailer(FakeMailer):
        def send(self, msg):
            gate.wait(2)
            super().send(msg)

    slow = SlowMailer()
    app.dependency_overrides[get_mailer] = lambda: slow
    b = body()
    out = []
    threads = [threading.Thread(target=lambda: out.append(send(b))) for _ in range(2)]
    for t in threads:
        t.start()
    for _ in range(50):
        if any(r.status_code == 409 for r in out):
            break
        threading.Event().wait(0.02)
    gate.set()
    for t in threads:
        t.join()
    assert len(slow.messages) == 1
    assert sorted(r.status_code for r in out) == [200, 409]


# --- failures are never reported as sent ------------------------------------------------------

def test_mailer_error_not_reported_as_sent():
    app.dependency_overrides[get_mailer] = lambda: FakeMailer(fail=MailerError("The mail server refused the login."))
    r = send(body())
    assert r.status_code == 502
    (res,) = r.json()["results"]
    assert res["status"] == "error" and res["message"] == "The mail server refused the login."
    assert res["sent_at"] is None and "sent" not in res["status"]


def test_retry_after_failure_with_new_key_works(fake):
    app.dependency_overrides[get_mailer] = lambda: FakeMailer(fail=MailerError("down"))
    b = body()
    assert send(b).status_code == 502
    app.dependency_overrides[get_mailer] = lambda: fake
    assert send(dict(b, idempotency_key=str(uuid.uuid4()))).status_code == 200 and len(fake.messages) == 1


@pytest.fixture
def smtp_env(monkeypatch):
    monkeypatch.setenv("EMAIL_ENABLED", "true")
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_USER", "mailer-user@example.com")
    monkeypatch.setenv("SMTP_PASSWORD", SECRET)
    monkeypatch.setenv("SMTP_FROM", "hiring@example.com")


class FakeSMTP:
    """Stands in for smtplib.SMTP; never opens a socket."""
    fail_on = "login"
    sent = []

    def __init__(self, host, port, timeout=None):
        self.host = host

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def ehlo(self):
        pass

    def has_extn(self, name):
        return True

    def starttls(self, context=None):
        pass

    def login(self, user, password):
        if self.fail_on == "login":
            raise smtplib.SMTPAuthenticationError(535, f"bad credentials for {user} / {password}".encode())

    def send_message(self, msg):
        if self.fail_on == "send":
            raise smtplib.SMTPServerDisconnected("Connection unexpectedly closed")
        FakeSMTP.sent.append(msg)


def test_starttls_required_before_login(smtp_env, monkeypatch):
    calls = []

    class NoTLS(FakeSMTP):
        def has_extn(self, name):
            return False

        def login(self, user, password):
            calls.append("login")

        def send_message(self, msg):
            calls.append("send")

    monkeypatch.setattr(smtplib, "SMTP", NoTLS)
    r = send(body())
    assert r.status_code == 502
    (res,) = r.json()["results"]
    assert res["status"] == "error" and "STARTTLS" in res["message"] and res["sent_at"] is None
    assert calls == []                                    # the password was never sent


@pytest.mark.parametrize("fail_on,phrase", [("login", "refused the login"), ("send", "connection")])
def test_smtp_failure_clear_error_no_credentials(smtp_env, monkeypatch, caplog, fail_on, phrase):
    monkeypatch.setattr(FakeSMTP, "fail_on", fail_on)
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    with caplog.at_level(logging.DEBUG):
        r = send(body())
    assert r.status_code == 502
    (res,) = r.json()["results"]
    assert res["status"] == "error" and phrase in res["message"].lower() and res["sent_at"] is None
    logged = "\n".join(rec.getMessage() for rec in caplog.records)
    for secret in (SECRET, "mailer-user@example.com"):
        assert secret not in r.text and secret not in logged


def test_smtp_success_through_fake_server(smtp_env, monkeypatch):
    FakeSMTP.sent = []
    monkeypatch.setattr(FakeSMTP, "fail_on", None)
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    r = send(body())
    assert r.status_code == 200 and r.json()["dry_run"] is False
    (res,) = r.json()["results"]
    assert res["status"] == "sent"
    (msg,) = FakeSMTP.sent
    assert msg["To"] == "dana@example.com" and msg["From"] == "hiring@example.com"
    assert msg["Subject"] == "12 candidates need follow-up this week (Dana Wu)"
    assert msg.get_body(("html",)) is not None and msg.get_body(("plain",)) is not None


def test_email_enabled_but_not_configured(monkeypatch, caplog):
    monkeypatch.setenv("EMAIL_ENABLED", "true")
    monkeypatch.setenv("SMTP_PASSWORD", SECRET)
    with caplog.at_level(logging.DEBUG):
        r = send(body())
    assert r.status_code == 503 and "SMTP_HOST" in r.json()["error"]
    assert SECRET not in r.text and SECRET not in caplog.text


def test_status_endpoint_hides_settings(smtp_env):
    j = client.get("/api/email/status").json()
    assert j["enabled"] is True
    text = str(j)
    for s in (SECRET, "mailer-user@example.com", "smtp.example.com"):
        assert s not in text


def test_smtp_mailer_repr_hides_password():
    m = SmtpMailer("h", 587, "u", SECRET, "f@x.com")
    assert SECRET not in repr(m) and SECRET not in str(m)


# --- the page ------------------------------------------------------------------------------

def test_page_has_email_controls():
    page = client.get("/").text
    for text in ("Email this list", "Preview email", "Send test to me", "I have checked this email",
                 "Send all", "managers.csv"):
        assert text in page, text


def test_managers_csv_oversized_cell_is_a_clear_400():
    from stuck_tool.loader import MAX_FIELD_CHARS
    r = client.post("/api/managers", content=b"name,email\nDana Wu," + b"d" * (MAX_FIELD_CHARS + 1) + b"\n")
    assert r.status_code == 400 and "longer than" in r.json()["error"] and "ddddddddd" not in r.text


def test_managers_csv_utf16_over_http():
    r = client.post("/api/managers", content="name,email\nDana Wu,dana@example.com\n".encode("utf-16"))
    assert r.status_code == 200 and r.json()["emails"] == {"dana wu": "dana@example.com"}
