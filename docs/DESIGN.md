# Design (companion to DEFINITION.md)

## 1. Status mapping (every status in data/sample.csv)
| Status | Rows | Case |
|---|---|---|
| Assessment Completed | 9 | ASSESSMENT_NO_CALL |
| Interview Requested | 4 | INTERVIEW_NOT_BOOKED |
| New candidate | 5 | STALE_STATUS |
| Send Assessment | 9 | STALE_STATUS |
| Interview Scheduled | 10 | STALE_STATUS |
| Offer Sent | 6 | STALE_STATUS |
| Rejected | 4 | NOT_STUCK |
| Blank or any other value | 0 | UNCLASSIFIED (see 3) |

All of these except Rejected become NOT_STUCK while they are under their limit, or UNKNOWN_AGE when there is no usable date. Assessment Completed and Interview Requested never fall into STALE_STATUS.

## 2. What each list entry says
| Case | Reason | Next action |
|---|---|---|
| ASSESSMENT_NO_CALL | Finished the assessment N days ago (score S). Nobody has called yet. | Call to go over the result and invite to interview, or reject. |
| INTERVIEW_NOT_BOOKED | Invited to interview N days ago and hasn't booked a time. | Send a reminder with the booking link, or call. |
| STALE_STATUS, New candidate | New applicant for N days, not reviewed. | Review the application. Send the assessment or reject. |
| STALE_STATUS, Send Assessment | At "Send Assessment" for N days. | Check the assessment went out. Resend it or follow up. |
| STALE_STATUS, Interview Scheduled | Interview set N days ago and no outcome recorded. | Record the outcome: move forward or reject. |
| STALE_STATUS, Offer Sent | Offer out for N days with no answer. | Follow up for a yes or no. |
| UNKNOWN_AGE ("Check these") | Status is X, but the status date is blank, unreadable ("…") or in the future. | Fix the status date in Discovered. |

**"Check these" section** on each manager's list holds two kinds of entry:
- UNKNOWN_AGE rows, using the text above.
- Conflicting duplicates. The kept row is shown, with every row it replaced, and the line "Kept row N: <reason from dedupe>". This is display only: the kept row stays in its own bucket, and the totals do not change. Exact repeats are not shown here, because there is nothing to check.

Entries are sorted by days stuck, longest first. A candidate with other applications gets a note, for example "also applied for Plumber".

## 3. Buckets and reconciliation
Each input row ends up in **exactly one** bucket:

| Bucket | Rows in it |
|---|---|
| STUCK | ASSESSMENT_NO_CALL + INTERVIEW_NOT_BOOKED + STALE_STATUS |
| NOT_STUCK | Rejected, or under the limit |
| UNKNOWN_AGE | A stuck-eligible status with no usable date |
| UNCLASSIFIED | A blank or unknown status, or an entirely blank row. The tool cannot judge these. |
| DUPLICATE_REMOVED | The losing row of a duplicate pair |

**rows read = stuck + not stuck + unknown age + unclassified + duplicates removed.** The summary prints this sum and shows a visible error if it does not add up.

The buckets are checked in this order: entirely blank row → duplicate loser → blank or unknown status → Rejected → no usable date → over the limit or not.

**Flags are separate from buckets.** A row can carry any number of flags and still sits in one bucket. The data-quality report lists each flag with its CSV row number (header = row 1) and a plain reason:
- blank date
- unreadable date (with the raw text)
- future date
- ambiguous date
- day-first date
- unknown status
- no hiring manager
- no name and no email
- score is not a number
- too many or too few cells
- conflicting duplicate
- exact duplicate

File-level notes:
- unknown columns found
- Hiring Manager column missing
- the file may use day-first dates
- values found under a column with no name
- columns that appear twice
- empty lines skipped
- not UTF-8
- NUL bytes removed

**Duplicates.** The key is the email plus the job title, both lowercased and trimmed. If there is no email, the name plus the job title is used instead.
- **Exact repeat** (for example, Hana Lee). One row is kept, and the report lists both row numbers.
- **Repeat with different values** (for example, Rosa Lopez / Plumber, or Tara Reyes / HVAC). The row with the latest status date is kept. On a tie, or if no row has a usable date, the row that appears later in the file is kept. The report shows **both rows in full** and marks which one was kept and why.

**Empty file** (header only, or 0 bytes): the summary says "0 rows read" and no lists are produced. Exit code 0.

## 4. Data model (Pydantic v2, `CandidateRow`)
| Field | Type | Handling |
|---|---|---|
| row_number | `int` | CSV line number, used in every message. |
| candidate_name | `str \| None` | Trimmed. Blank becomes None. |
| email | `str \| None` | Trimmed and lowercased. Blank becomes None. The format is not validated. |
| job_title | `str \| None` | Trimmed. Blank becomes None. |
| hiring_manager | `str \| None` | Blank becomes None, and the row goes on the Unassigned list. |
| status_raw | `str \| None` | The original text, kept for reporting. |
| status | `Status` enum `\| None` | Trimmed and matched against the known list, ignoring case. Unknown becomes None, and the row is flagged. |
| status_date | `date \| None` | Set by the custom validator (section 5). |
| date_ambiguous | `bool` | |
| assessment_score | `float \| None` | Optional. A trailing "%" is stripped. Anything that isn't a number becomes None, and the row is flagged. |
| flags | `list[str]` | |

- A `mode="before"` validator on every field turns blank strings into None, so blanks never raise an error.
- No row is ever rejected or dropped. When a field can't be read, it becomes None and the row gets a flag.
- **Columns.** Headers are matched by name, ignoring case, spaces and underscores, so column order does not matter. Unknown columns are ignored and named in the report. A column with no header name, for example when every line ends in a comma, is dropped without a report. If any row has a value in that column, the report says so. If the Status or Status Date column is missing, the tool stops with a plain-English error and exit code 2. If the Hiring Manager column is missing, the tool warns and puts every row on the Unassigned list.

## 5. Dates
Pydantic does not read all of these formats on its own, so a custom validator tries them in order:
1. `2026-11-10`
2. `12 Nov 2026`
3. `11/18/2026`, month first

A slash date is flagged as ambiguous when it is also a valid day-first date that gives a different result. For example, 11/12/2026 is flagged and 11/11/2026 is not. A slash date that is only valid day first, such as 18/11/2026, is read day first and flagged as day-first. The report then adds one warning for the whole file: it may use day-first dates, so the month-first reading of its other slash dates, especially any flagged as ambiguous, should be checked.

A date that matches no format becomes None and is flagged with its raw text.

## 6. Setup (must run in under 10 minutes)
- `requirements.txt` contains `pydantic==2.13.5`, the only third-party package. Python 3.9 or newer is needed, and macOS ships 3.9.6.
- The README command:
  `python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt && python stuck.py data/sample.csv --as-of 2026-12-01`
- **Clean-environment test (recorded as evidence).** Delete `.venv`, create a fresh one, install, run on `data/sample.csv`, and save the terminal output and timings.

## 7. Performance
- **Target:** a generated 20,000-row file with messy rows mixed in finishes in under 10 seconds end to end.
- **How it is measured:** `time python stuck.py big.csv`, run 3 times. The median is reported.
