#!/usr/bin/env python3
"""PreToolUse hook: close alternate paths around the approval-gated tools.

Denies, in sessions started on this repo:
  * Bash / WebFetch calls that reach platform write or token endpoints
    directly (Buffer, Instagram/Meta Graph, Google Sheets/Drive/GA4/OAuth,
    Amazon Ads, SP-API, LWA, the GoDaddy host over ssh/sftp/ftp). Platform
    access goes only through ioneagle-mcp or the guarded connector tools.
  * Reads of the secret store and environment dumps (secrets are for the
    MCP server process, never for the model).
  * In-session edits of policy and guard files (action catalog, spend caps,
    recurring authorizations, agent matrix, hooks, settings). Those change
    only through a pull request Scott approves. IONEAGLE_POLICY_EDIT=1 in the
    Claude Code process environment (not settable from Bash) lifts this for a
    maintenance session.
  * Google Sheets writes that would set or change the owner-only approval
    columns of APPROVAL_QUEUE (policy/protected_sheets.json). Sheets range
    protection cannot do this because the Sheets connector signs in as Scott.
Fails closed on hook errors for the tools it matches.
"""
import json
import os
import re
import sys

HOSTS = re.compile(r"(api\.buffer\.com|graph\.instagram\.com|graph\.facebook\.com|sheets\.googleapis\.com|"
                   r"www\.googleapis\.com/(drive|upload)|analyticsdata\.googleapis\.com|analyticsadmin\.googleapis\.com|"
                   r"oauth2\.googleapis\.com|accounts\.google\.com/o/oauth2|advertising-api(-eu|-fe)?\.amazon\.com|"
                   r"sellingpartnerapi(-na|-eu|-fe)?\.amazon\.com|api\.amazon\.com/auth|secureserver\.net|"
                   r"mcp\.invideo\.io|api\.invideo\.io)", re.I)
REMOTE_SHELL = re.compile(r"(^|[\s;&|(])(ssh|sftp|scp|ftp|lftp|rsync)\s+[^|;&]*(ioneaglegolf\.com|secureserver\.net|godaddy)", re.I)
SECRETS = re.compile(r"(\.config/ioneagle/secrets|IONEAGLE_[A-Z_]*(KEY|TOKEN|SECRET)|/proc/[^\s]*/environ|"
                     r"(^|[\s;&|(])(printenv|env)(\s*($|[|;&>]))|(^|[\s;&|(])set(\s*($|[|;&>]))|"
                     r"keyring\s+get|security\s+find-generic-password)", re.I)
PROTECTED = re.compile(r"(execution/policy/|execution/guard/|execution/hooks/|integrations/policy/|"
                       r"integrations/ioneagle_mcp/core/|\.claude/settings(\.local)?\.json$|integrations/config/mcp\.example\.json$)")


POLICY = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "policy", "protected_sheets.json")
A1_COLS = re.compile(r"(?:^|!)\$?([A-Z]{1,3})\$?[0-9]*(?::\$?([A-Z]{1,3})\$?[0-9]*)?$")


def _col(letters: str) -> int:
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def _range_cols(rng: str) -> tuple[int, int] | None:
    m = A1_COLS.search(rng.strip().replace("'", ""))
    if not m:
        return None
    a = _col(m.group(1))
    b = _col(m.group(2)) if m.group(2) else (10 ** 6 if ":" in rng and not m.group(2) else a)
    return a, b


def sheets_decide(tool: str, ti: dict) -> tuple[str, str]:
    with open(POLICY, encoding="utf-8") as f:
        prot = json.load(f)["spreadsheets"]
    blob = json.dumps(ti)
    sid = next((k for k in prot if k in blob), None)
    if not sid:
        return "pass", ""
    p = prot[sid]
    cols = set(p["owner_only_columns"].values())
    locked = cols | set(p.get("append_only_columns", {}).values())
    name = p.get("name", sid)
    if tool in p.get("always_deny_tools", []):
        return "deny", f"IONEAGLE GUARD: {tool} is not allowed on {name}; only Scott changes it."
    ranges = []
    for k in ("range", "ranges", "data"):
        v = ti.get(k)
        if isinstance(v, str):
            ranges.append(v)
        elif isinstance(v, list):
            ranges += [x if isinstance(x, str) else str((x or {}).get("range", "")) for x in v]
    values = ti.get("values")
    if tool.endswith("append_values"):
        if not isinstance(values, list):
            return "deny", f"IONEAGLE GUARD: cannot verify the append to {name}; failing closed."
        start = 0
        if ranges and _range_cols(ranges[0]):
            start = _range_cols(ranges[0])[0]
        for row in values:
            for i, cell in enumerate(row if isinstance(row, list) else []):
                c = start + i
                v = str(cell).strip()
                if c in cols and v and not (c == p["owner_only_columns"].get("J") and v.lower() == "pending"):
                    return "deny", (f"IONEAGLE GUARD: an appended {name} row may not set Approver, Status (other than Pending), "
                                    "Approved at or Approval source. Only Scott records approvals.")
        return "pass", ""
    if not ranges:
        return "deny", f"IONEAGLE GUARD: cannot read the target range of this write to {name}; failing closed."
    for r in ranges:
        span = _range_cols(r)
        if span is None:
            return "deny", f"IONEAGLE GUARD: unrecognised range '{r}' on {name}; failing closed."
        if any(span[0] <= c <= span[1] for c in cols):
            return "deny", f"IONEAGLE GUARD: range '{r}' touches {name} owner-only columns F, J, N or R. Only Scott records approvals."
        if any(span[0] <= c <= span[1] for c in locked):
            return "deny", (f"IONEAGLE GUARD: range '{r}' would change a value the guard binds to (columns A, C, G, I, M, O, P, Q of {name}). "
                            "Those are set only when the request row is appended; append a new request with a new Approval ID instead.")
    return "pass", ""


def decide(event: dict) -> tuple[str, str]:
    tool = event.get("tool_name", "")
    ti = event.get("tool_input", {}) or {}
    if tool.startswith("mcp__Google_Sheets__"):
        return sheets_decide(tool, ti)
    if tool == "Bash":
        cmd = str(ti.get("command", ""))
        if HOSTS.search(cmd):
            return "deny", "IONEAGLE GUARD: direct calls to platform APIs are blocked; use the ioneagle-mcp tools, which check approvals."
        if REMOTE_SHELL.search(cmd):
            return "deny", "IONEAGLE GUARD: remote shells or file transfer to the web host are never used by agents."
        if SECRETS.search(cmd):
            return "deny", "IONEAGLE GUARD: the secret store and environment dumps are off limits to the model."
        if PROTECTED.search(cmd) and re.search(r"(>|\btee\b|\bsed\s+-i|\bmv\b|\bcp\b|\brm\b|\btruncate\b|\bchmod\b|python3?\s+-c)", cmd) \
                and os.environ.get("IONEAGLE_POLICY_EDIT") != "1":
            return "deny", "IONEAGLE GUARD: policy and guard files change only through an approved pull request."
        return "pass", ""
    if tool == "WebFetch":
        if HOSTS.search(str(ti.get("url", ""))):
            return "deny", "IONEAGLE GUARD: platform APIs are reached only through ioneagle-mcp."
        return "pass", ""
    if tool in ("Read", "Grep", "Glob"):
        target = " ".join(str(ti.get(k, "")) for k in ("file_path", "path", "pattern"))
        if re.search(r"\.config/ioneagle/secrets", target):
            return "deny", "IONEAGLE GUARD: the secret store is off limits to the model."
        return "pass", ""
    if tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        path = str(ti.get("file_path", "") or ti.get("notebook_path", ""))
        if re.search(r"\.config/ioneagle/secrets", path):
            return "deny", "IONEAGLE GUARD: the secret store is managed by the owner, not the model."
        if PROTECTED.search(path) and os.environ.get("IONEAGLE_POLICY_EDIT") != "1":
            return "deny", "IONEAGLE GUARD: policy and guard files change only through an approved pull request."
        return "pass", ""
    return "pass", ""


def main():
    try:
        decision, reason = decide(json.load(sys.stdin))
    except Exception as e:  # fail closed
        decision, reason = "deny", f"IONEAGLE GUARD: bypass hook error ({type(e).__name__}); failing closed."
    if decision == "deny":
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                 "permissionDecisionReason": reason}}))
    sys.exit(0)


if __name__ == "__main__":
    main()
