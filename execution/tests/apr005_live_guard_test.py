import json, os, sys, tempfile, copy
from datetime import datetime, timezone
sys.path.insert(0, "/home/user/ioneagle-agency")
from execution.guard.guard import Guard, load_approvals, Approval, payload_hash
from execution.guard.ledger import Ledger
from execution.guard import executors as ex

L = "/mnt/project-files/ioneagle-agency/layer3/L3T-001/"
IG, FB = "6b1d99605ead0a865dadefe9", "6b1d99a35ead0a865dadf620"
live = json.load(open(sys.argv[1]))
posts = {e["node"]["channelId"]: e["node"] for e in live["edges"] if e["node"]["status"] == "scheduled"}
row = ["APR-005", "Schedule one organic post per channel via Buffer create_post (customScheduled)",
       f"Instagram @ioneaglegolf (Buffer channel {IG}); Facebook page IonEagle Golf ({FB}); Buffer org 6b1d9861001f8c5ec54925c6",
       "AST-016 v1 + AST-013 v5", "CMO via Operations (L3T-001)", "Scott", "0", "2026-12-12",
       "2026-12-15T18:30:00-07:00 (if not approved by then, this approval is void)", "Approved", "(see register)", "",
       "social.schedule_post", "2026-12-12T23:57:27Z",
       "67db43e46c8719aae4e5e0a91f30e3d171e26aa3905af7c5cfb3c32c26ca627b; f33b8d2fa244f833d45d83e18f583e4313c2db852007c5b7afadf168c7cef5dc; 81edb6482d7cb3723abf82c7771f5cca84fec6e0737035d322d70aa799a9e00a",
       "L3T-001:IG:AST-016v1; L3T-001:FB:AST-016v1", "TSK-007 Add. E PASS", "owner:project-thread 2026-12-12T23:57:27Z \"I'll approve this one as is.\""]
snap = {"values": [Approval.COLUMNS, row]}
pm = {"SP-BEG": {"asin": "B0GVPXQ467", "color": "green", "thickness_mm": "5", "status": "Approved"}}
con = {"CON-017": {"credential_status": "valid", "availability": "available"}}

def req(ch, chan):
    p = posts[chan]
    ti = {"channelId": chan, "text": p["text"], "schedulingType": "customScheduled", "dueAt": p["dueAt"], "assets": [{"id": a["id"]} for a in p["assets"]]}
    return {"action_type": "social.schedule_post", "origin": "agency_workflow", "tool_name": "mcp__Buffer__create_post", "tool_input": ti,
            "target": {"channel_id": chan}, "approval_id": "APR-005", "execution_key": f"L3T-001:{ch}:AST-016v1",
            "content": [{"path": L + "render/AST-016_v1_reel.mp4"}, {"path": L + "copywriter/AST-013_v5_caption.md", "payload_field_verbatim": "text"}],
            "compliance_review": {"id": "TSK-007", "result": "PASS"},
            "product_facts": [{"product_id": "SP-BEG", "asin": "B0GVPXQ467", "color": "green"}], "connector_id": "CON-017", "spend": {"amount": 0}}

out = {}
# T1: replay at the original execution time on a clean ledger -> should be ALLOWED (approved action passes)
with tempfile.TemporaryDirectory() as t:
    g = Guard(Ledger(t + "/l.jsonl"), t, product_master=pm, connectors=con, now=datetime(2026, 12, 13, 0, 0, 10, tzinfo=timezone.utc))
    for ch, chan in (("IG", IG), ("FB", FB)):
        d = g.authorize(req(ch, chan), load_approvals(snap)); out[f"T1_replay_{ch}"] = d.to_dict() if not d.allowed else "ALLOWED"
    # T1b: same with cover attached as content -> cover on disk changed since approval
    r = req("IG", IG); r["execution_key"] = "L3T-001:IG:AST-016v1"; r["content"].append({"path": L + "render/AST-016_v1_cover.jpg"})
    g2 = Guard(Ledger(t + "/l2.jsonl"), t, product_master=pm, connectors=con, now=datetime(2026, 12, 13, 0, 0, 10, tzinfo=timezone.utc))
    out["T1b_cover_changed"] = g2.authorize(r, load_approvals(snap)).reasons
# T2: real state ledger: import the two real executions, then try to create again now
sd = "/mnt/project-files/ioneagle-agency/execution/state"
led = Ledger(sd + "/ledger.jsonl")
for ch, chan in (("IG", IG), ("FB", FB)):
    k = f"L3T-001:{ch}:AST-016v1"
    if led.key_state(k) is None:
        led.append("IMPORTED_EXECUTION", execution_key=k, tool_name="mcp__Buffer__create_post", payload_sha256=payload_hash(req(ch, chan)["tool_input"]),
                   approval_id="APR-005", evidence=f"Buffer post {posts[chan]['id']} created {posts[chan]['createdAt']} status {posts[chan]['status']} dueAt {posts[chan]['dueAt']} (WORKFLOW_LOG RUN-065/066)")
g = Guard(led, sd, product_master=pm, connectors=con)
for ch, chan in (("IG", IG), ("FB", FB)):
    r = req(ch, chan); r["live_duplicates"] = ex.find_duplicates(live["edges"], chan, r["tool_input"]["text"])
    out[f"T2_duplicate_{ch}"] = g.authorize(r, load_approvals(snap)).reasons
# T3: a second post with a new key under the same approval -> key not approved
r = req("IG", IG); r["execution_key"] = "L3T-001:IG:AST-016v1-again"
out["T3_new_key"] = g.authorize(r, load_approvals(snap)).reasons
out["ledger"] = led.verify()
print(json.dumps(out, indent=1))
