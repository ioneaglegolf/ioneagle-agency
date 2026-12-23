# Test results

Run: 2026-12-23, Python 3.13.18, mcp 2.3.0, google-auth 2.63.5, container (no network to platforms: all platform calls scripted).

```
$ python3 -I integrations/tests/test_integrations.py -v
test_allows_cited_decisions_requests_and_free_columns ... ok
test_denies_uncited_or_binding_changes ... ok
test_allows_normal_work ... ok
test_denies_alternate_endpoints_and_secret_access ... ok
test_list_and_call_over_stdio ... ok
test_agent_matrix_and_agent_files ... ok
test_approval_problems_deny_without_platform_write ... ok
test_buffer_ratelimit_header_zero_blocks ... ok
test_config_with_secret_field_rejected ... ok
test_dry_run_runs_full_preflight_and_sends_nothing ... ok
test_every_call_audited_including_failures ... ok
test_expired_token_refused_locally ... ok
test_expired_token_rejected_by_platforms ... ok
test_http_deadline ... ok
test_injected_instruction_in_payload_denied ... ok
test_insecure_secret_file_refused ... ok
test_instagram_insights_marks_missing_metrics_unavailable ... ok
test_instagram_reply_flow ... ok
test_invalid_inputs_rejected_before_any_call ... ok
test_live_duplicate_post_blocks_write ... ok
test_live_write_blocked_while_writes_disabled ... ok
test_live_write_with_valid_approval_executes_once ... ok
test_local_window_and_daily_quota ... ok
test_long_retry_after_fails_fast_and_blocks_locally ... ok
test_missing_approval_and_unknown_recurring ... ok
test_missing_credentials ... ok
test_not_provisioned_connectors ... ok
test_output_schema_enforced ... ok
test_platform_429_retry_after ... ok
test_platform_rejection_is_recorded_and_needs_review_to_retry ... ok
test_profile_separation ... ok
test_read_retries_server_errors_with_bounded_backoff ... ok
test_read_success_envelope_source_and_audit ... ok
test_read_timeout_is_retried_then_reported ... ok
test_register_row_append_success_uses_raw_input ... ok
test_register_row_id_already_present ... ok
test_retry_attempts_are_bounded ... ok
test_same_execution_key_never_runs_twice ... ok
test_schema_registration_is_strict ... ok
test_scoped_write_refusals ... ok
test_secret_inside_repo_refused ... ok
test_secrets_redacted_from_errors_and_audit ... ok
test_server_error_after_write_is_outcome_unknown_and_not_retried ... ok
test_sheets_read_with_oauth_refresh_and_modified_time ... ok
test_snapshot_refused_for_live_writes ... ok
test_sp_api_dry_run_uses_validation_preview_when_provisioned ... ok
test_status_never_exposes_secrets ... ok
test_text_must_be_verbatim_approved_content ... ok
test_timeout_after_write_is_outcome_unknown ... ok
test_tool_timeout ... ok
test_unknown_caller_denied ... ok
test_website_deploy_never_writes ... ok
test_website_fetch_returns_hash_and_amazon_links ... ok
test_write_inputs_validated ... ok
Ran 54 tests in 2.598s
PASS 54 tests, 0 failures, 0 errors, 0 skipped

$ python3 -I execution/tests/test_guard.py
PASS 40 tests, 0 failures, 0 errors

$ python3 -I scripts/ingest/test_normalize.py
normalize self-test: PASS
```

## Coverage of the requested cases
| Requested | Tests |
|---|---|
| Successful requests | read_success_envelope, instagram_insights, sheets_read_with_oauth_refresh, website_fetch, live_write_with_valid_approval_executes_once, register_row_append_success, instagram_reply_flow, list_and_call_over_stdio |
| Invalid inputs | invalid_inputs_rejected_before_any_call (8 cases), write_inputs_validated (6), schema_registration_is_strict, output_schema_enforced |
| Expired credentials | expired_token_refused_locally, expired_token_rejected_by_platforms (Instagram 190, Buffer UNAUTHORIZED, Google invalid_grant, LWA invalid_grant), missing_credentials, insecure_secret_file_refused, secret_inside_repo_refused |
| Permission violations | profile_separation, unknown_caller_denied, agent_matrix_and_agent_files, scoped_write_refusals, approval_problems_deny (7 cases), missing_approval_and_unknown_recurring, snapshot_refused_for_live_writes, injected_instruction_in_payload_denied, BypassHook (14 denials), ApprovalColumnsHook (25 denials incl. uncited or fabricated-format decisions and bound-value changes; 9 allowed incl. DEC-063 cited decisions) |
| Duplicate actions | same_execution_key_never_runs_twice, live_duplicate_post_blocks_write, register_row_id_already_present |
| Failed external writes | platform_rejection_is_recorded_and_needs_review_to_retry, server_error_after_write_is_outcome_unknown_and_not_retried, timeout_after_write_is_outcome_unknown |

Not tested here: real platform accounts. Those are the staging checks in SETUP.md §5, run per
connector after credentials exist and before any live write.
