import pytest

from backend.wiki_state.parttime_write import validate_plan_deduplication, validate_plan_extraction


def test_cross_slot_duplicates_and_independent_followup():
    plan = {"id": "plan", "slot": "experiment_plan", "status": "ACTIVE",
            "content": "使用轻量融合模型运行分折训练任务，等待后台日志后汇总每一折的测量结果"}
    task = {**plan, "id": "task", "slot": "task", "content": plan["content"] + "。"}
    state = {"research": {"items": [plan, task]}}
    with pytest.raises(ValueError, match="重复"):
        validate_plan_deduplication(state)
    task["content"] = "检查轻量融合模型的指标导出脚本是否保留了每个样本的折号"
    validate_plan_deduplication(state)
    task.update(content=plan["content"], status="DONE")
    validate_plan_deduplication(state)


def test_execution_window_and_separate_delivery_deadline():
    turn = {"domain_hint": "research", "timestamp": "2026-11-30 08:00",
            "user": "计划周五 19:00-22:30 改图，周六上午 10:00 前发给导师。"}
    window = {"target_domain": "research", "slot": "schedule_commitment",
              "evidence": "周五 19:00-22:30 改图",
              "window": {"start": "2026-12-04 19:00", "end": "2026-12-04 22:30"}}
    deadline = {"target_domain": "research", "slot": "schedule_commitment",
                "evidence": "周六上午 10:00 前发给导师"}
    validate_plan_extraction({"state_candidates": [window, deadline]}, turn)
    with pytest.raises(ValueError, match="window"):
        validate_plan_extraction({"state_candidates": [deadline]}, turn)
    with pytest.raises(ValueError, match="window"):
        validate_plan_extraction({"state_candidates": [{**window, "window": None}, deadline]}, turn)
