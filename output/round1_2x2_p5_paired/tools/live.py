"""Credential remains only in memory; resumable stages use fixed local entry points."""
import getpass
import os
from pathlib import Path
import subprocess
import sys
from datetime import datetime,timezone

tools=Path(__file__).resolve().parent
env=dict(os.environ,PYTHONUTF8="1",PYTHONUNBUFFERED="1")
env["DEEPSEEK_API_KEY"]=env.get("DEEPSEEK_API_KEY") or getpass.getpass("DeepSeek API key (hidden): ")
stage="writes"
while stage!="quit":
    if stage in ("writes","reads","grade"):
        with (tools.parent/f"{stage}_progress.log").open("a",encoding="utf-8") as log:
            log.write(datetime.now(timezone.utc).isoformat()+"\n")
            log.flush()
            result=subprocess.run([sys.executable,"-X","utf8",str(tools/(stage+".py"))],env=env,stdout=log,stderr=subprocess.STDOUT)
        print(stage,"exit",result.returncode,flush=True)
    stage=input("writes / reads / grade / quit > ").strip()
