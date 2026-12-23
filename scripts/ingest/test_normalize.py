"""Self-test: python3 -I scripts/ingest/test_normalize.py (no network, temp files only)."""
import json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import normalize as n

def raw(rid, conn, status="OK", totals=None, campaigns=None, unavailable=None, ts="2026-12-13T00:00:00Z"):
    return {"retrieval_id": rid, "connector_id": conn, "channel": "X", "source": "test", "retrieved_at_utc": ts,
            "status": status, "error": None if status == "OK" else "blocked", "currency": "USD",
            "attribution_window": "7d", "parsed": {"period_start": "2026-12-01", "period_end": "2026-12-07",
            "totals": totals or {}, "campaigns": campaigns or [], "unavailable_metrics": unavailable or []}}

with tempfile.TemporaryDirectory() as d:
    def put(r):
        os.makedirs(f"{d}/{r['connector_id']}/x", exist_ok=True)
        json.dump(r, open(f"{d}/{r['connector_id']}/x/{r['retrieval_id']}.json", "w"))
    put(raw("RET-1", "CON-006", totals={"spend": 10, "sales": 0, "orders": 0, "impressions": 100, "clicks": 5},
            campaigns=[{"campaign_id": "A", "spend": 6, "sales": 0}, {"campaign_id": "B", "spend": 4, "sales": 0}]))
    put(raw("RET-2", "CON-006", totals={"spend": 10, "sales": 0, "orders": 0, "impressions": 90, "clicks": 5}))
    put(raw("RET-3", "CON-005", status="UNAVAILABLE", unavailable=["MET-001"]))
    adhoc = raw("RET-4", "CON-006")
    del adhoc["parsed"]
    put(adhoc)
    p = n.plan(d, [])
    assert [s["Retrieval ID"] for s in p["skipped_files"]] == ["RET-4"], "a file without parsed is skipped, not a crash"
    assert [(l["Rows"], l["Error"][:7]) for l in p["retrieval_log"] if l["Retrieval ID"] == "RET-4"] == [(0, "skipped")]
    H = p["header"]; rows = [dict(zip(H, r)) for r in p["appends"]]
    get = lambda m, c="": [r for r in rows if r["Metric ID"] == m and r["Campaign ID"] == c]
    assert get("MET-032")[0]["Data status"] == "ZERO", "zero sales must be ZERO, not missing"
    assert get("MET-004")[0]["Data status"] == "UNAVAILABLE", "zero denominator must be UNAVAILABLE"
    assert get("MET-001")[0]["Data status"] == "UNAVAILABLE" and get("MET-001")[0]["Value"] == ""
    assert get("MET-050")[0]["Value"] == 100, "append keeps the first retrieval's value"
    assert sorted(u["new"] for u in p["updates"]) == [5.56, 90], "restatements (impressions and derived CTR) become updates"
    assert len(p["skips"]) >= 4, "identical re-pull values are deduplicated"
    assert all(c["pass"] for c in p["reconciliation"])
    # second run against what was written: nothing new
    existing = rows
    for u in p["updates"]:
        for r in existing:
            if r["Record ID"] == u["Record ID"]:
                r["Value"] = u["new"]; r["Retrieval ID"] = u["new_retrieval_id"]
    p2 = n.plan(d, existing)
    assert not p2["appends"] and not p2["updates"], "re-running is idempotent"
print("normalize self-test: PASS")
