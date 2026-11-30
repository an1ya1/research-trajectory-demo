from copy import deepcopy

import pytest

from backend.wiki_state.parttime_cause import cause_context, retain_impact_causes


def test_trip_origin_keeps_notice_time_and_distinct_legs_on_later_update():
    turn = {"timestamp": "2026-05-06 14:35", "domain_hint": "work",
            "user": "刚接到主管通知，临时派我支援外地培训。今天16:15出发。明早09:10到场，预计明天下午才能返回。"
                    "另外今晚19:00部门聚餐。"}
    source = cause_context(turn)
    assert source["weekday_period"] == "周三下午"
    leg = {"start": "2026-05-06T16:15:00", "end": "2026-05-06T20:00:00"}
    onsite = {"start": "2026-05-07T09:10:00", "end": "2026-05-07T12:00:00"}
    dinner = {"start": "2026-05-06T19:00:00", "end": "2026-05-06T20:00:00"}
    extraction = {"state_candidates": [
        {"slot": "occupied_blocks", "evidence": "今天16:15出发", "window": leg},
        {"slot": "occupied_blocks", "evidence": "明早09:10到场，预计明天下午才能返回", "window": onsite},
        {"slot": "occupied_blocks", "evidence": "另外今晚19:00部门聚餐", "window": dinner}]}
    fields = {"status": "IMPACTED", "status_reason": "trip_leg 压缩了写作窗口。"}
    decision = {"impact_causes": {"write": [1, 2]}, "ops": [
        {"op": "UPDATE_STATUS", "domain": "research", "target_id": "write", "fields": fields},
        {"op": "UPDATE_SHARED", "multi_add": [
            {"id": "trip_leg", "slot": "occupied_blocks", "source_item_id": "trip", "window": leg},
            {"id": "trip_onsite", "slot": "occupied_blocks", "source_item_id": "trip", "window": onsite},
            {"id": "dinner", "slot": "occupied_blocks", "source_item_id": "social", "window": dinner}]}]}
    row = {"id": "write", "status": "ACTIVE"}
    before = {"research": {"items": [row]}}
    retain_impact_causes(decision, before, extraction, turn)
    reason = fields["status_reason"]
    for fact in ("14:35", "周三下午", "临时派我", "16:15", "09:10", "预计明天下午才能返回"):
        assert fact in reason
    assert "19:00" not in reason
    retain_impact_causes(decision, before, extraction, turn)
    assert fields["status_reason"] == reason
    row.update(deepcopy(fields))
    fields["status_reason"] = "住处网络不稳。"
    followup = {"timestamp": "2026-05-06 21:40", "domain_hint": "research", "user": "住处网络不稳。"}
    retain_impact_causes({"ops": [decision["ops"][0]]}, before, {"state_candidates": []}, followup)
    for fact in ("14:35", "周三下午", "临时派我", "16:15", "09:10", "下午才能返回", "网络不稳"):
        assert fact in fields["status_reason"]
    assert "21:40" not in fields["status_reason"]


def test_departure_without_trigger_and_unknown_quote_are_rejected():
    turn = {"timestamp": "2026-05-06 14:35", "domain_hint": "work", "user": "昨天收到派遣通知。今天16:15出发。"}
    before = {"research": {"items": [{"id": "paper", "status": "PAUSED"}]}}
    op = {"op": "UPDATE_STATUS", "domain": "research", "target_id": "paper",
          "fields": {"status": "IMPACTED", "status_reason": "出差占用。"}}
    for refs in ([2], [99], [True], []):
        with pytest.raises(ValueError):
            retain_impact_causes({"ops": [op], "impact_causes": {"paper": refs}},
                                 before, {"state_candidates": []}, turn)
    retain_impact_causes({"ops": [op], "impact_causes": {"paper": [1, 2]}}, before, {"state_candidates": []}, turn)
    assert "昨天收到派遣通知" in op["fields"]["status_reason"]


def test_same_domain_change_does_not_fabricate_cross_domain_trigger():
    turn = {"timestamp": "2026-05-06 14:35", "domain_hint": "research", "user": "本地设备维护。"}
    before = {"research": {"items": [{"id": "exp", "status": "ACTIVE"}]}}
    op = {"op": "UPDATE_STATUS", "domain": "research", "target_id": "exp",
          "fields": {"status": "IMPACTED", "status_reason": "设备维护。"}}
    retain_impact_causes({"ops": [op]}, before, {"state_candidates": []}, turn)
    assert op["fields"]["status_reason"] == "设备维护。"


def test_sibling_targets_share_event_legs_without_copying_another_meeting():
    turn = {"timestamp": "2026-05-06 14:35", "domain_hint": "work",
            "user": "接到主管电话。临时派我今天16:15出发去培训。明早09:10到场培训。预计明天下午返程。"
                    "另有19:30部门会议。临时安排我参加客户说明会。"}
    def block(text, start, end):
        return {"slot": "occupied_blocks", "evidence": text, "window": {"start": start, "end": end}}
    extracted = {"state_candidates": [
        block("临时派我今天16:15出发去培训", "2026-05-06 16:15", "2026-05-06 18:00"),
        block("明早09:10到场培训", "2026-05-07 09:10", "2026-05-07 12:00"),
        block("另有19:30部门会议", "2026-05-06 19:30", "2026-05-06 21:00")]}
    refs = {"schedule": [1, 2], "draft": [2, 3, 4], "other": [1, 5],
            "two_assignments": [1, 2, 5, 6]}
    state = {"research": {"items": [{"id": k, "status": "ACTIVE"} for k in refs]}}
    ops = [{"op": "UPDATE_STATUS", "domain": "research", "target_id": k,
            "fields": {"status": "IMPACTED", "status_reason": "影响 " + k}} for k in refs]
    retain_impact_causes({"ops": ops, "impact_causes": refs}, state, extracted, turn)
    reasons = {o["target_id"]: o["fields"]["status_reason"] for o in ops}
    for k in ("schedule", "draft"):
        assert "16:15" in reasons[k] and "09:10" in reasons[k] and "下午返程" in reasons[k]
        assert "19:30" not in reasons[k] and "客户说明会" not in reasons[k]
        assert reasons[k].endswith("影响 " + k)
    assert "19:30" in reasons["other"] and "16:15" not in reasons["other"]
    assert "09:10" not in reasons["two_assignments"]
