# Setup, configuration, permissions, costs and troubleshooting

Do **not** perform the "enable live writes" step until Scott has approved the security review and
test results. Every other step is safe: read tools and dry runs never change a platform.

## 1. Install
Requirements: Python 3.11+ (tested on 3.13.18), the repo checked out, Claude Code.
```bash
python3 -m venv ~/.venvs/ioneagle-mcp
~/.venvs/ioneagle-mcp/bin/pip install "mcp==2.3.0" "google-auth==2.63.5"   # versions tested 2026-12-13
# optional, for macOS Keychain secret references:
~/.venvs/ioneagle-mcp/bin/pip install keyring
python3 -I integrations/tests/test_integrations.py      # expect: PASS 52 tests
python3 -I execution/tests/test_guard.py               # expect: PASS 37 tests
```
Dependencies: `mcp` (official MCP Python SDK, server transport), `google-auth` (official Google library,
only for service-account JWT signing). All HTTP uses the Python standard library. No other packages.

## 2. Configure (non-secret)
```bash
mkdir -p ~/.config/ioneagle/secrets && chmod 700 ~/.config/ioneagle ~/.config/ioneagle/secrets
cp integrations/config/integrations.example.json ~/.config/ioneagle/integrations.json
export IONEAGLE_MCP_CONFIG=~/.config/ioneagle/integrations.json
export IONEAGLE_EXEC_STATE=<folder for ledger, tickets, audit, rate-limit state>
```
Fill in: spreadsheet IDs (APPROVAL_QUEUE, PRODUCT_MASTER, TASK_REGISTER, WORKFLOW_LOG), PRODUCT_MASTER
column names, Buffer `organization_id` and `allowed_channel_ids`, Instagram `account_username`,
GA4 `property_id`, SP-API `seller_id`. Set `enabled: true` only for connectors whose credential exists.
The loader refuses a config file that contains secret-looking fields.

`content_roots` (optional) lists folders approved content files may come from; default
`/mnt/project-files/ioneagle-agency/`.

## 3. Secrets (never in the repo, prompts, Drive or chat)
Each connector's `secrets` entry is a reference:
- `file:~/.config/ioneagle/secrets/<name>.json` — JSON, `chmod 600`, outside the repo (enforced)
- `keyring:ioneagle/<name>` — OS keychain entry holding the same JSON
- `env:NAME` — only for ephemeral runs; the variable is visible to anything in the same process tree

Scott creates these files himself on his own computer. The model never sees them: the bypass hook denies
Bash/Read access to the secrets folder and environment dumps.

| Connector | Secret JSON fields | How to obtain (official) | Minimum permission |
|---|---|---|---|
| CON-001 Sheets | `type: service_account` key, or `type: authorized_user` with client_id, client_secret, refresh_token | Google Cloud project → enable Sheets API + Drive API → service account; share each register with its email | **Viewer** on APPROVAL_QUEUE, PRODUCT_MASTER, DECISION_LOG; **Editor** only on TASK_REGISTER, WORKFLOW_LOG (write server) |
| CON-002 GA4 | same as above | enable Google Analytics Data API; add the service account as **Viewer** on property for G-9TDLJRHWRX | Viewer; scope analytics.readonly |
| CON-017 Buffer | `api_key` | Buffer → Settings → API (one key on the Free plan) | the key has account access; tools restrict to `allowed_channel_ids` |
| CON-018 Instagram | `access_token`, `expires_at` | Meta developer app with "Instagram API with Instagram Login"; long-lived token (60 days) | instagram_business_basic, instagram_business_manage_comments, insights; not messages or content_publish |
| CON-006 Amazon Ads | client_id, client_secret, refresh_token | Amazon Ads API application approval + LWA consent for profile 1948033249288398 | read-only use; the code has no write calls |
| CON-005 SP-API | client_id, client_secret, refresh_token | after the Selling Partner waitlist: self-authorized private app in Seller Central | Product Listing role only |

Instagram tokens expire after 60 days. `integration_status` shows `expiring_soon` 7 days ahead; renew with
`GET https://graph.instagram.com/refresh_access_token?grant_type=ig_refresh_token` and update the file.

## 4. Register with Claude Code (after approval)
Copy `integrations/config/mcp.example.json` to the repo root as `.mcp.json` (or add the two servers to
`~/.claude.json`) and replace `python3` with the venv's python. Claude Code asks to approve project MCP
servers the first time. To give a specialist agent read tools, record the change in Drive
`AGENT_CONFIG_DECISIONS.md` first, then add the names from `policy/agent_tool_matrix.json` to its
`tools:` line. Never add `mcp__ioneagle-write__*` to an agent.

## 5. Staging checks before any live write (per connector)
1. `integration_status`: credential `valid`, rate-limit state empty.
2. Read tools return real data (e.g. `buffer_list_posts` for the IG channel).
3. Buffer only: `buffer_check_schema` returns `compatible: true` (confirms createPost field names).
4. A dry run with a real APPROVAL_QUEUE record returns `guard.allowed: true`.
5. Scott approves; then set `live_writes: true` for that connector **and** `IONEAGLE_LIVE_WRITES=1` for
   the write server only. First live write: a Buffer post to a test slot Scott then deletes, or one
   register row.

## 6. Operational costs (checked 2026-12-13)
| API | Cost | Quota that matters |
|---|---|---|
| Google Sheets / Drive API | $0 | 60 requests/min/user, 300/min/project (Sheets) |
| GA4 Data API | $0 | 200,000 tokens/day, 40,000/hour, 10 concurrent per standard property |
| Buffer API | $0 on the current plan | Free: 150 req/15 min, 600/24 h, **shared with the claude.ai Buffer connector** |
| Instagram API | $0 | Meta usage-based throttling (headers parsed) |
| Amazon Ads API | $0 | per-endpoint throttling (HTTP 429 + Retry-After) |
| SP-API | $0 (Amazon's announced 2026 developer fees were cancelled in May 2026) | Listings Items: ~5 req/s |
| Compute | runs locally inside Claude Code; no hosting | — |
Config limits are set below platform limits (safety_margin) so the agency's own connectors keep headroom.

## 7. Troubleshooting
| Error code | Meaning | Fix |
|---|---|---|
| `CREDENTIALS_MISSING` | no secret at the reference | create the file/keychain entry; check the path in config |
| `CREDENTIALS_INSECURE` | secret file group/world readable or inside the repo | `chmod 600`; move it under `~/.config/ioneagle/secrets` |
| `CREDENTIALS_EXPIRED` | expiry passed or platform rejected (401, IG code 190, `invalid_grant`) | renew token / re-authorize; tools refuse locally until then |
| `NOT_PROVISIONED` | connector disabled or ID missing in config | see `not_provisioned_reason` in `integration_status` |
| `RATE_LIMITED` / `QUOTA_EXHAUSTED` | local window or platform limit | wait `details.retry_after_s`; state in `$IONEAGLE_EXEC_STATE/integrations_ratelimit.json` |
| `APPROVAL_DENIED` | guard refused; `details.reasons` lists each check | fix the APPROVAL_QUEUE record or the content; never edit the ledger |
| `DUPLICATE` | key or payload already executed, or item exists live | nothing to do, or a new approval with a new key |
| `OUTCOME_UNKNOWN` | write sent, no clear answer | check the platform (e.g. `buffer_list_posts`), record the truth with `execution/guard/cli.py`, never blind-retry |
| `WRITES_DISABLED` | switches off | expected until Scott approves |
| `HUMAN_EXECUTION_REQUIRED` | website has no write API | Scott deploys in cPanel via a guard work order |
| `OUTPUT_INVALID` | platform response changed shape | check API changelog; update the connector and tests |
Logs: tool calls `integrations_audit.jsonl`, executions `ledger.jsonl` (both hash-chained; check with
`python3 -I execution/guard/cli.py verify-ledger`). Server errors go to stderr, redacted.
