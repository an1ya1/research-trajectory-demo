from copy import deepcopy

import pytest

from backend.constraint_checker import check_constraints


@pytest.mark.parametrize("field,value,verdict,rule", [
    ("required_vram_gb", 21.6, "feasible", None),
    ("required_vram_gb", 21.601, "blocked", "vram_limit"),
    ("train_weeks", 3, "feasible", None),
    ("train_weeks", 3.01, "blocked", "time_limit"),
    ("required_assets", ["pipe", "weights"], "needs_adaptation", "missing_assets"),
    ("skill_tags", ["cuda"], "needs_adaptation", "skill_mismatch"),
    ("skill_tags", ["cuda", "PYTORCH"], "feasible", None),
    ("skill_tags", [], "feasible", None),
    ("required_assets", [], "feasible", None),
    ("required_vram_gb", None, "needs_adaptation", "incomplete_estimate"),
    ("train_weeks", True, "needs_adaptation", "incomplete_estimate"),
])
def test_single_rule(constraints, estimate, field, value, verdict, rule):
    result = check_constraints({**estimate, field: value}, constraints)
    assert result["verdict"] == verdict
    assert [v["rule"] for v in result["violated_rules"]] == ([rule] if rule else [])
    assert result["low_confidence"] is (rule == "incomplete_estimate")


def test_partial_estimate_still_checks_known_hard_limits(constraints):
    result = check_constraints({"train_weeks": 6}, constraints)
    assert result["verdict"] == "blocked" and result["low_confidence"]
    assert {v["rule"] for v in result["violated_rules"]} == {"time_limit", "incomplete_estimate"}


def test_missing_estimate(constraints):
    result = check_constraints(None, constraints)
    assert result["verdict"] == "needs_adaptation" and result["low_confidence"]


def test_multiple_gpus_and_nullable_parameter_limit(constraints, estimate):
    constraints["compute"]["gpu_count"] = 2
    estimate["required_vram_gb"] = 43.2
    original = deepcopy((constraints, estimate))
    assert check_constraints(estimate, constraints)["verdict"] == "feasible"
    assert (constraints, estimate) == original


def test_unknown_migrated_limit_is_not_an_observed_zero(constraints, estimate):
    constraints["compute"].update(vram_gb=0, unknown_fields=["vram_gb"])
    result = check_constraints(estimate, constraints)
    assert result["verdict"] == "needs_adaptation" and result["low_confidence"]


def test_audit_keeps_all_violations(constraints):
    estimate = {"required_vram_gb": 80, "train_weeks": 8, "required_assets": ["other"], "skill_tags": ["C"]}
    result = check_constraints(estimate, constraints)
    assert result["verdict"] == "blocked"
    assert {v["rule"] for v in result["violated_rules"]} == {
        "vram_limit", "time_limit", "missing_assets", "skill_mismatch"}
    assert all(v["detail"] for v in result["violated_rules"])
