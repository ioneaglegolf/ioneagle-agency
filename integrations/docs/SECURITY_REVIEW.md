# Security review: ioneagle-mcp (for Scott's approval)

Reviewed 2026-12-13 by the building session (not independent). Scope: `integrations/`,
`execution/hooks/pretool_bypass_guard.py`, the catalog/recurring-authorization additions to the
Layer 3 guard. Decision requested: approve the design and test results so connectors can be
provisioned and staged. **Approving this does not turn on live writes**; each connector's first live
write is a separate approval.

## 1. Requirement → control
| Requirement | Control | Evidence (test) |
|---|---|---|
| Explicit input/output schemas | every tool declares both; `additionalProperties: false` mandatory; unknown schema keywords rejected at startup; output validated before return; MCP `outputSchema` published | `test_schema_registration_is_strict`, `test_output_schema_enforced`, `test_list_and_call_over_stdio` |
| Authentication | official flows only: Google service account / OAuth refresh, LWA refresh token, Buffer API key, Instagram long-lived token | `test_sheets_read_with_oauth_refresh…`, `test_sp_api_dry_run…` |
| Authorization | separate read and write servers; caller matrix; specialist agents never get write tools; channel/register allowlists; forbidden fields (price, APPROVAL_QUEUE) | `test_profile_separation`, `test_unknown_caller_denied`, `test_agent_matrix_and_agent_files`, `test_scoped_write_refusals` |
| Input validation | patterns for every ID, enums for metrics/registers/statuses, length caps, path traversal and host restriction, formula-injection refusal, content roots | `test_invalid_inputs…`, `test_write_inputs_validated` |
| Rate limits | persistent local windows below platform limits; Retry-After, Buffer `RateLimit`, Meta usage headers and GA4 `propertyQuota` feed local blocks | `test_local_window_and_daily_quota`, `test_buffer_ratelimit_header_zero_blocks`, `test_long_retry_after…` |
| Structured errors | 17 fixed codes with `retryable` and `details` | all tests assert codes |
| Audit logging | one hash-chained line per call (input sha256, outcome, timings, source timestamp); writes also in the guard ledger | `test_every_call_audited…` (tamper detected) |
| Source + execution timestamps | `meta.source.source_timestamp` from the platform (sentAt, modifiedTime, Last-Modified, lastUpdatedDate) or null; `started_at`, `executed_at` | `test_read_success_envelope…` |
| Timeouts | per-request timeout, overall deadline, per-tool wall clock | `test_tool_timeout`, `test_http_deadline` |
| Bounded retries | max attempts, truncated exponential backoff with jitter, reads only; writes retried only if certainly not processed | `test_retry_attempts_are_bounded`, `test_server_error_after_write…` |
| Idempotent writes | execution key single-use in the ledger, identical-payload block, live duplicate check before every write, Sheets row-ID check | `test_same_execution_key…`, `test_live_duplicate_post…`, `test_register_row_id…` |
| Secret management | references only; files must be 0600 and outside repo; config refuses secret fields; Redactor scrubs output, errors and audit | `test_insecure_secret_file…`, `test_secret_inside_repo…`, `test_secrets_redacted…`, `test_status_never_exposes…` |
| Approval for writes | guard checks status, approver Scott, owner source, expiry, action type, target, content sha256, verbatim text, execution key, Compliance PASS, injection scan | `test_approval_problems_deny…` (7 cases), `test_text_must_be_verbatim…`, `test_injected_instruction…` |
| No bypass via alternate endpoints | write tools read APPROVAL_QUEUE live (snapshot refused); PR #8 hook gates claude.ai connector write tools; new hook blocks direct API calls, remote shells, secret reads, env dumps and policy edits | `test_snapshot_refused…`, `BypassHook` tests |
| Dry run / test environments | `dry_run` default on every write; SP-API uses Amazon's VALIDATION_PREVIEW; website tool can only prepare | `test_dry_run_runs_full_preflight…`, `test_website_deploy_never_writes` |

## 2. Findings and residual risks
| # | Severity | Finding | Recommendation |
|---|---|---|---|
| F1 | **High → partly mitigated 2026-12-13** | APPROVAL_QUEUE is an ordinary Google Sheet. Anything with edit access, including the claude.ai Sheets connector that Operations uses, can type a row saying "Approved, Scott, owner:decision-card". The guard cannot tell who typed it. | Before any live write: (a) protect columns F, J, N, R (Approver, Status, Approved at, Approval source) of APPROVAL_QUEUE so only Scott can edit them; (b) give the integration's Google identity **Viewer** only on APPROVAL_QUEUE. Later option: check Drive revision authorship of the row. **Verified 2026-12-13 17:30Z:** F, J, N, R on tab `Register` are protected with Scott's Google account as sole editor. That blocks every other identity, including the future integration service account. It does **not** block the claude.ai Sheets connector, because the connector is signed in as that same account (Sheets reports `requestingUserCanEdit: true`). Added in this PR: the bypass hook now denies, in repo sessions, any Sheets connector write that sets or changes F/J/N/R of APPROVAL_QUEUE, and any later change to A, C, G, I, M, O, P, Q (approval ID, target, spend cap, expiry, action type, content hashes, execution keys, Compliance review: every value the guard binds to; they can be set only when a Pending request row is appended). Tools may update only B, D, E, H, K, L. Clear/format/protection changes on the file are denied. Remaining gap: sessions outside this repo. To close fully: approve from a separate Google account that alone edits F/J/N/R. |
| F2 | Medium | The guard and hooks only run in sessions started on this repo. Other sessions (project chat, other threads) still have the claude.ai Buffer `create_post`, Instagram reply/DM and Drive write tools without the guard. | Once a connector's MCP write path is approved, turn off that connector's write tools in claude.ai settings, or keep Layer 3 writes in repo sessions only. |
| F3 | Medium | The bypass hook is pattern matching, not a sandbox; obfuscated commands could evade it. | The real boundary is that credentials exist only in the MCP server's secret files and live writes need two switches. Keep secrets as `file:`/`keyring:` references (default), never `env:` in long-running sessions. |
| F4 | Medium | Platform details not yet verified against live accounts: Buffer GraphQL field names, Instagram API version and insights metric names, SP-API rate numbers. | Staging checks in SETUP §5 (including `buffer_check_schema`) are mandatory before enabling each connector. |
| F5 | Low | Hash chains detect edited or deleted middle lines but not removal of the newest lines. | Ops copies the ledger's last hash into WORKFLOW_LOG each day (anchoring). |
| F6 | Resolved | PR #8 guard counted any STARTED event as an executed payload, so a reviewed retry after a definite rejection was refused. Fixed on the PR #8 branch (a20e740); reviewed retries now pass, SUCCEEDED payloads still never resend. | Covered by `test_platform_rejection_is_recorded_and_needs_review_to_retry`. |
| F7 | Low | Credential renewal is manual (Instagram 60-day token). | `integration_status` warns 7 days ahead; the daily health check can read it. |
| F8 | Info | No Amazon Ads write tool, no Instagram DM tool, no Drive write tool, no Invideo tool: intentional (DEC-007, customer data, existing guarded connectors). | — |

## 3. What is shipped vs deployed
- Shipped (in the PR): code, tests, docs, example config, the bypass hook in `.claude/settings.json`,
  catalog entries for the new tool names, `register.append_row` action, RA-003 **Proposed** (inactive).
- Not shipped: `.mcp.json` (servers are not registered), credentials, any `live_writes: true`.
- Merging activates only the bypass hook for repo sessions. It denies `curl` to platform APIs and edits
  of policy files from inside a session; normal work is unaffected (`BypassHook.test_allows_normal_work`).

## 4. Approval checklist for Scott
1. Approve this review and the test results (54/54 integration, 38/38 guard).
2. Protect APPROVAL_QUEUE columns F, J, N, R (F1). Required before any live write.
3. Choose which connectors to provision first (recommended: Sheets read, then Buffer).
4. Later, per connector: staging checks pass, then a separate approval to set `live_writes: true`.
