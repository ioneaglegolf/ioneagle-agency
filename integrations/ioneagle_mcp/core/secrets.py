"""Secret references and credential status.

Credentials never live in the repo, prompts, Drive or tool inputs. The config
file names a *reference* per connector:

  env:IONEAGLE_BUFFER_API_KEY            value from the MCP server's environment
  file:~/.config/ioneagle/secrets/x.json JSON file, mode 0600, outside the repo
  keyring:ioneagle/buffer                OS keychain via the optional `keyring` package

A file or keyring secret is a JSON object, e.g. {"api_key": "..."} or
{"client_id": "...", "client_secret": "...", "refresh_token": "...",
 "expires_at": "2027-02-10T00:00:00Z"}. An env secret is one string; its
expiry may be given in <NAME>_EXPIRES_AT.

Secret values are registered with the Redactor the moment they are loaded, so
audit lines, error messages and tool output can never echo them.
"""
from __future__ import annotations

import json
import os
import re
import stat
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from .errors import ToolError

REPO_ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
EXPIRY_WARNING = timedelta(days=7)

_PATTERNS = [
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-~+/=|]{8,}"),
    re.compile(r"(?i)((?:access_token|refresh_token|client_secret|api_key|apikey|password|private_key)[\"']?\s*[:=]\s*[\"']?)[^\"'&\s,}]{6,}"),
    re.compile(r"Atz[ar]\|[A-Za-z0-9._\-|]+"),            # Login with Amazon tokens
    re.compile(r"IGAA[A-Za-z0-9_\-]{20,}"),                  # Instagram user tokens
    re.compile(r"ya29\.[A-Za-z0-9._\-]{20,}"),              # Google OAuth access tokens
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
]


class Redactor:
    def __init__(self):
        self._values: set[str] = set()

    def register(self, *values: str) -> None:
        for v in values:
            if isinstance(v, str) and len(v) >= 6:
                self._values.add(v)

    def redact(self, obj):
        if isinstance(obj, str):
            s = obj
            for v in sorted(self._values, key=len, reverse=True):
                s = s.replace(v, "[REDACTED]")
            for p in _PATTERNS:
                s = p.sub(lambda m: (m.group(1) if m.groups() else "") + "[REDACTED]", s)
            return s
        if isinstance(obj, dict):
            return {k: ("[REDACTED]" if re.search(r"(?i)(secret|token|password|api_key|private_key|authorization)", str(k)) else self.redact(v))
                    for k, v in obj.items()}
        if isinstance(obj, list):
            return [self.redact(x) for x in obj]
        return obj


REDACTOR = Redactor()


@dataclass
class Credential:
    connector_id: str
    values: dict = field(repr=False)
    source_kind: str
    expires_at: datetime | None = None

    def get(self, key: str) -> str:
        v = self.values.get(key)
        if not v:
            raise ToolError("CREDENTIALS_MISSING", f"{self.connector_id}: secret field '{key}' is not set")
        return v


def _parse_expiry(v) -> datetime | None:
    if not v:
        return None
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError:
        return None


class SecretStore:
    def __init__(self, refs: dict[str, str], environ: dict | None = None, now=None):
        self.refs = refs or {}
        self.env = environ if environ is not None else os.environ
        self._now = now

    def now(self) -> datetime:
        return self._now() if callable(self._now) else (self._now or datetime.now(timezone.utc))

    # ------------------------------------------------------------------
    def _load_raw(self, connector_id: str) -> tuple[dict, str]:
        ref = self.refs.get(connector_id)
        if not ref:
            raise ToolError("CREDENTIALS_MISSING", f"{connector_id}: no secret reference in config")
        kind, _, target = ref.partition(":")
        if kind == "env":
            val = self.env.get(target, "")
            if not val:
                raise ToolError("CREDENTIALS_MISSING", f"{connector_id}: environment variable {target} is not set")
            data = {"token": val}
            if self.env.get(target + "_EXPIRES_AT"):
                data["expires_at"] = self.env[target + "_EXPIRES_AT"]
            return data, "env"
        if kind == "file":
            path = os.path.realpath(os.path.expanduser(target))
            if path.startswith(REPO_ROOT + os.sep):
                raise ToolError("CREDENTIALS_INSECURE", f"{connector_id}: secret file is inside the repository; move it out")
            if not os.path.exists(path):
                raise ToolError("CREDENTIALS_MISSING", f"{connector_id}: secret file not found")
            mode = os.stat(path).st_mode
            if mode & (stat.S_IRWXG | stat.S_IRWXO):
                raise ToolError("CREDENTIALS_INSECURE", f"{connector_id}: secret file must be mode 0600 (chmod 600)")
            with open(path, encoding="utf-8") as f:
                try:
                    data = json.load(f)
                except json.JSONDecodeError:
                    raise ToolError("CREDENTIALS_MISSING", f"{connector_id}: secret file is not valid JSON") from None
            return data, "file"
        if kind == "keyring":
            try:
                import keyring  # optional dependency
            except ImportError:
                raise ToolError("CREDENTIALS_MISSING", f"{connector_id}: keyring reference but the keyring package is not installed") from None
            service, _, name = target.partition("/")
            raw = keyring.get_password(service, name)
            if not raw:
                raise ToolError("CREDENTIALS_MISSING", f"{connector_id}: no keychain entry {target}")
            try:
                return json.loads(raw), "keyring"
            except json.JSONDecodeError:
                return {"token": raw}, "keyring"
        raise ToolError("CREDENTIALS_MISSING", f"{connector_id}: unsupported secret reference kind '{kind}'")

    def load(self, connector_id: str) -> Credential:
        data, kind = self._load_raw(connector_id)
        REDACTOR.register(*[v for k, v in data.items() if k != "expires_at" and isinstance(v, str)])
        cred = Credential(connector_id, {k: v for k, v in data.items() if k != "expires_at"}, kind, _parse_expiry(data.get("expires_at")))
        if cred.expires_at and self.now() >= cred.expires_at:
            raise ToolError("CREDENTIALS_EXPIRED", f"{connector_id}: credential expired at {cred.expires_at.isoformat()}; the owner must renew it",
                            {"expired_at": cred.expires_at.isoformat()})
        return cred

    def status(self, connector_id: str) -> dict:
        """Public status. Never contains secret values."""
        out = {"connector_id": connector_id, "reference_kind": (self.refs.get(connector_id) or "none").split(":")[0]}
        try:
            c = self.load(connector_id)
        except ToolError as e:
            out["status"] = {"CREDENTIALS_MISSING": "missing", "CREDENTIALS_EXPIRED": "expired", "CREDENTIALS_INSECURE": "insecure"}.get(e.code, "error")
            out["detail"] = e.message
            return out
        out["status"] = "valid"
        if c.expires_at:
            out["expires_at"] = c.expires_at.strftime("%Y-%m-%dT%H:%M:%SZ")
            if c.expires_at - self.now() < EXPIRY_WARNING:
                out["status"] = "expiring_soon"
        return out
