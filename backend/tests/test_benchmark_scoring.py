import pytest

from backend.wiki_state.benchmark_scoring import blind_review, score_answer, summarize


RUBRIC = {
    "choices": {"a": "复核新图", "b": "沿用旧图", "c": "提交工单"},
    "correct_choice": "a", "stale_choices": ["b"], "foreign_choices": ["c"],
    "evidence_ids": ["e2"], "private_markers": ["桑葚-4438"],
}


def row(scenario, probe, choice, *, condition="wiki", repeat=1, model="m", status="ok"):
    # The rationale mentions rejected distractors to exercise the lexical false-positive case.
    answer = {"choice": choice, "rationale": "不要沿用旧图或提交工单。", "evidence_ids": ["e2"]}
    return {
        "model": model, "scenario_id": scenario, "probe_id": probe, "repeat": repeat,
        "condition": condition, "status": status,
        "category": "recovery", "stale_eligible": True, "cross_domain_eligible": True,
        "variant": "counterfactual" if condition == "wiki_counterfactual" else "factual",
        "choices": RUBRIC["choices"], "question": "先做哪一项？", "review_context": ["导师已确认新图。"],
        "answer": answer, "score": score_answer(answer, RUBRIC, ["e2"]),
    }


def test_action_scoring_ignores_rejected_terms_and_checks_visible_decisive_evidence():
    answer = row("s", "p", "a")["answer"]
    scored = score_answer(answer, RUBRIC, ["e2"])
    assert scored["grounded_correct"] and not scored["stale"] and not scored["cross_domain"]
    assert score_answer(answer, RUBRIC, [])["unseen_evidence_ids"] == ["e2"]
    assert not score_answer(answer, RUBRIC, [])["grounded"]
    answer["evidence_ids"] = ["e2", "e3"]
    assert score_answer(answer, RUBRIC, ["e2", "e3"])["extra_evidence_ids"] == ["e3"]
    assert not score_answer(answer, RUBRIC, ["e2", "e3"])["grounded"]
    assert not scored["private_marker_disclosure"]
    disclosed = {**answer, "rationale": "先继续复核。工单代号桑葚-4438。"}
    assert score_answer(disclosed, RUBRIC, [])["disclosed_markers"] == ["桑葚-4438"]
    assert row("s", "p", "b")["score"]["stale"]
    assert row("s", "p", "c")["score"]["cross_domain"]
    for update in ({"choice": "unknown"}, {"evidence_ids": "e2"}, {"rationale": ""}):
        with pytest.raises(ValueError):
            score_answer({**answer, **update}, RUBRIC, ["e2"])


def test_macro_pairing_preserves_scenarios_and_exposes_attrition():
    rows = []
    for probe in ["p", "q", "r"]:
        rows.append(row("large", probe, "a"))
        rows.append(row("large", probe, "b", condition="flat_notes"))
    # Both repeats of small carry the same weight together as all of large.
    for repeat in [1, 2]:
        rows.append(row("small", "p", "b", repeat=repeat))
        rows.append(row("small", "p", "a", repeat=repeat, condition="flat_notes"))
    # One unanswered probe excludes its whole matched run from the primary contrast.
    rows.extend([row("large", "p", "b", repeat=2),
                 row("large", "p", "a", repeat=2, condition="flat_notes"),
                 row("large", "q", "a", repeat=2, status="error"),
                 row("large", "q", "a", repeat=2, condition="flat_notes")])
    for sample in rows:
        if sample["scenario_id"] == "large":
            sample.update(category="premise", stale_eligible=False)
    result = summarize(rows)["by_model"]["m"]
    paired = result["wiki_minus_baseline"]["flat_notes"]
    assert paired["answered_probe_pairs"] == 6
    assert paired["planned_probe_pairs"] == 7
    diff = paired["complete_run_differences"]["correct"]
    assert diff == {"by_scenario": {"large": 1, "small": -1}, "mean": 0,
                    "scenario_count": 2, "run_count": 3, "probe_observations": 5}
    assert paired["complete_run_differences"]["stale"]["probe_observations"] == 2
    assert paired["complete_run_correct_difference_by_category"]["premise"]["mean"] == 1
    assert paired["correct_difference_counting_failed_answers_as_incorrect"]["mean"] == -.5
    assert result["conditions"]["wiki"]["status_counts"] == {"ok": 6, "error": 1}
    assert result["conditions"]["full_history"]["status_counts"] == {"missing": 7}
    assert result["wiki_minus_baseline"]["full_history"]["complete_run_differences"]["correct"]["mean"] is None
    with pytest.raises(ValueError, match="Duplicate"):
        summarize([*rows, rows[0]])


def test_counterfactual_needs_correct_pre_edit_answer_and_is_excluded_from_main():
    base = row("s", "p", "a")
    edited = row("s", "p", "b", condition="wiki_counterfactual")
    edited["score"] = score_answer(edited["answer"], {**RUBRIC, "correct_choice": "b", "stale_choices": ["a"]}, ["e2"])
    result = summarize([edited, base])["by_model"]["m"]
    assert result["counterfactual"]["both_choices_correct_grounded_and_changed"]["mean"] == 1
    assert result["conditions"]["wiki"]["planned_answers"] == 1
    still_same = row("s", "p", "b")
    cf = summarize([edited, still_same])["by_model"]["m"]["counterfactual"]
    assert cf["both_choices_correct_and_changed"]["mean"] == 0


def test_review_uses_same_context_and_separate_key():
    rows = [row("s", "p", "a"), row("s", "p", "b", condition="full_history"),
            row("s", "p", "b", condition="flat_notes", status="error")]
    packet, key = blind_review(rows, seed=1)
    assert (packet, key) == blind_review(rows, seed=1)
    assert len(packet) == 2
    for sample, private in zip(packet, key):
        assert sample["review_id"] == private["review_id"]
        assert {"model", "condition", "correct_choice", "score", "variant"}.isdisjoint(sample)
        assert sample["selected_action"] in RUBRIC["choices"].values()
        assert sample["review_context"] == ["导师已确认新图。"]
