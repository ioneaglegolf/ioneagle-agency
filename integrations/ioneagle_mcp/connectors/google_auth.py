"""Google OAuth 2.0 access tokens for Sheets, Drive metadata and GA4.

Two supported credential types (official Google flows), stored as a secret JSON:
  service_account  {"type": "service_account", "client_email", "private_key", "token_uri"}
                   -> signed JWT assertion (RFC 7523) exchanged at token_uri
  authorized_user  {"type": "authorized_user", "client_id", "client_secret", "refresh_token"}
                   -> refresh_token grant
Tokens are cached in memory only, until 60 s before expiry.
"""
from __future__ import annotations

import time
import urllib.parse

from ..core.errors import ToolError

TOKEN_URI = "https://oauth2.googleapis.com/token"


class GoogleTokenProvider:
    def __init__(self, ctx, cid: str, scopes: list[str], clock=time.time):
        self.ctx, self.cid, self.scopes, self.clock = ctx, cid, scopes, clock
        self._token, self._exp = None, 0.0

    def token(self, call) -> str:
        if self._token and self.clock() < self._exp - 60:
            return self._token
        cred = self.ctx.secrets.load(self.cid)
        kind = cred.values.get("type")
        if kind == "service_account":
            assertion = self._assertion(cred)
            form = {"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": assertion}
            uri = cred.values.get("token_uri") or TOKEN_URI
        elif kind == "authorized_user":
            form = {"grant_type": "refresh_token", "client_id": cred.get("client_id"),
                    "client_secret": cred.get("client_secret"), "refresh_token": cred.get("refresh_token")}
            uri = TOKEN_URI
        else:
            raise ToolError("CREDENTIALS_MISSING", f"{self.cid}: Google secret must be a service_account or authorized_user JSON")
        if not uri.startswith("https://oauth2.googleapis.com/"):
            raise ToolError("CREDENTIALS_INSECURE", f"{self.cid}: token_uri must be https://oauth2.googleapis.com/")
        resp, stats = self.ctx.http.request("POST", uri, data=urllib.parse.urlencode(form).encode(),
                                            headers={"Content-Type": "application/x-www-form-urlencoded"},
                                            policy=self.ctx.policy(self.cid))
        call.attempts += stats.attempts
        body = resp.json() or {}
        if resp.status in (400, 401) and body.get("error") in ("invalid_grant", "unauthorized_client", "invalid_client"):
            raise ToolError("CREDENTIALS_EXPIRED", f"{self.cid}: Google rejected the credential ({body.get('error')}); renew or re-authorize it")
        if resp.status != 200 or "access_token" not in body:
            raise ToolError("UPSTREAM_ERROR", f"{self.cid}: token exchange failed (HTTP {resp.status})")
        self._token = body["access_token"]
        self._exp = self.clock() + float(body.get("expires_in", 3600))
        from ..core.secrets import REDACTOR
        REDACTOR.register(self._token)
        return self._token

    def _assertion(self, cred) -> str:
        try:
            from google.auth import crypt, jwt  # official google-auth library
        except ImportError:
            raise ToolError("NOT_PROVISIONED", "google-auth is not installed (pip install -r integrations/requirements.txt)") from None
        now = int(self.clock())
        signer = crypt.RSASigner.from_service_account_info({"private_key": cred.get("private_key"),
                                                             "private_key_id": cred.values.get("private_key_id")})
        payload = {"iss": cred.get("client_email"), "scope": " ".join(self.scopes), "aud": TOKEN_URI,
                   "iat": now, "exp": now + 3600}
        return jwt.encode(signer, payload).decode()

    def invalidate(self):
        self._token, self._exp = None, 0.0


def google_error(resp, cid: str, is_write: bool = False):
    """Map a Google API error response to a ToolError."""
    try:
        err = (resp.json() or {}).get("error", {})
    except ToolError:
        err = {}
    status = err.get("status", "")
    msg = str(err.get("message", ""))[:200]
    if resp.status == 401:
        return ToolError("CREDENTIALS_EXPIRED", f"{cid}: access token rejected ({msg})")
    if resp.status == 403 and status == "PERMISSION_DENIED":
        return ToolError("UPSTREAM_REJECTED", f"{cid}: the integration's Google identity lacks access ({msg})", {"http_status": 403})
    if resp.status == 429 or status == "RESOURCE_EXHAUSTED":
        return ToolError("RATE_LIMITED", f"{cid}: Google quota exhausted ({msg})", {"source": "platform"}, 60)
    return ToolError("UPSTREAM_REJECTED", f"{cid}: HTTP {resp.status} {status} {msg}", {"http_status": resp.status})
