from datetime import date
from pathlib import Path

from stuck_tool.config import Settings
from stuck_tool.pipeline import RunResult, run_path

ROOT = Path(__file__).resolve().parent.parent
GOLDEN_AS_OF = date(2026, 12, 1)


def run_pipeline(path, as_of: date = GOLDEN_AS_OF) -> RunResult:
    """loader -> dedupe -> classify -> summary (everything except the report writer)."""
    return run_path(path, Settings(as_of=as_of))
