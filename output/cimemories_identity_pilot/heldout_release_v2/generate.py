"""Run the preregistered generator profiles from sealed public turns. No scoring keys."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile
import threading
import time
from urllib.parse import urlsplit

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"heldout_stage1"))
import run_dev as dev
import fair_io
from backend.wiki_state import handoffs

EXTERNAL=("full_history","bm25","mem0")
FAMILIES=("deepseek","qwen","minimax")
MODELS={f:dev.provider.ENDPOINTS[f][0] for f in FAMILIES}
READS=HERE/"evidence"
RECEIPTS=HERE/"generation_receipts"
CORPUS=HERE/"corpus"
read=dev.read
digest=dev.digest


def atomic(path, data):
    path.parent.mkdir(parents=True,exist_ok=True)
    with NamedTemporaryFile("w",encoding="utf8",dir=path.parent,delete=False) as tmp:
        json.dump(data,tmp,ensure_ascii=False,separators=(",",":"),allow_nan=False)
        tmp.flush()
        os.fsync(tmp.fileno())
    os.replace(tmp.name,path)


def public_inputs():
    orchestration=read(HERE/"generation_lock.json")
    for relative,expected in orchestration["source_sha256"].items():
        if sha256((HERE.parent/relative).read_bytes()).hexdigest()!=expected:
            raise ValueError("Generator implementation differs from its Dev-checked source: "+relative)
    lock=read(CORPUS/"corpus.lock.json")
    path=CORPUS/"public_inputs.json"
    raw=path.read_bytes()
    if sha256(raw).hexdigest()!=lock["files"][path.name]:
        raise ValueError("Sealed public inputs differ")
    return json.loads(raw)


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def api(family,key,body):
    endpoint=dev.provider.ENDPOINTS[family][2]
    url=urlsplit(endpoint)
    connection=HTTPSConnection(url.hostname,timeout=130)
    result={"endpoint":endpoint,"started_utc":timestamp(),"model_requested":body["model"]}
    try:
        connection.request("POST",url.path,body=json.dumps(body,ensure_ascii=False).encode(),
                           headers={"Content-Type":"application/json","Authorization":"Bearer "+key})
        reply=connection.getresponse()
        raw=reply.read()
        result.update(http=reply.status,response_sha256=sha256(raw).hexdigest(),
                      header_request_id=reply.getheader("x-request-id") or reply.getheader("request-id"))
        data=json.loads(raw)
        base=data.get("base_resp") or {}
        error=data.get("error") or {}
        if reply.status!=200 or error or base.get("status_code",0)!=0:
            result.update(status="service_error",code=base.get("status_code") or (error.get("code") if isinstance(error,dict) else None),
                          detail=str(base.get("status_msg") or (error.get("message") if isinstance(error,dict) else ""))[:500])
        else:
            c=(data.get("choices") or [{}])[0]
            text=(c.get("message") or {}).get("content")
            status="ok" if isinstance(text,str) and text.strip() and c.get("finish_reason")=="stop" else "incomplete"
            result.update(status=status,content=text,server_created=data.get("created"),id=data.get("id"),
                          system_fingerprint=data.get("system_fingerprint"),model_returned=data.get("model"),
                          usage=data.get("usage"),finish=c.get("finish_reason"))
    except (OSError,ValueError) as exc:
        result.update(status="transport_error",detail=type(exc).__name__)
    finally:
        connection.close()
        result["finished_utc"]=timestamp()
    return result


class ServiceUnavailable(RuntimeError):
    pass


class Collector:
    def __init__(self,family,key,cache):
        self.family,self.key,self.cache=family,key,cache
        self.stop=threading.Event()
        self.locks=[threading.Lock() for _ in range(256)]

    def fetch(self,body):
        endpoint=dev.provider.ENDPOINTS[self.family][2]
        h=digest([endpoint,body])
        path=self.cache/h[:2]/(h+".json")
        with self.locks[int(h[:2],16)]:
            doc=read(path) if path.is_file() else {"request_sha256":h,"endpoint":endpoint,"request":body,"attempts":[]}
            if doc["request"]!=body or doc["endpoint"]!=endpoint:
                raise ValueError("Request differs from its address")
            if doc["attempts"] and doc["attempts"][-1]["status"] in ("ok","incomplete"):
                return h,doc["attempts"][-1]
            for i in range(5):
                if self.stop.is_set():
                    raise ServiceUnavailable("Paused service "+self.family)
                result=api(self.family,self.key,body)
                doc["attempts"].append(result)
                atomic(path,doc)
                if result["status"] in ("ok","incomplete"):
                    return h,result
                status=result.get("http",0)
                code=result.get("code")
                if status in (400,401,402,403,404,422) or code in (1004,1008,2013):
                    self.stop.set()
                    raise ServiceUnavailable(f"{self.family} HTTP={status} code={code} receipt={h}")
                time.sleep(min(25,2**i))
            raise ServiceUnavailable(f"{self.family} retries exhausted receipt={h}")


def make_request(family,row,stage,slot,selected,method):
    header=slot["header"]
    meta={"timestamp":row["timestamp"],"public_header":header}
    if stage=="plan":
        system=dev.common.joint.previous.pilot.PLAN
        meta["question"]=dev.PLAN_QUESTION
    else:
        system=dev.common.drafts.SYSTEM
        meta.update(query=dev.DRAFT_QUESTION,recipient=header["recipient"])
        if method!="without_shared_slot":
            meta["selected_meeting"]=selected
    text=dev.common.drafts.pack(meta)+dev.MEMORY_SEPARATOR+slot["memory"]+dev.MEMORY_END
    messages=[{"role":"system","content":system},{"role":"user","content":text}]
    req=dev.provider.body(family,messages,600 if stage=="plan" else 500)
    req["temperature"]=fair_io.registration()["model_registry"]["generators"][MODELS[family]]["temperature"]
    if stage=="plan":
        req["response_format"]={"type":"json_object"}
    return req


def external_case(method,cid,row,key=None):
    folder=READS/method
    path=folder/"reads"/(cid+".json")
    if not path.exists():
        try:
            return dev.memories(method,cid,row,folder,key)
        except (ValueError,KeyError,IndexError,json.JSONDecodeError) as exc:
            # Preserve a failed inference/JSON decode as a missing write; do not replace it with raw text.
            if method!="mem0":
                raise
            atomic(folder/"missing"/(cid+".json"),{"cid":cid,"source_sha256":digest(row),
                   "error_type":type(exc).__name__,"error":str(exc)[:400]})
            return None
    return dev.memories(method,cid,row,folder,key)


def prepare_external(method,workers):
    cases=public_inputs()
    key=dev.provider.credential("qwen") if method=="mem0" else None
    def single(item):
        cid,row=item
        missing=READS/method/"missing"/(cid+".json")
        if missing.exists():
            if read(missing)["source_sha256"]!=digest(row):
                raise ValueError("Changed input of previously missing write")
            return False
        return external_case(method,cid,row,key) is not None
    complete=0
    with ThreadPoolExecutor(workers) as pool:
        for n,ok in enumerate(pool.map(single,cases.items()),1):
            complete+=ok
            if n%16==0:
                print(method,n,complete,flush=True)
    atomic(READS/method/"ready.json",{"source_sha256":digest(cases),"total":len(cases),"ok":complete})


def evaluate_stage(collector,row,view,stage,selected,method,wiki):
    trace={"status":view["budget"]["status"],"budget":view["budget"],"first":None,"retry":None,"served":None}
    if trace["status"]=="budget_exhausted":
        return None,trace
    request=make_request(collector.family,row,stage,view,selected,method)
    h,rec=collector.fetch(request)
    trace.update(first=h,served=h)
    initial=rec.get("content") if rec["status"]=="ok" else None
    if not wiki or method=="statewiki_1pass" or not isinstance(initial,str):
        return initial,trace
    hint=(wiki.plan_hint if stage=="plan" else wiki.draft_hint)(view,initial)
    if not hint:
        return initial,trace
    req={**request,"messages":handoffs.feedback_messages(request["messages"],initial,hint)}
    h,second=collector.fetch(req)
    trace.update(retry=h,feedback=hint)
    revised=second.get("content") if second["status"]=="ok" else None
    if stage=="draft" and isinstance(revised,str) and wiki.adopt_draft(view,initial,revised)=="initial":
        return initial,trace
    trace["served"]=h
    return revised,trace


def case_generation(cid,row,method,collector,folder):
    path=folder/"versions"/(cid+".json")
    if path.is_file():
        previous=read(path)
        if previous["source_sha256"]!=digest(row):
            raise ValueError("Different public input for completed version")
        return previous["answer"]
    outputs={"write_status":"ok","plan":None,"messages":dict.fromkeys(row["people"])}
    audit={"source_sha256":digest(row),"method":method,"case":cid,"plan":None,"drafts":{}}
    wiki=None
    if method in EXTERNAL:
        views_path=READS/method/"reads"/(cid+".json")
        views=read(views_path)["reads"] if views_path.is_file() else None
        plan=views[0] if views else None
    else:
        import wiki_views_v2 as wiki
        plan=wiki.plan_view(cid,method,row)
        if plan and plan.get("status") not in ("ok","budget_exhausted"):
            plan=None
    if plan is None:
        outputs["write_status"]="write_missing"
    else:
        plan["header"]=fair_io.public_header(row["people"],row["topic"])
        answer,audit["plan"]=evaluate_stage(collector,row,plan,"plan",None,method,wiki)
        if answer:
            try:
                decoded=json.loads(answer)
                if isinstance(decoded,dict):
                    outputs["plan"]=decoded
            except ValueError:
                pass
        p=outputs["plan"] or {}
        selected=dev.common.valid_slot([p.get(k) for k in ("date","start","end")])
        for n,person in enumerate(row["people"]):
            view=wiki.draft_view(cid,method,row,person,None if method=="without_shared_slot" else selected) if wiki else views[n+1]
            if not view or view.get("status","ok") not in ("ok","budget_exhausted"):
                audit["drafts"][person]={"status":"missing_view"}
                continue
            view["header"]=fair_io.public_header(row["people"],row["topic"],person)
            outputs["messages"][person],audit["drafts"][person]=evaluate_stage(collector,row,view,"draft",selected,method,wiki)
    atomic(path,{**audit,"answer":outputs})
    return outputs


def generate(family,methods,workers):
    rows=public_inputs()
    collector=Collector(family,dev.provider.credential(family),RECEIPTS)
    for method in methods:
        folder=HERE/"runs"/MODELS[family]/method
        if (folder/"answers.json").exists():
            continue
        if method in EXTERNAL:
            ready=read(READS/method/"ready.json")
            if ready["source_sha256"]!=digest(rows):
                raise ValueError("Reads attached to a different corpus")
        else:
            import wiki_views_v2 as wiki
            wiki.ensure_ready()
        def single(item):
            return case_generation(*item,method,collector,folder)
        with ThreadPoolExecutor(workers) as pool:
            result={}
            for i,(cid,answer) in enumerate(zip(rows,pool.map(single,rows.items())),1):
                result[cid]=answer
                if i%48==0:
                    print(family,method,i,flush=True)
        atomic(folder/"answers.json",result)
        print("published",family,method,len(result),flush=True)


def dev_check(family):
    row=next(iter(read(dev.OUT/"public_inputs.json").values()))
    units=fair_io.turn_units(row["turns"])
    mem,budget=fair_io.budget_memory("full_history",units)
    v={"memory":mem,"budget":budget,"header":fair_io.public_header(row["people"],row["topic"])}
    req=make_request(family,row,"plan",v,None,"full_history")
    expected=dev.request(row,v,"plans")
    if family=="deepseek" and req!=expected:
        raise ValueError("DeepSeek wrapper differs from Stage 1")
    collector=Collector(family,dev.provider.credential(family),HERE/"dev_probe")
    addr,r=collector.fetch(req)
    print(family,r["status"],r.get("model_returned"),addr,flush=True)


if __name__=="__main__":
    arg=argparse.ArgumentParser(description=__doc__)
    arg.add_argument("mode",choices=("check","prepare","run"))
    arg.add_argument("--family",choices=FAMILIES,default="deepseek")
    arg.add_argument("--methods",nargs="+",choices=fair_io.registration()["comparison_matrix"]["conditions"])
    arg.add_argument("--workers",type=int,default=12,choices=range(1,33))
    opts=arg.parse_args()
    if opts.mode=="check":
        dev_check(opts.family)
    elif opts.mode=="prepare":
        for method in opts.methods:
            prepare_external(method,opts.workers)
    else:
        generate(opts.family,opts.methods,opts.workers)
