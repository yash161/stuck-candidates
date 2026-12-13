"""One generated file that covers every business rule (scripts/make_all_file_tester.py).
The generator works out the expected answer for every row on its own; here the
tool runs on the file and every row is compared."""
import csv
import json
import subprocess
import sys
import time
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.main import app
from conftest import ROOT, run_pipeline
from stuck_tool.models import Bucket
from stuck_tool.report import build_report

ROWS = 20000


@pytest.fixture(scope="module")
def generated(tmp_path_factory):
    out = tmp_path_factory.mktemp("all") / "all_file_tester.csv"
    subprocess.run([sys.executable, str(ROOT / "scripts" / "make_all_file_tester.py"),
                    "--out", str(out), "--rows", str(ROWS)], check=True, capture_output=True)
    with out.with_name("all_file_tester_expected.csv").open(newline="", encoding="utf-8") as f:
        expected = {int(r["row"]): r for r in csv.DictReader(f)}
    summary = json.loads(out.with_name("all_file_tester_expected.json").read_text())
    start = time.perf_counter()
    run = run_pipeline(out, as_of=date(2026, 12, 1))
    report = build_report(run, source_name=out.name)
    elapsed = time.perf_counter() - start
    return out, expected, summary, run, report, elapsed


def actual_rows(run, report):
    kept_of, on_list = {}, {}
    for d in run.duplicates:
        kept_of[d.removed.row_number] = kept_of[d.kept.row_number] = d.kept.row_number
    for m in report.managers:
        for c in m.stuck + m.unknown_age:
            on_list[c.row.row_number] = m.name
        for e in m.conflicts:
            on_list[e.kept.row.row_number] = m.name
    out = {}
    for c in run.classified:
        n = c.row.row_number
        out[n] = {"bucket": c.bucket.value,
                  "case": c.case.value if c.bucket is Bucket.STUCK else c.bucket.value,
                  "days_stuck": "" if c.days_stuck is None else str(c.days_stuck),
                  "flags": ";".join(sorted(f.value for f in c.all_flags)),
                  "kept_row": str(kept_of.get(n, "")), "list": on_list.get(n, "")}
    for d in run.duplicates:
        out[d.removed.row_number] = {"bucket": "DUPLICATE_REMOVED", "case": "", "days_stuck": "",
                                     "flags": ";".join(sorted(f.value for f in d.removed.flags)),
                                     "kept_row": str(d.kept.row_number), "list": ""}
    return out


def test_every_row_matches_expected(generated):
    _, expected, _, run, report, _ = generated
    actual = actual_rows(run, report)
    diffs = []
    for n in sorted(set(actual) | set(expected)):
        if n not in actual or n not in expected:
            diffs.append(f"row {n}: only in {'expected' if n in expected else 'tool output'}")
            continue
        for f in ("bucket", "case", "days_stuck", "flags", "kept_row", "list"):
            if actual[n][f] != expected[n][f]:
                diffs.append(f"row {n} [{expected[n]['description']}] {f}: "
                             f"expected={expected[n][f]!r} tool={actual[n][f]!r}")
    assert not diffs, f"{len(diffs)} differences:\n" + "\n".join(diffs[:60])


def test_totals_and_reconciliation(generated):
    _, _, summary, run, report, _ = generated
    s = run.summary
    assert s.rows_read == summary["rows_read"] == ROWS
    assert s.reconciles
    assert {b.value: s.counts[b] for b in Bucket} == summary["counts"]
    assert {m.name: len(m.stuck) for m in report.managers} == summary["stuck_per_list"]


def test_file_notes(generated):
    _, _, summary, run, _, _ = generated
    assert sorted(n.code for n in run.loaded.notes) == summary["file_notes"]


def test_under_ten_seconds(generated):
    assert generated[5] < 10, f"took {generated[5]:.2f}s"
