"""(b) Every file in fixtures/ goes through loader -> dedupe -> classify and must
reconcile. Expected bucket counts come from the table in fixtures/README.md
(worked out by hand), so a new fixture is reconciled automatically and checked
against the table once a row is added there."""
import re

import pytest

from conftest import ROOT, run_pipeline
from stuck_tool.models import Bucket

FIXTURES = ROOT / "fixtures"
FILES = sorted(FIXTURES.glob("*.csv"))
COLS = ["rows_read", Bucket.STUCK, Bucket.NOT_STUCK, Bucket.UNKNOWN_AGE,
        Bucket.UNCLASSIFIED, Bucket.DUPLICATE_REMOVED]


def expected_table():
    text = (FIXTURES / "README.md").read_text()
    section = text.split("Reconciliation", 1)[1]
    table = {}
    for line in section.splitlines():
        m = re.match(r"^\|\s*(\w+)\s*\|((?:\s*\d+\s*\|){6})\s*$", line)
        if m:
            table[m[1]] = dict(zip(COLS, map(int, re.findall(r"\d+", m[2]))))
    return table


def independent_row_count(path):
    # Count non-blank physical lines, minus the header. Do not use csv.reader
    # here: after an unclosed quote it keeps reading into the following lines
    # as one long cell, so it would swallow the very rows this count exists to
    # check (malformed_quote.csv has 5 candidate lines; csv.reader sees 2).
    # No fixture has a quoted cell with a real newline inside it, so one
    # non-blank line is one candidate row.
    lines = path.read_bytes().decode("utf-8-sig").splitlines()
    return max(sum(1 for line in lines if line.strip()) - 1, 0)


def test_fixture_dir_not_empty():
    assert len(FILES) >= 11


def test_every_fixture_has_expected_counts():
    missing = {p.stem for p in FILES} - set(expected_table())
    assert not missing, f"fixtures without a row in the README table: {missing}"


@pytest.mark.parametrize("path", FILES, ids=[p.stem for p in FILES])
def test_reconciliation(path):
    run = run_pipeline(path)
    s = run.summary
    expected = expected_table()[path.stem]
    assert independent_row_count(path) == expected["rows_read"]
    assert s.rows_read == independent_row_count(path)
    assert s.reconciles, f"rows read {s.rows_read} != bucket total {s.bucket_total}: {s.counts}"
    actual = {"rows_read": s.rows_read, **{b: s.counts[b] for b in Bucket}}
    assert actual == expected
