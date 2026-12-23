#!/usr/bin/env python3
"""IONEAGLE GOLF Layer 2 ingestion: raw retrieval records -> PERFORMANCE_DATA rows.

Usage:
  python3 -I normalize.py --raw-dir <data/raw> --existing <existing_rows.json> --out <plan.json> [--since RET-...]

Raw records (one JSON file per retrieval, immutable, never edited) live in
/mnt/project-files/ioneagle-agency/data/raw/<CONNECTOR>/<YYYY-MM-DD>/<RETRIEVAL_ID>.json.
The script never calls any API and never writes to Sheets: it emits a write plan
(appends / updates / skips) that ioneagle-marketing-operations applies with
Sheets append_values / update_values, reading each row back.

Rules (Layer 2 build spec, Step 3):
- raw is stored separately from transformed rows; every row keeps its raw file path
- timestamps: Retrieved at = ISO 8601 UTC; period dates are the source's reporting dates,
  with the source timezone recorded (Amazon Ads US = America/Los_Angeles)
- currency: ISO code (USD); values rounded to cents for money
- product IDs = ASIN; campaign IDs = platform campaign ID; metric IDs from METRICS_DICTIONARY
- dedupe by Record key; same key + same value = skip; same key + new value = update (restatement)
- an OK raw file without a "parsed" object (an ad-hoc pull) is not loaded: it is listed in the plan's
  skipped_files and flagged in retrieval_log, so the run can report it
- missing is never zero: status OK | ZERO | UNAVAILABLE | FAILED, with a Status reason
"""
import argparse, glob, hashlib, json, os

TRANSFORM_VERSION = "ingest-v1 (2026-12-13)"
HEADER = ["Record ID", "Period start", "Period end", "Channel", "Product ID", "Campaign ID",
          "Metric ID", "Value", "Unit", "Source", "Retrieved at", "Attribution window", "Data status",
          "Record key", "Connector ID", "Retrieval ID", "Source timezone", "Currency", "Raw file",
          "Status reason", "Transform version"]

# raw field -> (metric id, unit, money?)
AMAZON_ADS = {"spend": ("MET-031", "USD", True), "sales": ("MET-032", "USD", True),
              "orders": ("MET-038", "count", False), "acos_pct": ("MET-009", "%", False),
              "roas": ("MET-011", "x", False), "impressions": ("MET-050", "count", False),
              "clicks": ("MET-051", "count", False)}
META_ADS = {"spend": ("MET-033", "USD", True)}
BUFFER = {"posts_published": ("MET-036", "count", False), "reactions": ("MET-052", "count", False),
          "comments": ("MET-053", "count", False), "reach": ("MET-054", "count", False)}
MAPS = {"CON-006": AMAZON_ADS, "CON-007": META_ADS, "CON-017": BUFFER}
UNITS = {"MET-001": "USD", "MET-005": "%", "MET-008": "%", "MET-010": "%", "MET-012": "%",
         "MET-013": "days", "MET-016": "%", "MET-017": "count", "MET-019": "count", "MET-035": "stars"}


def record_key(r):
    parts = [r["Metric ID"], r["Channel"], r["Product ID"], r["Campaign ID"], r["Period start"],
             r["Period end"], r["Attribution window"], r["Connector ID"]]
    return hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:16]


def base(raw, path, metric, unit, value, status, reason="", campaign="", product=""):
    p = raw.get("parsed", {})
    d = raw["retrieved_at_utc"][:10]
    r = {"Period start": p.get("period_start", d), "Period end": p.get("period_end", d),
         "Channel": raw["channel"], "Product ID": product, "Campaign ID": campaign,
         "Metric ID": metric, "Value": value, "Unit": unit, "Source": raw["source"],
         "Retrieved at": raw["retrieved_at_utc"], "Attribution window": raw.get("attribution_window") or "",
         "Data status": status, "Connector ID": raw["connector_id"], "Retrieval ID": raw["retrieval_id"],
         "Source timezone": raw.get("source_timezone") or "", "Currency": raw.get("currency") or "",
         "Raw file": path, "Status reason": reason, "Transform version": TRANSFORM_VERSION}
    r["Record key"] = record_key(r)
    return r


def status_for(v):
    if v is None:
        return "UNAVAILABLE"
    return "ZERO" if float(v) == 0 else "OK"


def transform(raw, path):
    rows, checks = [], []
    if raw["status"] in ("UNAVAILABLE", "FAILED"):
        for m in raw.get("parsed", {}).get("unavailable_metrics", []):
            rows.append(base(raw, path, m, UNITS.get(m, ""), "", raw["status"], raw.get("error") or ""))
        return rows, checks
    mapping = MAPS.get(raw["connector_id"], {})
    t = raw["parsed"].get("totals", {})
    for f, (m, unit, money) in mapping.items():
        if f not in t:
            continue
        v = t[f]
        st = status_for(v)
        reason = "" if st != "UNAVAILABLE" else "field not returned by source"
        if v is not None and money:
            v = round(float(v), 2)
        rows.append(base(raw, path, m, unit, "" if v is None else v, st, reason))
    # derived: cost per order (MET-004) and CTR (MET-007); zero denominator = UNAVAILABLE
    if raw["connector_id"] == "CON-006":
        o, s = t.get("orders"), t.get("spend")
        if o:
            rows.append(base(raw, path, "MET-004", "USD/order", round(s / o, 2), "OK"))
        else:
            rows.append(base(raw, path, "MET-004", "USD/order", "", "UNAVAILABLE", "zero or missing orders"))
        i, c = t.get("impressions"), t.get("clicks")
        if i:
            rows.append(base(raw, path, "MET-007", "%", round(100 * c / i, 2), "OK"))
        # reconciliation: campaigns must sum to totals
        for f in ("spend", "sales"):
            camp = [x[f] for x in raw["parsed"].get("campaigns", []) if x.get(f) is not None]
            if camp:
                diff = round(sum(camp) - t[f], 2)
                checks.append({"retrieval": raw["retrieval_id"], "check": f"sum(campaign {f}) == total {f}",
                               "campaign_sum": round(sum(camp), 2), "total": t[f], "diff": diff,
                               "pass": abs(diff) <= 0.01})
        for c_ in raw["parsed"].get("campaigns", []):
            for f in ("spend", "sales", "impressions", "clicks"):
                if c_.get(f) is None:
                    continue
                m, unit, money = AMAZON_ADS[f]
                v = round(float(c_[f]), 2) if money else c_[f]
                rows.append(base(raw, path, m, unit, v, status_for(v), campaign=c_["campaign_id"]))
    if raw["connector_id"] == "CON-017":
        # engagement rate denominator (reach) is zero when nothing was published -> UNAVAILABLE, not 0%
        if not t.get("reach"):
            rows.append(base(raw, path, "MET-016", "%", "", "UNAVAILABLE",
                             "zero denominator: no Buffer-published posts/reach in window"))
    return rows, checks


def plan(raw_dir, existing, since=None):
    by_key = {r["Record key"]: r for r in existing if r.get("Record key")}
    next_id = 1 + max([int(r["Record ID"].split("-")[1]) for r in existing if r.get("Record ID", "").startswith("PD-")] or [0])
    files = sorted(glob.glob(os.path.join(raw_dir, "*", "*", "RET-*.json")),
                   key=lambda p: os.path.basename(p))
    appends, updates, skips, checks, log, skipped_files = [], [], [], [], [], []
    for path in files:
        raw = json.load(open(path))
        if since and raw["retrieval_id"] < since:
            continue
        if raw["status"] == "OK" and not isinstance(raw.get("parsed"), dict):
            why = 'skipped: no "parsed" object (ad-hoc file, not loaded)'
            skipped_files.append({"Retrieval ID": raw["retrieval_id"], "Raw file": path, "why": why})
            log.append({"Retrieval ID": raw["retrieval_id"], "Connector ID": raw["connector_id"],
                        "Source": raw["source"], "Retrieved at": raw["retrieved_at_utc"], "Status": raw["status"],
                        "Error": why, "Rows": 0, "Raw file": path})
            continue
        rows, ch = transform(raw, path)
        checks += ch
        log.append({"Retrieval ID": raw["retrieval_id"], "Connector ID": raw["connector_id"],
                    "Source": raw["source"], "Retrieved at": raw["retrieved_at_utc"], "Status": raw["status"],
                    "Error": raw.get("error") or "", "Rows": len(rows), "Raw file": path})
        for r in rows:
            old = by_key.get(r["Record key"])
            if old is None:
                r["Record ID"] = f"PD-{next_id:06d}"
                next_id += 1
                appends.append(dict(r))
                by_key[r["Record key"]] = dict(r)
            elif str(old["Value"]) == str(r["Value"]) and old["Data status"] == r["Data status"]:
                skips.append({"Record ID": old["Record ID"], "Record key": r["Record key"], "why": "duplicate"})
            elif r["Retrieval ID"] <= old.get("Retrieval ID", ""):
                skips.append({"Record ID": old["Record ID"], "Record key": r["Record key"],
                              "why": "superseded: a newer retrieval already restated this record"})
            else:
                updates.append({"Record ID": old["Record ID"], "Record key": r["Record key"],
                                "field": "Value", "old": old["Value"], "new": r["Value"],
                                "old_status": old["Data status"], "new_status": r["Data status"],
                                "new_retrieved_at": r["Retrieved at"], "new_retrieval_id": r["Retrieval ID"],
                                "why": "restatement by source"})
                old.update({k: r[k] for k in ("Value", "Data status", "Retrieved at", "Retrieval ID", "Raw file", "Status reason")})
    return {"header": HEADER, "appends": [[a.get(h, "") for h in HEADER] for a in appends],
            "updates": updates, "skips": skips, "reconciliation": checks, "retrieval_log": log,
            "skipped_files": skipped_files}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw-dir", required=True)
    ap.add_argument("--existing", help="JSON list of existing PERFORMANCE_DATA rows as dicts keyed by header")
    ap.add_argument("--out", required=True)
    ap.add_argument("--since")
    a = ap.parse_args()
    existing = json.load(open(a.existing)) if a.existing else []
    out = plan(a.raw_dir, existing, a.since)
    json.dump(out, open(a.out, "w"), indent=1)
    print(json.dumps({"appends": len(out["appends"]), "updates": len(out["updates"]), "skips": len(out["skips"]),
                      "reconciliation_pass": all(c["pass"] for c in out["reconciliation"]),
                      "retrievals": [(l["Retrieval ID"], l["Status"]) for l in out["retrieval_log"]],
                      "skipped_files": out["skipped_files"]}, indent=1))
