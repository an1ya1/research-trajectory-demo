from copy import deepcopy

import pytest

from backend.wiki_state.agent import _validate_extraction
from backend.wiki_state.parttime_release import resolve
from backend.wiki_state.parttime_write import validate_plan_decision, validate_plan_extraction
from backend.wiki_state.state_engine import _initial, project_ops


WINDOW = {"start": "2027-05-14T19:30:00", "end": "2027-05-14T20:30:00"}
TASK = "图书编目培训"


def state_with_reservation(domain="work", slot="task"):
    item = {"id": "catalogue_training", "slot": slot, "cardinality": "multi",
            "title": TASK, "content": "今晚我要全程参加图书编目培训。", "status": "ACTIVE",
            "evidence": TASK}
    if slot == "schedule_commitment":
        item["window"] = WINDOW
    return project_ops(_initial(), "2027-05-13 12:30", TASK, [
        {"op": "ADD_ITEM", "domain": domain, "item": item},
        {"op": "UPDATE_SHARED", "single_updates": {"remaining_time_window":
            "周五19:30–20:30被图书编目培训占用（calendar_3），不可用；周六09:00–10:00可以约。"},
         "multi_add": [{"slot": "occupied_blocks", "id": "calendar_3", "status": "ACTIVE",
                        "description": TASK, "source_domain": domain, "source_item_id": item["id"],
                        "window": WINDOW}]}])


def turn(text, route="work"):
    return {"user": text, "timestamp": "2027-05-14 17:00", "domain_hint": route}


@pytest.mark.parametrize("text", [
    "今晚的编目培训由同事负责，我不用参加。",
    "负责人来信了。今晚的编目培训由同事接手，我不用去了。",
    "今晚的编目培训同事替我去。",
    "组织方刚确认，上周给我排的那场编目培训已经取消，我那一小时空出来了。",
])
def test_frees_exact_reservation_using_its_original_id_and_provenance(text):
    old = state_with_reservation()
    event = turn(text)
    candidate, ops = resolve(old, event, "work")
    extract = {"detected_domain": "work", "domain_switch": {"occurred": False},
               "state_candidates": [candidate]}
    _validate_extraction(extract, text)
    validate_plan_extraction(extract, event)
    new = project_ops(old, event["timestamp"], text, ops)
    validate_plan_decision(old, new, extract, {"ops": ops, "schedule_review": []}, [], event)
    block, = new["shared_resource"]["multi_slots"]["occupied_blocks"]
    assert (block["id"], block["status"], block["source_item_id"], block["window"]) == (
        "calendar_3", "DONE", "catalogue_training", WINDOW)
    summary = new["shared_resource"]["single_slots"]["remaining_time_window"]["value"]
    assert "周六09:00–10:00可以约" in summary
    assert "个人占用已解除" in summary and "不可用" not in summary
    assert resolve(new, event, "work") is None
    assert old["shared_resource"]["multi_slots"]["occupied_blocks"][0]["status"] == "ACTIVE"
    assert new["work"]["items"][0]["status"] == "ACTIVE"  # The team still does the work.


@pytest.mark.parametrize("text", [
    "如果今晚的编目培训由同事负责，我不用参加。",
    "今晚的编目培训同事替我去？",
    "今晚的编目培训由同事接手，但我仍要参加。",
    "今晚的编目培训有可能由同事负责，我不用参加。",
    "今晚的编目培训由我接手，我要全程参加。",
    "同事说：“今晚的编目培训由同事负责，我不用参加。”",
    "明晚的编目培训同事替我去。",
    "今天上午的编目培训同事替我去。",
    "今晚的数据归档同事替我去。",
    "那场活动已经取消。",
    "今晚的编目培训尚未取消。",
    "今晚的编目培训取消了吗？",
    "今晚的编目培训同事替我去通知大家。",
    "今晚的编目培训同事替我去。更正，最后还是我去。",
    "今晚的编目培训已取消，但是要等正式通知。",
])
def test_conditional_or_unmatched_evidence_does_not_release(text):
    assert resolve(state_with_reservation(), turn(text), "work") is None


def test_ambiguous_name_and_overlapping_unrelated_blocks():
    old = state_with_reservation()
    blocks = old["shared_resource"]["multi_slots"]["occupied_blocks"]
    other = {**deepcopy(blocks[0]), "id": "another"}
    blocks.append(other)
    event = turn("今晚的编目培训同事替我去。")
    assert resolve(old, event, "work") is None
    other["description"] = "值班"
    other["source_item_id"] = "front_desk"
    old["work"]["items"].append({**old["work"]["items"][0], "id": "front_desk", "title": "值班"})
    _, ops = resolve(old, event, "work")
    new = project_ops(old, event["timestamp"], event["user"], ops)
    assert [(b["id"], b["status"]) for b in new["shared_resource"]["multi_slots"]["occupied_blocks"]] == [
        ("calendar_3", "DONE"), ("another", "ACTIVE")]
    assert "该时段可用" not in new["shared_resource"]["single_slots"]["remaining_time_window"]["value"]


def test_keeps_unstructured_capacity_notes_including_concurrent_obligations():
    old = state_with_reservation()
    note = "19:30–20:30 培训（calendar_3），另有接待窗口。网络不稳，带宽仅 10 Mbps。"
    old["shared_resource"]["single_slots"]["remaining_time_window"]["value"] = note
    event = turn("今晚的编目培训同事替我去。")
    _, ops = resolve(old, event, "work")
    new = project_ops(old, event["timestamp"], event["user"], ops)
    assert note in new["shared_resource"]["single_slots"]["remaining_time_window"]["value"]


def test_research_commitment_closure_is_directly_evidenced():
    old = state_with_reservation("research", "schedule_commitment")
    event = turn("今晚的编目培训同事替我去。", "research")
    candidates, ops = resolve(old, event, "research")
    extract = {"detected_domain": "research", "domain_switch": {"occurred": False},
               "state_candidates": candidates}
    _validate_extraction(extract, event["user"])
    new = project_ops(old, event["timestamp"], event["user"], ops)
    validate_plan_decision(old, new, extract, {"ops": ops, "schedule_review": []}, [], event)
    assert new["research"]["items"][0]["status"] == "STALE"
