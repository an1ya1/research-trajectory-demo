"""Validate the frozen assignment and replay each decision through local Wiki endpoints.

Usage: backend/.venv/Scripts/python.exe simulations/pilot-05/audit.py
The optional directory argument is for running independent copies of the inputs.
"""

import argparse
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from prompts import render, schedule

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from backend import app as server
from backend.constraint_schema import validate_constraints
from backend.migrate_v1_to_v2 import write_workspace_file

ARMS = ("none", "feeling", "confidence", "both")
FIRST = ("check", "compare", "other")
ACTIONS = ("revise", "note", "keep")


def sha(content):
    return hashlib.sha256(content).hexdigest()


def unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def parse(content):
    return json.loads(content, object_pairs_hook=unique_fields)


def valid_text(value):
    return isinstance(value, str) and bool(value.strip())


def check_cases(cases):
    if not isinstance(cases, list) or not cases:
        raise ValueError("At least one case is required")
    ids = set()
    for case in cases:
        key = case["id"]
        if not valid_text(key) or key in ids:
            raise ValueError(f"Invalid or duplicate case ID: {key!r}")
        ids.add(key)
        facets = case["baseline"]
        if set(facets) != set(server.FACETS) or not all(map(valid_text, facets.values())):
            raise ValueError(f"{key}: invalid baseline facets")
        events = case["events"]
        if not isinstance(events, list) or not events or not all(map(valid_text, events)):
            raise ValueError(f"{key}: invalid events")


def check_decision(row, case):
    key = row["id"]
    if not valid_text(row["raw"]):
        raise ValueError(f"{key}: raw reply must be a JSON string")
    data = parse(row["raw"])
    if not isinstance(data, dict) or set(data) != {"action", "facet", "text", "first", "state_after"}:
        raise ValueError(f"{key}: reply keys do not match the protocol")
    if data["action"] not in ACTIONS or data["first"] not in FIRST:
        raise ValueError(f"{key}: unknown action or first-work category")
    if not valid_text(data["text"]) or not isinstance(data["state_after"], str):
        raise ValueError(f"{key}: invalid decision text or state")
    facet = data["facet"]
    if data["action"] == "revise":
        if facet not in server.FACETS or data["text"] == case["baseline"][facet]:
            raise ValueError(f"{key}: revise requires a changed target facet")
    elif facet is not None:
        raise ValueError(f"{key}: note and keep require facet=null")
    return data


def check_trials(cases, rows):
    tasks = schedule(cases)
    if not isinstance(rows, list) or len(rows) != len(tasks) or {r["id"] for r in rows} != set(tasks):
        raise ValueError("Missing, duplicate, or unassigned trial IDs")
    decisions = {}
    for row in rows:
        case, arm, rep = tasks[row["id"]]
        if (row["case"] != case["id"] or row["arm"] != arm or type(row["rep"]) is not int
                or row["rep"] != rep or row["prompt"] != render(case, arm)):
            raise ValueError(f"{row['id']}: condition, repetition, or prompt differs from frozen assignment")
        decisions[row["id"]] = check_decision(row, case)
    return decisions


def blank_workspace(case):
    # Hardware limits and total duration were never specified for these two tasks.
    constraints = {
        "compute": {"vram_gb": 0, "gpu_count": 0, "max_trainable_params_b": None, "has_cluster": False,
                    "unknown_fields": ["vram_gb", "gpu_count", "max_trainable_params_b", "has_cluster"],
                    "provenance": "synthetic"},
        "time_budget": {"weeks": 0, "unknown_fields": ["weeks"], "provenance": "synthetic"},
        "existing_assets": [],
        "skill_profile": {"tags": [], "self_report": "", "provenance": "synthetic"},
        "notes": case["role"],
    }
    validate_constraints(constraints)
    return {"schema_version": 2, "next_temporal_index": 1, "researcher_constraints": constraints,
            "nodes": [], "edges": [], "papers": []}


def post(client, payload):
    response = client.post("/api/nodes", json=payload)
    if response.status_code != 201:
        raise RuntimeError(f"POST /api/nodes failed: {response.status_code} {response.get_json()}")
    return response.get_json()["node"]


def replay(client, path, baseline_bytes, parent, row, decision):
    path.write_bytes(baseline_bytes)
    action, facet, text = decision["action"], decision["facet"], decision["text"]
    child = None
    http = {}
    if action == "revise":
        facets = {**parent["facets"], facet: text}
        child = post(client, {"type": "I", "title": "修改后的方案", "facets": facets})
        if child["facets"] != facets:
            raise RuntimeError("Submitted revision and recorded facets differ")
    elif action == "note":
        child = post(client, {"type": "IN", "title": "研究旁注", "summary": text})
        if child["summary"] != text or child["type"] != "IN":
            raise RuntimeError("Research note was not stored verbatim")
    if child is not None:
        http["POST /api/nodes"] = 201

    response = client.get("/api/workspace")
    http["GET /api/workspace"] = response.status_code
    if response.status_code != 200:
        raise RuntimeError(f"Workspace read failed: {response.status_code}")
    actual = response.get_json()
    actual.pop("constraint_presets")
    stored = path.read_bytes()
    expected = json.loads(baseline_bytes)
    if child is not None:
        expected["nodes"].append(child)
        expected["next_temporal_index"] += 1
    if actual != expected or json.loads(stored) != expected or (action == "keep" and stored != baseline_bytes):
        raise RuntimeError(f"{row['id']}: readback differs from expected branch or parent")
    return {"id": row["id"], "case": row["case"], "arm": row["arm"], "rep": row["rep"],
            "action": action, "first": decision["first"], "facet": facet,
            "prompt_sha256": sha(row["prompt"].encode()), "reply_sha256": sha(row["raw"].encode()),
            "baseline_sha256": sha(baseline_bytes), "workspace_sha256": sha(stored),
            "http": http, "parent_node": parent, "added_node": child}


def audit(directory):
    sources = {name: (directory / name).read_bytes() for name in ("cases.json", "trials.json")}
    cases = parse(sources["cases.json"])
    rows = parse(sources["trials.json"])
    check_cases(cases)
    decisions = check_trials(cases, rows)
    counts = {c["id"]: {arm: {"n": 0, "action": dict.fromkeys(ACTIONS, 0), "first": dict.fromkeys(FIRST, 0)}
                         for arm in ARMS} for c in cases}
    records = []
    with TemporaryDirectory() as temp:
        path = Path(temp) / "workspace.json"
        with patch.object(server, "WORKSPACE_PATH", path):
            client = server.app.test_client()
            for case in cases:
                write_workspace_file(path, blank_workspace(case))
                parent = post(client, {"type": "I", "title": "原研究方案", "facets": case["baseline"]})
                if parent["facets"] != case["baseline"]:
                    raise RuntimeError("Baseline differs from case input")
                baseline_bytes = path.read_bytes()
                for row in rows:
                    if row["case"] != case["id"]:
                        continue
                    decision = decisions[row["id"]]
                    records.append(replay(client, path, baseline_bytes, parent, row, decision))
                    cell = counts[case["id"]][row["arm"]]
                    cell["n"] += 1
                    cell["action"][decision["action"]] += 1
                    cell["first"][decision["first"]] += 1
    hashes = {name: sha(content) for name, content in sources.items()}
    hashes.update({name: sha((HERE / name).read_bytes()) for name in ("prompts.py", "audit.py")})
    return {
        "method": "合成决策的独立后端回放。revise 经手工节点接口建立新版本，note 写旁注，keep 仅读工作区。"
                  "父子对应由回执保存。first 为角色对自己计划的编码。未运行计划中的实验。",
        "sha256": hashes, "n": len(records), "by_case_arm": counts, "receipts": records,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", nargs="?", type=Path, default=HERE)
    directory = parser.parse_args().directory
    report = audit(directory)
    destination = directory / "audit_results.json"
    write_workspace_file(destination, report)
    print(f"{report['n']} verified trials -> {destination}")
