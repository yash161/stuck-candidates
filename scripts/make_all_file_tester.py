#!/usr/bin/env python3
"""Generate ONE large CSV that exercises every business rule, plus the expected answer.

Usage:
    python3 scripts/make_all_file_tester.py [--out data/all_file_tester.csv] [--rows 20000]

Writes three files:
    all_file_tester.csv                the export to upload (UTF-8 with BOM, as Excel saves it)
    all_file_tester_expected.csv       expected bucket, case, days, flags, kept row and list for every row
    all_file_tester_expected.json      expected totals and file-level notes

Expected results are worked out here from DEFINITION.md and DESIGN.md at
--as-of 2026-12-01, with the default limits (3 / 5 / 7 days). This script does
not import the tool, so it is an independent check of it.

What one file can't hold (they need their own header or encoding): an empty file,
a header-only file, a missing Status column, a non-UTF-8 file. Those are in fixtures/.

Standard library only. Runs on Python 3.9.
"""
import argparse
import csv
import io
import json
import re
import sys
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

AS_OF = date(2026, 12, 1)
LIMITS = {"Assessment Completed": (3, "ASSESSMENT_NO_CALL"), "Interview Requested": (5, "INTERVIEW_NOT_BOOKED"),
          "New candidate": (7, "STALE_STATUS"), "Send Assessment": (7, "STALE_STATUS"),
          "Interview Scheduled": (7, "STALE_STATUS"), "Offer Sent": (7, "STALE_STATUS")}
STATUSES = list(LIMITS) + ["Rejected"]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

# Reordered columns, header spelling variants, two unknown columns, and a trailing
# column with no name (every line ends in a comma).
HEADER = ["Status Date", "Candidate Name", "Source", "email", "Job_Title", " HIRING MANAGER ",
          "Status", "Notes", "Assessment Score", ""]
KEYS = ["date", "name", "source", "email", "job", "manager", "status", "notes", "score", "unnamed"]
EMPTY_LINE = object()


def ago(n):
    return (AS_OF - timedelta(days=n)).isoformat()


def slug(text):
    return re.sub(r"[^a-z0-9]+", ".", text.lower()).strip(".")


def canonical_manager(m):
    m = (m or "").strip()
    if not m:
        return "Unassigned"
    return {"dana wu": "Dana Wu", "mike torres": "Mike Torres"}.get(m.casefold(), m)


def expect_open(status, days):
    """Bucket, case for a known status with a usable date (DEFINITION.md rules)."""
    if status == "Rejected":
        return "NOT_STUCK", "NOT_STUCK"
    limit, case = LIMITS[status]
    return ("STUCK", case) if days > limit else ("NOT_STUCK", "NOT_STUCK")


class Builder:
    def __init__(self):
        self.records = []   # cells list or EMPTY_LINE
        self.expected = []  # dicts, one per data record
        self.labels = {}    # label -> row number

    def next_row(self):
        return len(self.records) + 2  # header is row 1

    def empty_line(self):
        self.records.append(EMPTY_LINE)

    def add(self, desc, bucket, case="", days="", flags=(), cells=None, label=None, kept=None,
            auto_flags=True, truncate=None, extra=None):
        c = {k: "" for k in KEYS}
        c.update(cells or {})
        row = self.next_row()
        flags = set(flags)
        if auto_flags and not c["manager"].strip():
            flags.add("no_hiring_manager")
        cells_out = [c[k] for k in KEYS]
        if truncate:
            cells_out = cells_out[:truncate]
        if extra:
            cells_out = cells_out + list(extra)
        on_list = ""
        if bucket in ("STUCK", "UNKNOWN_AGE") or (bucket != "DUPLICATE_REMOVED" and "conflicting_duplicate" in flags):
            on_list = canonical_manager(c["manager"])
        self.records.append(cells_out)
        self.expected.append({"row": row, "description": desc, "bucket": bucket,
                              "case": case if bucket != "DUPLICATE_REMOVED" else "",
                              "days_stuck": "" if days == "" else str(days),
                              "flags": ";".join(sorted(flags)), "kept_row": kept, "list": on_list})
        if label:
            self.labels[label] = row
        return row

    def resolve(self):
        for e in self.expected:
            k = e["kept_row"]
            e["kept_row"] = "" if k is None else str(self.labels.get(k, k))


def person(tag, status, when, manager="Dana Wu", job="Office Assistant", score="", **more):
    cells = {"name": tag, "email": f"{slug(tag)}@example.com", "job": job, "manager": manager,
             "status": status, "date": when, "score": score}
    cells.update(more)
    return cells


def hand_cases(b):
    # 1. Limits: at the limit is not stuck, one day more is. Same day is not stuck.
    for status, (limit, case) in LIMITS.items():
        b.add(f"{status}: exactly {limit} days", "NOT_STUCK", "NOT_STUCK", limit,
              cells=person(f"Limit {status} at", status, ago(limit)))
        b.add(f"{status}: {limit + 1} days", "STUCK", case, limit + 1,
              cells=person(f"Limit {status} over", status, ago(limit + 1)))
        b.add(f"{status}: same day", "NOT_STUCK", "NOT_STUCK", 0,
              cells=person(f"Limit {status} today", status, ago(0)))
    # 2. Specific cases never become STALE_STATUS.
    b.add("Assessment Completed 40 days stays ASSESSMENT_NO_CALL", "STUCK", "ASSESSMENT_NO_CALL", 40,
          cells=person("Specific assessment old", "Assessment Completed", ago(40)))
    b.add("Interview Requested 40 days stays INTERVIEW_NOT_BOOKED", "STUCK", "INTERVIEW_NOT_BOOKED", 40,
          cells=person("Specific interview old", "Interview Requested", ago(40)))
    # 3. Rejected is never stuck.
    b.add("Rejected 300 days", "NOT_STUCK", "NOT_STUCK", 300, cells=person("Rejected old", "Rejected", ago(300)))
    b.add("Rejected, blank date", "NOT_STUCK", "NOT_STUCK", "", ["blank_date"],
          cells=person("Rejected no date", "Rejected", ""))
    b.add("Rejected, future date", "NOT_STUCK", "NOT_STUCK", "", ["future_date"],
          cells=person("Rejected future", "Rejected", ago(-10)))

    # 4. Dates (Send Assessment, limit 7).
    for desc, text, days, flags in [
        ("ISO date", "2026-11-12", 19, []),
        ("day month year", "12 Nov 2026", 19, []),
        ("full month name", "12 November 2026", 19, []),
        ("lower-case month", "12 nov 2026", 19, []),
        ("spaces around date", " 2026-11-12 ", 19, []),
        ("short ISO", "2026-1-5", (AS_OF - date(2026, 1, 5)).days, []),
        ("slash month first", "11/18/2026", 13, []),
        ("slash same day and month", "11/11/2026", 20, []),
        ("slash ambiguous", "11/12/2026", 19, ["ambiguous_date"]),
        ("slash only valid day first", "18/11/2026", 13, ["day_first_date"]),
    ]:
        b.add(f"Date: {desc}", "STUCK", "STALE_STATUS", days, flags,
              cells=person(f"Date {desc}", "Send Assessment", text))
    for desc, text, flags in [
        ("unreadable text", "Nov 12th", ["unreadable_date"]),
        ("impossible date", "2026-02-30", ["unreadable_date"]),
        ("future date", "2027-01-05", ["future_date"]),
        ("blank date", "", ["blank_date"]),
        ("spaces-only date", "   ", ["blank_date"]),
    ]:
        b.add(f"Date: {desc}", "UNKNOWN_AGE", "UNKNOWN_AGE", "", flags,
              cells=person(f"Date {desc}", "Send Assessment", text))

    # 5. Status text.
    b.add("Status in lower case", "STUCK", "ASSESSMENT_NO_CALL", 10,
          cells=person("Status lower", "assessment completed", ago(10)))
    b.add("Status with odd spacing and case", "STUCK", "INTERVIEW_NOT_BOOKED", 10,
          cells=person("Status spacing", "  INTERVIEW   requested ", ago(10)))
    b.add("Unknown status On Hold", "UNCLASSIFIED", "UNCLASSIFIED", "", ["unknown_status"],
          cells=person("Status on hold", "On Hold", ago(10)))
    b.add("Unknown status Hired", "UNCLASSIFIED", "UNCLASSIFIED", "", ["unknown_status"],
          cells=person("Status hired", "Hired", ago(10)))
    b.add("Blank status", "UNCLASSIFIED", "UNCLASSIFIED", "", ["blank_status"],
          cells=person("Status blank", "", ago(10)))

    # 6. Hiring manager.
    b.add("Blank manager goes to Unassigned", "STUCK", "STALE_STATUS", 10,
          cells=person("Manager blank", "Offer Sent", ago(10), manager=""))
    b.add("Spaces-only manager goes to Unassigned", "STUCK", "STALE_STATUS", 10,
          cells=person("Manager spaces", "Offer Sent", ago(10), manager="   "))
    b.add("Manager in lower case joins Dana Wu's list", "STUCK", "STALE_STATUS", 10,
          cells=person("Manager lower", "Offer Sent", ago(10), manager="dana wu"))

    # 7. Scores (Assessment Completed, 10 days).
    for desc, score, flags in [("whole number", "85", []), ("percent", "72%", []), ("decimal", "91.5", []),
                               ("blank", "", []), ("not a number", "n/a", ["bad_score"])]:
        b.add(f"Score: {desc}", "STUCK", "ASSESSMENT_NO_CALL", 10, flags,
              cells=person(f"Score {desc}", "Assessment Completed", ago(10), score=score))

    # 8. Identity and odd rows.
    for i in (1, 2):  # two rows with no name and no email are never merged as duplicates
        b.add(f"No name and no email ({i})", "STUCK", "STALE_STATUS", 10, ["no_identity"],
              cells={"status": "Offer Sent", "date": ago(10), "job": "Plumber", "manager": "Mike Torres"})
    b.add("Name but no email", "STUCK", "STALE_STATUS", 10,
          cells={"name": "Only Name", "status": "Offer Sent", "date": ago(10), "job": "Plumber", "manager": "Mike Torres"})
    b.add("Entirely blank row", "UNCLASSIFIED", "UNCLASSIFIED", "", ["blank_row"], auto_flags=False)
    b.add("Too few cells (stops after Status)", "STUCK", "STALE_STATUS", 10, ["wrong_cell_count"],
          cells=person("Short row", "Offer Sent", ago(10)), truncate=7)
    b.add("Too many cells, with values", "STUCK", "STALE_STATUS", 10, ["wrong_cell_count"],
          cells=person("Long row", "Offer Sent", ago(10)), extra=["surprise", "cells"])
    b.add("Too many cells, all blank (no flag)", "STUCK", "STALE_STATUS", 10,
          cells=person("Long blank row", "Offer Sent", ago(10)), extra=["", ""])
    b.add("Name with a comma, quoted", "STUCK", "STALE_STATUS", 10,
          cells=person("Smith, Jr.", "Offer Sent", ago(10)))
    b.add("Note spanning two lines", "STUCK", "STALE_STATUS", 10,
          cells=person("Multiline note", "Offer Sent", ago(10), notes="called twice\nno answer, left voicemail"))
    b.add("HTML in a name", "STUCK", "STALE_STATUS", 10,
          cells=person("<script>alert(1)</script>", "Offer Sent", ago(10), email="html.name@example.com"))
    b.add("Accented name", "STUCK", "STALE_STATUS", 10,
          cells=person("José Peña", "Offer Sent", ago(10), email="jose.pena@example.com"))
    b.add("Value under the unnamed column", "STUCK", "STALE_STATUS", 10,
          cells=person("Unnamed column value", "Offer Sent", ago(10), unnamed="oops"))
    b.add("Unknown columns filled in", "STUCK", "STALE_STATUS", 10,
          cells=person("Unknown columns", "Offer Sent", ago(10), source="Indeed", notes="referred"))
    b.empty_line()  # an empty line: skipped and reported, still uses a row number

    # 9. Duplicates. Key = email + job (name + job without email). Latest date wins; tie -> later row.
    exact = person("Exact Dup", "Send Assessment", ago(19), manager="Mike Torres", job="HVAC Technician")
    b.add("Exact duplicate 1 of 3", "DUPLICATE_REMOVED", flags=["exact_duplicate"], cells=exact, kept="exact")
    b.add("Exact duplicate 2 of 3", "DUPLICATE_REMOVED", flags=["exact_duplicate"], cells=exact, kept="exact")
    b.add("Exact duplicate 3 of 3 (kept: same date, last in file)", "STUCK", "STALE_STATUS", 19,
          ["exact_duplicate"], cells=exact, label="exact", kept="exact")

    case_a = person("Case Email", "Offer Sent", ago(10), email="Case.Email@Example.com ")
    case_b = dict(case_a, email="case.email@example.com")
    b.add("Email differs only by case and space (removed)", "DUPLICATE_REMOVED", flags=["exact_duplicate"],
          cells=case_a, kept="case")
    b.add("Email differs only by case and space (kept)", "STUCK", "STALE_STATUS", 10, ["exact_duplicate"],
          cells=case_b, label="case", kept="case")

    noemail_a = {"name": "Nameonly Person", "status": "Offer Sent", "date": ago(10), "job": "Plumber", "manager": "Mike Torres"}
    noemail_b = dict(noemail_a, name="nameonly person")
    b.add("No email: duplicate by name + job (removed)", "DUPLICATE_REMOVED",
          flags=["exact_duplicate", "uncertain_duplicate"], cells=noemail_a, kept="noemail")
    b.add("No email: duplicate by name + job (kept, uncertain: may be two people)", "STUCK", "STALE_STATUS", 10,
          ["exact_duplicate", "uncertain_duplicate"], cells=noemail_b, label="noemail", kept="noemail")

    fut = dict(job="Electrician", manager="Mike Torres")
    b.add("Conflict: dated row kept, because the other copy is dated after the as-of date", "STUCK",
          "STALE_STATUS", 12, ["conflicting_duplicate"],
          cells=person("Future Copy", "Interview Scheduled", ago(12), **fut), label="future", kept="future")
    b.add("Conflict: future-dated copy never wins, removed", "DUPLICATE_REMOVED", flags=["conflicting_duplicate"],
          cells=person("Future Copy", "Offer Sent", ago(-6), **fut), kept="future")

    latest = dict(job="Plumber", manager="Mike Torres")
    b.add("Conflict: older row removed (would have been stuck)", "DUPLICATE_REMOVED", flags=["conflicting_duplicate"],
          cells=person("Conflict Latest", "Interview Scheduled", ago(14), score="85", **latest), kept="latest")
    b.add("Conflict: latest date kept, not stuck, under Check these", "NOT_STUCK", "NOT_STUCK", 3,
          ["conflicting_duplicate"], cells=person("Conflict Latest", "New candidate", ago(3), **latest),
          label="latest", kept="latest")

    back = dict(job="HVAC Technician", manager="Mike Torres")
    b.add("Conflict: latest date earlier in file is kept (status goes backwards)", "NOT_STUCK", "NOT_STUCK", 1,
          ["conflicting_duplicate"], cells=person("Conflict Backwards", "New candidate", ago(1), **back),
          label="back", kept="back")
    b.add("Conflict: Offer Sent row removed", "DUPLICATE_REMOVED", flags=["conflicting_duplicate"],
          cells=person("Conflict Backwards", "Offer Sent", ago(7), **back), kept="back")

    tie = dict(job="Electrician", manager="")
    b.add("Conflict tie: earlier row removed", "DUPLICATE_REMOVED", flags=["conflicting_duplicate"],
          cells=person("Conflict Tie", "Send Assessment", ago(21), **tie), kept="tie")
    b.add("Conflict tie: later row kept", "STUCK", "STALE_STATUS", 21, ["conflicting_duplicate"],
          cells=person("Conflict Tie", "Offer Sent", ago(21), **tie), label="tie", kept="tie")

    b.add("Conflict: dated row kept over undated", "STUCK", "STALE_STATUS", 10, ["conflicting_duplicate"],
          cells=person("Conflict Dated", "Offer Sent", ago(10)), label="dated", kept="dated")
    b.add("Conflict: undated row removed", "DUPLICATE_REMOVED", flags=["conflicting_duplicate", "blank_date"],
          cells=person("Conflict Dated", "Rejected", ""), kept="dated")

    b.add("Conflict, no dates: earlier row removed", "DUPLICATE_REMOVED", flags=["conflicting_duplicate", "blank_date"],
          cells=person("Conflict Undated", "Offer Sent", ""), kept="undated")
    b.add("Conflict, no dates: later row kept, unknown age", "UNKNOWN_AGE", "UNKNOWN_AGE", "",
          ["conflicting_duplicate", "blank_date"], cells=person("Conflict Undated", "Interview Scheduled", ""),
          label="undated", kept="undated")

    b.add("Same person, job 1 (not a duplicate)", "STUCK", "STALE_STATUS", 10,
          cells=person("Two Jobs", "Offer Sent", ago(10), manager="Mike Torres", job="Plumber"))
    b.add("Same person, job 2 (not a duplicate)", "STUCK", "STALE_STATUS", 10,
          cells=person("Two Jobs", "Offer Sent", ago(10), manager="", job="Electrician"))


FILLER_JOBS = [("Plumber", "Mike Torres"), ("HVAC Technician", "Mike Torres"), ("Office Assistant", "Dana Wu"),
               ("Customer Service Rep", "Dana Wu"), ("Electrician", "")]


def filler_date(d, i):
    style = i % 3
    if style == 0 or (style == 2 and d.day <= 12 and d.day != d.month):
        return d.isoformat()  # keep slash dates unambiguous in the bulk rows
    if style == 1:
        return f"{d.day} {MONTHS[d.month - 1]} {d.year}"
    return f"{d.month:02d}/{d.day:02d}/{d.year}"


def filler(b, n):
    """Clean bulk rows with known answers. Every 50th row is followed by an exact copy."""
    for i in range(n):
        if len(b.expected) >= n:
            break
        job, mgr = FILLER_JOBS[i % len(FILLER_JOBS)]
        status = STATUSES[i % len(STATUSES)]
        days = (i * 7) % 41
        cells = {"name": f"Filler {i}", "email": f"filler{i}@example.com", "job": job, "manager": mgr,
                 "status": status, "date": filler_date(AS_OF - timedelta(days=days), i),
                 "score": ["", "64", "85%"][i % 3]}
        bucket, case = expect_open(status, days)
        copy = i % 50 == 49 and len(b.expected) + 2 <= n
        if copy:
            b.add(f"Bulk row {i} (exact copy follows)", "DUPLICATE_REMOVED", flags=["exact_duplicate"],
                  cells=cells, kept=f"bulk{i}")
            b.add(f"Bulk row {i} copy (kept)", bucket, case, days, ["exact_duplicate"], cells=cells,
                  label=f"bulk{i}", kept=f"bulk{i}")
        else:
            b.add(f"Bulk row {i}", bucket, case, days, cells=cells)


def build(rows):
    b = Builder()
    hand_cases(b)
    filler(b, max(rows, 0))
    b.resolve()
    return b


def write(b, out):
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(HEADER)
    for rec in b.records:
        if rec is EMPTY_LINE:
            buf.write("\r\n")
        else:
            w.writerow(rec)
    with out.open("w", encoding="utf-8-sig", newline="") as f:
        f.write(buf.getvalue())

    exp_csv = out.with_name(out.stem + "_expected.csv")
    with exp_csv.open("w", newline="", encoding="utf-8") as f:
        cols = ["row", "bucket", "case", "days_stuck", "flags", "kept_row", "list", "description"]
        ew = csv.DictWriter(f, fieldnames=cols)
        ew.writeheader()
        for e in b.expected:
            ew.writerow({k: e[k] for k in cols})

    counts = Counter(e["bucket"] for e in b.expected)
    lists = Counter(e["list"] for e in b.expected if e["bucket"] == "STUCK")
    summary = {
        "as_of": AS_OF.isoformat(), "limits": {"assessment_days": 3, "interview_days": 5, "stale_days": 7},
        "rows_read": len(b.expected),
        "counts": {k: counts.get(k, 0) for k in ["STUCK", "NOT_STUCK", "UNKNOWN_AGE", "UNCLASSIFIED", "DUPLICATE_REMOVED"]},
        "stuck_per_list": dict(sorted(lists.items())),
        "file_notes": sorted(["unknown_columns", "day_first_dates", "unnamed_column_data", "empty_lines_skipped"]),
    }
    exp_json = out.with_name(out.stem + "_expected.json")
    exp_json.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return out, exp_csv, exp_json, summary


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--out", default="data/all_file_tester.csv")
    p.add_argument("--rows", type=int, default=20000, help="total data rows, at least the hand-made cases (default 20000)")
    a = p.parse_args(argv)
    out, exp_csv, exp_json, s = write(build(a.rows), a.out)
    print(f"wrote {out} ({s['rows_read']} data rows, {out.stat().st_size:,} bytes)")
    print(f"      {exp_csv}\n      {exp_json}")
    print("expected:", ", ".join(f"{k} {v}" for k, v in s["counts"].items()))
    print("stuck per list:", ", ".join(f"{k} {v}" for k, v in s["stuck_per_list"].items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
