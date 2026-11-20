import json

import pytest

from backend.migrate_v1_to_v2 import migrate_workspace
from backend.seed_data import CONSTRAINT_PRESETS, make_seed


def test_v1_backup_idempotence_and_unknowns(tmp_path):
    path = tmp_path / "workspace.json"
    original = {
        "researcher_constraints": {
            "compute": "需向合作者借设备", "time_budget": "待导师确认",
            "existing_assets": ["私有数据集", "合作意向书"],
            "skill_profile": "擅长定性访谈", "notes": "保留未发表访谈笔记",
        },
        "nodes": [{"id": "I1", "type": "I", "facets": {"proposed_design": "定性访谈"}}],
        "papers": [{"id": "L42"}], "edges": [{"id": "E8"}], "next_temporal_index": 51,
    }
    old_bytes = json.dumps(original, ensure_ascii=False).encode()
    path.write_bytes(old_bytes)
    data = migrate_workspace(path)
    first_bytes = path.read_bytes()
    backup = tmp_path / "workspace.v1.bak"
    assert backup.read_bytes() == old_bytes
    assert data == json.loads(first_bytes)
    assert data["schema_version"] == 2
    for field in ("nodes", "papers", "edges", "next_temporal_index"):
        assert data[field] == original[field]
    constraints = data["researcher_constraints"]
    assert constraints["compute"]["provenance"] == "imported"
    assert {"gpu_count", "vram_gb", "has_cluster"} <= set(constraints["compute"]["unknown_fields"])
    assert "weeks" in constraints["time_budget"]["unknown_fields"]
    assert constraints["skill_profile"]["self_report"] == "擅长定性访谈"
    assert "合作意向书" in constraints["notes"]
    assert "保留未发表访谈笔记" in constraints["notes"]
    assert migrate_workspace(path) == data
    assert path.read_bytes() == first_bytes
    assert backup.read_bytes() == old_bytes


def test_seed_and_imported_demo_estimates(tmp_path):
    seed = make_seed()
    assert seed["schema_version"] == 2
    assert seed["researcher_constraints"] == CONSTRAINT_PRESETS["tight"]
    assert CONSTRAINT_PRESETS["rich"]["compute"]["gpu_count"] == 8
    assert CONSTRAINT_PRESETS["tight"]["compute"]["vram_gb"] == 24
    ideas = [node for node in seed["nodes"] if node["type"] == "I"]
    fields = {"required_vram_gb", "train_weeks", "required_assets", "skill_tags"}
    assert all(fields <= node["resource_estimate"].keys() for node in ideas)
    original_estimates = {node["id"]: node.pop("resource_estimate") for node in ideas}
    del seed["schema_version"]
    seed["researcher_constraints"] = {
        "compute": "单卡 RTX 4090（24G 显存），无法全量微调 7B 多模态模型",
        "time_budget": "3 周，完成可复现的 MVP 实验",
        "existing_assets": ["PyTorch 音频特征提取脚本", "500 条已清洗的音频与文本情感标注"],
        "skill_profile": "擅长 PyTorch 实验和系统原型，能独立实现轻量训练与消融实验",
    }
    path = tmp_path / "workspace.json"
    path.write_text(json.dumps(seed), encoding="utf-8")
    result = migrate_workspace(path)
    assert result["researcher_constraints"]["time_budget"]["weeks"] == 3
    assert result["researcher_constraints"]["compute"]["gpu_count"] == 1
    for node in result["nodes"]:
        if node["type"] == "I":
            assert node["resource_estimate"] == original_estimates[node["id"]]


def test_conflicting_existing_backup_is_preserved(tmp_path):
    path = tmp_path / "workspace.json"
    original = b'{"researcher_constraints": {}, "nodes": []}'
    path.write_bytes(original)
    backup = tmp_path / "workspace.v1.bak"
    backup.write_bytes(b"another v1 workspace")
    with pytest.raises(ValueError, match="workspace.v1.bak"):
        migrate_workspace(path)
    assert backup.read_bytes() == b"another v1 workspace"
    assert path.read_bytes() == original
