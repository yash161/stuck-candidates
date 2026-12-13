# Definition of "stuck" (written before building)

**Problem.** Every Monday the office manager spends two hours finding stalled candidates in a Discovered export and emailing each hiring manager a list. The tool does both jobs.

**Rules.** Every application gets exactly one case.

| Case | Statuses | Stuck when days stuck is more than |
|---|---|---|
| ASSESSMENT_NO_CALL | Assessment Completed | 3 days (assumption) |
| INTERVIEW_NOT_BOOKED | Interview Requested | 5 days (assumption) |
| STALE_STATUS | New candidate, Send Assessment, Interview Scheduled, Offer Sent | 7 days (customer: "more than a week") |
| NOT_STUCK | Rejected, or any of the statuses above while under its limit | |
| UNKNOWN_AGE | Any status above except Rejected, when the status date is blank, unreadable, or in the future | |

Each limit is a setting the user can change. "More than" is strict, so with a 7-day limit, day 7 is not stuck and day 8 is. UNKNOWN_AGE candidates appear on the manager's list under "Check these".

**Days stuck** = as-of date minus status date, in calendar days. The `--as-of YYYY-MM-DD` flag sets the as-of date and defaults to today. The demo uses 2026-12-01 because the sample's dates end on 30 Nov.

**Key assumptions**
- Slash dates are read month first (US). A date that could be read either way, such as 11/12/2026, is flagged. A date that only works day first, such as 18/11/2026, is read day first and flagged, and the report warns that the file may use day-first dates.
- A candidate with no hiring manager goes on an "Unassigned" list for the office manager.
- If the same email and job appear twice, the row with the latest status date is kept. Both rows are shown in the report, along with which one was kept. This holds even when the status goes backwards: in the sample, Tara Reyes is kept as New candidate (30 Nov) rather than Offer Sent (24 Nov). Every such conflict is flagged, and the candidate also appears under "Check these" on the manager's list with both rows and which one was kept. The totals do not change.
- Applying for two jobs counts as two applications, not a duplicate.

**Questions for the customer**
1. Who does the follow-up: the hiring manager or the office manager?
2. What status comes after Offer Sent (for example, Hired), and is Offer Sent still open until then?
3. Are 3 days (assessment) and 5 days (interview booking) the right limits?
4. If an invited candidate never books, when should the application be closed?
