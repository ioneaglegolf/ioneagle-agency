"""Test doubles: a scripted HTTP transport and a fixture builder."""
from __future__ import annotations

import copy
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
ROOT = os.path.dirname(PKG)
for p in (PKG, ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

from execution.guard.guard import Approval, sha256_file  # noqa: E402
from ioneagle_mcp.build import build  # noqa: E402
from ioneagle_mcp.core.http import NotSent, Response, Transport  # noqa: E402

NOW = datetime(2026, 12, 14, 18, 0, tzinfo=timezone.utc)
CHANNEL = "6b1d99605ead0a865dadefe9"
ORG = "aaaaaaaaaaaaaaaaaaaaaaaa"
BUFFER_KEY = "buf_live_SECRET_9f8e7d6c5b4a"
IG_TOKEN = "IGAAtestTOKENabcdefghijklmnopqrstuvwxyz0123"
CAPTION = "Find your contact point.\n\nStart with the Beginner (green) pack on Amazon:\nhttps://www.amazon.com/dp/B0GVPXQ467\n\nPractice with Purpose."
PM = {
    "SP-BEG": {"asin": "B0GVPXQ467", "color": "green", "thickness_mm": "5", "pack_quantity": "15", "status": "Approved"},
    "SP-INT": {"asin": "B0GVPHZN6Q", "color": "yellow", "thickness_mm": "3.2", "pack_quantity": "15", "status": "Approved"},
    "SP-ADV": {"asin": "B0GVPV9GQG", "color": "red", "thickness_mm": "1.6", "pack_quantity": "15", "status": "Approved"},
    "_allowed_parent_asins": {"asins": ["B0GVPTVSZL"]},
}


def resp(status=200, body=None, headers=None, raw: bytes | None = None):
    b = raw if raw is not None else json.dumps(body if body is not None else {}).encode()
    return Response(status, headers or {}, b)


class FakeTransport(Transport):
    """routes: list of [method, url_regex, responses]; each response is a Response,
    an Exception instance to raise, or a callable(method, url, headers, body)."""

    def __init__(self):
        self.routes = []
        self.calls = []

    def on(self, method, pattern, *responses):
        self.routes.append([method, re.compile(pattern), list(responses)])
        return self

    def send(self, method, url, headers, body, timeout):
        self.calls.append({"method": method, "url": url, "headers": dict(headers), "body": body})
        for m, pat, queue in self.routes:
            if m == method and pat.search(url):
                if not queue:
                    raise AssertionError(f"no scripted response left for {method} {url}")
                r = queue.pop(0) if len(queue) > 1 else queue[0]
                if isinstance(r, Exception):
                    raise r
                if callable(r):
                    return r(method, url, headers, body)
                return r
        raise NotSent(f"unrouted {method} {url}")

    def count(self, method, pattern):
        return sum(1 for c in self.calls if c["method"] == method and re.search(pattern, c["url"]))


class Fixture:
    def __init__(self):
        self.tmp = tempfile.mkdtemp(prefix="ioneagle-mcp-test-")
        self.state = os.path.join(self.tmp, "state")
        self.content_root = os.path.join(self.tmp, "content")
        self.secrets_dir = tempfile.mkdtemp(prefix="ioneagle-secrets-")
        os.makedirs(self.content_root)
        self.caption = os.path.join(self.content_root, "AST-013_v5_caption.md")
        with open(self.caption, "w") as f:
            f.write("# AST-013 v5\n\n" + CAPTION + "\n")
        self.reply_file = os.path.join(self.content_root, "reply.md")
        with open(self.reply_file, "w") as f:
            f.write("Thanks! Start with the green Beginner discs.\n")
        with open(os.path.join(os.path.dirname(__file__), "..", "config", "integrations.example.json")) as f:
            self.config = json.load(f)
        c = self.config["connectors"]
        c["CON-017"].update(enabled=True, organization_id=ORG, allowed_channel_ids=[CHANNEL])
        c["CON-018"].update(enabled=True, account_username="ioneaglegolf")
        for k in ("APPROVAL_QUEUE", "PRODUCT_MASTER", "TASK_REGISTER", "WORKFLOW_LOG"):
            c["CON-001"]["spreadsheets"][k]["id"] = (k.lower() + "_sheet_id_" + "x" * 20)[:40]
        for k in c.values():
            k.setdefault("retry", {})["base_delay_s"] = 0.01
        self.config["content_roots"] = [self.content_root]
        self.ig_secret = self.write_secret("instagram.json", {"access_token": IG_TOKEN, "expires_at": "2027-02-01T00:00:00Z"})
        self.google_secret = self.write_secret("google.json", {"type": "authorized_user", "client_id": "cid.apps.googleusercontent.com",
                                                               "client_secret": "fake-client-secret-123", "refresh_token": "1//refresh-token-abc"})
        self.config["secrets"] = {"CON-017": "env:IONEAGLE_BUFFER_API_KEY", "CON-018": "file:" + self.ig_secret,
                                  "CON-001": "file:" + self.google_secret, "CON-002": "file:" + self.google_secret,
                                  "CON-005": "file:" + self.write_secret("sp.json", {"client_id": "amzn1.app", "client_secret": "sp-secret-xyz", "refresh_token": "Atzr|sp-refresh-123456"}),
                                  "CON-006": "file:" + self.write_secret("ads.json", {"client_id": "amzn1.ads", "client_secret": "ads-secret-xyz", "refresh_token": "Atzr|ads-refresh-123456"})}
        self.env = {"IONEAGLE_EXEC_STATE": self.state, "IONEAGLE_BUFFER_API_KEY": BUFFER_KEY}
        self.transport = FakeTransport()
        self.sleeps = []
        self.approval_rows = [self.approval_row()]

    def write_secret(self, name, data, mode=0o600):
        p = os.path.join(self.secrets_dir, name)
        with open(p, "w") as f:
            json.dump(data, f)
        os.chmod(p, mode)
        return p

    def approval_row(self, **over):
        row = dict(zip(Approval.COLUMNS, [
            "APR-901", "Schedule one organic IG post", f"Instagram (Buffer channel {CHANNEL})", "AST-013 v5", "CMO via Operations",
            "Scott", "0", "2026-12-13", "2026-12-20T18:30:00-07:00", "Approved", "test", "", "social.schedule_post",
            "2026-12-13T00:00:00Z", sha256_file(self.caption), "T901:IG:AST-013v5", "TSK-007 PASS", "owner:decision-card cmsg_test"]))
        row.update(over)
        return [row[c] for c in Approval.COLUMNS]

    def approvals(self):
        return {"values": [Approval.COLUMNS] + self.approval_rows}

    def runtime(self, profile="write", caller=None, live=False, **kw):
        env = dict(self.env)
        if live:
            env["IONEAGLE_LIVE_WRITES"] = "1"
            for c in self.config["connectors"].values():
                if "live_writes" in c:
                    c["live_writes"] = True
        return build(profile, config=copy.deepcopy(self.config), environ=env, transport=self.transport,
                     sleep=lambda s: self.sleeps.append(s), now=NOW, caller=caller,
                     approvals_fetch=self.approvals, product_master=PM, **kw)

    # canonical write args
    def post_args(self, **over):
        a = {"dry_run": True, "execution_key": "T901:IG:AST-013v5", "authorization": {"approval_id": "APR-901"},
             "origin": "agency_workflow", "compliance_review": {"id": "TSK-007", "result": "PASS"},
             "content": [{"path": self.caption, "payload_field_verbatim": "text"}],
             "channel_id": CHANNEL, "text": CAPTION, "due_at": "2026-12-16T01:30:00Z"}
        a.update(over)
        return a

    def ledger_events(self):
        p = os.path.join(self.state, "ledger.jsonl")
        if not os.path.exists(p):
            return []
        with open(p) as f:
            return [json.loads(x) for x in f if x.strip()]


# --- canned platform responses ------------------------------------------
def buffer_posts(*nodes):
    return resp(200, {"data": {"posts": {"edges": [{"node": n} for n in nodes]}}},
                headers={"RateLimit": '"15m"; r=120; t=800, "24h"; r=500; t=80000'})


def buffer_created(pid="bbbbbbbbbbbbbbbbbbbbbbbb"):
    return resp(200, {"data": {"createPost": {"post": {"id": pid, "status": "scheduled", "dueAt": "2026-12-16T01:30:00Z",
                                                       "text": CAPTION, "channelId": CHANNEL}}}})


def google_token():
    return resp(200, {"access_token": "ya29.test-access-token-0123456789abcdef", "expires_in": 3599})
