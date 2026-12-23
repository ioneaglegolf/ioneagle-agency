# Layer 3 workflows (Steps 2 to 8)

Every workflow below is enforced in two places: `workflows.json` (stage order and required evidence, checked by `guard/workflow.py`) and the guard plus PreToolUse hook (no external write without an approval record and a one-time ticket). Owners are agent slugs from `.claude/agents/`. Scott is the only approver. A Golf Advisor PASS, a Compliance PASS or a CMO recommendation is never approval.

Common rules for every external action:
1. Operations registers the task first (TASK_REGISTER) and logs each stage (WORKFLOW_LOG).
2. Customer-facing copy gets a Golf Advisor PASS on the final version (stage `golf_review`, Scott 2026-12-22). It then gets a Compliance PASS from an agent that did not create it, including the product accuracy check against PRODUCT_MASTER and APPROVED_CLAIMS.
3. Scott approves one exact version, target, spend cap and expiry. Operations records it in APPROVAL_QUEUE columns A to R (structured columns M to R: action type, approved-at UTC, content sha256 list, execution keys, Compliance and Golf Advisor reviews, approval source).
4. The dispatcher runs `execution/guard/cli.py authorize`. A denial stops the workflow and escalates; it is never worked around.
5. After execution: live verification, ledger entry, WORKFLOW_LOG entry, rollback plan on file.
6. Failures are logged as FAILED and never retried automatically.

## Step 2: Social

```mermaid
flowchart LR
  R[Research<br/>social-media] --> P[Content plan<br/>cmo] --> C[Creative<br/>creative-designer] --> W[Copy<br/>copywriter]
  W --> GA{Golf Advisor PASS?} --> CR{Compliance PASS?}
  CR -- REVISE/BLOCK --> W
  CR -- PASS --> A{Scott approves<br/>APR exact version}
  A -- no --> X[Stop]
  A -- yes --> G[Guard + ticket<br/>dup check vs live Buffer]
  G -- denied --> E[Escalate]
  G --> S[Schedule via Buffer<br/>create_post]
  S --> PUB[Platform publishes]
  PUB --> V[Verify live<br/>status sent, text, asset]
  V -- fail --> F[Log FAILED, tell Scott<br/>no auto-retry]
  V --> M[Analyst metrics<br/>24 h / 72 h / 7 d]
  M --> L[EXPERIMENT_REGISTER + CMO decision]
```

- Write tool: Buffer `create_post` only (dispatcher, with ticket). Social agent keeps ideas and asset uploads only.
- Duplicate prevention: execution key per channel and asset version in the approval; ledger check; payload hash check; live Buffer scan (`executors.find_duplicates`) for scheduled, sending or sent posts with the same text on the same channel.
- Rollback: before the slot, `delete_post` under a rollback ticket on Scott's word; after publication Scott deletes in the app (Buffer cannot delete published posts).
- Test: APR-005 (IG Reel + FB video, 2026-12-15 18:30 MT). Guard replay allowed both posts; a second create is denied three ways (key, payload, live). Live check scheduled for 2026-12-15 19:15 MT.

## Step 3: Website

```mermaid
flowchart LR
  AU[Audit<br/>web-cro] --> PR[Proposal<br/>risk LOW/MED] --> B[Build<br/>before/after sha256, diff]
  B --> ST[Staging preview] --> QA{Technical QA<br/>diff scope + Amazon link check}
  QA -- fail --> B
  QA --> GA{Golf Advisor PASS?} --> CR{Compliance PASS?}
  CR --> A{Scott approves APR}
  A --> BK[Backup .bak + hash]
  BK --> D[Deploy<br/>cPanel by Scott, or SFTP with ticket]
  D --> V{Verify live<br/>sha256 = after, links OK, 200}
  V -- fail --> RB[Rollback to backup<br/>verify sha256 = before]
  V --> CL[Scott clicks Amazon links]
  CL --> L[Measure click-outs]
```

- Guard refuses any path outside public content files (.htaccess, php.ini, .well-known, ssl, DNS, cgi-bin, .php) and the forbidden list (payment, security, DNS).
- Every deploy re-checks the live "before" hash (stale base stops the deploy) and re-runs the Amazon link check: each "Buy ... on Amazon" link must route to the PRODUCT_MASTER ASIN its label names.
- Deploy path today: human (cPanel File Manager), because the SFTP tool is turned off. If Scott enables SFTP later, `sftp_upload` runs only with a ticket (hook), and `exec` stays always-denied.
- Test: WEB-L3-001 (three level buttons to child ASINs). Compliance TSK-W01 PASS with conditions C1 to C5; awaiting APR-006.

## Step 4: Amazon

```mermaid
flowchart LR
  LA[Listing audit<br/>capture current content] --> K[Keyword analysis<br/>SQP / search terms] --> O[Copy + creative<br/>optimization]
  O --> PC{Policy check<br/>title 75 chars, item highlights,<br/>no prohibited chars/claims}
  PC --> GA{Golf Advisor PASS?} --> CR{Compliance PASS?}
  CR --> A{Scott approves APR}
  A --> U{Write path?}
  U -- SP-API admitted --> API[patchListingsItem<br/>VALIDATION_PREVIEW then apply]
  U -- not available --> H[Seller Central package<br/>Scott applies]
  API --> V[Verify live<br/>getListingsItem / Scott capture]
  H --> V
  V --> X[EXPERIMENT_REGISTER<br/>before/after window]
```

- Current API path (when Scott's Selling Partner connector is admitted): Listings Items API `patchListingsItem` with `mode=VALIDATION_PREVIEW` first, then the real patch; `getListingsItem` for live verification and issues. A+ Content via the A+ Content API (createContentDocument, validate, postContentDocumentApprovalSubmission) needs Brand Registry. Brand Store has no API: always a human package.
- Current policy checks (Seller Central title requirements, 2025 to 2026): title at most 75 characters for most categories with up to 125 more in the item-highlights field; no `! $ ? _ { } ^ ¬ ¦` unless in the brand; no word more than twice; no promotional or price wording. CL-005 must never appear in new listing copy (use CL-012).
- Today: no listing write path and agents cannot open amazon.com, so audits need Scott's paste or a Seller Central export, and changes are human-executed packages. Live verification is Scott's screenshot or paste.
- Test: one low-risk change on B0GVPXQ467, pending the current listing text from Scott.

## Step 5: SEO/AEO

```mermaid
flowchart LR
  TA[Technical audit<br/>crawl, sitemap, schema] --> TD{Topic discovery<br/>value test}
  TD -- thin / duplicate --> STOP[Do not produce]
  TD --> BR[Editorial brief] --> PR[Content production]
  PR --> GA{Golf Advisor PASS?} --> CR{Compliance PASS?} --> A{Scott approves APR} --> PUB[Publish via website workflow<br/>backup + ticket]
  PUB --> VI[Verify live, JSON-LD valid,<br/>sitemap, index status in GSC]
  VI --> VM[Visibility: GSC clicks, AEO panel]
```

- Value test before any page: a named query cluster with search demand or a recurring AEO question, no existing page that already answers it, and a unique asset (drill, data, video). At most one new page per week unless Scott approves more; no programmatic or templated mass pages.
- Structured data: Product, FAQPage, BreadcrumbList only with facts from PRODUCT_MASTER; never ratings or reviews that do not exist.
- Indexing verification needs Google Search Console (unverified today); until then, live fetch plus sitemap check only, reported as partial.

## Step 6: Paid media

```mermaid
flowchart LR
  RD{Readiness<br/>economics + tracking + inventory} -- not verified --> NO[No activation]
  RD --> DR[Campaign draft<br/>cap + stop rules] --> GA{Golf Advisor PASS?} --> CR{Compliance PASS?}
  CR --> A{Scott approves APR<br/>with numeric cap}
  A --> LA[Scott launches in console<br/>created paused first]
  LA --> MO[Analyst retrieval<br/>daily, rationed]
  MO --> SR{Stop rule hit?}
  SR -- yes --> PA[Pause: recommend to Scott]
  SR -- no --> MO
```

- Activation is refused by the guard unless `economics_verified` is set (SKU_ECONOMICS costs, break-even ACoS), tracking is verified and inventory is checked. Today none is verified, so no campaign may be launched.
- Account-level caps live in `policy/spend_caps.json` and the ledger sums spend per period: Amazon Ads $15/day (DEC-007), Meta $0. Agents never change budgets; the only connected ads tool (Adspirer) is read-only.
- Existing Amazon SP campaigns stay under Scott's personal monitoring (DEC-007). Stop rule recommendation (not active): pause any campaign with 7-day ACoS above break-even once break-even is known.

## Step 7: Lifecycle and partnerships

```mermaid
flowchart LR
  J[Journey design] --> CC{Consent check<br/>opt-in basis on record} --> CP[Copy] --> GA{Golf Advisor PASS?} --> CR{Compliance PASS?} --> A{Scott APR} --> SEND[Send<br/>Scott / platform] --> ME[Measure]
  PR[Creator research<br/>public sources] --> RI[Fit, usage rights,<br/>FTC disclosure plan] --> OD[Outreach draft] --> GA2{Golf Advisor PASS?} --> CR2{Compliance PASS?} --> A2{Scott APR} --> S2[Scott sends] --> REC[Record consent + rights<br/>PARTNER_PIPELINE]
```

- No email platform is connected and Amazon buyer contact is restricted by Amazon's communication rules, so lifecycle is limited to education content and an opt-in list that does not exist yet. LIFECYCLE_FLOWS FLOW-002/003 are retired (DEC-004).
- Consent records: source, timestamp, wording shown, scope; content usage rights: owner, licence, term, platforms, attribution. Both are required before any send or reuse.

## Step 8: Continuous improvement

```mermaid
flowchart LR
  C[Campaign or test closed] --> E[EXPERIMENT_REGISTER row] --> AN[Analyst readout<br/>observed, interpretation, confidence] --> CMO{CMO decision<br/>scale / maintain / revise / discontinue}
  CMO --> TR[TASK_REGISTER priorities] --> PB[Playbook change proposal<br/>Scott approves]
```

- Every executed action has an execution key; Operations links it to an EXP row. The Analyst reads the ledger plus PERFORMANCE_DATA; the CMO's decision is logged in DECISION_LOG when it changes priorities or the playbook.
- Planned rows: EXP-003 (APR-005 Reel), EXP-004 (WEB-L3-001 level routing).
