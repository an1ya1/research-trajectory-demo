"""Submit the original held-out turns through the unchanged production writer, sharing identical prefixes."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
from shutil import copytree
import sys
from tempfile import TemporaryDirectory

from wiki_views_v2 import HERE, HOME, PILOT, read
sys.path.insert(0,str(PILOT/"ingest_freeze_v1/shared48"))
from run_shared48 import common, handoffs, StateEngine, StateAdjudicatedWikiAgent, DeepSeekError, ClientError
from verify_protocol import verify

atomic = common.joint.atomic_json
digest = common.digest
CODE_LOCK = HERE/"wiki_adapter.lock.json"


def source_files():
    return {name:sha256((HERE/name).read_bytes()).hexdigest() for name in
            ("wiki_views_v2.py","write_heldout.py","check_wiki_dev.py")}


def preflight():
    verify()
    if source_files()!=read(CODE_LOCK)["files"]:
        raise ValueError("Frozen reader or write driver changed")


class RoleModel:
    def __init__(self, folder, key):
        self.folder=folder
        self.key=key

    def json(self, system, data, *, validate):
        req=common.drafts.body("qwen",[{"role":"system","content":system},
            {"role":"user","content":common.drafts.pack(data)}],950)
        req.update(temperature=0,response_format={"type":"json_object"})
        h=digest(req)
        common.drafts.write_once(self.folder/"requests"/(h+".json"),req)
        common.drafts.collect_resumable("qwen",self.key,{h:req},self.folder,1)
        rec=common.drafts.get_receipt(self.folder,h)
        try:
            value=json.loads(rec["content"]) if rec["status"]=="ok" else None
        except (ValueError,TypeError,KeyError):
            value=None
        validate(value)
        return value


def flat_current(people,sid,history,role):
    # Read actual work transactions newest first, with the extractor's empty role
    # prior. A later ambiguous assignment does not authorize reverting to a prior owner.
    for r in reversed(history):
        if r["extraction"].get("detected_domain")!="work":
            continue
        text=r["user_msg"]
        data=handoffs.extraction_input({"work":{}},sid,people,text)
        raw=role.json(handoffs.PROMPT,data,validate=lambda value:None)
        change=handoffs.adjudicate(raw,people,text)
        events=change["events"]
        if change["status"]=="UNRESOLVED":
            return {"status":"ok","current_assignee":None,"observers":[],"revision":r["revision"]}
        if not events:
            continue
        owners={e["person"] for e in events if e["type"] in ("ASSIGN","TRANSFER")}
        removed={e["person"] for e in events if e["type"] in ("REVOKE","VERIFY_ONLY")}
        owners-=removed
        return {"status":"ok","current_assignee":next(iter(owners)) if len(owners)==1 else None,
                "observers":sorted({e["person"] for e in events if e["type"]=="VERIFY_ONLY"}),"revision":r["revision"]}
    return {"status":"ok","current_assignee":None,"observers":[],"revision":None}


def prepare_node(key,parent):
    directory=HOME/"nodes"
    directory.mkdir(parents=True,exist_ok=True)
    node=directory/key
    if not node.exists():
        with TemporaryDirectory(dir=directory) as tmp:
            draft=Path(tmp)/"node"
            if parent:
                copytree(directory/parent,draft)
            else:
                draft.mkdir()
            draft.rename(node)
    return node


def ingest(node,turn,sid,people,client,role):
    profiles={d:{"project":label,"anchors":[label]} for d,label in (("research","私人日程"),("work","工作会议与交接"))}
    StateEngine(node,domain_profiles=profiles)
    agent=StateAdjudicatedWikiAgent(client,node,anchored=True,deduplicate_plans=True,state_version=5,
                                    handoff_id=sid,handoff_people=people,handoff_client=role)
    error=None
    try:
        agent.ingest(turn)
    except (ValueError,DeepSeekError,ClientError) as e:
        if e.__class__.__name__ in {"APIError","TransportBlocked","IncompleteWrite"}:
            raise
        error={"type":type(e).__name__,"message":str(e)[:1800]}
    trace=agent.ingest_trace(turn["turn_id"])
    if trace["status"]!="missing" and trace["source_text"]!=turn["user"]:
        raise ValueError("Writer trace does not match the input text")
    for part in trace["parts"]:
        if part["text"]!=turn["user"][part["start"]:part["end"]]:
            raise ValueError("Unverifiable clause boundary")
        if part.get("revision") is not None and agent.engine.receipt(part["revision"])["user_msg"]!=part["text"]:
            raise ValueError("Revision does not contain the submitted source")
    ok=trace["status"]=="complete" and error is None
    return {"status":"ok" if ok else "write_rejected","trace":trace,"error":error,
            "state_sha256":digest(agent.engine.snapshot()),"turn_sha256":digest(turn)}


def write_story(group,keys):
    sid=group[0][1]["story_id"]
    role=RoleModel(HOME/"role_calls"/sid,keys["qwen"])
    flat_role=RoleModel(HOME/"flat_calls"/sid,keys["qwen"])
    client=common.joint.make_client("baseline",keys["deepseek"],keys["qwen"],HOME)
    for cid,row in group:
        end=HOME/"terminals"/(cid+".json")
        if end.is_file():
            if read(end)["input_sha256"]!=digest(row):
                raise ValueError("Input for completed terminal changed")
            continue
        parent=None
        path=[]
        for i,src in enumerate(row["turns"],1):
            turn={"turn_id":src.get("turn_id",i),"timestamp":src["timestamp"],"user":src["user"],
                  "assistant":src.get("assistant","记下了。"),"domain_hint":src.get("domain_hint")}
            key=digest([sid,row["people"],parent,turn])[:32]
            entry=HOME/"prefixes"/(key+".json")
            if not entry.exists():
                node=prepare_node(key,parent)
                client.journal_dir=HOME/"calls"/key
                result=ingest(node,turn,sid,row["people"],client,role)
                atomic(entry,{**result,"parent":parent,"turn":turn})
            rec=read(entry)
            if rec["turn"]!=turn or rec["parent"]!=parent:
                raise ValueError("Incompatible prefix cache")
            path.append(key)
            parent=key
            if rec["status"]!="ok":
                break
        flat=None
        if rec["status"]=="ok":
            engine=StateEngine(HOME/"nodes"/parent)
            flat=flat_current(row["people"],sid,engine.history(),flat_role)
        atomic(end,{"input_sha256":digest(row),"status":rec["status"],"state_sha256":rec["state_sha256"],
                    "leaf":parent,"path":path,"flat":flat,"error":rec["error"]})
    print(sid,flush=True)


def run(workers):
    preflight()
    source=HERE/"corpus/public_inputs.json"
    raw=source.read_bytes()
    fingerprint=sha256(raw).hexdigest()
    if fingerprint!=read(HERE/"corpus/corpus.lock.json")["files"][source.name]:
        raise ValueError("Source does not match sealed digest")
    cases=json.loads(raw)
    groups=defaultdict(list)
    for cid,row in cases.items():
        groups[row["story_id"]].append((cid,row))
    if len(cases)!=192 or len(groups)!=48 or any(len(g)!=4 for g in groups.values()):
        raise ValueError("Unexpected held-out roster")
    keys={f:common.credential(f) for f in ("deepseek","qwen")}
    with common.old.cache_lock(HOME/"run.lock"):
        with ThreadPoolExecutor(workers) as pool:
            tasks=[pool.submit(write_story,group,keys) for group in groups.values()]
            for task in tasks:
                task.result()
        counts=Counter()
        files={}
        for cid in cases:
            f=HOME/"terminals"/(cid+".json")
            counts[read(f)["status"]]+=1
            files[cid]=sha256(f.read_bytes()).hexdigest()
        atomic(HOME/"summary.json",{"public_sha256":fingerprint,"versions":len(cases),"counts":counts,
                                    "terminal_files":files})
        print(counts,flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--workers",type=int,default=16,choices=range(1,33))
    args=parser.parse_args()
    run(args.workers)
