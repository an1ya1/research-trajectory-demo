"""Schedule registered stages. Provider secrets remain in the process tree, never in receipts."""
from datetime import datetime, timezone
import os
from pathlib import Path
import subprocess
import sys
import time
from generate import HERE, EXTERNAL, FAMILIES, MODELS, READS, atomic, dev, fair_io, public_inputs, read


def main():
    protocol=fair_io.registration()
    rows=public_inputs()
    if len(rows)!=192 or len({r["story_id"] for r in rows.values()})!=48:
        raise ValueError("Invalid sealed roster size")
    keys={f:dev.provider.credential(f) for f in FAMILIES}
    conditions=list(protocol["comparison_matrix"]["conditions"])
    sections={"lexical":["full_history","bm25"],"mem0":["mem0"],
              "wiki":[m for m in conditions if m not in EXTERNAL]}
    jobs={}
    done=set()
    failed={}
    inactive=set()
    logroot=HERE/"operations"/datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    logroot.mkdir(parents=True,exist_ok=True)

    def start(name,script,args,families):
        env=os.environ.copy()
        for f in FAMILIES:
            env.pop(dev.provider.ENDPOINTS[f][1],None)
        for f in families:
            env[dev.provider.ENDPOINTS[f][1]]=keys[f]
        log=(logroot/(name+".log")).open("wb")
        try:
            proc=subprocess.Popen([sys.executable,"-X","utf8","-B",str(HERE/script),*args],
                       env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,
                       creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        finally:
            log.close()
        jobs[name]=proc
        print("start",name,proc.pid,flush=True)

    try:
        start("lexical","generate.py",["prepare","--methods","full_history","bm25","--workers","8"],[])
        start("mem0","generate.py",["prepare","--methods","mem0","--workers","4"],["qwen"])
        start("wiki","write_telemetry.py",["--workers","24"],["deepseek","qwen"])
        start("scores","heldout_grading.py",["watch","--workers","32"],["qwen"])
        while True:
            for name,proc in list(jobs.items()):
                status=proc.poll()
                if status is None:
                    continue
                del jobs[name]
                if status:
                    failed[name]=status
                else:
                    done.add(name)
                print("exit",name,status,flush=True)
            for f in FAMILIES:
                if any(name.startswith(f+"-") for name in jobs):
                    continue
                for sect,methods in sections.items():
                    name=f+"-"+sect
                    if name in done or name in failed or name in inactive:
                        continue
                    if sect in failed:
                        inactive.add(name)
                        continue
                    if sect in done:
                        start(name,"generate.py",["run","--family",f,"--workers","16","--methods",*methods],[f])
                        break
            atomic(logroot/"status.json",{"done":sorted(done),"failed":failed,"blocked":sorted(inactive),
                       "pids":{n:p.pid for n,p in jobs.items()}})
            total=sum(f+"-"+s in done|set(failed)|inactive for f in FAMILIES for s in sections)
            if total==len(FAMILIES)*len(sections) and failed and set(jobs)=={"scores"}:
                jobs["scores"].terminate()
            if total==len(FAMILIES)*len(sections) and not jobs:
                break
            time.sleep(3)
    finally:
        for process in jobs.values():
            if process.poll() is None:
                process.terminate()
    if failed or inactive:
        raise SystemExit("Incomplete stages, see "+str(logroot/"status.json"))


if __name__=="__main__":
    main()
