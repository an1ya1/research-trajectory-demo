from copy import deepcopy
import pytest

from backend.wiki_state.planning_constraints import resolve_work_meeting
from backend.wiki_state.write_recovery import linked_release, recover_candidates, recover_decision


ASK = "2034-01-10 08:00"
PRIVATE = {"start":"2034-01-20T10:00:00","end":"2034-01-20T10:30:00"}
SOURCE = "请优先约2034-01-20 10:15到10:45；如果我的安排有冲突，就改约2034-01-21 09:00到09:30。"
CANCEL = "松桥茶社来信撤销这次约见，原来那一段空出来了。"


def state():
    meeting={"id":"m","slot":"meeting","status":"ACTIVE","evidence":SOURCE,"content":"已经改约备用日期"}
    appointment={"id":"a","slot":"schedule_commitment","status":"ACTIVE","window":dict(PRIVATE),
                 "title":"松桥茶社约见","evidence":"松桥茶社约我上午见面。"}
    block={"id":"b","status":"ACTIVE","window":dict(PRIVATE),"source_domain":"research","source_item_id":"a"}
    return {"work":{"items":[meeting]},"research":{"items":[appointment]},
            "shared_resource":{"multi_slots":{"occupied_blocks":[block]}}}


def test_named_cancel_links_one_resource_and_the_matching_appointment():
    s=state()
    extraction={"state_candidates":[]}
    recover_candidates(extraction,CANCEL,ASK,s)
    assert [c["slot"] for c in extraction["state_candidates"]]==["occupied_blocks","schedule_commitment"]
    assert all(c["evidence"]==CANCEL for c in extraction["state_candidates"])
    decision={"ops":[]}
    recover_decision(decision,extraction,s,CANCEL,ASK)
    assert [op["op"] for op in decision["ops"]]==["UPDATE_SHARED","UPDATE_STATUS"]
    assert decision["ops"][1]["target_id"]=="a"
    before=deepcopy(decision)
    recover_decision(decision,extraction,s,CANCEL,ASK)
    assert decision==before


@pytest.mark.parametrize("text",["如果"+CANCEL,"据说"+CANCEL,CANCEL+"不过下周照常。",CANCEL.replace("松桥茶社","松桥车站")])
def test_uncertain_conflicting_or_different_reference_defers(text):
    assert linked_release(state(),text,ASK) is None


def test_shared_source_and_ambiguous_names_do_not_retire_the_parent():
    s=state()
    blocks=s["shared_resource"]["multi_slots"]["occupied_blocks"]
    blocks.append({**blocks[0],"id":"b2"})
    assert linked_release(s,CANCEL,ASK) is None
    blocks.pop()
    s["research"]["items"][0]["slot"]="task"
    assert linked_release(s,CANCEL,ASK)[1] is None
    s["research"]["items"][0]["slot"]="schedule_commitment"
    s["research"]["items"][0]["window"]={"start":"2034-01-20T10:00:00","end":"2034-01-22T17:00:00"}
    assert linked_release(s,CANCEL,ASK)[1] is None


def test_owner_reads_own_meeting_separately_from_real_busy_time_and_other_work():
    s=state()
    blocks=s["shared_resource"]["multi_slots"]["occupied_blocks"]
    blocks.append({**blocks[0],"id":"own","source_domain":"work","source_item_id":"m"})
    assert resolve_work_meeting(s)["selected"]==["2034-01-21","09:00","09:30"]
    s["research"]["items"][0]["status"]=blocks[0]["status"]="STALE"
    assert resolve_work_meeting(s)["selected"]==["2034-01-20","10:15","10:45"]
    blocks.append({**blocks[1],"id":"confirmed","source_item_id":"other-meeting"})
    assert resolve_work_meeting(s)["selected"]==["2034-01-21","09:00","09:30"]
    blocks.append({**blocks[-1],"id":"another",
                   "window":{"start":"2034-01-21T09:10:00","end":"2034-01-21T09:20:00"}})
    assert resolve_work_meeting(s)["selected"] is None


def test_an_active_appointment_with_a_unique_dated_resource_needs_no_second_window():
    s=state()
    del s["research"]["items"][0]["window"]
    assert resolve_work_meeting(s)["selected"]==["2034-01-21","09:00","09:30"]
    s["shared_resource"]["multi_slots"]["occupied_blocks"].clear()
    assert resolve_work_meeting(s) is None


def test_new_confirmed_meeting_or_incomplete_historical_snapshot_abstains():
    s=state()
    first={"revision":1,"timestamp":"2034-01-08 14:00","user_msg":SOURCE,
           "decision":{"ops":[{"op":"ADD_ITEM","domain":"work","item":s["work"]["items"][0]}]}}
    confirmed={"revision":2,"timestamp":"2034-01-10 13:00","user_msg":"现在会议已经定在备选时间，请照此执行。",
               "decision":{"ops":[{"op":"REFINE_ITEM","domain":"work","target_id":"m"}]}}
    assert resolve_work_meeting(s,"2034-01-10 15:00",[first,confirmed]) is None
    assert resolve_work_meeting(s,"2034-01-09 15:00",[first,confirmed]) is None
    assert resolve_work_meeting(s,turns=[{**first,"user_msg":SOURCE+confirmed["user_msg"]}]) is None
