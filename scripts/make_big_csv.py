#!/usr/bin/env python3
"""Generate a large messy candidate export for the performance and reconciliation tests.

Usage:
    python3 scripts/make_big_csv.py OUT.csv [--rows 20000] [--seed 7]

The output is deterministic for a given --rows and --seed. About 1 row in 5 is
messy. A count of each kind of messy row is printed to stderr so a test can
check the tool against it.

Standard library only. Runs on Python 3.9.
"""
import argparse
import csv
import random
import sys
from collections import Counter
from datetime import date, timedelta

HEADER = [
    "Candidate Name", "Email", "Job Title", "Hiring Manager",
    "Status", "Status Date", "Assessment Score",
]
FIRST = ["Ana", "Ben", "Carla", "Dev", "Eli", "Fay", "Hana", "Ivan", "Jade", "Kai",
         "Lena", "Marco", "Nia", "Omar", "Pia", "Quinn", "Rosa", "Sam", "Tara"]
LAST = ["Brown", "Garcia", "Kim", "Lee", "Lopez", "Nguyen", "Patel", "Reyes",
        "Santos", "Smith"]
JOBS = {
    "HVAC Technician": "Mike Torres",
    "Plumber": "Mike Torres",
    "Office Assistant": "Dana Wu",
    "Customer Service Rep": "Dana Wu",
    "Electrician": "",
}
STATUSES = ["New candidate", "Send Assessment", "Assessment Completed",
            "Interview Requested", "Interview Scheduled", "Offer Sent", "Rejected"]
AS_OF = date(2026, 12, 1)

# Messy kinds and their weights among messy rows.
MESSY = [
    ("blank_manager", 10),
    ("blank_date", 10),
    ("ambiguous_date", 8),
    ("unreadable_date", 6),
    ("future_date", 6),
    ("exact_duplicate", 10),
    ("conflicting_duplicate", 10),
    ("second_job", 10),
    ("status_case_space", 6),
    ("unknown_status", 5),
    ("blank_status", 4),
    ("bad_score", 5),
    ("quoted_comma_name", 4),
    ("no_identity", 2),
    ("blank_row", 2),
    ("short_row", 1),
    ("long_row", 1),
]
MESSY_RATE = 0.2


def fmt_date(d, rng):
    """Write a date in one of the three formats the export uses."""
    style = rng.randrange(3)
    if style == 0:
        return d.isoformat()
    if style == 1:
        return "%d %s %d" % (d.day, d.strftime("%b"), d.year)
    # Month-first slash. Pick days above 12 so these are never ambiguous.
    return "%02d/%02d/%d" % (d.month, d.day, d.year)


def clean_row(i, rng):
    first, last = rng.choice(FIRST), rng.choice(LAST)
    job = rng.choice(list(JOBS))
    d = AS_OF - timedelta(days=rng.randint(0, 30))
    date_text = fmt_date(d, rng)
    if "/" in date_text and d.day <= 12 and d.day != d.month:
        date_text = d.isoformat()  # keep clean rows unambiguous
    score = "" if rng.random() < 0.4 else str(rng.choice([55, 64, 72, 85, 91]))
    return [
        "%s %s" % (first, last),
        "%s.%s.%d@example.com" % (first.lower(), last.lower(), i),
        job, JOBS[job], rng.choice(STATUSES), date_text, score,
    ]


def make_messy(kind, i, rng, previous):
    row = clean_row(i, rng)
    if kind == "blank_manager":
        row[3] = ""
    elif kind == "blank_date":
        row[5] = rng.choice(["", "   "])
    elif kind == "ambiguous_date":
        month, day = rng.choice([(11, 12), (11, 3), (10, 11), (11, 5)])
        row[5] = "%02d/%02d/2026" % (month, day)
    elif kind == "unreadable_date":
        row[5] = rng.choice(["Nov 12th", "2026/13/45", "yesterday", "31/31/2026", "TBD"])
    elif kind == "future_date":
        row[5] = (AS_OF + timedelta(days=rng.randint(1, 60))).isoformat()
    elif kind == "exact_duplicate" and previous:
        return list(rng.choice(previous))
    elif kind == "conflicting_duplicate" and previous:
        src = rng.choice(previous)
        row = list(src)
        row[4] = rng.choice([s for s in STATUSES if s != src[4]] or STATUSES)
        row[5] = (AS_OF - timedelta(days=rng.randint(0, 30))).isoformat()
        if rng.random() < 0.3 and row[1]:
            row[1] = " " + row[1].upper() + " "  # same key after trim and lowercase
    elif kind == "second_job" and previous:
        src = rng.choice(previous)
        row[0], row[1] = src[0], src[1]
        row[2] = rng.choice([j for j in JOBS if j != src[2]])
        row[3] = JOBS[row[2]]
    elif kind == "status_case_space":
        row[4] = rng.choice([row[4].lower(), row[4].upper(), "  " + row[4] + " "])
    elif kind == "unknown_status":
        row[4] = rng.choice(["On Hold", "Hired", "Withdrawn", "Phone Screen"])
    elif kind == "blank_status":
        row[4] = ""
    elif kind == "bad_score":
        row[6] = rng.choice(["n/a", "pending", "eighty", "-", "??"])
    elif kind == "quoted_comma_name":
        row[0] = row[0] + ", Jr."
    elif kind == "no_identity":
        row[0], row[1] = "", ""
    elif kind == "blank_row":
        return [""] * len(HEADER)
    elif kind == "short_row":
        return row[:5]
    elif kind == "long_row":
        return row + ["extra", "cells"]
    return row


def generate(rows, seed):
    rng = random.Random(seed)
    kinds = [k for k, _ in MESSY]
    weights = [w for _, w in MESSY]
    out, counts, pool = [], Counter(), []
    for i in range(rows):
        if rng.random() < MESSY_RATE:
            kind = rng.choices(kinds, weights)[0]
            if kind in ("exact_duplicate", "conflicting_duplicate", "second_job") and not pool:
                kind = "blank_manager"
            row = make_messy(kind, i, rng, pool)
            counts[kind] += 1
        else:
            row = clean_row(i, rng)
            counts["clean"] += 1
        out.append(row)
        # Only well-formed rows with an email are used as duplicate sources.
        if len(row) == len(HEADER) and row[1].strip():
            pool.append(row)
            if len(pool) > 500:
                pool.pop(rng.randrange(len(pool)))
    return out, counts


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("out", help="path of the CSV to write")
    p.add_argument("--rows", type=int, default=20000, help="data rows to write (default 20000)")
    p.add_argument("--seed", type=int, default=7, help="random seed (default 7)")
    args = p.parse_args(argv)
    if args.rows < 0:
        p.error("--rows must be 0 or more")

    rows, counts = generate(args.rows, args.seed)
    with open(args.out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(HEADER)
        w.writerows(rows)

    print("wrote %d data rows to %s (seed %d)" % (len(rows), args.out, args.seed), file=sys.stderr)
    for kind, n in sorted(counts.items()):
        print("  %-22s %d" % (kind, n), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
