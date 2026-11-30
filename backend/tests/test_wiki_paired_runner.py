import json
from types import SimpleNamespace

import pytest

from backend.wiki_state.benchmark_cases import CASES
from backend.wiki_state.eval_paired import CONDITIONS, _schedule, provider_transport, run_benchmark


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_dry_run_is_reproducible_and_has_no_experiment_scores(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    result = run_benchmark(tmp_path, models=["slot1", "slot2"], repeats=4)
    manifest = read(tmp_path / "manifest.json")
    assert result == {"mode": "dry_run", "planned_requests": len(manifest["schedule"]), "executed_requests": 0}
    assert set(p.name for p in tmp_path.iterdir()) == {"manifest.json", "inputs.json"}
    assert manifest["schedule"] == [{**unit, "input_bytes": saved["input_bytes"]}
                                    for unit, saved in zip(_schedule(CASES, ["slot1", "slot2"], 4, 42),
                                                           manifest["schedule"], strict=True)]
    case = CASES[0]
    target = case["id"] + "/" + case["counterfactual"]["probe_id"]
    units = [u for u in manifest["schedule"] if u["model"] == "slot1" and u["input_id"].rsplit("/", 1)[0] == target]
    orders = []
    for repeat in range(1, 5):
        block = [u for u in units if u["repeat"] == repeat]
        assert len(block) == 5
        assert all(u["display_to_canonical"] == block[0]["display_to_canonical"] for u in block)
        orders.append([u["input_id"].split("/")[-1] for u in block if not u["input_id"].endswith("counterfactual")])
    assert all(set(column) == set(CONDITIONS) for column in zip(*orders))
    with pytest.raises(ValueError, match="空输出目录"):
        run_benchmark(tmp_path, models=["slot1"], repeats=1)


def test_exact_requests_canonical_scores_and_failures_are_logged(tmp_path):
    requests = []

    def sample(request):
        requests.append(request)
        if len(requests) == 1:
            raise OSError("should never be logged")
        content = "not-json" if len(requests) == 2 else json.dumps(
            {"choice": "A", "rationale": "按记录交接。", "evidence_ids": []}, ensure_ascii=False,
        )
        return {"content": content, "model": "served-snapshot", "usage": {"prompt_tokens": 100}, "finish_reason": "stop"}

    run_benchmark(tmp_path, models=["slot"], repeats=1, live=True, transport=sample, cases=CASES[:1])
    rows = [json.loads(line) for line in (tmp_path / "trials.jsonl").read_text(encoding="utf-8").splitlines()]
    summary = read(tmp_path / "summary.json")
    assert summary["executed_requests"] == summary["planned_requests"] == len(requests)
    assert summary["errors"] == 2
    assert [row["request"] for row in rows] == requests
    assert "should never be logged" not in str(rows)
    assert rows[1]["provider_response"]["content"] == "not-json"
    inputs = read(tmp_path / "inputs.json")
    for row in rows:
        entry = inputs[row["input_id"]]
        payload = json.loads(row["request"]["messages"][1]["content"])
        assert set(payload) == {"domain", "question", "choices", "memory"}
        assert payload["memory"] == entry["memory"]
        assert row["read_event_ids"] == entry["read_event_ids"]
        if row["status"] == "ok":
            canonical = row["display_to_canonical"]["A"]
            assert row["answer"]["choice"] == canonical
            assert row["score"]["correct"] == (canonical == entry["rubric"]["correct_choice"])
            assert payload["choices"]["A"] == entry["choices"][canonical]
        if row["variant"] == "counterfactual":
            receipt = entry["intervention"]
            assert receipt["original"] != receipt["replacement"]
            assert any(receipt["replacement"] in event["user_msg"] for event in row["review_context"])
    assert len(read(tmp_path / "blind_review.json")) == len(rows) - 2
    assert rows[0]["error"]["stage"] == "provider"


def test_preflight_rejects_oversize_instead_of_truncating_or_calling(tmp_path):
    def never_send(request):
        pytest.fail("Over-budget request should fail before dispatch.")

    with pytest.raises(ValueError, match="exceeds"):
        run_benchmark(tmp_path, models=["m"], repeats=1, max_input_bytes=128, live=True, transport=never_send)
    assert not list(tmp_path.iterdir())


def test_provider_transport_keeps_sdk_metadata_and_disables_hidden_retries(monkeypatch):
    import openai

    class Client:
        def __init__(self, **settings):
            assert settings == {"api_key": "test-only", "base_url": None, "timeout": 45.0, "max_retries": 0}
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.complete))

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def complete(self, **kwargs):
            assert kwargs["model"] == "requested"
            choice = SimpleNamespace(message=SimpleNamespace(content="{}"), finish_reason="stop")
            usage = SimpleNamespace(model_dump=lambda: {"prompt_tokens": 11, "completion_tokens": 2})
            return SimpleNamespace(choices=[choice], model="served", id="receipt", usage=usage,
                                   system_fingerprint="fp")

    monkeypatch.setattr(openai, "OpenAI", Client)
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    with provider_transport() as send:
        result = send({"model": "requested"})
    assert result == {"content": "{}", "finish_reason": "stop", "model": "served", "request_id": "receipt",
                      "system_fingerprint": "fp", "usage": {"prompt_tokens": 11, "completion_tokens": 2}}
