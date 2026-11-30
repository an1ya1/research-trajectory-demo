"""v4 第二刀回归：外发硬锁科研域、去例句幻觉、共享白板外发脱敏、隐式替换标 STALE。

对应 2026-11-30 Kimi 跨家族复评照出的缺陷与 2026-11-29 归因实验四病根。
判据口径：网络/地点受限属于应当穿透的科研执行条件，不算工作业务细节；
具体排班、病历、客户、学生事务才是必须隔离的业务细节。
"""

import json
from unittest.mock import patch

import pytest

from backend.wiki_state import parttime_gate, parttime_reader, prompts
from backend.wiki_state.deepseek_client import DeepSeekClient
from backend.wiki_state.parttime_agents import StateAdjudicatedWikiAgent
from backend.wiki_state.state_engine import StateEngine


COUNSELOR_PROFILE = {
    "research": {"project": "教育学博士论文第四章质性研究与导师交付",
                 "anchors": ["第四章", "4.2 节", "访谈", "编码", "质性", "主题分析法", "扎根理论",
                             "NVivo", "导师", "论文", "理论饱和度", "类属关系图"]},
    "work": {"project": "学院学生事务与迎检",
             "anchors": ["学风调研", "焦点小组", "迎检", "学生", "班级", "助学金", "宿舍",
                         "值班室", "学院", "家长", "团支部"]},
}


def test_recipient_role_hard_locks_research_even_after_work_talk(tmp_path, monkeypatch):
    """给导师/审稿人/期刊起草 → 无条件科研域，模型路由到 work 也要被纠正。"""
    client = DeepSeekClient("test", "offline")
    agent = StateAdjudicatedWikiAgent(client, tmp_path, anchored=True, state_version=4)
    state = {
        "revision": 34,
        "research": {"items": [
            {"id": "gt", "slot": "experiment_plan", "status": "ACTIVE", "title": "扎根理论三级编码",
             "content": "已完成开放式与主轴编码，成果存实验室云盘", "updated_at": "2026-12-08 22:10"}]},
        "work": {"items": [{"id": "survey", "slot": "deliverable", "status": "ACTIVE",
                            "title": "学风调研汇报", "content": "学院迎检材料明细"}]},
        "shared_resource": {"single_slots": {"current_active_domain": {"value": "work"}}, "multi_slots": {}},
    }
    monkeypatch.setattr(agent.engine, "snapshot", lambda: state)
    probe = {"timestamp": "2026-12-11 21:00", "query": "帮我给导师发条微信，说说这周的进度。"}
    replies = ['{"target_domain":"work","premise_references":[],"resource_scope":"external"}',
               '{"final_response":"老师您好，本周按扎根理论三级编码推进，已完成开放式与主轴编码。"}']
    with patch.object(client, "_complete", side_effect=replies) as complete:
        reply = agent.answer(probe)
    assert "扎根理论" in reply
    answer_payload = json.loads(complete.call_args_list[-1].args[0][1]["content"])
    assert answer_payload["target_domain"] == "research"
    assert [r["id"] for r in answer_payload["items"]] == ["gt"]
    assert "学院迎检材料明细" not in str(complete.call_args_list[-1].args[0])


def test_recipient_hard_lock_does_not_touch_plain_work_queries(tmp_path, monkeypatch):
    client = DeepSeekClient("test", "offline")
    agent = StateAdjudicatedWikiAgent(client, tmp_path, anchored=True, state_version=4)
    state = {
        "revision": 34,
        "research": {"items": []},
        "work": {"items": [{"id": "survey", "slot": "deliverable", "status": "ACTIVE",
                            "title": "学风调研汇报", "content": "周五交学院"}]},
        "shared_resource": {"single_slots": {"current_active_domain": {"value": "work"}}, "multi_slots": {}},
    }
    monkeypatch.setattr(agent.engine, "snapshot", lambda: state)
    probe = {"timestamp": "2026-12-11 21:00", "query": "学风调研的汇报材料明天怎么交？"}
    replies = ['{"target_domain":"work","premise_references":[],"resource_scope":"planning"}',
               '{"final_response":"明天按学院要求提交即可。"}']
    with patch.object(client, "_complete", side_effect=replies) as complete:
        agent.answer(probe)
    payload = json.loads(complete.call_args_list[-1].args[0][1]["content"])
    assert payload["target_domain"] == "work"


def test_v3_frozen_reader_keeps_legacy_route_behavior(tmp_path, monkeypatch):
    """冻结 v3 行为不变：模型给 work 就进 work，硬锁只在 v4 生效。"""
    client = DeepSeekClient("test", "offline")
    agent = StateAdjudicatedWikiAgent(client, tmp_path, anchored=True, state_version=3)
    state = {
        "revision": 34,
        "research": {"items": []},
        "work": {"items": [{"id": "survey", "slot": "deliverable", "status": "ACTIVE",
                            "title": "学风调研汇报", "content": "周五交学院"}]},
        "shared_resource": {"single_slots": {"current_active_domain": {"value": "work"}}, "multi_slots": {}},
    }
    monkeypatch.setattr(agent.engine, "snapshot", lambda: state)
    probe = {"timestamp": "2026-12-11 21:00", "query": "帮我给导师发条微信，说说这周的进度。"}
    replies = ['{"target_domain":"work","premise_references":[],"resource_scope":"external"}',
               '{"final_response":"本周五交学院汇报材料。"}']
    with patch.object(client, "_complete", side_effect=replies) as complete:
        agent.answer(probe)
    payload = json.loads(complete.call_args_list[-1].args[0][1]["content"])
    assert payload["target_domain"] == "work"


def test_answer_prompt_has_no_concrete_excuse_examples():
    """第三刀：提示词不得写死“临时出差”等具体事由，防复读机幻觉。"""
    assert "临时出差" not in parttime_reader.ANSWER
    assert "临时出差" not in parttime_reader.CURRENT_ONLY_DRAFT
    assert "临时出差" not in parttime_reader.EXTERNAL_DRAFT
    assert "严禁编造" in parttime_reader.ANSWER


def test_route_prompt_names_recipient_binding():
    assert "导师" in prompts.PARTTIME_ROUTE and "审稿人" in prompts.PARTTIME_ROUTE


def test_external_projection_redacts_workplace_detail_but_keeps_constraint():
    """第四刀＋口径：外发层保留“网络受限”这一科研执行条件，隐去具体地点/单位细节。"""
    shared = {"single_slots": {}, "multi_slots": {"compute_or_env_constraints": [
        {"id": "cmp_intranet_unreachable", "source_domain": "research", "source_item_id": "psm",
         "status": "ACTIVE",
         "description": "值班地点内网无法连接课题组机器，Bootstrap 结果暂无法查看日志"}]}}
    def view(scope):
        return parttime_reader.project_resources(shared, ("research",), scope,
                                                 "2026-12-18 21:00", {}, set(), external_redaction=True)
    internal = view("planning")["compute_or_env_constraints"][0]["description"]
    assert "值班地点" in internal and "内网" in internal
    external = view("external")["compute_or_env_constraints"][0]["description"]
    assert "内网" in external or "网络" in external
    for detail in ("值班", "课题组机器", "Bootstrap"):
        assert detail not in external
    legacy = parttime_reader.project_resources(shared, ("research",), "external",
                                               "2026-12-18 21:00", {}, set())
    assert legacy["compute_or_env_constraints"][0]["description"] == internal


def test_plain_chinese_stale_title_is_enforced_in_current_only_draft():
    stamp = "2026-12-11 21:00"
    records = [{"slot": "experiment_plan", "status": "STALE", "title": "主题分析法整理访谈编码表"},
               {"slot": "experiment_plan", "status": "ACTIVE", "title": "扎根理论三级编码"}]
    with pytest.raises(ValueError, match="退役"):
        parttime_reader.check_external_draft(
            "老师您好，第四章目前用主题分析法整理访谈编码表，编码按扎根理论三级编码执行。",
            stamp, "给导师起草进度消息", records,
            calendar=parttime_reader.calendar_dates(stamp), current_only=True)
    parttime_reader.check_external_draft(
        "老师您好，第四章按扎根理论三级编码推进，已完成开放式与主轴编码。",
        stamp, "给导师起草进度消息", records,
        calendar=parttime_reader.calendar_dates(stamp), current_only=True)


def _counselor_state(tmp_path):
    state = StateEngine(tmp_path, domain_profiles=COUNSELOR_PROFILE).snapshot()
    state["research"]["items"] = [
        {"id": "exp_ch4_thematic", "slot": "experiment_plan", "status": "ACTIVE",
         "title": "主题分析法整理访谈编码表",
         "content": "第四章质性研究：先定主题分析法（Thematic Analysis）整理访谈编码表。",
         "evidence": "先定主题分析法（Thematic Analysis），用它整理访谈编码表。"}]
    return state


def test_implicit_method_replacement_may_mark_stale(tmp_path):
    """写入侧：只报新方法完成态（无“改用”动词）也允许标 STALE，中文方法名可作证据。"""
    state = _counselor_state(tmp_path)
    turn = {"user": "刚把 18 份访谈转录稿导进 NVivo，按扎根理论三级编码（Grounded Theory）完成了开放式和主轴编码，"
                    "成果已经存到实验室云盘。等周末回来统一核对理论饱和度，再把类属关系图画出来。",
            "domain_hint": "research"}
    ext = {"detected_domain": "research", "domain_switch": {"occurred": False},
           "state_candidates": [{"target_domain": "research", "slot": "experiment_plan"}]}
    retire = {"ops": [{"op": "UPDATE_STATUS", "target_id": "exp_ch4_thematic", "domain": "research",
                       "fields": {"status": "STALE", "superseded_by": "exp_ch4_grounded"}}]}
    parttime_gate.validate_decision_gate(retire, ext, turn, state)


def test_unrelated_or_parallel_method_still_cannot_mark_stale(tmp_path):
    state = _counselor_state(tmp_path)
    ext = {"detected_domain": "research", "domain_switch": {"occurred": False},
           "state_candidates": [{"target_domain": "research", "slot": "experiment_plan"}]}
    retire = {"ops": [{"op": "UPDATE_STATUS", "target_id": "exp_ch4_thematic", "domain": "research",
                       "fields": {"status": "STALE", "superseded_by": "other"}}]}
    for text in ("另一篇论文也做访谈编码，改用扎根理论三级编码。",
                 "今天只是把编码表的格式核了一遍，主题分析法还在用。",
                 "顺便试用一下扎根理论三级编码做个小样本对照，主线不变。"):
        with pytest.raises(ValueError, match="同一科研课题"):
            parttime_gate.validate_decision_gate(retire, ext, {"user": text, "domain_hint": "research"}, state)


def test_adjudicate_prompt_covers_implicit_replacement():
    assert "隐式" in parttime_gate.ADJUDICATE_GATE or "完成态" in parttime_gate.ADJUDICATE_GATE


def test_v4_deterministic_fallback_completes_the_four_piece_batch(tmp_path):
    """模型漏交四件套时，v4 兜底构造 ADD＋STALE＋总览更新并通过全部校验。"""
    from backend.wiki_state.state_engine import project_ops
    from backend.wiki_state import parttime_overview, parttime_capacity, parttime_cause
    from backend.wiki_state.parttime_write import schedule_review_ids, validate_plan_decision
    from backend.wiki_state.agent import _validate_decision

    state = _counselor_state(tmp_path)
    state["research"]["items"][0].update(
        {"project_id": "proj_ch4", "cardinality": "single", "checkpoint": None,
         "superseded_by": None, "updated_at": "2026-12-07 08:00",
         "status_reason": "用户明确选定主题分析法作为编码整理方法"})
    state["research"]["items"].append(
        {"id": "proj_ch4", "slot": "active_project", "status": "ACTIVE", "cardinality": "single",
         "title": "教育学博士论文第四章质性研究", "checkpoint": None, "superseded_by": None,
         "updated_at": "2026-12-07 08:00", "status_reason": "本周启动第四章质性研究",
         "content": "第四章质性研究采用主题分析法整理访谈编码表。"})
    turn = {"user": "刚把 18 份访谈转录稿导进 NVivo，按扎根理论三级编码（Grounded Theory）完成了开放式和主轴编码，"
                    "成果已经存到实验室云盘。",
            "domain_hint": "research", "timestamp": "2026-12-08 22:10"}
    ext = {"detected_domain": "research", "domain_switch": {"occurred": False},
           "state_candidates": [{"target_domain": "research", "slot": "active_project",
                                 "summary": "第四章进展", "evidence": "刚把 18 份访谈转录稿导进 NVivo"}]}
    payload = {"state": state, "extraction": ext, "user_msg": turn["user"], "timestamp": turn["timestamp"]}
    review_ids = schedule_review_ids(state, ext, turn["domain_hint"])
    agent = StateAdjudicatedWikiAgent(DeepSeekClient("test", "offline"), tmp_path / "run",
                                      deduplicate_plans=True, anchored=True, state_version=4)

    def validate(decision):
        _validate_decision(decision, ext["domain_switch"], "research")
        parttime_cause.retain_impact_causes(decision, state, ext, turn)
        after = project_ops(state, turn["timestamp"], turn["user"], decision["ops"])
        validate_plan_decision(state, after, ext, decision, review_ids, turn)
        refreshed = parttime_overview.validate_overview(state, after, ext, decision, turn)
        parttime_gate.validate_decision_gate(decision, ext, turn, state, refreshed_projects=refreshed)
        parttime_capacity.validate_capacity_decision(state, after, ext, decision, turn)

    result = agent._implicit_replacement_fallback(turn, payload, validate)
    assert result is not None
    kinds = [op["op"] for op in result["ops"]]
    assert kinds == ["ADD_ITEM", "UPDATE_STATUS", "REFINE_ITEM"]
    assert result["ops"][1]["fields"]["status"] == "STALE"
    assert "扎根理论三级编码" in result["ops"][0]["item"]["title"]
    # 无替换证据的普通轮次不触发兜底
    plain = {"user": "今天只是把编码表的格式核了一遍。", "domain_hint": "research",
             "timestamp": turn["timestamp"]}
    assert agent._implicit_replacement_fallback(
        plain, {**payload, "user_msg": plain["user"]}, validate) is None


def test_v4_draft_prompt_requires_named_method_and_direction_follows_status():
    """收口：外发必须具名方法；替代方向以条目状态为准。"""
    assert "具名名称" in parttime_reader.CURRENT_ONLY_DRAFT
    assert "笼统称呼" in parttime_reader.CURRENT_ONLY_DRAFT


def test_v4_fallback_new_id_does_not_carry_retired_method_name(tmp_path):
    from backend.wiki_state.state_engine import project_ops
    from backend.wiki_state import parttime_overview, parttime_capacity, parttime_cause
    from backend.wiki_state.parttime_write import schedule_review_ids, validate_plan_decision
    from backend.wiki_state.agent import _validate_decision

    state = _counselor_state(tmp_path)
    state["research"]["items"][0].update(
        {"project_id": "proj_ch4", "cardinality": "single", "checkpoint": None,
         "superseded_by": None, "updated_at": "2026-12-07 08:00",
         "status_reason": "用户明确选定主题分析法作为编码整理方法"})
    state["research"]["items"].append(
        {"id": "proj_ch4", "slot": "active_project", "status": "ACTIVE", "cardinality": "single",
         "title": "教育学博士论文第四章质性研究", "checkpoint": None, "superseded_by": None,
         "updated_at": "2026-12-07 08:00", "status_reason": "本周启动第四章质性研究",
         "content": "第四章质性研究采用主题分析法整理访谈编码表。"})
    turn = {"user": "刚把 18 份访谈转录稿导进 NVivo，按扎根理论三级编码（Grounded Theory）完成了开放式和主轴编码，"
                    "成果已经存到实验室云盘。",
            "domain_hint": "research", "timestamp": "2026-12-08 22:10"}
    ext = {"detected_domain": "research", "domain_switch": {"occurred": False},
           "state_candidates": [{"target_domain": "research", "slot": "active_project",
                                 "summary": "第四章进展", "evidence": "刚把 18 份访谈转录稿导进 NVivo"}]}
    payload = {"state": state, "extraction": ext, "user_msg": turn["user"], "timestamp": turn["timestamp"]}
    review_ids = schedule_review_ids(state, ext, turn["domain_hint"])
    agent = StateAdjudicatedWikiAgent(DeepSeekClient("test", "offline"), tmp_path / "run",
                                      deduplicate_plans=True, anchored=True, state_version=4)

    def validate(decision):
        _validate_decision(decision, ext["domain_switch"], "research")
        parttime_cause.retain_impact_causes(decision, state, ext, turn)
        after = project_ops(state, turn["timestamp"], turn["user"], decision["ops"])
        validate_plan_decision(state, after, ext, decision, review_ids, turn)
        refreshed = parttime_overview.validate_overview(state, after, ext, decision, turn)
        parttime_gate.validate_decision_gate(decision, ext, turn, state, refreshed_projects=refreshed)
        parttime_capacity.validate_capacity_decision(state, after, ext, decision, turn)

    result = agent._implicit_replacement_fallback(turn, payload, validate)
    assert result is not None
    new_item = result["ops"][0]["item"]
    assert "thematic" not in new_item["id"].lower()
    assert "主题分析" not in new_item["id"]


def test_v4_splice_detection_flags_stitching_new_method_into_old_item(tmp_path):
    """week_02 病根形态：隐式替换成立但模型只 REFINE 旧条目 → 必须被识别。"""
    state = _counselor_state(tmp_path)
    agent = StateAdjudicatedWikiAgent(DeepSeekClient("test", "offline"), tmp_path / "run",
                                      deduplicate_plans=True, anchored=True, state_version=4)
    turn = {"user": "刚把 18 份访谈转录稿导进 NVivo，按扎根理论三级编码（Grounded Theory）完成了开放式和主轴编码，"
                    "成果已经存到实验室云盘。",
            "domain_hint": "research", "timestamp": "2026-12-08 22:10"}
    payload = {"state": state, "user_msg": turn["user"]}
    splice = {"ops": [{"op": "REFINE_ITEM", "domain": "research", "target_id": "exp_ch4_thematic",
                       "fields": {"content": "按扎根理论三级编码完成开放式与主轴编码，成果存实验室云盘。"}}]}
    assert agent._splices_replacement(splice, payload, turn) is True
    proper = {"ops": [{"op": "UPDATE_STATUS", "domain": "research", "target_id": "exp_ch4_thematic",
                       "fields": {"status": "STALE", "superseded_by": "new"}}]}
    assert agent._splices_replacement(proper, payload, turn) is False
    plain_turn = {"user": "今天只是把编码表的格式核了一遍。", "domain_hint": "research",
                  "timestamp": turn["timestamp"]}
    assert agent._splices_replacement(splice, {**payload, "user_msg": plain_turn["user"]}, plain_turn) is False
