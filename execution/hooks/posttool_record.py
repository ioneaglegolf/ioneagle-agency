#!/usr/bin/env python3
"""PostToolUse hook: record the result of every intercepted external tool call.

Writes SUCCEEDED or FAILED to the ledger for the execution key whose ticket was
consumed for this exact payload. A failure is logged and never retried here;
retries need a new guard decision with retry_of_failed_reviewed set.
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from execution.guard.guard import load_json, payload_hash  # noqa: E402
from execution.guard.ledger import Ledger  # noqa: E402
from execution.hooks.pretool_guard import state_dir  # noqa: E402


def looks_failed(resp) -> bool:
    s = json.dumps(resp, ensure_ascii=False).lower() if not isinstance(resp, str) else resp.lower()
    if isinstance(resp, dict) and (resp.get("is_error") or resp.get("error")):
        return True
    return any(k in s[:2000] for k in ('"error":{', '"status":"error"', "is_error\":true", "rate limit", "unauthorized", "forbidden", "expired token", "invalid_grant"))


def record(event: dict) -> str | None:
    tool = event.get("tool_name", "")
    hooks = load_json("action_catalog.json")["hook_tools"]
    if tool not in hooks["external"] and tool not in hooks["spend_capped"]:
        return None
    sd = state_dir()
    ledger = Ledger(os.path.join(sd, "ledger.jsonl"))
    ph = payload_hash(event.get("tool_input", {}) or {})
    key = None
    tdir = os.path.join(sd, "tickets")
    for name in sorted(os.listdir(tdir)) if os.path.isdir(tdir) else []:
        with open(os.path.join(tdir, name)) as f:
            t = json.load(f)
        if t.get("tool_name") == tool and t.get("payload_sha256") == ph and t.get("status") == "CONSUMED":
            key = t["execution_key"]
    resp = event.get("tool_response")
    failed = looks_failed(resp)
    ledger.append("FAILED" if failed else "SUCCEEDED", execution_key=key, tool_name=tool, payload_sha256=ph,
                  response_excerpt=json.dumps(resp, ensure_ascii=False)[:600] if resp is not None else None)
    return "FAILED" if failed else "SUCCEEDED"


def main():
    try:
        record(json.load(sys.stdin))
    except Exception as e:
        print(f"IONEAGLE GUARD post-hook error: {e}", file=sys.stderr)
    sys.exit(0)


if __name__ == "__main__":
    main()
