#!/usr/bin/env python3
"""Command line for the Layer 3 guard.

  authorize      --request R.json --approvals APPROVAL_QUEUE.json [--product-master PM.json] [--connectors CON.json]
  import-execution --key K --tool T --payload P.json --approval APR --evidence TEXT
  record-human   --ticket T.json --result SUCCEEDED|FAILED --evidence TEXT
  rollback       --key K --evidence TEXT
  verify-ledger

State (tickets, ledger) lives in $IONEAGLE_EXEC_STATE, default
/mnt/project-files/ioneagle-agency/execution/state. Prints JSON.
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from execution.guard.guard import Guard, load_approvals, payload_hash  # noqa: E402
from execution.guard.ledger import Ledger  # noqa: E402
from execution.hooks.pretool_guard import state_dir  # noqa: E402


def _load(p):
    if not p:
        return {}
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("authorize")
    a.add_argument("--request", required=True)
    a.add_argument("--approvals", required=True)
    a.add_argument("--product-master")
    a.add_argument("--connectors")
    i = sub.add_parser("import-execution")
    for k in ("--key", "--tool", "--payload", "--approval", "--evidence"):
        i.add_argument(k, required=True)
    h = sub.add_parser("record-human")
    h.add_argument("--ticket", required=True)
    h.add_argument("--result", required=True, choices=["SUCCEEDED", "FAILED"])
    h.add_argument("--evidence", required=True)
    rb = sub.add_parser("rollback")
    rb.add_argument("--key", required=True)
    rb.add_argument("--evidence", required=True)
    sub.add_parser("verify-ledger")
    args = ap.parse_args(argv)

    sd = state_dir()
    ledger = Ledger(os.path.join(sd, "ledger.jsonl"))
    if args.cmd == "authorize":
        g = Guard(ledger, sd, product_master=_load(args.product_master), connectors=_load(args.connectors))
        d = g.authorize(_load(args.request), load_approvals(_load(args.approvals)))
        print(json.dumps(d.to_dict(), indent=1))
        return 0 if d.allowed else 2
    if args.cmd == "import-execution":
        e = ledger.append("IMPORTED_EXECUTION", execution_key=args.key, tool_name=args.tool,
                          payload_sha256=payload_hash(_load(args.payload)), approval_id=args.approval, evidence=args.evidence)
        print(json.dumps(e))
        return 0
    if args.cmd == "record-human":
        g = Guard(ledger, sd)
        g.record_human_execution(_load(args.ticket), args.result, args.evidence)
        print(json.dumps({"recorded": args.result}))
        return 0
    if args.cmd == "rollback":
        print(json.dumps(ledger.append("ROLLED_BACK", execution_key=args.key, evidence=args.evidence)))
        return 0
    ok, msg = ledger.verify()
    print(json.dumps({"ok": ok, "detail": msg, "entries": len(ledger.entries())}))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
