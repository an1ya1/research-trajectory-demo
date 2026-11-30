import json
from pathlib import Path

import pytest

from backend.wiki_state.parttime_gate import (
    DOMAIN_PROFILES, extraction_context, validate_decision_gate, validate_extraction_gate,
)
from backend.wiki_state.state_engine import StateEngine


def test_new_and_legacy_revisions_persist_profiles(tmp_path):
    new = StateEngine(tmp_path / "new", domain_profiles=DOMAIN_PROFILES)
    assert new.snapshot()["work"]["domain_profile"] == DOMAIN_PROFILES["work"]
    legacy = StateEngine(tmp_path / "old")
    archived = legacy.snapshot()
    assert "domain_profile" not in archived["research"]
    legacy = StateEngine(tmp_path / "old", domain_profiles=DOMAIN_PROFILES)
    legacy.apply_turn("2026-12-01 08:00", "早上好", "", {}, {"ops": []}, 0, "daily")
    assert legacy.snapshot(0) == archived
    assert legacy.snapshot(1)["research"]["domain_profile"] == DOMAIN_PROFILES["research"]


def test_project_identity_at_both_stages(tmp_path):
    scenario = Path(__file__).resolve().parents[2] / "simulations/parttime-phd-week/scenario_parttime_phd_week_01.json"
    turns = json.loads(scenario.read_text(encoding="utf-8"))["turns"]
    state = StateEngine(tmp_path, domain_profiles=DOMAIN_PROFILES).snapshot()
    previous = {"id": "A", "slot": "experiment_plan", "status": "ACTIVE",
                "title": "CrossModalAttn", "content": "论文第三章消融实验：CrossModalAttn，5 折交叉验证。"}
    state["research"]["items"] = [previous, {"id": "friday", "slot": "schedule_commitment"}]
    ext = {"detected_domain": "research", "domain_switch": {"occurred": False},
           "state_candidates": [{"target_domain": "research", "slot": "experiment_plan"}]}
    retire = {"ops": [{"op": "UPDATE_STATUS", "target_id": "A", "domain": "research",
                       "fields": {"status": "STALE", "superseded_by": "B"}}]}
    validate_extraction_gate(ext, turns[11], state)
    validate_decision_gate(retire, ext, turns[11], state)

    mislabeled_work = {**turns[13], "domain_hint": "research"}
    assert extraction_context(mislabeled_work, state)["project_route"] == "work"
    with pytest.raises(ValueError, match="work"):
        validate_extraction_gate(ext, mislabeled_work, state)
    for decision in (retire, {"ops": [{"op": "ADD_ITEM", "domain": "research", "item": {"title": "证明方案 B"}}]}):
        with pytest.raises(ValueError, match="工作证据"):
            validate_decision_gate(decision, ext, mislabeled_work, state)
    overlap = {"ops": [{"op": "UPDATE_STATUS", "domain": "research", "target_id": "friday",
                        "fields": {"status": "IMPACTED", "status_reason": "工作时间占用"}}]}
    validate_decision_gate(overlap, ext, turns[28], state)

    for text in ("改用方案 B 继续跑实验，延迟下降了",
                 "另一个项目的消融实验改用 GatedResidualAdapter 跑 5 折。",
                 "另一篇论文也要做消融，训练脚本改用 GatedResidualAdapter 跑 5 折。",
                 "跨模态消融实验改用新的实现处理音频。"):
        with pytest.raises(ValueError, match="同一科研课题"):
            validate_decision_gate(retire, ext, {"user": text, "domain_hint": "research"}, state)
    for text in ("消融实验原有训练脚本的融合模块改成轻量版。",
                 "CrossModalAttn 被替换了，新实现已接到脚本里。"):
        validate_decision_gate(retire, ext, {"user": text, "domain_hint": "research"}, state)

    chatter = {"detected_domain": "chitchat", "state_candidates": [], "domain_switch": {"occurred": False}}
    for turn in (turns[13], turns[31]):
        with pytest.raises(ValueError, match="项目门禁"):
            validate_extraction_gate(chatter, turn, state)
    validate_extraction_gate(chatter, {"user": "下午好！", "domain_hint": "research"}, state)
