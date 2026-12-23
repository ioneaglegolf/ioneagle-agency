# Agent definition manifest (Layer 1)

| # | Agent | File | SHA-256 (12) | Tools allowlist | Owns registers |
|---|---|---|---|---|---|
| 01 | CMO | ioneagle-cmo.md | 8d78d66ecc2e | Read, Glob, Grep, Write | CAMPAIGN_REGISTER, 90_DAY_STRATEGY (proposes DECISION_LOG and BUSINESS_OBJECTIVES rows; Scott decides) |
| 02 | Marketing Analyst | ioneagle-marketing-analyst.md | 15566dc35431 | Read, Glob, Grep, Write, WebSearch, WebFetch | METRICS_DICTIONARY, PERFORMANCE_DATA, EXPERIMENT_REGISTER, COMPETITOR_RESEARCH, SOCIAL_INTELLIGENCE |
| 03 | Creative Designer | ioneagle-creative-designer.md | bd9ba42683e1 | Read, Glob, Grep, Write | None (submits ASSET_REGISTER rows to Operations) |
| 04 | Copywriter | ioneagle-copywriter.md | 8ad7ecf50c69 | Read, Glob, Grep, Write | None (submits copy versions to Operations/ASSET_REGISTER) |
| 05 | Social Media | ioneagle-social-media.md | eeb239349b7e | Read, Glob, Grep, Write | CONTENT_CALENDAR, COMMUNITY_LOG |
| 06 | SEO AEO | ioneagle-seo-aeo.md | 432e917e250f | Read, Glob, Grep, Write, WebSearch, WebFetch | KEYWORD_MAP, AEO_QUERY_PANEL |
| 07 | Web CRO | ioneagle-web-cro.md | fbed560ad540 | Read, Glob, Grep, Write, WebFetch | WEBSITE_BACKLOG |
| 08 | Amazon FBA | ioneagle-amazon-fba.md | 8fa732104eae | Read, Glob, Grep, Write, WebFetch | AMAZON_LISTING_AUDIT (proposes PRODUCT_MASTER identifier updates to Scott) |
| 09 | Paid Media | ioneagle-paid-media.md | 92df0019f56d | Read, Glob, Grep, Write | AD_CAMPAIGN_PLAN |
| 10 | CRM Lifecycle | ioneagle-crm-lifecycle.md | 93a04de8b926 | Read, Glob, Grep, Write | LIFECYCLE_FLOWS |
| 11 | Partnerships | ioneagle-partnerships.md | 964e4850f008 | Read, Glob, Grep, Write, WebSearch, WebFetch | PARTNER_PIPELINE |
| 12 | Marketing Operations | ioneagle-marketing-operations.md | c4cf5d319e75 | Read, Glob, Grep, Write | TASK_REGISTER, APPROVAL_QUEUE, ASSET_REGISTER, CONNECTOR_REGISTER, WORKFLOW_LOG, ARCHIVE_INDEX |
| 13 | Compliance Reviewer | ioneagle-compliance-reviewer.md | defb9b987d03 | Read, Glob, Grep, Write | APPROVED_CLAIMS (status changes require Scott) |
| 14 | Golf Advisor (added 2026-12-22) | ioneagle-golf-advisor.md | da6fb6387fe6 | Read, Glob, Grep, Write, WebSearch, WebFetch, search_files, read_file_content, get_file_metadata, get_spreadsheet, get_values, get_account_status, list_recent_posts, list_post_comments, get_account, list_channels, get_channel, list_posts, get_post | GOLF_ADVISOR_LOG (rows added by the dispatching session) |

Rows 01 to 13 record the Layer 1 versions. Those files have changed since; git history has the current versions.
