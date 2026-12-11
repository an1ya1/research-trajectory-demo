"""任务2回归：token 鉴权服务、共享层脱敏、身份档案注入与 MCP 协议。

服务与 MCP 的写入/查询用离线剧本夹具打桩，只验证流程与隔离边界，
不构成模型效果证据。
"""

import json

import pytest
from flask import Flask

from backend import memory_service
from backend.wiki_state.day_fixture import PROBES, TURNS, scripted_model
from memory_core import create_store
from memory_core.api import identity_note
from memory_core.state_engine import StateEngine
from memory_core import mcp_server


TOKEN = "test-token-123"


def make_store(tmp_path, profiles=None):
    store = create_store(tmp_path / "wiki", domain_profiles=profiles, model=scripted_model)
    return store


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "offline-test")  # 只切换 mode 判定，不打真实模型
    store = make_store(tmp_path)
    monkeypatch.setattr(memory_service, "store", lambda: store)
    app = Flask(__name__)
    app.config["MEMORY_SERVICE_TOKEN"] = TOKEN
    app.register_blueprint(memory_service.memory)
    return app.test_client()


def auth(token=TOKEN):
    return {"Authorization": f"Bearer {token}"}


def test_missing_token_rejected(client):
    assert client.get("/api/memory/snapshot").status_code == 401
    assert client.post("/api/memory/write", json={}).status_code == 401


def test_wrong_token_rejected(client):
    assert client.get("/api/memory/snapshot", headers=auth("wrong")).status_code == 401


def test_unset_token_fails_closed(tmp_path, monkeypatch):
    monkeypatch.delenv("MEMORY_SERVICE_TOKEN", raising=False)
    app = Flask(__name__)
    app.register_blueprint(memory_service.memory)
    response = app.test_client().get("/api/memory/snapshot", headers=auth())
    assert response.status_code == 503


def test_write_query_snapshot_loop(client):
    timestamp, message = TURNS[0]
    written = client.post("/api/memory/write", headers=auth(),
                          json={"timestamp": timestamp, "user_msg": message, "turn_id": "svc-1"})
    assert written.status_code == 200
    assert written.get_json()["snapshot"]["revision"] == 1
    # 幂等重试
    again = client.post("/api/memory/write", headers=auth(),
                        json={"timestamp": timestamp, "user_msg": message, "turn_id": "svc-1"})
    assert again.get_json()["snapshot"]["revision"] == 1
    for number, (ts, msg) in enumerate(TURNS[1:3], 2):
        assert client.post("/api/memory/write", headers=auth(),
                           json={"timestamp": ts, "user_msg": msg,
                                 "turn_id": f"svc-{number}"}).status_code == 200
    _, query_time, question = PROBES[0]
    queried = client.post("/api/memory/query", headers=auth(),
                          json={"timestamp": query_time, "user_query": question,
                                "domain": "research"})
    assert queried.status_code == 200
    assert queried.get_json()["query_analysis"]["premise_verdict"] == "IMPACTED"
    snap = client.get("/api/memory/snapshot", headers=auth())
    assert snap.status_code == 200
    assert snap.get_json()["snapshot"]["revision"] == 3


def test_conflict_maps_to_409(client):
    timestamp, message = TURNS[0]
    client.post("/api/memory/write", headers=auth(),
                json={"timestamp": timestamp, "user_msg": message, "turn_id": "svc-dup"})
    response = client.post("/api/memory/write", headers=auth(),
                           json={"timestamp": timestamp, "user_msg": "另一段完全不同的话。",
                                 "turn_id": "svc-dup"})
    assert response.status_code == 409


def test_health_reports_profiles(client):
    response = client.get("/api/memory/health", headers=auth())
    assert response.status_code == 200
    body = response.get_json()
    assert body["mode"] == "live"
    assert set(body["domains"]) == {"research", "work"}


# ---- 共享层脱敏（任务2第一项：堵住 live 验证发现的泄漏面） ----

def seed_private_block(engine, description):
    message = "周六上午要陪母亲去医院复查，这是家庭安排。"
    ops = [
        {"op": "ADD_ITEM", "domain": "research", "item": {
            "id": "r1", "slot": "task", "cardinality": "multi", "title": "陪母亲复查",
            "content": "家庭安排", "status": "ACTIVE", "status_reason": "用户说明。",
            "evidence": message}},
        {"op": "UPDATE_SHARED", "multi_add": [{
            "slot": "occupied_blocks", "id": "blk1", "source_domain": "research",
            "source_item_id": "r1", "description": description, "status": "ACTIVE",
            "window": {"start": "2026-12-12T08:00:00+08:00",
                       "end": "2026-12-12T12:00:00+08:00"}}]},
    ]
    return engine.apply_turn("2026-12-11T09:00:00+08:00", message, "", {}, {"ops": ops}, 0, "p1")


def test_shared_description_with_private_phrase_is_sanitized(tmp_path):
    engine = StateEngine(tmp_path)
    state = seed_private_block(engine, "周六上午要陪母亲去医院复查，这是家庭安排")
    block = state["shared_resource"]["multi_slots"]["occupied_blocks"][0]
    assert "母亲" not in block["description"]
    assert "医院" not in block["description"]
    # 资源约束（时间窗）必须穿透，不能被脱敏误伤
    assert block["window"]["start"] == "2026-12-12T08:00:00+08:00"
    # 审计原文保留在回执与来源域条目中
    assert "母亲" in engine.receipt(1)["user_msg"]
    assert "陪母亲复查" in state["research"]["items"][0]["title"]


def test_shared_description_with_item_title_is_sanitized(tmp_path):
    engine = StateEngine(tmp_path)
    state = seed_private_block(engine, "占用：陪母亲复查（上午）")
    block = state["shared_resource"]["multi_slots"]["occupied_blocks"][0]
    assert "陪母亲复查" not in block["description"]
    assert block["window"]["end"] == "2026-12-12T12:00:00+08:00"


def test_time_only_description_survives(tmp_path):
    engine = StateEngine(tmp_path)
    state = seed_private_block(engine, "占用时段 08:00–12:00")
    block = state["shared_resource"]["multi_slots"]["occupied_blocks"][0]
    assert block["description"] == "占用时段 08:00–12:00"


def test_sanitized_snapshot_stable_on_retry(tmp_path):
    engine = StateEngine(tmp_path)
    message = "周六上午要陪母亲去医院复查，这是家庭安排。"
    first = seed_private_block(engine, "周六上午要陪母亲去医院复查，这是家庭安排")
    again = engine.apply_turn("2026-12-11T09:00:00+08:00", message, "", {}, {"ops": []}, 0, "p1")
    assert again == first


# ---- 身份档案注入 ----

def test_identity_note_prefixes_prompts(tmp_path):
    profiles = {
        "research": {"role": "客户经理", "project": "零售客户维护", "anchors": ["客户", "理财"]},
        "work": {"role": "合规专员", "project": "内控检查", "anchors": ["合规", "审计"]},
    }
    seen = []

    def model(prompt, payload):
        seen.append(prompt)
        return scripted_model(prompt, payload)

    store = create_store(tmp_path / "wiki", domain_profiles=profiles, model=model)
    store.write(TURNS[0][0], TURNS[0][1], turn_id="id-1")
    assert seen and all("客户经理" in p and "合规专员" in p for p in seen)
    # 档案随版本落盘，可追溯
    assert store.snapshot()["research"]["domain_profile"]["role"] == "客户经理"


def test_identity_note_empty_profiles():
    assert identity_note(None) == ""
    assert identity_note({}) == ""


# ---- MCP 协议 ----

def test_mcp_initialize_and_tools_list():
    init = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                              "params": {"protocolVersion": "2024-11-05"}})
    assert init["result"]["serverInfo"]["name"] == "memory-core"
    listed = mcp_server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    names = {tool["name"] for tool in listed["result"]["tools"]}
    assert names == {"memory_write", "memory_query", "memory_snapshot"}


def test_mcp_notification_has_no_response():
    assert mcp_server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None


def test_mcp_write_query_snapshot_loop(tmp_path, monkeypatch):
    store = make_store(tmp_path)
    monkeypatch.setattr(mcp_server, "_store", lambda: store)

    def call(request_id, name, arguments):
        return mcp_server.handle({"jsonrpc": "2.0", "id": request_id, "method": "tools/call",
                                  "params": {"name": name, "arguments": arguments}})

    written = call(1, "memory_write", {"timestamp": TURNS[0][0], "user_msg": TURNS[0][1],
                                       "turn_id": "mcp-1"})
    assert not written["result"].get("isError")
    assert json.loads(written["result"]["content"][0]["text"])["snapshot"]["revision"] == 1
    for number, (ts, msg) in enumerate(TURNS[1:3], 2):
        assert not call(number, "memory_write", {"timestamp": ts, "user_msg": msg,
                                                 "turn_id": f"mcp-{number}"})["result"].get("isError")
    _, query_time, question = PROBES[0]
    queried = call(10, "memory_query", {"timestamp": query_time, "user_query": question,
                                        "domain": "research"})
    body = json.loads(queried["result"]["content"][0]["text"])
    assert body["query_analysis"]["premise_verdict"] == "IMPACTED"
    snap = call(11, "memory_snapshot", {})
    assert json.loads(snap["result"]["content"][0]["text"])["snapshot"]["revision"] == 3


def test_mcp_unknown_tool_is_error():
    response = mcp_server.handle({"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                                  "params": {"name": "nope", "arguments": {}}})
    assert response["result"]["isError"] is True


def test_mcp_unknown_method_is_error():
    response = mcp_server.handle({"jsonrpc": "2.0", "id": 6, "method": "resources/list"})
    assert response["error"]["code"] == -32601


def test_write_retries_once_with_feedback(tmp_path):
    """抽取首次自相矛盾（闲聊标记＋候选）时，带校验反馈重抽一次应成功。"""
    calls = []

    def flaky_model(prompt, payload):
        calls.append(payload["stage"])
        if payload["stage"] == "extract" and calls.count("extract") == 1:
            return {"detected_domain": "chitchat",
                    "domain_switch": {"occurred": False, "from_domain": None, "to_domain": None},
                    "state_candidates": [{"target_domain": "work", "slot": "meeting",
                                          "summary": "新增会议", "evidence": TURNS[0][1][:12],
                                          "potential_invalidation": False}]}
        if payload["stage"] == "extract":
            assert "上一次输出未通过校验" in prompt  # 重试必须携带反馈
        return scripted_model(prompt, payload)

    store = create_store(tmp_path / "wiki", model=flaky_model)
    snapshot = store.write(TURNS[0][0], TURNS[0][1], turn_id="retry-1")
    assert snapshot["revision"] == 1
    assert calls.count("extract") == 2


def test_write_persistent_contradiction_still_fails(tmp_path):
    """两次都自相矛盾时如实报错，不放松校验。"""
    def bad_model(prompt, payload):
        if payload["stage"] == "extract":
            return {"detected_domain": "chitchat",
                    "domain_switch": {"occurred": False, "from_domain": None, "to_domain": None},
                    "state_candidates": [{"target_domain": "work", "slot": "meeting",
                                          "summary": "新增会议", "evidence": TURNS[0][1][:12],
                                          "potential_invalidation": False}]}
        return scripted_model(prompt, payload)

    store = create_store(tmp_path / "wiki", model=bad_model)
    from memory_core.model_config import LLMError
    with pytest.raises(LLMError, match="闲聊标记"):
        store.write(TURNS[0][0], TURNS[0][1], turn_id="retry-2")
    assert store.snapshot()["revision"] == 0  # 失败不落盘