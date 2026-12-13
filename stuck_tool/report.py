"""Turn a pipeline result into the lists people read (DESIGN.md section 2, PLAN.md output).

- One HTML block per hiring manager (plus Unassigned), inline styles only, so it
  pastes cleanly into an email. Stuck candidates first, then "Check these":
  no usable date, and conflicting duplicates with both rows.
- index.html: summary, reconciliation, file notes, data-quality report and the
  duplicates with both rows in full.
- Every value from the CSV goes through esc(). File names come from safe_filename().
- Candidates with no hiring manager stay on the Unassigned list.
Nothing here sends anything.
"""
import html
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional, Set

from stuck_tool.dates import format_date
from stuck_tool.dedupe import NAME_ONLY, conflicts_by_kept_row
from stuck_tool.models import (Bucket, CandidateRow, ClassifiedRow, DuplicateRecord, FileNote, Flag, Status,
                               Summary)
from stuck_tool.pipeline import RunResult

UNASSIGNED = "Unassigned"
UNASSIGNED_ID = "unassigned"   # list id of the no-manager list; named lists are "m-<slug>", so never equal

# Inline styles (email clients drop <style> blocks).
WRAP = "overflow-wrap:anywhere;word-break:break-word"   # long names and emails wrap instead of widening the page
FONT = f"font-family:Arial,Helvetica,sans-serif;font-size:14px;color:#222;line-height:1.4;{WRAP}"
H2 = "font-size:18px;margin:0 0 6px 0"
H3 = "font-size:16px;margin:20px 0 6px 0"
P = "margin:0 0 10px 0"
TABLE = "border-collapse:collapse;width:100%;margin:0 0 12px 0"
TH = "text-align:left;border:1px solid #ccc;background:#f3f3f3;padding:6px 8px;vertical-align:top"
TD = f"border:1px solid #ccc;padding:6px 8px;vertical-align:top;{WRAP}"
MUTED = "color:#555;font-size:13px"
WARN = "color:#a00;font-weight:bold"


def esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _days(n: int) -> str:
    return f"{n} day" if n == 1 else f"{n} days"


def num(n: int) -> str:
    """A count as a person reads it: 13927 -> "13,927"."""
    return f"{n:,}"


def _plural(n: int, word: str) -> str:
    return f"{num(n)} {word}" if n == 1 else f"{num(n)} {word}s"


# --- file names -------------------------------------------------------------------

def safe_filename(name: str, taken: Set[str]) -> str:
    """ASCII letters, digits and dashes only, so a name can never leave the output folder."""
    ascii_name = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")[:60].strip("-") or "manager"
    if slug == "index":
        slug = "index-manager"
    base, n = slug, 2
    while slug in taken:
        slug, n = f"{base}-{n}", n + 1
    taken.add(slug)
    return slug + ".html"


# --- data structures -----------------------------------------------------------------

@dataclass
class ConflictEntry:
    kept: ClassifiedRow
    replaced: List[DuplicateRecord]
    notes: List[str] = field(default_factory=list)   # extra plain sentences: name-only, different managers


def conflict_text(e: ConflictEntry) -> str:
    """One plain-English line for Check these (the email uses it too)."""
    clash = next((d for d in e.replaced if d.conflicting), None)
    if clash is not None:
        base = "Appears twice in the export with different details. " + clash.reason.split(" disagree. ", 1)[-1]
        base = base.replace(" " + NAME_ONLY, "")
    else:
        base = f"Appears twice in the export. Kept row {e.kept.row.row_number}."
    return " ".join([base] + e.notes)


@dataclass
class ManagerList:
    name: str
    filename: str
    list_id: str = ""   # stable: "unassigned" for no hiring manager, "m-<slug>" for a named manager
    stuck: List[ClassifiedRow] = field(default_factory=list)
    unknown_age: List[ClassifiedRow] = field(default_factory=list)
    conflicts: List[ConflictEntry] = field(default_factory=list)
    html: str = ""
    is_unassigned: bool = False
    also_applied: Dict[int, List[str]] = field(default_factory=dict)  # row number -> other jobs

    @property
    def check_count(self) -> int:
        return len(self.unknown_age) + len(self.conflicts)


@dataclass
class DataQualityLine:
    row: int
    candidate: str
    message: str


@dataclass
class Report:
    source_name: str
    as_of: date
    settings: dict
    summary: Summary
    sentence: str
    managers: List[ManagerList]
    file_notes: List[FileNote]
    lines: List[DataQualityLine]
    duplicates: List[DuplicateRecord]
    index_html: str = ""


# --- building ------------------------------------------------------------------------

def _who(row: CandidateRow) -> str:
    return row.candidate_name or row.email or "(unnamed)"


def _person_key(row: CandidateRow) -> Optional[str]:
    return row.email or (row.candidate_name.casefold() if row.candidate_name else None)


def reconciliation_sentence(s: Summary) -> str:
    c = s.counts
    n = lambda b: num(c.get(b, 0))  # noqa: E731
    parts = (f"{n(Bucket.STUCK)} stuck + {n(Bucket.NOT_STUCK)} not stuck + "
             f"{n(Bucket.UNKNOWN_AGE)} unknown age + {n(Bucket.UNCLASSIFIED)} unclassified + "
             f"{n(Bucket.DUPLICATE_REMOVED)} duplicates removed = {num(s.bucket_total)}")
    if s.reconciles:
        return f"All {num(s.rows_read)} rows are accounted for: {parts}."
    return (f"Warning: the totals do not add up. {num(s.rows_read)} rows were read but {parts}. "
            "Please report this.")


def _flag_message(flag: Flag, row: CandidateRow, as_of: date, listed: bool = True) -> Optional[str]:
    """One data-quality note. `listed`: the row is shown on a manager's list
    (stuck, Check these, or a duplicate to check), so the note may say where."""
    raw = row.date_raw
    if flag is Flag.BLANK_DATE:
        if row.status is Status.REJECTED:
            return "Status date is blank. Not needed: rejected candidates are never stuck."
        return "Status date is blank. Can't tell how long they've waited."
    if flag is Flag.UNREADABLE_DATE:
        return f'Status date "{raw}" could not be read.'
    if flag is Flag.FUTURE_DATE:
        return f"Status date {format_date(row.status_date)} is after the as-of date {format_date(as_of)}."
    if flag is Flag.AMBIGUOUS_DATE:
        d = row.status_date
        other = date(d.year, d.day, d.month)
        return (f'Date "{raw}" could be {format_date(d)} or {format_date(other)}. '
                f"Read as {format_date(d)} (month first).")
    if flag is Flag.DAY_FIRST_DATE:
        return f'Date "{raw}" only makes sense day first. Read as {format_date(row.status_date)}.'
    if flag is Flag.BLANK_STATUS:
        return "Status is blank. Not classified."
    if flag is Flag.UNKNOWN_STATUS:
        return f'Status "{row.status_raw}" is not one the tool knows. Not classified.'
    if flag is Flag.NO_HIRING_MANAGER:
        return "No hiring manager. Listed under Unassigned." if listed else "No hiring manager."
    if flag is Flag.NO_IDENTITY:
        return 'No name and no email. Listed as "(unnamed)". Duplicate check skipped.'
    if flag is Flag.BAD_SCORE:
        return f'Assessment score "{row.score_raw}" is not a number. Left blank.'
    if flag is Flag.WRONG_CELL_COUNT:
        return ("Row has a different number of cells than the header. "
                "Missing cells were treated as blank; extra cells were ignored.")
    if flag is Flag.BLANK_ROW:
        return "Row is empty."
    return None  # duplicate flags: the duplicates section; broken quotes: one note about the file


def build_report(result: RunResult, source_name: str = "") -> Report:
    as_of = result.settings.as_of
    by_row: Dict[int, ClassifiedRow] = {c.row.row_number: c for c in result.classified}

    # Other jobs per person, among the applications that were kept.
    jobs: Dict[str, Set[str]] = {}
    for r in result.kept:
        key = _person_key(r)
        if key and r.job_title:
            jobs.setdefault(key, set()).add(r.job_title)

    def also_applied(r: CandidateRow) -> List[str]:
        key = _person_key(r)
        return sorted(jobs.get(key, set()) - {r.job_title}) if key else []

    # Group by hiring manager, merging spellings that differ only by case.
    groups: Dict[Optional[str], ManagerList] = {}
    display: Dict[Optional[str], str] = {}
    for c in result.classified:
        mgr = c.row.hiring_manager
        key = mgr.casefold() if mgr else None
        display.setdefault(key, mgr or UNASSIGNED)
        groups.setdefault(key, ManagerList(name=display[key], filename=""))
        if c.bucket is Bucket.STUCK:
            groups[key].stuck.append(c)
        elif c.bucket is Bucket.UNKNOWN_AGE:
            groups[key].unknown_age.append(c)
    def key_of(mgr: Optional[str]) -> Optional[str]:
        return mgr.casefold() if mgr else None

    for kept_no, records in sorted(conflicts_by_kept_row(result.duplicates).items()):
        kept = by_row[kept_no]
        home = key_of(kept.row.hiring_manager)
        notes = [NAME_ONLY] if any(d.name_only for d in records) else []
        others = [d for d in records if key_of(d.removed.hiring_manager) != home]
        if others:
            said = "; ".join(f"row {d.removed.row_number} says {d.removed.hiring_manager or 'no hiring manager'}"
                             for d in others)
            notes.append(f"The rows name different hiring managers: row {kept_no} (kept) says "
                         f"{kept.row.hiring_manager or 'no hiring manager'}; {said}. "
                         "It is shown on both managers' lists.")
        targets = [home] + [k for k in dict.fromkeys(key_of(d.removed.hiring_manager) for d in others)]
        for k in targets:
            if k not in groups:
                mgr = next(d.removed.hiring_manager for d in others if key_of(d.removed.hiring_manager) == k)
                display.setdefault(k, mgr or UNASSIGNED)
                groups[k] = ManagerList(name=display[k], filename="")
            groups[k].conflicts.append(ConflictEntry(kept, records, list(notes)))

    ordered = sorted((k for k in groups if k is not None), key=lambda k: display[k].casefold())
    notes = list(result.loaded.notes)
    un = groups.get(None)
    if un and (un.stuck or un.unknown_age or un.conflicts):   # no empty Unassigned tab
        ordered.append(None)
    taken: Set[str] = {"index"}
    managers = []
    for k in ordered:
        m = groups[k]
        m.filename = safe_filename(m.name, taken)
        m.is_unassigned = k is None
        m.list_id = UNASSIGNED_ID if k is None else "m-" + m.filename[:-len(".html")]
        on_list = m.stuck + m.unknown_age + [e.kept for e in m.conflicts]
        m.also_applied = {c.row.row_number: also_applied(c.row) for c in on_list}
        m.stuck.sort(key=lambda c: (-c.days_stuck, _who(c.row).casefold(), c.row.row_number))
        m.unknown_age.sort(key=lambda c: c.row.row_number)
        m.html = _manager_html(m, as_of, unassigned=k is None, also_applied=also_applied)
        managers.append(m)

    listed = {e.kept.row.row_number for m in managers for e in m.conflicts}
    lines: List[DataQualityLine] = []
    for c in result.classified:
        on_list = c.bucket in (Bucket.STUCK, Bucket.UNKNOWN_AGE) or c.row.row_number in listed
        for f in c.all_flags:
            msg = _flag_message(f, c.row, as_of, listed=on_list)
            if msg:
                lines.append(DataQualityLine(c.row.row_number, _who(c.row), msg))
    for d in result.duplicates:
        for f in d.removed.flags:
            msg = _flag_message(f, d.removed, as_of, listed=False)
            if msg:
                lines.append(DataQualityLine(d.removed.row_number, _who(d.removed),
                                             msg + " (duplicate row, removed)"))
    lines.sort(key=lambda l: l.row)

    s = result.settings
    report = Report(
        source_name=source_name, as_of=as_of,
        settings={"assessment_days": s.assessment_days, "interview_days": s.interview_days,
                  "stale_days": s.stale_days},
        summary=result.summary, sentence=reconciliation_sentence(result.summary),
        managers=managers, file_notes=notes, lines=lines,
        duplicates=list(result.duplicates),
    )
    report.index_html = _index_html(report)
    return report


# --- HTML ------------------------------------------------------------------------------

def _person_cell(r: CandidateRow, also: List[str]) -> str:
    out = f"<strong>{esc(_who(r))}</strong>"
    if r.email and r.candidate_name:
        out += f'<br><span style="{MUTED}">{esc(r.email)}</span>'
    if also:
        out += f'<br><span style="{MUTED}">Also applied for: {esc(", ".join(also))}.</span>'
    return out


def _table(headers: List[str], rows: List[List[str]]) -> str:
    """rows hold already-escaped HTML."""
    head = "".join(f'<th style="{TH}">{esc(h)}</th>' for h in headers)
    body = "".join("<tr>" + "".join(f'<td style="{TD}">{cell}</td>' for cell in r) + "</tr>" for r in rows)
    return f'<table style="{TABLE}"><tr>{head}</tr>{body}</table>'


def _row_cells(r: CandidateRow) -> List[str]:
    score = r.score_raw if r.score_raw is not None else ""
    return [esc(r.row_number), esc(r.candidate_name), esc(r.email), esc(r.job_title),
            esc(r.hiring_manager or UNASSIGNED), esc(r.status_raw), esc(r.date_raw), esc(score)]


ROW_HEADERS = ["Row", "Name", "Email", "Job", "Hiring manager", "Status", "Status date", "Score"]


def _manager_html(m: ManagerList, as_of: date, unassigned: bool, also_applied) -> str:
    title = "Candidates with no hiring manager" if unassigned else f"Stuck candidates: {m.name}"
    parts = [f'<div style="{FONT}">', f'<h2 style="{H2}">{esc(title)}</h2>']
    if unassigned:
        parts.append(f'<p style="{P}">These candidates have no hiring manager in the export. '
                     "Please assign them in Discovered, or send this list to whoever is hiring.</p>")
    if m.stuck:
        parts.append(f'<p style="{P}">As of {esc(format_date(as_of))}, '
                     f"{esc(_plural(len(m.stuck), 'candidate'))} {'needs' if len(m.stuck) == 1 else 'need'} a next step. "
                     "Longest waiting first.</p>")
        parts.append(_table(
            ["Candidate", "Job", "Status", "Days stuck", "Why", "Next step"],
            [[_person_cell(c.row, also_applied(c.row)), esc(c.row.job_title),
              esc(c.row.status_raw), esc(c.days_stuck), esc(c.reason), esc(c.next_action)] for c in m.stuck]))
    else:
        parts.append(f'<p style="{P}">As of {esc(format_date(as_of))}, nobody on this list is stuck.</p>')

    if m.check_count:
        parts.append(f'<h3 style="{H3}">Check these ({num(m.check_count)})</h3>')
        parts.append(f'<p style="{P}">These may be stuck, but the export does not give enough to be sure.</p>')
    if m.unknown_age:
        parts.append(_table(
            ["Candidate", "Job", "Status", "What's wrong", "Next step"],
            [[_person_cell(c.row, also_applied(c.row)), esc(c.row.job_title),
              esc(c.row.status_raw), esc(c.reason), esc(c.next_action)] for c in m.unknown_age]))
    for e in m.conflicts:
        k = e.kept.row
        differs = " with different details" if any(d.conflicting for d in e.replaced) else ""
        parts.append(f'<p style="{P}"><strong>{esc(_who(k))}, {esc(k.job_title)}</strong>: this application '
                     f"appears more than once in the export{differs}.</p>")
        rows = [_row_cells(k) + ["Kept"]] + [_row_cells(d.removed) + ["Removed"] for d in e.replaced]
        parts.append(_table(ROW_HEADERS + ["Used?"], rows))
        for d in e.replaced:
            kept_part = d.reason.split(" disagree. ", 1)[-1] if d.conflicting else f"Kept row {k.row_number}."
            kept_part = kept_part.replace(" " + NAME_ONLY, "")
            parts.append(f'<p style="{P}{";" + MUTED}">{esc(kept_part)} Please check which is right in Discovered.</p>')
        for note in e.notes:
            parts.append(f'<p style="{P}{";" + MUTED}">{esc(note)}</p>')
    parts.append("</div>")
    return "".join(parts)


def _index_html(r: Report) -> str:
    c = r.summary.counts
    s = r.settings
    p = [f'<div style="{FONT}">', f'<h2 style="{H2}">Stuck candidates report</h2>',
         f'<p style="{P}">File: {esc(r.source_name or "(upload)")}. As of {esc(format_date(r.as_of))}. '
         f"Stuck when: assessment finished more than {esc(s['assessment_days'])} days ago; "
         f"interview not booked after more than {esc(s['interview_days'])} days; "
         f"any other open status for more than {esc(s['stale_days'])} days.</p>"]
    style = P if r.summary.reconciles else WARN
    p.append(f'<p style="{style}">{esc(r.sentence)}</p>')
    p.append(_table(["What", "Rows"], [
        ["Stuck (on a manager's list)", esc(num(c.get(Bucket.STUCK, 0)))],
        ["Not stuck yet, or rejected", esc(num(c.get(Bucket.NOT_STUCK, 0)))],
        ["Unknown age (no usable date; under Check these)", esc(num(c.get(Bucket.UNKNOWN_AGE, 0)))],
        ["Not classified (blank or unknown status)", esc(num(c.get(Bucket.UNCLASSIFIED, 0)))],
        ["Duplicates removed", esc(num(c.get(Bucket.DUPLICATE_REMOVED, 0)))],
        ["<strong>Rows read</strong>", f"<strong>{esc(num(r.summary.rows_read))}</strong>"],
    ]))
    if r.managers:
        p.append(f'<h3 style="{H3}">Lists</h3>')
        p.append(_table(["Hiring manager", "Stuck", "Check these", "List"], [
            [esc(m.name), esc(num(len(m.stuck))), esc(num(m.check_count)), f'<a href="{esc(m.filename)}">{esc(m.filename)}</a>']
            for m in r.managers]))
    file_notes = r.file_notes
    if file_notes:
        p.append(f'<h3 style="{H3}">About this file</h3><ul>')
        p.extend(f"<li>{esc(n.message)}</li>" for n in file_notes)
        p.append("</ul>")
    p.append(f'<h3 style="{H3}">Data-quality report ({num(len(r.lines))})</h3>')
    if r.lines:
        p.append(_table(["Row", "Candidate", "Note"],
                        [[esc(l.row), esc(l.candidate), esc(l.message)] for l in r.lines]))
    else:
        p.append(f'<p style="{P}">No problems found in the rows.</p>')
    p.append(f'<h3 style="{H3}">Duplicates removed ({num(len(r.duplicates))})</h3>')
    if not r.duplicates:
        p.append(f'<p style="{P}">None.</p>')
    for d in r.duplicates:
        p.append(f'<p style="{P}">{esc(d.reason)}</p>')
        p.append(_table(ROW_HEADERS + ["Used?"], [_row_cells(d.kept) + ["Kept"], _row_cells(d.removed) + ["Removed"]]))
    p.append("</div>")
    return "".join(p)


GENERATOR = '<meta name="generator" content="stuck-candidates">'


def _page(title: str, body: str) -> str:
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">{GENERATOR}<title>{esc(title)}</title></head>'
            f'<body style="margin:24px">{body}</body></html>')


def _ours(path: Path) -> bool:
    try:
        with path.open("rb") as f:
            return GENERATOR.encode() in f.read(400)
    except OSError:
        return False


def write_report(report: Report, out_dir: Path, removed: Optional[List[Path]] = None) -> List[Path]:
    """index.html first, then one page per manager. Only writes inside out_dir.
    Pages this tool wrote on an earlier run that are not part of this report are
    deleted, so a manager who dropped off never keeps a stale list. Any other file
    in the folder is left alone. Deleted paths are appended to `removed`."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    current = {"index.html"} | {m.filename for m in report.managers}
    for old in sorted(out_dir.glob("*.html")):
        if old.name not in current and old.is_file() and _ours(old):
            old.unlink()
            if removed is not None:
                removed.append(old)
    paths = [out_dir / "index.html"]
    paths[0].write_text(_page("Stuck candidates report", report.index_html), encoding="utf-8")
    for m in report.managers:
        path = out_dir / m.filename
        assert path.parent == out_dir
        path.write_text(_page(f"Stuck candidates: {m.name}", m.html), encoding="utf-8")
        paths.append(path)
    return paths


# --- JSON for the web page ---------------------------------------------------------------

def _row_json(r: CandidateRow) -> dict:
    return {"row": r.row_number, "name": r.candidate_name, "email": r.email, "job_title": r.job_title,
            "hiring_manager": r.hiring_manager, "status": r.status_raw, "status_date": r.date_raw,
            "score": r.score_raw}


def report_to_json(r: Report) -> dict:
    return {
        "summary": {
            "source": r.source_name, "as_of": r.as_of.isoformat(), "settings": r.settings,
            "rows_read": r.summary.rows_read,
            "counts": {b.value: r.summary.counts.get(b, 0) for b in Bucket},
            "reconciles": r.summary.reconciles, "sentence": r.sentence,
        },
        "managers": [{"id": m.list_id, "name": m.name, "filename": m.filename, "stuck_count": len(m.stuck),
                      "check_count": m.check_count, "unassigned": m.is_unassigned, "html": m.html}
                     for m in r.managers],
        "data_quality": {
            "file_notes": [{"code": n.code, "message": n.message} for n in r.file_notes],
            "lines": [{"row": l.row, "candidate": l.candidate, "message": l.message} for l in r.lines],
            "duplicates": [{"kept_row": d.kept.row_number, "removed_row": d.removed.row_number,
                            "conflicting": d.conflicting, "reason": d.reason,
                            "kept": _row_json(d.kept), "removed": _row_json(d.removed)} for d in r.duplicates],
        },
    }
