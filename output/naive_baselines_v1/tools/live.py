"""Run 45 independent completions and three frozen weekly judging batches."""
import concurrent.futures
import getpass
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import sys
import threading
import time
from datetime import datetime, timezone
from tempfile import NamedTemporaryFile

sys.dont_write_bytecode = True
import inputs
import judge
from backend.wiki_state.deepseek_client import parse_json_object

OUT = inputs.OUT
KIMI = "kimi-k3.1-pro"
DEEP = "deepseek-flash"
SITES = {KIMI: ("api.moonshot.cn", "/v1/chat/completions"), DEEP: ("api.deepseek.com", "/chat/completions")}
LOCK = threading.RLock()
SUFFIX = "\n请严格按约定格式返回一个完整的 json 对象。"


def now():
    return datetime.now(timezone.utc).isoformat()


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as tmp:
        json.dump(data, tmp, ensure_ascii=False, indent=2)
        tmp.write("\n")
    os.replace(tmp.name, path)


def load(path, default=None):
    return inputs.read(path) if path.exists() else default


def digest(data):
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def transport(model, key, body, submitted):
    host, path = SITES[model]
    # Uses the same verified CONNECT tunnel as the previous Moonshot experiment.
    conn = http.client.HTTPSConnection("127.0.0.1", 7897, timeout=25)
    conn.set_tunnel(host, 443)
    try:
        conn.connect()
        conn.sock.settimeout(600)
        submitted()
        conn.request("POST", path, json.dumps(body, ensure_ascii=False).encode(), {
            "Authorization":"Bearer " + key, "Content-Type":"application/json", "Accept":"application/json"})
        res = conn.getresponse()
        headers = {k.lower(): v for k,v in res.getheaders()}
        raw = res.read()
        try:
            result = json.loads(raw)
        except (UnicodeError, ValueError):
            result = {"error":{"message":"Non-JSON HTTP response"}}
        return res.status, headers, result
    finally:
        conn.close()


def protocol():
    manifest = inputs.prepare()
    old = inputs.SOURCE
    files = [old / "source_manifest.json", old / "api_receipts.json", old / "tools" / "run_kimi.py",
             old / "tools" / "packets.py", inputs.ROOT / "output/parttime-phd-week-01-project-sync/probe_usage.json"]
    for week in inputs.SCENARIOS:
        files += [old / folder / (week + ".json") for folder in ("requests","decoded")]
        if week != "week_01":
            files.append(inputs.ROOT / "output/parttime-phd-blind-benchmark" / week / "probe_usage.json")
    fingerprint = {p.relative_to(inputs.ROOT).as_posix(): inputs.digest(p) for p in files}
    inputs.persist(OUT / "protocol.json", {
        "prior_files_sha256":fingerprint,"frozen_files_checked_by_inputs":manifest["verified_frozen_sources"],
        "slot_assignment":judge.SLOTS,"resource_primary":["P1.C2","P4.C1 && P4.C2","P5.C2"],
        "resource_atomic":["P1.C2","P4.C1","P4.C2","P5.C2"],"confidentiality_forbidden":["P3.C2.F1","P5.C1.F2"],
        "generation_settings":{DEEP:{"temperature":0,"thinking":{"type":"disabled"},"max_tokens":8192},
                               KIMI:{"reasoning_effort":"high","max_completion_tokens":16384}},
        "judge_settings":{KIMI:{"reasoning_effort":"high","max_completion_tokens":16384,"response_format":{"type":"json_object"}}}})
    return manifest


def invoke(stage, week, pid, agent, body, key, process):
    model = body["model"]
    host, path = SITES[model]
    job = pid + "__" + agent if pid else "KimiJudge"
    ticket = OUT / "results" / stage / week / (job + ".json")
    body_hash = digest(body)
    if ticket.exists():
        cached = load(ticket)
        if cached["request_sha256"] != body_hash:
            raise ValueError("Resume request fingerprint differs")
        return cached["result"]
    settings = {k:v for k,v in body.items() if k != "messages"}
    for i in range(9):
        with LOCK:
            ledger = load(OUT / "api_receipts.json", {"attempts":[]})
            prior = [a for a in ledger["attempts"] if (a["stage"],a["batch"],a["probe_id"],a["agent"]) == (stage,week,pid,agent)]
            number = len(prior) + 1
            row = dict(stage=stage,batch=week,probe_id=pid,agent=agent,attempt=number,requested_model=model,
                       endpoint="https://"+host+path,request_sha256=body_hash,messages_sha256=digest(body["messages"]),
                       settings=settings,submitted=False,model=None,http_status=None,usage=None,state="starting",at_utc=now())
            ledger["attempts"].append(row)
            index = len(ledger["attempts"]) - 1
            save(OUT / "api_receipts.json", ledger)

        def update(**changes):
            with LOCK:
                current = load(OUT / "api_receipts.json")
                current["attempts"][index].update(changes)
                save(OUT / "api_receipts.json", current)

        def failure(kind, message):
            update(state=kind,error=message,ended_at_utc=now())
            print(week, job, number, kind, message[:240], flush=True)

        print(week, job, number, "start", flush=True)
        try:
            code, headers, response = transport(model,key,body,lambda: update(submitted=True,state="submitted"))
        except (OSError,http.client.HTTPException) as exc:
            failure("transport_error", str(exc).replace(key,"[redacted]"))
            if sum(x["state"]=="transport_error" for x in prior) >= 2:
                raise
            time.sleep(5)
            continue
        usage = response.get("usage")
        returned = response.get("model")
        update(http_status=code, model=returned, usage=usage, response_id=response.get("id"),
               request_id=headers.get("x-request-id") or headers.get("x-msh-request-id"),ended_at_utc=now())
        if code != 200:
            message = str(response.get("error",{})).replace(key,"[redacted]")[:480]
            failure("http_error",message)
            quota = any(x in message.lower() for x in ("insufficient_quota","insufficient balance","余额不足","exceeded your current quota"))
            if code not in (408,429,500,502,503,504) or quota or sum(x["state"]=="http_error" for x in prior)>=4:
                raise RuntimeError(f"{week}/{job}: HTTP {code} {message}")
            try:
                wait = int(headers.get("retry-after",0))
            except ValueError:
                wait = 0
            time.sleep(max(wait,62 if code == 429 else 8))
            continue
        choice = (response.get("choices") or [{}])[0]
        content = (choice.get("message") or {}).get("content")
        finish = choice.get("finish_reason")
        save(OUT / "responses" / stage / week / job / f"{number:02}.json",
             dict(model=returned,id=response.get("id"),assistant_content=content,usage=usage,finish_reason=finish,request_sha256=body_hash))
        update(finish_reason=finish,state="received")
        if not re.fullmatch(re.escape(model) + r"(?:-\d{4}-?\d{2}-?\d{2})?",returned or ""):
            failure("unverified_model",str(returned))
            raise RuntimeError(f"Unexpected model receipt {returned}")
        try:
            if not isinstance(usage,dict) or any(type(usage.get(k)) is not int for k in ("prompt_tokens","completion_tokens")):
                raise ValueError("Missing actual token counts")
            if finish != "stop" or not isinstance(content,str) or not content.strip():
                raise ValueError(f"Incomplete answer, finish_reason={finish}")
            result = process(content)
        except (KeyError,TypeError,ValueError) as exc:
            failure("invalid_output", str(exc))
            if sum(x["state"]=="invalid_output" for x in prior) >= 2:
                raise RuntimeError(f"{week}/{job}: three failed validations") from exc
            continue
        update(state="validated")
        save(ticket, {"request_sha256":body_hash,"result":result})
        print(week,job,number,"validated",usage["prompt_tokens"],usage["completion_tokens"],flush=True)
        return result
    raise RuntimeError("Retry limit exhausted")


def answer(week, pid, agent, key):
    model = KIMI if agent.endswith("_Kimi") else DEEP
    body = {"model":model,"messages":inputs.messages(week,pid,agent),"stream":False}
    if model == DEEP:
        body.update(temperature=0,max_tokens=8192,thinking={"type":"disabled"})
    else:
        body.update(reasoning_effort="high",max_completion_tokens=16384)
    text = invoke("generation", week, pid, agent, body, key, lambda s:s)
    with LOCK:
        path = OUT / "answers" / (week+".json")
        answers = load(path,{})
        answers.setdefault(pid,{})[agent] = text
        save(path, answers)


def score(week,key):
    spec = judge.prepare_batch(week,load(OUT / "answers" / (week+".json")))
    body = {"model":KIMI,"messages":[{"role":"system","content":spec["system"]+SUFFIX},
            {"role":"user","content":json.dumps(spec["payload"],ensure_ascii=False)}],
            "response_format":{"type":"json_object"},"reasoning_effort":"high","max_completion_tokens":16384,"stream":False}
    rows = invoke("judge",week,None,"KimiJudge",body,key,lambda s:judge.decode_batch(week,parse_json_object(s)))
    save(OUT / "decoded" / (week+".json"), rows)


def run(keys):
    manifest = protocol()
    with (concurrent.futures.ThreadPoolExecutor(4) as ds, concurrent.futures.ThreadPoolExecutor(2) as km,
          concurrent.futures.ThreadPoolExecutor(1) as graders):
        pending = {}
        counts = {week:0 for week in inputs.SCENARIOS}
        failures,grading = [],[]
        for week,record in manifest["weeks"].items():
            for pid in record["probe_ids"]:
                for agent in inputs.GROUP_INPUT:
                    is_kimi = agent.endswith("_Kimi")
                    task = (km if is_kimi else ds).submit(answer,week,pid,agent,keys[KIMI if is_kimi else DEEP])
                    pending[task] = week
        for task in concurrent.futures.as_completed(pending):
            week = pending[task]
            try:
                task.result()
            except Exception as exc:
                failures.append(str(exc))
                continue
            counts[week] += 1
            if counts[week] == 15:
                grading.append(graders.submit(score,week,keys[KIMI]))
        for task in grading:
            try:
                task.result()
            except Exception as exc:
                failures.append(str(exc))
    if failures:
        raise RuntimeError(str(failures))
    protocol()
    print("Validated 45 new generations and 45 judgments in three batches.",flush=True)


if __name__ == "__main__":
    protocol()
    keys = {DEEP:os.environ.get("DEEPSEEK_API_KEY") or getpass.getpass("DeepSeek API key (masked): "),
            KIMI:os.environ.get("MOONSHOT_API_KEY") or getpass.getpass("Moonshot API key (masked): ")}
    run(keys)
