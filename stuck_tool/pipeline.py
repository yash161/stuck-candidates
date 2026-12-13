"""loader -> dedupe -> classify -> summary. Shared by the web app, the CLI and the tests."""
from dataclasses import dataclass
from pathlib import Path
from typing import List, Union

from stuck_tool.classify import classify_all
from stuck_tool.config import Settings
from stuck_tool.dedupe import dedupe
from stuck_tool.loader import LoadResult, load_bytes, load_csv
from stuck_tool.models import CandidateRow, ClassifiedRow, DuplicateRecord, Summary


@dataclass
class RunResult:
    settings: Settings
    loaded: LoadResult
    kept: List[CandidateRow]
    duplicates: List[DuplicateRecord]
    classified: List[ClassifiedRow]
    summary: Summary


def _finish(loaded: LoadResult, settings: Settings) -> RunResult:
    kept, dups = dedupe(loaded.rows, as_of=settings.as_of)
    classified = classify_all(kept, settings)
    return RunResult(settings, loaded, kept, dups, classified,
                     Summary.build(loaded.rows_read, classified, dups))


def run_bytes(data: bytes, settings: Settings) -> RunResult:
    return _finish(load_bytes(data), settings)


def run_path(path: Union[str, Path], settings: Settings) -> RunResult:
    return _finish(load_csv(path), settings)
