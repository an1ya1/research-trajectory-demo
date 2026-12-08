from copy import deepcopy
import pytest

from backend.wiki_state.write_recovery import recover_candidates, recover_decision, restore_quote


def test_ellipsis_requires_ordered_unique_anchors_and_no_retraction():
    source="计划评样。全部到场。周三确认。"
    assert restore_quote("计划评样...周三确认。",source)==source
    q="计划评样…周三确认。"
    assert restore_quote(q,"计划评样。中途取消。周三确认。")==q
    assert restore_quote(q,"计划评样。计划评样。周三确认。")==q
    assert restore_quote(q,"周三确认。计划评样。")==q


def test_conditional_option_does_not_open_or_close_a_block():
    text="开会首选2035-08-21 09:00到09:30；如果有冲突就改约下午。"
    conditional={"slot":"occupied_blocks","evidence":"如果有冲突就改约下午","occupancy_status":"ACTIVE"}
    meeting={"slot":"meeting","evidence":text}
    ex={"state_candidates":[meeting,conditional]}
    recover_candidates(ex,text)
    assert ex["state_candidates"]==[meeting]
    assert ex["write_recovery"][0]["candidate"]==conditional
    with pytest.raises(ValueError):
        recover_decision({"ops":[{"op":"UPDATE_SHARED","multi_add":[{"slot":"occupied_blocks","status":"ACTIVE"}]}]},
                         ex,{"work":{"items":[]},"research":{"items":[]}},text)
    with pytest.raises(ValueError):
        recover_candidates({"state_candidates":[conditional]},text)


def test_only_unique_literal_time_and_source_are_filled():
    source="已预约2035-08-21 09:00到09:30对色。"
    c={"slot":"occupied_blocks","source_domain":"work","evidence":source}
    ex={"state_candidates":[c]}
    recover_candidates(ex,source,"2035-08-10 12:00")
    assert c["window"]=={"start":"2035-08-21T09:00:00","end":"2035-08-21T09:30:00"}
    state={"work":{"items":[{"id":"job","title":"对色","status":"ACTIVE","evidence":source}]},"research":{"items":[]}}
    raw={"ops":[{"op":"UPDATE_SHARED","multi_add":[{"slot":"occupied_blocks","id":"window","status":"ACTIVE","source_domain":"work"}]}]}
    decision=deepcopy(raw)
    recover_decision(decision,ex,state,source)
    row=decision["ops"][0]["multi_add"][0]
    assert row["window"]==c["window"] and row["source_item_id"]=="job"
    state["work"]["items"].append({**state["work"]["items"][0],"id":"other"})
    decision=deepcopy(raw)
    recover_decision(decision,ex,state,source)
    assert "source_item_id" not in decision["ops"][0]["multi_add"][0]
