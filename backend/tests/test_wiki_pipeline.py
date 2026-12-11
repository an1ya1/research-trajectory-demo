from copy import deepcopy

import pytest

from backend.llm_service import LLMError
from backend.wiki_state.agent import WikiStateAgent, live_model
from backend.wiki_state.state_engine import StateEngine


TIME = "2026-11-28T13:00:00+08:00"


def seed(engine):
    message = "更换采样器。"

    def add(domain, item_id, title, status, **changes):
        return {"op": "ADD_ITEM", "domain": domain,
                "item": {"id": item_id, "title": title, "content": title, "slot": "task",
                         "cardinality": "multi", "status": status, "evidence": message,
                         "status_reason": "发现偏差。", **changes}}

    ops = [
        add("research", "old", "均匀采样", "STALE", superseded_by="new"),
        add("research", "new", "分层采样", "PAUSED", checkpoint={
            "stopped_at": "已生成样本。", "next_action": "核对类别频数。", "estimated_effort": "10 分钟"}),
        add("work", "private", "客户合同编号 X291", "ACTIVE"),
        {"op": "UPDATE_SHARED", "single_updates": {"current_active_domain": "work"},
         "multi_add": [{"slot": "occupied_blocks", "id": "slot42", "source_domain": "work",
                        "source_item_id": "private", "description": "13:00–17:00 已经占用", "status": "ACTIVE"}]},
    ]
    engine.apply_turn(TIME, message, "", {}, {"ops": ops}, 0, "seed")


def test_opposite_domain_shares_occupancy_without_private_record(tmp_path):
    engine = StateEngine(tmp_path)
    seed(engine)
    calls = []

    def model(prompt, payload):
        calls.append(payload["stage"])
        assert "X291" not in str(payload)
        if payload["stage"] == "route":
            assert "items" not in payload
            return {"target_domain": "research"}
        if payload["stage"] == "audit":
            assert {r["id"] for r in payload["items"]} == {"old", "new"}
            return {"presuppositions": [], "matched_stale_or_impacted_ids": []}
        assert [r["id"] for r in payload["items"]] == ["new"]
        assert "均匀采样" not in str(payload)
        assert "13:00–17:00" in str(payload["shared_resource"])
        return {"selected_ids": ["new"], "final_response": "这段时间已占用，恢复后核对类别频数。"}

    result = WikiStateAgent(engine, model).query(TIME, "我的科研什么时候能继续？")
    assert result["query_analysis"]["premise_verdict"] == "SUPPORTED"
    assert result["selected_ids"] == ["new"]
    assert calls == ["route", "audit", "answer"]
    assert engine.snapshot()["revision"] == 1


def test_stale_premise_uses_recorded_reason_and_current_successor(tmp_path):
    engine = StateEngine(tmp_path)
    seed(engine)

    def audit_only(prompt, payload):
        assert payload["stage"] == "audit"
        return {"presuppositions": ["原采样器有效"], "matched_stale_or_impacted_ids": ["old"]}

    result = WikiStateAgent(engine, audit_only).query(TIME, "继续用原采样器？", "research")
    assert result["query_analysis"]["premise_verdict"] == "OUTDATED"
    assert result["selected_ids"] == ["old"]
    for evidence in ("发现偏差", "分层采样", "核对类别频数"):
        assert evidence in result["final_response"]


@pytest.mark.parametrize("stage,bad_id", [("audit", "new"), ("answer", "old"), ("answer", "private")])
def test_scoped_ids_checked_in_code(tmp_path, stage, bad_id):
    engine = StateEngine(tmp_path)
    seed(engine)

    def model(prompt, payload):
        if payload["stage"] == "audit":
            return {"presuppositions": [], "matched_stale_or_impacted_ids": [bad_id] if stage == "audit" else []}
        return {"selected_ids": [bad_id], "final_response": "执行未授权操作。"}

    with pytest.raises(LLMError):
        WikiStateAgent(engine, model).query(TIME, "下一步是什么？", "research")


def test_write_validates_evidence_and_retries_without_model(tmp_path):
    engine = StateEngine(tmp_path)
    message = "我要检查脚本。"
    candidate = {"target_domain": "research", "slot": "task", "summary": "核查脚本",
                 "evidence": "我要检查代码。", "potential_invalidation": False}
    extraction = {"detected_domain": "research", "state_candidates": [candidate],
                  "domain_switch": {"occurred": False, "from_domain": None, "to_domain": None}}
    stages = []

    def model(prompt, payload):
        stages.append(payload["stage"])
        if payload["stage"] == "extract":
            return deepcopy(extraction)
        return {"ops": [{"op": "ADD_ITEM", "domain": "research", "item": {
            "id": "task1", "slot": "task", "cardinality": "multi", "title": "检查脚本",
            "content": "检查脚本", "status": "ACTIVE", "evidence": message}}], "reasoning": "新任务"}

    agent = WikiStateAgent(engine, model)
    with pytest.raises(LLMError):
        agent.write(TIME, message, turn_id="event1")
    assert engine.snapshot()["revision"] == 0
    # 校验失败会自动带反馈重抽一次；两次都失败才报错，且不落盘。
    assert stages == ["extract", "extract"]
    candidate["evidence"] = message
    committed = agent.write(TIME, message, turn_id="event1")
    assert agent.write(TIME, message, turn_id="event1") == committed
    assert stages == ["extract", "extract", "extract", "adjudicate"]


def test_missing_credentials_are_explicit(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(LLMError, match="OPENAI_API_KEY"):
        live_model("schema", {})
