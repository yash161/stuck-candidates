"""Remove duplicate applications (DESIGN.md section 3, "Duplicates").

Key: email + job title (case-folded); name + job title when there is no email.
Rows with neither name nor email are never treated as duplicates.

Which row is kept: the latest status date. A dated row beats an undated one,
and an undated row beats one dated after the as-of date: a future-dated row
never wins while another copy exists. (If every copy is future-dated, one has to
be kept; it then lands under Check these because its age is unknown.)
On a tie, or when no row has a usable date, the row later in the file wins.
A match on name + job (no email on either row) is flagged uncertain_duplicate:
it may be two different people, so it is always shown under Check these.
Every removed row comes back as a DuplicateRecord with the kept row and a
plain-English reason, so the report can show both rows in full.
"""
from collections import defaultdict
from datetime import date
from typing import Dict, List, Optional, Tuple

from stuck_tool.dates import format_date
from stuck_tool.models import CandidateRow, DuplicateRecord, Flag


def _future(row: CandidateRow, as_of: Optional[date]) -> bool:
    return as_of is not None and row.status_date is not None and row.status_date > as_of


def _rank(row: CandidateRow, as_of: Optional[date]) -> Tuple[int, date, int]:
    if _future(row, as_of):
        tier = 0          # dated after the as-of date: never beats another copy
    elif row.status_date is None:
        tier = 1
    else:
        tier = 2
    return (tier, row.status_date or date.min, row.row_number)


def _content(row: CandidateRow) -> tuple:
    return (
        row.candidate_name.casefold() if row.candidate_name else None,
        row.email,
        row.job_title.casefold() if row.job_title else None,
        row.hiring_manager,
        row.status if row.status is not None else row.status_raw,
        row.status_date,
        row.assessment_score,
    )


NAME_ONLY = "Matched on name and job only (no email on either row), so these may be two different people."


def _reason(kept: CandidateRow, removed: CandidateRow, conflicting: bool, as_of: Optional[date],
            name_only: bool) -> str:
    first, second = sorted((kept.row_number, removed.row_number))
    who = ", ".join(x for x in (kept.candidate_name or kept.email, kept.job_title) if x)
    head = f"Rows {first} and {second} ({who})"
    tail = f" {NAME_ONLY}" if name_only else ""
    if not conflicting:
        return f"{head} are identical. Kept row {kept.row_number}.{tail}"
    if _future(removed, as_of) and not _future(kept, as_of):
        why = (f"row {removed.row_number}'s status date ({format_date(removed.status_date)}) is after "
               f"the as-of date ({format_date(as_of)}), so it can't be the latest")
    elif kept.status_date is None:
        why = "no usable status date on either, so kept the one later in the file"
    elif kept.status_date == removed.status_date:
        why = "same status date, so kept the one later in the file"
    else:
        why = f"latest status date ({format_date(kept.status_date)})"
    return f"{head} disagree. Kept row {kept.row_number}: {why}.{tail}"


def dedupe(rows: List[CandidateRow], as_of: Optional[date] = None
           ) -> Tuple[List[CandidateRow], List[DuplicateRecord]]:
    """as_of: rows dated after it never win. None (direct callers) turns that rule off."""
    groups: Dict[tuple, List[int]] = defaultdict(list)
    for i, row in enumerate(rows):
        if row.dedupe_key is not None:
            groups[row.dedupe_key].append(i)

    kept_rows: Dict[int, CandidateRow] = {i: r for i, r in enumerate(rows)}
    records: List[DuplicateRecord] = []
    for positions in groups.values():
        if len(positions) < 2:
            continue
        winner_pos = max(positions, key=lambda i: _rank(rows[i], as_of))
        winner = rows[winner_pos]
        name_only = all(rows[i].email is None for i in positions)
        group_flags = [Flag.UNCERTAIN_DUPLICATE] if name_only else []
        pending = []
        for i in positions:
            if i == winner_pos:
                continue
            loser = rows[i]
            conflicting = _content(loser) != _content(winner)
            flag = Flag.CONFLICTING_DUPLICATE if conflicting else Flag.EXACT_DUPLICATE
            group_flags.append(flag)
            extra = (flag, Flag.UNCERTAIN_DUPLICATE) if name_only else (flag,)
            pending.append((loser.with_flags(*extra), conflicting))
            del kept_rows[i]
        winner = winner.with_flags(*group_flags)
        kept_rows[winner_pos] = winner
        for loser, conflicting in pending:
            records.append(DuplicateRecord(kept=winner, removed=loser, conflicting=conflicting, name_only=name_only,
                                           reason=_reason(winner, loser, conflicting, as_of, name_only)))

    records.sort(key=lambda d: d.removed.row_number)
    return [kept_rows[i] for i in sorted(kept_rows)], records


def conflicts_by_kept_row(records: List[DuplicateRecord]) -> Dict[int, List[DuplicateRecord]]:
    """Duplicates to check, grouped by the kept row's number, for the manager's
    "Check these" section: the kept row plus every row it replaced. Conflicting
    duplicates and name-only matches are included; exact repeats matched on email
    are left out (nothing to check). Buckets and totals are not affected."""
    out: Dict[int, List[DuplicateRecord]] = defaultdict(list)
    for d in records:
        if d.conflicting or d.name_only:
            out[d.kept.row_number].append(d)
    return dict(out)
