"""(c) Generate the 20,000-row messy file, run it through the pipeline, check the
reconciliation and the time. Target (DESIGN.md section 7): under 10 seconds."""
import re
import subprocess
import sys
import time
from collections import Counter

import pytest

from conftest import ROOT, run_pipeline
from stuck_tool.models import Flag

ROWS = 20000
LIMIT_SECONDS = 10.0


@pytest.fixture(scope="module")
def big(tmp_path_factory):
    out = tmp_path_factory.mktemp("big") / "big.csv"
    proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "make_big_csv.py"), str(out)],
                          capture_output=True, text=True, check=True)
    kinds = {k: int(n) for k, n in re.findall(r"^\s+(\w+)\s+(\d+)$", proc.stderr, re.M)}
    start = time.perf_counter()
    run = run_pipeline(out)
    elapsed = time.perf_counter() - start
    print(f"\n20k pipeline: {elapsed:.2f}s  counts={ {b.value: n for b, n in run.summary.counts.items()} }")
    return run, kinds, elapsed


def test_20k_rows_reconcile(big):
    run, kinds, _ = big
    assert sum(kinds.values()) == ROWS
    assert run.summary.rows_read == ROWS
    assert run.summary.reconciles


def test_20k_rows_under_10_seconds(big):
    _, _, elapsed = big
    assert elapsed < LIMIT_SECONDS, f"took {elapsed:.2f}s"


def test_20k_messy_rows_all_reported(big):
    """Kinds the generator never copies must match the flag counts exactly."""
    run, kinds, _ = big
    flags = Counter(f for r in run.loaded.rows for f in r.flags)
    assert flags[Flag.BLANK_ROW] == kinds.get("blank_row", 0)
    assert flags[Flag.WRONG_CELL_COUNT] == kinds.get("short_row", 0) + kinds.get("long_row", 0)
    # Copied kinds can only grow through duplicates, never shrink.
    assert flags[Flag.AMBIGUOUS_DATE] >= kinds.get("ambiguous_date", 0)
    assert flags[Flag.UNREADABLE_DATE] + flags[Flag.DAY_FIRST_DATE] >= kinds.get("unreadable_date", 0)
    assert flags[Flag.UNKNOWN_STATUS] >= kinds.get("unknown_status", 0)
