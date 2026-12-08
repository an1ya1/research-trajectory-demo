from copy import deepcopy

import pytest

from backend.wiki_state.parttime_access import ACCESS_DESCRIPTIONS, resolve
from backend.wiki_state.state_engine import StateEngine, project_ops


@pytest.fixture
def previous_state(tmp_path):
    state = StateEngine(tmp_path).snapshot()
    state["work"]["items"].append({
        "id": "access_request", "slot": "task", "cardinality": "multi", "status": "ACTIVE",
        "title": "图形工作站开通申请", "content": "本组已同意，申请已受理，等待回执。",
        "evidence": "申请图形工作站用于本次渲染。",
        "status_reason": "", "superseded_by": None, "checkpoint": None,
    })
    state["research"]["items"].append({
        "id": "lab_render", "slot": "experiment_plan", "cardinality": "multi", "status": "ACTIVE",
        "title": "渲染实验计划", "content": "渲染优先使用工作站，无法使用时先画草图。",
        "evidence": "渲染优先使用工作站", "status_reason": "", "superseded_by": None, "checkpoint": None,
    })
    state["shared_resource"]["multi_slots"]["compute_or_env_constraints"].append({
        "id": "station_access", "description": "没有已开通的图形工作站权限",
        "source_item_id": "lab_render", "source_domain": "research", "status": "ACTIVE",
    })
    return state


def apply_receipt(state, text):
    candidate, ops = resolve(state, {"user": text}, "work")
    assert candidate["evidence"] == text
    after = project_ops(state, "2027-01-15 16:10", text, ops)
    resource, = after["shared_resource"]["multi_slots"]["compute_or_env_constraints"]
    assert resource["source_domain"] == "research" and resource["source_item_id"] == "lab_render"
    return after, resource["description"]


def test_receipt_lifecycle(previous_state):
    pending, status = apply_receipt(previous_state, "管理员发来申请受理回执；使用权限仍待确认。")
    assert status == ACCESS_DESCRIPTIONS["pending"]
    assert pending["work"]["items"][0]["status"] == "ACTIVE"
    active, status = apply_receipt(pending, "管理员通知权限已正式开通，现在可以使用。")
    assert status == ACCESS_DESCRIPTIONS["granted"]
    assert active["work"]["items"][0]["status"] == "DONE"
    assert resolve(active, {"user": "申请已受理，权限仍待确认。"}, "work") is None
    closed, status = apply_receipt(active, "图形工作站使用权限已撤销。")
    assert status == ACCESS_DESCRIPTIONS["revoked"]
    assert closed["research"]["items"] == previous_state["research"]["items"]


@pytest.mark.parametrize("message", [
    "运维说可能明天开通。", "权限尚未开通。", "权限已正式开通了吗？", "工单已受理。",
    "如果权限已开通，现在可以使用。", "图形工作站权限已开通，但仍然不能使用。",
    "管理员通知打印机权限已正式开通。", "小王的图形工作站权限已开通。", "刚收到食堂餐卡权限已开通的回执。",
])
def test_ambiguous_or_nonaffirmative(previous_state, message):
    assert resolve(previous_state, {"user": message}, "work") is None


def test_unrelated_or_multiple_targets(previous_state):
    msg = {"user": "权限已启用。"}
    unrelated = deepcopy(previous_state)
    unrelated["work"]["items"][0]["evidence"] = "工作站用于本次培训。"
    assert resolve(unrelated, msg, "work") is None
    work = deepcopy(previous_state)
    work["work"]["items"].append({**work["work"]["items"][0], "id": "second_request"})
    assert resolve(work, msg, "work") is None
    resources = previous_state["shared_resource"]["multi_slots"]["compute_or_env_constraints"]
    resources.append({**resources[0], "id": "another_workstation"})
    assert resolve(previous_state, msg, "work") is None


def test_compound_constraint_keeps_other_limitation(previous_state):
    resource, = previous_state["shared_resource"]["multi_slots"]["compute_or_env_constraints"]
    resource["description"] += "；显存也不足"
    assert resolve(previous_state, {"user": "权限已正式开通。"}, "work") is None
