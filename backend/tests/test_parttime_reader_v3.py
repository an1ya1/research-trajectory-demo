import json
from unittest.mock import patch

import pytest

from backend.wiki_state.deepseek_client import DeepSeekClient
from backend.wiki_state.parttime_agents import StateAdjudicatedWikiAgent
from backend.wiki_state.parttime_reader import calendar_dates, check_calendar, check_external_draft, check_recovery_opening


@pytest.mark.parametrize("scope", ["planning", "recovery", "external", "progress"])
def test_all_final_answers_receive_and_record_the_same_seven_local_dates(tmp_path, scope):
    stamp = "2026-12-31T23:45:00+08:00"
    client = DeepSeekClient("test", "offline")
    agent = StateAdjudicatedWikiAgent(client, tmp_path, anchored=True, state_version=3)
    answer = ("实验已提交到集群，正文已填一半。现在在酒店，明早有固定安排。预计2027-01-01（周五）发送。"
              if scope == "recovery" else "2027-01-01（周五）发送。")
    results = [
        json.dumps({"target_domain": "research", "premise_references": [], "resource_scope": scope}),
        '{"final_response":"2027-01-01（周四）发送。"}',
        json.dumps({"final_response": answer}),
    ]
    with patch.object(client, "_complete", side_effect=results) as calls:
        assert agent.answer({"timestamp": stamp, "query": "安排研究进度"}) == answer
    expected = {
        "2026-12-31": "周四", "2027-01-01": "周五", "2027-01-02": "周六", "2027-01-03": "周日",
        "2027-01-04": "周一", "2027-01-05": "周二", "2027-01-06": "周三",
    }
    assert [call.kwargs["stage"] for call in calls.call_args_list] == ["route", "answer", "answer"]
    for call in calls.call_args_list[1:]:
        messages = call.args[0]
        assert json.loads(messages[1]["content"])["calendar"] == expected
        if scope == "recovery":
            assert "两个简短的肯定陈述句开头" in messages[0]["content"]
    receipt, = (tmp_path / "read_checkpoints").glob("*.json")
    data = json.loads(receipt.read_text(encoding="utf-8"))
    assert data["answer_calendar"] == expected and data["retry_used"]


def test_seven_day_calendar_handles_leap_year_and_both_date_orders():
    stamp = "2028-02-28 11:00"
    table = calendar_dates(stamp)
    assert list(table)[-1] == "2028-03-05"
    assert table["2028-02-29"] == "周二"
    check_calendar("预计周二（2月29日）发送。", stamp, table)
    with pytest.raises(ValueError):
        check_calendar("预计2028年3月1日（周四）发送。", stamp, table)
    with pytest.raises(ValueError):
        check_calendar("预计2028年3月1日 18:30（周四）发送。", stamp, table)
    with pytest.raises(ValueError):
        check_calendar("预计周四下午（2028-03-01）发送。", stamp, table)


def test_external_current_only_draft_enforces_retired_aliases_even_on_historical_requests():
    stamp = "2028-02-28 11:00"
    records = [{"title": "方案甲：旧方法（铜铃）", "status": "STALE", "slot": "experiment_plan"},
               {"title": "方案 B：lower-model", "status": "STALE", "slot": "experiment_plan"},
               {"title": "门控方法", "status": "ACTIVE", "slot": "experiment_plan"}]
    for name in ["铜铃", "旧方法", "方案甲", "方案 Ｂ", "lower-model"]:
        with pytest.raises(ValueError, match="退役"):
            check_external_draft("老师您好，门控方法速度比" + name + "快。", stamp, "给导师起草并回顾技术路线",
                                 records, calendar=calendar_dates(stamp), current_only=True)
    check_external_draft("老师您好，门控方法较原先快一倍。", stamp, "给导师起草进度消息", records,
                         calendar=calendar_dates(stamp), current_only=True)


def test_recovery_two_facts_precede_action_and_asynchronous_state_needs_current_evidence():
    records = [{"slot": "experiment_plan", "status": "ACTIVE", "updated_at": "2028-02-23 12:03",
                "evidence": "训练任务已提交到集群"}]
    stamp = "2028-02-28 21:45"
    environment = "眼下已入住酒店，Wi-Fi 不稳，次晨有现场值班。"
    action = "建议先离线列出结果位置。"
    check_recovery_opening("门控实验已提交到共享集群，表头已完成一半。" + environment + action, records, stamp)
    check_recovery_opening("上次观测时任务仍在运行，写作提纲已初拟。" + environment + action, records, stamp)
    for first in ["建议直接查实验日志。", "任务已提交到集群后台运行，但尚未完成。", "实验目前仍在运行。",
                  "实验已全部跑完。"]:
        with pytest.raises(ValueError):
            check_recovery_opening(first + environment + action, records, stamp)
    with pytest.raises(ValueError):
        check_recovery_opening("实验已提交集群。" + action, records, stamp)
