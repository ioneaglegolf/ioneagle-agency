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
  * Google Sheets writes to APPROVAL_QUEUE (policy/protected_sheets.json)
    that set the approval columns F, J, N, R without citing Scott's decision
    (DEC-063: Operations records Scott's card or message approvals), or that
    change any value the guard binds to after the request row was appended.
    Sheets range protection cannot do this: the connector signs in as Scott.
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
A1 = re.compile(r"(?:^|!)\$?([A-Z]{1,3})\$?([0-9]*)(?::\$?([A-Z]{1,3})?\$?([0-9]*))?$")
ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:\d{2})$")


def _col(letters: str) -> int:
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def _parse(rng: str):
    """A1 range -> (first_col, last_col, first_row, last_row); rows None when open."""
    m = A1.search(rng.strip().replace("'", ""))
    if not m:
        return None
    c1 = _col(m.group(1))
    r1 = int(m.group(2)) if m.group(2) else None
    if ":" in rng:
        c2 = _col(m.group(3)) if m.group(3) else 10 ** 6
        r2 = int(m.group(4)) if m.group(4) else None
    else:
        c2, r2 = c1, r1
    return c1, c2, r1, r2


def _citation_problems(p: dict, cells: dict) -> list[str]:
    """cells: column index -> value for the owner-only columns. Valid only as Scott's recorded decision."""
    oc = p["owner_only_columns"]
    rules = p["decision_record"]
    v = {k: str(cells.get(i, "") if cells.get(i) is not None else "").strip() for k, i in oc.items()}
    probs = []
    if v["F"].lower() not in [x.lower() for x in rules["approver_values"]]:
        probs.append("F (Approver) must be Scott")
    if v["J"] not in rules["status_values"]:
        probs.append(f"J (Status) must be one of {rules['status_values']}")
    if not ISO.match(v["N"]):
        probs.append("N (Approved at) must be an ISO 8601 time with offset")
    if not re.match(rules["source_pattern"], v["R"]):
        probs.append("R (Approval source) must cite owner:decision-card or owner:project-thread and a cmsg_ id")
    return probs


def sheets_decide(tool: str, ti: dict) -> tuple[str, str]:
    with open(POLICY, encoding="utf-8") as f:
        prot = json.load(f)["spreadsheets"]
    blob = json.dumps(ti)
    sid = next((k for k in prot if k in blob), None)
    if not sid:
        return "pass", ""
    p = prot[sid]
    owner = set(p["owner_only_columns"].values())
    append_only = set(p.get("append_only_columns", {}).values())
    name = p.get("name", sid)
    if tool in p.get("always_deny_tools", []):
        return "deny", f"IONEAGLE GUARD: {tool} is not allowed on {name}."
    rng, values = ti.get("range"), ti.get("values")
    if not isinstance(rng, str) or not isinstance(values, list) or not all(isinstance(r, list) for r in values):
        return "deny", f"IONEAGLE GUARD: cannot read the range and values of this write to {name}; failing closed."
    span = _parse(rng)
    if span is None:
        return "deny", f"IONEAGLE GUARD: unrecognised range '{rng}' on {name}; failing closed."
    c1, c2, r1, r2 = span

    if tool.endswith("append_values"):
        for row in values:
            cells = {c1 + i: v for i, v in enumerate(row)}
            set_owner = {c: cells.get(c) for c in owner if str(cells.get(c) if cells.get(c) is not None else "").strip()}
            j = p["owner_only_columns"]["J"]
            if not set_owner or (list(set_owner) == [j] and str(set_owner[j]).strip().lower() == "pending"):
                continue
            probs = _citation_problems(p, cells)
            if probs:
                return "deny", (f"IONEAGLE GUARD: an appended {name} row may set Approver/Status/Approved at/Approval source only as "
                                f"Scott's recorded decision (DEC-063): {'; '.join(probs)}.")
        return "pass", ""

    touched = lambda cols: sorted(c for c in cols if c1 <= c <= c2)
    if not touched(owner):
        bad = [c for c in touched(append_only)
               if any(c - c1 < len(row) and row[c - c1] is not None for row in values)]
        if bad:
            return "deny", (f"IONEAGLE GUARD: range '{rng}' would change a value the guard binds to (columns A, C, G, I, M, O, P, Q of {name}). "
                            "Those are set only when the request row is appended; append a new request with a new Approval ID instead.")
        return "pass", ""
    # Recording Scott's decision on an existing row (DEC-063): one row, all four owner-only columns,
    # append-only columns left null (skipped by the Sheets API, so unchanged).
    if r1 is None or r1 != r2 or len(values) != 1:
        return "deny", f"IONEAGLE GUARD: recording a decision on {name} must target exactly one row (e.g. Register!F7:R7)."
    if touched(owner) != sorted(owner):
        return "deny", f"IONEAGLE GUARD: recording a decision on {name} must set F, J, N and R together in one write (e.g. Register!F7:R7)."
    row = values[0]
    cells = {c1 + i: v for i, v in enumerate(row)}
    changed_bound = [c for c in touched(append_only) if cells.get(c) is not None]
    if changed_bound:
        return "deny", (f"IONEAGLE GUARD: when recording a decision, leave columns G, I, M, O, P, Q of {name} as null "
                        "(skipped) so the approved request cannot change.")
    probs = _citation_problems(p, cells)
    if probs:
        return "deny", f"IONEAGLE GUARD: this {name} write does not cite Scott's decision (DEC-063): {'; '.join(probs)}."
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
