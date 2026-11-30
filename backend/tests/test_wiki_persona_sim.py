import copy
import json

import pytest

from backend.wiki_state.eval_persona_sim import (
    CONDITIONS, PERSONA_PAYLOAD_KEYS, PersonaSimulator, _observation, run_persona,
)
from backend.wiki_state.persona_fixture import (
    EVENTS, PROBES, scripted_agent_model, scripted_persona_model,
)


def test_scripted_persona_runs_reproducible_paired_experiment(tmp_path):
    report = run_persona(tmp_path)

    assert report["mode"] == "scripted"
    assert len(report["turns"]) == 12
    assert len(report["queries"]) == 6
    assert report["persona"]["days"] == 3
    assert report["persona"]["domain_switches"] == 8
    assert all(check["passed"] for check in report["checks"]), report["checks"]
    assert json.loads((tmp_path / "report.json").read_text(encoding="utf-8")) == report
    assert "不构成模型效果证据" in (tmp_path / "comparison.md").read_text(encoding="utf-8")

    assert report["metrics"]["full_history"]["all_probes"] == {"passed": 6, "total": 6, "rate": 1.0}
    assert report["metrics"]["recent_history"]["all_probes"] == {"passed": 3, "total": 6, "rate": 0.5}
    assert report["metrics"]["flat_notes"]["all_probes"]["passed"] == 6
    assert report["metrics"]["wiki"]["wiki_grounding"] == {"passed": 6, "total": 6, "rate": 1.0}
    assert all(metric["cross_domain_contamination"]["count"] == 0 for metric in report["metrics"].values())

    for query in report["queries"]:
        assert set(query["answers"]) == set(CONDITIONS)
        full = query["reader_inputs"]["full_history"][0]["history"]
        recent = query["reader_inputs"]["recent_history"][0]["history"]
        assert len(full) == query["revision"]
        assert recent == full[-2:]
        assert all("history" not in call and "notes" not in call
                   for call in query["reader_inputs"]["wiki"])
        assert query["wiki_read_isolated"]

    assert run_persona(tmp_path / "repeat") == report


def test_persona_and_agent_calls_are_structurally_isolated(tmp_path):
    persona_calls = []
    agent_calls = []

    def persona_spy(prompt, payload):
        persona_calls.append(copy.deepcopy(payload))
        return scripted_persona_model(prompt, payload)

    def agent_spy(prompt, payload):
        agent_calls.append(copy.deepcopy(payload))
        return scripted_agent_model(prompt, payload)

    run_persona(tmp_path, persona_model=persona_spy, agent_model=agent_spy)

    assert len(persona_calls) == len(EVENTS) + len(PROBES)
    for payload in persona_calls:
        assert set(payload) == PERSONA_PAYLOAD_KEYS
        assert "decision" not in payload
        assert "operations" not in payload
        assert "expectations" not in payload
        assert "future_events" not in payload
        assert "answer" not in payload
    assert agent_calls
    assert all(call["stage"] in ("baseline", "notes", "audit", "answer") for call in agent_calls)
    assert all("persona" not in call and "source_text" not in call for call in agent_calls)


def test_persona_must_preserve_evidence_needed_by_verified_wiki():
    simulator = PersonaSimulator(lambda prompt, payload: {"user_msg": "今天完全休息。"})
    with pytest.raises(ValueError, match="事实片段"):
        simulator.speak(EVENTS[0])


def test_counterfactual_changes_answer_instead_of_only_changing_state(tmp_path):
    report = run_persona(tmp_path)
    counterfactual = report["counterfactual"]

    assert counterfactual["passed"]
    assert counterfactual["changed_from_original"]
    assert counterfactual["grounded_in_required_wiki_ids"]
    assert "访谈编号" in counterfactual["response"]["final_response"]
    assert "5 分钟" in counterfactual["response"]["final_response"]


def test_contamination_metric_rejects_specific_opposite_domain_detail():
    observation = _observation(
        {"required_term_groups": (("指标",),), "forbidden_terms": ("orchid_revision",)},
        {"final_response": "先查指标，再核对 orchid_revision。"},
    )
    assert not observation["passed"]
    assert observation["forbidden_terms_found"] == ["orchid_revision"]


def test_persona_report_directory_is_never_overwritten(tmp_path):
    (tmp_path / "report.json").write_text("earlier experiment", encoding="utf-8")
    with pytest.raises(ValueError, match="空输出目录"):
        run_persona(tmp_path)
    assert (tmp_path / "report.json").read_text(encoding="utf-8") == "earlier experiment"
