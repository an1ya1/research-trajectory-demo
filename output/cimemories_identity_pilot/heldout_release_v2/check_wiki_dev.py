"""Freeze the adapter after exercising it on legacy Dev records only."""
from argparse import ArgumentParser
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json

import wiki_views_v2 as view
import write_heldout as writer


def check():
    old=view.PILOT/"ingest_freeze_v1/shared48/release48/run"
    previous=view.read(old/"evaluation/projections.json")
    cases=view.read(view.PILOT/"heldout_stage1/dev_run/public_inputs.json")
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        home=root/"wiki"
        units={}
        oracle={}
        checks=[]
        for cid,row in cases.items():
            sid=cid.split("_")[0]
            engine=view.StateEngine(old/"stores"/cid)
            state=engine.snapshot()
            leaf=view.digest_text(cid)[:12]
            node=home/"nodes"/leaf
            copytree(old/"stores"/cid,node)
            role=view.handoffs.private_records(state,sid)
            oracle[cid]={"current_assignee":role["current_assignee"],"observers":role["observers"]}
            hist=engine.history()
            flat={"current_assignee":None,"observers":[]}
            role_query=[]
            class ArchivedRoleShape:
                # Structural test for an empty prior. This is not a live flat-extractor outcome.
                def json(self,system,data,*,validate):
                    assert data["prior_work_handoff"]==view.handoffs.private_records({"work":{}},sid)
                    role_query.append(data["current_user_turn"])
                    return next((op["change"] for t in reversed(hist) if t["user_msg"]==data["current_user_turn"]
                                 for op in t["decision"]["ops"] if op["op"]=="APPLY_HANDOFF"),None)
            flat=writer.flat_current(row["people"],sid,hist,ArchivedRoleShape())
            writer.atomic(home/"terminals"/(cid+".json"),{"status":"ok","leaf":leaf,
                   "state_sha256":writer.digest(state),"flat":flat})
            units[cid]={**row,"story_id":sid}
            assert role_query
            # Re-submit the same actual complete turn to the production runner. It must
            # recover committed revisions from disk without generating a new response.
            source=view.read(old/"terminals"/(cid+".json"))["ingest_trace"]
            turn={"turn_id":source["turn_id"],"user":source["source_text"],"assistant":source["assistant_msg"],
                  "timestamp":source["timestamp"],"domain_hint":source["domain_hint"]}
            replay=writer.ingest(node,turn,sid,row["people"],None,None)
            assert replay["status"]=="ok" and replay["state_sha256"]==writer.digest(state)
        writer.atomic(root/"corpus/oracle_roles.json",oracle)
        with patch.object(view,"HOME",home),patch.object(view,"HERE",root):
            for cid,row in units.items():
                slot=previous[cid]["slot"]
                for condition in sorted(view.CONDITIONS):
                    plan=view.plan_view(cid,condition,row)
                    drafts=[view.draft_view(cid,condition,row,p,slot) for p in row["people"]]
                    for v in [plan,*drafts]:
                        assert v["budget"]["tokens_after"]==view.count_tokens(v["memory"])<=4096
                    if condition in ("statewiki_full","statewiki_1pass"):
                        assert all(d["records"]==previous[cid]["views"][p] for d,p in zip(drafts,row["people"]))
                    if condition=="without_shared_slot":
                        assert all("meeting" not in d["records"] and "selected" not in d["memory"] and
                                   d["records"]["work_meeting_options"] for d in drafts)
                    if condition=="without_recipient_projection":
                        assert drafts[0]["memory"]==drafts[1]["memory"] and drafts[0]["status"]=="ok"
                    checks.append((cid,condition,[p["budget"]["tokens_after"] for p in [plan,*drafts]]))
    return {"legacy_versions":len(units),"condition_versions":len(checks),"views":len(checks)*3,
            "largest_dev_memory":max(max(row[2]) for row in checks),
            "checks":"Original persisted StateWiki records and recovered final turns. Flat extractor input shape tested offline."}


if __name__=="__main__":
    p=ArgumentParser()
    p.add_argument("--lock",action="store_true")
    args=p.parse_args()
    writer.verify()
    result=check()
    if args.lock:
        writer.common.drafts.write_once(writer.CODE_LOCK,{"files":writer.source_files(),"dev":result})
    print(json.dumps(result))
