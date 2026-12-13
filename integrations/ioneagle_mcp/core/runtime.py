"""Tool registry and the single call path every tool goes through.

call(name, args):
  1. profile check   read server exposes read tools only; write server write tools only
  2. caller check    agent permission matrix (policy/agent_tool_matrix.json)
  3. input schema    strict validation, unknown fields rejected
  4. handler         credentials, rate limits, timeouts, retries, approval guard
  5. output schema   the data block is validated before it is returned
  6. audit           one hash-chained line per call, success or failure
Every response is the same envelope:
  {ok, tool, request_id, mode, data, error, meta{connector_id, source, executed_at, ...}}
"""
from __future__ import annotations

import concurrent.futures
import time
import traceback
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable

from .audit import AuditLog, sha256_obj
from .errors import ToolError
from .schema import check_schema, validate
from .secrets import REDACTOR


def utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


SOURCE_SCHEMA = {
    "type": "object",
    "properties": {
        "system": {"type": "string"},
        "endpoint": {"type": "string"},
        "source_timestamp": {"type": ["string", "null"], "description": "When the platform says the data was produced or last changed; null if the platform gives none."},
        "retrieved_at": {"type": "string"},
    },
    "required": ["system", "endpoint", "retrieved_at"],
}

ENVELOPE_SCHEMA = {
    "type": "object",
    "properties": {
        "ok": {"type": "boolean"},
        "tool": {"type": "string"},
        "request_id": {"type": "string"},
        "mode": {"type": "string", "enum": ["live", "dry_run", "stub"]},
        "data": {"type": ["object", "null"]},
        "error": {"type": ["object", "null"], "properties": {
            "code": {"type": "string"}, "message": {"type": "string"}, "retryable": {"type": "boolean"},
            "details": {"type": "object"}}},
        "meta": {"type": "object", "properties": {
            "connector_id": {"type": "string"},
            "source": {"type": ["object", "null"]},
            "started_at": {"type": "string"},
            "executed_at": {"type": "string"},
            "duration_ms": {"type": "integer"},
            "attempts": {"type": "integer"},
            "rate_limit": {"type": ["object", "null"]},
            "audit_seq": {"type": "integer"},
        }},
    },
    "required": ["ok", "tool", "request_id", "mode", "data", "error", "meta"],
}


@dataclass
class ToolSpec:
    name: str
    description: str
    connector_id: str
    kind: str                      # "read" | "write"
    input_schema: dict
    data_schema: dict
    handler: Callable              # handler(ctx, args, call) -> data dict
    timeout_s: float = 45.0
    action_type: str = ""          # write tools: the guard action type (fixed here, not by the model)
    annotations: dict = field(default_factory=dict)

    def __post_init__(self):
        check_schema(self.input_schema)
        check_schema(self.data_schema)
        if self.input_schema.get("additionalProperties", True) is not False:
            raise ValueError(f"{self.name}: input schema must set additionalProperties false")
        if self.kind not in ("read", "write"):
            raise ValueError(f"{self.name}: kind must be read or write")
        if self.kind == "write" and not self.action_type and self.connector_id != "LOCAL":
            raise ValueError(f"{self.name}: write tools need a fixed action_type")


@dataclass
class Call:
    """Per-call mutable state the handler fills in for the envelope."""
    request_id: str
    mode: str = "live"
    attempts: int = 0
    source: dict | None = None
    rate_limit: dict | None = None
    extra_audit: dict = field(default_factory=dict)


class Runtime:
    def __init__(self, ctx, profile: str, caller: str, matrix: dict, audit: AuditLog):
        if profile not in ("read", "write"):
            raise ValueError("profile must be read or write")
        self.ctx = ctx
        self.profile = profile
        self.caller = caller
        self.matrix = matrix
        self.audit = audit
        self.tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec):
        if spec.name in self.tools:
            raise ValueError(f"duplicate tool {spec.name}")
        self.tools[spec.name] = spec

    def visible_tools(self) -> list[ToolSpec]:
        return [t for t in self.tools.values() if t.kind == self.profile and self._caller_allowed(t.name)]

    def _caller_allowed(self, tool: str) -> bool:
        allowed = self.matrix.get("callers", {}).get(self.caller)
        if allowed is None:
            return False
        server = "ioneagle-read" if self.profile == "read" else "ioneagle-write"
        return f"mcp__{server}__{tool}" in allowed or f"mcp__{server}__*" in allowed

    def call(self, name: str, args: dict | None) -> dict:
        args = args if isinstance(args, dict) else {}
        call = Call(request_id="REQ-" + uuid.uuid4().hex[:16])
        started = utcnow()
        t0 = time.monotonic()
        spec = self.tools.get(name)
        data, err = None, None
        try:
            if not spec:
                raise ToolError("INVALID_INPUT", f"unknown tool '{name}'")
            if spec.kind != self.profile:
                raise ToolError("PERMISSION_DENIED", f"'{name}' is a {spec.kind} tool; this server runs the {self.profile} profile")
            if not self._caller_allowed(name):
                raise ToolError("PERMISSION_DENIED", f"caller '{self.caller}' is not allowed to use '{name}' (agent_tool_matrix.json)")
            problems = validate(args, spec.input_schema)
            if problems:
                raise ToolError("INVALID_INPUT", "input failed validation", {"problems": problems[:20]})
            if spec.kind == "write" and spec.connector_id != "LOCAL":
                call.mode = "dry_run" if args.get("dry_run", True) else "live"
            data = self._run_with_timeout(spec, args, call)
            problems = validate(data, spec.data_schema)
            if problems:
                raise ToolError("OUTPUT_INVALID", "platform response did not match the output schema", {"problems": problems[:20]})
        except ToolError as e:
            err = e.to_dict()
            data = None
        except Exception as e:  # never leak a traceback with secrets
            err = ToolError("INTERNAL", f"{type(e).__name__}: {REDACTOR.redact(str(e))[:300]}").to_dict()
            self.ctx.log(REDACTOR.redact(traceback.format_exc()))
            data = None
        executed = utcnow()
        env = {
            "ok": err is None,
            "tool": name,
            "request_id": call.request_id,
            "mode": call.mode,
            "data": data,
            "error": err,
            "meta": {
                "connector_id": spec.connector_id if spec else "",
                "source": call.source,
                "started_at": started,
                "executed_at": executed,
                "duration_ms": int((time.monotonic() - t0) * 1000),
                "attempts": call.attempts,
                "rate_limit": call.rate_limit,
            },
        }
        env = REDACTOR.redact(env)
        entry = self.audit.record(
            request_id=call.request_id, tool=name, kind=spec.kind if spec else None, profile=self.profile, caller=self.caller,
            mode=call.mode, connector_id=env["meta"]["connector_id"], input_sha256=sha256_obj(args),
            execution_key=args.get("execution_key"), ok=env["ok"], error_code=(err or {}).get("code"),
            started_at=started, executed_at=executed, duration_ms=env["meta"]["duration_ms"], attempts=call.attempts,
            source_timestamp=(call.source or {}).get("source_timestamp"), **call.extra_audit)
        env["meta"]["audit_seq"] = entry["seq"]
        return env

    def _run_with_timeout(self, spec: ToolSpec, args: dict, call: Call):
        ex = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        fut = ex.submit(spec.handler, self.ctx, args, call)
        try:
            return fut.result(timeout=spec.timeout_s)
        except concurrent.futures.TimeoutError:
            if spec.kind == "write" and call.mode == "live":
                raise ToolError("OUTCOME_UNKNOWN", f"write exceeded {spec.timeout_s}s; reconcile live state before any retry") from None
            raise ToolError("TIMEOUT", f"tool exceeded its {spec.timeout_s}s timeout") from None
        finally:
            ex.shutdown(wait=False)
