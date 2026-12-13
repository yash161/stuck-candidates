Forward Deployed AI Engineer: Practical Exercise
Discovered | Step 3 of our hiring process
Thanks for doing the assessments. This exercise shows us how you actually work: how you scope a request, how you drive an AI coding agent, how you check your own work and what you do with feedback.
The short version
Build a working tool for a customer request (below), using your own AI coding agent (Claude Code, Codex or similar).
Submit four things: the working result, a short write-up, your raw, unedited agent session logs, and a short video of your setup.
Get one round of feedback from us, then submit a revised version. What you do with the feedback counts as much as the first version.
Time: plan on 4 to 6 hours of your time. You have 5 calendar days for the first version and 3 days for the revision.
The customer request
One of our customers, a 60-person home services company, sends us this message:
"Every Monday our office manager exports last week's applicants from Discovered to a spreadsheet, then spends two hours figuring out which candidates are stuck: who finished the assessment but nobody called, who was invited to interview but never booked, and who has been sitting in one status for more than a week. Then she emails each hiring manager their list. Can you make this go away?"
What to build
A small, robust tool that takes the customer's weekly export and produces each hiring manager's "stuck candidates" list, ready to send.
Input: a CSV export. Use the sample file we send with this exercise. You may also create extra test files.
Output: one list per hiring manager, showing each stuck candidate, why they are stuck, how many days they have been stuck, and the suggested next action. Output can be an email draft, an HTML page or a file: your choice, but say why.
Rules: you decide what "stuck" means, starting from the customer's message. Write your definition down before you build.
Any language and stack. It must run on our machine from your instructions in under 10 minutes.
What "robust" means here
Real exports are messy. Your tool should cope with, and tell the user about:
Missing or blank fields (no hiring manager, no status date)
Dates in more than one format
Duplicate candidates and the same person applying to two jobs
Columns in a different order, or an extra column the tool has never seen
An empty file, and a very large file (10,000+ rows)
What to submit
The result: a link to a repository (or a zip) with the code and a README that says how to run it.
Your definition of "done": the few sentences you wrote before building, and any questions you would have asked the customer.
Evidence you checked your own work: test output, screenshots or a short screen recording showing it running against normal and messy input.
Raw agent session logs: the full, unedited transcripts or exported logs from your AI agent sessions. Do not clean them up. We want to see how you direct the agent, how you split up the work, and what you do when it goes wrong.
A short note (half a page): what you would build next if this were a real customer, and what part of this could be reused for our other 200 customers.
Your setup video: the link, plus your GitHub, personal website and X links if you didn't give them when you applied.
Final step: show us your setup
After you finish the build, record a short screen video, about 5 to 10 minutes, and send us the link (Google Drive, Loom or unlisted YouTube, set so anyone with the link can view it). Talk us through it in your own words:
Show the tool you built running, and the agents and tools you used to build it.
Walk us through your everyday setup and how you like to work.
Please answer these in the video, and also in a line or two each in your submission email:
What operating system do you use day to day?
What machine do you build on? Rough specs are fine.
Which AI coding agents do you use?
Do you use anything to run or coordinate several agents at once, beyond your code editor? If so, what is it, and how do you use it?
Do you happen to have a GitHub account, a personal website or an X account? If so, what are they?
There are no right answers here. We want to see how you really work.
How we will review it
Problem framing: did you find the real problem and define "done" clearly?
Agent fluency: do the logs show you directing the agent well, running work in parallel and catching its mistakes?
Self-verification: did you test edge cases and show evidence, before anyone asked?
Robustness: does it handle the messy cases above without crashing or silently dropping data?
Plain-English communication: could the customer's office manager follow your README and note?
Response to feedback: in the revision, did you take the feedback, push back where you disagreed, and get better?
Reuse thinking: did you spot what would repeat across customers?
Setup and curiosity: how you work day to day, and what you build and share in public.
Ground rules
Use any AI tools you like. That is the point.
Do the work yourself. Do not have another person do it for you.
Do not use real personal data. The sample file is made up.
Questions are welcome. Asking good questions counts in your favor. Reply to the email that sent you this exercise.
You keep ownership of what you build. We use it only to evaluate your application.
