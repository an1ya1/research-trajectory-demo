import json

import pytest

from backend.wiki_state.eval_day_sim import run_day
from backend.wiki_state.day_fixture import TURNS, scripted_model


def test_scripted_day_writes_reproducible_report_with_prefix_matched_probes(tmp_path, monkeypatch):
    # Even a configured provider must never receive an offline replay.
    def unexpected_call(*args):
        pytest.fail("scripted replay called a live model")

    monkeypatch.setattr("backend.wiki_state.eval_day_sim.live_model", unexpected_call)
    report = run_day(tmp_path)
    assert report["mode"] == "scripted"
    assert json.loads((tmp_path / "report.json").read_text(encoding="utf-8")) == report
    assert [q["revision"] for q in report["queries"]] == [3, 5, 5]
    assert all(c["passed"] for c in report["checks"]), report["checks"]
    assert all(t["decision"]["ops"] for t in report["turns"])
    assert run_day(tmp_path / "repeat") == report


def test_report_directory_is_never_overwritten(tmp_path):
    (tmp_path / "report.json").write_text("earlier experiment", encoding="utf-8")
    with pytest.raises(ValueError, match="空输出目录"):
        run_day(tmp_path)
    assert (tmp_path / "report.json").read_text(encoding="utf-8") == "earlier experiment"


def test_rejected_model_write_retains_raw_calls_and_last_committed_version(tmp_path, monkeypatch):
    def broken_writer(system, payload):
        if payload["stage"] == "adjudicate" and payload["timestamp"] == TURNS[1][0]:
            return {"reasoning": "合成的无效裁决", "ops": [{"op": "UNKNOWN"}]}
        return scripted_model(system, payload)

    monkeypatch.setenv("OPENAI_API_KEY", "test")
    monkeypatch.setattr("backend.wiki_state.eval_day_sim.live_model", broken_writer)
    with pytest.raises(ValueError, match="unknown op"):
        run_day(tmp_path, live=True)

    failure = json.loads((tmp_path / "failure.json").read_text(encoding="utf-8"))
    assert failure["failure"]["step"] == "wiki_write"
    assert failure["failure"]["committed_revision"] == 1
    assert failure["failure"]["message"] == TURNS[1][1]
    assert len(failure["turns"]) == 1
    calls = [json.loads(line) for line in
             (tmp_path / "model_calls.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [c["payload"]["stage"] for c in calls] == ["extract", "adjudicate"] * 2
    assert calls[-1]["result"]["ops"] == [{"op": "UNKNOWN"}]
    assert not (tmp_path / "report.json").exists()
