"""Deterministic helpers the dispatcher runs around an external action.

website: link check against PRODUCT_MASTER, backup -> deploy -> verify -> auto
rollback on a failed verification, explicit rollback. Works on any directory
that mirrors the site (a staging copy in tests; the SFTP target once Scott
enables it; for cPanel deploys Scott edits and the dispatcher verifies live).

social: duplicate detection against live Buffer posts and live verification
of a published post.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
from datetime import datetime, timezone

AMZ_RE = re.compile(r'<a\b[^>]*href="https://www\.amazon\.com/dp/([A-Z0-9]{10})[^"]*"[^>]*>(.*?)</a>', re.S)


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


# ------------------------------------------------------------------ website
def amazon_links(html: str) -> list[tuple[str, str]]:
    return [(asin, re.sub(r"<[^>]+>", "", label).strip()) for asin, label in AMZ_RE.findall(html)]


def link_check(html: str, product_master: dict, label_rules: dict[str, str]) -> list[str]:
    """Every Amazon link must point to an ASIN in PRODUCT_MASTER (or an allowed
    parent ASIN), and labelled links must point to the product the label names.
    label_rules maps a label substring to the product_id it must route to."""
    problems = []
    asin_to_pid = {v["asin"]: k for k, v in product_master.items() if v.get("asin")}
    allowed_parents = set(product_master.get("_allowed_parent_asins", {}).get("asins", []))
    for asin, label in amazon_links(html):
        pid = asin_to_pid.get(asin)
        if not pid and asin not in allowed_parents:
            problems.append(f"UNKNOWN_ASIN: '{label}' -> {asin} is not in PRODUCT_MASTER")
        for frag, want in label_rules.items():
            if frag.lower() in label.lower() and pid != want:
                problems.append(f"WRONG_VARIANT: '{label}' -> {asin} ({pid or 'parent/unknown'}), expected {want}")
    return problems


def deploy(site_root: str, rel_path: str, new_bytes: bytes, backup_dir: str, expected_before: str | None,
           verify) -> dict:
    """Backup, write, verify; roll back automatically if verify() returns problems."""
    target = os.path.join(site_root, rel_path)
    with open(target, "rb") as f:
        before = f.read()
    if expected_before and sha(before) != expected_before:
        return {"status": "ABORTED", "reason": f"STALE_BASE: live file is {sha(before)[:16]}, package was built on {expected_before[:16]}"}
    os.makedirs(backup_dir, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup = os.path.join(backup_dir, f"{os.path.basename(rel_path)}.{stamp}.bak")
    with open(backup, "wb") as f:
        f.write(before)
    with open(target, "wb") as f:
        f.write(new_bytes)
    with open(target, "rb") as f:
        live = f.read()
    problems = [] if sha(live) == sha(new_bytes) else ["WRITE_MISMATCH"]
    problems += verify(live.decode("utf-8", "replace"))
    if problems:
        rb = rollback(site_root, rel_path, backup)
        return {"status": "ROLLED_BACK", "problems": problems, "rollback": rb, "backup": backup}
    return {"status": "DEPLOYED", "before_sha256": sha(before), "after_sha256": sha(live), "backup": backup,
            "backup_sha256": sha(before)}


def rollback(site_root: str, rel_path: str, backup_path: str) -> dict:
    target = os.path.join(site_root, rel_path)
    with open(backup_path, "rb") as f:
        b = f.read()
    shutil.copyfile(backup_path, target)
    with open(target, "rb") as f:
        restored = f.read()
    return {"status": "RESTORED" if sha(restored) == sha(b) else "RESTORE_FAILED", "sha256": sha(restored)}


# ------------------------------------------------------------------ social
def find_duplicates(posts: list[dict], channel_id: str, text: str, due_at: str | None = None) -> list[str]:
    """Posts on the same channel with the same text that are scheduled, sending
    or sent count as duplicates, whatever their time."""
    norm = lambda s: re.sub(r"\s+", " ", (s or "")).strip()
    out = []
    for p in posts:
        n = p.get("node", p)
        if n.get("channelId") == channel_id and n.get("status") in ("scheduled", "sending", "sent") and norm(n.get("text")) == norm(text):
            out.append(n["id"])
    return out


def verify_live(post: dict, expected_text: str, expected_asset: str | None = None) -> list[str]:
    n = post.get("node", post)
    problems = []
    if n.get("status") != "sent":
        problems.append(f"NOT_SENT: status '{n.get('status')}'")
    if not n.get("sentAt"):
        problems.append("NO_SENT_AT")
    if n.get("error"):
        problems.append(f"PLATFORM_ERROR: {n['error']}")
    if re.sub(r"\s+", " ", n.get("text") or "").strip() != re.sub(r"\s+", " ", expected_text).strip():
        problems.append("TEXT_CHANGED: live text differs from the approved text")
    if expected_asset and expected_asset not in [a.get("id") for a in n.get("assets", [])]:
        problems.append("ASSET_CHANGED")
    return problems
