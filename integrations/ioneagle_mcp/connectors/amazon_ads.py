"""CON-006 Amazon Ads via the official Amazon Ads API (read only).

Auth: LWA refresh token of an Amazon Ads API client (application approved by
Amazon Ads), headers Amazon-Advertising-API-ClientId and
Amazon-Advertising-API-Scope (profile ID). Throttling returns HTTP 429 with
Retry-After, which the HTTP client honours.
No write tools: budget and campaign changes stay with Scott in the console
(DEC-007). Status 2026-12-13: the agency reads Amazon Ads through Adspirer;
it has no Ads API client of its own, so this connector is disabled in config.
"""
from __future__ import annotations

from ..core.errors import ToolError
from ..core.runtime import ToolSpec, utcnow
from .amazon_lwa import LwaTokens

CID = "CON-006"
HOSTS = {"NA": "https://advertising-api.amazon.com", "EU": "https://advertising-api-eu.amazon.com", "FE": "https://advertising-api-fe.amazon.com"}


def tools(ctx) -> list[ToolSpec]:
    lwa = LwaTokens(ctx, CID)

    def call_api(call, method, path, profile=None, body=None, content_type="application/json"):
        c = ctx.require_provisioned(CID)
        tok = lwa.token(call)
        h = {"Authorization": f"Bearer {tok}", "Amazon-Advertising-API-ClientId": lwa.client_id(), "Content-Type": content_type,
             "Accept": content_type}
        if profile:
            h["Amazon-Advertising-API-Scope"] = profile
        resp = ctx.api(call, CID, method, HOSTS[c.get("region", "NA")] + path, headers=h, json_body=body)
        if resp.status == 401:
            lwa.invalidate()
            raise ToolError("CREDENTIALS_EXPIRED", "Amazon Ads rejected the access token")
        if resp.status != 200:
            raise ToolError("UPSTREAM_REJECTED", f"Amazon Ads HTTP {resp.status}", {"http_status": resp.status})
        return resp.json()

    def profiles(ctx, args, call):
        data = call_api(call, "GET", "/v2/profiles") or []
        call.source = {"system": "Amazon Ads API", "endpoint": "GET /v2/profiles", "source_timestamp": None, "retrieved_at": utcnow()}
        return {"profiles": [{"profile_id": str(p.get("profileId")), "country": p.get("countryCode"), "type": (p.get("accountInfo") or {}).get("type")} for p in data]}

    def campaigns(ctx, args, call):
        profile = ctx.connector(CID).get("profile_id", "")
        if not profile.isdigit():
            raise ToolError("NOT_PROVISIONED", "Amazon Ads profile_id is not set in config")
        body = {"maxResults": args.get("max_results", 100)}
        if args.get("states"):
            body["stateFilter"] = {"include": args["states"]}
        ct = "application/vnd.spCampaign.v3+json"
        data = call_api(call, "POST", "/sp/campaigns/list", profile, body, ct) or {}
        out = [{"campaign_id": str(c.get("campaignId")), "name": c.get("name"), "state": c.get("state"),
                "daily_budget": (c.get("budget") or {}).get("budget"), "targeting": c.get("targetingType"),
                "start_date": c.get("startDate")} for c in data.get("campaigns", [])]
        call.source = {"system": "Amazon Ads API (Sponsored Products v3)", "endpoint": "POST /sp/campaigns/list",
                       "source_timestamp": None, "retrieved_at": utcnow()}
        return {"profile_id": profile, "count": len(out), "campaigns": out}

    return [
        ToolSpec(name="amazon_ads_list_profiles", connector_id=CID, kind="read", handler=profiles, timeout_s=30,
                 description="List Amazon Ads profiles the agency's Ads API client can see. Read-only.",
                 input_schema={"type": "object", "additionalProperties": False, "properties": {}},
                 data_schema={"type": "object", "required": ["profiles"], "properties": {"profiles": {"type": "array"}}},
                 annotations={"readOnlyHint": True}),
        ToolSpec(name="amazon_ads_list_campaigns", connector_id=CID, kind="read", handler=campaigns, timeout_s=45,
                 description="List Sponsored Products campaigns with state and daily budget. Read-only; budgets are changed only by Scott (DEC-007).",
                 input_schema={"type": "object", "additionalProperties": False, "properties": {
                     "states": {"type": "array", "maxItems": 3, "uniqueItems": True, "items": {"type": "string", "enum": ["ENABLED", "PAUSED", "ARCHIVED"]}},
                     "max_results": {"type": "integer", "minimum": 1, "maximum": 100}}},
                 data_schema={"type": "object", "required": ["profile_id", "count", "campaigns"], "properties": {
                     "profile_id": {"type": "string"}, "count": {"type": "integer"}, "campaigns": {"type": "array"}}},
                 annotations={"readOnlyHint": True}),
    ]
