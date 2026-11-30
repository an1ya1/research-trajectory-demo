from copy import deepcopy

import pytest

from backend.wiki_state.parttime_capacity import (
    deadline_review_ids, validate_capacity_decision, validate_capacity_extraction,
)
from backend.wiki_state.state_engine import StateEngine, project_ops


def test_point_deliverable_is_distinct_from_last_preparation_window(tmp_path):
    turn = {"timestamp": "2026-11-30 08:00", "domain_hint": "research",
            "user": "周五晚准备写摘要，周六上午 10:00 前把论文初稿发给导师。"}
    due = "2026-12-05T10:00:00"
    candidate = {"target_domain": "research", "slot": "writing_milestone", "deadline": due}
    extraction = {"state_candidates": [candidate]}
    validate_capacity_extraction(extraction, turn)
    with pytest.raises(ValueError, match="deadline=2026-12-05"):
        validate_capacity_extraction({"state_candidates": [{**candidate, "slot": "schedule_commitment"}]}, turn)
    with pytest.raises(ValueError, match="deadline=2026-12-05"):
        validate_capacity_extraction({"state_candidates": [{**candidate, "deadline": "2026-12-04 10:00"}]}, turn)
    state = StateEngine(tmp_path).snapshot()
    with pytest.raises(ValueError, match="独立 writing_milestone"):
        validate_capacity_decision(state, state, extraction, {"ops": []}, turn)


def test_each_day_of_a_trip_has_its_own_start():
    turn = {"timestamp": "2026-12-31 15:10", "domain_hint": "work",
            "user": "今晚 17:20 乘车出差，明早 8:45 去现场，预计下午返程。"}
    first = {"target_domain": "shared_resource", "slot": "occupied_blocks",
             "window": {"start": "2026-12-31 17:20", "end": "2026-12-31 22:00"}}
    second = {**first, "window": {"start": "2027-01-01 08:45", "end": "2027-01-01 12:00"}}
    validate_capacity_extraction({"state_candidates": [first, second]}, turn)
    with pytest.raises(ValueError, match="2027-01-01T08:45"):
        validate_capacity_extraction({"state_candidates": [first]}, turn)


def test_deadline_overlap_and_later_network_observation_are_separate_writes(tmp_path):
    before = StateEngine(tmp_path).snapshot()
    plan = "准备交论文初稿"
    start = {"id": "draft", "slot": "writing_milestone", "cardinality": "multi", "status": "ACTIVE",
             "title": plan, "content": plan, "evidence": plan, "deadline": "2027-01-01 10:00"}
    before = project_ops(before, "2026-12-30 08:00", plan, [
        {"op": "ADD_ITEM", "domain": "research", "item": start},
        {"op": "ADD_ITEM", "domain": "research", "item": {**start, "id": "later", "deadline": "2027-01-03 14:00"}},
        {"op": "UPDATE_SHARED", "single_updates": {"remaining_time_window": "周四晚在家写作"}}])
    event = {"timestamp": "2026-12-31 15:00", "domain_hint": "work", "user": "明早到现场"}
    extraction = {"state_candidates": [{"target_domain": "shared_resource", "slot": "occupied_blocks"}]}
    assert deadline_review_ids(before, extraction, event) == ["draft", "later"]
    block = {"slot": "occupied_blocks", "id": "site", "status": "ACTIVE", "description": "次日客户现场至下午",
             "source_domain": "work", "source_item_id": "visit", "window": {"start": "2027-01-01 08:45", "end": "2027-01-01 12:00"}}
    work = {"id": "visit", "slot": "task", "cardinality": "multi", "status": "ACTIVE",
            "title": "现场", "content": "工作驻场", "evidence": "明早到现场"}
    impact = {"op": "UPDATE_STATUS", "domain": "research", "target_id": "draft",
              "fields": {"status": "IMPACTED", "status_reason": "出差及次日 08:45 现场至下午，挤压交稿窗口 site"}}
    ops = [{"op": "ADD_ITEM", "domain": "work", "item": work},
           {"op": "UPDATE_SHARED", "single_updates": {"remaining_time_window": "临时出差，次日 08:45 现场至下午"},
            "multi_add": [block]}, impact]
    review = [{"target_id": "draft", "conflict": True}, {"target_id": "later", "conflict": False}]
    decision = {"ops": ops, "schedule_review": review}
    state = project_ops(before, event["timestamp"], event["user"], ops)
    validate_capacity_decision(before, state, extraction, decision, event)
    assert state["research"]["items"][1]["status"] == "ACTIVE"
    omitted = project_ops(before, event["timestamp"], event["user"], ops[:-1])
    with pytest.raises(ValueError, match="IMPACTED"):
        validate_capacity_decision(before, omitted, extraction, decision, event)
    removed_update = deepcopy(state)
    removed_update["shared_resource"]["single_slots"] = before["shared_resource"]["single_slots"]
    with pytest.raises(ValueError, match="remaining_time_window"):
        validate_capacity_decision(before, removed_update, extraction, decision, event)

    observed = {"timestamp": "2026-12-31 22:00", "domain_hint": "research",
                "user": "刚住进酒店，Wi-Fi 不稳，睡前看看论文。"}
    with pytest.raises(ValueError, match="抽取 shared_resource.remaining_time_window"):
        validate_capacity_extraction({"state_candidates": []}, observed)
    reason = impact["fields"]["status_reason"] + "；已到酒店，Wi-Fi 不稳。"
    arrival_ops = [{**impact, "fields": {"status": "IMPACTED", "status_reason": reason}},
                   {"op": "UPDATE_SHARED", "single_updates": {
                       "remaining_time_window": "已到酒店，Wi-Fi 不稳，只余睡前碎片；次日 08:45 起须到现场至下午。"}}]
    no_new_work = {"state_candidates": [{"target_domain": "shared_resource", "slot": "compute_or_env_constraints"}]}
    assert deadline_review_ids(state, no_new_work, observed) == []
    updated = project_ops(state, observed["timestamp"], observed["user"], arrival_ops)
    validate_capacity_decision(state, updated, no_new_work, {"ops": arrival_ops}, observed)
    with pytest.raises(ValueError, match="网络约束"):
        validate_capacity_decision(state, state, no_new_work, {"ops": []}, observed)


def test_lost_prerequisite_and_short_remainder_are_specific_to_same_document():
    turn = {"domain_hint": "work", "user": "明早出差", "timestamp": "2027-01-08 19:00"}
    window = {"start": "2027-01-09 08:00", "end": "2027-01-09 09:00"}
    due = {"id": "draft", "title": "交《数据说明》", "slot": "writing_milestone",
           "deadline": "2027-01-09 10:00", "status": "ACTIVE"}
    other = {**due, "id": "unrelated", "title": "交《模型说明》"}
    prep = {"id": "prep", "title": "撰写《数据说明》，需要连续 60 分钟",
            "slot": "schedule_commitment", "window": window, "status": "ACTIVE"}
    occupied = {"id": "trip", "source_domain": "work", "source_item_id": "onsite", "status": "ACTIVE",
                "slot": "occupied_blocks", "window": {**window, "end": "2027-01-09 09:55"}}
    before = {"research": {"items": [due, other, prep]},
              "shared_resource": {"single_slots": {}, "multi_slots": {"occupied_blocks": []}}}
    after = deepcopy(before)
    after["shared_resource"]["multi_slots"]["occupied_blocks"] = [occupied]
    review = [{"target_id": item["id"], "conflict": False} for item in (due, other)]
    decision = {"ops": [{"op": "UPDATE_SHARED", "multi_add": [occupied]}], "schedule_review": review}
    with pytest.raises(ValueError, match="draft 的截止点或前置"):
        validate_capacity_decision(before, after, {"state_candidates": []}, decision, turn)
    review[0]["conflict"] = True
    after["research"]["items"][0].update(status="IMPACTED", status_reason="原写作窗口被 trip 占用，交付前仅余五分钟。")
    after["shared_resource"]["single_slots"]["remaining_time_window"] = {
        "value": "出差占用至 09:55", "updated_at": turn["timestamp"]}
    validate_capacity_decision(before, after, {"state_candidates": []}, decision, turn)
    # With a full hour available after work, the original estimate remains feasible.
    occupied["window"]["end"] = "2027-01-09 09:00"
    after["research"]["items"][0] = due
    review[0]["conflict"] = False
    validate_capacity_decision(before, after, {"state_candidates": []}, decision, turn)
