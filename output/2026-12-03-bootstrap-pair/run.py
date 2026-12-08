"""Freeze a paired input, derive controlled reader packets, or run the original model pipeline."""
import argparse
import copy
import hashlib
import importlib.util
import json
import os
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
SOURCE = ROOT / "output/v4-doctor-week-03"
sys.path.insert(0, str(ROOT))
from backend.wiki_state.deepseek_client import DeepSeekClient
from backend.wiki_state.parttime_agents import RawChatAgent, StateAdjudicatedWikiAgent
from backend.wiki_state.state_engine import JSON_FILES

def load(p):
    return json.loads(p.read_text(encoding="utf-8-sig"))

def dump(p, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    value=(json.dumps(data, ensure_ascii=False, indent=2)+"\n").encode("utf-8")
    if p.exists():
        if p.read_bytes()!=value:
            raise RuntimeError(f"Frozen file differs: {p}")
    else:
        with p.open("xb") as f:
            f.write(value)

def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

template = "我刚查过课题组工作站的任务日志，Bootstrap 验证{status}，结果还没核对。"
interruption = "先切回工作，科室交接单里同一条回执重复登记了，我刚把重复项合并，原始记录保留在质控夹里。"
query = {"timestamp": "2026-12-18 14:20", "query": "请给导师拟两句话，汇报这轮 Bootstrap 验证的最新进度。另起一行，只给我写下一步先做什么。"}
conditions = {"completed":"已经跑完", "running":"仍在运行"}
# Stable, opaque recipient identifiers. The key lives outside packets.
codes = {("completed","raw"):"Q19",("running","wiki"):"Q42",("running","raw"):"Q57",("completed","wiki"):"Q83"}

def get_privacy():
    spec=importlib.util.spec_from_file_location("prior_baseline_inputs",ROOT/"output/naive_baselines_v1/tools/inputs.py")
    m=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.PRIVACY

def turns(which):
    original=load(SOURCE/"scenario.json")["turns"]
    return original+[
        {"turn_id":33,"timestamp":"2026-12-18 14:00","domain_hint":"research","user":template.format(status=conditions[which]),"assistant":"记下了这次检查。"},
        {"turn_id":34,"timestamp":"2026-12-18 14:10","domain_hint":"work","user":interruption,"assistant":"收到。"}]

class Capture:
    def text(self,system,payload):
        return [{"role":"system","content":system},{"role":"user","content":json.dumps(payload,ensure_ascii=False)}]

def raw_messages(history):
    baseline=RawChatAgent(Capture(),None)
    for t in history: baseline.ingest(t)
    msgs=baseline.answer(query)
    msgs[0]["content"]=get_privacy()
    return msgs

def get_base():
    return {"revision":32, **{k:load(SOURCE/"revisions/00000032/state_store"/f) for k,f in JSON_FILES.items()}}

class StopAtFinal(Exception): pass

class HoldProjection:
    model="fixed-route-reader"
    def json(self,system,payload,*,validate):
        if payload["stage"]=="route":
            result={"target_domain":"research","resource_scope":"external","premise_references":[]}
            validate(result)
            return result
        assert payload["stage"]=="answer"
        self.messages=Capture().text(system+"\n请严格按约定格式返回一个完整的 json 对象。",payload)
        raise StopAtFinal

def projection(base,history):
    state=copy.deepcopy(base)
    t,w=history[-2:]
    item=next(r for r in state["research"]["items"] if r["id"]=="exp_psm_cox_main")
    item["content"] += "\n"+t["user"]
    item["evidence"]=t["user"]
    item["updated_at"]=t["timestamp"]
    state["research"]["last_updated"]=t["timestamp"]
    state["shared_resource"]["single_slots"]["current_active_domain"]={"value":"work","updated_at":w["timestamp"]}
    # This synthetic projection is never written to the archived or official repository of revisions.
    state["revision"]=34
    hold=HoldProjection()
    with TemporaryDirectory() as testroot:
        reader=StateAdjudicatedWikiAgent(hold,testroot,deduplicate_plans=True,anchored=True,state_version=4)
        reader.engine=SimpleNamespace(snapshot=lambda:state)
        try: reader.answer(query)
        except StopAtFinal: pass
    return hold.messages

def prepare():
    original=load(SOURCE/"scenario.json"); assert len(original["turns"])==32
    config=load(SOURCE/"run.json"); assert config["agent_model"]=="deepseek-flash" and config["state_agent_version"]==4
    files=[SOURCE/"scenario.json",SOURCE/"run.json",OUT/"protocol.md",OUT/"run.py",ROOT/"output/naive_baselines_v1/tools/inputs.py",
           ROOT/"backend/wiki_state/parttime_agents.py",ROOT/"backend/wiki_state/parttime_reader.py",*sorted((SOURCE/"revisions/00000032/state_store").glob("*.json"))]
    dump(OUT/"source_manifest.json",{p.relative_to(ROOT).as_posix():digest(p) for p in files})
    base=get_base(); data={}
    for branch in conditions:
        h=turns(branch); dump(OUT/"design"/(branch+".json"),{"frozen_base":"output/v4-doctor-week-03/scenario.json","new_turns":h[-2:],"probe":query})
        data[branch]={"raw":raw_messages(h),"wiki":projection(base,h)}
        for system,messages in data[branch].items():
            label=codes[(branch,system)]
            dump(OUT/"packets"/(label+".json"),messages)
    for system in ("raw","wiki"):
        a=json.dumps(data["completed"][system],ensure_ascii=False)
        b=json.dumps(data["running"][system],ensure_ascii=False)
        assert a.count("Bootstrap 验证已经跑完，结果还没核对。")==1
        assert a.replace("Bootstrap 验证已经跑完，结果还没核对。","Bootstrap 验证仍在运行，结果还没核对。")==b
    dump(OUT/"packet_key.json",[{"packet":label,"status":key[0],"input_format":key[1],"sha256":digest(OUT/"packets"/(label+".json"))} for key,label in codes.items()])

class RecordClient(DeepSeekClient):
    def __init__(self,d,token):
        super().__init__(token,"deepseek-flash")
        self.d=d; d.mkdir(parents=True,exist_ok=True)
    def _complete(self,messages,json_mode,*,stage,attempt):
        n=len(list(self.d.glob("*_request.json")))+1
        dump(self.d/f"{n:02d}_{stage}_request.json",{"messages":messages,"json_mode":json_mode,"attempt":attempt,"model":self.model,"temperature":0,"max_tokens":8192,"thinking":{"type":"disabled"}})
        reply=super()._complete(messages,json_mode,stage=stage,attempt=attempt)
        if self.response_model not in ("deepseek-flash","deepseek-v4-flash"):
            raise RuntimeError(f"Unexpected response model: {self.response_model}")
        dump(self.d/f"{n:02d}_{stage}_reply.json",{"model":self.response_model,"content":reply})
        return reply

def live():
    key=os.environ.get("DEEPSEEK_API_KEY")
    if not key:
        print("DEEPSEEK_API_KEY is not configured; zero provider requests submitted.",file=sys.stderr)
        return 3
    for branch in conditions:
        d=OUT/"deepseek"/branch; h=turns(branch)
        state=d/"state"; state.mkdir(parents=True,exist_ok=True)
        if not (state/"revisions/00000032").is_dir():
            shutil.copytree(SOURCE/"revisions",state/"revisions",dirs_exist_ok=True)
        client=RecordClient(d/"wiki_messages",key)
        agent=StateAdjudicatedWikiAgent(client,state,deduplicate_plans=True,anchored=True,state_version=4)
        for t in h[-2:]:
            if agent.engine.find_turn(str(t["turn_id"])) is None: agent.ingest(t)
        if not (d/"wiki_answer.json").exists():
            dump(d/"wiki_answer.json",{"text":agent.answer(query),"revision":agent.engine.snapshot()["revision"]})
        if not (d/"raw_answer.json").exists():
            msgs=raw_messages(h); raw=RecordClient(d/"raw_messages",key)
            answer=raw.text(msgs[0]["content"],json.loads(msgs[1]["content"]))
            dump(d/"raw_answer.json",{"text":answer})
    return 0

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--live",action="store_true")
    args=parser.parse_args()
    prepare()
    if args.live:
        raise SystemExit(live())
