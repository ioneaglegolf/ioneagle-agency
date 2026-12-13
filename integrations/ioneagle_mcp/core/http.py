"""HTTP client with timeouts, bounded retries and safe write semantics.

Retry policy (bounded, truncated exponential backoff with jitter):
  * Reads: retry on connection errors, timeouts, 429 and 5xx, up to
    max_attempts, never past the overall deadline.
  * Writes: retried only when the platform certainly did not process the
    request: connection refused before sending, or 429 (rejected by the rate
    limiter). A timeout or 5xx after the body was sent is OUTCOME_UNKNOWN and
    is never retried automatically; the caller must reconcile against live
    state first. This is what prevents duplicate posts.
Retry-After is honoured; if it is longer than the remaining deadline the call
fails fast with RATE_LIMITED.
"""
from __future__ import annotations

import http.client
import json
import random
import socket
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

from .errors import ToolError
from .secrets import REDACTOR


@dataclass
class Response:
    status: int
    headers: dict
    body: bytes

    def json(self):
        try:
            return json.loads(self.body.decode("utf-8") or "null")
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ToolError("OUTPUT_INVALID", f"platform returned non-JSON body (HTTP {self.status})") from None

    def header(self, name: str, default=None):
        for k, v in self.headers.items():
            if k.lower() == name.lower():
                return v
        return default


class NotSent(Exception):
    """The request certainly never reached the server (DNS failure, refused)."""


class Transport:
    def send(self, method: str, url: str, headers: dict, body: bytes | None, timeout: float) -> Response:
        raise NotImplementedError


class UrllibTransport(Transport):
    def send(self, method, url, headers, body, timeout):
        req = urllib.request.Request(url, data=body, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return Response(r.status, dict(r.headers), r.read())
        except urllib.error.HTTPError as e:
            return Response(e.code, dict(e.headers or {}), e.read() or b"")
        except urllib.error.URLError as e:
            if isinstance(e.reason, (socket.timeout, TimeoutError)):
                raise TimeoutError(str(e.reason)) from None
            if isinstance(e.reason, (ConnectionResetError, http.client.RemoteDisconnected)):
                raise TimeoutError(f"connection dropped: {e.reason}") from None
            # DNS failure, refused connection, proxy/tunnel refusal: nothing reached the platform
            raise NotSent(str(e.reason)) from None
        except (socket.timeout, TimeoutError) as e:
            raise TimeoutError(str(e)) from None
        except (ConnectionResetError, http.client.RemoteDisconnected) as e:
            # The request may have been processed: treated like a timeout (never auto-retried for writes)
            raise TimeoutError(f"connection dropped: {e}") from None


@dataclass
class RetryPolicy:
    max_attempts: int = 3
    base_delay_s: float = 0.5
    max_delay_s: float = 8.0
    deadline_s: float = 30.0
    request_timeout_s: float = 15.0


@dataclass
class CallStats:
    attempts: int = 0
    waited_s: float = 0.0
    statuses: list = field(default_factory=list)


class HttpClient:
    def __init__(self, transport: Transport | None = None, sleep=time.sleep, clock=time.monotonic):
        self.transport = transport or UrllibTransport()
        self.sleep = sleep
        self.clock = clock

    def request(self, method: str, url: str, *, headers: dict | None = None, json_body=None, data: bytes | None = None,
                policy: RetryPolicy | None = None, is_write: bool = False, on_response=None) -> tuple[Response, CallStats]:
        policy = policy or RetryPolicy()
        headers = dict(headers or {})
        body = data
        if json_body is not None:
            body = json.dumps(json_body).encode()
            headers.setdefault("Content-Type", "application/json")
        headers.setdefault("User-Agent", "ioneagle-mcp/1.0")
        stats = CallStats()
        start = self.clock()
        last_exc: ToolError | None = None
        for attempt in range(1, policy.max_attempts + 1):
            stats.attempts = attempt
            remaining = policy.deadline_s - (self.clock() - start)
            if remaining <= 0:
                break
            try:
                resp = self.transport.send(method, url, headers, body, min(policy.request_timeout_s, remaining))
            except NotSent as e:
                last_exc = ToolError("UPSTREAM_ERROR", f"connection failed before sending: {REDACTOR.redact(str(e))}")
                self._backoff(attempt, policy, start, stats)
                continue
            except TimeoutError:
                if is_write:
                    raise ToolError("OUTCOME_UNKNOWN", "write timed out after sending; reconcile before retrying",
                                    {"attempts": attempt}) from None
                last_exc = ToolError("TIMEOUT", f"no answer within {policy.request_timeout_s}s")
                self._backoff(attempt, policy, start, stats)
                continue
            stats.statuses.append(resp.status)
            if on_response:
                on_response(resp)
            if resp.status == 429:
                ra = _retry_after(resp)
                last_exc = ToolError("RATE_LIMITED", "platform rate limit (HTTP 429)", {"source": "platform"}, ra)
                if ra is not None and ra > policy.deadline_s - (self.clock() - start):
                    raise last_exc
                self._backoff(attempt, policy, start, stats, ra)
                continue
            if resp.status >= 500:
                if is_write:
                    raise ToolError("OUTCOME_UNKNOWN", f"platform error HTTP {resp.status} after a write was sent; reconcile before retrying",
                                    {"http_status": resp.status})
                last_exc = ToolError("UPSTREAM_ERROR", f"platform error HTTP {resp.status}", {"http_status": resp.status})
                self._backoff(attempt, policy, start, stats)
                continue
            return resp, stats
        err = last_exc or ToolError("TIMEOUT", "overall deadline exceeded")
        err.details["attempts"] = stats.attempts
        raise err

    def _backoff(self, attempt, policy, start, stats, retry_after=None):
        if attempt >= policy.max_attempts:
            return
        delay = retry_after if retry_after is not None else min(policy.max_delay_s, policy.base_delay_s * (2 ** (attempt - 1)))
        delay += random.uniform(0, 0.25 * policy.base_delay_s)
        delay = min(delay, max(0.0, policy.deadline_s - (self.clock() - start)))
        stats.waited_s += delay
        self.sleep(delay)


def _retry_after(resp: Response) -> float | None:
    v = resp.header("Retry-After")
    try:
        return float(v) if v is not None else None
    except ValueError:
        return None
