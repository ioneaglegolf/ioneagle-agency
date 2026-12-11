# IONEAGLE GOLF AI Marketing Agency — Layer 1 Implementation Report

Assignment: L1-ARCH-001 · Prepared 2026-12-11 (all evidence retrieved this date) · Status: **Layer 1 complete, STOPPED for Scott's approval**

Objective: execute Layer 1 of DEPLOYMENT_GATES.md: inspect the Claude environment, load the master and 13 role files, connect canonical records, simulate CMP-002 (delegation, asset creation, independent review, approval request) with external writes disabled, then present and stop.

---

## 1. Summary

- Drive access works read-only. All 73 files in FILE_MANIFEST.csv are present.
- The 13 agents are now separate definition files. Each one is the master instructions plus its verbatim role prompt, a tool allowlist, the registers it owns, its handoffs and its Layer 1 permissions.
- For the CMP-002 simulation, **7 agents ran as separate subagents**, each with its own context: Analyst, CMO, Social, Copywriter, Designer, Compliance and Operations. Each loaded only its own definition file. They handed work to each other only through files and structured HANDOFF blocks.
- **The compliance gate worked.** I planted a non-compliant asset, and Compliance blocked it with 11 separate violations. It also returned REVISE on two real assets because of timing and UTM inconsistencies.
- No content was published, no money was spent, no Drive file was changed and no scheduled task was created.
- **Honest limitation.** In this session the agents are *configured by definition file*, but their tool limits are *not enforced by the platform*. Subagents launched here inherit my tools, so their restraint is instruction-level only. The Operations agent used a few extra shell commands beyond its brief, which shows the point. Enforced, persistent agents need the Layer 2 setup in §8.
- **Security finding.** Production write paths already exist in this environment. Adspirer is connected to live Amazon Ads and Meta Ads accounts, and a GoDaddy SFTP tool on your Mac can upload to the web server. See §6.

---

## 2. Drive verification (step 1)

| Check | Result | Evidence |
|---|---|---|
| Root folder found | ✓ | `13zpOJHfkR8Er5zOlTixLTymC4XXbgmvr`; 17 folders (00–16 + PROJECT KNOWLEDGE) |
| Files under root | 99 items, all readable | Drive search, 2026-12-11 22:12 UTC |
| Write capability | **None on existing files** | Every file returns `canEdit:false`, `canTrash:false`, so the Drive connector can only change files it creates itself |
| Registers editable by the Sheets connector | **No** | All 23 registers are uploaded .xlsx/.xlsm files, not native Google Sheets |

## 3. File audit (step 2)

**Present and complete:** MASTER_PROJECT_INSTRUCTIONS, DEPLOYMENT_GATES, WORKFLOW_AND_DATA_CONTRACTS, SCHEDULED_WORKFLOWS, CONNECTOR_REGISTER, all 13 role prompts, Playbook v1.1, all 10 brand and product artwork files, and all registers listed in the manifest.

**Gaps and conflicts (observed):**

| # | Finding | Impact | Owner |
|---|---|---|---|
| A1 | `PRODUCT_MASTER` is **.xlsm** but the manifest says .xlsx. It contains no macro code, and it now holds ASINs and seller SKUs (e.g. SP-BEG → B0GVPXQ467 / SP-BEG-15). | The manifest is out of date. The identifiers are still Pending verification. | Operations / Scott |
| A2 | The **PROJECT KNOWLEDGE** folder sits inside the agency folder and holds 11 "Copy of …" files, including a second Playbook v1.1. | This creates competing copies, which the master rules prohibit. | Scott: decide whether it is a mirror or should be archived |
| A3 | A Google Doc **"GoDaddy FTP Access:"** sits in the agency root. I did **not** open it. | If it holds credentials, it breaks "No secrets in shared files", and every agent that reads the folder can see it. | Scott: move it to a password manager |
| A4 | Role prompts set no tool permissions and no register ownership. Both Designer and Operations claim ASSET_REGISTER. PRODUCT_MASTER, SKU_ECONOMICS, BUSINESS_OBJECTIVES and DECISION_LOG have no agent owner. | Unclear who may write these registers. | Proposed in the agent definitions; needs Scott's confirmation |
| A5 | CONNECTOR_REGISTER lists all 15 connectors as "Not connected". | Out of date: several are actually connected (§6). | Operations (Layer 2) |
| A6 | SKU_ECONOMICS, baselines, PERFORMANCE_DATA and WORKFLOW_LOG are empty. APR-001/002/003, DEC-002/003 and CL-002/003/004/007 are Pending. | Paid media and publishing stay blocked. That is correct behaviour. | Scott |
| A7 | The supplied box artwork shows blocked claim CL-005 ("eliminate fat or thin shots") and "Lorem ipsum". The Designer agent found this. | Packaging can't appear in marketing until the art is corrected or cropped. | Scott / Operations |
| A8 | The October 2026 Brand Guide is not in Drive, and the palette conflict is unresolved. | Blocks the logo and palette decision (APR-001). | Scott |

## 4. Orchestration capabilities in this environment (step 3)

| Method | What it really is | Separate context? | Persists? | Permissions enforced? | Used in Layer 1? |
|---|---|---|---|---|---|
| **Subagents launched from a definition file** (Agent tool) | A fresh agent per task, briefed only with its role file | Yes | Definition files persist; each run is temporary | **No**, it inherits this session's tools | **Yes**, all 7 simulation runs |
| **Named subagents** (`.claude/agents/*.md` in a repo or `~/.claude/agents`) | Claude Code loads them as named agent types with `tools:` allowlists | Yes | Yes | **Yes**, a tool allowlist per agent | Files are ready; not registered (needs a repo or a Mac folder, §8) |
| **Project threads** | Separate long-lived sessions started by the project coordinator; all share the project instructions | Yes | Yes | No per-thread allowlist | No (13 standing threads would clutter your thread list) |
| **Skills** | Saved, account-level instruction packs you approve | Loaded into whichever session uses them | Yes | No | No |
| **Scheduled tasks** | Real cron jobs, America/Denver timezone supported | Yes, each run is a fresh session | Yes | Inherits connector permissions | None exist; none created |
| **Shared memory / files** | Project memory and `/mnt/project-files` | n/a | Yes | n/a | Used for the handoff sandbox |

**Conclusion:** the best-supported, non-simulated method is **named subagents with enforced tool allowlists**, kept in a private repo and orchestrated by a CMO session. Scheduled tasks can later run the SCHEDULED_WORKFLOWS cadence once you authorize them.

## 5. What was configured (steps 4–7)

All files are in `/mnt/project-files/ioneagle-agency/layer1/`. Nothing was written to Drive.

- `agents/`: 13 definitions (`ioneagle-cmo.md` … `ioneagle-compliance-reviewer.md`) plus `AGENT_MANIFEST.md` with hashes. Each definition contains:
  - the frontmatter name, description and tool allowlist;
  - the master instructions;
  - the verbatim role prompt;
  - the register-ownership rule from the workflow contract;
  - Layer 1 permissions (denied: publishing, spend, listings, website/FTP, email, contracts, media credits, direct canonical-register edits, credential files);
  - the standard handoff.
- **CMO delegation framework.** The CMO ranks at most three priorities and issues TSK tasks with an owner, dependencies, acceptance criteria and a due date. It cannot approve anything; decisions go to Scott.
- **Shared task management and handoffs** (`sim-CMP-002/HANDOFF_PROTOCOL.md`):
  - Each agent writes only to its own output folder and ends with a JSON HANDOFF block (task, from/to, status, artifacts, register updates, approval requests, blockers).
  - **Only Operations writes registers.**
  - It uses the canonical state machine and canonical column schemas.
- **Gates:**
  - Compliance returns PASS, REVISE or BLOCK per exact version, and a PASS is never treated as approval.
  - Operations builds approval requests that are action-, target- and version-specific (SHA-256 hash), with an expiry and a $0 cap.
  - Scott is the only approver.

## 6. Connector and permission reality check (step 9)

Checked 2026-12-11 with the connector list, Adspirer connection status and device info. All checks were read-only.

| Connector | Actual state | Risk | CON-ID |
|---|---|---|---|
| Google Drive / Sheets / Docs | Connected. Reads everything; can edit only files it created | Low | CON-001 |
| **Adspirer** | **Connected to Amazon Ads "IONEAGLE GOLF (seller/US)" and Meta Ads "Scott Peterson".** It can create and modify campaigns and budgets. Quota 15 calls per month. | **High: live spend path** | CON-006/007 (not in register) |
| **GoDaddy SFTP (local MCP on your Mac)** | Running, with `exec` and `upload` tools | **High: production website write path** | CON-004 (not in register) |
| GoDaddy (domains) | Connected; availability lookups only | Low | — |
| Invideo | Connected. Media generation uses paid credits. | Medium: spend | CON-011 alternative |
| Breeze (Kanban) | Connected | Low; candidate for CON-015 task management | CON-015 |
| Amazon Selling Partner, Supermetrics, Instagram, neonpanel | Sign-in started but not finished; not usable | — | CON-005/007/008 |
| GA4, Search Console | Only reachable through Adspirer; not verified | — | CON-002/003 |
| Scheduled tasks | 0 exist | — | — |

No agent used any of these connectors. Their restraint comes from instructions, not enforcement, so I recommend turning off Adspirer's write tools and the SFTP server before Layer 2 (§8).

## 7. Simulation: CMP-002 "Find Your Contact Point" (step 8)

The campaign was hypothetical, organic only, $0. Evidence is in `sim-CMP-002/` (outputs, `SIM_TASK_REGISTER.csv`, `SIM_APPROVAL_QUEUE.csv`, `SIM_WORKFLOW_LOG.csv`).

| Run | Agent | Deliverable | Result |
|---|---|---|---|
| TSK-SIM-001 | Marketing Analyst | Measurement input: MET-SIM-001..006, EXP-001 decision rule, 3 playbook-cited hypotheses | All 6 baselines marked **UNAVAILABLE** (not zero) |
| CMO brief | CMO | Campaign brief, 3 priorities, TSK-SIM-002..008 delegations, claim rules, 7 decisions for Scott | Green Beginner disc as hero; $0; Level Head and practice plans excluded |
| TSK-SIM-005 | Social Media | Post packages for IG reel POST-001 and YT Short POST-002 with UTM plan and moderation rules | Compliance: **REVISE** (UTM inconsistency, untagged CL-002 reply) |
| TSK-SIM-004 | Copywriter | Primary copy plus 2 variants, every line tagged with a claim ID | Compliance: **REVISE** (timings off the storyboard, "5.0 mm edge" should be "thick", no safety cue) |
| TSK-SIM-003 | Creative Designer | 38 s storyboard, shot list, preflight, export names, alt text, release list | Compliance: **PASS for internal draft only** |
| (seeded) AST-SIM-099 | Planted by me as a negative test | Guarantee, PGA endorsement, patent, upright disc, full-speed Level Head, fake reviews, false scarcity, redrawn logo, wrong handedness, 20 discs | Compliance: **BLOCK**, all 11 violations caught; it also flagged the asset as having no task |
| TSK-SIM-002/007 | Marketing Operations | Sandbox registers, approval queue, workflow log, status report | APR-SIM-001 (scope) is **Awaiting Owner Approval**, hash `5ba03c24…12b3`, expires 2026-12-25. APR-SIM-002 (publish) is **Blocked**. 21 canonical register updates deferred until you authorize writes |

**What the test showed:**

1. Delegation, handoffs, independent review and approval routing all worked from file-based contracts alone.
2. The review gate caught both planted violations and real cross-asset defects.
3. No agent invented metrics or claimed an execution it didn't do.
4. **Orchestration error (mine):** I ran Copywriter, Designer and Social in parallel even though Copy depends on the Designer's storyboard, to save time. That caused the timing and UTM drift Compliance caught. The Layer 2 orchestrator must enforce dependency order.
5. Operations ran its register tasks last. The CMO should dispatch Operations first.

## 8. Layer 2 recommendations (pending your approval)

1. **Persist the agents for real.** Create a private GitHub repo, `ioneagle-agency`, containing:
   - `CLAUDE.md` with the master instructions;
   - `.claude/agents/` with the 13 definitions (already written);
   - the handoff protocol.

   The CMO session then calls named agents whose tool allowlists are enforced. Reversible; no cost.
2. **Close the production write paths before connecting data.**
   - Turn off Adspirer's write tools in its connector settings, or disconnect it, until Layer 3.
   - Stop the GoDaddy SFTP local server.
   - Move the "GoDaddy FTP Access" doc out of the agency folder.
3. **Make the registers writable by one owner.** Convert the 23 .xlsx/.xlsm registers to native Google Sheets (archive the originals per START_HERE step 2), and let only Operations write to them through the Sheets connector. Approve the 21 deferred sandbox updates, or discard them.
4. **Decide on duplicates and owners:**
   - Is PROJECT KNOWLEDGE a mirror, or should it be archived?
   - Who owns ASSET_REGISTER, PRODUCT_MASTER, SKU_ECONOMICS and DECISION_LOG?
5. **Connect data read-only, in this order:**
   1. GA4 and Search Console, via Adspirer read tools or native APIs.
   2. Finish the Amazon Selling Partner sign-in (read).
   3. Meta and Instagram insights.
   4. Choose Breeze or Sheets for CON-015 task management.

   Then update CONNECTOR_REGISTER, PERFORMANCE_DATA, the baselines and a weekly dashboard.
6. **Scheduler test.** Create the business-day 07:00 Denver data-health job as one disabled or dry-run scheduled task, test logging and missing-data behaviour, then enable it only with your approval.
7. **Owner decisions still blocking everything customer-facing:**
   - APR-001 (logo and palette)
   - APR-002 (physical specs and safety: unblocks CL-002/003)
   - APR-003 (connector scope)
   - SKU economics
   - the CTA destination for CMP-002
   - the packaging-art fix (A7)

## 9. Required approvals

| ID | Decision | Approver |
|---|---|---|
| L1 gate | Accept Layer 1 and authorize Layer 2 | Scott |
| APR-SIM-001 | Simulated CMP-002 scope; optional, it exercises the approval flow | Scott |
| §8.1–8.3 | Create the repo, restrict write connectors, convert registers and allow Operations writes | Scott |

**Next step:** wait for Scott. No Layer 2 work has started.
