"""Rate limiting and quota accounting.

Two layers, both checked before any upstream call:
  * Token buckets per connector (requests per window), kept in memory.
  * Persistent quota windows (e.g. Buffer 600/24h, Adspirer-style monthly
    caps) stored in a small JSON file under the state directory so separate
    processes and restarts share the count.
Platform feedback (Retry-After, Buffer RateLimit headers, GA4 propertyQuota)
updates the state so the next call is refused locally instead of upstream.
"""
from __future__ import annotations

import fcntl
import json
import os
import time
from dataclasses import dataclass

from .errors import ToolError


@dataclass
class Window:
    name: str
    limit: int
    seconds: int


class RateLimiter:
    def __init__(self, state_path: str, config: dict, clock=time.time):
        """config: {connector_id: {"windows": [{"name": "15m", "limit": 150, "seconds": 900}, ...],
                                    "safety_margin": 0.9}}"""
        self.path = state_path
        self.cfg = config or {}
        self.clock = clock
        os.makedirs(os.path.dirname(os.path.abspath(state_path)), exist_ok=True)

    def _windows(self, cid: str) -> list[Window]:
        c = self.cfg.get(cid, {})
        margin = float(c.get("safety_margin", 0.9))
        return [Window(w["name"], max(1, int(w["limit"] * margin)), int(w["seconds"])) for w in c.get("windows", [])]

    def _rw(self, fn):
        with open(self.path, "a+", encoding="utf-8") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            f.seek(0)
            raw = f.read()
            state = json.loads(raw) if raw.strip() else {}
            result = fn(state)
            f.seek(0)
            f.truncate()
            json.dump(state, f, sort_keys=True)
            fcntl.flock(f, fcntl.LOCK_UN)
        return result

    def acquire(self, cid: str, cost: int = 1) -> dict:
        """Reserve `cost` calls or raise RATE_LIMITED / QUOTA_EXHAUSTED."""
        now = self.clock()
        wins = self._windows(cid)

        def op(state):
            cs = state.setdefault(cid, {})
            blocked = cs.get("blocked_until", 0)
            if blocked > now:
                raise ToolError("RATE_LIMITED", f"{cid}: platform asked us to wait", {"source": "platform"}, blocked - now)
            for w in wins:
                ws = cs.setdefault(w.name, {"start": now, "used": 0})
                if now - ws["start"] >= w.seconds:
                    ws.update(start=now, used=0)
                if ws["used"] + cost > w.limit:
                    wait = w.seconds - (now - ws["start"])
                    code = "QUOTA_EXHAUSTED" if w.seconds >= 86400 else "RATE_LIMITED"
                    raise ToolError(code, f"{cid}: local {w.name} limit {w.limit} reached", {"window": w.name, "limit": w.limit}, wait)
            for w in wins:
                cs[w.name]["used"] += cost
            return {w.name: {"used": cs[w.name]["used"], "limit": w.limit} for w in wins}

        return self._rw(op)

    def block(self, cid: str, seconds: float) -> None:
        until = self.clock() + max(0.0, float(seconds))
        self._rw(lambda s: s.setdefault(cid, {}).__setitem__("blocked_until", max(s.get(cid, {}).get("blocked_until", 0), until)))

    def observe_remaining(self, cid: str, window: str, remaining: int, reset_s: float) -> None:
        """Platform says only `remaining` calls are left in `window`: block when it reaches zero."""
        if remaining <= 0:
            self.block(cid, reset_s)

    def snapshot(self, cid: str) -> dict:
        def op(state):
            return json.loads(json.dumps(state.get(cid, {})))
        return self._rw(op)
