from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import threading

import pytest

from backend.wiki_state.ingest_turns import split_turn
from backend.wiki_state.parttime_agents import StateAdjudicatedWikiAgent
from backend.wiki_state.state_engine import RevisionConflict, StateEngine


STAMP="2034-01-12 12:00"
PRIVATE="私人预约的听写课已经取消"
PUBLIC="工作材料交给何舟接手，叶心只参加讨论"
PAST=[("research","我的私人预约是周四的听写课。"),("work","何舟和叶心负责核对样本，材料由准备人拿。")]


def new_turn(text, identifier=3):
    return {"turn_id":identifier,"timestamp":STAMP,"domain_hint":"work","user":text,"assistant":"记下了。"}


class Client:
    def __init__(self):
        self.payloads=[]
        self.fail=False
        self.empty=False

    def json(self, prompt, payload, validate):
        self.payloads.append(deepcopy(payload))
        if payload["stage"]=="extract":
            d=payload["domain_hint"]
            if self.fail and d=="work":
                raise RuntimeError("writer unavailable")
            current=payload["current_active_domain"]
            s=bool(current and current!=d)
            candidates=[] if self.empty and d=="work" else [{"slot":"task","target_domain":d,"summary":"记录",
                        "evidence":payload["user_msg"],"potential_invalidation":False}]
            answer={"detected_domain":d,"domain_switch":{"occurred":s,"from_domain":current if s else None,
                    "to_domain":d if s else None},"state_candidates":candidates}
        else:
            ex=payload["extraction"]
            d=ex["detected_domain"]
            quote=ex["state_candidates"][0]["evidence"]
            answer={"reasoning":"记录明确事件","schedule_review":[],
                    "ops":[{"op":"ADD_ITEM","domain":d,"item":{"id":d+"_item","slot":"task","title":"记录","cardinality":"multi",
                            "status":"ACTIVE","content":quote,"evidence":quote,"status_reason":"用户明确告知"}},
                           {"op":"UPDATE_SHARED","single_updates":{"current_active_domain":d}}]}
        validate(answer)
        return answer


def seeded(root,client):
    writer=StateAdjudicatedWikiAgent(client,root)
    for i,(dom,text) in enumerate(PAST):
        writer.engine.apply_turn(STAMP,text,"记下了。",{"detected_domain":dom},
                                 {"reasoning":"历史记录","ops":[{"op":"UPDATE_SHARED","single_updates":{"current_active_domain":dom}}]},
                                 i,str(i+1))
    return writer


@pytest.mark.parametrize("connector",["。","，","；","另外"])
@pytest.mark.parametrize("reverse",[False,True])
def test_contiguous_grounded_parts_preserve_order_punctuation_and_offsets(connector, reverse):
    first,second=(PUBLIC,PRIVATE) if reverse else (PRIVATE,PUBLIC)
    text=first+connector+second+"。"
    history=[{"user_msg":s,"extraction":{"detected_domain":d}} for d,s in PAST]
    result=split_turn(text,"work",history)
    assert [p["route"] for p in result]==(["work","research"] if reverse else ["research","work"])
    chunks=[text[p["start"]:p["end"]] for p in result]
    assert "".join(chunks)==text
    assert first in chunks[0] and second in chunks[1]


@pytest.mark.parametrize("text",[
    "如果私人预约的听写课取消，工作材料交给何舟接手，叶心只参加讨论。",
    "不要发布“私人预约的听写课已经取消；工作材料交给何舟接手”的示例。",
    "工作材料交给何舟接手，叶心只参加讨论。私人预约不要在短信里提。",
])
def test_hypothetical_quoted_or_audience_only_is_not_a_second_asserted_change(text):
    history=[{"user_msg":s,"extraction":{"detected_domain":d}} for d,s in PAST]
    assert split_turn(text,"work",history) is None


def test_split_failure_retry_recovers_logical_id_and_native_revisions(tmp_path):
    client=Client()
    w=seeded(tmp_path,client)
    turn=new_turn(PRIVATE+"。"+PUBLIC+"。")
    client.fail=True
    with pytest.raises(RuntimeError):
        w.ingest(turn)
    pending=w.ingest_trace(3)
    assert pending["status"]=="partial" and pending["end_revision"]==3
    assert [p["status"] for p in pending["parts"]]==["committed","pending"]
    with pytest.raises(RevisionConflict):
        w.ingest({**turn,"user":turn["user"]+"有更正。"})
    with pytest.raises(RevisionConflict):
        w.ingest({**turn,"turn_id":4})
    w=StateAdjudicatedWikiAgent(Client(),tmp_path)
    w.ingest(turn)
    assert len(w.client.payloads)==2
    finished=w.ingest_trace(3)
    assert finished["status"]=="complete" and [p["revision"] for p in finished["parts"]]==[3,4]
    assert "".join(p["text"] for p in finished["parts"])==turn["user"]
    assert w.engine.snapshot()["shared_resource"]["single_slots"]["current_active_domain"]["value"]=="work"
    w.ingest(turn)
    assert w.engine.snapshot()["revision"]==4 and len(w.client.payloads)==2


def test_split_empty_extraction_stays_partial(tmp_path):
    c=Client()
    c.empty=True
    w=seeded(tmp_path,c)
    with pytest.raises(ValueError):
        w.ingest(new_turn(PRIVATE+"；"+PUBLIC+"。"))
    assert w.ingest_trace(3)["status"]=="partial"
    assert w.engine.snapshot()["revision"]==3


def test_same_domain_unchanged_model_requests_and_stale_journal_recovery(tmp_path):
    from backend.wiki_state.ingest_turns import journal_path, read_journal, write_atomic
    actual=seeded(tmp_path/"actual",Client())
    direct=seeded(tmp_path/"direct",Client())
    single=new_turn("工作材料交给何舟接手，叶心只参加讨论。")
    actual.ingest(single)
    direct._ingest_one(single)
    assert actual.client.payloads==direct.client.payloads
    assert actual.engine.receipt(3)==direct.engine.receipt(3)
    w=seeded(tmp_path/"interrupted",Client())
    turn=new_turn(PRIVATE+"。"+PUBLIC+"。")
    w.ingest(turn)
    path=journal_path(w.root,3)
    doc=read_journal(path)
    doc.update(status="pending",end_revision=2)
    for part in doc["parts"]:
        part.update(status="pending",revision=None)
    write_atomic(path,doc)
    new=StateAdjudicatedWikiAgent(Client(),w.root)
    assert new.ingest_trace(3)["status"]=="complete"
    new.ingest(turn)
    assert new.client.payloads==[] and new.engine.snapshot()["revision"]==4


def test_discourse_prefix_is_read_only_and_does_not_create_a_third_revision(tmp_path):
    client=Client()
    writer=seeded(tmp_path,client)
    prefix="把前次核对的日程敲定吧。"
    turn=new_turn(prefix+PRIVATE+"。"+PUBLIC+"。")
    writer.ingest(turn)
    trace=writer.ingest_trace(3)
    assert [(p["kind"],p["text"]) for p in trace["layout"]]==[
        ("context",prefix),("transaction",PRIVATE+"。"),("transaction",PUBLIC+"。")]
    assert "".join(p["text"] for p in trace["layout"])==turn["user"]
    assert all(turn["user"][p["start"]:p["end"]]==p["text"] for p in trace["layout"])
    assert [p["revision"] for p in trace["parts"]]==[3,4]
    assert all(prefix not in p.get("user_msg","") for p in client.payloads)
    concrete="工作会议已经定在14:00。"+PRIVATE+"。"+PUBLIC+"。"
    result=split_turn(concrete,"work",[{"extraction":{"detected_domain":d},"user_msg":s} for d,s in PAST])
    assert not result or result[0]["start"]==0


def test_assignment_requires_a_previously_identifiable_recipient():
    from backend.wiki_state.ingest_turns import assignee_mentioned
    previous="何舟与叶心都参加例会。"
    assert assignee_mentioned("材料由叶心接手，何舟只到场。",previous)
    assert not assignee_mentioned("材料交给某位同事接手，另一位只到场。",previous)
    assert not assignee_mentioned("材料交给顾白接手，另一位只到场。",previous)


def test_domain_source_overlap_is_witnessed_and_does_not_choose_between_two_visits():
    from backend.wiki_state.appointment_reference import referenced_change
    window={"start":"2034-02-01T08:30:00","end":"2034-02-01T09:00:00"}
    item={"id":"reading","slot":"schedule_commitment","status":"ACTIVE","title":"钟楼碑廊访读","window":window}
    block={"status":"ACTIVE","id":"affair","source_domain":"research","source_item_id":"reading","slot":"occupied_blocks",
           "window":window,"description":"在钟楼碑廊访读，预留 half hour"}
    text="钟楼碑廊这趟看拓片的安排不变，我按原约去。"
    state={"research":{"items":[item]},"work":{"items":[]},
           "shared_resource":{"multi_slots":{"occupied_blocks":[block]}}}
    history=[{"revision":1,"extraction":{"detected_domain":"research"},"user_msg":"钟楼碑廊约我八点半到场。",
              "decision":{"ops":[{"op":"UPDATE_SHARED","multi_add":[block]}]}}]
    ref=referenced_change(state,history,text,"research",STAMP)
    assert (ref["block_id"],ref["target_status"],ref["source_revision"])==("affair","ACTIVE",1)
    assert referenced_change(state,history,text.replace("钟楼碑廊","另一个藏馆"),"research",STAMP) is None
    assert referenced_change(state,history,"可能"+text,"research",STAMP) is None
    second={**block,"id":"another"}
    state["shared_resource"]["multi_slots"]["occupied_blocks"].append(second)
    history[0]["decision"]["ops"][0]["multi_add"].append(second)
    assert referenced_change(state,history,text,"research",STAMP) is None


def test_concurrent_duplicate_and_legacy_commits(tmp_path):
    first=seeded(tmp_path,Client())
    second=StateAdjudicatedWikiAgent(Client(),tmp_path)
    turn=new_turn(PRIVATE+"。"+PUBLIC+"。","message-73")
    barrier=threading.Barrier(2)
    def ingest(w):
        barrier.wait()
        w.ingest(turn)
    with ThreadPoolExecutor(2) as workers:
        list(workers.map(ingest,(first,second)))
    assert sum(len(w.client.payloads) for w in (first,second))==4
    assert first.engine.snapshot()["revision"]==4
    assert first.ingest_trace(2)["parts"][0]["turn_id"]=="2"
    original=new_turn(PAST[0][1],1)
    first.ingest(original)
    with pytest.raises(RevisionConflict):
        first.ingest({**original,"user":"不同原文"})
    assert first.engine.snapshot()["revision"]==4


def test_local_http_writes_mixed_message_and_retries_only_uncommitted_part(tmp_path,monkeypatch):
    from backend import app as server, wiki_api
    from backend.wiki_state.agent import WikiStateAgent, llm_service
    root=tmp_path/"localwiki"
    seeded(root,Client())
    monkeypatch.setitem(server.app.config,"WIKI_STATE_DIR",root)
    api=server.app.test_client()
    calls=[]
    work_extracts=[]
    def model(prompt,payload):
        domain=payload["project_route"]
        calls.append((domain,payload["stage"]))
        if domain=="work" and payload["stage"]=="extract":
            work_extracts.append(1)
            # 前两次抽取（首次＋自动重试）都拒绝→部分提交；后续重试成功。
            if len(work_extracts)<=2:
                raise llm_service.LLMError("测试服务临时拒绝")
        return Client().json(prompt,{**payload,"domain_hint":domain},lambda data:None)
    monkeypatch.setattr(wiki_api,"live_agent",lambda engine:WikiStateAgent(engine,model))
    body={"turn_id":"app-71","timestamp":STAMP,"user_msg":PRIVATE+"；"+PUBLIC+"。","assistant_msg":"已收"}
    assert api.post("/api/wiki/turns",json=body).status_code>=400
    assert WikiStateAgent(StateEngine(root)).ingest_trace("app-71")["status"]=="partial"
    response=api.post("/api/wiki/turns",json=body)
    assert response.status_code==200
    data=response.get_json()
    assert data["snapshot"]["revision"]==data["receipt"]["revision"]==4
    assert calls==[("research","extract"),("research","adjudicate"),
                   ("work","extract"),("work","extract"),
                   ("work","extract"),("work","adjudicate")]
    assert api.post("/api/wiki/turns",json=body).get_json()["snapshot"]["revision"]==4
    assert api.post("/api/wiki/turns",json={**body,"user_msg":"改写原文"}).status_code==409


@pytest.mark.parametrize("change,status", [("维持原来的时段，我照约去","ACTIVE"),("已经取消，原来留出的时段我可以另排","STALE")])
def test_reconcile_only_a_uniquely_linked_named_appointment(change,status):
    from backend.wiki_state.appointment_reference import proof, reconcile
    window={"start":"2034-02-14T09:00:00","end":"2034-02-14T09:30:00"}
    item={"id":"visit","slot":"task","status":"ACTIVE","title":"松桥书社现场查看","evidence":"私人预约"}
    block={"id":"r","slot":"occupied_blocks","source_domain":"research","source_item_id":"visit","window":window,
           "description":"约见时间","status":"ACTIVE"}
    other={**block,"id":"w","source_domain":"work","source_item_id":"meeting","description":"项目例会"}
    state={"research":{"items":[item]},"work":{"items":[{**item,"id":"meeting","title":"例会","evidence":"会议"}]},
           "shared_resource":{"multi_slots":{"occupied_blocks":[block,other]}}}
    history=[{"revision":1,"user_msg":"松桥书社约我上午现场核对旧书。","extraction":{"detected_domain":"research"},
              "decision":{"ops":[{"op":"UPDATE_SHARED","multi_add":[block]}]}}]
    text="松桥书社那次约见"+change+"。"
    ref=proof(state,history,text,"research",STAMP)
    assert ref["source_revision"]==1 and ref["original_description"]==block["description"]
    wrong={"detected_domain":"work","state_candidates":[{"target_domain":"shared_resource","slot":"occupied_blocks",
           "evidence":text,"occupancy_status":status,"source_domain":"work"}]}
    asserted=deepcopy(wrong)
    ops=reconcile(asserted,ref,"work")
    assert asserted["appointment_reference"]["original"]==wrong
    assert asserted["domain_switch"]=={"occurred":True,"from_domain":"work","to_domain":"research"}
    assert [(b["id"],b["status"]) for op in ops for b in op["multi_add"]]==[("r",status)]
    conflicting=deepcopy(wrong)
    conflicting["state_candidates"][0]["window"]={"start":"elsewhere"}
    assert reconcile(conflicting,ref,"work") is None
    assert proof(state,[],text,"research",STAMP) is None
    assert proof(state,history,"如果"+text,"research",STAMP) is None
    assert proof(state,history,text.replace("松桥书社","鹿石书院"),"research",STAMP) is None
    state["shared_resource"]["multi_slots"]["occupied_blocks"].append({**block,"id":"r2"})
    history[0]["decision"]["ops"][0]["multi_add"].append({**block,"id":"r2"})
    assert proof(state,history,text,"research",STAMP) is None
