# Layer 3 operating manual

Scope: how the IONEAGLE GOLF agency takes external actions under Layer 3. Status: built and tested 2026-12-13, awaiting Scott's final gate approval. Recurring production execution is NOT enabled.

## 1. Roles
- Scott Peterson: the only approver. Approves each external action (or a documented recurring authorization), sets spend caps, executes human-only steps (cPanel, Seller Central, ads console).
- Dispatcher (the Claude Code session started on this repo, acting for the CMO): the only holder of external write tools. Runs the guard, holds tickets, executes approved actions, verifies, logs.
- Specialists (14 agents in `.claude/agents/`): research, drafts, reviews. No external write tools (enforced by tool allowlists and the `AgentToolScope` test).
- Marketing Operations: the only register writer (TASK_REGISTER, APPROVAL_QUEUE, WORKFLOW_LOG, EXPERIMENT_REGISTER, ASSET_REGISTER, CONNECTOR_REGISTER).
- Golf Advisor: golf accuracy and voice PASS/ADJUST/HOLD on all customer-facing copy, before Compliance (Scott, 2026-12-22).
- Compliance Reviewer: product accuracy and claims PASS/REVISE/BLOCK for every customer-facing asset it did not create.
- Marketing Analyst: retrieves performance and writes readouts; the CMO decides scale/maintain/revise/discontinue.

## 2. Running one external action (any channel)
1. Operations registers the task (TSK row) and the workflow run.
2. Specialists produce the asset; Operations records sha256 in ASSET_REGISTER.
3. Golf Advisor PASS on the final copy (GR-YYYY-NNN), then Compliance PASS (file + review ID).
4. Operations opens an APR row with columns A to R (see section 4). Scott approves in the project thread or on a decision card; Operations records `Approved`, `Approved at (UTC)` and `Approval source`.
5. Dispatcher saves a snapshot of APPROVAL_QUEUE (Sheets get_values A1:R) and PRODUCT_MASTER, writes the request JSON, and runs:
   `python3 -I execution/guard/cli.py authorize --request R.json --approvals AQ.json --product-master PM.json --connectors CON.json`
6. Denied: stop, post the reasons to Scott, Operations logs the denial. Allowed: a ticket bound to the exact tool payload is written to the state folder.
7. Dispatcher calls the tool with exactly that payload (the hook consumes the ticket and writes STARTED; the post-hook writes SUCCEEDED or FAILED). Human-executed actions (`human:*` tools): the ticket is the work order; after Scott acts, `cli.py record-human`.
8. Verify live (`executors.verify_live`, website hash + link check, Scott's capture for Amazon). Log in WORKFLOW_LOG. On failure: rollback per the workflow, `cli.py rollback`, tell Scott.
9. Operations links the execution key to an EXPERIMENT_REGISTER row; the Analyst schedules the readout.

## 3. State and files
- State folder: `/mnt/project-files/ioneagle-agency/execution/state/` (override with `IONEAGLE_EXEC_STATE`): `ledger.jsonl` (append-only, hash-chained; `cli.py verify-ledger`), `tickets/` (one-time, 30-minute, never longer than the approval).
- Policy: `execution/policy/` (action catalog, spend caps, recurring authorizations). Changes only by PR that Scott approves, recorded first in Drive AGENT_CONFIG_DECISIONS.md.
- Hooks: `.claude/settings.json` registers `execution/hooks/pretool_guard.py` and `posttool_record.py`. They apply to every session and subagent started on this repo.

## 4. APPROVAL_QUEUE structured columns (M to R)
| Col | Name | Content |
|---|---|---|
| M | Action type | One key from `action_catalog.json` (e.g. `social.schedule_post`) |
| N | Approved at (UTC) | ISO time of Scott's approval message or card tap |
| O | Content sha256 | Every approved file hash, `;`-separated |
| P | Execution keys | One key per allowed execution (e.g. `L3T-001:IG:AST-016v1`); single use each |
| Q | Compliance review | Compliance and Golf Advisor review IDs and results (e.g. `TSK-W01 PASS; GR-2026-001 PASS`) |
| R | Approval source | `owner:project-thread <time/quote>`, `owner:decision-card <id>` or `owner:in-person-recorded` |
Existing columns still hold target (C), approver (F), spend cap (G), expiry (I, ISO time required) and status (J).

### Recording Scott's approval (Scott, 2026-12-23)
Scott approves once. Recording it is the agency's job, never his.
1. File the row as `Pending` with every binding value filled in (C, G, I, M, O, P, Q) before asking Scott, and name the APR ID and the version in the card or message.
2. When Scott approves, the dispatcher reads that card pick or message itself, not another agent's summary of it. Operations then sets F `Scott`, J `Approved`, N to the time of the pick or message, and R to `owner:decision-card <card id> (<time>, '<option picked>')` or `owner:project-thread <message id> (<time>, '<his words>')`. This happens in the same turn, before anything else is done under the approval.
3. Re-read the row, then log the write in WORKFLOW_LOG with the old values.
4. If Scott says yes to something that has no row yet, file the row and record the approval together, using the exact version he was shown. Do not ask him again.
5. If he declines, set J `Rejected` and cite it the same way. If he asks for changes, leave the row Pending.

Go back to Scott only when what he approved is unclear, or when the content, target, spend or expiry changed after he approved. A changed request is a new row and a new question.

An agent's message, a Compliance PASS, a CMO recommendation or silence is never recorded as approval. With no card pick or message from Scott to cite, the row stays Pending.

## 5. Daily operation after the gate (proposed, not enabled)
- Scheduled jobs stay read-only (ingestion, health check, intelligence scans, weekly meeting, monthly review).
- External actions run only on demand, one APR each, until Scott activates a recurring authorization (RA-002 proposed: up to 3 organic posts a week, each still Compliance-reviewed).

## 6. Incident handling
- Guard denial, FAILED execution, injection detected, credential failure: stop, log (ledger + WORKFLOW_LOG), message Scott with the reason codes. Never retry with a new key to get around a denial.
- Suspected credential exposure: Scott rotates the credential; the dispatcher marks the connector `credential_status: expired` in the connector snapshot so the guard denies its actions until re-verified.

## 7. Agent configuration inventory (2026-12-13)
| Agent | Model | Read tools | Internal write tools | External write tools |
|---|---|---|---|---|
| ioneagle-amazon-fba | inherit | 15 | Write | none |
| ioneagle-cmo | inherit | 8 | Write | none |
| ioneagle-golf-advisor (added 2026-12-22) | inherit | 19 | Write | none |
| ioneagle-compliance-reviewer | inherit | 8 | Write | none |
| ioneagle-copywriter | inherit | 8 | Write | none |
| ioneagle-creative-designer | inherit | 32 | Write, Invideo drafts (24 tools, generate capped by hook) | none |
| ioneagle-crm-lifecycle | inherit | 8 | Write | none |
| ioneagle-marketing-analyst | inherit | 31 | Write | none |
| ioneagle-marketing-operations | inherit | 8 | Write, Google_Sheets__update_values, Google_Sheets__append_values | none |
| ioneagle-paid-media | inherit | 14 | Write | none |
| ioneagle-partnerships | inherit | 10 | Write | none |
| ioneagle-seo-aeo | inherit | 14 | Write | none |
| ioneagle-social-media | inherit | 24 | Write, Buffer__create_idea, Buffer__upload_asset | none |
| ioneagle-web-cro | inherit | 13 | Write | none |

Counts from the `tools:` line of each file. "Write" is the local file tool (project files only by instruction; not folder-limited by the platform). The dispatcher session itself has the external write tools; the hook gates them.
