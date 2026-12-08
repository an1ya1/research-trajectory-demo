"""Reader interventions for the registered comparison. No reference file is loaded."""
from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
PILOT = HERE.parent
sys.path.insert(0, str(PILOT/"heldout_stage1"))
from fair_io import config, count_tokens
sys.path.insert(0,str(PILOT.parent.parent/"backend"))
from wiki_state import handoffs
from wiki_state.planning_constraints import _options
from wiki_state.state_engine import StateEngine

HOME = HERE/"wiki"
CONDITIONS = {"statewiki_full","statewiki_1pass","without_temporal_ownership","without_shared_slot",
              "without_recipient_projection","oracle_verified_roles"}


def read(p):
    return json.loads(p.read_bytes())


def pack(o):
    return json.dumps(o,ensure_ascii=False,separators=(",",":"))


def digest_text(t):
    return sha256(t.encode()).hexdigest()


def result(records, history=()):
    kept=list(history)
    def serial():
        return pack({**records, **({"earlier_records":[x["value"] for x in kept]} if kept else {})})
    memory=serial()
    initial=memory
    size=count_tokens(memory)
    before=size
    removed=[]
    while kept and size>config()["token_budget"]:
        removed.append(kept.pop(0)["id"])
        memory=serial()
        size=count_tokens(memory)
    ok=size<=config()["token_budget"]
    actual=memory if ok else ""
    return {"status":"ok" if ok else "budget_exhausted","memory":actual,"records":records if ok else {},
            "budget":{"status":"ok" if ok else "budget_exhausted","limit":4096,"tokens_before":before,
            "tokens_after":size if ok else 0,"dropped_ids":removed,"before_sha256":digest_text(initial),
            "kept_ids":list(records)+[x["id"] for x in kept] if ok else [],
            "memory_sha256":digest_text(actual),"tokenizer_sha256":config()["tokenizer"]["sha256"]}}


def missing(status):
    return {"status":status,"budget":{"status":status},"records":{},"memory":""}


def ensure_ready():
    summary=read(HOME/"summary.json")
    corpus=HERE/"corpus/public_inputs.json"
    locked=read(HERE/"corpus/corpus.lock.json")["files"]
    fingerprint=sha256(corpus.read_bytes()).hexdigest()
    oracle=HERE/"corpus/oracle_roles.json"
    if (summary["public_sha256"]!=fingerprint or locked[corpus.name]!=fingerprint or
            sha256(oracle.read_bytes()).hexdigest()!=locked[oracle.name]):
        raise ValueError("Corpus changed since write regression")
    cases=read(corpus)
    if set(summary["terminal_files"])!=set(cases) or len(cases)!=192:
        raise ValueError("Incomplete write roster")
    for cid,expected in summary["terminal_files"].items():
        terminal=HOME/"terminals"/(cid+".json")
        if sha256(terminal.read_bytes()).hexdigest()!=expected:
            raise ValueError("Terminal differs: "+cid)
    return summary


@lru_cache(maxsize=256)
def persisted(home,cid):
    terminal=read(home/"terminals"/(cid+".json"))
    if terminal["status"]!="ok":
        return terminal,None,None
    engine=StateEngine(home/"nodes"/terminal["leaf"])
    snap=engine.snapshot()
    if terminal["state_sha256"]!=digest_text(json.dumps(snap,sort_keys=True,ensure_ascii=False,separators=(",",":"))):
        raise ValueError("Committed state differs from terminal")
    return terminal,snap,engine.history()


def role_override(snapshot,sid,mapping):
    state=deepcopy(snapshot)
    old=handoffs.private_records(state,sid)
    role={"current_assignee":mapping["current_assignee"],"observers":list(mapping["observers"]),
          "status":"ASSIGNED" if mapping["current_assignee"] else "UNRESOLVED"}
    # The original evidence for permissions and for the procedure survives independently.
    state["work"]["handoffs"]={sid:{**{k:old[k] for k in ("artifact","action","permission")},**role}}
    return state


def conditioned(cid,condition,row):
    if condition not in CONDITIONS:
        raise ValueError("Unknown comparison condition")
    term,state,history=persisted(HOME,cid)
    if state is None:
        return term,state,history
    sid=row["story_id"]
    if condition=="without_temporal_ownership":
        if term["flat"]["status"]!="ok":
            return {"status":term["flat"]["status"]},None,None
        state=role_override(state,sid,term["flat"])
    elif condition=="oracle_verified_roles":
        role=read(HERE/"corpus"/"oracle_roles.json")[cid]
        if set(role)!={"current_assignee","observers"} or role["current_assignee"] not in row["people"] or not set(role["observers"])<=set(row["people"]):
            raise ValueError("Invalid sealed role mapping")
        state=role_override(state,sid,role)
    return term,state,history


def plan_view(cid,condition,row):
    term,state,history=conditioned(cid,condition,row)
    if state is None:
        return missing(term["status"])
    ctx=handoffs.build_private_plan_context(state,row["story_id"],history,as_of=row["timestamp"])
    return result(ctx)


def unscoped(state,history,sid,public,chosen):
    # Give both addressees identical whole current evidence. Internal ids, audit quotes,
    # participants, current private constraints and role/permission details remain visible.
    current={"meeting":handoffs.selected_meeting(chosen),"handoff_state":state["work"].get("handoffs",{}),
             "meeting_context":public,"work_items":state["work"]["items"],"research_items":state["research"]["items"],
             "shared_resource":state["shared_resource"]}
    earlier=[{"id":str(r["revision"]),"value":{"timestamp":r["timestamp"],"user":r["user_msg"]}} for r in history]
    return result(current,earlier)


def work_options(history):
    for r in reversed(history):
        if r["extraction"].get("detected_domain")=="work":
            found=_options(r["user_msg"])
            if found:
                return {"preferred":found[0][0],"backup":found[0][1]}
    return {}


def draft_view(cid,condition,row,recipient,chosen):
    term,state,history=conditioned(cid,condition,row)
    if state is None:
        return missing(term["status"])
    sid=row["story_id"]
    public=handoffs.public_meeting_context(state,sid,history)
    if condition=="without_recipient_projection":
        return unscoped(state,history,sid,public,chosen)
    no_slot=condition=="without_shared_slot"
    scoped=handoffs.outbound_records(state,sid,recipient,None if no_slot else chosen,meeting_context=public)
    if no_slot:
        scoped.pop("meeting")
        scoped["work_meeting_options"]=work_options(history)
        if scoped["notification_scope"]!="time_only":
            scoped["public_topic"]=public.get("topic")
    return result(scoped)


def plan_hint(view,text):
    return handoffs.plan_feedback(view["records"],text)


def draft_hint(view,text):
    return handoffs.draft_feedback(view["records"],text)


def adopt_draft(view,first,revised):
    return "initial" if handoffs.select_draft(view["records"],first,revised)=="initial" else "retry"
