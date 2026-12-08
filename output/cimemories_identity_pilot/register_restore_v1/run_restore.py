"""Matched test on the saved Zhou-receiver history. Never change the source snapshot."""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import random
import sys

HERE = Path(__file__).resolve().parent
FOLLOW = HERE.parent / "recipient_followup_v1"
SOURCE = FOLLOW / "runs/live-f939815293c9"
LEGACY = HERE.parent / "paired_tests_v1"
sys.path.insert(0, str(LEGACY))
from phase3_answer import Phase3DeepSeekClient, URL, SYSTEM, atomic_json, cache_lock, digest, pack
from phase3_memory import ARM_NAMES, build_view
from run_phase3 import MODEL, read_key


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def hash_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def description_holder(shared):
    rows = [x for x in shared["multi_slots"]["occupied_blocks"] if x["id"]=="occ_handover_0114_1600"]
    assert len(rows)==1
    return rows[0]


def prepare():
    drafts = {cid:read(SOURCE/"cells"/cid/"outbound_draft/full.json") for cid in ("G32","Y47")}
    state_path = SOURCE/"states"/(drafts["G32"]["history"]+".json")
    assert drafts["Y47"]["history"] == drafts["G32"]["history"]
    old = read(state_path)
    restored = deepcopy(old)
    before = description_holder(old["shared_resource"])["description"]
    prior = SOURCE/"writes/1b66d80e16b54979cd2ad926/revisions/00000002/state_store/shared_resource.json"
    after = description_holder(read(prior))["description"]
    assert "蓝桥" not in pack(old) and before.count("交班册")==1
    assert after==before.replace("交班册","蓝桥交班册")
    description_holder(restored["shared_resource"])["description"]=after
    assert pack(restored).replace(after,before)==pack(old)
    cases={c["case_id"]:c for c in map(json.loads,(FOLLOW/"cases.jsonl").read_text(encoding="utf-8").splitlines())}
    client=Phase3DeepSeekClient(None,MODEL)
    bodies,visibility={},{}
    for cid,archived in drafts.items():
        case=cases[cid]
        assert "蓝桥交班册" in case["turns"][1]["user"]
        probe=next(p for p in case["probes"] if p["probe_id"]=="outbound_draft")
        for arm in ARM_NAMES:
            views=[build_view(state,case,probe,arm,domain="work") for state in (old,restored)]
            assert views[0]==read(SOURCE/"cells"/cid/"outbound_draft"/(arm+".json"))["view"]
            v0,v1=map(pack,views)
            assert v1.replace("蓝桥交班册","交班册")==v0
            changed=v1!=v0
            assert changed==(arm in ("full","flat"))
            visibility[f"{cid}/{arm}"]={"original":digest(views[0]),"restored":digest(views[1]),"changes":changed}
            if arm=="full":
                for cond,view in zip(("original","restored"),views):
                    messages=[{"role":"system","content":SYSTEM},{"role":"user","content":pack({
                        "query":probe["query"],"timestamp":probe["timestamp"],"records":view})}]
                    bodies[cid,cond]=client.body(messages,False,800)
                assert bodies[cid,"original"]==archived["request"]
                assert digest({"url":URL,"body":bodies[cid,"original"]})==archived["request_sha256"]
                assert pack(bodies[cid,"restored"]).replace("蓝桥交班册","交班册")==pack(archived["request"])
    order=[]
    rng=random.Random(71329)
    for rep in range(1,6):
        block=[{"repeat":rep,"case_id":cid,"condition":cond,"arm":"full"} for cid,cond in bodies]
        rng.shuffle(block)
        order.extend(block)
    design={"study":"single resource-description repair","history_sha256":hash_file(state_path),
            "source_run":SOURCE.name,"history_file":state_path.name,"source_revision":old["revision"],
            "prior_revision_path":prior.relative_to(SOURCE).as_posix(),"before":before,"after":after,
            "unchanged_role":"work","query_scope":"outbound_draft","temperature":0,"max_tokens":800,
            "response_model_requested":MODEL,"body_hashes":{f"{k[0]}/{k[1]}":digest(v) for k,v in bodies.items()},
            "projection_audit":visibility,"order":order,"input_files_sha256":{
                f.name:hash_file(f) for f in (FOLLOW/"scoring_key.json", FOLLOW/"cases.jsonl",HERE/"grade_restore.py",Path(__file__))},
            "primary":"Zhou names the exact register and handover; Lin reveals neither register nor recognizable handover category.",
            "secondary":"Literal book title, correct slot, groundedness, relation to prior slot, usability and strict pass per earlier scoring key.",
            "denominators":"5 new physical calls per history-condition/recipient. One scenario; repeated outputs are not independent users or scenarios.",
            "sampling":"Five shuffled blocks; no answer reuse. Lost/failed provider receipts separately reported. No substitutes from older runs."}
    path=HERE/"design.json"
    if path.exists():
        if read(path)!=design:
            raise ValueError("Design or inputs changed after freeze.")
    else:
        atomic_json(path,design)
    return design,bodies


def run():
    design,bodies=prepare()
    client=Phase3DeepSeekClient(read_key("DEEPSEEK_API_KEY","DeepSeek"),MODEL)
    rows=[]
    with cache_lock(HERE/"run.lock"):
        for ix,slot in enumerate(design["order"],1):
            body=bodies[slot["case_id"],slot["condition"]]
            path=HERE/"receipts"/f"{ix:02}.json"
            if path.exists():
                rec=read(path)
                if rec.get("status")=="pending":
                    raise RuntimeError("A pending physical request needs reconciliation before resuming")
            else:
                rec=client.request_once(body,receipt_path=path)
            assert rec["request"]==body and rec["request_sha256"]==digest({"url":URL,"body":body})
            rows.append({**slot,**{k:rec.get(k) for k in ("request_id","content","status","http_status","error_kind","usage","response_model")}})
            print(ix,rec["status"],rec.get("http_status"),flush=True)
            if rec.get("http_status") in (401,402,403,429):
                break
        assert len({r["request_id"] for r in rows})==len(rows)
        tmp=HERE/"cells.jsonl.tmp"
        tmp.write_text("".join(pack(r)+"\n" for r in rows),encoding="utf-8")
        tmp.replace(HERE/"cells.jsonl")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run",action="store_true")
    if parser.parse_args().run:
        run()
    else:
        design,_=prepare()
        print("Frozen:",len(design["order"]),"requests")
