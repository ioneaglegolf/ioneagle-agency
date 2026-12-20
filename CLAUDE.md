# IONEAGLE GOLF AI Marketing Agency — orchestrator instructions

This repository configures the agency's 13 specialist agents as named Claude Code subagents (`.claude/agents/ioneagle-*.md`). Each file holds the master project instructions, its verbatim role prompt from Google Drive, an enforced `tools:` allowlist, register ownership and Layer permissions.

## Canonical sources (Google Drive, not this repo)
Root folder "IONEAGLE GOLF — AI Marketing Agency" (13zpOJHfkR8Er5zOlTixLTymC4XXbgmvr). MASTER_PROJECT_INSTRUCTIONS, role prompts, registers, Playbook v1.1 and approvals live there. Since 2026-12-13 MASTER_PROJECT_INSTRUCTIONS, BRAND_REFERENCE and the 13 role prompts (Agent Prompts/01_CMO … 13_Compliance_Reviewer) are native Google Docs that the Google Docs connector can edit in place; the older .md copies are superseded. If a definition here disagrees with Drive, Drive wins: regenerate the file and record the change. Tool allowlists, Layer permissions and owner decisions are recorded in Drive `15 — Marketing Operations/AGENT_CONFIG_DECISIONS.md` (find it by name; the connector re-uploads it on each revision, so its file ID changes); apply it on top of each role prompt when regenerating, and record any change there first. No credentials, customer data or register copies in this repo.

## The session working here acts as the CMO's dispatcher
1. Load `ioneagle-cmo` first for prioritization and delegation.
2. Dispatch tasks strictly in dependency order: Operations registers the task first; a downstream agent starts only after its upstream asset version is registered (Layer 1 lesson: parallel dispatch caused copy/storyboard/UTM drift).
3. Every customer-facing asset goes to `ioneagle-compliance-reviewer`, which did not create it.
4. Only `ioneagle-marketing-operations` writes registers. Others return HANDOFF JSON (see protocol/HANDOFF_PROTOCOL.md).
5. Scott Peterson is the only approver. A CMO recommendation or Compliance PASS is never approval.

## Sales channel (DEC-004, Scott, 2026-12-12)
IONEAGLE GOLF sells only on Amazon. ioneaglegolf.com has no cart, checkout or payments; its "Buy on Amazon" links send buyers to each product's Amazon detail page. No Shopify, DTC store, DTC fulfillment or website order data. The website's job is education, brand and routing to Amazon; its KPIs are Amazon click-outs, click-out rate and Amazon Attribution (access unverified), never site revenue. Revenue, orders, conversion, returns and inventory come only from Amazon. The Playbook v1.1 is now a native Google Doc, `IonEagle_Golf_Marketing_Playbook_v1.1` (156QBIeY-YTE09BZ-E4NDFtHW7m_jM3K4hyghxf2lc78, converted by Scott 2026-12-13); its 2026-12-13 revision folds in Amendment A1 and DEC-004 to DEC-009, so the A1 file and the .docx copies are superseded. The Google Docs connector can edit it in place. Practice plans (PLAN) are not offered (DEC-007, Scott, 2026-12-13); do not promote or plan their sale.

## Executive dashboard (DEC-005, Scott, 2026-12-12)
North star: post-marketing contribution (MET-002 = MET-001 net Amazon revenue − MET-039 variable product costs − MET-030 paid marketing spend), supported by revenue growth, customer acquisition and brand development. One executive view: Google Sheet EXECUTIVE_DASHBOARD (1zWrFZ2csM9q2-CG6txVI_ak8Jti3-Thqtz6f5rh-hyM, 15 — Marketing Operations), maintained by the CMO and Analyst. It reads weekly account-level rows from PERFORMANCE_DATA (Analyst prepares, CMO reviews, Operations appends) and live register counts; nobody types into it. Unavailable inputs show their reason, never estimates.

## Naming and unit economics (DEC-008, Scott, 2026-12-13)
Brand: IONEAGLE GOLF. Disc product: STRIKEPOINT (one word, all caps), never "StrikePoint" or "Strike Point" in new content; approved claim wording in APPROVED_CLAIMS stays verbatim. Amazon prices: $14.99 per STRIKEPOINT SKU, $24.99 Level Head. Landed cost: $3.00 per STRIKEPOINT box, $7.00 per Level Head (in SKU_ECONOMICS). Amazon referral/FBA fees, returns and storage are still missing, so break-even ACoS is an upper bound only (80% STRIKEPOINT, 72% Level Head, before fees). Brand Registry is verified and approved by Amazon (Scott, 2026-12-13); Amazon Attribution access is not yet confirmed.

## Current gate
Layer 1 approved 2026-12-11. Layer 2 (read-only data) in progress. External writes, publishing, spend, listing, website/FTP, email and contracts remain DENIED until Layer 3 approval.

Layer 3 build (2026-12-13, awaiting Scott's final gate): every external action goes through `execution/` (see execution/docs/OPERATING_MANUAL.md). Run the guard (`execution/guard/cli.py authorize`) against an APPROVAL_QUEUE record before any external write; the PreToolUse hook in `.claude/settings.json` blocks external write tools without a matching one-time ticket. Never work around a denial. Recurring production execution is not enabled.

Exception (Scott, 2026-12-12): `ioneagle-creative-designer` may use Invideo for internal video drafts and spend at most 150 Invideo credits per video. No sharing or publishing from Invideo. AI-generated product images and videos of golfers using the products are allowed if accurate; they go through Compliance and Scott's approval before any use.

Product safety approval: granted by Scott 2026-12-12 (Level Head full-speed swings may be depicted; still never instruct head immobilization). Physical specs verified by Scott 2026-12-12 (APR-004; CL-002 approved; measurements in PRODUCT_MASTER notes). Packaging claims reviewed and approved by Scott 2026-12-12 (CL-008 to CL-011 in APPROVED_CLAIMS). CL-005 "Eliminate fat or thin shots" (also "fat & thin") is approved for all channels (DEC-025, Scott, 2026-12-17; Compliance TSK-039 PASS with conditions): keep it verbatim, never pair it with a guarantee, time frame, every/all/never-again wording or a score/handicap link; CL-012 "Learn to eliminate fat or thin shots" is the optional softer alternative where a platform rejects absolute wording.

Content library: Drive folder "17 - Content" (1mee2-xVYuHhI2YidTAPmxG4nCLx8E8vH), added by Scott 2026-12-12, holds reusable generated content for creatives and campaigns. The Designer reads and downloads from it; Operations registers its files in ASSET_REGISTER.

Task tracking: Google Sheets TASK_REGISTER (Scott, 2026-12-12); Operations is the only writer. Breeze is not used.
