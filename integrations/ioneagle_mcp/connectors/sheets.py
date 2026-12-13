"""CON-001 Google Sheets (registers) via the official Sheets API v4.

Read: any configured register, bounded ranges. Write: append one row to a
register marked writable in config (never APPROVAL_QUEUE), RAW input so cell
text can never become a formula, and an ID-column check so the same row is
never appended twice.
"""
from __future__ import annotations

import re
import urllib.parse

from ..core.errors import ToolError
from ..core.runtime import ToolSpec, utcnow
from .common import WRITE_DATA_SCHEMA, WRITE_REQUIRED, run_write, write_props
from .google_auth import GoogleTokenProvider, google_error

CID = "CON-001"
BASE = "https://sheets.googleapis.com/v4/spreadsheets"
DRIVE = "https://www.googleapis.com/drive/v3/files"
READ_SCOPES = ["https://www.googleapis.com/auth/spreadsheets.readonly", "https://www.googleapis.com/auth/drive.metadata.readonly"]
WRITE_SCOPES = ["https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive.metadata.readonly"]
A1 = r"^[A-Z]{1,2}[0-9]{1,6}(:[A-Z]{1,2}[0-9]{0,6})?$"
NEVER_WRITABLE = {"APPROVAL_QUEUE", "DECISION_LOG"}
FORMULA_START = re.compile(r"^[=+\-@\t\r]")


class Sheets:
    def __init__(self, ctx):
        self.ctx = ctx
        self.read_tokens = GoogleTokenProvider(ctx, CID, READ_SCOPES)
        self.write_tokens = GoogleTokenProvider(ctx, CID, WRITE_SCOPES)

    def registers(self) -> dict:
        return self.ctx.connector(CID).get("spreadsheets", {})

    def _reg(self, key: str) -> dict:
        r = self.registers().get(key)
        if not r or not re.fullmatch(r"[A-Za-z0-9_\-]{20,80}", r.get("id", "")):
            raise ToolError("NOT_PROVISIONED", f"register '{key}' has no spreadsheet id in config")
        return r

    def _get(self, call, url, tokens):
        tok = tokens.token(call)
        resp = self.ctx.api(call, CID, "GET", url, headers={"Authorization": f"Bearer {tok}"})
        if resp.status == 401:
            tokens.invalidate()
        if resp.status != 200:
            raise google_error(resp, CID)
        return resp.json()

    def values(self, call, key: str, cells: str, tokens=None) -> tuple[dict, str | None]:
        reg = self._reg(key)
        rng = urllib.parse.quote(f"'{reg.get('tab', key)}'!{cells}", safe="")
        data = self._get(call, f"{BASE}/{reg['id']}/values/{rng}?majorDimension=ROWS&valueRenderOption=FORMATTED_VALUE", tokens or self.read_tokens)
        meta = self._get(call, f"{DRIVE}/{reg['id']}?fields=modifiedTime&supportsAllDrives=true", tokens or self.read_tokens)
        return data, meta.get("modifiedTime")

    def approval_snapshot(self, call=None):
        from ..core.runtime import Call
        call = call or Call(request_id="approval-fetch")
        data, _ = self.values(call, "APPROVAL_QUEUE", "A1:R2000")
        return data


def _source(endpoint, ts):
    return {"system": "Google Sheets API v4", "endpoint": endpoint, "source_timestamp": ts, "retrieved_at": utcnow()}


def tools(ctx, sheets: Sheets) -> list[ToolSpec]:
    reg_enum = sorted(sheets.registers().keys()) or ["APPROVAL_QUEUE"]
    writable = sorted(k for k, v in sheets.registers().items() if v.get("writable") and k not in NEVER_WRITABLE) or ["TASK_REGISTER"]

    def read_range(ctx, args, call):
        ctx.require_provisioned(CID)
        data, ts = sheets.values(call, args["register"], args["cells"])
        rows = data.get("values", [])[: args.get("max_rows", 500)]
        call.source = _source(f"spreadsheets.values.get {args['register']}", ts)
        return {"register": args["register"], "range": data.get("range", ""), "row_count": len(rows), "values": rows,
                "truncated": len(data.get("values", [])) > len(rows)}

    def approval_get(ctx, args, call):
        ctx.require_provisioned(CID)
        from execution.guard.guard import load_approvals, parse_ts
        data, ts = sheets.values(call, "APPROVAL_QUEUE", "A1:R2000")
        call.source = _source("spreadsheets.values.get APPROVAL_QUEUE", ts)
        a = load_approvals(data).get(args["approval_id"])
        if not a:
            return {"approval_id": args["approval_id"], "found": False, "problems": ["not in APPROVAL_QUEUE"]}
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc)
        problems = []
        if a.status != "Approved":
            problems.append(f"status is '{a.status}'")
        if a.approver.strip().lower() not in ("scott", "scott peterson"):
            problems.append("approver is not Scott")
        exp = parse_ts(a.expires)
        if not exp:
            problems.append("no expiry")
        elif now >= exp:
            problems.append("expired")
        if not a.execution_keys:
            problems.append("no execution keys")
        if not a.approval_source.startswith("owner:"):
            problems.append("approval source is not an owner channel")
        return {"approval_id": a.approval_id, "found": True, "status": a.status, "action_type": a.action_type,
                "target": a.target, "expires": a.expires, "approved_at": a.approved_at, "execution_keys": a.execution_keys,
                "content_sha256": a.content_sha256, "compliance_review": a.compliance_review,
                "approval_source": a.approval_source, "usable": not problems, "problems": problems}

    def append_row(ctx, args, call):
        key = args["register"]
        if key in NEVER_WRITABLE:
            raise ToolError("PERMISSION_DENIED", f"{key} is never written by tools; Scott records approvals himself")
        reg = sheets._reg(key)
        if not reg.get("writable"):
            raise ToolError("PERMISSION_DENIED", f"{key} is not writable in config")
        cells = args["row"]
        bad = [i for i, c in enumerate(cells) if FORMULA_START.match(c)]
        if bad:
            raise ToolError("INVALID_INPUT", "cells may not start with = + - @ (formula injection)", {"cells": bad})
        row_id = cells[0]
        if not re.fullmatch(reg.get("id_pattern", r"[A-Z]{2,6}-[A-Z0-9\-]{2,30}"), row_id):
            raise ToolError("INVALID_INPUT", f"first cell must be the row ID matching {reg.get('id_pattern')}")
        tab = reg.get("tab", key)
        payload = {"spreadsheet_id": reg["id"], "range": f"'{tab}'!A1", "valueInputOption": "RAW",
                   "insertDataOption": "INSERT_ROWS", "values": [cells]}

        def find_existing():
            data, _ = sheets.values(call, key, f"A1:A{reg.get('max_rows', 20000)}")
            return [f"{key}!A{i + 1}" for i, r in enumerate(data.get("values", [])) if r and r[0].strip() == row_id]

        def execute():
            tok = sheets.write_tokens.token(call)
            rng = urllib.parse.quote(payload["range"], safe="")
            url = f"{BASE}/{reg['id']}/values/{rng}:append?valueInputOption=RAW&insertDataOption=INSERT_ROWS"
            resp = ctx.api(call, CID, "POST", url, headers={"Authorization": f"Bearer {tok}"},
                           json_body={"majorDimension": "ROWS", "values": [cells]}, is_write=True)
            if resp.status != 200:
                raise google_error(resp, CID, is_write=True)
            upd = (resp.json() or {}).get("updates", {})
            call.source = _source(f"spreadsheets.values.append {key}", None)
            return {"platform_id": upd.get("updatedRange", ""), "updated_cells": upd.get("updatedCells", 0)}

        return run_write(ctx, args, call, tool="sheets_append_register_row", action_type="register.append_row", cid=CID,
                         payload=payload, target={"register": key}, execute=execute, find_existing=find_existing)

    return [
        ToolSpec(
            name="sheets_read_range", connector_id=CID, kind="read", handler=read_range, timeout_s=40,
            description="Read a bounded cell range from one agency register (native Google Sheet). Returns values plus the file's last-modified time.",
            input_schema={"type": "object", "additionalProperties": False, "required": ["register", "cells"], "properties": {
                "register": {"type": "string", "enum": reg_enum},
                "cells": {"type": "string", "pattern": A1, "description": "A1 range without the tab name, e.g. A1:R200"},
                "max_rows": {"type": "integer", "minimum": 1, "maximum": 2000}}},
            data_schema={"type": "object", "required": ["register", "range", "row_count", "values"], "properties": {
                "register": {"type": "string"}, "range": {"type": "string"}, "row_count": {"type": "integer"},
                "values": {"type": "array", "items": {"type": "array"}}, "truncated": {"type": "boolean"}}},
            annotations={"readOnlyHint": True, "openWorldHint": False}),
        ToolSpec(
            name="approval_queue_get", connector_id=CID, kind="read", handler=approval_get, timeout_s=40,
            description="Read one APPROVAL_QUEUE record live and say whether it is usable (Approved, by Scott, owner source, not expired, has execution keys). Reading never approves anything.",
            input_schema={"type": "object", "additionalProperties": False, "required": ["approval_id"], "properties": {
                "approval_id": {"type": "string", "pattern": r"^APR-[0-9]{3,6}$"}}},
            data_schema={"type": "object", "required": ["approval_id", "found"], "properties": {
                "approval_id": {"type": "string"}, "found": {"type": "boolean"}, "usable": {"type": "boolean"},
                "problems": {"type": "array", "items": {"type": "string"}}}},
            annotations={"readOnlyHint": True}),
        ToolSpec(
            name="sheets_append_register_row", connector_id=CID, kind="write", action_type="register.append_row",
            handler=append_row, timeout_s=60,
            description="Append one row to a writable register (Operations only). Needs an approval or recurring authorization. Refuses APPROVAL_QUEUE, formulas and a row ID that already exists. Default dry_run.",
            input_schema={"type": "object", "additionalProperties": False, "required": WRITE_REQUIRED + ["register", "row"],
                          "properties": write_props({
                              "register": {"type": "string", "enum": writable},
                              "row": {"type": "array", "minItems": 2, "maxItems": 30,
                                      "items": {"type": "string", "maxLength": 2000}}})},
            data_schema=WRITE_DATA_SCHEMA, annotations={"destructiveHint": False, "idempotentHint": True}),
    ]
