"""Audit log: one hash-chained JSON line per tool call (reads included).

Uses the same append-only Ledger implementation as the Layer 3 guard, in a
separate file (integrations_audit.jsonl) so read traffic does not bloat the
execution ledger. Inputs are stored as a sha256 plus a redacted summary;
secret values never reach the file (they pass through the Redactor).
"""
from __future__ import annotations

import hashlib
import os
import sys

REPO_ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from execution.guard.ledger import Ledger, canonical  # noqa: E402

from .secrets import REDACTOR  # noqa: E402


def sha256_obj(obj) -> str:
    return hashlib.sha256(canonical(obj).encode()).hexdigest()


class AuditLog:
    def __init__(self, path: str):
        self.ledger = Ledger(path)

    def record(self, **fields) -> dict:
        return self.ledger.append("TOOL_CALL", **REDACTOR.redact(fields))

    def verify(self):
        return self.ledger.verify()
