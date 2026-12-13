"""Login with Amazon (LWA) access tokens for Amazon Ads API and SP-API.

Secret JSON: {"client_id", "client_secret", "refresh_token"}. Access tokens
last one hour and are cached in memory only. invalid_grant / invalid_client
means the authorization was revoked or expired: CREDENTIALS_EXPIRED.
"""
from __future__ import annotations

import time
import urllib.parse

from ..core.errors import ToolError
from ..core.secrets import REDACTOR

LWA_URL = "https://api.amazon.com/auth/o2/token"


class LwaTokens:
    def __init__(self, ctx, cid: str, clock=time.time):
        self.ctx, self.cid, self.clock = ctx, cid, clock
        self._tok, self._exp = None, 0.0

    def client_id(self) -> str:
        return self.ctx.secrets.load(self.cid).get("client_id")

    def token(self, call) -> str:
        if self._tok and self.clock() < self._exp - 60:
            return self._tok
        c = self.ctx.secrets.load(self.cid)
        form = {"grant_type": "refresh_token", "refresh_token": c.get("refresh_token"),
                "client_id": c.get("client_id"), "client_secret": c.get("client_secret")}
        resp, stats = self.ctx.http.request("POST", LWA_URL, data=urllib.parse.urlencode(form).encode(),
                                            headers={"Content-Type": "application/x-www-form-urlencoded"}, policy=self.ctx.policy(self.cid))
        call.attempts += stats.attempts
        body = resp.json() or {}
        if resp.status in (400, 401) and body.get("error") in ("invalid_grant", "invalid_client", "unauthorized_client"):
            raise ToolError("CREDENTIALS_EXPIRED", f"{self.cid}: Login with Amazon rejected the refresh token ({body.get('error')}); re-authorize")
        if resp.status != 200 or "access_token" not in body:
            raise ToolError("UPSTREAM_ERROR", f"{self.cid}: LWA token exchange failed (HTTP {resp.status})")
        self._tok, self._exp = body["access_token"], self.clock() + float(body.get("expires_in", 3600))
        REDACTOR.register(self._tok)
        return self._tok

    def invalidate(self):
        self._tok, self._exp = None, 0.0
