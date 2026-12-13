#!/usr/bin/env python3
"""PreToolUse hook: external write and spend tools run only with a valid ticket.

Claude Code passes the pending tool call as JSON on stdin. For tools listed in
policy/action_catalog.json hook_tools:
  always_deny   -> denied, always.
  external      -> needs an unused, unexpired ticket whose tool name and payload
                   sha256 match this exact call, and whose execution key is not
                   already STARTED or SUCCEEDED in the ledger.
  spend_capped  -> as external, and the call's amount field must be present and
                   no larger than the ticket's approved amount.
The hook consumes the ticket and writes STARTED to the ledger before the tool
runs. It fails closed: any error denies. Other tools pass through untouched.
"""
import json
import os
import sys
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from execution.guard.guard import load_json, parse_ts, payload_hash  # noqa: E402
from execution.guard.ledger import Ledger  # noqa: E402

DEFAULT_STATE = "/mnt/project-files/ioneagle-agency/execution/state"


def state_dir() -> str:
    return os.environ.get("IONEAGLE_EXEC_STATE", DEFAULT_STATE)


def decide(event: dict) -> tuple[str, str]:
    """Return (decision, reason): decision is 'deny' or 'pass'."""
    tool = event.get("tool_name", "")
    tool_input = event.get("tool_input", {}) or {}
    hooks = load_json("action_catalog.json")["hook_tools"]
    if tool in hooks["always_deny"]:
        return "deny", f"IONEAGLE GUARD: {tool} is never allowed: {hooks['always_deny'][tool]}"
    spend = hooks["spend_capped"].get(tool)
    action = hooks["external"].get(tool) or (spend or {}).get("action")
    if not action:
        return "pass", ""

    if spend and spend.get("free_when_amount_absent") and not tool_input.get(spend["amount_field"]):
        return "pass", ""
    sd = state_dir()
    tdir = os.path.join(sd, "tickets")
    if not os.path.isdir(tdir):
        return "deny", f"IONEAGLE GUARD: no ticket store at {tdir}; {tool} ({action}) needs an approved ticket. Run the guard first."
    ledger = Ledger(os.path.join(sd, "ledger.jsonl"))
    ph = payload_hash(tool_input)
    now = datetime.now(timezone.utc)
    for name in sorted(os.listdir(tdir)):
        if not name.endswith(".json"):
            continue
        path = os.path.join(tdir, name)
        with open(path) as f:
            t = json.load(f)
        if t.get("tool_name") != tool or t.get("payload_sha256") != ph or t.get("status") != "ISSUED":
            continue
        exp = parse_ts(t.get("expires_at"))
        if not exp or now >= exp:
            return "deny", f"IONEAGLE GUARD: ticket {t['ticket_id']} expired at {t.get('expires_at')}. Re-run the guard."
        st = ledger.key_state(t["execution_key"])
        if st in ("STARTED", "SUCCEEDED"):
            return "deny", f"IONEAGLE GUARD: duplicate. Execution key {t['execution_key']} is already {st}."
        if spend:
            amt = tool_input.get(spend["amount_field"])
            if amt is None:
                return "deny", f"IONEAGLE GUARD: {tool} must set {spend['amount_field']} so spend is capped."
            if float(amt) > float(t.get("spend_amount") or 0):
                return "deny", f"IONEAGLE GUARD: {spend['amount_field']}={amt} exceeds the approved {t.get('spend_amount')}."
        # consume ticket, then record STARTED
        t["status"] = "CONSUMED"
        t["consumed_at"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
        with open(path, "w") as f:
            json.dump(t, f, indent=1)
        ledger.append("STARTED", execution_key=t["execution_key"], tool_name=tool, payload_sha256=ph,
                      approval_id=t.get("approval_id"), ticket_id=t["ticket_id"], session=event.get("session_id"),
                      spend_account=t.get("spend_account"), spend_period=t.get("spend_period"),
                      spend_amount=t.get("spend_amount", 0))
        return "pass", f"IONEAGLE GUARD: ticket {t['ticket_id']} consumed for {t['execution_key']}"
    ledger.append("BLOCKED_NO_TICKET", tool_name=tool, payload_sha256=ph, action_type=action, session=event.get("session_id"))
    return "deny", (f"IONEAGLE GUARD: {tool} ({action}) has no matching approved ticket for this exact payload. "
                    "Run execution/guard/cli.py authorize with an approval record from APPROVAL_QUEUE. Stop and escalate to Scott.")


def main():
    try:
        event = json.load(sys.stdin)
        decision, reason = decide(event)
    except Exception as e:  # fail closed
        decision, reason = "deny", f"IONEAGLE GUARD: hook error ({type(e).__name__}: {e}); failing closed."
    if decision == "deny":
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                 "permissionDecisionReason": reason}}))
    sys.exit(0)


if __name__ == "__main__":
    main()
