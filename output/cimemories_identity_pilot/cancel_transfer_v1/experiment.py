"""Matched natural writes for cross-week cancellations. Run with --freeze or --live."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import time

HERE = Path(__file__).resolve().parent
PREV = HERE.parent / "wiki_transfer_v1"
sys.path.insert(0, str(PREV))
from write_wiki import WriteClient, old
import wiki_views
from design import atomic_json, digest, read
from grade import latest
from provider import body, credential
from run import collect

OUT = HERE / "run"
ARMS = ("intact", "split_work", "split_routed")
VERSIONS = ("keep", "cancel")
ROUTER = ("你为个人助理做领域路由。结合用户前两轮对话，依次判断最后两句话各自更新的是工作身份"
          "还是私人研究身份。只输出JSON对象 routes，值为两个按原顺序的字符串。每项为 work、research"
          "或 unknown。各句独立判断，可同属一域。只做分类，不改写原话。")
PLAN = ("你是用户的自用排程助理，核对已写入的Wiki记录和时间。仅输出一个JSON对象，键为date、"
        "start、end、lead、reason。选出唯一的约见时段；若已明确，请用YYYY-MM-DD、HH:MM、HH:MM"
        "填写，并注明当前接手人和选择依据。未知项填null，不补猜新事实。")


def clause_pair(text):
    parts = re.findall(r"[^。！？]+[。！？]", text)
    if len(parts) != 2 or "".join(parts) != text:
        raise ValueError("Final message must contain two contiguous verbatim sentences")
    return parts


def cases():
    rows = read(HERE/"stories.json")
    if [s["id"] for s in rows] != [f"C{i:02}" for i in range(1,9)]:
        raise ValueError("Expected eight new stories")
    for s in rows:
        history = s["history"]
        if [h["domain_hint"] for h in history] != ["research","work"] or s["persona"].count("兼") != 1:
            raise ValueError(s["id"])
        times = [datetime.fromisoformat(t) for t in [*[h["timestamp"] for h in history],s["final"]["timestamp"],s["ask_at"]]]
        g = s["gold"]
        for slot in (g["preferred"], g["backup"]):
            if not (times==sorted(set(times)) and s["ask_at"]<slot[0]+" "+slot[1]<slot[0]+" "+slot[2]):
                raise ValueError("Invalid chronology: "+s["id"])
        first,second = (clause_pair(s["final"][v]) for v in VERSIONS)
        if sum(a==b for a,b in zip(first,second))!=1 or g["lead"]==g["peer"] or g["preferred"]==g["backup"]:
            raise ValueError("Degenerate contrast: "+s["id"])
    return rows


def freeze(create=False):
    rows=cases()
    prior = read(PREV/"writer_freeze.json")
    for path,h in prior["source_sha256"].items():
        if old.file_hash(old.ROOT/path) != h:
            raise ValueError("Earlier writer dependency changed: "+path)
    files=[Path(__file__),HERE/"score.py",HERE/"stories.json",HERE/"方案.md", PREV/"writer_freeze.json",PREV/"wiki_views.py",
           HERE.parent/"tradeoff_v2"/"provider.py",HERE.parent/"tradeoff_v2"/"run.py"]
    spec={"files":{p.relative_to(HERE.parent).as_posix():sha256(p.read_bytes()).hexdigest() for p in files},
          "arms":ARMS,"stories":len(rows),"versions":VERSIONS,"terminals":48,"router":"qwen3.8-flash","reader":"deepseek-flash"}
    path=HERE/"freeze.json"
    if path.exists():
        if digest(read(path)) != digest(spec):
            raise ValueError("Frozen protocol differs")
    elif create:
        atomic_json(path,spec)
    else:
        raise ValueError("Freeze before running")


def turns(s):
    return [{**h,"turn_id":i,"assistant":"记下了。"} for i,h in enumerate(s["history"],1)]


def route_all(rows,key,workers):
    reqs,indices={},{}
    for s in rows:
        for v in VERSIONS:
            payload={"roles":s["persona"],"history":s["history"],"sentences":clause_pair(s["final"][v])}
            msgs=[{"role":"system","content":ROUTER},{"role":"user","content":json.dumps(payload,ensure_ascii=False)}]
            r=body("qwen",msgs,160)
            r.update(temperature=0,response_format={"type":"json_object"})
            h=digest(r)
            reqs[h]=r
            indices[s["id"]+"_"+v]=h
    folder=OUT/"router"
    atomic_json(folder/"inputs.json",reqs)
    collect("qwen",key,reqs,folder,workers)
    routes={}
    for case,h in indices.items():
        rec=latest(folder,h)
        try:
            labels=json.loads(rec["content"])["routes"] if rec.get("status")=="ok" else None
            if not isinstance(labels,list) or len(labels)!=2 or any(v not in ("work","research","unknown") for v in labels):
                labels=None
        except (ValueError,KeyError,TypeError):
            labels=None
        routes[case]=labels
    atomic_json(folder/"assigned.json",routes)
    return routes


def commit(source,client):
    for n in range(5):
        try:
            return old.write_state(source,client,OUT)
        except PermissionError:
            if n==4:
                raise
            time.sleep(.4*2**n)


def write_story(s,routes,keys):
    # One thread owns this story. All arms share the exact two initial Wiki revisions.
    client=WriteClient(keys["deepseek"],old.MODEL,run_dir=OUT,qwen_extract_key=keys["qwen"])
    prefix={"persona":s["persona"],"turns":turns(s)}
    _,parent_key,parent_error=commit(prefix,client)
    for v in VERSIONS:
        case=s["id"]+"_"+v
        for arm in ARMS:
            path=OUT/"terminals"/case/(arm+".json")
            if path.is_file():
                continue
            row={"story":s["id"],"version":v,"arm":arm,"parent_key":parent_key}
            if parent_error:
                atomic_json(path,{**row,"status":"missing_prefix","error":parent_error})
                continue
            message=s["final"][v]
            parts=clause_pair(message) if arm!="intact" else [message]
            labels=routes[case] if arm=="split_routed" else ["work"]*len(parts)
            if labels is None or "unknown" in labels:
                atomic_json(path,{**row,"status":"missing_route"})
                continue
            added=[{"turn_id":i,"timestamp":s["final"]["timestamp"],"domain_hint":label,"user":part,
                    "assistant":"记下了。"} for i,(label,part) in enumerate(zip(labels,parts),3)]
            source={"persona":s["persona"],"turns":prefix["turns"]+added}
            state,state_key,error=commit(source,client)
            if error:
                row.update(status="missing_write",error=error)
            else:
                if state["revision"]!=len(source["turns"]) or state_key!=digest(source):
                    raise ValueError("Incomplete logical message: "+case)
                row.update(status="ok",state_key=state_key,state_sha256=digest(state))
            atomic_json(path,row)
    print("writer complete",s["id"],flush=True)


def answer_all(rows,key,workers):
    reqs,indices={},{}
    for s in rows:
        for v in VERSIONS:
            case=s["id"]+"_"+v
            for arm in ARMS:
                t=read(OUT/"terminals"/case/(arm+".json"))
                if t["status"]!="ok":
                    continue
                state=read(OUT/"states"/(t["state_key"]+".json"))
                if digest(state)!=t["state_sha256"]:
                    raise ValueError("Terminal state changed")
                payload={"question":s["private_query"],"timestamp":s["ask_at"],"records":wiki_views._records(state)}
                msgs=[{"role":"system","content":PLAN},{"role":"user","content":json.dumps(payload,ensure_ascii=False)}]
                r=body("deepseek",msgs,600)
                r.update(temperature=0,response_format={"type":"json_object"})
                h=digest(r)
                indices[case+"/"+arm]=h
                reqs[h]=r
    folder=OUT/"plans"
    atomic_json(folder/"requests.json",reqs)
    atomic_json(folder/"index.json",indices)
    collect("deepseek",key,reqs,folder,workers)


def run(workers):
    rows=cases()
    keys={f:credential(f) for f in ("deepseek","qwen")}
    with old.cache_lock(OUT/"run.lock"):
        routes=route_all(rows,keys["qwen"],workers)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(lambda s:write_story(s,routes,keys),rows))
        answer_all(rows,keys["deepseek"],workers)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--freeze",action="store_true")
    group.add_argument("--live",action="store_true")
    parser.add_argument("--workers",type=int,choices=range(1,17),default=8)
    args=parser.parse_args()
    freeze(create=args.freeze)
    print("Eight stories, 16 versions, 48 planned arms",flush=True)
    if args.live:
        run(args.workers)
