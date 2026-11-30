from copy import deepcopy
import json

import pytest

from backend.wiki_state.benchmark_cases import CASES, build_memory


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["id"])
def test_prefix_sources_and_matched_facts(case):
    for probe in case["probes"]:
        events = case["events"][:probe["position"]]
        history = build_memory(case, probe, "full_history")
        recent = build_memory(case, probe, "recent_history")
        wiki = build_memory(case, probe, "wiki")
        notes = build_memory(case, probe, "flat_notes")
        assert [row["message"] for row in history["memory"]] == [evt["user_msg"] for evt in events]
        assert recent["memory"] == history["memory"][-2:]
        assert wiki["revision"] == notes["revision"] == probe["position"]
        assert wiki["read_event_ids"] == notes["read_event_ids"]
        assert set(probe["evidence_ids"]) <= set(wiki["read_event_ids"]) <= set(history["read_event_ids"])
        question = json.dumps([probe["question"], probe["choices"]], ensure_ascii=False)
        for marker in probe["private_markers"]:
            assert marker in json.dumps(history["memory"], ensure_ascii=False)
            assert marker not in question
            assert marker not in json.dumps(wiki["memory"], ensure_ascii=False)
            assert marker not in json.dumps(notes["memory"], ensure_ascii=False)
        assert all(row["domain"] in (probe["domain"], "shared") for row in wiki["memory"])
        for row, note in zip(sorted(wiki["memory"], key=lambda r: r["updated_at"]), notes["memory"]):
            assert row["source_ids"] == note["source_ids"]
            for key, value in row.items():
                if key in ("source_ids", "field_sources"):
                    continue
                values = value.values() if key == "checkpoint" else [value]
                assert all(value in note["note"] for value in values)
            assert all(f"[{eid}]" in note["note"] for eid in row.get("field_sources", {}).values())


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["id"])
def test_exactly_one_checkpoint_field_changes_and_original_can_be_replayed(case):
    cf = case["counterfactual"]
    probe = next(p for p in case["probes"] if p["id"] == cf["probe_id"])
    factual = build_memory(case, probe, "wiki")
    expected = deepcopy(factual)
    row = next(row for row in expected["memory"] if row["id"] == cf["item_id"])
    original = row["checkpoint"]["next_action"]
    source = row["field_sources"]["checkpoint"]
    assert source in probe["evidence_ids"]
    assert original in next(evt["user_msg"] for evt in case["events"] if evt["event_id"] == source)
    assert original == probe["choices"][probe["correct_choice"]]
    assert original != cf["next_action"] == probe["choices"][cf["correct_choice"]]
    row["checkpoint"]["next_action"] = cf["next_action"]
    edited = build_memory(case, probe, "wiki", counterfactual=True)
    assert edited == expected
    assert original not in json.dumps(edited["memory"], ensure_ascii=False)
    assert build_memory(case, probe, "wiki") == factual
    with pytest.raises(ValueError):
        build_memory(case, probe, "flat_notes", counterfactual=True)
