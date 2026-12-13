# Golden results: data/sample.csv at --as-of 2026-12-01

`sample_2026-12-01.csv` was worked out by hand from DEFINITION.md, with DESIGN.md
for bucket names and the duplicate tie rule. No tool code was used.

## Rules applied
- Days stuck = 2026-12-01 minus status date. For a November date d that is 31 - d.
- Stuck when days are strictly more than: Assessment Completed 3, Interview Requested 5,
  New candidate / Send Assessment / Interview Scheduled / Offer Sent 7.
- Rejected is always NOT_STUCK. `days_stuck` is still filled in for information.
- Blank date on an open status: UNKNOWN_AGE, `days_stuck` blank.
- Slash dates are month first. Flagged ambiguous only if day-first gives a different valid date.
- Duplicate key = email + job title. Latest status date wins. On a tie, the later row wins.
  Both rows carry the flag. `kept_row` names the winner on both.
- Blank hiring manager: `no_hiring_manager`, listed under Unassigned.

## Totals (47 data rows)
| Bucket | Rows |
|---|---|
| STUCK | 21 (STALE_STATUS 13, ASSESSMENT_NO_CALL 6, INTERVIEW_NOT_BOOKED 2) |
| NOT_STUCK | 18 |
| UNKNOWN_AGE | 5 (rows 3, 4, 20, 45, 46) |
| UNCLASSIFIED | 0 |
| DUPLICATE_REMOVED | 3 (rows 5, 6, 25) |

21 + 18 + 5 + 0 + 3 = 47.

Stuck lists:
- Dana Wu: rows 2, 9, 15, 33, 34, 36, 37, 39, 41, 42, 43, 44 (12)
- Mike Torres: rows 7, 13, 26, 47 (4)
- Unassigned: rows 10, 18, 21, 22, 32 (5)
- Check these (UNKNOWN_AGE): Mike Torres rows 3, 4; Dana Wu rows 20, 46; Unassigned row 45

## Worked examples
**Row 9, Nia Brown, Send Assessment, `11/12/2026`.** Month first gives 12 Nov 2026.
Day first gives 11 Dec 2026, a different valid date, so the row is flagged `ambiguous_date`.
Days = 31 - 12 = 19. Send Assessment limit is 7. 19 > 7, so STUCK, STALE_STATUS.

**Row 14, Carla Patel, Assessment Completed, `2026-11-28`.** Days = 31 - 28 = 3.
Limit is 3 and the rule is strictly more than. 3 > 3 is false, so NOT_STUCK.
(Row 34, Lena Smith, same status on 27 Nov: 4 > 3, STUCK.)

**Rows 24 and 25, Tara Reyes, HVAC Technician.** Same email and job, so one application.
Row 24: New candidate, 30 Nov. Row 25: Offer Sent, 24 Nov. 30 Nov is later, so row 24
is kept even though the status goes backwards. Row 25 is DUPLICATE_REMOVED. Both carry
`conflicting_duplicate`. Row 24: days = 31 - 30 = 1, not > 7, so NOT_STUCK.

**Row 45, Eli Kim, Electrician, Offer Sent, blank date, blank manager.** Offer Sent is
an open status and the date is blank, so UNKNOWN_AGE with `blank_date`. No manager, so
`no_hiring_manager`, and it goes under Check these on the Unassigned list. Eli Kim's
other row (12, Office Assistant) is a different job, so it is not a duplicate.

**Rows 5 and 47, Hana Lee, HVAC Technician.** All seven cells are identical, so the
dates tie and the later row (47) is kept. Row 5 is DUPLICATE_REMOVED with
`exact_duplicate`. Row 47: `12 Nov 2026`, days = 31 - 12 = 19 > 7, so STUCK, STALE_STATUS.
