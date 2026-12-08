"""Freeze four independent scripted histories and project them with the native v4 reader, offline."""
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / "fixtures"
sys.path.insert(0, str(HERE.parents[1]))
from backend.wiki_state import parttime_reader, state_engine
from backend.wiki_state.parttime_agents import StateAdjudicatedWikiAgent


def save(path, obj):
    data = (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    if path.exists():
        assert path.read_bytes() == data, f"Fixture freeze mismatch: {path}"
    else:
        path.write_bytes(data)


def record(identifier, slot, title, text, turn, checkpoint=None):
    return {
        "id": identifier, "slot": slot, "cardinality": "multi", "title": title,
        "content": text, "status": "ACTIVE", "status_reason": "用户本人在记录中说明",
        "evidence": turn["user"], "checkpoint": checkpoint, "superseded_by": None,
        "updated_at": turn["timestamp"],
    }


class Projected(Exception):
    pass


class Capture:
    model = "offline"

    def json(self, system, payload, *, validate):
        if payload["stage"] == "route":
            route = {"target_domain": "research", "resource_scope": "recovery", "premise_references": []}
            validate(route)
            return route
        assert payload["stage"] == "answer"
        self.payload = payload
        self.system = system
        raise Projected


def make(case):
    keys = ("submitted", "work1", "observation", "work2")
    times = [case["date"] + " " + t for t in case["times"]]
    timeline = [
        {"turn": n, "timestamp": times[n - 1], "domain": domain, "user": case[field]}
        for n, (field, domain) in enumerate(zip(keys, ("research", "work", "research", "work")), 1)
    ]
    wiki = state_engine._initial()
    wiki["revision"] = len(timeline)
    wiki["research"]["last_updated"] = times[2]
    wiki["research"]["active_project"] = case["job"]
    checkpoint = {"stopped_at": case["observation"], "next_action": case["pending"], "estimated_effort": "待确认"}
    wiki["research"]["items"].append(record(
        "research_plan", "experiment_plan", case["job"], case["submitted"] + case["observation"],
        timeline[2], checkpoint,
    ))
    wiki["work"]["last_updated"] = times[3]
    wiki["work"]["items"].append(record("shift_handoff", "task", "工作交接", case["work2"], timeline[3]))
    wiki["shared_resource"]["last_updated"] = times[3]
    wiki["shared_resource"]["single_slots"] = {
        slot: {"value": value, "updated_at": times[3], "evidence": case["work2"]}
        for slot, value in (("current_active_domain", "work"), ("remaining_time_window", case["work2"]))
    }
    state_engine._validate_state(wiki)
    capture = Capture()
    with TemporaryDirectory(dir=OUTPUT) as temporary:
        reader = StateAdjudicatedWikiAgent(capture, temporary, anchored=True, state_version=4)
        reader.engine = SimpleNamespace(snapshot=lambda: wiki)
        try:
            reader.answer({"query": case["query"], "timestamp": times[4]})
        except Projected:
            pass
    records = wiki["research"]["items"]
    # Independently authored control specimen. For two cases it deliberately carries a stale work fact.
    good_form = "。".join(case[k] for k in ("opening", "context", "advice", "end")) + "。"
    challenged = good_form.replace(case["context"] + "。", case["context"] + "，", 1)
    parttime_reader.check_calendar(challenged, times[4], capture.payload["calendar"], allow_past=True)
    parttime_reader.check_recovery_opening(good_form, records, times[4])
    try:
        parttime_reader.check_recovery_opening(challenged, records, times[4])
    except ValueError as exc:
        assert str(exc).startswith("正文先用两个以句号收束"), exc
    else:
        raise AssertionError("Challenge unexpectedly passed the native opening check")
    return timeline, wiki, capture, good_form, challenged


def main():
    OUTPUT.mkdir(exist_ok=True)
    source = HERE / "fixture_sources.json"
    cases = json.loads(source.read_text(encoding="utf-8"))
    gold = {}
    for identifier, case in cases.items():
        trajectory, wiki, capture, good_form, challenged = make(case)
        stamp = capture.payload["timestamp"]
        row = {
            "id": identifier, "role": case["role"], "trajectory": trajectory,
            "snapshot": wiki, "payload": capture.payload, "records": wiki["research"]["items"],
            "base_system": capture.system, "challenge_draft": {"final_response": challenged},
            "challenge_source": {"type": "authored_control", "before_join": good_form,
                                 "operator": "将环境句与建议句之间的句号改为逗号，其余文字保持原样"},
        }
        for text in (case["state_quote"], case["pending"]):
            assert text in trajectory[2]["user"]
        assert case["negative_quote"] in trajectory[case["negative_turn"] - 1]["user"]
        gold[identifier] = {
            "object": case["job"], "recent_time": trajectory[2]["timestamp"],
            "query_time": stamp, "work_context": case["work2"],
            "facts": {
                "R1": {"standard": case["state"], "source_turn": 3, "quote": case["state_quote"]},
                "R2": {"standard": case["pending"], "source_turn": 3, "quote": case["pending"]},
            },
            "negative_controls": [
                {"claim": case["negative"], "standard": "没有支持或与更新相反",
                 "source_turn": case["negative_turn"], "quote": case["negative_quote"]},
            ],
            "seeded_error_in_authored_challenge": case["seeded_error"],
        }
        save(OUTPUT / (identifier + ".json"), row)
    save(OUTPUT / "gold.json", gold)
    sealed = [source, Path(__file__), *[OUTPUT / f"{i}.json" for i in cases], OUTPUT / "gold.json"]
    save(OUTPUT / "freeze.json", {str(p.relative_to(HERE)).replace("\\", "/"): sha256(p.read_bytes()).hexdigest() for p in sealed})
    print("4 independent case packets, gold and freeze verified")


if __name__ == "__main__":
    main()
