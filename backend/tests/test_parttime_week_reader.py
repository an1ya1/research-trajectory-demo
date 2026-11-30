import json
from unittest.mock import patch

import pytest

from backend.wiki_state.deepseek_client import DeepSeekClient, DeepSeekError
from backend.wiki_state.parttime_reader import (
    QueryCheckpoint, calendar_dates, check_external_draft, project_resources, selected_items,
)


def test_external_draft_checks_comparative_aliases_and_calendar_dates():
    stamp = "2026-12-31 21:00"
    records = [{"slot": "experiment_plan", "status": s, "title": t} for s, t in [
        ("STALE", "方案 X：OldFusion"), ("ACTIVE", "方案 Y：CurrentGate")]]
    assert calendar_dates(stamp)["2027-01-01"] == "周五"
    check_external_draft("方案 Y 已提交。预计 1月1日（周五）18:00 前提交。", stamp, "发给导师的进展", records)
    for text in ["单卡占用 9G，延迟较方案Ｘ减半。", "比 OldFusion 快一倍。", "预计1月1日（周四）交稿。",
                 "计划周四（2027-01-01）交稿。"]:
        with pytest.raises(ValueError):
            check_external_draft(text, stamp, "发给导师的进展", records)
    check_external_draft("从 OldFusion 切换为 CurrentGate。", stamp, "请回顾技术路线", records)


def save(path, content):
    path.parent.mkdir(exist_ok=True)
    path.write_text(content, encoding="utf-8")


def test_shared_schema_retry_and_resume_skip_all_successful_stages(tmp_path):
    client = DeepSeekClient("test", "test-model")
    req = {"user_query": "下一步？", "timestamp": "2026-12-04 21:45"}
    def session():
        return QueryCheckpoint(client, tmp_path, {"revision": 32}, req, save)
    def check(obj):
        if "ok" not in obj:
            raise ValueError("missing ok")
    with patch.object(client, "_complete", side_effect=['invalid JSON', '{"ok":1}', '{}']) as complete:
        route = {"stage": "route", **req}
        final = {"stage": "answer", **req}
        assert session().json("route", route, validate=check) == {"ok": 1}
        assert session().json("route", route, validate=check) == {"ok": 1}
        with pytest.raises(DeepSeekError, match="一次"):
            session().json("answer", final, validate=check)
        with pytest.raises(DeepSeekError, match="一次"):
            session().json("answer", final, validate=check)
        assert complete.call_count == 3
    log, = tmp_path.joinpath("read_checkpoints").glob("*.json")
    assert [r["stage"] for r in json.loads(log.read_text(encoding="utf-8"))["validation_failures"]] == ["route", "answer"]


def test_cosmetic_item_ids_and_resource_references_are_harmless():
    assert selected_items([" `new` ", "NEW", "gpu2"], {"New"}, {"GPU2"}) == ["New"]
    assert selected_items(None, {"New"}, {}) == []
    with pytest.raises(ValueError):
        selected_items(["retired"], {"New"}, {"GPU2"})


def test_resource_projection_is_audience_scoped_and_respects_the_clock():
    shared = {"single_slots": {"remaining_time_window": {"value": "在外地客户机房"}},
              "multi_slots": {"occupied_blocks": [
                  {"id": "old", "source_domain": "work", "status": "ACTIVE", "description": "已过期的会议",
                   "window": {"start": "2026-12-03 10:00", "end": "2026-12-03 16:00"}},
                  {"id": "trip", "source_domain": "work", "status": "ACTIVE", "description": "赴客户现场",
                   "window": {"start": "2026-12-05 08:30", "end": "2026-12-05 16:00"}}],
                  "compute_or_env_constraints": [
                  {"id": "gpu", "source_domain": "research", "source_item_id": "current", "status": "ACTIVE",
                   "description": "新方法已在后台运行"},
                  {"id": "old-gpu", "source_domain": "research", "source_item_id": "retired", "status": "ACTIVE",
                   "description": "旧方法曾预定的机器"}]}}
    def view(scope):
        return project_resources(shared, ("research",), scope, "2026-12-04 21:45", {"retired"}, set())
    progress, external, planning = (view(scope) for scope in ("progress", "external", "planning"))
    assert "occupied_blocks" not in progress
    assert list(progress["compute_or_env_constraints"]) == [{"description": "新方法已在后台运行", "id": "gpu"}]
    assert list(external["occupied_blocks"][0]) == ["window"]
    assert "remaining_time_window" not in external
    assert [r["id"] for r in planning["occupied_blocks"]] == ["trip"]
    assert planning["remaining_time_window"] == "在外地客户机房"


def test_open_external_draft_gets_impacted_deadline_without_other_domain_reason(tmp_path, monkeypatch):
    from backend.wiki_state.parttime_agents import StateAdjudicatedWikiAgent

    client = DeepSeekClient("test", "test-model")
    agent = StateAdjudicatedWikiAgent(client, tmp_path, anchored=True)
    state = {
        "revision": 3,
        "research": {"items": [
            {"id": "method", "slot": "experiment_plan", "status": "ACTIVE", "title": "门控模块",
             "content": "已提交五折运行", "updated_at": "2026-12-01 22:00"},
            {"id": "draft", "slot": "writing_milestone", "status": "IMPACTED", "title": "交第三章初稿",
             "content": "原定上午交稿", "superseded_by": None, "deadline": "2026-12-05 10:00",
             "status_reason": "被客户机房内部抢修占用"}]},
        "work": {"items": [{"id": "ticket", "status": "ACTIVE", "content": "公司工单明细"}]},
        "shared_resource": {"single_slots": {"current_active_domain": {"value": "research"}}, "multi_slots": {}},
    }
    monkeypatch.setattr(agent.engine, "snapshot", lambda: state)
    probe = {"timestamp": "2026-12-04 21:45", "query": "替我起草一段给导师的交稿说明"}
    replies = ['{"target_domain":"research","premise_references":[],"resource_scope":"external"}',
               '{"final_response":"老师您好，我计划周日下午提交。"}']
    with patch.object(client, "_complete", side_effect=replies) as complete:
        assert agent.answer(probe) == "老师您好，我计划周日下午提交。"
        assert [call.kwargs["stage"] for call in complete.call_args_list] == ["route", "answer"]
        messages = complete.call_args_list[-1].args[0]
        payload = json.loads(messages[1]["content"])
        assert [r["id"] for r in payload["items"]] == ["method"]
        assert payload["matched_premises"] == []
        assert payload["affected_deliverables"][0]["deadline"] == "2026-12-05 10:00"
        assert "客户机房内部抢修" not in str(messages)
        assert "公司工单明细" not in str(messages)
