from backend import app as server
from backend import wiki_api
from backend.wiki_state.agent import WikiStateAgent
from backend.wiki_state.day_fixture import PROBES, TURNS, scripted_model


def test_offline_example_is_separate_from_personal_state(tmp_path, monkeypatch):
    root = tmp_path / "personal"
    monkeypatch.setitem(server.app.config, "WIKI_STATE_DIR", root)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    client = server.app.test_client()
    result = client.get("/api/wiki/demo")
    assert result.status_code == 200
    demo = result.get_json()
    assert demo["mode"] == "scripted"
    assert [q["revision"] for q in demo["queries"]] == [3, 5, 5]
    assert not root.exists()
    assert client.post("/api/wiki/query", json={"user_query": "实验停在哪里？"}).status_code == 503
    assert client.get("/api/wiki").get_json()["snapshot"]["revision"] == 0


def test_persisted_write_and_read_through_flask(tmp_path, monkeypatch):
    monkeypatch.setitem(server.app.config, "WIKI_STATE_DIR", tmp_path / "personal")
    monkeypatch.setattr(wiki_api, "live_agent", lambda store: WikiStateAgent(store, scripted_model))
    client = server.app.test_client()
    for number, (timestamp, message) in enumerate(TURNS[:3], 1):
        body = {"turn_id": f"test-{number}", "timestamp": timestamp, "user_msg": message}
        result = client.post("/api/wiki/turns", json=body)
        assert result.status_code == 200
        assert result.get_json()["receipt"]["revision"] == number
    assert client.post("/api/wiki/turns", json=body).get_json()["snapshot"]["revision"] == 3
    assert client.post("/api/wiki/turns", json={**body, "user_msg": "不同的一轮"}).status_code == 409
    _, when, question = PROBES[0]
    answer = client.post("/api/wiki/query", json={"timestamp": when, "user_query": question,
                                                  "domain": "research"}).get_json()
    assert answer["query_analysis"]["premise_verdict"] == "IMPACTED"
    assert client.get("/api/wiki").get_json()["snapshot"]["revision"] == 3
    assert client.post("/api/wiki/turns", json={"user_msg": 1}).status_code == 400
