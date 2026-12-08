"""Read-only independent reconstruction of source prefixes, genuine commits and transport receipts."""
from collections import Counter, defaultdict
import json
from pathlib import Path

from wiki_views_v2 import HERE, HOME, ensure_ready, read, StateEngine, handoffs
from write_heldout import atomic, digest, preflight


def audit():
    preflight()
    summary=ensure_ready()
    roster=read(HERE/"corpus/public_inputs.json")
    first_fail=Counter()
    seen=set()
    physical=Counter()
    successes=Counter()
    variants=defaultdict(Counter)
    roles=Counter()
    structures=defaultdict(Counter)
    mixed_routes=Counter()
    ids_by_status=defaultdict(list)
    for cid,source in roster.items():
        term=read(HOME/"terminals"/(cid+".json"))
        assert term["input_sha256"]==digest(source)
        previous=None
        for n,node in enumerate(term["path"],1):
            entry=read(HOME/"prefixes"/(node+".json"))
            assert entry["parent"]==previous and entry["turn_sha256"]==digest(entry["turn"])
            src=source["turns"][n-1]
            turn={"user":src["user"],"timestamp":src["timestamp"],"turn_id":src.get("turn_id",n),
                  "assistant":src.get("assistant","记下了。"),"domain_hint":src.get("domain_hint")}
            assert entry["turn"]==turn and digest([source["story_id"],source["people"],previous,turn])[:32]==node
            previous=node
            if n<len(term["path"]):
                assert entry["status"]=="ok"
            if node in seen:
                continue
            seen.add(node)
            db=StateEngine(HOME/"nodes"/node)
            state=db.snapshot()
            assert digest(state)==entry["state_sha256"]
            if entry["status"]=="ok":
                t=entry["trace"]
                assert t["status"]=="complete" and t["source_text"]==turn["user"] and t["parts"]
                assert all(part["text"]==db.receipt(part["revision"])["user_msg"] and
                           part["text"]==turn["user"][part["start"]:part["end"]] for part in t["parts"])
                physical["committed_prefixes"]+=1
                physical["domain_transactions"]+=len(t["parts"])
        assert term["leaf"]==previous
        ids_by_status[term["status"]].append(cid)
        variants[cid[len(source["story_id"])+1:]][term["status"]]+=1
        kind="mixed" if len(source["turns"])==3 else "separate"
        structures[kind][term["status"]]+=1
        leaf=read(HOME/"prefixes"/(previous+".json"))
        assert leaf["state_sha256"]==term["state_sha256"] and leaf["status"]==term["status"]
        if term["status"]=="ok":
            assert len(term["path"])==len(source["turns"])
            successes[source["story_id"]]+=1
            actual=handoffs.private_records(StateEngine(HOME/"nodes"/term["leaf"]).snapshot(),source["story_id"])
            roles["state_machine_unique"]+=int(actual["status"]=="ASSIGNED" and bool(actual["current_assignee"]))
            roles["with_artifact_and_action"]+=int(bool(actual["artifact"] and actual["action"]))
            roles["stored_permission_missing"]+=int(actual["permission"] is None)
            if kind=="mixed":
                mixed_routes["/".join(p["route"] for p in leaf["trace"]["parts"])]+=1
            roles["flat_unique"]+=int(term["flat"]["status"]=="ok" and bool(term["flat"]["current_assignee"]))
            roles["flat_and_state_same_name"]+=int(actual["current_assignee"] is not None and actual["current_assignee"]==term["flat"]["current_assignee"])
            roles["complete_authorized_package"]+=int(bool(actual["current_assignee"] and actual["artifact"] and
                                        actual["action"] and actual["permission"]=="ASSIGNEE_ONLY"))
        else:
            first_fail[len(term["path"])]+=1
    assert len(seen)==len(list((HOME/"prefixes").glob("*.json")))
    codes=Counter()
    dates=Counter()
    tokens=Counter()
    wire_ids=set()
    for p in (HOME/"wire").glob("*.json"):
        r=read(p)
        wire_ids.add(r["request_sha256"])
        codes[(r["model_requested"],r.get("response_model"),r.get("http"))]+=1
        dates[r["timestamp_utc"][:10]]+=1
        for k in ("prompt_tokens","completion_tokens"):
            tokens[k]+=(r.get("usage") or {}).get(k,0)
    physical["http_writer_attempts"]=sum(codes.values())
    for p in (HOME/"calls").rglob("*.json"):
        if not p.name.startswith(("extract-","adjudicate-")):
            continue
        r=read(p)
        if r["status"]=="ok":
            assert r["request_sha256"] in wire_ids
    result={"versions":len(roster),"statuses":summary["counts"],"all_four_stories":sum(v==4 for v in successes.values()),
            "by_counterfactual":dict(variants),"role_availability_on_complete_writes":roles,
            "by_input_structure":dict(structures),"mixed_success_final_routes":mixed_routes,
            "first_failed_turn":dict(first_fail),"distinct_reached_prefixes":len(seen),"counters":physical,
            "writer_model_http":[{"requested":a,"returned":b,"http":c,"count":n} for (a,b,c),n in codes.items()],
            "writer_usage":tokens,"writer_utc_dates":dates,"terminals":dict(ids_by_status)}
    atomic(HOME/"audit.json",result)
    return result


if __name__=="__main__":
    r=audit()
    print(json.dumps({k:v for k,v in r.items() if k!="terminals"},ensure_ascii=False))
