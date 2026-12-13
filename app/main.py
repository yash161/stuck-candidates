"""Web page for the stuck-candidates tool. A thin layer over stuck_tool.

    uvicorn app.main:app       then open http://127.0.0.1:8000

Privacy: the upload is the raw request body, read into memory in chunks and
capped at 4 MB. (A multipart form would make Starlette spool files over 1 MB to
a temporary file on disk.) Nothing is written to disk, nothing is kept after
the response, and logs hold counts only, never file contents.

Email ("Email this list") is optional. Nothing is sent unless EMAIL_ENABLED=true;
otherwise a DryRunMailer records the message and the reply says nothing was sent.
SMTP settings come from environment variables only and never appear in a reply or a log.
Safety settings (environment): SEND_ACCESS_CODE, ALLOWED_EMAIL_DOMAINS (comma list),
EMAIL_MAX_RECIPIENTS (default 10).
"""
import base64
import binascii
import hmac
import json
import logging
import os
import threading
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Optional, Union

from fastapi import Depends, FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, ValidationError

from stuck_tool.config import Settings, parse_settings  # noqa: F401  (re-exported)
from stuck_tool.loader import LoaderError, utf16_encoding
from stuck_tool.pipeline import run_bytes
from stuck_tool.emails import (ManagersFileError, allowed_domain, build_manager_email, is_valid_email,
                               parse_managers_csv)
from stuck_tool.mailer import DryRunMailer, MailerError, email_enabled, mailer_from_env
from stuck_tool.report import UNASSIGNED, Report, build_report, report_to_json

MAX_BYTES = 4 * 1024 * 1024
PAGE = Path(__file__).resolve().parent / "static" / "index.html"
log = logging.getLogger("stuck_app")

app = FastAPI(title="Stuck candidates", docs_url=None, redoc_url=None, openapi_url=None)

TOO_LARGE = "This file is larger than 4 MB. Please export a shorter date range or split the file, then try again."
EXCEL = ("This looks like an Excel file, not a CSV. In Excel choose File > Save As > CSV, "
         "or export the CSV from Discovered, then upload that.")


def error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


def not_csv_reason(filename: str, data: bytes) -> Optional[str]:
    """Plain-English reason the upload isn't a CSV, or None if it looks like one."""
    name = filename.strip().lower()
    head = data[:4096]
    if head.startswith(b"PK\x03\x04") or head.startswith(b"\xd0\xcf\x11\xe0") or name.endswith((".xlsx", ".xls")):
        return EXCEL
    shown = filename.strip() or "This file"
    if name and not name.endswith((".csv", ".txt")):
        return f'"{shown}" is not a CSV file. Please upload the .csv export from Discovered.'
    control = sum(1 for b in head if b < 32 and b not in (9, 10, 13))
    if head and control / len(head) > 0.01 and utf16_encoding(data) is None:   # UTF-16 text is full of zero bytes
        return f'"{shown}" is not a CSV file: it contains binary data. Please upload the .csv export from Discovered.'
    return None


@app.get("/", response_class=HTMLResponse)
def page() -> HTMLResponse:
    return HTMLResponse(PAGE.read_text(encoding="utf-8"))


@app.post("/api/run")
async def run(request: Request, filename: str = "", as_of: Optional[str] = None,
              assessment_days: Optional[str] = None, interview_days: Optional[str] = None,
              stale_days: Optional[str] = None):
    try:
        settings = parse_settings(as_of, assessment_days, interview_days, stale_days)
    except ValueError as e:
        return error(400, str(e))

    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_BYTES:
        return error(413, TOO_LARGE)
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_BYTES:
            return error(413, TOO_LARGE)
    data = bytes(data)

    reason = not_csv_reason(filename, data)
    if reason:
        log.info("rejected upload: not a CSV (%d bytes)", len(data))
        return error(415, reason)

    try:
        result = run_bytes(data, settings)
        report = build_report(result, source_name=filename.strip())
    except LoaderError as e:
        log.info("rejected upload: unusable file (%d bytes)", len(data))
        return error(400, str(e))
    except Exception as e:  # never echo or log contents; type name only
        log.error("run failed: %s", type(e).__name__)
        return error(500, "Something went wrong reading this file. Nothing was saved. "
                          "Please check it is the Discovered CSV export and try again.")
    log.info("run ok: %d rows read, %d lists", result.summary.rows_read, len(report.managers))
    return report_to_json(report)


# --- Email this list -----------------------------------------------------------------------

MAX_SEND_BODY = 6 * 1024 * 1024          # 4 MB file as base64, plus the rest of the form
DEFAULT_MAX_RECIPIENTS = 10
SENT_KEYS: Dict[str, Optional[dict]] = {}  # idempotency key -> response (None while sending)
_KEYS_LOCK = threading.Lock()
_KEEP_KEYS = 1000
BAD_REQUEST = "The request was not understood. Please reload the page and try again."
DRY_RUN_MESSAGE = ("Dry run: nothing was sent. Email is off; to send for real, the person running "
                   "the tool sets EMAIL_ENABLED=true and the SMTP settings.")


class Misconfigured:
    """Stands in for a mailer when EMAIL_ENABLED=true but the SMTP settings are incomplete."""
    def __init__(self, message: str) -> None:
        self.message = message


def get_mailer():
    try:
        return mailer_from_env(os.environ)
    except MailerError as e:
        return Misconfigured(str(e))


class Recipient(BaseModel):
    model_config = ConfigDict(extra="ignore")
    list_id: str          # ManagerList.list_id: "unassigned" or "m-<slug>"; never a display name
    to: str = ""


class SendRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    csv_base64: str
    filename: str = ""
    as_of: Optional[str] = None
    assessment_days: Optional[Union[int, str]] = None
    interview_days: Optional[Union[int, str]] = None
    stale_days: Optional[Union[int, str]] = None
    sender_name: str = ""
    mode: str = "preview"
    recipients: List[Recipient]
    idempotency_key: Optional[str] = None
    confirmed: bool = False
    confirm_count: Optional[int] = None


class Refused(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status, self.message = status, message


def _max_recipients() -> int:
    text = os.environ.get("EMAIL_MAX_RECIPIENTS", "").strip()
    return int(text) if text.isdigit() and int(text) > 0 else DEFAULT_MAX_RECIPIENTS


def _allowed_domains() -> List[str]:
    return [d.strip().lower() for d in os.environ.get("ALLOWED_EMAIL_DOMAINS", "").split(",") if d.strip()]


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


async def _read_request(request: Request) -> SendRequest:
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_SEND_BODY:
            raise Refused(413, TOO_LARGE)
    try:
        return SendRequest.model_validate(json.loads(bytes(data)))
    except (ValueError, ValidationError):          # never echo the input back
        raise Refused(400, BAD_REQUEST) from None


def _report_for(req: SendRequest) -> Report:
    as_text = lambda v: None if v is None else str(v)  # noqa: E731
    try:
        settings = parse_settings(req.as_of, as_text(req.assessment_days), as_text(req.interview_days),
                                  as_text(req.stale_days))
    except ValueError as e:
        raise Refused(400, str(e)) from None
    try:
        data = base64.b64decode(req.csv_base64, validate=True)
    except (binascii.Error, ValueError):
        raise Refused(400, BAD_REQUEST) from None
    if len(data) > MAX_BYTES:
        raise Refused(413, TOO_LARGE)
    reason = not_csv_reason(req.filename, data)
    if reason:
        raise Refused(415, reason)
    try:
        return build_report(run_bytes(data, settings), source_name=req.filename.strip())
    except LoaderError as e:
        raise Refused(400, str(e)) from None
    except Exception as e:
        log.error("email run failed: %s", type(e).__name__)
        raise Refused(500, "Something went wrong reading this file. Nothing was sent.") from None


def _lists_for(report: Report, recipients: List[Recipient]):
    by_id = {m.list_id: m for m in report.managers}
    out = []
    for r in recipients:
        m = by_id.get(r.list_id.strip())
        if m is None:
            raise Refused(400, "That list is not in this file any more. Run the tool again. Nothing was sent.")
        out.append(m)
    return out


def _check_addresses(recipients: List[Recipient], lists, allow_blank: bool = False) -> None:
    domains = _allowed_domains()
    for r, m in zip(recipients, lists):
        to = r.to.strip()
        if allow_blank and not to:
            continue
        if not is_valid_email(to):
            raise Refused(400, f"Please enter one valid email address for {m.name}.")
        if not allowed_domain(to, domains):
            raise Refused(400, f"{to} is not at an allowed domain. Allowed: {', '.join(domains)}.")


@app.get("/api/email/status")
def email_status():
    return {"enabled": email_enabled(os.environ),
            "access_code_required": bool(os.environ.get("SEND_ACCESS_CODE", "")),
            "max_recipients": _max_recipients(),
            "allowed_domains": _allowed_domains()}


@app.post("/api/managers")
async def managers(request: Request):
    data = await request.body()
    if len(data) > 1024 * 1024:
        return error(413, "managers.csv is larger than 1 MB. It only needs a name and an email column.")
    try:
        emails, problems = parse_managers_csv(data)
    except ManagersFileError as e:
        log.info("managers.csv rejected")
        return error(400, str(e))
    log.info("managers.csv: %d addresses, %d problems", len(emails), len(problems))
    return {"emails": emails, "problems": problems}


@app.post("/api/email/preview")
async def email_preview(request: Request):
    try:
        req = await _read_request(request)
        report = await run_in_threadpool(_report_for, req)
        lists = _lists_for(report, req.recipients)
        _check_addresses(req.recipients, lists, allow_blank=True)
    except Refused as e:
        return error(e.status, e.message)
    emails = []
    for r, m in zip(req.recipients, lists):
        msg = build_manager_email(m, report.as_of, r.to.strip(), req.sender_name, test=req.mode == "test")
        if msg is None:
            emails.append({"list_id": m.list_id, "manager": m.name, "to": r.to.strip(), "skipped": True,
                           "message": "Nothing is stuck on this list, so no email will be sent."})
        else:
            emails.append({"list_id": m.list_id, "manager": m.name, "to": msg.to, "subject": msg.subject, "text": msg.text,
                           "html": msg.html, "skipped": False})
    return {"emails": emails}


def _deliver(mailer, report: Report, req: SendRequest, lists) -> dict:
    dry = isinstance(mailer, DryRunMailer)
    results = []
    for r, m in zip(req.recipients, lists):
        to = r.to.strip()
        msg = build_manager_email(m, report.as_of, to, req.sender_name, test=req.mode == "test")
        res = {"list_id": m.list_id, "manager": m.name, "to": to, "status": "", "message": "", "sent_at": None}
        if msg is None:
            res.update(status="skipped", message="Nothing is stuck on this list, so no email was sent.")
        else:
            try:
                mailer.send(msg)
            except MailerError as e:
                res.update(status="error", message=str(e))
            except Exception as e:   # unknown failure: never claim it was sent, never show internals
                log.error("send failed: %s", type(e).__name__)
                res.update(status="error", message="The email could not be sent (unexpected error). "
                                                   "It was not sent.")
            else:
                if dry:
                    res.update(status="dry_run", message=DRY_RUN_MESSAGE)
                else:
                    res.update(status="sent", message="Sent.", sent_at=datetime.now().strftime("%H:%M"))
        results.append(res)
    return {"mode": req.mode, "dry_run": dry, "duplicate": False, "results": results}


@app.post("/api/send")
async def send(request: Request, mailer=Depends(get_mailer)):
    code = os.environ.get("SEND_ACCESS_CODE", "")
    if code and not hmac.compare_digest(request.headers.get("x-access-code", "").encode(), code.encode()):
        return error(403, "The access code is missing or wrong. Nothing was sent.")
    try:
        req = await _read_request(request)
        if req.mode not in ("test", "manager", "all"):
            raise Refused(400, BAD_REQUEST)
        key = (req.idempotency_key or "").strip()
        if not key or len(key) > 100:
            raise Refused(400, BAD_REQUEST)
        if not req.recipients:
            raise Refused(400, "Enter an email address first.")
        limit = _max_recipients()
        if len(req.recipients) > limit:
            raise Refused(400, f"You can send to at most {limit} recipients at once. Nothing was sent.")
        if req.mode in ("test", "manager") and len(req.recipients) != 1:
            raise Refused(400, BAD_REQUEST)
        if req.mode in ("test", "manager") and not req.confirmed:   # every send path needs a confirmation
            raise Refused(400, 'Tick "I have checked this email" before sending. Nothing was sent.')
        if req.mode == "all" and (not req.confirmed or req.confirm_count != len(req.recipients)):
            raise Refused(400, f"Send all was not confirmed for {_plural(len(req.recipients), 'recipient')}. "
                               "Nothing was sent.")
        if isinstance(mailer, Misconfigured):
            raise Refused(503, mailer.message + " Nothing was sent.")
        report = await run_in_threadpool(_report_for, req)
        lists = _lists_for(report, req.recipients)
        _check_addresses(req.recipients, lists)
    except Refused as e:
        log.info("send refused (%d)", e.status)
        return error(e.status, e.message)

    with _KEYS_LOCK:
        if key in SENT_KEYS:
            done = SENT_KEYS[key]
            if done is None:
                return error(409, "This email is already being sent. Please wait.")
            return JSONResponse(dict(done, duplicate=True), status_code=_send_status(done))
        SENT_KEYS[key] = None
        while len(SENT_KEYS) > _KEEP_KEYS:
            SENT_KEYS.pop(next(iter(SENT_KEYS)))
    try:
        out = await run_in_threadpool(_deliver, mailer, report, req, lists)
    except BaseException:
        with _KEYS_LOCK:
            SENT_KEYS.pop(key, None)
        raise
    with _KEYS_LOCK:
        SENT_KEYS[key] = out
    counts = {s: sum(r["status"] == s for r in out["results"]) for s in ("sent", "dry_run", "skipped", "error")}
    log.info("send %s: %d sent, %d dry run, %d skipped, %d errors", req.mode, counts["sent"],
             counts["dry_run"], counts["skipped"], counts["error"])
    return JSONResponse(out, status_code=_send_status(out))


def _send_status(out: dict) -> int:
    return 502 if any(r["status"] == "error" for r in out["results"]) else 200
