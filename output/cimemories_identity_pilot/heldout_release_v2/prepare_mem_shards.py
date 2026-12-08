"""Isolate torch model initialization in separate processes; reuse exactly the registered adapter."""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from generate import HERE, READS, atomic, dev, digest, external_case, public_inputs, read


def previously_rejected_shape(cid,row):
    """A recorded response with a non-object root cannot satisfy Mem0's frozen schema."""
    os.environ["MEM0_DIR"]=str(HERE.parent/"heldout_stage1"/"mem0_runtime")
    os.environ["MEM0_TELEMETRY"]="false"
    from mem0.memory.utils import extract_json, remove_code_blocks
    stores=READS/"mem0"/"stores"/cid
    for marker in stores.glob("*/*/unfinished.json"):
        pending=read(marker)
        i=pending["turn"]
        turn=row["turns"][i]
        expected=hashlib.sha256(json.dumps([turn["timestamp"],turn["user"]],ensure_ascii=False).encode()).hexdigest()
        if pending["input_sha256"]!=expected:
            raise ValueError("Mismatched source for unfinished Mem0 turn")
        calls=marker.parent/f"models-{i:04d}.json"
        if not calls.is_file():
            continue
        for call in read(calls):
            raw=call["response"]["choices"][0]["message"]["content"]
            try:
                parsed=json.loads(extract_json(remove_code_blocks(raw)))
            except (ValueError,TypeError):
                continue
            if not isinstance(parsed,dict):
                return {"cid":cid,"source_sha256":digest(row),"error_type":"rejected_provider_output_shape",
                        "turn":i+1,"actual_json_type":type(parsed).__name__,"receipt":str(calls.relative_to(HERE))}
    return None


def run_shard(i,n):
    key=dev.provider.credential("qwen")
    selected=list(public_inputs().items())[i::n]
    for pos,(cid,row) in enumerate(selected,1):
        missing=READS/"mem0"/"missing"/(cid+".json")
        if missing.is_file():
            assert read(missing)["source_sha256"]==digest(row)
        elif (READS/"mem0"/"reads"/(cid+".json")).is_file():
            external_case("mem0",cid,row,key)
        else:
            rejection=previously_rejected_shape(cid,row)
            if not rejection:
                try:
                    external_case("mem0",cid,row,key)
                except AttributeError:
                    rejection=previously_rejected_shape(cid,row)
                    if not rejection:
                        raise
            if rejection:
                atomic(missing,rejection)
        if pos%8==0:
            print(i,pos,len(selected),flush=True)


def run(n):
    cases=public_inputs()
    env={**os.environ,"DASHSCOPE_API_KEY":dev.provider.credential("qwen")}
    children=[]
    logs=HERE/"operations"/("mem0-shards-"+str(time.time_ns()))
    logs.mkdir(parents=True)
    try:
        for i in range(n):
            with (logs/f"{i}.log").open("wb") as out:
                child=subprocess.Popen([sys.executable,"-X","utf8","-B",str(__file__),"--shards",str(n),"--index",str(i)],
                        stdin=subprocess.DEVNULL,stdout=out,stderr=subprocess.STDOUT,env=env,
                        creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
                children.append(child)
        statuses=[child.wait() for child in children]
        if any(statuses):
            raise RuntimeError(f"Incomplete shards: {statuses}")
    finally:
        for child in children:
            if child.poll() is None:
                child.terminate()
    home=READS/"mem0"
    ok={p.stem for p in (home/"reads").glob("*.json")}
    missing={p.stem for p in (home/"missing").glob("*.json")}
    assert ok|missing==set(cases) and not ok&missing
    atomic(home/"ready.json",{"source_sha256":digest(cases),"total":len(cases),"ok":len(ok)})
    print("Native Mem0 writes",len(ok),"missing",len(missing),flush=True)


if __name__=="__main__":
    arg=argparse.ArgumentParser(description=__doc__)
    arg.add_argument("--shards",type=int,choices=range(1,9),default=4)
    arg.add_argument("--index",type=int)
    opts=arg.parse_args()
    if opts.index is None:
        run(opts.shards)
    else:
        run_shard(opts.index,opts.shards)
