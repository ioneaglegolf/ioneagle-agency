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


def decide(event: dict) -> tuple[str, str]:
    tool = event.get("tool_name", "")
    ti = event.get("tool_input", {}) or {}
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
