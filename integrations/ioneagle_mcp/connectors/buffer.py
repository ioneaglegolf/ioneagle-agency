"""CON-017 Buffer via the official Buffer GraphQL API (https://api.buffer.com).

Auth: personal API key (Bearer), read from the secret store.
Limits (Free plan, shared with the Buffer MCP connector): 150 requests per
15 min, 600 per 24 h. Response header `RateLimit: "15m"; r=..; t=..` is parsed
after every call; at r=0 the connector is blocked locally until reset.
Errors: HTTP 200 with errors[].extensions.code (UNAUTHORIZED, FORBIDDEN,
NOT_FOUND, UNEXPECTED, RATE_LIMIT_EXCEEDED) or a typed MutationError in data.

Field names follow developers.buffer.com (createPost: text, channelId,
schedulingType, mode, dueAt, assets). Run buffer_check_schema before enabling
live writes: it introspects CreatePostInput and reports any mismatch.
"""
from __future__ import annotations

import re

from execution.guard.executors import find_duplicates

from ..core.errors import ToolError
from ..core.runtime import ToolSpec, utcnow
from .common import WRITE_DATA_SCHEMA, WRITE_REQUIRED, run_write, write_props

CID = "CON-017"
URL = "https://api.buffer.com"
ID = r"^[a-f0-9]{24}$"
SENT_FIELDS = ["text", "channelId", "schedulingType", "mode", "dueAt", "assets"]

Q_POSTS = """query Posts($input: PostsInput!, $first: Int) {
  posts(input: $input, first: $first) { edges { node { id text status dueAt sentAt createdAt channelId } } }
}"""
Q_POST = """query Post($input: PostInput!) { post(input: $input) { id text status dueAt sentAt createdAt channelId } }"""
Q_SCHEMA = """query { __type(name: "CreatePostInput") { inputFields { name type { kind name ofType { name } } } } }"""
M_CREATE = """mutation CreatePost($input: CreatePostInput!) {
  createPost(input: $input) {
    ... on PostActionSuccess { post { id status dueAt text channelId } }
    ... on MutationError { message }
  }
}"""

_RL = re.compile(r'"(\w+)";\s*r=(\d+);\s*t=(\d+)')


class Buffer:
    def __init__(self, ctx):
        self.ctx = ctx

    def gql(self, call, query: str, variables: dict, is_write=False) -> dict:
        c = self.ctx.secrets.load(CID)
        key = c.values.get("api_key") or c.get("token")

        def observe(resp):
            for window, r, t in _RL.findall(resp.header("RateLimit", "") or ""):
                self.ctx.limiter.observe_remaining(CID, window, int(r), float(t))

        resp = self.ctx.api(call, CID, "POST", URL, headers={"Authorization": f"Bearer {key}"},
                            json_body={"query": query, "variables": variables}, is_write=is_write, on_response=observe)
        if resp.status == 401:
            raise ToolError("CREDENTIALS_EXPIRED", "Buffer rejected the API key; the owner must issue a new one")
        if resp.status != 200:
            raise ToolError("UPSTREAM_REJECTED", f"Buffer HTTP {resp.status}", {"http_status": resp.status})
        body = resp.json() or {}
        for e in body.get("errors") or []:
            code = (e.get("extensions") or {}).get("code", "")
            msg = str(e.get("message", ""))[:200]
            if code == "UNAUTHORIZED":
                raise ToolError("CREDENTIALS_EXPIRED", f"Buffer: {msg}")
            if code == "RATE_LIMIT_EXCEEDED":
                raise ToolError("RATE_LIMITED", f"Buffer: {msg}", {"source": "platform"}, 60)
            if code == "UNEXPECTED":
                raise ToolError("OUTCOME_UNKNOWN" if is_write else "UPSTREAM_ERROR", f"Buffer: {msg}")
            raise ToolError("UPSTREAM_REJECTED", f"Buffer {code or 'error'}: {msg}")
        return body.get("data") or {}

    def org_id(self) -> str:
        oid = self.ctx.connector(CID).get("organization_id", "")
        if not re.fullmatch(ID, oid):
            raise ToolError("NOT_PROVISIONED", "Buffer organization_id is not set in config")
        return oid

    def posts(self, call, channel_id: str, statuses: list[str], first: int) -> list[dict]:
        data = self.gql(call, Q_POSTS, {"first": first, "input": {"organizationId": self.org_id(),
                                                                    "filter": {"channelIds": [channel_id], "status": statuses}}})
        return [e["node"] for e in ((data.get("posts") or {}).get("edges") or [])]


def _source(op, ts=None):
    return {"system": "Buffer GraphQL API", "endpoint": op, "source_timestamp": ts, "retrieved_at": utcnow()}


POST_SCHEMA = {"type": "object", "properties": {"id": {"type": "string"}, "text": {"type": ["string", "null"]},
               "status": {"type": ["string", "null"]}, "dueAt": {"type": ["string", "null"]}, "sentAt": {"type": ["string", "null"]},
               "channelId": {"type": ["string", "null"]}}, "required": ["id"]}


def tools(ctx, buf: Buffer) -> list[ToolSpec]:
    def list_posts(ctx, args, call):
        ctx.require_provisioned(CID)
        posts = buf.posts(call, args["channel_id"], args.get("statuses", ["scheduled", "sent"]), args.get("first", 20))
        newest = max([p.get("sentAt") or p.get("createdAt") or "" for p in posts] or [""]) or None
        call.source = _source("query posts", newest)
        return {"channel_id": args["channel_id"], "count": len(posts), "posts": posts}

    def get_post(ctx, args, call):
        ctx.require_provisioned(CID)
        p = buf.gql(call, Q_POST, {"input": {"id": args["post_id"]}}).get("post")
        if not p:
            raise ToolError("UPSTREAM_REJECTED", "post not found")
        call.source = _source("query post", p.get("sentAt") or p.get("createdAt"))
        return {"post": p}

    def check_schema(ctx, args, call):
        ctx.require_provisioned(CID)
        t = buf.gql(call, Q_SCHEMA, {}).get("__type") or {}
        names = [f["name"] for f in t.get("inputFields") or []]
        missing = [f for f in SENT_FIELDS if f not in names]
        call.source = _source("introspection CreatePostInput")
        return {"input_type": "CreatePostInput", "platform_fields": names, "fields_we_send": SENT_FIELDS,
                "missing_on_platform": missing, "compatible": bool(names) and not missing}

    def schedule_post(ctx, args, call):
        ch = args["channel_id"]
        allowed = ctx.connector(CID).get("allowed_channel_ids", [])
        if ch not in allowed:
            raise ToolError("PERMISSION_DENIED", "channel is not in the configured allowlist", {"allowed": allowed})
        inp = {"text": args["text"], "channelId": ch, "schedulingType": "automatic", "mode": "customScheduled",
               "dueAt": args["due_at"]}
        if args.get("assets"):
            inp["assets"] = {"images": [{"url": a["url"]} for a in args["assets"] if a["type"] == "image"],
                             "videos": [{"url": a["url"]} for a in args["assets"] if a["type"] == "video"]}
        payload = {"operation": "createPost", **inp}

        def find_existing():
            ctx.require_provisioned(CID)
            return find_duplicates(buf.posts(call, ch, ["scheduled", "sending", "sent"], 50), ch, args["text"])

        def execute():
            data = buf.gql(call, M_CREATE, {"input": inp}, is_write=True).get("createPost") or {}
            if "post" not in data:
                # typed MutationError: Buffer validated and refused; nothing was created
                raise ToolError("UPSTREAM_REJECTED", f"Buffer refused the post: {str(data.get('message', 'unknown'))[:200]}")
            call.source = _source("mutation createPost", utcnow())
            p = data["post"]
            return {"platform_id": p.get("id"), "status": p.get("status"), "due_at": p.get("dueAt")}

        return run_write(ctx, args, call, tool="buffer_schedule_post", action_type="social.schedule_post", cid=CID,
                         payload=payload, target={"channel_id": ch}, execute=execute, find_existing=find_existing)

    return [
        ToolSpec(name="buffer_list_posts", connector_id=CID, kind="read", handler=list_posts, timeout_s=40,
                 description="List recent Buffer posts for one channel (scheduled, sent, draft or error). Read-only.",
                 input_schema={"type": "object", "additionalProperties": False, "required": ["channel_id"], "properties": {
                     "channel_id": {"type": "string", "pattern": ID},
                     "statuses": {"type": "array", "minItems": 1, "maxItems": 5, "uniqueItems": True,
                                  "items": {"type": "string", "enum": ["draft", "scheduled", "sending", "sent", "error"]}},
                     "first": {"type": "integer", "minimum": 1, "maximum": 50}}},
                 data_schema={"type": "object", "required": ["channel_id", "count", "posts"], "properties": {
                     "channel_id": {"type": "string"}, "count": {"type": "integer"}, "posts": {"type": "array", "items": POST_SCHEMA}}},
                 annotations={"readOnlyHint": True}),
        ToolSpec(name="buffer_get_post", connector_id=CID, kind="read", handler=get_post, timeout_s=30,
                 description="Get one Buffer post by ID (status, text, due and sent times). Read-only.",
                 input_schema={"type": "object", "additionalProperties": False, "required": ["post_id"],
                               "properties": {"post_id": {"type": "string", "pattern": ID}}},
                 data_schema={"type": "object", "required": ["post"], "properties": {"post": POST_SCHEMA}},
                 annotations={"readOnlyHint": True}),
        ToolSpec(name="buffer_check_schema", connector_id=CID, kind="read", handler=check_schema, timeout_s=30,
                 description="Introspect Buffer's CreatePostInput and confirm the fields buffer_schedule_post sends exist. Run before enabling live writes.",
                 input_schema={"type": "object", "additionalProperties": False, "properties": {}},
                 data_schema={"type": "object", "required": ["compatible", "missing_on_platform"], "properties": {
                     "compatible": {"type": "boolean"}, "missing_on_platform": {"type": "array"}}},
                 annotations={"readOnlyHint": True}),
        ToolSpec(name="buffer_schedule_post", connector_id=CID, kind="write", action_type="social.schedule_post",
                 handler=schedule_post, timeout_s=60,
                 description="Schedule one approved organic post in Buffer. Needs an APPROVAL_QUEUE record whose content hashes match, a Compliance PASS and an unused execution key; refuses live duplicates. Default dry_run.",
                 input_schema={"type": "object", "additionalProperties": False,
                               "required": WRITE_REQUIRED + ["channel_id", "text", "due_at", "compliance_review", "content"],
                               "properties": write_props({
                                   "channel_id": {"type": "string", "pattern": ID},
                                   "text": {"type": "string", "minLength": 1, "maxLength": 2200},
                                   "due_at": {"type": "string", "format": "date-time"},
                                   "assets": {"type": "array", "maxItems": 10, "items": {"type": "object", "additionalProperties": False,
                                              "required": ["type", "url"], "properties": {
                                                  "type": {"type": "string", "enum": ["image", "video"]},
                                                  "url": {"type": "string", "pattern": r"^https://[A-Za-z0-9.\-]+/[^\s]{1,500}$"}}}}})},
                 data_schema=WRITE_DATA_SCHEMA, annotations={"destructiveHint": False, "openWorldHint": True}),
    ]
