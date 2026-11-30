import json
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

import pytest

from backend.tests.test_parttime_experiment import RecordingClient, isolation_scenario
from backend.wiki_state.deepseek_client import DeepSeekClient
from backend.wiki_state.parttime_experiment import run_experiment
from backend.wiki_state.parttime_judge import render_saved_report


def test_provider_reports_are_captured_before_json_validation_even_on_retries():
    def response(status, content, tokens=None):
        envelope = {"choices": [{"finish_reason": "stop", "message": {"content": content}}]}
        if status != 200:
            envelope = {"error": {"message": "Temporary server error"}}
        if tokens is not None:
            envelope["usage"] = {"prompt_tokens": tokens}
        return MagicMock(status=status, read=lambda: json.dumps(envelope).encode())

    conn = MagicMock()
    conn.getresponse.side_effect = [
        response(200, "outside scope", 400), response(503, "", 4),
        response(200, "bad json", 31), response(200, '{"ok":true}', 52),
        response(200, "no count"), response(200, "outside scope", 500),
    ]
    client = DeepSeekClient("test", "unittest")
    records = []
    with patch("http.client.HTTPSConnection", return_value=conn), patch("time.sleep"):
        client.text("write", {})
        with client.observe_usage(records.append):
            assert client.json("JSON", {"stage": "audit"}) == {"ok": True}
            assert client.text("answer", {}) == "no count"
        client.text("judge", {})
    assert [(r["stage"], r["attempt"], r["http_status"], r["prompt_tokens"]) for r in records] == [
        ("audit", 1, 503, 4), ("audit", 2, 200, 31), ("audit", 3, 200, 52), ("answer", 1, 200, None)
    ]


class MeteredReader(RecordingClient):
    def __init__(self, *, interrupt_read=False):
        super().__init__()
        self.record = None
        self.interrupt_read = interrupt_read

    @contextmanager
    def observe_usage(self, record):
        self.record = record
        try:
            yield
        finally:
            self.record = None

    def text(self, system, payload):
        self.record({"stage": "answer", "attempt": 1, "http_status": 200,
                     "prompt_tokens": 7 if "notes" in payload else None})
        return super().text(system, payload)

    def json(self, system, payload, *, validate):
        if self.record:
            self.record({"stage": payload["stage"], "attempt": 1, "http_status": 200, "prompt_tokens": 10})
            if self.interrupt_read:
                raise RuntimeError("interrupted after provider response")
        return super().json(system, payload, validate=validate)


def test_resume_retains_partial_reader_usage_and_embeds_exact_final_wiki(tmp_path):
    scenario = isolation_scenario()
    judge = RecordingClient()
    with pytest.raises(RuntimeError, match="interrupted after provider response"):
        run_experiment(scenario, MeteredReader(interrupt_read=True), judge, tmp_path)
    assert not judge.calls
    run_experiment(scenario, MeteredReader(), judge, tmp_path, resume=True)
    usage = json.loads((tmp_path / "probe_usage.json").read_text(encoding="utf-8"))
    result = json.loads((tmp_path / "judge_results.json").read_text(encoding="utf-8"))
    ledger = result["query_input_tokens"]
    state = "StateAdjudicatedWikiAgent"
    pid = scenario["probes"][0]["probe_id"]
    assert [r["stage"] for r in usage[pid][state]] == ["route", "route", "audit", "answer"]
    assert ledger[state]["per_probe"][pid]["prompt_tokens"] == 40
    assert ledger[state]["mean_prompt_tokens"] == 32.5
    assert ledger["StaticAppendWikiAgent"]["mean_prompt_tokens"] == 7
    assert ledger["RawChatAgent"]["mean_prompt_tokens"] is None
    assert len(judge.calls) == 1
    wiki = (tmp_path / "wiki_views/Research_Wiki.md").read_text(encoding="utf-8")
    assert result["final_research_wiki"] == wiki
    render_saved_report(tmp_path)
    markdown = (tmp_path / "experiment_report.md").read_text(encoding="utf-8")
    assert wiki in markdown
    assert "32.50" in markdown and "缺数" in markdown
