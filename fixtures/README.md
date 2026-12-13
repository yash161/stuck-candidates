# Fixtures

Expected results are worked out by hand from DEFINITION.md and DESIGN.md at
`--as-of 2026-12-01`. Row numbers are CSV line numbers (header = row 1).
Days stuck for a November date d is 31 - d.

Limits: Assessment Completed > 3, Interview Requested > 5, all other open statuses > 7.

| File | What it tests | Expected |
|---|---|---|
| `empty.csv` | 0-byte file | 0 rows read, no lists, exit 0 |
| `header_only.csv` | header, no candidates | 0 rows read, no lists, exit 0 |
| `reordered.csv` | columns in a different order | row 2 Ava Reed STUCK ASSESSMENT_NO_CALL 11 days; row 3 Ben Ortiz NOT_STUCK 3; row 4 Cy Park STUCK STALE_STATUS 16 |
| `extra_column.csv` | unknown columns `Source`, `Notes` (one in the middle, one at the end) | same 3 results as `reordered.csv`; file note names `Source` and `Notes` |
| `trailing_blank_column.csv` | every line ends in a comma, so the header has an empty 8th name | same 3 results as `reordered.csv`; 0 cell-count flags. Proposed: the empty column is dropped without being reported as an unknown column (not yet decided in DESIGN.md) |
| `date_formats.csv` | ISO, `12 Nov 2026`, `11/18/2026`, ambiguous, same-day-month, unreadable, future | rows 2, 3 STUCK 19; row 4 STUCK 13; row 5 STUCK 19 + `ambiguous_date`; row 6 STUCK 20, no flag; row 7 UNKNOWN_AGE + `unreadable_date` ("Nov 12th"); row 8 UNKNOWN_AGE + `future_date` |
| `blank_manager.csv` | blank and whitespace-only manager | rows 2, 3, 4 on Unassigned + `no_hiring_manager`: row 2 STUCK STALE_STATUS 21, row 3 NOT_STUCK 1, row 4 STUCK INTERVIEW_NOT_BOOKED 11; row 5 STUCK 21 on Mike Torres |
| `blank_date.csv` | blank and whitespace-only date, incl. Rejected | rows 2, 3, 4 UNKNOWN_AGE + `blank_date`; row 5 Rejected NOT_STUCK + `blank_date` |
| `exact_duplicates.csv` | the same row 3 times (rows 2, 4, 5) | row 5 kept, STUCK STALE_STATUS 19; rows 2 and 4 DUPLICATE_REMOVED + `exact_duplicate`; row 3 NOT_STUCK 2 |
| `conflicting_duplicates.csv` | same email + job, different values; email differs by case and a trailing space; a date tie | Rosa: row 5 kept (28 Nov, NOT_STUCK 3), row 2 removed. Tara: row 3 kept (30 Nov, NOT_STUCK 1, status goes backwards), row 4 removed. Tie Case: same date, later row 7 kept (STUCK STALE_STATUS 21, Unassigned), row 6 removed. All six rows carry `conflicting_duplicate` |
| `same_person_two_jobs.csv` | one email, two jobs (twice) | no duplicates; all 4 STUCK: row 2 14, row 3 ASSESSMENT_NO_CALL 19, row 4 11 (Unassigned), row 5 INTERVIEW_NOT_BOOKED 16 |
| `malformed_quote.csv` | row 3's score cell opens a quote (`"88`) that never closes, with a valid candidate before it and three after it | each line is its own row, none hidden. Row 2 Ava Stone STUCK ASSESSMENT_NO_CALL 11; row 3 Ben Cole NOT_STUCK 3 (broken row); row 4 Cleo Park STUCK STALE_STATUS 21; row 5 Dev Rao NOT_STUCK 4; row 6 Eli Fox Rejected NOT_STUCK, Unassigned. The report must name **line 3** as the broken quote |

Reconciliation (rows read = stuck + not stuck + unknown age + unclassified + duplicates removed):

| File | Read | Stuck | Not stuck | Unknown age | Unclassified | Dup removed |
|---|---|---|---|---|---|---|
| empty | 0 | 0 | 0 | 0 | 0 | 0 |
| header_only | 0 | 0 | 0 | 0 | 0 | 0 |
| reordered | 3 | 2 | 1 | 0 | 0 | 0 |
| extra_column | 3 | 2 | 1 | 0 | 0 | 0 |
| trailing_blank_column | 3 | 2 | 1 | 0 | 0 | 0 |
| date_formats | 7 | 5 | 0 | 2 | 0 | 0 |
| blank_manager | 4 | 3 | 1 | 0 | 0 | 0 |
| blank_date | 4 | 0 | 1 | 3 | 0 | 0 |
| exact_duplicates | 4 | 1 | 1 | 0 | 0 | 2 |
| conflicting_duplicates | 6 | 1 | 2 | 0 | 0 | 3 |
| same_person_two_jobs | 4 | 4 | 0 | 0 | 0 | 0 |
| malformed_quote | 5 | 2 | 3 | 0 | 0 | 0 |

The 20,000-row file is not stored here. Generate it with
`python3 scripts/make_big_csv.py <out.csv>`.
