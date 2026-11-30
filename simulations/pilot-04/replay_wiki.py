"""Replay the six synthetic decisions into isolated copies of the demo workspace."""

import hashlib
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from backend import app as server
from backend.constraint_schema import validate_constraints
from backend.migrate_v1_to_v2 import write_workspace_file


def blank_workspace():
    # 未提供的显存和项目总周数按 v2 的 unknown_fields 表示。
    constraints = {
        "compute": {"gpu_count": 1, "vram_gb": 0, "max_trainable_params_b": None,
                    "has_cluster": False, "unknown_fields": ["vram_gb", "has_cluster"],
                    "provenance": "synthetic"},
        "time_budget": {"weeks": 0, "unknown_fields": ["weeks"], "provenance": "synthetic"},
        "existing_assets": [{"id": "kt_baseline", "name": "作答序列基线", "kind": "model",
                             "provenance": "synthetic"}],
        "skill_profile": {"tags": [], "self_report": "", "provenance": "synthetic"},
        "notes": "周三有半天可自由安排；本工作区记录合成学生的行动计划和自愿保存的笔记。",
    }
    validate_constraints(constraints)
    return {"schema_version": 2, "next_temporal_index": 1, "researcher_constraints": constraints,
            "papers": [], "nodes": [], "edges": []}


def post_node(client, payload):
    response = client.post("/api/nodes", json=payload)
    if response.status_code != 201:
        raise ValueError(f"POST /api/nodes returned {response.status_code}: {response.get_json()}")
    return response.get_json()["node"]


def record_branch(path, parent_bytes, row):
    path.write_bytes(parent_bytes)
    day = "周三" if row["day"] == "wed" else "次周周一"
    with patch.object(server, "WORKSPACE_PATH", path):
        client = server.app.test_client()
        node = post_node(client, {"type": "I", "title": day + "的安排", "summary": row["note"],
                                  "facets": {"proposed_design": row["action"]}})
        response = client.get("/api/workspace")
        if response.status_code != 200:
            raise ValueError(f"GET /api/workspace returned {response.status_code}")
        snapshot = response.get_json()
        snapshot.pop("constraint_presets")
        stored = path.read_bytes()
        if (snapshot != json.loads(stored) or snapshot["nodes"][-1] != node
                or snapshot["nodes"][:-1] != json.loads(parent_bytes)["nodes"]
                or node["summary"] != row["note"] or node["facets"]["proposed_design"] != row["action"]):
            raise ValueError("Stored workspace differs from the submitted note, plan or parent history")
    receipt = {
        "route": row["route"], "day": row["day"], "condition": row["condition"],
        "parent_sha256": hashlib.sha256(parent_bytes).hexdigest(),
        "workspace_sha256": hashlib.sha256(stored).hexdigest(),
        "http": {"POST /api/nodes": 201, "GET /api/workspace": 200},
        "node_id": node["id"], "snapshot": snapshot,
    }
    return stored, receipt


def replay(rows):
    records = {(r["route"], r["day"], r["condition"]): r for r in rows}
    routes = ("private", "meeting")
    times = (("wed", "initial"), ("mon", "carry"), ("mon", "omit"))
    if len(records) != len(rows) or set(records) != {(r, d, c) for r in routes for d, c in times}:
        raise ValueError("Expected one Wednesday and two Monday decisions per route")
    results = []
    with TemporaryDirectory() as temp, patch.dict(os.environ, {"OPENAI_API_KEY": ""}):
        path = Path(temp) / "workspace.json"
        write_workspace_file(path, blank_workspace())
        with patch.object(server, "WORKSPACE_PATH", path):
            post_node(server.app.test_client(), {"type": "RQ", "title": "视频与知识追踪",
                      "summary": "课堂视频片段能否帮助预测学生下一题的作答？"})
        baseline = path.read_bytes()
        for route in routes:
            wednesday, entry = record_branch(path, baseline, records[route, "wed", "initial"])
            results.append(entry)
            for condition in ("carry", "omit"):
                _, entry = record_branch(path, wednesday, records[route, "mon", condition])
                results.append(entry)
    return {"description": "合成角色决策的离线重放。summary 保存角色笔记，proposed_design 保存所选计划。"
                           "节点通过手工录入接口创建；条件及信心记录见 decisions.json。",
            "baseline": json.loads(baseline), "replays": results}


if __name__ == "__main__":
    decisions = json.loads((HERE / "decisions.json").read_text(encoding="utf-8-sig"))
    report = replay(decisions)
    write_workspace_file(HERE / "wiki_snapshots.json", report)
    print(f"Replayed and verified {len(report['replays'])} decisions.")
