# Build plan (draft for review; follows DEFINITION.md and DESIGN.md)

Row numbers are CSV line numbers. The header is row 1.

## 1. Messy-data cases

### From Brief.md
| # | Case | Bucket | Flag | Data-quality report line |
|---|---|---|---|---|
| 1 | Blank hiring manager | Classified normally; listed under **Unassigned** | `no_hiring_manager` | `Row 8: no hiring manager. Listed under Unassigned.` |
| 2 | Blank status date | UNKNOWN_AGE (NOT_STUCK if Rejected) | `blank_date` | `Row 3: status date is blank. Can't tell how long they've waited.` |
| 3 | Dates in 3 formats (ISO, `12 Nov 2026`, `11/18/2026`) | Classified normally | none | none (parsed silently) |
| 4 | Slash date readable both ways (`11/12/2026`) | Classified normally, read month first | `ambiguous_date` | `Row 9: date "11/12/2026" could be 12 Nov or 11 Dec. Read as 12 Nov 2026 (month first).` |
| 5 | Date in no known format (`Nov 12th`, `2026/13/45`) | UNKNOWN_AGE (NOT_STUCK if Rejected) | `unreadable_date` | `Row N: date "Nov 12th" could not be read.` |
| 6 | Exact duplicate row | DUPLICATE_REMOVED (one copy) | `exact_duplicate` | `Rows 5 and 47: identical. Kept row 47.` |
| 7 | Same email and job, different values | DUPLICATE_REMOVED (older row) | `conflicting_duplicate` | `Rows 6 and 48 (Rosa Lopez, Plumber) disagree. Kept row 48, latest date 28 Nov.` followed by both rows in full |
| 8 | Same person, two or more jobs | Each application classified on its own | none | none. The manager list notes `also applied for Plumber`. |
| 9 | Columns in a different order | Classified normally | none | none |
| 10 | Extra column the tool doesn't know | Classified normally | file-level | `Ignored unknown column(s): "Source", "Notes".` |
| 11 | Empty file (0 bytes) | no rows | file-level | `File is empty: 0 rows read.` Exit code 0. |
| 12 | Header only | no rows | file-level | `File has a header but no candidates: 0 rows read.` Exit code 0. |
| 13 | Very large file (10,000+ rows) | per row | none | Summary line only. Covered by the performance test. |

### Found in sample.csv or likely in real exports
| # | Case | Bucket | Flag | Data-quality report line |
|---|---|---|---|---|
| 14 | Status case or spaces differ (`new candidate `) | Classified normally | none | none |
| 15 | Unknown status (`On Hold`) | UNCLASSIFIED | `unknown_status` | `Row N: status "On Hold" is not one the tool knows. Not classified.` |
| 16 | Blank status | UNCLASSIFIED | `blank_status` | `Row N: status is blank. Not classified.` |
| 17 | Status date after the as-of date | UNKNOWN_AGE (NOT_STUCK if Rejected) | `future_date` | `Row N: status date 5 Jan 2027 is after the as-of date 1 Dec 2026.` |
| 18 | Score is not a number (`n/a`) | Classified normally, score shown as blank | `bad_score` | `Row N: assessment score "n/a" is not a number. Left blank.` |
| 19 | Blank score (many sample rows) | Classified normally | none | none (the score is optional) |
| 20 | No name and no email | Classified normally | `no_identity` | `Row N: no name and no email. Listed as "(unnamed)". Duplicate check skipped.` |
| 21 | Too many or too few cells | Classified from the cells present | `wrong_cell_count` | `Row N: has 9 cells, expected 7. Extra cells ignored.` |
| 22 | Entirely blank row (`,,,,,,`) | UNCLASSIFIED | `blank_row` | `Row N: row is empty.` |
| 23 | Status or Status Date column missing | Run stops. Exit code 2. | file-level | `Can't run: no "Status Date" column found. Columns seen: ...` |
| 24 | Hiring Manager column missing | Every row goes under Unassigned | file-level | `No "Hiring Manager" column. Everyone is listed under Unassigned.` |
| 25 | Header spelled differently (`status_date`, `STATUS DATE`) | Classified normally | none | none |
| 26 | Excel UTF-8 BOM before the first header | Classified normally | none | none (the BOM is stripped) |
| 27 | Not UTF-8 (Windows-1252 export) | Classified normally | file-level | `File was not UTF-8. Read it as Windows-1252.` |
| 28 | Email differs only by case or spaces | Treated as the same person | (as in 6 or 7) | (as in 6 or 7) |
| 29 | Duplicate where the email is missing | Key falls back to name + job | (as in 6 or 7) | (as in 6 or 7) |
| 30 | Rejected with a blank or bad date | NOT_STUCK | `blank_date` or `unreadable_date` | the line from 2 or 5 |
| 31 | Days stuck exactly at the limit (7) | NOT_STUCK | none | none (the limit is strict) |
| 32 | Name with a comma, quoted (`"Smith, Jr."`) | Classified normally | none | none |
| 33 | Windows line endings, no final newline (sample.csv) | Classified normally | none | none |

Sample facts to pin in tests:
- 10 rows have no hiring manager, all of them Electrician.
- 5 rows have a blank date: 3, 4, 20, 45, 46.
- 1 ambiguous date: row 9.
- Exact duplicates: rows 5 and 47.
- Conflicting duplicates: rows 6 and 48 (row 48 kept), rows 24 and 25 (row 24 kept).

**Note on the approved rule.** "Latest date wins" keeps Tara Reyes as New candidate (30 Nov) over Offer Sent (24 Nov), so her status goes backwards. The rule stays as approved. The conflict flag makes it visible to the office manager.

## 2. File structure
Updated for the current layout. The original draft listed only the CLI; the web app, email and the test split came later.
```
stuck.py                  3-line entry point: python stuck.py <csv> [--as-of] [--out]
stuck_tool/
  config.py               Settings: thresholds (3/5/7), as_of date; parse_settings for the CLI and the app
  models.py               Pydantic CandidateRow, Status / Case / Bucket / Flag enums, Result types
  loader.py               read file (encoding, BOM, empty), map headers, track row numbers, file-level notes
  dates.py                parse_date(text) -> (date | None, ambiguous, flag)
  dedupe.py               group by key, pick kept row, emit duplicate records
  classify.py             one row -> (Bucket, Case, days_stuck, reason, next_action)
  pipeline.py             loader -> dedupe -> classify in one call
  report.py               per-manager lists, data-quality report, summary and reconciliation
  emails.py, mailer.py    "Email this list": message builder; dry-run and SMTP mailers
  cli.py                  argparse, exit codes
app/main.py               FastAPI web app (also the Vercel entry point); app/static/index.html is the page
templates/                email templates
requirements.txt          runtime: pydantic, fastapi, uvicorn
requirements-dev.txt      test tools: pytest, httpx
fixtures/                 one small CSV per case
data/sample.csv           the customer's sample export
scripts/                  make_big_csv.py, make_all_file_tester.py, check_app.py
tests/unit/               test_config, test_models, test_dates, test_loader, test_dedupe,
                          test_classify, test_report, test_email
tests/integration/        test_app, test_send_api, test_cli, test_fixtures, test_golden,
                          test_all_file_tester, test_performance
tests/golden/             hand-worked results for data/sample.csv
```

**Output format (decided).**
- One HTML page per manager, plus one for Unassigned, written with inline styles so it pastes cleanly into an email.
- One `index.html` with the summary, the reconciliation and the data-quality report.
- `.eml` drafts are optional and only added at the end if there is time.
- The tool never sends anything.

**Build priority (decided).** The 13 brief cases come first, then the sample facts, then the extra cases.

## 3. Test plan
One fixture and one named test per case. The test checks the bucket, the flag and the report line.

| Case | Test | Fixture |
|---|---|---|
| 1 | `test_blank_hiring_manager_goes_to_unassigned` | `blank_manager.csv` |
| 2 | `test_blank_date_is_unknown_age` | `blank_date.csv` |
| 3 | `test_three_date_formats_parse` | `date_formats.csv` |
| 4 | `test_ambiguous_slash_date_flagged_month_first` / `test_same_day_month_not_ambiguous` | `date_formats.csv` |
| 5 | `test_unreadable_date_is_unknown_age_with_raw_text` | `bad_dates.csv` |
| 6 | `test_exact_duplicate_removed_once` | `duplicates.csv` |
| 7 | `test_conflicting_duplicate_keeps_latest_and_shows_both` / `test_conflict_tie_keeps_later_row` | `duplicates.csv` |
| 8 | `test_same_person_two_jobs_not_duplicate` | `duplicates.csv` |
| 9 | `test_reordered_columns` | `reordered.csv` |
| 10 | `test_unknown_column_ignored_and_reported` | `extra_column.csv` |
| 11 | `test_zero_byte_file` | `empty.csv` |
| 12 | `test_header_only_file` | `header_only.csv` |
| 13 | `test_20k_rows_under_10_seconds` | generated by `scripts/make_big_csv.py` |
| 14 | `test_status_case_and_whitespace` | `status_variants.csv` |
| 15 | `test_unknown_status_unclassified` | `status_variants.csv` |
| 16 | `test_blank_status_unclassified` | `status_variants.csv` |
| 17 | `test_future_date_is_unknown_age` | `bad_dates.csv` |
| 18, 19 | `test_bad_score_blank_and_flagged` / `test_blank_score_ok` | `scores.csv` |
| 20 | `test_no_name_no_email_flagged_not_dropped` | `identity.csv` |
| 21 | `test_wrong_cell_count_flagged` | `ragged.csv` |
| 22 | `test_blank_row_unclassified` | `ragged.csv` |
| 23 | `test_missing_status_date_column_exits_2` | `no_date_column.csv` |
| 24 | `test_missing_manager_column_all_unassigned` | `no_manager_column.csv` |
| 25 | `test_header_name_variants` | `header_variants.csv` |
| 26, 27 | `test_bom_stripped` / `test_windows_1252_fallback` | `bom.csv`, `cp1252.csv` |
| 28, 29 | `test_email_case_dedupe` / `test_dedupe_falls_back_to_name` | `duplicates.csv` |
| 30 | `test_rejected_without_date_not_stuck` | `blank_date.csv` |
| 31 | `test_boundary_day_7_not_stuck_day_8_stuck` (plus the 3-day and 5-day limits) | built in the test |
| 32, 33 | `test_quoted_comma_name` / `test_crlf_no_trailing_newline` | `quoting.csv` |
| Sample | `test_sample_golden` | `sample.csv` with `--as-of 2026-12-01` |

**Reconciliation on every fixture.** `test_reconciliation[<fixture>]` is parametrized over every file in `fixtures/` and the generated big file. It asserts:

`rows read == stuck + not_stuck + unknown_age + unclassified + duplicates_removed`

It also asserts that rows read equals the number of data lines in the file, counted independently with the `csv` module. That way the loader can't miscount on its own.

**Golden sample.** I work out the expected bucket for each of the 47 sample rows by hand, as of 2026-12-01, before the classifier exists. `test_sample_golden` then checks the tool against that hand-made list.

## 4. What can run in parallel
**Step 0 (blocks everything, small, done first by me):** `models.py` and `config.py`. These fix the enums, the `CandidateRow` fields, the `Settings` and the result types every module passes along.

**Step 1 (parallel after step 0).** Each item has its own tests and needs only the step 0 types:
- A: `dates.py` and `test_dates.py`
- B: `loader.py` and `test_loader.py`, plus the loader fixtures
- C: `dedupe.py` and `test_dedupe.py`. It needs parsed dates, so its tests build `CandidateRow` objects directly instead of waiting for A.
- D: `classify.py` and `test_classify.py`. Its tests build rows directly, including the boundary tests.
- E: all CSV fixtures, `scripts/make_big_csv.py` and the hand-made sample golden list
- F: `report.py` and `test_report.py`. Starts once the output format is decided. Its tests use hand-built results.

**Step 2 (needs all of step 1):** `cli.py`, then `test_end_to_end.py`, the reconciliation tests over every fixture and `test_sample_golden`.

**Step 3 (needs step 2):** the performance run, the clean-environment install test and the README.

I review each piece against DESIGN.md before it is merged into step 2.
