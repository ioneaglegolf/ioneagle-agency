"""CON-002 GA4 via the official Google Analytics Data API v1beta (runReport).

Auth: Google service account (added as Viewer on the GA4 property) or an
authorized_user refresh token with analytics.readonly. Every request asks for
returnPropertyQuota; the remaining hourly/daily tokens are returned and, when
they run out, the connector blocks locally. Standard-property quotas:
200,000 tokens/day, 40,000/hour, 10 concurrent requests.
Status 2026-12-13: GA4 G-9TDLJRHWRX is installed through GTM, but the agency
has no read access yet, so the connector is disabled in config until it does.
"""
from __future__ import annotations

from ..core.errors import ToolError
from ..core.runtime import ToolSpec, utcnow
from .google_auth import GoogleTokenProvider, google_error

CID = "CON-002"
SCOPES = ["https://www.googleapis.com/auth/analytics.readonly"]
METRICS = ["sessions", "totalUsers", "newUsers", "activeUsers", "screenPageViews", "engagedSessions", "engagementRate",
           "averageSessionDuration", "eventCount", "keyEvents", "bounceRate"]
DIMENSIONS = ["date", "sessionDefaultChannelGroup", "sessionSourceMedium", "sessionCampaignName", "landingPage",
              "pagePath", "eventName", "linkUrl", "linkDomain", "deviceCategory", "country"]
DATE = r"^([0-9]{4}-[0-9]{2}-[0-9]{2}|today|yesterday|[0-9]{1,3}daysAgo)$"


def tools(ctx) -> list[ToolSpec]:
    tokens = GoogleTokenProvider(ctx, CID, SCOPES)

    def run_report(ctx, args, call):
        c = ctx.require_provisioned(CID)
        prop = str(c.get("property_id", ""))
        if not prop.isdigit():
            raise ToolError("NOT_PROVISIONED", "GA4 numeric property_id is not set in config")
        body = {"dateRanges": [{"startDate": args["start_date"], "endDate": args["end_date"]}],
                "metrics": [{"name": m} for m in args["metrics"]],
                "dimensions": [{"name": d} for d in args.get("dimensions", [])],
                "limit": args.get("limit", 1000), "returnPropertyQuota": True}
        f = args.get("filter")
        if f:
            body["dimensionFilter"] = {"filter": {"fieldName": f["dimension"], "stringFilter": {
                "matchType": f["match"], "value": f["value"], "caseSensitive": False}}}
        tok = tokens.token(call)
        resp = ctx.api(call, CID, "POST", f"https://analyticsdata.googleapis.com/v1beta/properties/{prop}:runReport",
                       headers={"Authorization": f"Bearer {tok}"}, json_body=body)
        if resp.status == 401:
            tokens.invalidate()
        if resp.status != 200:
            raise google_error(resp, CID)
        r = resp.json() or {}
        q = r.get("propertyQuota") or {}
        for k in ("tokensPerHour", "tokensPerDay"):
            rem = (q.get(k) or {}).get("remaining")
            if rem is not None and int(rem) <= 0:
                ctx.limiter.block(CID, 3600 if k == "tokensPerHour" else 86400)
        dh = [h["name"] for h in r.get("dimensionHeaders", [])]
        mh = [h["name"] for h in r.get("metricHeaders", [])]
        rows = [dict(zip(dh, [v.get("value") for v in row.get("dimensionValues", [])]),
                     **dict(zip(mh, [v.get("value") for v in row.get("metricValues", [])]))) for row in r.get("rows", [])]
        call.source = {"system": "Google Analytics Data API v1beta", "endpoint": f"properties/{prop}:runReport",
                       "source_timestamp": None, "retrieved_at": utcnow()}
        return {"property_id": prop, "date_range": {"start": args["start_date"], "end": args["end_date"]}, "row_count": r.get("rowCount", len(rows)),
                "rows": rows, "property_quota": {k: (q.get(k) or {}) for k in ("tokensPerDay", "tokensPerHour", "concurrentRequests")},
                "data_note": "GA4 data can lag 24-48 h; the last two days may be restated."}

    return [ToolSpec(
        name="ga4_run_report", connector_id=CID, kind="read", handler=run_report, timeout_s=60,
        description="Run a bounded GA4 report (allowlisted metrics and dimensions, max 1000 rows). Amazon click-outs are GA4 'click' events with a linkUrl/linkDomain on amazon.com. Read-only.",
        input_schema={"type": "object", "additionalProperties": False, "required": ["start_date", "end_date", "metrics"], "properties": {
            "start_date": {"type": "string", "pattern": DATE}, "end_date": {"type": "string", "pattern": DATE},
            "metrics": {"type": "array", "minItems": 1, "maxItems": 10, "uniqueItems": True, "items": {"type": "string", "enum": METRICS}},
            "dimensions": {"type": "array", "maxItems": 4, "uniqueItems": True, "items": {"type": "string", "enum": DIMENSIONS}},
            "filter": {"type": "object", "additionalProperties": False, "required": ["dimension", "match", "value"], "properties": {
                "dimension": {"type": "string", "enum": DIMENSIONS},
                "match": {"type": "string", "enum": ["EXACT", "CONTAINS", "BEGINS_WITH"]},
                "value": {"type": "string", "minLength": 1, "maxLength": 200}}},
            "limit": {"type": "integer", "minimum": 1, "maximum": 1000}}},
        data_schema={"type": "object", "required": ["property_id", "row_count", "rows", "property_quota"], "properties": {
            "property_id": {"type": "string"}, "row_count": {"type": "integer"}, "rows": {"type": "array"}, "property_quota": {"type": "object"}}},
        annotations={"readOnlyHint": True})]
