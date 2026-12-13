"""Fallback command line. Writes HTML pages to a folder; sends nothing.
    python stuck.py data/sample.csv --as-of 2026-12-01 --out stuck_report"""
import argparse
import sys
from pathlib import Path

from stuck_tool.config import parse_settings
from stuck_tool.loader import LoaderError
from stuck_tool.pipeline import run_path
from stuck_tool.report import build_report, write_report


def main(argv=None):
    p = argparse.ArgumentParser(prog="stuck.py", description="Find stuck candidates in a Discovered CSV export.")
    p.add_argument("csv")
    p.add_argument("--as-of", help="YYYY-MM-DD (default: today)")
    for name, days in (("assessment", 3), ("interview", 5), ("stale", 7)):
        p.add_argument(f"--{name}-days", default=str(days))
    p.add_argument("--out", default="stuck_report", help="folder for the HTML pages")
    a = p.parse_args(argv)
    try:
        settings = parse_settings(a.as_of, a.assessment_days, a.interview_days, a.stale_days)
        report = build_report(run_path(a.csv, settings), source_name=Path(a.csv).name)
    except (ValueError, LoaderError) as e:
        print(e, file=sys.stderr)
        sys.exit(2)
    removed = []
    paths = write_report(report, Path(a.out), removed); print(report.sentence)
    print("\n".join(n.message for n in report.file_notes) or "No file-level problems.")
    for m in report.managers:
        print(f"  {m.name}: {len(m.stuck):,} stuck, {m.check_count:,} to check -> {Path(a.out) / m.filename}")
    if removed:
        print(f"Removed {len(removed)} old page(s) from an earlier run: " + ", ".join(p.name for p in removed))
    print(f"Open {paths[0]} for the summary and data-quality report.")


if __name__ == "__main__":
    main()
