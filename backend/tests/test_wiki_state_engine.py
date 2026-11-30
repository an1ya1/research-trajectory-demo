from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from backend.wiki_state import state_engine
from backend.wiki_state.state_engine import RevisionConflict, StateEngine, ValidationError, render_views


NOW = "2026-11-28T09:00:00+08:00"
QUOTE = "已开始"


def add(identifier="res_A", slot="hypothesis", cardinality="single", domain="research"):
    return {"op": "ADD_ITEM", "domain": domain, "item": {
        "id": identifier, "title": identifier, "slot": slot, "content": QUOTE,
        "status": "ACTIVE", "cardinality": cardinality, "evidence": QUOTE}}


def change(identifier, status, **fields):
    return {"op": "UPDATE_STATUS", "domain": "research", "target_id": identifier,
            "fields": {"status": status, "status_reason": "用户明确要求。", **fields}}


def turn(engine, revision, *ops, turn_id=None, timestamp=NOW, message=QUOTE):
    return engine.apply_turn(timestamp, message, "", {}, {"ops": list(ops), "reasoning": "用户原话"},
                             revision, turn_id or f"turn-{revision + 1}")


def test_transactional_replacement_checkpoint_and_history(tmp_path):
    engine = StateEngine(tmp_path)
    first = turn(engine, 0, add(), add("project1", "active_project"))
    assert first["research"]["active_project"] == "project1"
    second = turn(engine, 1, change("res_A", "STALE", superseded_by="res_B"), add("res_B"))
    checkpoint = {"stopped_at": "等待实验结果", "next_action": "看结果", "estimated_effort": "未知"}
    third = turn(engine, 2, change("res_B", "PAUSED", checkpoint=checkpoint))
    restarted = StateEngine(tmp_path)
    assert restarted.snapshot(1) == first
    assert restarted.snapshot(2) == second
    assert restarted.snapshot() == third
    assert restarted.views() == render_views(third)
    assert "等待实验结果" in restarted.views()["research"]
    assert restarted.history()[-1]["decision"]["ops"][0]["fields"]["checkpoint"] == checkpoint
    assert restarted.find_turn("turn-3") == restarted.receipt(3)
    # Replaying the original turn after a later commit returns the original receipt's revision.
    assert turn(restarted, 0, turn_id="turn-1") == first
    with pytest.raises(RevisionConflict):
        turn(restarted, 0, turn_id="turn-1", message="不同输入")


@pytest.mark.parametrize("bad_patch", [
    add("res_B"),  # same single slot
    add("res_A", "task", "multi"),  # duplicate ID
    add("res_B", "deliverable", "multi"),  # work slot in research
    change("res_A", "STALE", superseded_by="missing"),
    change("res_A", "STALE", superseded_by="res_A"),
    change("res_A", "PAUSED", checkpoint={"stopped_at": "后台运行"}),
    change("res_A", "IMPACTED", status_reason="猜测时间不足"),
    change("res_A", "DONE", evidence="未发生"),
    {"op": "REFINE_ITEM", "domain": "research", "target_id": "res_A", "fields": {"status": "DONE"}},
    {"op": "UPDATE_SHARED", "multi_add": [{"id": "blk", "slot": "occupied_blocks",
      "description": "工作占用", "source_domain": "work", "source_item_id": "missing"}]},
])
def test_invalid_patch_rolls_back_whole_batch(tmp_path, bad_patch):
    engine = StateEngine(tmp_path)
    original = turn(engine, 0, add())
    with pytest.raises(ValidationError):
        turn(engine, 1, {"op": "UPDATE_SHARED", "single_updates": {"energy_level": "低"}}, bad_patch)
    assert engine.snapshot() == original
    assert engine.history() == [engine.receipt(1)]


def test_resource_propagation_link_and_domain_isolation(tmp_path):
    engine = StateEngine(tmp_path)
    turn(engine, 0, add())
    work = add("work1", "deliverable", "multi", "work")
    work["item"]["content"] = "客户内部字段"
    shared = {"op": "UPDATE_SHARED", "multi_add": [{"id": "block", "slot": "occupied_blocks",
              "description": "工作占用下午时段", "source_domain": "work", "source_item_id": "work1"}]}
    turn(engine, 1, change("res_A", "IMPACTED", status_reason="时段冲突 (work1)."), work, shared)
    assert "客户内部字段" not in engine.views()["research"]
    assert "客户内部字段" in engine.views()["work"]
    turn(engine, 2, {"op": "UPDATE_SHARED", "multi_add": [
        {"id": "block", "slot": "occupied_blocks", "status": "DONE"}]})
    assert engine.snapshot()["research"]["items"][0]["status"] == "IMPACTED"
    assert len(engine.snapshot()["shared_resource"]["multi_slots"]["occupied_blocks"]) == 1


@pytest.mark.parametrize("timestamp", ["2026-11-28T08:59:59+08:00", "2026-11-28T10:00:00"])
def test_temporal_order(tmp_path, timestamp):
    engine = StateEngine(tmp_path)
    turn(engine, 0, add())
    with pytest.raises(ValidationError):
        turn(engine, 1, timestamp=timestamp)
    assert engine.snapshot()["revision"] == 1


def test_concurrent_compare_and_swap(tmp_path):
    engine = StateEngine(tmp_path)
    barrier = Barrier(2)

    def write(identifier):
        writer = StateEngine(tmp_path)
        barrier.wait(timeout=5)
        try:
            turn(writer, 0, add(identifier), turn_id=identifier)
        except RevisionConflict:
            return False
        return True

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(write, ("first", "second"))) == [False, True]
    assert len(engine.history()) == 1


def test_view_write_failure_leaves_published_revision_intact(tmp_path, monkeypatch):
    engine = StateEngine(tmp_path)
    before = engine.snapshot()
    write = state_engine._write

    def fail(path, contents):
        if path.name == "Work_Wiki.md":
            raise OSError("interrupted write")
        write(path, contents)

    monkeypatch.setattr(state_engine, "_write", fail)
    with pytest.raises(OSError):
        turn(engine, 0, add())
    assert engine.snapshot() == before
    assert engine.history() == []
