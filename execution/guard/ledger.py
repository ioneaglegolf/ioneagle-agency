"""Append-only, hash-chained execution ledger.

Every authorization decision (allowed or denied), ticket issue, execution start,
result and rollback is one JSON line. Each line carries the sha256 of the
previous line, so an edited or deleted line breaks the chain and verify() fails.
The ledger is the source of truth for duplicate prevention and spend totals.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
from datetime import datetime, timezone

GENESIS = "0" * 64


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def canonical(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


class Ledger:
    def __init__(self, path: str):
        self.path = path
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        if not os.path.exists(path):
            open(path, "a").close()

    def entries(self) -> list[dict]:
        out = []
        with open(self.path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    out.append(json.loads(line))
        return out

    def append(self, event: str, **fields) -> dict:
        with open(self.path, "a+", encoding="utf-8") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            f.seek(0)
            lines = [ln for ln in f.read().splitlines() if ln.strip()]
            prev = hashlib.sha256(lines[-1].encode()).hexdigest() if lines else GENESIS
            entry = {"seq": len(lines) + 1, "at": fields.pop("at", None) or _now(), "event": event, "prev": prev}
            entry.update(fields)
            f.seek(0, os.SEEK_END)
            f.write(canonical(entry) + "\n")
            f.flush()
            fcntl.flock(f, fcntl.LOCK_UN)
        return entry

    def verify(self) -> tuple[bool, str]:
        prev = GENESIS
        with open(self.path, encoding="utf-8") as f:
            for i, line in enumerate([ln for ln in f.read().splitlines() if ln.strip()], 1):
                e = json.loads(line)
                if e.get("prev") != prev or e.get("seq") != i:
                    return False, f"chain broken at line {i}"
                prev = hashlib.sha256(line.encode()).hexdigest()
        return True, "ok"

    # --- queries -------------------------------------------------------
    def key_state(self, execution_key: str) -> str | None:
        """Latest state of an execution key: STARTED, SUCCEEDED, FAILED, ROLLED_BACK or None."""
        state = None
        for e in self.entries():
            if e.get("execution_key") == execution_key and e["event"] in ("STARTED", "SUCCEEDED", "FAILED", "ROLLED_BACK", "IMPORTED_EXECUTION"):
                state = "SUCCEEDED" if e["event"] == "IMPORTED_EXECUTION" else e["event"]
        return state

    def payload_executed(self, tool_name: str, payload_sha256: str, ignore_failed: bool = False) -> bool:
        """True if an identical tool call has executed (or may have).

        By default any STARTED counts, because an unconfirmed attempt may have
        reached the platform. With ignore_failed=True (a reviewed retry), a
        STARTED whose execution key later recorded FAILED, with no SUCCEEDED,
        is not counted; SUCCEEDED and IMPORTED_EXECUTION always count.
        """
        started_keys = set()
        failed_keys = set()
        for e in self.entries():
            if e["event"] == "FAILED":
                failed_keys.add(e.get("execution_key"))
                continue
            if e.get("tool_name") != tool_name or e.get("payload_sha256") != payload_sha256:
                continue
            if e["event"] in ("SUCCEEDED", "IMPORTED_EXECUTION"):
                return True
            if e["event"] == "STARTED":
                if not ignore_failed:
                    return True
                started_keys.add(e.get("execution_key"))
        return bool(started_keys - failed_keys)

    def spent(self, account: str, period_key: str) -> float:
        total = 0.0
        for e in self.entries():
            # STARTED reserves spend; a later FAILED does not release it (conservative:
            # a failed paid call may still have consumed credits or budget).
            if e["event"] == "STARTED" and e.get("spend_account") == account and e.get("spend_period") == period_key:
                total += float(e.get("spend_amount") or 0)
        return total
