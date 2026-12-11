"""memory_core 门面测试：写入幂等、版本冲突、时间校验与跨域隔离。

使用离线剧本夹具（手写模型回包），只验证流程与隔离边界，
不构成模型效果证据。
"""

import json

import pytest

from memory_core import LLMError, RevisionConflict, ValidationError, create_store
from memory_core.api import MemoryStore
from backend.wiki_state.day_fixture import (
    INTERNAL_FIELD,
    PROBES,
    TURNS,
    scripted_model,
)


def make_store(tmp_path):
    store = create_store(tmp_path / "wiki")
    store.agent.model = scripted_model
    return store


def seed_three(store):
    for number, (timestamp, message) in enumerate(TURNS[:3], 1):
        store.write(timestamp, message, turn_id=f"facade-{number}")


def test_create_store_returns_facade(tmp_path):
    store = create_store(tmp_path / "wiki")
    assert isinstance(store, MemoryStore)
    assert store.snapshot()["revision"] == 0
    assert store.history() == []


def test_write_idempotent_retry(tmp_path):
    store = make_store(tmp_path)
    timestamp, message = TURNS[0]
    first = store.write(timestamp, message, turn_id="retry-1")
    assert first["revision"] == 1
    again = store.write(timestamp, message, turn_id="retry-1")
    assert again == first
    assert store.snapshot()["revision"] == 1
    assert len(store.history()) == 1


def test_same_turn_id_different_message_conflicts(tmp_path):
    store = make_store(tmp_path)
    timestamp, message = TURNS[0]
    store.write(timestamp, message, turn_id="dup-1")
    with pytest.raises(RevisionConflict):
        store.write(timestamp, "完全不同的一轮", turn_id="dup-1")
    assert store.snapshot()["revision"] == 1


def test_expected_revision_conflict(tmp_path):
    store = make_store(tmp_path)
    timestamp, message = TURNS[0]
    store.write(timestamp, message, turn_id="rev-1")
    with pytest.raises(RevisionConflict):
        store.engine.apply_turn(TURNS[1][0], TURNS[1][1], "", {}, {"ops": []}, 0, "rev-2")
    assert store.snapshot()["revision"] == 1


def test_timestamp_cannot_go_backwards(tmp_path):
    store = make_store(tmp_path)
    store.write(TURNS[0][0], TURNS[0][1], turn_id="time-1")
    # 直通引擎提交空操作，单独验证时间单调校验，不依赖剧本回包。
    with pytest.raises(ValidationError):
        store.engine.apply_turn("2026-11-28T08:00:00+08:00", "时间上更早的一轮。", "",
                                {}, {"ops": []}, 1, "time-2")
    assert store.snapshot()["revision"] == 1


def test_work_query_isolated_from_research_details(tmp_path):
    store = make_store(tmp_path)
    seed_three(store)
    timestamp, _, question = PROBES[0]
    result = store.query(timestamp, question, "research")
    assert result["query_analysis"]["premise_verdict"] == "IMPACTED"
    work_state = store.snapshot()["work"]
    work_trace = json.dumps(work_state, ensure_ascii=False)
    assert INTERNAL_FIELD not in work_trace
    assert INTERNAL_FIELD not in json.dumps(result, ensure_ascii=False)
    research_state = store.snapshot()["research"]
    assert INTERNAL_FIELD not in json.dumps(research_state, ensure_ascii=False)


def test_query_does_not_advance_revision(tmp_path):
    store = make_store(tmp_path)
    seed_three(store)
    timestamp, _, question = PROBES[0]
    before = store.snapshot()["revision"]
    store.query(timestamp, question, "research")
    assert store.snapshot()["revision"] == before


def test_missing_credentials_are_explicit(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    store = create_store(tmp_path / "wiki")
    with pytest.raises(LLMError, match="OPENAI_API_KEY"):
        store.write(TURNS[0][0], TURNS[0][1], turn_id="live-1")