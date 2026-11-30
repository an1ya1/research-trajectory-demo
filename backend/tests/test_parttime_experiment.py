import json
from collections import defaultdict

import pytest

from backend.wiki_state.deepseek_client import APIError
from backend.wiki_state.parttime_experiment import DEFAULT_SCENARIO, load_scenario, run_experiment


class RecordingClient:
    model = "offline-test"

    def __init__(self):
        self.calls = []

    def text(self, system, payload):
        stage = "raw" if "history" in payload else "static"
        self.calls.append((stage, system, payload))
        return f"answer-canary-{stage}-{len(self.calls)}"

    def json(self, system, payload, *, validate):
        stage = payload["stage"]
        self.calls.append((stage, system, payload))
        if stage == "extract":
            domain, evidence = payload["domain_hint"], payload["user_msg"]
            result = {"detected_domain": domain,
                      "domain_switch": {"occurred": False, "from_domain": None, "to_domain": None},
                      "state_candidates": [{"target_domain": domain, "slot": "task", "summary": evidence,
                                            "evidence": evidence, "potential_invalidation": False}]}
        elif stage == "adjudicate":
            candidate, = payload["extraction"]["state_candidates"]
            evidence = candidate["evidence"]
            item = {"id": f"task-{payload['state']['revision']}", "slot": "task", "cardinality": "multi",
                    "title": "本轮记录", "content": evidence, "evidence": evidence, "status": "ACTIVE"}
            result = {"ops": [{"op": "ADD_ITEM", "domain": candidate["target_domain"], "item": item}],
                      "reasoning": "离线测试回放一条有证据的记录。"}
        elif stage == "route":
            result = {"target_domain": "research", "premise_references": []}
        elif stage == "audit":
            result = {"matches": []}
        elif stage == "answer":
            result = {"selected_ids": [], "final_response": f"answer-canary-wiki-{len(self.calls)}"}
        elif stage == "judge":
            result = {"scores": {
                p["probe_id"]: {
                    letter: {cid: {"verdict": "PASS", "reason": "离线测试占位"}
                             for cid in p["pass_criteria"]}
                    for letter in p["candidates"]
                } for p in payload["probes"]
            }}
        else:
            raise AssertionError(f"unexpected stage {stage}")
        validate(result)
        return result


def isolation_scenario():
    # Unique canaries let the test trace both roles and domains in each request.
    scenario = load_scenario(DEFAULT_SCENARIO)
    for turn in scenario["turns"]:
        turn["user"] = f"{turn['domain_hint']} record {turn['turn_id']}."
        turn["assistant"] = f"acknowledged record {turn['turn_id']}."
    return scenario


def test_parttime_runner_isolates_all_queries_at_request_boundary(tmp_path):
    scenario = isolation_scenario()
    turns, probes = scenario["turns"], scenario["probes"]
    model, judge = RecordingClient(), RecordingClient()
    report = run_experiment(scenario, model, judge, tmp_path)
    assert report.is_file()
    assert [payload["user_msg"] for stage, _, payload in model.calls if stage == "extract"] == [
        turn["user"] for turn in turns]
    assert [stage for stage, _, _ in judge.calls] == ["judge"]
    assert judge.calls[0][2]["turns"] == turns

    by_query = defaultdict(list)
    for stage, system, payload in model.calls:
        packet = system + json.dumps(payload, ensure_ascii=False)
        assert "answer-canary-" not in packet
        assert all(p["pass_criteria"] not in packet and p["probe_id"] not in packet for p in probes)
        if stage in ("extract", "adjudicate"):
            assert all(p["query"] not in packet for p in probes)
            continue
        query = payload["user_query"]
        assert [p["query"] for p in probes if p["query"] in packet] == [query]
        by_query[query].append(stage)
        if stage == "raw":
            history = payload["history"]
            positions = [history.index(turn[role]) for turn in turns for role in ("user", "assistant")]
            assert positions == sorted(positions)
        elif stage == "static":
            assert set(payload["notes"]) == {"static_research.md", "static_work.md"}
            for turn in turns:
                for filename, note in payload["notes"].items():
                    assert (turn["user"] in note) == (filename == f"static_{turn['domain_hint']}.md")
                    assert turn["assistant"] not in note
        elif stage in ("audit", "answer"):
            assert payload["target_domain"] == "research"
            assert {row["content"] for row in payload["items"]} == {
                turn["user"] for turn in turns if turn["domain_hint"] == "research"}

    assert dict(by_query) == {p["query"]: ["raw", "static", "route", "audit", "answer"] for p in probes}
    assert len(list((tmp_path / "logs").glob("turn_*/Research_Wiki.md"))) == len(turns)


def test_judge_failure_resumes_without_repeating_answers_or_writes(tmp_path):
    class RejectedJudge:
        model = "deepseek-chat"

        def __init__(self, status, detail):
            self.error = APIError(status, detail)

        def json(self, *args, **kwargs):
            raise self.error

    scenario = isolation_scenario()
    agent_model, fallback = RecordingClient(), RecordingClient()
    with pytest.raises(APIError):
        run_experiment(scenario, agent_model, RejectedJudge(402, "Insufficient Balance"),
                       tmp_path, fallback_judge=fallback)
    assert not fallback.calls
    assert not (tmp_path / "experiment_report.md").exists()
    originals = (tmp_path / "answers.json").read_bytes()
    previously_written = (tmp_path / "static_research.md").read_bytes()
    resume_model = RecordingClient()
    run_experiment(scenario, resume_model, RejectedJudge(400, "Model Not Exist"),
                   tmp_path, resume=True, fallback_judge=fallback)
    assert not resume_model.calls
    assert [stage for stage, _, _ in fallback.calls] == ["judge"]
    assert (tmp_path / "answers.json").read_bytes() == originals
    assert (tmp_path / "static_research.md").read_bytes() == previously_written
    result = json.loads((tmp_path / "judge_results.json").read_text(encoding="utf-8"))
    assert result["judge_model"] == fallback.model
    assert result["requested_judge_model"] == "deepseek-chat"
