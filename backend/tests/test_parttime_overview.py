from copy import deepcopy

import pytest

from backend.wiki_state.parttime_gate import validate_decision_gate
from backend.wiki_state.parttime_overview import validate_overview


def _row(i, slot, content, **fields):
    return {"id": i, "slot": slot, "title": content, "content": content, "status": "ACTIVE", **fields}


def _state(*rows):
    return {"research": {"items": list(rows)}, "work": {"items": []}}


def _refresh(i, text):
    return {"op": "REFINE_ITEM", "domain": "research", "target_id": i, "fields": {"content": text}}


def test_replaced_plan_refreshes_only_its_project_and_removes_old_name():
    project = _row("method", "active_project", "旧进度使用 TraceGraph")
    original = _row("old", "experiment_plan", "路线 X：TraceGraph", project_id="method")
    before = _state(project, original)
    after = deepcopy(before)
    after["research"]["items"][1]["status"] = "STALE"
    after["research"]["items"].append(_row("new", "experiment_plan", "路线 Y：PhaseGraph", project_id="method"))
    with pytest.raises(ValueError, match="REFINE_ITEM"):
        validate_overview(before, after, {}, {"ops": []})
    for text in ("当前推进路线 X 和 PhaseGraph", "从 TraceGraph 切换到 PhaseGraph"):
        after["research"]["items"][0]["content"] = text
        with pytest.raises(ValueError, match="退役"):
            validate_overview(before, after, {}, {"ops": [_refresh("method", text)]})
    after["research"]["items"][0]["content"] = "正在推进 PhaseGraph"
    assert validate_overview(before, after, {}, {"ops": [_refresh("method", "正在推进 PhaseGraph")]}) == {"method"}
    after["research"]["items"][1]["project_id"] = "another"
    assert not validate_overview(before, after, {}, {"ops": []})


def test_impacted_deadline_and_narrow_cross_domain_parent_exception():
    before = _state(_row("p", "active_project", "周六 10:00 交稿"),
                    _row("due", "writing_milestone", "交稿", deadline="2026-12-05T10:00", project_id="p"))
    after = deepcopy(before)
    after["research"]["items"][1]["status"] = "IMPACTED"
    for text, problem in (("周六10:00交稿待重排", "残留"), ("周六上午十点交稿待重排", "残留"),
                          ("周六早上交稿，其余交付待重排", "失效"), ("继续写作", "重排")):
        after["research"]["items"][0]["content"] = text
        with pytest.raises(ValueError, match=problem):
            validate_overview(before, after, {}, {"ops": [_refresh("p", text)]})
    text = "第三章实验与写作继续推进，初稿交付待重排。"
    after["research"]["items"][0]["content"] = text
    decision = {"ops": [_refresh("p", text)]}
    ids = validate_overview(before, after, {}, decision)
    turn = {"domain_hint": "work", "user": "临时接到客户出差安排"}
    validate_decision_gate(decision, {}, turn, before, refreshed_projects=ids)
    with pytest.raises(ValueError):
        validate_decision_gate(decision, {}, turn, before)
    with pytest.raises(ValueError):
        validate_decision_gate({"ops": [_refresh("p", "客户验收表，后天封板")]}, {}, turn, before,
                               refreshed_projects=ids)


def test_explicit_project_bootstrap_and_unaffiliated_legacy_records():
    no_project = _state(_row("solo", "experiment_plan", "独立实验"))
    assert validate_overview(no_project, no_project, {}, {"ops": []}) == set()
    extraction = {"state_candidates": [
        {"slot": slot, "target_domain": "research"} for slot in ("experiment_plan", "writing_milestone")]}
    with pytest.raises(ValueError, match="建立"):
        validate_overview(no_project, no_project, extraction, {"ops": []},
                          {"user": "本周推进论文第二章的预测实验"})
    uncategorized = _row("solo", "experiment_plan", "未归属的历史方案")
    existing = _state(_row("prior", "active_project", "旧课题", status="STALE"),
                      _row("p", "active_project", "新课题"), uncategorized)
    after = deepcopy(existing)
    after["research"]["items"][-1]["status"] = "STALE"
    assert validate_overview(existing, after, {}, {"ops": []}) == set()


def test_method_replacement_cannot_invent_a_deadline_conflict():
    before = _state(_row("proj", "active_project", "采用 OldModel 推进本章。"),
                    _row("old", "experiment_plan", "方案 X：OldModel", project_id="proj"),
                    _row("paper", "writing_milestone", "周六 10:00 交稿", project_id="proj",
                         deadline="2026-12-05T10:00"))
    after = deepcopy(before)
    after["research"]["items"][1].update(status="STALE", superseded_by="new")
    after["research"]["items"].append(_row("new", "experiment_plan", "方案 Y：NewModel", project_id="proj"))
    def check(text):
        after["research"]["items"][0]["content"] = text
        return validate_overview(before, after, {}, {"ops": [_refresh("proj", text)]})
    with pytest.raises(ValueError, match="不要在总览中写交期"):
        check("已改用 NewModel。原写作窗口与交期待重排。")
    assert check("已改用 NewModel。交期无需调整，按原定安排执行。") == {"proj"}
    before["research"]["items"][2]["status"] = after["research"]["items"][2]["status"] = "IMPACTED"
    assert check("已改用 NewModel。文稿交付待重排。") == {"proj"}
