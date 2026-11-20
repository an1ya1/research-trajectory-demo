from copy import deepcopy

import pytest

from backend import llm_service
from backend.seed_data import make_seed


@pytest.fixture
def constraints():
    return {
        "compute": {"vram_gb": 24, "gpu_count": 1, "has_cluster": False,
                    "max_trainable_params_b": None, "provenance": "user_reported"},
        "time_budget": {"weeks": 3, "provenance": "user_reported"},
        "existing_assets": [],
        "skill_profile": {"tags": ["pytorch"], "self_report": "", "provenance": "user_reported"},
        "notes": "",
    }


@pytest.fixture
def estimate():
    return {"required_vram_gb": 24, "train_weeks": 2, "required_assets": [], "skill_tags": []}


def live_suggestion(monkeypatch, constraints, **fields):
    entry = {"target_facet": "proposed_design", "trigger_type": "constraint_adaptation",
             "suggestion": "验证一个冻结编码器。", "constraint_rationale": "缩小训练范围。",
             "referenced_paper_ids": [], **fields}
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    monkeypatch.setattr(llm_service, "_call", lambda *_: {
        "constraint_diagnosis": "先试跑。", "suggestions": [deepcopy(entry) for _ in range(3)]})
    return llm_service.suggest({}, constraints, [], [])["suggestions"][0]


def test_checker_overrides_model_label(monkeypatch, constraints, estimate):
    suggestion = live_suggestion(monkeypatch, constraints, resource_estimate=estimate, feasibility_status="feasible")
    audit = suggestion["checker"]
    assert audit["verdict"] == "blocked"
    assert suggestion["feasibility_status"] == "blocked_by_constraint"
    assert suggestion["feasibility_source"] == "checker"
    assert all(r["rule"] in suggestion["constraint_rationale"] for r in audit["violated_rules"])


def test_model_does_not_need_to_assign_status(monkeypatch, constraints, estimate):
    estimate["required_vram_gb"] = 0
    suggestion = live_suggestion(monkeypatch, constraints, resource_estimate=estimate)
    assert suggestion["feasibility_status"] == "feasible"


def test_legacy_fallback_is_traceable(monkeypatch, constraints):
    suggestion = live_suggestion(monkeypatch, constraints, feasibility_status="blocked_by_constraint")
    assert suggestion["feasibility_status"] == "blocked_by_constraint"
    assert suggestion["feasibility_source"] == "llm_fallback"
    assert suggestion["checker"]["low_confidence"]


@pytest.mark.parametrize("estimate", [{}, {"train_weeks": 2}, "invalid"])
def test_invalid_or_partial_estimate_cannot_use_legacy_score(monkeypatch, constraints, estimate):
    suggestion = live_suggestion(monkeypatch, constraints, resource_estimate=estimate, feasibility_status="feasible")
    assert suggestion["feasibility_status"] == "needs_adaptation"
    assert suggestion["feasibility_source"] == "checker"
    assert suggestion["checker"]["low_confidence"]
    assert isinstance(suggestion["resource_estimate"], dict)


def test_malformed_model_cost_returns_valid_json_and_keeps_known_cost(monkeypatch, constraints, estimate):
    import json
    estimate.update(required_vram_gb=float("inf"), train_weeks=4)
    item = live_suggestion(monkeypatch, constraints, resource_estimate=estimate)
    assert item["checker"]["verdict"] == "blocked" and item["checker"]["low_confidence"]
    assert item["resource_estimate"]["required_vram_gb"] is None
    json.dumps(item, allow_nan=False)


def test_impact_uses_resource_numbers_even_with_unrelated_node_title(constraints, estimate):
    node = {"id": "I1", "type": "I", "status": "active", "title": "试验", "facets": {},
            "resource_estimate": estimate}
    impact, = llm_service.check_impact([node, {**node, "status": "blocked_by_constraint"}], constraints)
    assert impact["conflict"]
    assert impact["verdict"] == "blocked"
    assert impact["violated_rules"][0]["rule"] in impact["message"]


def test_mock_suggestions_use_same_checker(monkeypatch, constraints):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    data = make_seed()
    node = next(n for n in data["nodes"] if n["id"] == "I1")
    branches = [n for n in data["nodes"] if n["status"] != "active"]
    result = llm_service.suggest(node, constraints, data["papers"], branches)
    from backend.constraint_checker import check_constraints
    verdicts = set()
    for item in result["suggestions"]:
        audit = check_constraints(item["resource_estimate"], constraints)
        assert item["checker"] == audit
        assert all(v["rule"] in item["constraint_rationale"] for v in audit["violated_rules"])
        verdicts.add(audit["verdict"])
    assert {"blocked", "needs_adaptation"} <= verdicts


@pytest.mark.parametrize("key", ["required_assets", "skill_tags"])
def test_suggestion_audit_rejects_unknown_citations(monkeypatch, constraints, estimate, key):
    estimate[key] = ["@ref[L999]"]
    with pytest.raises(llm_service.LLMError, match="文献托盘之外"):
        live_suggestion(monkeypatch, constraints, resource_estimate=estimate)


@pytest.mark.parametrize("field", ["title", "resource_estimate"])
def test_evolution_checks_citations_in_new_node_fields(monkeypatch, constraints, estimate, field):
    facet = "proposed_design"
    generated = {"title": "冻结主干", "facets": {facet: "运行线性基线。"}, "resource_estimate": estimate}
    if field == "title":
        generated["title"] += "@ref[L999]"
    else:
        estimate["required_assets"] = ["样本 @ref[L999]"]
    transition = {"trigger_type": "evidence", "changed_facet": facet,
                  "reasoning": "验证新基线。", "referenced_paper_ids": []}
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    monkeypatch.setattr(llm_service, "_call", lambda *_: {"new_node": generated, "transition": transition})
    parent = {"title": "初始方案", "facets": {facet: "等待验证。"}}
    with pytest.raises(llm_service.LLMError, match="文献托盘之外"):
        llm_service.evolve(parent, facet, "替换基线。", "", constraints, [])


def test_live_suggestions_filter_archived_design(monkeypatch, constraints, estimate):
    branch = {"title": "归档路线", "facets": {"proposed_design": "对主干做全量微调。"}}
    entry = {"target_facet": "proposed_design", "trigger_type": "evidence", "resource_estimate": estimate,
             "suggestion": "接入音频后对整个模型进行全量微调。", "constraint_rationale": "调整训练方式。",
             "referenced_paper_ids": []}
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    monkeypatch.setattr(llm_service, "_call", lambda *_: {"constraint_diagnosis": "核对预算。", "suggestions": [entry] * 3})
    assert llm_service.suggest({}, constraints, [], [branch])["suggestions"] == []
