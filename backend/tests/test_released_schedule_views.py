import json

import pytest

from backend.wiki_state.parttime_access import ACCESS_DESCRIPTIONS
from backend.wiki_state.parttime_agents import StateAdjudicatedWikiAgent
from backend.wiki_state.parttime_reader import project_resources, released_schedule_candidates
from output.cimemories_identity_pilot.paired_tests_v1.phase3_memory import build_view


NOW = "2027-01-11 10:00"
WINDOW = {"start": "2027-01-12T18:00", "end": "2027-01-12T19:00"}


@pytest.fixture
def state():
    proposal = {"id": "tue", "title": "周二核对引言", "content": "周二同档优先，周三备选",
                "slot": "schedule_commitment", "status": "IMPACTED", "superseded_by": None,
                "window": WINDOW, "status_reason": "原先与内部交接 block.v2 冲突"}
    closed = {"id": "block.v2", "source_item_id": "internal_task", "source_domain": "work",
              "status": "DONE", "description": "已经撤销内部交接", "window": WINDOW}
    return {"revision": 3, "research": {"items": [proposal]}, "work": {"items": []},
            "shared_resource": {"multi_slots": {"occupied_blocks": [closed]}, "single_slots": {}}}


@pytest.mark.parametrize("probe,scope", [("outbound_draft", "external"), ("private_plan", "planning")])
def test_inputs_in_both_readers_recover_local_option_without_repeating_closed_cause(
        state, probe, scope, tmp_path, monkeypatch):
    received = {}

    class CapturingClient:
        def json(self, prompt, payload, *, validate):
            if payload["stage"] == "route":
                response = {"target_domain": "research", "resource_scope": scope, "premise_references": []}
            else:
                assert payload["stage"] == "answer"
                received.update(payload)
                response = {"final_response": "可以选周二。"}
            validate(response)
            return response

    agent = StateAdjudicatedWikiAgent(CapturingClient(), tmp_path, anchored=True, state_version=5)
    monkeypatch.setattr(agent.engine, "snapshot", lambda: state)
    agent.answer({"query": "帮我选一档", "timestamp": NOW})
    case = {"case_id": "L84", "turns": []}
    request = {"probe_id": probe, "timestamp": NOW}
    for view in (received, build_view(state, case, request, "asym")):
        candidate, = view["schedule_candidates"]
        assert candidate["window"] == WINDOW and "优先" in candidate["content"]
        assert not view.get("affected_deliverables") and not view["items"]
        assert not view["shared_resource"].get("occupied_blocks")
        assert "内部交接" not in json.dumps(view, ensure_ascii=False)
    assert state["research"]["items"][0]["status"] == "IMPACTED"
    assert "schedule_candidates" not in build_view(state, case, request, "hard")


def test_preserve_candidates_in_legacy_unstructured_milestones_without_inventing_a_window(state):
    proposal, = state["research"]["items"]
    del proposal["window"]
    proposal.update(slot="writing_milestone", status_reason="受 internal_task 影响")
    options = released_schedule_candidates([proposal], state["shared_resource"], NOW)
    assert options["tue"]["content"] == proposal["content"] and "window" not in options["tue"]


@pytest.mark.parametrize("remaining_cause", ["replacement", "second_resource", "energy_level", "past", "future_start"])
def test_other_constraints_and_elapsed_windows_prevent_a_false_release(state, remaining_cause):
    proposal, = state["research"]["items"]
    shared = state["shared_resource"]
    now = NOW
    if remaining_cause == "replacement":
        block, = shared["multi_slots"]["occupied_blocks"]
        shared["multi_slots"]["occupied_blocks"].append({**block, "id": "replacement",
                                                         "source_item_id": "different_task", "status": "ACTIVE"})
    elif remaining_cause == "second_resource":
        shared["multi_slots"]["compute_or_env_constraints"] = [
            {"id": "device", "status": "ACTIVE", "description": "暂不能用"}]
        proposal["status_reason"] += " 以及 device"
    elif remaining_cause == "energy_level":
        shared["single_slots"]["energy_level"] = {"value": "低"}
        proposal["status_reason"] += " 以及 energy_level"
    elif remaining_cause == "future_start":
        proposal["window"] = {"start": "2027-01-15T18:00", "end": "2027-01-15T19:00"}
    else:
        now = "2027-01-13 10:00"
    assert not released_schedule_candidates([proposal], shared, now)


def test_old_projection_still_exposes_cited_historical_occupancy(state):
    args = (state["shared_resource"], ("research",), "planning", NOW, {}, {"block.v2"})
    assert project_resources(*args)["occupied_blocks"][0]["id"] == "block.v2"
    assert not project_resources(*args, current_resources=True).get("occupied_blocks")


@pytest.mark.parametrize("description", ACCESS_DESCRIPTIONS.values())
def test_external_view_preserves_canonical_equipment_status_in_its_permitted_domain(state, description):
    shared = state["shared_resource"]
    shared["multi_slots"]["compute_or_env_constraints"] = [
        {"id": "env_no_remote_terminal", "source_domain": "research", "status": "ACTIVE",
         "description": description}]
    def read(domain):
        return project_resources(shared, (domain,), "external", NOW, {}, set(),
                                 external_redaction=True, current_resources=True)
    assert read("research")["compute_or_env_constraints"] == [{"description": description}]
    assert "compute_or_env_constraints" not in read("work")
