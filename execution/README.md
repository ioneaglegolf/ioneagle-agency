# Layer 3: controlled execution

- `guard/`: authorization guard (`guard.py`), hash-chained ledger (`ledger.py`), workflow stage gate (`workflow.py`), executors for website deploy/rollback and social duplicate/live checks (`executors.py`), CLI (`cli.py`).
- `hooks/`: PreToolUse ticket enforcement and PostToolUse result logging (registered in `.claude/settings.json`).
- `policy/`: action catalog, spend caps, recurring authorizations.
- `workflows/`: stage definitions (`workflows.json`) and diagrams (`WORKFLOWS.md`).
- `docs/`: operating manual, security and approval policy.
- `tests/`: `test_guard.py` (Step 1 and Step 9; must print PASS), `apr005_live_guard_test.py` (guard against the real APR-005 posts).

Run: `python3 -I execution/tests/test_guard.py`
