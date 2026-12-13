$ python3 -m venv .venv
$ source .venv/bin/activate
$ pip install -r requirements-dev.txt
Successfully installed annotated-doc-0.0.5 annotated-types-0.7.0 anyio-4.12.1 certifi-2026.11.20 click-8.1.8 exceptiongroup-1.3.2 fastapi-0.128.8 h11-0.16.0 httpcore-1.0.9 httpx-0.28.1 idna-3.20 iniconfig-2.1.0 packaging-26.3 pluggy-1.6.0 pydantic-2.13.5 pydantic-core-2.46.5 pygments-2.21.0 pytest-8.4.2 starlette-0.49.3 tomli-2.5.0 typing-extensions-4.16.0 typing-inspection-0.4.2 uvicorn-0.39.0
WARNING: You are using pip version 21.2.4; however, version 26.0.1 is available.
You should consider upgrading via the '<clean copy>/.venv/bin/python3 -m pip install --upgrade pip' command.
$ python stuck.py data/sample.csv --as-of 2026-12-01
All 47 rows are accounted for: 21 stuck + 18 not stuck + 5 unknown age + 0 unclassified + 3 duplicates removed = 47.
No file-level problems.
  Dana Wu: 12 stuck, 2 to check -> stuck_report/dana-wu.html
  Mike Torres: 4 stuck, 4 to check -> stuck_report/mike-torres.html
  Unassigned: 5 stuck, 1 to check -> stuck_report/unassigned.html
Open stuck_report/index.html for the summary and data-quality report.
$ python stuck.py --help
usage: stuck.py [-h] [--as-of AS_OF] [--assessment-days ASSESSMENT_DAYS]
                [--interview-days INTERVIEW_DAYS] [--stale-days STALE_DAYS]
                [--out OUT] [--share-unassigned]
$ python -m pytest
tests/unit/test_report.py .....................................          [100%]

============================= 327 passed in 2.92s ==============================
