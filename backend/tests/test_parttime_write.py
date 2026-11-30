from copy import deepcopy

import pytest

from backend.wiki_state.parttime_write import schedule_review_ids, validate_plan_decision, validate_plan_extraction
from backend.wiki_state.state_engine import StateEngine, project_ops, render_views


D = "2026-10-09 "
MORNING = D + "06:00"
AFTERNOON = D + "13:00"
PLAN = "计划采用新模型验证实验，今晚 18:00 到 21:00 把论文附录写完。"
EVENT = "我临时得加班，最早 20:00 才能离开。"
EVENING = {"start": D + "18:00", "end": D + "21:00"}
BLOCK = {"start": AFTERNOON, "end": D + "20:00"}


def add(slot, item_id, domain="research", evidence=PLAN, **more):
    item = {"id": item_id, "slot": slot, "title": item_id, "content": item_id, "cardinality": "multi",
            "evidence": evidence, "status": "ACTIVE", **more}
    return {"op": "ADD_ITEM", "domain": domain, "item": item}


def cand(domain, slot, evidence, **more):
    return {"target_domain": domain, "slot": slot, "summary": evidence, "evidence": evidence, **more}


def test_atomic_facet_extraction_and_persistence(tmp_path):
    turn = {"domain_hint": "research", "user": PLAN, "timestamp": MORNING}
    method = cand("research", "experiment_plan", PLAN)
    goal = cand("research", "writing_milestone", "把论文附录写完")
    schedule = cand("research", "schedule_commitment", "今晚 18:00 到 21:00", window=EVENING)
    with pytest.raises(ValueError, match="schedule_commitment"):
        validate_plan_extraction({"state_candidates": [method, cand("shared_resource", "time_window", PLAN)]}, turn)
    with pytest.raises(ValueError, match="writing_milestone"):
        validate_plan_extraction({"state_candidates": [method, schedule]}, turn)
    extraction = {"state_candidates": [method, goal, schedule]}
    validate_plan_extraction(extraction, turn)
    before = StateEngine(tmp_path).snapshot()
    ops = [add("experiment_plan", "method"), add("schedule_commitment", "night", window=EVENING)]
    after = project_ops(before, MORNING, PLAN, ops)
    with pytest.raises(ValueError, match="writing_milestone"):
        validate_plan_decision(before, after, extraction, {"ops": ops}, [])
    ops.append(add("writing_milestone", "appendix"))
    after = project_ops(before, MORNING, PLAN, ops)
    validate_plan_decision(before, after, extraction, {"ops": ops}, [])
    assert "`writing_milestone`" in render_views(after)["research"]
    assert "`schedule_commitment`" in render_views(after)["research"]
    for item in ("night", "appendix"):
        switch_ops = [{"op": "UPDATE_STATUS", "domain": "research", "target_id": item,
                       "fields": {"status": "STALE", "status_reason": "换了算法"}}]
        invalid = project_ops(after, AFTERNOON, "换了算法", switch_ops)
        with pytest.raises(ValueError, match="直接变更证据"):
            validate_plan_decision(after, invalid, {"state_candidates": [method]}, {"ops": switch_ops}, [])


def test_work_occupancy_compares_every_commitment_and_requires_a_causal_status_op(tmp_path):
    before = StateEngine(tmp_path).snapshot()
    plans = [add("schedule_commitment", "early", window={"start": D + "12:00", "end": AFTERNOON}),
             add("schedule_commitment", "evening", status="PAUSED", window=EVENING, status_reason="稍后接续",
                 checkpoint={"stopped_at": "准备完毕", "next_action": "继续执行", "estimated_effort": "一小时"}),
             add("schedule_commitment", "later", window={"start": BLOCK["end"], "end": D + "23:00"}),
             add("writing_milestone", "paper"), add("experiment_plan", "method")]
    before = project_ops(before, MORNING, PLAN, plans)
    extract = {"state_candidates": [cand("shared_resource", "occupied_blocks", EVENT, window=BLOCK)]}
    validate_plan_extraction(extract, {"domain_hint": "work", "user": EVENT, "timestamp": AFTERNOON})
    with pytest.raises(ValueError, match="occupied_blocks"):
        validate_plan_extraction({"state_candidates": []}, {"domain_hint": "work", "user": EVENT})
    ids = schedule_review_ids(before, extract, "work")
    assert ids == ["early", "evening", "later"]
    ops = [add("meeting", "work-meeting", domain="work", evidence=EVENT),
           {"op": "UPDATE_SHARED", "multi_add": [{"slot": "occupied_blocks", "id": "work-block",
            "description": "工作占用至20:00", "window": BLOCK, "source_domain": "work",
            "source_item_id": "work-meeting"}]}]
    review = [{"target_id": sid, "conflict": sid == "evening"} for sid in ids]
    after = project_ops(before, AFTERNOON, EVENT, ops)
    with pytest.raises(ValueError, match="逐一核对"):
        validate_plan_decision(before, after, extract, {"ops": ops, "schedule_review": review[1:]}, ids)
    with pytest.raises(ValueError, match="UPDATE_STATUS"):
        validate_plan_decision(before, after, extract, {"ops": ops, "schedule_review": review}, ids)
    ops.append({"op": "UPDATE_STATUS", "domain": "research", "target_id": "evening",
                "fields": {"status": "IMPACTED", "status_reason": "工作会议占用到20:00（work-block）"}})
    after = project_ops(before, AFTERNOON, EVENT, ops)
    validate_plan_decision(before, after, extract, {"ops": ops, "schedule_review": review}, ids)
    assert [r["status"] for r in after["research"]["items"]] == ["ACTIVE", "IMPACTED", "ACTIVE", "ACTIVE", "ACTIVE"]
    review_false = deepcopy(review)
    review_false[1]["conflict"] = False
    with pytest.raises(ValueError, match="window"):
        validate_plan_decision(before, after, extract, {"ops": ops, "schedule_review": review_false}, ids)

    erased = {"op": "REFINE_ITEM", "domain": "research", "target_id": "evening",
              "fields": {"window": {"start": BLOCK["end"], "end": D + "22:00"}}}
    rewritten = project_ops(before, AFTERNOON, EVENT, [*ops, erased])
    with pytest.raises(ValueError, match="原计划窗口"):
        validate_plan_decision(before, rewritten, extract, {"ops": [*ops, erased], "schedule_review": review}, ids)


def test_negated_and_closed_work_do_not_open_an_occupation(tmp_path):
    closed = {"domain_hint": "work", "timestamp": AFTERNOON, "user": "不用加班到 22:00 了，临时会议已经取消。"}
    validate_plan_extraction({"state_candidates": []}, closed)
    base = StateEngine(tmp_path).snapshot()
    base = project_ops(base, MORNING, PLAN, [add("schedule_commitment", "plan", window=EVENING),
            add("meeting", "meeting", domain="work")])
    old_block = {"slot": "occupied_blocks", "id": "block", "source_domain": "work",
                 "source_item_id": "meeting", "description": "下午工作占用", "window": BLOCK}
    base = project_ops(base, MORNING, PLAN, [{"op": "UPDATE_SHARED", "multi_add": [old_block]}])
    close_ops = [{"op": "UPDATE_SHARED", "multi_add": [{"slot": "occupied_blocks", "id": "block", "status": "DONE"}]}]
    closed_state = project_ops(base, AFTERNOON, closed["user"], close_ops)
    extraction = {"state_candidates": [cand("shared_resource", "occupied_blocks", closed["user"], occupancy_status="DONE")]}
    decision = {"ops": close_ops, "schedule_review": [{"target_id": "plan", "conflict": False}]}
    validate_plan_decision(base, closed_state, extraction, decision, ["plan"], closed)
    assert closed_state["research"]["items"][0]["status"] == "ACTIVE"
    assert closed_state["shared_resource"]["multi_slots"]["occupied_blocks"][0]["window"] == BLOCK


def test_normalized_windows_are_validated_against_source_timezone_and_domain(tmp_path):
    turn = {"domain_hint": "work", "timestamp": AFTERNOON, "user": EVENT}
    block = cand("shared_resource", "occupied_blocks", EVENT, window={k: v + "+08:00" for k, v in BLOCK.items()})
    with pytest.raises(ValueError, match="时区"):
        validate_plan_extraction({"state_candidates": [block]}, turn)
    block.update(window=BLOCK, source_domain="work", occupancy_status="ACTIVE")
    base = StateEngine(tmp_path).snapshot()
    ops = [add("task", "lab", evidence=EVENT),
           {"op": "UPDATE_SHARED", "multi_add": [{"slot": "occupied_blocks", "id": "lab-block",
            "description": "实验室占用", "window": BLOCK, "source_domain": "research", "source_item_id": "lab"}]}]
    after = project_ops(base, AFTERNOON, EVENT, ops)
    with pytest.raises(ValueError, match="来源 work"):
        validate_plan_decision(base, after, {"state_candidates": [block]}, {"ops": ops}, [], turn)


def test_current_work_block_cannot_bypass_required_impact_by_publishing_done(tmp_path):
    turn = {"domain_hint": "work", "timestamp": AFTERNOON, "user": EVENT}
    candidate = cand("shared_resource", "occupied_blocks", EVENT, window=BLOCK)
    extraction = {"state_candidates": [candidate]}
    validate_plan_extraction(extraction, turn)
    before = project_ops(StateEngine(tmp_path).snapshot(), MORNING, PLAN,
                         [add("schedule_commitment", "evening", window=EVENING)])
    ops = [add("meeting", "meeting", domain="work", evidence=EVENT),
           {"op": "UPDATE_SHARED", "multi_add": [{"slot": "occupied_blocks", "id": "block", "status": "DONE",
            "description": "工作占用", "window": BLOCK, "source_domain": "work", "source_item_id": "meeting"}]}]
    after = project_ops(before, AFTERNOON, EVENT, ops)
    decision = {"ops": ops, "schedule_review": [{"target_id": "evening", "conflict": False}]}
    with pytest.raises(ValueError, match="状态 ACTIVE"):
        validate_plan_decision(before, after, extraction, decision, ["evening"], turn)
