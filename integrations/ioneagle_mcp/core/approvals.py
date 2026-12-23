"""Bridge from write tools to the Layer 3 guard (execution/guard).

Write tools never decide approval themselves. They build a guard request whose
action type and tool name are fixed by the tool (not by the model), then:

  preflight()  runs Guard.authorize against a throw-away copy of the ledger:
               full approval/duplicate/content checks, no ticket, no state change.
               Used by dry_run.
  start()      runs Guard.authorize against the real ledger. On ALLOWED the
               tool itself is the executor: it consumes the one-time ticket and
               writes STARTED before the platform call.
  finish()     writes SUCCEEDED, FAILED or OUTCOME_UNKNOWN for the key.

Approval records come from APPROVAL_QUEUE!A1:R read live through the Sheets
API with the integration's own read-only credential. In live mode a snapshot
file is refused, which closes the "forged snapshot" gap noted in
execution/docs/SECURITY_AND_APPROVAL_POLICY.md.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
from datetime import datetime, timezone

from . import audit  # noqa: F401  (puts the repo root on sys.path for execution.guard)
from .errors import ToolError

from execution.guard.guard import Guard, load_approvals, payload_hash  # noqa: E402
from execution.guard.ledger import Ledger  # noqa: E402

SERVER_PREFIX = "mcp__ioneagle-write__"


class ApprovalBridge:
    def __init__(self, state_dir: str, fetch_approvals, fetch_product_master=None, connector_health=None, now=None,
                 allow_snapshot: bool = False, snapshot_path: str | None = None):
        """fetch_approvals(): returns the raw Sheets values response for APPROVAL_QUEUE!A1:R."""
        self.state_dir = state_dir
        self.fetch_approvals = fetch_approvals
        self.fetch_product_master = fetch_product_master or (lambda: {})
        self.connector_health = connector_health or (lambda cid: {})
        self._now = now
        self.allow_snapshot = allow_snapshot
        self.snapshot_path = snapshot_path
        os.makedirs(os.path.join(state_dir, "tickets"), exist_ok=True)
        self.ledger = Ledger(os.path.join(state_dir, "ledger.jsonl"))

    def _approvals(self, live: bool):
        if self.snapshot_path:
            if live or not self.allow_snapshot:
                raise ToolError("APPROVAL_DENIED", "approval snapshots are refused for live writes; APPROVAL_QUEUE must be read live")
            with open(self.snapshot_path, encoding="utf-8") as f:
                return load_approvals(json.load(f))
        return load_approvals(self.fetch_approvals())

    def _guard(self, ledger: Ledger, state_dir: str, cid: str) -> Guard:
        return Guard(ledger, state_dir, product_master=self.fetch_product_master(),
                     connectors={cid: self.connector_health(cid)}, now=self._now)

    def preflight(self, req: dict) -> dict:
        approvals = self._approvals(live=False)
        tmp = tempfile.mkdtemp(prefix="ioneagle-preflight-")
        try:
            shutil.copyfile(self.ledger.path, os.path.join(tmp, "ledger.jsonl"))
            g = self._guard(Ledger(os.path.join(tmp, "ledger.jsonl")), tmp, req.get("connector_id", ""))
            d = g.authorize(dict(req), approvals)
            return {"allowed": d.allowed, "reasons": d.reasons, "escalate_to": d.escalate_to}
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def start(self, req: dict) -> dict:
        approvals = self._approvals(live=True)
        g = self._guard(self.ledger, self.state_dir, req.get("connector_id", ""))
        d = g.authorize(req, approvals)
        if not d.allowed:
            code = "DUPLICATE" if any(r.startswith(("DUPLICATE", "FAILED_NEEDS_REVIEW")) for r in d.reasons) else "APPROVAL_DENIED"
            raise ToolError(code, "Layer 3 guard denied the action", {"reasons": d.reasons, "escalate_to": d.escalate_to})
        t = d.ticket
        path = os.path.join(self.state_dir, "tickets", t["ticket_id"] + ".json")
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        t.update(status="CONSUMED", consumed_at=now, consumed_by="ioneagle-mcp")
        with open(path, "w") as f:
            json.dump(t, f, indent=1)
        self.ledger.append("STARTED", execution_key=t["execution_key"], tool_name=t["tool_name"], payload_sha256=t["payload_sha256"],
                           approval_id=t["approval_id"], ticket_id=t["ticket_id"], executor="ioneagle-mcp")
        return t

    def finish(self, ticket: dict, outcome: str, **evidence) -> None:
        event = {"SUCCEEDED": "SUCCEEDED", "FAILED": "FAILED"}.get(outcome, "FAILED")
        self.ledger.append(event, execution_key=ticket["execution_key"], tool_name=ticket["tool_name"],
                           payload_sha256=ticket["payload_sha256"], outcome=outcome, executor="ioneagle-mcp", **evidence)

    def key_state(self, key: str):
        return self.ledger.key_state(key)


def build_request(tool_name: str, action_type: str, connector_id: str, platform_payload: dict, args: dict, target: dict) -> dict:
    """The guard request. action_type and tool_name come from the tool definition, never from the model."""
    auth = args.get("authorization", {})
    req = {
        "action_type": action_type,
        "tool_name": SERVER_PREFIX + tool_name,
        "tool_input": platform_payload,
        "execution_key": args.get("execution_key", ""),
        "origin": args.get("origin", ""),
        "target": target,
        "connector_id": connector_id,
        "content": args.get("content", []),
        "compliance_review": args.get("compliance_review", {}),
        "product_facts": args.get("product_facts", []),
        "retry_of_failed_reviewed": bool(args.get("retry_of_failed_reviewed", False)),
    }
    if auth.get("approval_id"):
        req["approval_id"] = auth["approval_id"]
    if auth.get("recurring_auth_id"):
        req["recurring_auth_id"] = auth["recurring_auth_id"]
    return req


__all__ = ["ApprovalBridge", "build_request", "payload_hash", "SERVER_PREFIX"]
