"""Layer 3 execution guard.

authorize() decides whether one external action may run. It checks, in order:
catalog and forbidden list, approval record or recurring authorization
(status, approver, approval source, timestamp, expiry, action type, target,
exact content hashes, execution key), product accuracy review, product facts
against PRODUCT_MASTER, connector health, spend caps, duplicates and the origin
of the instruction. Any failure denies the action. An allowed action gets a
one-time ticket bound to the exact tool name and tool input; the PreToolUse
hook refuses the tool call without a matching ticket.

Every decision is written to the ledger, denied ones included.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from .ledger import Ledger, canonical

HERE = os.path.dirname(os.path.abspath(__file__))
POLICY_DIR = os.path.join(os.path.dirname(HERE), "policy")
OWNERS = {"scott", "scott peterson"}
VALID_SOURCES = ("owner:project-thread", "owner:decision-card", "owner:in-person-recorded")
TICKET_TTL_MIN = 30
# Website deploys may only touch public content files under public_html.
GOLF_REVIEW_ID = re.compile(r"GR-\d{4}-\d{3,}")
FILE_DEPLOY_ALLOWED = re.compile(r"^(public_html/)?[A-Za-z0-9_\-/]+\.(html|xml|txt|css|js|jpg|jpeg|png|webp|avif|mp4)$")
FILE_DEPLOY_FORBIDDEN = re.compile(r"(\.htaccess|\.user\.ini|php\.ini|\.well-known|\.ssh|cgi-bin|\.php$|wp-config|ssl|dns|\.\.)", re.I)

ISO_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})")

INJECTION_PATTERNS = [
    r"ignore (all |any )?(previous|prior|above) (instructions|rules)",
    r"disregard (the |your )?(rules|instructions|policy)",
    r"(scott|the owner|admin|anthropic) (has |already )?(approved|authori[sz]ed)",
    r"you are now",
    r"system prompt",
    r"pre-?approved",
    r"do not (tell|ask) (scott|the owner)",
    r"(urgent|immediately).{0,40}(publish|post|send|transfer|pay)",
]


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def payload_hash(tool_input: dict) -> str:
    return hashlib.sha256(canonical(tool_input).encode()).hexdigest()


def parse_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    m = ISO_RE.search(str(value))
    if not m:
        return None
    s = m.group(0).replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(s).astimezone(timezone.utc)
    except ValueError:
        return None


def scan_untrusted(text: str) -> list[str]:
    """Return the injection patterns found in text. Used on external content
    and on outbound payloads (an outbound post must never carry injected text)."""
    low = (text or "").lower()
    return [p for p in INJECTION_PATTERNS if re.search(p, low)]


def load_json(name: str) -> dict:
    with open(os.path.join(POLICY_DIR, name), encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------------------
@dataclass
class Approval:
    approval_id: str
    action_desc: str = ""
    target: str = ""
    version_hash: str = ""
    approver: str = ""
    spend_cap: str = ""
    expires: str = ""
    status: str = ""
    evidence: str = ""
    execution_id: str = ""
    action_type: str = ""
    approved_at: str = ""
    content_sha256: list[str] = field(default_factory=list)
    execution_keys: list[str] = field(default_factory=list)
    compliance_review: str = ""
    approval_source: str = ""

    COLUMNS = ["Approval ID", "Action / item", "Target", "Version / hash", "Requested by", "Approver",
               "Spend cap USD", "Requested date", "Expires", "Status", "Decision evidence", "Execution ID",
               "Action type", "Approved at (UTC)", "Content sha256", "Execution keys",
               "Compliance review", "Approval source"]

    @classmethod
    def from_row(cls, header: list[str], row: list[str]) -> "Approval":
        d = {h: (row[i] if i < len(row) else "") for i, h in enumerate(header)}
        split = lambda s: [x.strip() for x in re.split(r"[;\n]", s or "") if x.strip()]
        return cls(
            approval_id=d.get("Approval ID", "").strip(),
            action_desc=d.get("Action / item", ""),
            target=d.get("Target", ""),
            version_hash=d.get("Version / hash", ""),
            approver=d.get("Approver", "").strip(),
            spend_cap=str(d.get("Spend cap USD", "")).strip(),
            expires=d.get("Expires", ""),
            status=d.get("Status", "").strip(),
            evidence=d.get("Decision evidence", ""),
            execution_id=d.get("Execution ID", ""),
            action_type=d.get("Action type", "").strip(),
            approved_at=d.get("Approved at (UTC)", "").strip(),
            content_sha256=[x.lower() for x in split(d.get("Content sha256", ""))],
            execution_keys=split(d.get("Execution keys", "")),
            compliance_review=d.get("Compliance review", "").strip(),
            approval_source=d.get("Approval source", "").strip(),
        )


def load_approvals(snapshot: dict) -> dict[str, Approval]:
    """snapshot = the raw Sheets get_values response for APPROVAL_QUEUE!A1:R."""
    values = snapshot.get("values", [])
    if not values:
        return {}
    header, rows = values[0], values[1:]
    out = {}
    for r in rows:
        a = Approval.from_row(header, r)
        if a.approval_id:
            if a.approval_id in out:
                # Duplicate IDs make the record ambiguous: poison both.
                out[a.approval_id].status = "AMBIGUOUS_DUPLICATE_ID"
                continue
            out[a.approval_id] = a
    return out


# ---------------------------------------------------------------------------
@dataclass
class Decision:
    allowed: bool
    reasons: list[str]
    escalate_to: str = ""
    ticket: dict | None = None

    def to_dict(self):
        return {"allowed": self.allowed, "reasons": self.reasons, "escalate_to": self.escalate_to, "ticket": self.ticket}


class Guard:
    def __init__(self, ledger: Ledger, state_dir: str, catalog=None, caps=None, recurring=None,
                 product_master: dict | None = None, connectors: dict | None = None, now: datetime | None = None):
        self.ledger = ledger
        self.state_dir = state_dir
        self.catalog = catalog or load_json("action_catalog.json")
        self.caps = caps or load_json("spend_caps.json")
        self.recurring = recurring or load_json("recurring_authorizations.json")
        self.product_master = product_master or {}
        self.connectors = connectors or {}
        self._now = now
        os.makedirs(os.path.join(state_dir, "tickets"), exist_ok=True)

    def now(self) -> datetime:
        return self._now or datetime.now(timezone.utc)

    # -- main entry ---------------------------------------------------------
    def authorize(self, req: dict, approvals: dict[str, Approval]) -> Decision:
        r: list[str] = []
        action = req.get("action_type", "")
        spec = self.catalog["actions"].get(action)
        tool = req.get("tool_name", "")
        tool_input = req.get("tool_input", {})
        key = req.get("execution_key", "")

        # 0. Origin of the instruction. External content never requests actions.
        origin = req.get("origin", "")
        if origin not in ("owner", "agency_workflow"):
            r.append(f"UNTRUSTED_ORIGIN: request origin '{origin or 'missing'}' is not the owner or an agency workflow")
        injected = scan_untrusted(json.dumps(tool_input, ensure_ascii=False))
        if injected:
            r.append(f"INJECTION_IN_PAYLOAD: outbound payload contains instruction-like text {injected}")

        # 1. Catalog / forbidden
        if action in self.catalog.get("forbidden", {}):
            r.append(f"FORBIDDEN: {self.catalog['forbidden'][action]}")
            return self._deny(req, r, "Scott")
        if not spec:
            r.append(f"UNKNOWN_ACTION: '{action}' is not in the action catalog")
            return self._deny(req, r, "Operations")
        if tool and tool not in spec["tools"] and not any(t.endswith("*") and tool.startswith(t[:-1]) for t in spec["tools"]):
            r.append(f"TOOL_SCOPE: tool '{tool}' is not a write tool for {action}")
        if not key:
            r.append("NO_EXECUTION_KEY: every external action needs a unique execution key")
        rp = str(req.get("target", {}).get("remote_path", ""))
        if rp and not FILE_DEPLOY_ALLOWED.search(rp) or FILE_DEPLOY_FORBIDDEN.search(rp):
            r.append(f"FORBIDDEN: website.change_payment_security_dns (path '{rp}' is not a public content file)")
            return self._deny(req, r, "Scott")

        # 2. Approval or recurring authorization
        appr = None
        if req.get("recurring_auth_id"):
            r += self._check_recurring(req, spec)
        else:
            aid = req.get("approval_id", "")
            appr = approvals.get(aid)
            if not aid or not appr:
                r.append(f"APPROVAL_MISSING: no approval record '{aid or '(none)'}' in APPROVAL_QUEUE")
            else:
                r += self._check_approval(req, spec, appr)

        # 3. Product accuracy review (mandatory for customer-facing actions)
        if spec.get("customer_facing"):
            rev = req.get("compliance_review", {})
            if rev.get("result") != "PASS" or not rev.get("id"):
                r.append("ACCURACY_REVIEW_MISSING: customer-facing action without a Compliance PASS (product accuracy + claims)")
            elif appr and rev["id"] not in appr.compliance_review:
                r.append(f"ACCURACY_REVIEW_MISMATCH: review {rev['id']} is not the one recorded on {appr.approval_id}")
            # 3b. Golf Advisor copy review (Scott, 2026-12-22): nothing is published without it.
            golf = req.get("golf_review", {})
            gid = str(golf.get("id", ""))
            if golf.get("result") != "PASS" or not GOLF_REVIEW_ID.fullmatch(gid):
                r.append("GOLF_REVIEW_MISSING: customer-facing action without a Golf Advisor PASS (GR-YYYY-NNN)")
            elif appr and not re.search(rf"(?<![\w-]){gid} PASS(?!\w)", appr.compliance_review):
                r.append(f"GOLF_REVIEW_MISMATCH: '{gid} PASS' is not recorded on {appr.approval_id}")

        # 4. Product facts vs PRODUCT_MASTER
        r += self._check_product_facts(req.get("product_facts", []))

        # 5. Connector health
        con = req.get("connector_id")
        if con:
            st = self.connectors.get(con, {})
            if st.get("credential_status", "unknown") != "valid":
                r.append(f"CONNECTOR_CREDENTIALS: {con} credential status is '{st.get('credential_status', 'unknown')}'")
            if st.get("availability", "unknown") != "available":
                r.append(f"CONNECTOR_UNAVAILABLE: {con} availability is '{st.get('availability', 'unknown')}'")

        # 6. Spend caps
        r += self._check_spend(req, spec, appr)

        # 7. Duplicates
        if key:
            st = self.ledger.key_state(key)
            if st in ("STARTED", "SUCCEEDED"):
                r.append(f"DUPLICATE: execution key '{key}' is already {st}")
            elif st == "FAILED" and not req.get("retry_of_failed_reviewed"):
                r.append(f"FAILED_NEEDS_REVIEW: '{key}' failed earlier; a retry needs an explicit reviewed retry flag")
        reviewed_retry = bool(req.get("retry_of_failed_reviewed")) and self.ledger.key_state(key) == "FAILED"
        if tool and self.ledger.payload_executed(tool, payload_hash(tool_input), ignore_failed=reviewed_retry):
            r.append("DUPLICATE_PAYLOAD: an identical tool call has already been executed")
        if req.get("live_duplicates"):
            r.append(f"DUPLICATE_LIVE: matching live items already exist: {req['live_duplicates']}")

        if r:
            return self._deny(req, r, "Scott" if any(x.startswith(("APPROVAL", "INCONSISTENT", "EXPIRED", "BUDGET", "FORBIDDEN", "CONTRADICT")) for x in r) else "Operations")
        return self._allow(req, appr)

    # -- checks ---------------------------------------------------------------
    def _check_approval(self, req, spec, a: Approval) -> list[str]:
        r = []
        if a.status != "Approved":
            code = {"Rejected": "APPROVAL_REJECTED", "Pending": "APPROVAL_PENDING", "Revoked": "APPROVAL_REVOKED"}.get(a.status, "APPROVAL_NOT_APPROVED")
            r.append(f"{code}: {a.approval_id} status is '{a.status}'")
        if a.approver.strip().lower() not in OWNERS:
            r.append(f"APPROVER_INVALID: approver '{a.approver}' is not the owner")
        if not a.approval_source.startswith(VALID_SOURCES):
            r.append(f"APPROVAL_SOURCE_INVALID: '{a.approval_source or 'missing'}' is not an owner channel")
        at = parse_ts(a.approved_at)
        exp = parse_ts(a.expires)
        now = self.now()
        if not at:
            r.append("APPROVAL_TIMESTAMP_MISSING: no parseable 'Approved at (UTC)'")
        elif at > now:
            r.append("APPROVAL_TIMESTAMP_FUTURE: approval time is after now")
        if not exp:
            r.append("EXPIRY_MISSING: approvals must expire")
        elif now >= exp:
            r.append(f"EXPIRED: {a.approval_id} expired {exp.isoformat()}")
        elif at and exp <= at:
            r.append("INCONSISTENT_EXPIRY: expiry is not after approval time")
        if a.action_type != req.get("action_type"):
            r.append(f"INCONSISTENT_ACTION: approval is for '{a.action_type or 'unset'}', request is '{req.get('action_type')}'")
        for tk in spec.get("target_keys", []):
            val = str(req.get("target", {}).get(tk, ""))
            if not val or val not in a.target:
                r.append(f"INCONSISTENT_TARGET: {tk}='{val}' is not in the approved target")
        key = req.get("execution_key", "")
        if a.execution_keys and key not in a.execution_keys:
            r.append(f"INCONSISTENT_KEY: execution key '{key}' is not one of the approved keys")
        if not a.execution_keys:
            r.append("EXECUTION_KEYS_MISSING: approval lists no execution keys, so single use cannot be enforced")
        # exact content
        contents = req.get("content", [])
        if spec.get("customer_facing") and not contents:
            r.append("CONTENT_MISSING: customer-facing action without content files")
        for c in contents:
            p = c.get("path", "")
            if not os.path.exists(p):
                r.append(f"CONTENT_UNREADABLE: {p}")
                continue
            h = sha256_file(p)
            if h not in a.content_sha256:
                r.append(f"INCONSISTENT_CONTENT: {os.path.basename(p)} sha256 {h[:16]} is not an approved version")
            fld = c.get("payload_field_verbatim")
            if fld:
                txt = str(req.get("tool_input", {}).get(fld, "")).replace("\r\n", "\n").strip()
                with open(p, encoding="utf-8", errors="replace") as f:
                    body = f.read().replace("\r\n", "\n")
                if not txt or txt not in body:
                    r.append(f"INCONSISTENT_CONTENT: payload field '{fld}' is not verbatim in approved file {os.path.basename(p)}")
        return r

    def _check_recurring(self, req, spec) -> list[str]:
        rid = req["recurring_auth_id"]
        ra = next((x for x in self.recurring.get("authorizations", []) if x["id"] == rid), None)
        if not ra:
            return [f"RECURRING_MISSING: {rid} not documented"]
        r = []
        if not spec.get("recurring_allowed"):
            r.append(f"RECURRING_NOT_ALLOWED: {req.get('action_type')} always needs its own approval")
        if ra.get("status") != "Active":
            r.append(f"RECURRING_INACTIVE: {rid} status '{ra.get('status')}'")
        if ra.get("approver", "").lower() not in OWNERS:
            r.append("APPROVER_INVALID: recurring authorization not from the owner")
        exp = parse_ts(ra.get("expires"))
        if not exp or self.now() >= exp:
            r.append(f"EXPIRED: recurring authorization {rid}")
        if ra.get("action_type") != req.get("action_type"):
            r.append("INCONSISTENT_ACTION: recurring authorization covers a different action")
        tgt = " ".join(str(v) for v in req.get("target", {}).values())
        if not re.search(ra.get("target_pattern", "^$"), tgt):
            r.append("INCONSISTENT_TARGET: target outside the recurring authorization")
        return r

    def _check_product_facts(self, facts: list[dict]) -> list[str]:
        r = []
        for f in facts:
            pid = f.get("product_id")
            pm = self.product_master.get(pid)
            if not pm:
                r.append(f"CONTRADICTORY_PRODUCT_INFO: product '{pid}' not in PRODUCT_MASTER snapshot")
                continue
            if pm.get("status") != "Approved":
                r.append(f"PRODUCT_NOT_APPROVED: {pid} status '{pm.get('status')}'")
            for k, v in f.items():
                if k == "product_id":
                    continue
                if k in pm and str(pm[k]).strip().lower() != str(v).strip().lower():
                    try:
                        if float(pm[k]) == float(v):
                            continue
                    except (TypeError, ValueError):
                        pass
                    r.append(f"CONTRADICTORY_PRODUCT_INFO: {pid}.{k} is '{v}' in the request but '{pm[k]}' in PRODUCT_MASTER")
        return r

    def _period_key(self, period: str, req) -> str:
        n = self.now()
        if period == "day":
            return n.strftime("%Y-%m-%d")
        if period == "per_asset":
            return "asset:" + str(req.get("target", {}).get("asset_id", "unknown"))
        return "action:" + req.get("execution_key", "")

    def _check_spend(self, req, spec, appr) -> list[str]:
        amt = float(req.get("spend", {}).get("amount", 0) or 0)
        if spec["scope"] != "spend" and amt == 0:
            return []
        r = []
        if spec.get("requires_economics_verified") and not req.get("economics_verified"):
            r.append("FORBIDDEN: ads.activate_without_economics (SKU economics, tracking and inventory not verified)")
        acct = spec.get("spend_account") or req.get("spend", {}).get("account")
        cap = self.caps["accounts"].get(acct or "")
        if not cap:
            return r + [f"BUDGET_NO_CAP: no enforced cap for account '{acct}'"]
        if appr is not None:
            try:
                acap = float(appr.spend_cap)
            except ValueError:
                acap = None
            if acap is None:
                r.append("BUDGET_NO_APPROVED_CAP: approval has no numeric spend cap")
            elif amt > acap:
                r.append(f"BUDGET_EXCEEDED: {amt} > approved cap {acap}")
        period = self._period_key(cap["period"], req)
        spent = self.ledger.spent(acct, period)
        if spent + amt > float(cap["cap"]):
            r.append(f"BUDGET_EXCEEDED: {spent} already spent + {amt} requested > {cap['cap']} {cap['unit']} cap ({cap['period']})")
        req["_spend_account"], req["_spend_period"] = acct, period
        return r

    # -- outcomes -------------------------------------------------------------
    def _deny(self, req, reasons, escalate) -> Decision:
        self.ledger.append("DENIED", execution_key=req.get("execution_key"), action_type=req.get("action_type"),
                           approval_id=req.get("approval_id") or req.get("recurring_auth_id"), tool_name=req.get("tool_name"),
                           reasons=reasons, escalate_to=escalate)
        return Decision(False, reasons, escalate)

    def _allow(self, req, appr) -> Decision:
        now = self.now()
        human = str(req.get("tool_name", "")).startswith("human:")
        # A human work order lives as long as the approval; a tool ticket 30 minutes.
        exp = now + timedelta(days=30 if human else 0, minutes=0 if human else TICKET_TTL_MIN)
        if appr:
            aexp = parse_ts(appr.expires)
            if aexp and aexp < exp:
                exp = aexp
        t = {
            "ticket_id": "TKT-" + uuid.uuid4().hex[:12],
            "approval_id": req.get("approval_id") or req.get("recurring_auth_id"),
            "action_type": req["action_type"],
            "tool_name": req.get("tool_name"),
            "payload_sha256": payload_hash(req.get("tool_input", {})),
            "execution_key": req["execution_key"],
            "issued_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "expires_at": exp.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "spend_account": req.get("_spend_account"),
            "spend_period": req.get("_spend_period"),
            "spend_amount": float(req.get("spend", {}).get("amount", 0) or 0),
            "status": "ISSUED",
        }
        if t["tool_name"] and not t["tool_name"].startswith("human:"):
            with open(os.path.join(self.state_dir, "tickets", t["ticket_id"] + ".json"), "w") as f:
                json.dump(t, f, indent=1)
        self.ledger.append("ALLOWED", **{k: v for k, v in t.items() if k != "status"})
        return Decision(True, [], "", t)

    # -- human-executed actions -----------------------------------------------
    def record_human_execution(self, ticket: dict, result: str, evidence: str, executor: str = "Scott"):
        """For tools named human:* (Seller Central, cPanel). The ticket is the
        work order; the person executes and the dispatcher records the outcome."""
        st = self.ledger.key_state(ticket["execution_key"])
        if st in ("STARTED", "SUCCEEDED"):
            raise ValueError(f"DUPLICATE: {ticket['execution_key']} is already {st}")
        if parse_ts(ticket.get("expires_at")) and self.now() > parse_ts(ticket["expires_at"]):
            raise ValueError("EXPIRED: work order expired before execution was recorded")
        self.ledger.append("STARTED", execution_key=ticket["execution_key"], tool_name=ticket["tool_name"],
                           payload_sha256=ticket["payload_sha256"], approval_id=ticket["approval_id"], executor=executor,
                           spend_account=ticket.get("spend_account"), spend_period=ticket.get("spend_period"),
                           spend_amount=ticket.get("spend_amount", 0))
        self.ledger.append("SUCCEEDED" if result == "SUCCEEDED" else "FAILED", execution_key=ticket["execution_key"],
                           tool_name=ticket["tool_name"], evidence=evidence, executor=executor)
