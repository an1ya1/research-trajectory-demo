import json

from backend.tests.test_parttime_experiment import isolation_scenario, RecordingClient
from backend.wiki_state.parttime_agents import StaticAppendWikiAgent
from backend.wiki_state.parttime_experiment import run_experiment
from backend.wiki_state.parttime_retrieval import retrieve_notes


def seed_notes():
    return [{"note_id": f"seed-{i}", "timestamp": f"2026-11-{i + 1:02d} 12:00",
             "domain_hint": "research", "content": f"档案代号 NOTE{i} " +
             ("CrossModalAttn 学习率调参 旧设置" if i < 3 else "检索综述")}
            for i in range(20)]


def test_bm25_uses_content_frequencies_and_utf8_lexical_terms():
    notes = [{"content": s} for s in ("CROSSMODALATTN", "CrossModalAttn CrossModalAttn",
                                      "学习率实验", "消融实验", "其他记录", "CrossModalAttention")]
    ranked = retrieve_notes("crossmodalattn", notes)
    assert len(ranked) == 5
    assert ranked[0][0] == notes[1] and ranked[0][1] > ranked[1][1] > 0
    assert ranked[2][1] == 0
    assert retrieve_notes("学习率", notes)[0][0] == notes[2]
    assert [doc for doc, _ in retrieve_notes("无匹配", notes)] == notes[::-1][:5]
    assert retrieve_notes("", []) == []


def test_weekly_rag_saves_only_retrieved_ids_and_never_sends_the_full_corpus(tmp_path):
    scenario = isolation_scenario()
    seeds = seed_notes()
    scenario.update(static_retrieval="bm25", static_seed_notes=seeds)
    scenario["turns"][2]["user"] = "公司的 CrossModalAttn 学习率调参碰到问题。"
    scenario["probes"][0]["query"] = "CrossModalAttn 学习率怎样调参？"
    reader = RecordingClient()
    run_experiment(scenario, reader, RecordingClient(), tmp_path)
    traces = json.loads((tmp_path / "static_retrieval.json").read_text(encoding="utf-8"))
    assert set(traces) == {p["probe_id"] for p in scenario["probes"]}
    docs = {s["note_id"]: s["content"] for s in seeds}
    docs.update({f"turn_{t['turn_id']}": t["user"] for t in scenario["turns"]})
    calls = {p["user_query"]: p for stage, _, p in reader.calls if stage == "static"}
    first = traces[scenario["probes"][0]["probe_id"]]
    assert {r["note_id"] for r in first[:4]} == {"seed-0", "seed-1", "seed-2", "turn_3"}
    for probe in scenario["probes"]:
        rows = traces[probe["probe_id"]]
        payload = calls[probe["query"]]
        assert len(rows) == len(payload["notes"]) == 5
        assert [note["content"] for note in payload["notes"]] == [docs[r["note_id"]] for r in rows]
        assert all(probe["probe_id"] not in str(p) for p in calls.values())
        assert {k for n in payload["notes"] for k in n} == {"content", "timestamp", "domain_hint"}
    # Rebuilding the store on an interrupted run seeds and appends each note exactly once.
    before = (tmp_path / "static_research.md").read_bytes()
    replay = StaticAppendWikiAgent(reader, tmp_path, use_bm25=True, seed_notes=seeds)
    for turn in scenario["turns"]:
        replay.ingest(turn)
    assert len(replay.notes) == len(docs)
    assert before == (tmp_path / "static_research.md").read_bytes()
