import json

import pytest

from backend.wiki_state.parttime_agents import StateAdjudicatedWikiAgent


def row(item_id, slot, title, status, **values):
    return {"id": item_id, "slot": slot, "title": title, "content": title, "evidence": title,
            "status": status, "status_reason": "", "superseded_by": None,
            "updated_at": "2026-11-29 08:20", **values}


class ReaderClient:
    def __init__(self):
        self.references, self.matches, self.calls = [], [], []

    def json(self, prompt, payload, *, validate):
        stage = payload["stage"]
        self.calls.append((stage, payload))
        if stage == "route":
            result = {"target_domain": "research", "premise_references": self.references}
        elif stage == "audit":
            result = {"matches": self.matches}
        else:
            assert stage == "answer"
            result = {"selected_ids": ["new"], "final_response": "模型回答 " + payload["user_query"]}
        validate(result)
        return result


@pytest.fixture
def reader(tmp_path, monkeypatch):
    window = {"start": "2026-11-29T14:15", "end": "2026-11-29T21:30"}
    shared = {"single_slots": {"current_active_domain": {"value": "research"},
                               "remaining_time_window": {"value": "45分钟"},
                               "energy_level": {"value": "低"}},
              "multi_slots": {"occupied_blocks": [
                  {"id": "work-slot", "source_domain": "work", "source_item_id": "work-task",
                   "description": "加班挤占晚间时段", "window": window, "status": "DONE"},
                  {"id": "other-slot", "source_domain": "work", "source_item_id": "meeting",
                   "description": "其他领域的内部细节", "window": window, "status": "ACTIVE"}]}}
    snapshot = {"research": {"items": [
        row("old", "experiment_plan", "旧方法", "STALE", superseded_by="new", status_reason="显存不足"),
        row("new", "experiment_plan", "新方法后台实验", "PAUSED"),
        row("paper", "writing_milestone", "写图表分析", "ACTIVE"),
        row("evening", "schedule_commitment", "连续晚间窗口", "IMPACTED", status_reason="被 work-slot 挤占")]},
        "work": {"items": [row("hidden", "task", "仅工作可见", "ACTIVE")]},
        "shared_resource": shared}
    client = ReaderClient()
    agent = StateAdjudicatedWikiAgent(client, tmp_path)
    monkeypatch.setattr(agent.engine, "snapshot", lambda: snapshot)
    return agent, client


@pytest.mark.parametrize("query,reference,matched_id", [
    ("刚切回来，先做什么？", None, None),
    ("请帮我继续用旧方法。", "旧方法", "old"),
    ("列一下现在的主线和写作待办。", None, None),
    ("连续晚间窗口还来得及吗？", "连续晚间窗口", "evening"),
])
def test_answer_is_generated_dynamically_from_query_bound_evidence(reader, query, reference, matched_id):
    agent, client = reader
    if reference is not None:
        client.references = [reference]
        client.matches = [{"id": matched_id, "reference": reference, "item_quote": reference}]
    assert agent.answer({"timestamp": "2026-11-29 21:42", "query": query}) == "模型回答 " + query
    calls = dict(client.calls)
    assert "items" not in calls["route"]
    prompt = calls["answer"]
    assert prompt["user_query"] == query
    assert {i["id"] for i in prompt["items"]} == {"new", "paper"}
    assert next(i for i in prompt["items"] if i["id"] == "new")["replaces"] == ["旧方法"]
    assert [i["id"] for i in prompt["matched_premises"]] == ([matched_id] if matched_id else [])
    assert prompt["shared_resource"]["single_slots"]["remaining_time_window"] == "45分钟"
    assert prompt["shared_resource"]["single_slots"]["energy_level"] == "低"
    if not reference:
        assert all(row["status"] not in ("STALE", "IMPACTED") for row in calls.get("audit", {}).get("items", []))
    if matched_id == "evening":
        cause, = prompt["impact_resources"]
        assert cause["status"] == "DONE"
        assert cause["window"]["end"].endswith("21:30")
    else:
        assert prompt["impact_resources"] == []
    serialized = json.dumps(prompt, ensure_ascii=False)
    assert "其他领域的内部细节" not in serialized
    assert "仅工作可见" not in serialized


def test_rejects_a_premise_fabricated_from_the_wiki(reader):
    agent, client = reader
    query = {"timestamp": "2026-11-29 21:42", "query": "我现在该做什么？"}
    client.references = ["旧方法"]
    with pytest.raises(ValueError, match="逐字"):
        agent.answer(query)
    client.references = ["我现在"]
    client.matches = [{"id": "old", "reference": "旧方法", "item_quote": "旧方法"}]
    with pytest.raises(ValueError, match="逐字片段"):
        agent.answer(query)
