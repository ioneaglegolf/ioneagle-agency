# Layer 2 ingestion: normalize

`normalize.py` turns raw retrieval files into a write plan for the PERFORMANCE_DATA register. It does not write to any register itself: Marketing Operations loads the plan.

- Raw files: `/mnt/project-files/ioneagle-agency/data/raw/<Connector ID>/<YYYY-MM-DD>/<RET>.json`, written once and never edited.
- Plan output: `/mnt/project-files/ioneagle-agency/data/transformed/PLAN_<run>.json` (appends, updates, skips, reconciliation, retrieval_log, skipped_files).
- Record key: sha1(metric|channel|product|campaign|period_start|period_end|attribution|connector)[:16]. A new key is appended. The same value is skipped as a duplicate. A changed value from a newer retrieval is an update (a source restatement). An older retrieval is skipped as superseded.
- A missing value is never zero: unreadable sources become UNAVAILABLE or FAILED rows with a blank value, and so do ratios with a zero denominator.
- An OK raw file with no `parsed` object, such as an ad-hoc pull, is not loaded. It appears in `skipped_files` and in `retrieval_log` with 0 rows and the reason. Name it in the run's WORKFLOW_LOG row.
- Campaign sums are checked against account totals before a retrieval is loaded.

Run the self-test first (it must print PASS):

    python3 -I scripts/ingest/test_normalize.py
    python3 -I scripts/ingest/normalize.py --raw-dir <raw> --existing <perf.json> --since RET-YYYYMMDD-000 --out <plan.json>

Used by the scheduled "Daily data ingestion and scheduler watchdog" task (weekdays 06:05 MT). Zero Adspirer calls; the Monday health check saves the Amazon Ads raw file.
