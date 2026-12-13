"""Assemble a Runtime for one server profile from config and environment."""
from __future__ import annotations

import json
import os

from .connectors import amazon_ads, amazon_sp, buffer, ga4, instagram, sheets, website
from .core.approvals import ApprovalBridge
from .core.audit import AuditLog
from .core.context import DEFAULT_STATE, Context, load_config
from .core.errors import ToolError
from .core.http import HttpClient
from .core.ratelimit import RateLimiter
from .core.runtime import Call, Runtime, ToolSpec, utcnow
from .core.secrets import SecretStore

POLICY = os.path.join(os.path.dirname(__file__), "..", "policy")


def load_matrix() -> dict:
    with open(os.path.join(POLICY, "agent_tool_matrix.json"), encoding="utf-8") as f:
        return json.load(f)


def product_master_loader(ctx, sh: sheets.Sheets):
    def load():
        pmc = ctx.config.get("product_master")
        if not pmc:
            return {}
        data, _ = sh.values(Call(request_id="product-master"), pmc["register"], pmc.get("cells", "A1:Z300"))
        rows = data.get("values", [])
        if not rows:
            return {}
        head = rows[0]
        out = {}
        for r in rows[1:]:
            d = {h: (r[i] if i < len(r) else "") for i, h in enumerate(head)}
            pid = d.get(pmc["key_column"], "").strip()
            if pid:
                out[pid] = {dst: d.get(src, "") for src, dst in pmc.get("columns", {}).items()}
        if pmc.get("allowed_parent_asins"):
            out["_allowed_parent_asins"] = {"asins": pmc["allowed_parent_asins"]}
        return out
    return load


def build(profile: str, *, config: dict | None = None, environ: dict | None = None, transport=None, sleep=None,
          clock=None, now=None, matrix: dict | None = None, caller: str | None = None, approvals_fetch=None,
          product_master=None) -> Runtime:
    env = environ if environ is not None else os.environ
    cfg = config or load_config(env.get("IONEAGLE_MCP_CONFIG"))
    state = env.get("IONEAGLE_EXEC_STATE", DEFAULT_STATE)
    secrets = SecretStore(cfg.get("secrets", {}), env, now=now)
    http = HttpClient(transport, **({"sleep": sleep} if sleep else {}))
    limiter = RateLimiter(os.path.join(state, "integrations_ratelimit.json"),
                          {cid: c.get("rate_limit", {}) for cid, c in cfg.get("connectors", {}).items()},
                          **({"clock": clock} if clock else {}))
    ctx = Context(cfg, secrets, http, limiter, environ=env)
    sh = sheets.Sheets(ctx)
    ctx.bridge = ApprovalBridge(
        state, fetch_approvals=approvals_fetch or sh.approval_snapshot,
        fetch_product_master=(lambda: product_master) if product_master is not None else product_master_loader(ctx, sh),
        connector_health=ctx.health, now=now,
        allow_snapshot=env.get("IONEAGLE_ALLOW_APPROVAL_SNAPSHOT") == "1",
        snapshot_path=env.get("IONEAGLE_APPROVAL_SNAPSHOT"))
    rt = Runtime(ctx, profile, caller or env.get("IONEAGLE_MCP_CALLER", "dispatcher"), matrix or load_matrix(),
                 AuditLog(os.path.join(state, "integrations_audit.jsonl")))
    specs: list[ToolSpec] = []
    specs += sheets.tools(ctx, sh)
    specs += buffer.tools(ctx, buffer.Buffer(ctx))
    specs += instagram.tools(ctx, instagram.Instagram(ctx))
    specs += ga4.tools(ctx)
    specs += amazon_ads.tools(ctx)
    specs += amazon_sp.tools(ctx)
    specs += website.tools(ctx)
    specs.append(status_tool(ctx, profile))
    specs.append(status_tool(ctx, profile, kind="write"))
    for s in specs:
        rt.register(s)
    return rt


def status_tool(ctx, profile, kind="read") -> ToolSpec:
    def handler(ctx, args, call):
        out = []
        for cid, c in sorted(ctx.config.get("connectors", {}).items()):
            st = ctx.secrets.status(cid) if cid in ctx.config.get("secrets", {}) else {"status": "not_required"}
            enabled, why = ctx.live_writes_enabled(cid)
            out.append({"connector_id": cid, "system": c.get("system", ""), "enabled": bool(c.get("enabled")),
                        "not_provisioned_reason": None if c.get("enabled") else c.get("not_provisioned_reason", ""),
                        "credential": {k: v for k, v in st.items() if k in ("status", "expires_at", "reference_kind", "detail")},
                        "live_writes": enabled, "live_writes_reason": why or None,
                        "rate_limit_state": ctx.limiter.snapshot(cid)})
        call.source = {"system": "ioneagle-mcp", "endpoint": "local status", "source_timestamp": utcnow(), "retrieved_at": utcnow()}
        return {"profile": profile, "connectors": out}
    if kind == "write":
        handler_name = "integration_status_write"
    else:
        handler_name = "integration_status"
    return ToolSpec(name=handler_name, connector_id="LOCAL", kind=kind, handler=handler, timeout_s=15,
                    description="Show each connector's provisioning, credential status (never the secret), live-write switch and rate-limit state.",
                    input_schema={"type": "object", "additionalProperties": False, "properties": {}},
                    data_schema={"type": "object", "required": ["profile", "connectors"], "properties": {
                        "profile": {"type": "string"}, "connectors": {"type": "array"}}},
                    annotations={"readOnlyHint": True})


__all__ = ["build", "ToolError"]
