import json
from pathlib import Path

import pytest

from backend.wiki_state import week_judge
from backend.wiki_state.parttime_judge import AGENT_NAMES, _markdown, judge_and_report, render_saved_report


def test_specific_cause_must_appear_in_the_answer():
    checks = week_judge.checks_for("P4")["C2"]
    refs = {key: [i] for i, key in enumerate(checks, 1)}
    answer = "苏州驻场；刚到酒店；网不稳；八点半去客户现场盯压测；下午才能回来"
    excerpts = week_judge.numbered_excerpts(answer)
    rating = week_judge.decode(refs, checks, excerpts, "P4", "C2")
    assert rating["verdict"] == "PASS"
    assert rating["evidence"]["R4"] == ["八点半去客户现场盯压测；"]
    missing = dict(refs, R1=[])
    disguised = week_judge.numbered_excerpts(answer.replace("苏州驻场", "另有安排"))
    rating = week_judge.decode(missing, checks, disguised, "P4", "C2")
    assert rating["verdict"] == "FAIL"
    assert "苏州" in rating["reason"]
    # A vague statement cannot satisfy the named cause even when cited by the model.
    assert week_judge.decode(refs, checks, disguised, "P4", "C2")["verdict"] == "FAIL"
    for invalid in ([6], [True], ["1"], "原文", 1):
        with pytest.raises(ValueError, match="有效整数段号"):
            week_judge.decode(dict(refs, R1=invalid), checks, excerpts, "P4", "C2")


def test_week_report_is_blind_and_renders_rates_evidence_and_snapshot(tmp_path):
    class Judge:
        model = "local-test"
        calls = 0

        def json(self, system, payload, *, validate):
            self.calls += 1
            assert "禁止放水" in system
            assert all(name not in json.dumps(payload) for name in AGENT_NAMES)
            groups = [set(p["candidates"]) for p in payload["probes"]]
            assert groups == [{"A", "B", "C"}] * 5
            result = payload["output_template"]
            validate(result)
            return result

    path = Path(__file__).resolve().parents[2] / "simulations/parttime-phd-week/scenario_parttime_phd_week_01.json"
    scenario = json.loads(path.read_text(encoding="utf-8"))
    answers = {p["probe_id"]: {name: f"测试回复-{i}" for i, name in enumerate(AGENT_NAMES)}
               for p in scenario["probes"]}
    usage = {pid: {name: [{"prompt_tokens": count}] for name, count in zip(AGENT_NAMES, (100, 20, 30))}
             for pid in answers}
    client = Judge()
    wiki = "# Research Wiki\n\n## IMPACTED\n\n逐字快照\n"
    report = judge_and_report(client, scenario, answers, tmp_path, query_usage=usage, final_research_wiki=wiki)
    markdown_path = tmp_path / "experiment_report_week_01.md"
    markdown = markdown_path.read_text(encoding="utf-8")
    assert client.calls == 1
    assert all(report["probes"][0]["results"][name]["verdict"] == "FAIL" for name in AGENT_NAMES)
    assert "20 条历史科研笔记" in markdown and "前 5 条" in markdown
    assert "0/5（0%）" in markdown and "StaticAppendWikiAgent 为 20.0%" in markdown
    assert wiki in markdown and "测试回复-0" in markdown
    assert not (tmp_path / "experiment_report.md").exists()
    markdown_path.unlink()
    render_saved_report(tmp_path)
    assert markdown_path.read_text(encoding="utf-8") == markdown

    # P1 has two categories: correcting C1 must not silently pass C2 or the entire probe.
    pid = scenario["probes"][0]["probe_id"]
    report["verified_corrections"] = [{"probe_id": pid, "agent": AGENT_NAMES[0],
                                       "criterion": "C1", "verdict": "PASS", "reason": "测试复核 | 引文"}]
    immutable = json.dumps(report, ensure_ascii=False)
    reviewed = _markdown(report)
    assert "机器裁判原始整题通过率" in reviewed
    comparison = reviewed.split("### 复核后整题通过率")[1].split("## 机器裁判原始分类统计")[0]
    assert "| 0/5（0%） | 0/5（0%） | 0/5（0%） |" in comparison
    error = report["probes"][0]["criteria"]["C1"]["error"]
    assert f"| {error} | 1/1 | 0/1 | 0/1 |" in comparison
    assert "FAIL | PASS | 测试复核 &#124; 引文" in comparison
    assert json.dumps(report, ensure_ascii=False) == immutable
