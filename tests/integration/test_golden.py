"""(a) Compare every row of data/sample.csv at --as-of 2026-12-01 with the
hand-made golden file. The golden file is never edited by the tool's author to
make this pass: a difference is reported, field by field, for review."""
import csv

from conftest import ROOT, run_pipeline
from stuck_tool.models import Bucket

GOLDEN = ROOT / "tests" / "golden" / "sample_2026-12-01.csv"
SAMPLE = ROOT / "data" / "sample.csv"
FIELDS = ["candidate_name", "email", "job_title", "hiring_manager", "status",
          "status_date_raw", "days_stuck", "bucket", "case", "flags", "kept_row"]


def _text(v):
    return "" if v is None else str(v)


def actual_rows():
    run = run_pipeline(SAMPLE)
    kept_of = {}
    for d in run.duplicates:
        kept_of[d.removed.row_number] = d.kept.row_number
        kept_of[d.kept.row_number] = d.kept.row_number
    out = {}

    def base(r):
        return {
            "candidate_name": _text(r.candidate_name), "email": _text(r.email),
            "job_title": _text(r.job_title), "hiring_manager": _text(r.hiring_manager),
            "status": _text(r.status_raw), "status_date_raw": _text(r.date_raw),
            "kept_row": _text(kept_of.get(r.row_number)),
        }

    for c in run.classified:
        row = base(c.row)
        row.update(days_stuck=_text(c.days_stuck), bucket=c.bucket.value,
                   case=c.case.value if c.bucket is Bucket.STUCK else c.bucket.value,
                   flags=";".join(sorted(f.value for f in c.all_flags)))
        out[c.row.row_number] = row
    for d in run.duplicates:
        row = base(d.removed)
        row.update(days_stuck="", bucket=Bucket.DUPLICATE_REMOVED.value, case="",
                   flags=";".join(sorted(f.value for f in d.removed.flags)))
        out[d.removed.row_number] = row
    return out, run.summary


def golden_rows():
    with GOLDEN.open(newline="") as f:
        rows = {int(r["row"]): r for r in csv.DictReader(f)}
    for r in rows.values():
        r["flags"] = ";".join(sorted(x for x in r["flags"].split(";") if x))
    return rows


def differences():
    actual, _ = actual_rows()
    golden = golden_rows()
    diffs = []
    for n in sorted(set(actual) | set(golden)):
        if n not in actual or n not in golden:
            diffs.append(f"row {n}: only in {'golden' if n in golden else 'tool output'}")
            continue
        for f in FIELDS:
            if actual[n][f] != golden[n][f]:
                diffs.append(f"row {n} {f}: golden={golden[n][f]!r} tool={actual[n][f]!r}")
    return diffs


def test_sample_matches_golden_row_by_row():
    diffs = differences()
    assert not diffs, "differences from golden:\n" + "\n".join(diffs)


def test_golden_totals():
    _, summary = actual_rows()
    assert summary.reconciles
    assert {b.value: n for b, n in summary.counts.items()} == {
        "STUCK": 21, "NOT_STUCK": 18, "UNKNOWN_AGE": 5, "UNCLASSIFIED": 0, "DUPLICATE_REMOVED": 3}


if __name__ == "__main__":
    print("\n".join(differences()) or "no differences")
