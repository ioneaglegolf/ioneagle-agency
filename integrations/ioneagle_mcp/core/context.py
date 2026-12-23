"""Shared services handed to every tool handler."""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone

from .errors import ToolError
from .http import HttpClient, RetryPolicy
from .ratelimit import RateLimiter
from .secrets import SecretStore

DEFAULT_STATE = "/mnt/project-files/ioneagle-agency/execution/state"


def iso(dt: datetime | None) -> str | None:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if dt else None


class Context:
    def __init__(self, config: dict, secrets: SecretStore, http: HttpClient, limiter: RateLimiter, bridge=None,
                 environ: dict | None = None, logger=None):
        self.config = config
        self.secrets = secrets
        self.http = http
        self.limiter = limiter
        self.bridge = bridge
        self.env = environ if environ is not None else os.environ
        self._log = logger or (lambda m: print(m, file=sys.stderr))

    def log(self, msg: str):
        self._log(msg)

    # -- config --------------------------------------------------------
    def connector(self, cid: str) -> dict:
        c = self.config.get("connectors", {}).get(cid)
        if c is None:
            raise ToolError("NOT_PROVISIONED", f"{cid} is not configured")
        return c

    def require_provisioned(self, cid: str):
        c = self.connector(cid)
        if not c.get("enabled", False):
            raise ToolError("NOT_PROVISIONED", f"{cid}: {c.get('not_provisioned_reason', 'connector disabled in config')}",
                            {"setup": c.get("setup_doc", "integrations/docs/SETUP.md")})
        return c

    def policy(self, cid: str) -> RetryPolicy:
        r = self.connector(cid).get("retry", {})
        return RetryPolicy(max_attempts=int(r.get("max_attempts", 3)), base_delay_s=float(r.get("base_delay_s", 0.5)),
                           max_delay_s=float(r.get("max_delay_s", 8)), deadline_s=float(r.get("deadline_s", 30)),
                           request_timeout_s=float(r.get("request_timeout_s", 15)))

    def live_writes_enabled(self, cid: str) -> tuple[bool, str]:
        c = self.connector(cid)
        if self.env.get("IONEAGLE_LIVE_WRITES") != "1":
            return False, "IONEAGLE_LIVE_WRITES is not 1 for this process"
        if not c.get("live_writes", False):
            return False, f"{cid}.live_writes is false in config (owner approval of the security review required)"
        return True, ""

    def health(self, cid: str) -> dict:
        st = self.secrets.status(cid)
        return {"credential_status": "valid" if st["status"] in ("valid", "expiring_soon") else st["status"],
                "availability": "available" if self.connector(cid).get("enabled") else "not_provisioned"}

    def api(self, call, cid: str, method: str, url: str, *, headers=None, json_body=None, data=None, is_write=False,
            cost: int = 1, on_response=None):
        """Rate-limited HTTP call with the connector's retry policy. Credentials are added by the caller."""
        call.rate_limit = self.limiter.acquire(cid, cost)
        try:
            resp, stats = self.http.request(method, url, headers=headers, json_body=json_body, data=data,
                                            policy=self.policy(cid), is_write=is_write, on_response=on_response)
        except ToolError as e:
            call.attempts += int(e.details.get("attempts", 1))
            if e.code == "RATE_LIMITED" and e.details.get("retry_after_s"):
                self.limiter.block(cid, e.details["retry_after_s"])
            raise
        call.attempts += stats.attempts
        return resp


def load_config(path: str | None = None) -> dict:
    path = path or os.environ.get("IONEAGLE_MCP_CONFIG") or os.path.join(os.path.dirname(__file__), "..", "..", "config", "integrations.example.json")
    with open(path, encoding="utf-8") as f:
        cfg = json.load(f)
    blob = json.dumps(cfg).lower()
    for bad in ("\"api_key\":", "\"client_secret\":", "\"refresh_token\":", "\"access_token\":", "private_key"):
        if bad in blob:
            raise ValueError(f"config file contains a secret-looking field ({bad}); use secret references instead")
    return cfg
