"""Run the unmodified readers and capture what actually entered each provider request."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
import hashlib
import json
import os
from common import OUT,WEEKS,BRANCHES,KINDS,NAMES,ABSTAIN,read,optional,save_json,use_windows_proxy
from seal_gate import validate_seal
from backend.wiki_state.deepseek_client import DeepSeekClient,DeepSeekError
from backend.wiki_state.parttime_agents import RawChatAgent,StaticAppendWikiAgent,StateAdjudicatedWikiAgent,_replace_file
from backend.wiki_state.parttime_reader import QueryCheckpoint
from backend.wiki_state.state_engine import _write_lock


class MeteredReader(DeepSeekClient):
    """Expose the request for audit without changing messages or validation."""
    def _complete(self,messages,json_mode,*,stage,attempt):
        self.outgoing=json.loads(messages[1]["content"])
        return super()._complete(messages,json_mode,stage=stage,attempt=attempt)


def now():
    return datetime.now(timezone.utc).isoformat()


def record_trace(cell,snapshot,payload,receipt):
    path=cell/"state_trace.json"
    trace=optional(path)
    requests=trace.setdefault("requests",[])
    file=cell/"state_payloads"/f"{len(requests)+1:02d}_{receipt['stage']}.json"
    save_json(file,payload)
    row={"stage":receipt["stage"],"attempt":receipt["attempt"],
         "http_status":receipt["http_status"],"prompt_tokens":receipt["prompt_tokens"],
         "payload_file":file.relative_to(cell).as_posix()}
    supplied=payload.get("target_domain")
    sources=("research","work") if supplied=="cross_domain" else (supplied,) if supplied in ("work","research") else ()
    for domain in ("work","research"):
        known=snapshot[domain]["items"] if domain in sources else []
        known_ids={r["id"] for r in known}
        ids=set()
        for key in ("items","matched_premises","affected_deliverables"):
            for item in payload.get(key,[]):
                if "id" in item:
                    if item["id"] in known_ids:
                        ids.add(item["id"])
                else:
                    # The reader projects some deliverables without identifiers.
                    ids.update(r["id"] for r in known if item and all(r.get(k)==v for k,v in item.items()))
        row[domain+"_item_ids"]=sorted(ids)
    requests.append(row)
    for stage in ("answer","audit"):
        trace[stage+"_work_item_ids"]=sorted({i for r in requests if r["stage"]==stage and r["http_status"]==200 for i in r["work_item_ids"]})
    trace["work_items_read"]=bool(trace["answer_work_item_ids"] or trace["audit_work_item_ids"])
    save_json(path,trace)


def question(branch_dir,cell,probe,agents,model,snapshot,seal):
    cell.mkdir(parents=True,exist_ok=True)
    context={k:probe[k] for k in ("timestamp","query")}
    if not (cell/"query.json").exists():
        save_json(cell/"query.json",dict(**context,started_at_utc=now(),gate_sealed_at_utc=seal["verified_at_utc"]))
    elif any(read(cell/"query.json")[k]!=v for k,v in context.items()):
        raise ValueError("Stored query differs from branch probe")
    answers=optional(cell/"answers.json")
    failures=optional(cell/"read_failures.json")
    usage=optional(cell/"read_usage.json")
    for agent in agents:
        name=type(agent).__name__
        if name in answers or name in failures: continue
        print(cell.relative_to(OUT),name,flush=True)
        def received(receipt):
            usage.setdefault(name,[]).append(receipt)
            save_json(cell/"read_usage.json",usage)
            if isinstance(agent,StateAdjudicatedWikiAgent):
                record_trace(cell,snapshot,model.outgoing,receipt)
            elif isinstance(agent,RawChatAgent):
                history=model.outgoing["history"]
                assert len(agent.history)==34 and history=="\n\n".join(agent.history)
                save_json(cell/"raw_context.json",{"turns":len(agent.history),"history_sha256":hashlib.sha256(history.encode()).hexdigest()})
        with model.observe_usage(received):
            try:
                if isinstance(agent,StaticAppendWikiAgent):
                    reply=agent.answer(context,trace_id=probe["probe_id"])
                else:
                    reply=agent.answer(context)
            except DeepSeekError as exc:
                if "本题已用尽一次格式校验重试" not in str(exc): raise
                failures[name]=str(exc)
                save_json(cell/"read_failures.json",failures)
            else:
                answers[name]=reply
                save_json(cell/"answers.json",answers)
    save_json(cell/"read_failures.json",failures)
    assert set(answers).isdisjoint(failures) and set(answers)|set(failures)==set(NAMES)
    submission={name:answers.get(name,ABSTAIN) for name in NAMES}
    save_json(cell/"judge_candidates.json",submission)
    q={"timestamp":context["timestamp"],"user_query":context["query"]}
    cp=QueryCheckpoint(model,branch_dir,snapshot,q,_replace_file,version=3)
    trace=optional(cell/"state_trace.json")
    route=cp.data["stages"].get("route",{})
    trace.update(route=route.get("target_domain"),resource_scope=route.get("resource_scope"),
                 selected_ids=cp.data["stages"].get("answer",{}).get("selected_ids"),
                 checkpoint=cp.path.relative_to(OUT).as_posix(),retry_used=cp.data["retry_used"],
                 validation_failures=cp.data["validation_failures"])
    save_json(cell/"state_trace.json",trace)
    hits=read(branch_dir/"static_retrieval.json")[probe["probe_id"]]
    assert len(hits)==5
    save_json(cell/"static_top5.json",{"notes":hits})


def run(pair):
    week,branch=pair
    branch_dir=OUT/week/branch
    seal=validate_seal()
    scenario=read(branch_dir/"scenario.json")
    with _write_lock(branch_dir/".queries.lock"):
        model=MeteredReader(os.environ["DEEPSEEK_API_KEY"],"deepseek-flash")
        raw=RawChatAgent(model,branch_dir)
        static=StaticAppendWikiAgent(model,branch_dir,use_bm25=True,seed_notes=scenario["static_seed_notes"])
        state=StateAdjudicatedWikiAgent(model,branch_dir,deduplicate_plans=True,anchored=True,state_version=3)
        for turn in scenario["turns"]:
            raw.ingest(turn)
            static.ingest(turn)
        snapshot=state.engine.snapshot()
        assert len(raw.history)==34 and len(static.notes)==54
        probes={p["probe_id"]:p for p in scenario["probes"]}
        for kind in KINDS:
            cell=OUT/"cells"/week/branch/kind
            question(branch_dir,cell,probes["P5_"+kind],(raw,static,state),model,snapshot,seal)
        assert state.engine.snapshot()==snapshot


if __name__=="__main__":
    validate_seal()
    use_windows_proxy()
    with ThreadPoolExecutor(max_workers=4) as workers:
        list(workers.map(run,[(w,b) for w in WEEKS for b in BRANCHES]))
