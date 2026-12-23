"""CON-005 Amazon Selling Partner API, Listings Items API v2021-08-01.

Status 2026-12-13: NOT PROVISIONED. Scott's Selling Partner access is on the
waitlist, so the connector is disabled in config and every tool returns
NOT_PROVISIONED with the setup steps. The code path is complete so enabling
needs only config + credentials + the owner's approval.

Auth: LWA refresh token of a registered SP-API application (self-authorized
private app), header x-amz-access-token. Listings Items rate limits (per
Amazon's docs, verify at enablement): getListingsItem 5 rps burst 10,
patchListingsItem 5 rps burst 5. Throttling returns HTTP 429.

Write safety: amazon_listing_patch only accepts content attributes. Price,
offer, quantity and fulfillment paths are refused (price changes are
forbidden). dry_run uses Amazon's own mode=VALIDATION_PREVIEW, which checks
the patch against the product type without changing the listing.
"""
from __future__ import annotations

import urllib.parse

from ..core.errors import ToolError
from ..core.runtime import ToolSpec, utcnow
from .amazon_lwa import LwaTokens
from .common import WRITE_DATA_SCHEMA, WRITE_REQUIRED, run_write, write_props

CID = "CON-005"
HOST = "https://sellingpartnerapi-na.amazon.com"
US = "ATVPDKIKX0DER"
SKU = r"^[A-Za-z0-9._\-]{1,40}$"
ALLOWED_ATTRS = {"item_name", "bullet_point", "product_description", "generic_keyword", "special_feature", "material",
                 "item_type_keyword", "target_audience_keyword", "included_components"}
FORBIDDEN_ATTRS = {"purchasable_offer", "list_price", "fulfillment_availability", "merchant_suggested_asin", "externally_assigned_product_identifier"}


def tools(ctx) -> list[ToolSpec]:
    lwa = LwaTokens(ctx, CID)

    def sp(call, method, path, query, body=None, is_write=False):
        ctx.require_provisioned(CID)
        tok = lwa.token(call)
        url = f"{HOST}{path}?{urllib.parse.urlencode(query)}"
        resp = ctx.api(call, CID, method, url, headers={"x-amz-access-token": tok, "Accept": "application/json"},
                       json_body=body, is_write=is_write)
        if resp.status in (401, 403):
            lwa.invalidate()
            raise ToolError("CREDENTIALS_EXPIRED", f"SP-API rejected the token (HTTP {resp.status})")
        if resp.status not in (200,):
            errs = (resp.json() or {}).get("errors", []) if resp.body else []
            raise ToolError("UPSTREAM_REJECTED", f"SP-API HTTP {resp.status}", {"errors": errs[:5]})
        return resp.json() or {}

    def seller_id():
        s = ctx.connector(CID).get("seller_id", "")
        if not s:
            raise ToolError("NOT_PROVISIONED", "SP-API seller_id is not set in config")
        return s

    def get_listing(ctx, args, call):
        ctx.require_provisioned(CID)
        d = sp(call, "GET", f"/listings/2021-08-01/items/{seller_id()}/{urllib.parse.quote(args['sku'])}",
               {"marketplaceIds": US, "includedData": ",".join(args.get("included_data", ["summaries", "attributes", "issues"]))})
        summ = (d.get("summaries") or [{}])[0]
        call.source = {"system": "SP-API Listings Items 2021-08-01", "endpoint": "getListingsItem",
                       "source_timestamp": summ.get("lastUpdatedDate"), "retrieved_at": utcnow()}
        return {"sku": d.get("sku", args["sku"]), "asin": summ.get("asin"), "status": summ.get("status", []),
                "item_name": summ.get("itemName"), "attributes": d.get("attributes", {}), "issues": d.get("issues", [])}

    def patch(ctx, args, call):
        bad = []
        for p in args["patches"]:
            attr = p["path"].split("/")[2]
            if attr in FORBIDDEN_ATTRS or attr not in ALLOWED_ATTRS:
                bad.append(attr)
        if bad:
            raise ToolError("PERMISSION_DENIED", "only content attributes may be patched; price/offer/inventory paths are forbidden", {"attributes": bad})
        body = {"productType": args["product_type"], "patches": args["patches"]}
        payload = {"sku": args["sku"], "marketplaceIds": US, **body}
        notes = []

        def execute():
            d = sp(call, "PATCH", f"/listings/2021-08-01/items/{seller_id()}/{urllib.parse.quote(args['sku'])}",
                   {"marketplaceIds": US, "includedData": "issues"}, body, is_write=True)
            if d.get("status") != "ACCEPTED":
                raise ToolError("UPSTREAM_REJECTED", f"SP-API status {d.get('status')}", {"issues": d.get("issues", [])[:10]})
            call.source = {"system": "SP-API Listings Items 2021-08-01", "endpoint": "patchListingsItem", "source_timestamp": utcnow(), "retrieved_at": utcnow()}
            return {"platform_id": d.get("submissionId"), "status": d.get("status"), "issues": d.get("issues", [])}

        out = run_write(ctx, args, call, tool="amazon_listing_patch", action_type="amazon.listing_update", cid=CID,
                        payload=payload, target={"asin": args["asin"], "seller_sku": args["sku"]}, execute=execute, notes=notes)
        if out["status"] == "DRY_RUN":
            try:
                d = sp(call, "PATCH", f"/listings/2021-08-01/items/{seller_id()}/{urllib.parse.quote(args['sku'])}",
                       {"marketplaceIds": US, "includedData": "issues", "mode": "VALIDATION_PREVIEW"}, body)
                out["platform_result"] = {"validation_preview": {"status": d.get("status"), "issues": d.get("issues", [])}}
            except ToolError as e:
                out["notes"].append(f"Amazon VALIDATION_PREVIEW not run: {e.code} {e.message}")
        return out

    return [
        ToolSpec(name="amazon_sp_get_listing", connector_id=CID, kind="read", handler=get_listing, timeout_s=30,
                 description="Read one Amazon listing (summary, attributes, issues) by seller SKU through SP-API. Not provisioned until Amazon admits the account.",
                 input_schema={"type": "object", "additionalProperties": False, "required": ["sku"], "properties": {
                     "sku": {"type": "string", "pattern": SKU},
                     "included_data": {"type": "array", "maxItems": 4, "uniqueItems": True,
                                       "items": {"type": "string", "enum": ["summaries", "attributes", "issues", "offers"]}}}},
                 data_schema={"type": "object", "required": ["sku"], "properties": {"sku": {"type": "string"}}},
                 annotations={"readOnlyHint": True}),
        ToolSpec(name="amazon_listing_patch", connector_id=CID, kind="write", action_type="amazon.listing_update",
                 handler=patch, timeout_s=60,
                 description="Patch content attributes (title, bullets, description, keywords) of one Amazon listing. Price/offer/inventory are refused. dry_run runs the approval preflight and Amazon's VALIDATION_PREVIEW. Not provisioned yet.",
                 input_schema={"type": "object", "additionalProperties": False,
                               "required": WRITE_REQUIRED + ["sku", "asin", "product_type", "patches", "compliance_review", "content"],
                               "properties": write_props({
                                   "sku": {"type": "string", "pattern": SKU},
                                   "asin": {"type": "string", "pattern": r"^B0[A-Z0-9]{8}$"},
                                   "product_type": {"type": "string", "pattern": r"^[A-Z_]{2,60}$"},
                                   "patches": {"type": "array", "minItems": 1, "maxItems": 10, "items": {
                                       "type": "object", "additionalProperties": False, "required": ["op", "path"], "properties": {
                                           "op": {"type": "string", "enum": ["replace", "delete"]},
                                           "path": {"type": "string", "pattern": r"^/attributes/[a-z_]{2,60}$"},
                                           "value": {"type": "array", "maxItems": 10, "items": {"type": "object"}}}}}})},
                 data_schema=WRITE_DATA_SCHEMA, annotations={"destructiveHint": True, "openWorldHint": True}),
    ]
