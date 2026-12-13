# ioneagle-mcp: secure MCP integration layer

Narrow, approval-gated MCP tools over the official platform APIs in CONNECTOR_REGISTER v2.
Built on the Layer 3 guard (`execution/guard`, PR #8): write tools do not have their own
approval logic, they call the guard and read APPROVAL_QUEUE live.

**Status: not deployed.** Nothing is registered with Claude Code and every live-write switch is off.
Deployment waits for Scott's approval of [docs/SECURITY_REVIEW.md](docs/SECURITY_REVIEW.md) and
[docs/TEST_RESULTS.md](docs/TEST_RESULTS.md).

## Two servers
| Server | Tools | Credentials | Who gets it |
|---|---|---|---|
| `ioneagle-read` | read tools only | read scopes | dispatcher and specialist agents per `policy/agent_tool_matrix.json` |
| `ioneagle-write` | write tools only (default `dry_run: true`) | write scopes | dispatcher only; no specialist agent |

## Tool catalog
| Tool | Connector | Kind | Platform API | State today |
|---|---|---|---|---|
| `sheets_read_range` | CON-001 | read | Sheets API v4 `values.get` + Drive `files.get modifiedTime` | needs Google credential |
| `approval_queue_get` | CON-001 | read | Sheets API v4 | needs Google credential |
| `sheets_append_register_row` | CON-001 | write | Sheets API v4 `values.append` (RAW) | needs credential + approval |
| `buffer_list_posts`, `buffer_get_post`, `buffer_check_schema` | CON-017 | read | Buffer GraphQL `api.buffer.com` | needs Buffer API key |
| `buffer_schedule_post` | CON-017 | write | Buffer GraphQL `createPost` | needs key + approval |
| `instagram_list_media`, `instagram_media_insights`, `instagram_list_comments` | CON-018 | read | Instagram API with Instagram Login | needs Meta app + token |
| `instagram_reply_comment` | CON-018 | write | `POST /{comment-id}/replies` | needs token + approval |
| `ga4_run_report` | CON-002 | read | GA4 Data API `runReport` | blocked: no property access |
| `amazon_ads_list_profiles`, `amazon_ads_list_campaigns` | CON-006 | read | Amazon Ads API v2/v3 | blocked: no Ads API client |
| `amazon_sp_get_listing` | CON-005 | read | SP-API Listings Items 2021-08-01 | blocked: SP-API waitlist |
| `amazon_listing_patch` | CON-005 | write | `patchListingsItem` (dry run = `VALIDATION_PREVIEW`) | blocked: SP-API waitlist |
| `website_fetch_page` | CON-004 | read | public HTTPS GET, ioneaglegolf.com only | works |
| `website_deploy_file` | CON-004 | write (prepare only) | none: cPanel, SFTP off | always `HUMAN_EXECUTION_REQUIRED` live |
| `integration_status` / `integration_status_write` | local | read | none | works |

Deliberately absent: Amazon Ads writes (budgets stay with Scott, DEC-007), Instagram DMs, Drive
file writes and sharing, Invideo, price/offer/inventory changes, DNS/hosting.

## Every call
`profile check → caller matrix → strict input schema → credentials → local rate limit → HTTP
(timeout, bounded retries) → output schema → redaction → hash-chained audit line`.

Every response is one envelope:
```json
{"ok": true, "tool": "buffer_list_posts", "request_id": "REQ-…", "mode": "live|dry_run|stub",
 "data": {…}, "error": null,
 "meta": {"connector_id": "CON-017", "source": {"system": "…", "endpoint": "…", "source_timestamp": "…", "retrieved_at": "…"},
          "started_at": "…", "executed_at": "…", "duration_ms": 412, "attempts": 1, "rate_limit": {…}, "audit_seq": 57}}
```
Error codes are listed in `ioneagle_mcp/core/errors.py`.

## Write path
1. `dry_run: true` (default): full guard preflight against a copy of the ledger, live duplicate check,
   payload preview. Nothing is sent and the real ledger is untouched.
2. `dry_run: false` requires all of: `IONEAGLE_LIVE_WRITES=1` in the write server's environment, the
   connector's `live_writes: true` in config, an `ALLOWED` guard decision on an APPROVAL_QUEUE record read
   live (or an Active recurring authorization), no live duplicate, and an unused execution key.
3. The tool consumes the guard's one-time ticket, writes `STARTED`, calls the platform once, and writes
   `SUCCEEDED`, `FAILED` or `FAILED/OUTCOME_UNKNOWN`. A write is never retried automatically once its
   request may have reached the platform.

## Files
- `ioneagle_mcp/core/` framework (schema, secrets, http, ratelimit, audit, approvals, runtime)
- `ioneagle_mcp/connectors/` one module per connector
- `ioneagle_mcp/server.py` MCP stdio server (official `mcp` SDK); `run_server.py` launcher
- `policy/agent_tool_matrix.json` permission matrix
- `config/integrations.example.json` non-secret config; `config/mcp.example.json` Claude Code registration
- `tests/` 52 tests, no network
- `../execution/hooks/pretool_bypass_guard.py` blocks direct API calls, secret reads and policy edits

Docs: [SETUP](docs/SETUP.md) · [SECURITY_REVIEW](docs/SECURITY_REVIEW.md) · [TEST_RESULTS](docs/TEST_RESULTS.md)
