"""Send every project CSV to the RUNNING app over HTTP and compare with the hand-worked expectations.

Usage (start the app first: .venv/bin/uvicorn app.main:app):
    python3 scripts/check_app.py [--url http://127.0.0.1:8000]

Expected numbers come from fixtures/README.md, tests/golden (sample) and
data/all_file_tester_expected.json (run scripts/make_all_file_tester.py first).
Standard library only. Exit code 0 when every check passes.
"""
import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_args = argparse.ArgumentParser(description="Check the running app against every project CSV.")
_args.add_argument("--url", default="http://127.0.0.1:8000")
URL = _args.parse_args().url.rstrip("/") + "/api/run"
ORDER = ["STUCK", "NOT_STUCK", "UNKNOWN_AGE", "UNCLASSIFIED", "DUPLICATE_REMOVED"]


def post(path, **params):
    q = urllib.parse.urlencode({"filename": path.name, "as_of": "2026-12-01", **params})
    req = urllib.request.Request(f"{URL}?{q}", data=path.read_bytes(), method="POST",
                                 headers={"Content-Type": "text/csv"})
    t = time.perf_counter()
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.load(r), time.perf_counter() - t
    except urllib.error.HTTPError as e:
        return e.code, json.load(e), time.perf_counter() - t


# Expected counts: fixtures/README.md table, golden README, generator JSON.
expected = {}
section = (ROOT / "fixtures" / "README.md").read_text().split("Reconciliation", 1)[1]
for line in section.splitlines():
    m = re.match(r"^\|\s*(\w+)\s*\|((?:\s*\d+\s*\|){6})\s*$", line)
    if m:
        n = list(map(int, re.findall(r"\d+", m[2])))
        expected[f"fixtures/{m[1]}.csv"] = {"rows_read": n[0], **dict(zip(ORDER, n[1:]))}
expected["data/sample.csv"] = {"rows_read": 47, "STUCK": 21, "NOT_STUCK": 18, "UNKNOWN_AGE": 5,
                               "UNCLASSIFIED": 0, "DUPLICATE_REMOVED": 3}
exp_lists = {"data/sample.csv": {"Dana Wu": 12, "Mike Torres": 4, "Unassigned": 5}}
gen = json.loads((ROOT / "data" / "all_file_tester_expected.json").read_text())
expected["data/all_file_tester.csv"] = {"rows_read": gen["rows_read"], **gen["counts"]}
exp_lists["data/all_file_tester.csv"] = gen["stuck_per_list"]
exp_notes = {"data/all_file_tester.csv": gen["file_notes"]}

files = ["data/sample.csv", "data/all_file_tester.csv"] + sorted(k for k in expected if k.startswith("fixtures/"))
failures = 0
print(f"{'file':<36}{'http':>5}{'time':>7}  {'read':>6} {'stuck':>6} {'not':>6} {'unk':>4} {'uncl':>5} {'dup':>4}  result")
for name in files:
    status, j, secs = post(ROOT / name)
    s = j["summary"]
    got = {"rows_read": s["rows_read"], **s["counts"]}
    problems = []
    if status != 200:
        problems.append(f"HTTP {status}")
    if got != expected[name]:
        problems.append(f"counts {got} != {expected[name]}")
    if not s["reconciles"]:
        problems.append("does not reconcile")
    lists = {m["name"]: m["stuck_count"] for m in j["managers"]}
    if name in exp_lists and lists != exp_lists[name]:
        problems.append(f"lists {lists} != {exp_lists[name]}")
    if name in exp_notes and sorted(n["code"] for n in j["data_quality"]["file_notes"]) != exp_notes[name]:
        problems.append("file notes differ")
    for m in j["managers"]:   # every value must arrive escaped
        if re.search(r"<script|<img|onerror=", m["html"], re.I):
            problems.append(f"unescaped HTML in {m['name']}")
    failures += bool(problems)
    print(f"{name:<36}{status:>5}{secs:>6.2f}s  {got['rows_read']:>6} {got['STUCK']:>6} {got['NOT_STUCK']:>6} "
          f"{got['UNKNOWN_AGE']:>4} {got['UNCLASSIFIED']:>5} {got['DUPLICATE_REMOVED']:>4}  "
          + ("PASS" if not problems else "FAIL: " + "; ".join(problems)))
    if name in ("data/sample.csv", "data/all_file_tester.csv"):
        print(f"{'':<36}lists: " + ", ".join(f"{m['name']} {m['stuck_count']} stuck + {m['check_count']} to check" for m in j["managers"]))
        for n in j["data_quality"]["file_notes"]:
            print(f"{'':<36}note: {n['message']}")

print(f"\n{len(files) - failures} of {len(files)} checks passed")
sys.exit(1 if failures else 0)
