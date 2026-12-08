"""Resume the same sealed matrix after the user confirms the Qwen account is restored."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import argparse
import os
import subprocess
import sys
from generate import HERE, FAMILIES, MODELS, dev, fair_io, public_inputs, read


def run():
    roster=public_inputs()
    conditions=list(fair_io.registration()["comparison_matrix"]["conditions"])
    keys={f:dev.provider.credential(f) for f in FAMILIES}
    outputs=HERE/"operations"/("restored-"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    outputs.mkdir(parents=True,exist_ok=True)
    def call(name,script,args,families):
        env=os.environ.copy()
        for f in FAMILIES:
            var=dev.provider.ENDPOINTS[f][1]
            env.pop(var,None)
            if f in families:
                env[var]=keys[f]
        with (outputs/(name+".log")).open("ab") as log:
            code=subprocess.run([sys.executable,"-X","utf8","-B",str(HERE/script),*args],
              stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,env=env).returncode
        if code:
            raise RuntimeError(f"Stage {name} exited {code}. See {outputs}")
    if not (HERE/"evidence/mem0/ready.json").is_file():
        call("mem0-writes","prepare_mem_shards.py",["--shards","4"],["qwen"])
    def generate_one(f):
        needed=[m for m in conditions if not (HERE/"runs"/MODELS[f]/m/"answers.json").exists()]
        if needed:
            call("generate-"+f,"generate.py",["run","--family",f,"--workers","2" if f=="minimax" else "12",
                                              "--methods",*needed],[f])
    with ThreadPoolExecutor(3) as pool:
        for done in [pool.submit(generate_one,f) for f in FAMILIES]:
            done.result()
    for f in FAMILIES:
        for condition in conditions:
            if set(read(HERE/"runs"/MODELS[f]/condition/"answers.json"))!=set(roster):
                raise ValueError("Incomplete answer matrix")
    call("score","heldout_grading.py",["watch","--workers","16"],["qwen"])
    call("verify","verify_execution.py",[],[])
    from packet import PACKET
    if not PACKET.is_file():
        raise RuntimeError("Missing final blind-review HTML")
    print("Complete:",PACKET)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--status",action="store_true",help="Inspect the sealed roster and progress without API calls")
    if parser.parse_args().status:
        print("versions",len(public_inputs()),"generated groups",len(list((HERE/"runs").glob("*/*/answers.json"))),
              "graded groups",len(list((HERE/"eval").glob("*/finished.json"))))
    else:
        run()
