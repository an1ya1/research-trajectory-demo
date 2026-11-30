import pytest

from backend.wiki_state.parttime_experiment import _reuse_state, _seed_frozen_controls, load_json, save_json


def test_state_rerun_imports_only_the_two_matched_controls(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    scenario = {"probes": [{"probe_id": "P1", "query": "恢复进度"}]}
    config = {"scenario_sha256": "same", "agent_model": "same", "judge_requested": "same"}
    names = ("RawChatAgent", "StaticAppendWikiAgent", "StateAdjudicatedWikiAgent")
    answers = {"P1": {n: n for n in names}}
    usage = {"P1": {n: [{"prompt_tokens": i + 1}] for i, n in enumerate(names)}}
    for file, data in (("scenario.json", scenario), ("run.json", config), ("answers.json", answers),
                       ("probe_usage.json", usage), ("static_retrieval.json", {"P1": list(range(5))})):
        save_json(old / file, data)
    _seed_frozen_controls(old, new, scenario, config)
    assert load_json(new / "answers.json") == {"P1": {n: answers["P1"][n] for n in names[:2]}}
    assert load_json(new / "probe_usage.json") == {"P1": {n: usage["P1"][n] for n in names[:2]}}
    assert load_json(new / "static_retrieval.json") == load_json(old / "static_retrieval.json")
    with pytest.raises(ValueError, match="语料"):
        _seed_frozen_controls(old, tmp_path / "mismatched", {"probes": []}, config)


def test_reread_copies_committed_revisions_without_cached_queries(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    new.mkdir()
    config = {"scenario_sha256": "same", "state_agent_version": 2, "agent_model": "same"}
    turn = {"turn_id": 1, "timestamp": "2026-12-01 12:00", "user": "检查日志", "assistant": "收到"}
    receipt = {"turn_id": "1", "timestamp": turn["timestamp"], "user_msg": turn["user"],
               "assistant_msg": turn["assistant"]}
    save_json(old / "run.json", config)
    save_json(old / "read_checkpoints" / "old.json", {"stages": {"answer": "原回答"}})
    (old / "revisions" / "00000000").mkdir(parents=True)
    save_json(old / "revisions" / "00000001" / "turn.json", receipt)
    with pytest.raises(ValueError, match="快照"):
        _reuse_state(old, new, {"turns": [{**turn, "user": "不同对话"}]}, config)
    assert not (new / "revisions").exists()
    _reuse_state(old, new, {"turns": [turn]}, config)
    assert load_json(new / "revisions" / "00000001" / "turn.json") == receipt
    assert not (new / "read_checkpoints").exists()
