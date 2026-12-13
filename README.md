# Stuck candidates

Upload this week's applicant export from Discovered and get one list per hiring
manager of the candidates who are stuck: why they are stuck, how many days they
have waited, and the next step. Messy files are handled: blank cells, mixed date
formats, duplicates, extra or reordered columns, empty files and 20,000+ rows.
Every row is accounted for in a data-quality report.

What "stuck" means is in [DEFINITION.md](DEFINITION.md). The detailed rules are in
[docs/DESIGN.md](docs/DESIGN.md).

## Set up (once)

You need Python 3.9 or newer. From this folder:

```
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
```

`requirements.txt` is enough to run the tool. `requirements-dev.txt` adds the test tools.

## Use the web page

```
uvicorn app.main:app
```

Open http://127.0.0.1:8000, choose the CSV export, check the as-of date and press
"Find stuck candidates". Your file is processed in memory and not stored.
Each manager's list has a "Copy list for email" button. Stop the page with Ctrl+C.

## Use the command line

```
python stuck.py data/sample.csv --as-of 2026-12-01
```

This writes one HTML page per manager, plus `index.html`, into `stuck_report/`.
Options: `--out FOLDER`, `--assessment-days`, `--interview-days` and `--stale-days`.
Run `python stuck.py --help` for details.

## Email (optional, off by default)

The page can email each list, but nothing is sent unless `EMAIL_ENABLED=true` is set.
Without it, every send is a dry run that shows what would be sent. The settings are
listed in [.env.example](.env.example). The tool reads them from the environment
only, so export them in the terminal before starting the page:

```
export EMAIL_ENABLED=true
export SMTP_HOST=smtp.yourcompany.com
export SMTP_PORT=587
export SMTP_USER=...
export SMTP_PASSWORD=...
export SMTP_FROM=hiring@yourcompany.com
uvicorn app.main:app
```

Never put a real password in a file in this folder.

## Run the tests

```
python -m pytest
```

`tests/unit/` tests each module, `tests/integration/` tests the web app, the
command line and whole files, and `tests/golden/` holds the hand-worked answer for
`data/sample.csv`.

## Check the running page against every test file

Start the page in one terminal (`uvicorn app.main:app`), then in another:

```
source .venv/bin/activate
python scripts/make_all_file_tester.py
python scripts/check_app.py
```

The first command writes a 20,000-row file that covers every rule, plus its expected
answer, into `data/`. Those files are generated, so they are not committed.

## Folders

| Folder | What is in it |
|---|---|
| `stuck_tool/` | the core: reading the file, dates, duplicates, rules, report, email |
| `app/` | the web page (`app/main.py`, `app/static/index.html`) |
| `templates/` | the email templates |
| `tests/` | `unit/`, `integration/`, `golden/` |
| `fixtures/` | small messy CSVs, one per problem, with their expected results |
| `data/` | `sample.csv`, the customer's sample export |
| `scripts/` | test-file generators and the live check |
| `docs/` | the brief, the design and the build plan |
| `prompts/` | the prompts used to build this |
| `evidence/` | test output and screenshots |
| `logs/` | raw agent logs |
