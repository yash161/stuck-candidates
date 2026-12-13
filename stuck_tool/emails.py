"""Build the "Email this list" message for one manager from report data (no sending here).

Templates: templates/manager_email.txt and .html, split into sections by lines
like "=== candidate ===". Every value is HTML-escaped in the HTML version.
The body never contains candidate email addresses or assessment scores.
A list with nothing stuck gets no email (returns None).
"""
import csv
import html
import io
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from stuck_tool.dates import format_date
from stuck_tool.loader import MAX_FIELD_CHARS, decode_text
from stuck_tool.models import ClassifiedRow
from stuck_tool.report import UNASSIGNED, ManagerList, conflict_text

TEMPLATES = Path(__file__).resolve().parent.parent / "templates"
DEFAULT_SENDER = "The hiring team"
_SECTION = re.compile(r"^=== (\w+) ===$", re.M)
_SCORE = re.compile(r" \((?:score [^)]*|no score recorded)\)")
_EMAIL = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@"
    r"(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}$")


@dataclass(frozen=True)
class EmailMessage:
    to: str
    subject: str
    text: str
    html: str


def _sections(name: str) -> Dict[str, str]:
    raw = (TEMPLATES / name).read_text(encoding="utf-8")
    parts = _SECTION.split(raw)
    return {parts[i]: parts[i + 1].strip("\n") for i in range(1, len(parts), 2)}


def _one_line(text: str) -> str:
    return " ".join((text or "").split())


def is_valid_email(addr: str) -> bool:
    if not addr or len(addr) > 254 or _EMAIL.fullmatch(addr) is None:
        return False
    local = addr.rsplit("@", 1)[0]
    return ".." not in addr and not local.startswith(".") and not local.endswith(".")


def allowed_domain(addr: str, domains: Sequence[str]) -> bool:
    if not domains:
        return True
    domain = addr.rsplit("@", 1)[-1].lower()
    return domain in {d.strip().lower() for d in domains if d.strip()}


def _days(n: int) -> str:
    return f"{n} day" if n == 1 else f"{n} days"


def _check_items(m: ManagerList) -> List[Tuple[ClassifiedRow, str]]:
    items = [(c, c.reason) for c in m.unknown_age]
    for e in m.conflicts:
        items.append((e.kept, conflict_text(e)))
    return items


def build_manager_email(m: ManagerList, as_of: date, to: str, sender_name: str = "",
                        test: bool = False) -> Optional[EmailMessage]:
    if not m.stuck:
        return None
    txt, htm = _sections("manager_email.txt"), _sections("manager_email.html")
    esc = lambda v: html.escape("" if v is None else str(v), quote=True)  # noqa: E731
    name = _one_line(m.name)
    first = "there" if m.is_unassigned else (name.split(" ")[0] if name else "there")
    sender = _one_line(sender_name) or DEFAULT_SENDER

    def notes_for(c: ClassifiedRow) -> List[str]:
        out = []
        also = m.also_applied.get(c.row.row_number)
        if also:
            out.append(f"Also applied for: {', '.join(also)}.")
        return out

    cand_txt, cand_htm = [], []
    for n, c in enumerate(m.stuck, start=1):
        values = {"n": n, "candidate_name": c.row.candidate_name or "(unnamed)", "job_title": c.row.job_title or "",
                  "reason": _SCORE.sub("", c.reason), "waiting": _days(c.days_stuck), "next_action": c.next_action}
        notes = notes_for(c)
        cand_txt.append(txt["candidate"].format_map(dict(
            values, notes="".join("\n" + txt["note"].format(note=x) for x in notes))))
        cand_htm.append(htm["candidate"].format_map(dict(
            {k: esc(v) for k, v in values.items()}, notes="".join(htm["note"].format(note=esc(x)) for x in notes))))

    checks = _check_items(m)
    checks_txt = checks_htm = ""
    if checks:
        lines_t, lines_h = [], []
        for c, why in checks:
            v = {"check_name": c.row.candidate_name or "(unnamed)", "job_title": c.row.job_title or "", "check_reason": why}
            lines_t.append(txt["check"].format_map(v))
            lines_h.append(htm["check"].format_map({k: esc(x) for k, x in v.items()}))
        checks_txt = txt["checks"].format(check_items="\n".join(lines_t))
        checks_htm = htm["checks"].format(check_items="\n".join(lines_h))

    one = len(m.stuck) == 1
    common = {"manager_first_name": first, "as_of": format_date(as_of), "count": f"{len(m.stuck):,}",
              "have": "has" if one else "have", "need": "needs" if one else "need",
              "manager_name": name, "sender_name": sender}
    text = txt["body"].format_map(dict(common, candidates="\n\n".join(cand_txt), checks=checks_txt))
    text = re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"
    body_html = htm["body"].format_map(dict({k: esc(v) for k, v in common.items()},
                                            candidates="\n".join(cand_htm), checks=checks_htm))
    subject = txt["subject_one" if len(m.stuck) == 1 else "subject"].format_map(common)
    subject = ("[TEST] " if test else "") + _one_line(subject)
    return EmailMessage(to=to, subject=subject, text=text, html=body_html)


class ManagersFileError(Exception):
    """managers.csv can't be read at all. The message is safe to show and never echoes the file."""


def parse_managers_csv(data: bytes) -> Tuple[Dict[str, str], List[str]]:
    """managers.csv (name,email) -> ({name casefolded: email}, problems). Never maps Unassigned.
    Raises ManagersFileError if a cell is longer than MAX_FIELD_CHARS or the file is unreadable."""
    text, _ = decode_text(data)
    reader = csv.reader(io.StringIO(text))
    rows = []
    try:
        for cells in reader:
            rows.append(cells)
    except csv.Error as e:
        if "field larger" in str(e):
            raise ManagersFileError(f"managers.csv row {len(rows) + 1} has a cell longer than {MAX_FIELD_CHARS:,} "
                                    "characters. It only needs a name column and an email column.") from None
        raise ManagersFileError(f"managers.csv could not be read near row {len(rows) + 1}.") from None
    if not rows:
        return {}, ['managers.csv is empty. It needs a "name" column and an "email" column.']
    header = ["".join(h.lower().replace("_", " ").split()) for h in rows[0]]
    name_i = next((i for i, h in enumerate(header) if h in ("name", "manager", "hiringmanager")), None)
    mail_i = next((i for i, h in enumerate(header) if h in ("email", "emailaddress")), None)
    if name_i is None or mail_i is None:
        return {}, ['managers.csv needs a "name" column and an "email" column.']
    mapping: Dict[str, str] = {}
    problems: List[str] = []
    for n, cells in enumerate(rows[1:], start=2):
        if not any(c.strip() for c in cells):
            continue
        name = cells[name_i].strip() if name_i < len(cells) else ""
        addr = cells[mail_i].strip() if mail_i < len(cells) else ""
        if not name:
            problems.append(f"Row {n}: no name.")
        elif name.casefold() == UNASSIGNED.casefold():
            problems.append(f'Row {n}: "Unassigned" is not a manager. The Unassigned list only goes to an '
                            "address you type.")
        elif not is_valid_email(addr):
            problems.append(f'Row {n}: "{addr}" is not a valid email address for {name}.')
        else:
            mapping[name.casefold()] = addr
    return mapping, problems
