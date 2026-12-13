"""Read a Discovered CSV export into CandidateRows (DESIGN.md section 4, "Columns").

- Columns are matched by name, ignoring case, spaces and underscores, so order
  doesn't matter. Unknown columns are ignored and reported.
- No "Status" or "Status Date" column: stop with a plain-English LoaderError.
- Empty and header-only files return 0 rows plus a note; they are not errors.
- Row numbers are spreadsheet row numbers: the header is row 1.
- A column with no header name (e.g. every line ends in a comma) is dropped
  without a note, unless some row has a value in it; then that is reported.
- If any slash date only works day first, a file-level warning says the
  month-first reading of the other slash dates may be wrong.
- Rows are never dropped. Lines with no cells at all are not rows; they are
  counted in a note so nothing disappears silently.
- Broken quote marks never hide a row. A quote that opens a field and does not
  close properly makes the csv module swallow the following lines into one cell.
  Such a record is read again one row per line; every affected row gets the
  malformed_quoting flag and a file note names the lines. A record is treated as
  broken when a strict parse rejects it, or when a quoted cell holds a whole line
  that looks like a row of its own. A quoted cell with an ordinary line break
  (e.g. "Ann<newline>Lee") is left as one row.
"""
import codecs
import csv
import io
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Union

from stuck_tool.models import CandidateRow, FileNote, Flag

FIELDS: Dict[str, str] = {
    "candidatename": "candidate_name",
    "email": "email",
    "jobtitle": "job_title",
    "hiringmanager": "hiring_manager",
    "status": "status",
    "statusdate": "status_date",
    "assessmentscore": "assessment_score",
}
REQUIRED = {"status": "Status", "status_date": "Status Date"}

# Longest cell accepted (characters). Set explicitly so the limit is a decision, not a library default.
MAX_FIELD_CHARS = 131072
csv.field_size_limit(MAX_FIELD_CHARS)


class LoaderError(Exception):
    """The file can't be used at all. The message is meant for the office manager."""


@dataclass
class LoadResult:
    rows: List[CandidateRow] = field(default_factory=list)
    rows_read: int = 0
    notes: List[FileNote] = field(default_factory=list)
    column_map: Dict[str, str] = field(default_factory=dict)  # header text -> field


def _norm_header(text: str) -> str:
    return "".join(text.replace("﻿", "").replace("_", " ").split()).casefold()


def utf16_encoding(data: bytes) -> Optional[str]:
    """'utf-16' (byte-order mark present), 'utf-16-le' / 'utf-16-be' (no mark, but every other
    byte is zero, as in Latin text saved as UTF-16), or None."""
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return "utf-16"
    sample = data[:4096]
    if len(sample) < 4:
        return None
    even, odd = sample[0::2], sample[1::2]
    zero_even, zero_odd = even.count(0) / len(even), odd.count(0) / len(odd)
    if zero_odd > 0.3 and zero_even < 0.05:
        return "utf-16-le"
    if zero_even > 0.3 and zero_odd < 0.05:
        return "utf-16-be"
    return None


def decode_text(data: bytes) -> Tuple[str, List[FileNote]]:
    """Bytes of an upload -> text, with notes on anything done to read it. Shared by both uploads."""
    notes: List[FileNote] = []
    return _decode(data, notes), notes


def _decode(data: bytes, notes: List[FileNote]) -> str:
    enc = utf16_encoding(data)
    if enc is not None:
        text = data.decode(enc, errors="replace").lstrip("\ufeff")
        notes.append(FileNote(code="utf16", message="File was saved as UTF-16. Read it as UTF-16."))
        if "\x00" in text:
            text = text.replace("\x00", "")
            notes.append(FileNote(code="nul_bytes_removed", message="File contained NUL bytes. They were removed."))
        return text
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")
        notes.append(FileNote(code="not_utf8", message="File was not UTF-8. Read it as Windows-1252."))
    if "\x00" in text:
        text = text.replace("\x00", "")
        notes.append(FileNote(code="nul_bytes_removed", message="File contained NUL bytes. They were removed."))
    return text


def load_csv(path: Union[str, Path]) -> LoadResult:
    path = Path(path)
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        raise LoaderError(f"Can't find the file {path}.") from None
    except IsADirectoryError:
        raise LoaderError(f"{path} is a folder, not a CSV file.") from None
    return load_bytes(data)


def load_bytes(data: bytes) -> LoadResult:
    """Same as load_csv, for an upload held in memory. Nothing is written to disk."""
    result = LoadResult()
    text = _decode(data, result.notes)
    lines = list(io.StringIO(text))          # physical lines, split exactly as csv.reader sees them
    reader = csv.reader(iter(lines))

    header = None
    header_cells = 0
    unnamed_with_data = 0
    unnamed: List[int] = []
    index: Dict[str, int] = {}
    empty_lines = 0
    record_no = 0
    broken: List[Tuple[int, int, int, int]] = []   # (first line, last line, first row, last row)

    def take(cells: List[str], malformed: bool = False) -> None:
        nonlocal header, header_cells, index, unnamed, empty_lines, record_no, unnamed_with_data
        record_no += 1
        if not cells or (header is None and all(not c.strip() for c in cells)):
            if header is not None:
                empty_lines += 1
            return
        if header is None:
            header = cells
            header_cells = len(cells)
            index = _map_columns(cells, result)
            unnamed = _unnamed(cells)
            return
        result.rows.append(_build_row(record_no, cells, header_cells, index, malformed))
        if any(i < len(cells) and cells[i].strip() for i in unnamed):
            unnamed_with_data += 1

    while True:
        start = reader.line_num
        error = None
        try:
            cells = next(reader)
        except StopIteration:
            break
        except csv.Error as e:
            error, cells = e, []
        end = reader.line_num
        if error is None and end == start + 1 and '"' not in lines[start]:
            take(cells)                          # the usual case: one line, no quote marks
            continue
        span = lines[start:end]
        if error is not None:
            if "field larger" not in str(error):
                raise LoaderError(f"Can't read the file near row {record_no + 1}: {error}.")
            threshold = max(header_cells, 3)
            if header is None or len(span) < 2 or not any(_looks_like_row(l, threshold) for l in span[1:]):
                raise LoaderError(_too_big(record_no + 1, start + 1))
            malformed = True                     # a broken quote swallowed so much it hit the cell limit
        else:
            malformed = header is not None and _malformed(span, cells, header_cells)
        if not malformed:
            take(cells)
        elif len(span) == 1:
            take(cells, malformed=True)
            broken.append((start + 1, start + 1, record_no, record_no))
        else:
            first_row = record_no + 1
            for offset, line in enumerate(span):
                try:
                    piece = _split_lines([line])[0]
                except csv.Error:
                    raise LoaderError(_too_big(record_no + 1, start + offset + 1)) from None
                take(piece, malformed=bool(piece))
            broken.append((start + 1, start + len(span), first_row, record_no))

    result.rows_read = len(result.rows)
    if header is None:
        result.notes.append(FileNote(code="empty_file", message="File is empty: 0 rows read."))
    elif not result.rows:
        result.notes.append(FileNote(code="header_only",
                                     message="File has a header but no candidates: 0 rows read."))
    if unnamed_with_data:
        result.notes.append(FileNote(code="unnamed_column_data", message=(
            f"{unnamed_with_data} row(s) have values in a column with no header name. Those values were ignored.")))
    day_first = [r for r in result.rows if Flag.DAY_FIRST_DATE in r.flags]
    if day_first:
        eg = day_first[0]
        result.notes.append(FileNote(code="day_first_dates", message=(
            f"{len(day_first)} slash date(s) only make sense day first (e.g. row {eg.row_number}: "
            f'"{eg.date_raw}"), so this file may use day-first dates. Other slash dates were read '
            "month first: check any flagged as ambiguous.")))
    if broken:
        result.notes.append(FileNote(code="malformed_quotes", message=_broken_message(broken)))
    if empty_lines:
        result.notes.append(FileNote(code="empty_lines_skipped",
                                     message=f"Skipped {empty_lines} empty line(s) with no cells."))
    return result


def _unnamed(header: List[str]) -> List[int]:
    return [i for i, c in enumerate(header) if not c.replace("\ufeff", "").strip()]


def _map_columns(cells: List[str], result: LoadResult) -> Dict[str, int]:
    index: Dict[str, int] = {}
    unknown: List[str] = []
    repeated: List[str] = []
    for i, raw in enumerate(cells):
        name = raw.replace("﻿", "").strip()
        target = FIELDS.get(_norm_header(raw))
        if target is None:
            if name:
                unknown.append(name)
            continue
        if target in index:
            repeated.append(name)
            continue
        index[target] = i
        result.column_map[name] = target

    seen = ", ".join(c.replace("﻿", "").strip() for c in cells if c.strip()) or "(none)"
    for target, label in REQUIRED.items():
        if target not in index:
            raise LoaderError(f'Can\'t run: this file has no "{label}" column. Columns found: {seen}.')

    if unknown:
        result.notes.append(FileNote(code="unknown_columns", message="Ignored unknown column(s): "
                                     + ", ".join(f'"{u}"' for u in unknown) + "."))
    if repeated:
        result.notes.append(FileNote(code="duplicate_columns", message="Column(s) appear more than once: "
                                     + ", ".join(f'"{r}"' for r in repeated) + ". Used the first one."))
    if "hiring_manager" not in index:
        result.notes.append(FileNote(code="no_hiring_manager_column",
                                     message='No "Hiring Manager" column. Everyone is listed under Unassigned.'))
    return index


def _too_big(row: int, line: int) -> str:
    return (f"Can't read the file: row {row} (file line {line}) has a cell longer than {MAX_FIELD_CHARS:,} "
            "characters. A Discovered export never has cells that long. Check this is the right file, "
            "or remove that cell and try again.")


def _looks_like_row(line: str, threshold: int) -> bool:
    try:
        return len(_loose_cells(line.rstrip("\r\n"))) >= threshold
    except csv.Error:
        return False


def _loose_cells(line: str) -> List[str]:
    """Split one line on commas, treating quote marks as ordinary text, then drop them."""
    cells = next(csv.reader([line], quoting=csv.QUOTE_NONE), [])
    return [c.replace('"', "") for c in cells]


def _malformed(span: List[str], cells: List[str], header_cells: int) -> bool:
    if not any('"' in line for line in span):
        return False
    try:
        next(csv.reader(iter(span), strict=True))
    except (csv.Error, StopIteration):
        return True
    threshold = max(header_cells, 3)
    for cell in cells:
        if "\n" in cell or "\r" in cell:
            if any(len(_loose_cells(piece)) >= threshold for piece in re.split(r"\r\n|\r|\n", cell)):
                return True                      # a whole row is hiding inside a quoted cell
    return False


def _split_lines(span: List[str]) -> List[List[str]]:
    """Read a broken record again, one row per physical line."""
    out = []
    for line in span:
        body = line.rstrip("\r\n")
        if not body:
            out.append([])
        elif body.count('"') % 2:
            out.append(_loose_cells(body))
        else:
            try:
                out.append(next(csv.reader([body]), []))
            except csv.Error:
                out.append(_loose_cells(body))
    return out


def _broken_message(broken: List[Tuple[int, int, int, int]]) -> str:
    """One short note for the whole file. The rows keep the MALFORMED_QUOTING flag,
    but the data-quality table does not repeat this on every row."""
    lines = [str(l1) for l1, _, _, _ in broken]
    rows = [f"row {r1}" if r1 == r2 else f"rows {r1} to {r2}" for _, _, r1, r2 in broken]
    if len(broken) == 1:
        where, which = f"line {lines[0]}", rows[0]
    else:
        more = f" and {len(broken) - 5} more" if len(broken) > 5 else ""
        where = "lines " + ", ".join(lines[:5]) + more
        which = ", ".join(rows[:5]) + more
    return (f"Broken quote mark on {where}. No rows were dropped. "
            f"Check {which} in Discovered; details may be wrong.")


def _build_row(row_number: int, cells: List[str], header_cells: int, index: Dict[str, int],
               malformed: bool = False) -> CandidateRow:
    flags = [Flag.MALFORMED_QUOTING] if malformed else []
    if len(cells) < header_cells or any(c.strip() for c in cells[header_cells:]):
        flags.append(Flag.WRONG_CELL_COUNT)
    raw = {name: (cells[i] if i < len(cells) else "") for name, i in index.items()}
    return CandidateRow(row_number=row_number, flags=flags, **raw)
