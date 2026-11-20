from copy import deepcopy

import pytest

from backend import app as server


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "WORKSPACE_PATH", tmp_path / "workspace.json")
    return server.app.test_client()


@pytest.mark.parametrize("block,field,value", [
    ("compute", "vram_gb", "abc"), ("compute", "gpu_count", True),
    ("compute", "gpu_count", 1.5), ("compute", "has_cluster", 1),
    ("compute", "max_trainable_params_b", -1), ("compute", "provenance", "invented"),
    ("time_budget", "weeks", float("nan")), ("skill_profile", "tags", "pytorch"),
    ("existing_assets", "kind", "other"), ("existing_assets", "id", ""),
])
def test_bad_types_do_not_change_workspace(client, constraints, block, field, value):
    original = client.get("/api/workspace").get_json()
    target = constraints[block][0] if block == "existing_assets" else constraints[block]
    target[field] = value
    result = client.put("/api/constraints", json=constraints)
    assert result.status_code == 400
    assert client.get("/api/workspace").get_json() == original


def test_valid_put_and_impact(client, constraints):
    from backend.constraint_checker import check_constraints
    data = client.get("/api/workspace").get_json()
    response = client.put("/api/constraints", json={"researcher_constraints": constraints, "check_impact": True})
    assert response.status_code == 200
    assert client.get("/api/workspace").get_json()["researcher_constraints"] == constraints
    ideas = {n["id"]: n for n in data["nodes"] if n["type"] == "I" and n["status"] == "active"}
    impacts = response.get_json()["impacts"]
    assert {i["node_id"] for i in impacts} == set(ideas)
    for row in impacts:
        expected = check_constraints(ideas[row["node_id"]]["resource_estimate"], constraints)
        assert {key: row[key] for key in expected} == expected


def test_partial_top_level_put_preserves_other_blocks(client):
    constraints = client.get("/api/workspace").get_json()["researcher_constraints"]
    budget = {"weeks": 8, "provenance": "user_reported"}
    result = client.put("/api/constraints", json={"time_budget": budget})
    assert result.status_code == 200
    assert result.get_json()["researcher_constraints"] == {**constraints, "time_budget": budget}


@pytest.mark.parametrize("facet", server.FACETS)
def test_evolve_persists_estimate_and_copies_other_facets_verbatim(client, monkeypatch, facet):
    parent = next(n for n in client.get("/api/workspace").get_json()["nodes"] if n["id"] == "I1")
    raw = "  保留空格\r\n与换行\t"
    facets = {k: raw + k for k in server.FACETS}
    client.put("/api/nodes/I1", json={"facets": facets})
    estimate = {"required_vram_gb": 1, "train_weeks": 0, "required_assets": [], "skill_tags": []}
    def model(*args):
        return {"new_node": {"title": parent["title"], "facets": dict.fromkeys(server.FACETS, "模型改写"),
                             "resource_estimate": deepcopy(estimate)},
                "transition": {"trigger_type": "evidence", "reasoning": "依据实验", "referenced_paper_ids": []}}
    monkeypatch.setattr(server.llm_service, "evolve", model)
    result = client.post("/api/nodes/I1/evolve", json={"target_facet": facet, "user_instruction": "修改"})
    assert result.status_code == 201
    child = result.get_json()["node"]
    assert child["facets"] == {**facets, facet: "模型改写"}
    assert child["resource_estimate"] == estimate
