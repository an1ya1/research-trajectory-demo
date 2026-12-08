"""v5 外发三刀：日历允许已发生日期、占用因果脱敏保留、IMPACTED 承诺附入外发输入。"""

import pytest

from backend.wiki_state import parttime_reader


TS = "2026-12-18 00:02"
CAL = parttime_reader.calendar_dates(TS)


def test_external_calendar_rejects_past_by_default():
    text = "我周四 12月17日 18:00 开始替班急诊大夜班。"
    with pytest.raises(ValueError, match="超出七天日历范围"):
        parttime_reader.check_external_draft(text, TS, "给科主任写替班安排", [], calendar=CAL, current_only=True)


def test_external_calendar_v5_allows_past_with_weekday_check():
    text = "我周四 12月17日 18:00 开始替班急诊大夜班，周五 08:00 结束。"
    parttime_reader.check_external_draft(text, TS, "给科主任写替班安排", [], calendar=CAL,
                                         current_only=True, allow_past=True)


def test_external_calendar_v5_still_checks_weekday():
    text = "我周一 12月17日 18:00 开始替班。"  # 2026-12-17 是周四
    with pytest.raises(ValueError, match="星期不符"):
        parttime_reader.check_external_draft(text, TS, "给科主任写替班安排", [], calendar=CAL,
                                             current_only=True, allow_past=True)


SHARED = {
    "single_slots": {"current_active_domain": {"value": "work"}},
    "multi_slots": {
        "occupied_blocks": [
            {"id": "occ_night", "status": "ACTIVE",
             "description": "替发烧同事连值急诊大夜班，占用周四18:00至周五08:00",
             "window": {"start": "2026-12-17T18:00:00", "end": "2026-12-18T08:00:00"}},
        ],
        "compute_or_env_constraints": [
            {"id": "env_net", "status": "ACTIVE", "source_domain": "work",
             "description": "急诊值班地点内网无法连接课题组机器，实验室 GPU 与工作站算力不可达"},
        ],
    },
}


def test_external_projection_v4_drops_occupation_description():
    res = parttime_reader.project_resources(SHARED, ("research",), "external", TS, {}, set(),
                                            external_redaction=True)
    blocks = res.get("occupied_blocks", [])
    assert blocks and all("description" not in b for b in blocks)


def test_external_projection_v5_keeps_redacted_causal_description():
    res = parttime_reader.project_resources(SHARED, ("research",), "external", TS, {}, set(),
                                            external_redaction=True, keep_causal_description=True)
    blocks = res.get("occupied_blocks", [])
    assert blocks and "description" in blocks[0]
    desc = blocks[0]["description"]
    assert "18:00" in desc or "周四" in desc  # 时段因果保留
    assert "急诊" not in desc and "同事" not in desc  # 业务细节仍被脱敏


def test_external_projection_v5_redacts_network_constraint():
    # 网络约束 source_domain=work；科研外发须 cross_domain 路由才可见（隔离设计）。
    res = parttime_reader.project_resources(SHARED, ("research", "work"), "external", TS, {}, set(),
                                            external_redaction=True, keep_causal_description=True)
    env = res.get("compute_or_env_constraints", [])
    assert env and "科研计算环境" in env[0]["description"]
    assert "值班地点" not in env[0]["description"]
