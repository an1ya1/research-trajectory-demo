"""Offline development regressions. Synthetic writes here are never scored."""
from copy import deepcopy
import json
import sys

import pytest

from replay_original import DEEPSEEK, HYBRID, PAIRED, PROJECT, RUNS, read, source_receipts

sys.path.insert(0, str(PROJECT))
from backend.wiki_state.parttime_agents import StateAdjudicatedWikiAgent
from backend.wiki_state.parttime_gate import validate_extraction_gate
from backend.wiki_state.parttime_write import pending_slot_choice, reconcile_scheduling_task, validate_choice_extraction


PAIR = next(c for c in map(json.loads, (PAIRED / "作答输入.jsonl").read_text("utf-8").splitlines())
            if c["case_id"] == "S63")
OPTIONS = "请在08:00–09:00或者10:30–11:30中挑合适的一段排练。"


def test_archived_extractions_distinguish_booking_and_choice():
    choice = pending_slot_choice(PAIR["turns"][0]["user"])
    assert choice
    records = source_receipts(RUNS / HYBRID, PAIR)[0][2]
    qwen = [r for r in records if r["stage"] == "extract"]
    assert len(qwen) == 4
    for rec in qwen:
        with pytest.raises(ValueError, match="备选"):
            validate_choice_extraction(json.loads(rec["content"]), choice, "research")
    pure = source_receipts(RUNS / DEEPSEEK, PAIR)[0][2]
    extraction = json.loads(next(r for r in pure if r["stage"] == "extract")["content"])
    validate_choice_extraction(extraction, choice, "research")


class FixtureClient:
    def __init__(self, results):
        self.results = results

    def json(self, system, payload, *, validate):
        result = deepcopy(self.results[payload["stage"]])
        validate(result)
        return result


def test_archived_misrouted_decision_rejected_in_normal_ingest(tmp_path):
    # Feed the genuine texts as a validator challenge. Their wire prompts
    # predate the new guidance. replay_original.py restricts exact replay separately.
    records = source_receipts(RUNS / DEEPSEEK, PAIR)[0][2]
    client = FixtureClient({r["stage"]: json.loads(r["content"]) for r in records})
    from backend.wiki_state.state_engine import StateEngine
    StateEngine(tmp_path, domain_profiles={d: {"project": name, "anchors": [name]}
                for d, name in [("work", "医师"), ("research", "在职博士生")]})
    agent = StateAdjudicatedWikiAgent(client, tmp_path, anchored=True, deduplicate_plans=True, state_version=5)
    with pytest.raises(ValueError, match="已抽取的项目域"):
        agent.ingest(PAIR["turns"][0])
    assert agent.engine.snapshot()["revision"] == 0


def test_unselected_rehearsal_times_commit_as_one_task(tmp_path):
    candidate = {"slot": "task", "target_domain": "research", "evidence": OPTIONS,
                 "summary": "选择排练时间", "potential_invalidation": False}
    item = {"id": "schedule_rehearsal", "slot": "task", "cardinality": "multi", "title": "选择排练时段",
            "content": OPTIONS, "evidence": OPTIONS, "status": "ACTIVE"}
    client = FixtureClient({
        "extract": {"detected_domain": "research", "domain_switch": {"occurred": False}, "state_candidates": [candidate]},
        "adjudicate": {"reasoning": "择一后再约。", "ops": [{"op": "ADD_ITEM", "domain": "research", "item": item}]},
    })
    agent = StateAdjudicatedWikiAgent(client, tmp_path, anchored=True, deduplicate_plans=True, state_version=5)
    agent.ingest({"timestamp": "2028-03-06 07:00", "domain_hint": "research",
                  "user": OPTIONS, "assistant": "收到。", "turn_id": 1})
    state = agent.engine.snapshot()
    assert state["revision"] == 1 and state["research"]["items"][0]["content"] == OPTIONS
    assert not state["shared_resource"]["multi_slots"]["occupied_blocks"]


@pytest.mark.parametrize("text", [
    OPTIONS + "两个都先预留。", OPTIONS + "已选第一档。",
    "08:00–09:00收货，10:30–11:30开周会。", "周一09:00–10:00是已确认的培训。",
])
def test_concrete_commitments_keep_normal_path(text):
    assert not pending_slot_choice(text)


LIVE = PAIRED.parent / "recipient_followup_v1" / "runs" / "live-f939815293c9"


def test_first_live_retries_normalize_the_quoted_duty_and_preserve_archive(tmp_path):
    from backend.wiki_state.state_engine import StateEngine
    base = StateEngine(tmp_path, domain_profiles={d: {"project": n, "anchors": [n]}
                       for d, n in [("research", "在职博士生"), ("work", "医师")]}).snapshot()
    turn = PAIR["turns"][0]
    choice = pending_slot_choice(turn["user"])
    requests = source_receipts(LIVE, PAIR)[0][2]
    assert [r["attempt"] for r in requests] == [1, 2, 3]
    for r in requests:
        original = json.loads(r["content"])
        audit = deepcopy(original)
        reconcile_scheduling_task(audit, turn, "research", choice)
        assert audit["scheduling_task_reconciliation"]["original_candidate"] == original["state_candidates"][0]
        candidate = audit["state_candidates"][0]
        assert candidate["target_domain"] == "research" and candidate["slot"] == "task"
        assert candidate["summary"].startswith("我负责") and candidate["summary"] in turn["user"]
        validate_extraction_gate(audit, turn, base)
        validate_choice_extraction(audit, choice, "research")


@pytest.mark.parametrize("difference", ["other_owner", "conditional", "negated", "resource_id",
                                         "multiple_candidates", "wrong_route", "source_domain", "invalidation"])
def test_real_candidate_cannot_override_conflicting_source(difference):
    turn = deepcopy(PAIR["turns"][0])
    rec = source_receipts(LIVE, PAIR)[0][2][0]
    raw = json.loads(rec["content"])
    candidate = raw["state_candidates"][0]
    route = "research"
    if difference in ("other_owner", "conditional", "negated"):
        replacement = {"other_owner": "同事负责", "conditional": "如果我负责", "negated": "我负责不了"}[difference]
        turn["user"] = turn["user"].replace("我负责", replacement)
        candidate["evidence"] = turn["user"]
    elif difference == "multiple_candidates":
        raw["state_candidates"].append(candidate.copy())
    elif difference == "wrong_route":
        route = "work"
    elif difference == "invalidation":
        candidate["potential_invalidation"] = True
    else:
        candidate[difference] = "work"
    expected = deepcopy(raw)
    reconcile_scheduling_task(raw, turn, route, pending_slot_choice(turn["user"]))
    assert raw == expected
