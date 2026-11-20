"""Upgrade a workspace in place, keeping the original bytes beside the JSON."""

import argparse
import json
import os
import re
import tempfile
from copy import deepcopy
from pathlib import Path

if __package__:
    from .constraint_schema import validate_constraints
    from .seed_data import CONSTRAINT_PRESETS, make_seed
else:
    from constraint_schema import validate_constraints
    from seed_data import CONSTRAINT_PRESETS, make_seed


def _write_bytes(path, content, *, backup=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    temp = Path(stream.name)
    try:
        with stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        if backup:
            # Windows rename fails if the target exists. POSIX link provides the same exclusivity.
            try:
                if os.name == "nt":
                    os.rename(temp, path)
                else:
                    os.link(temp, path)
            except FileExistsError:
                if path.read_bytes() != content:
                    raise ValueError(f"{path.name} 已保存其他版本，迁移中止。")
        else:
            os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def write_workspace_file(path, data):
    encoded = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    _write_bytes(Path(path), encoded.encode("utf-8"))


def _compute(text):
    known = {
        "单卡 RTX 4090（24G 显存），无法全量微调 7B 多模态模型": "tight",
        "8xA100 集群，每卡 80G 显存": "rich",
    }
    if text in known:
        return dict(CONSTRAINT_PRESETS[known[text]]["compute"], provenance="imported")
    # A lone capacity does not establish the number of cards or cluster availability.
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(?:GB?|GiB)(?:\s*显存)?", text.strip(), re.I)
    unknown = ["gpu_count", "has_cluster"]
    if not match:
        unknown.append("vram_gb")
    return {"vram_gb": float(match[1]) if match else 0, "max_trainable_params_b": None,
            "gpu_count": 0, "has_cluster": False, "provenance": "imported", "unknown_fields": unknown}


def _time(text):
    known = {"3 周，完成可复现的 MVP 实验": 3, "6 个月长文周期": 26}
    if text in known:
        return {"weeks": known[text], "provenance": "imported"}
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(?:周|weeks?)", text.strip(), re.I)
    if match:
        return {"weeks": float(match[1]), "provenance": "imported"}
    return {"weeks": 0, "provenance": "imported", "unknown_fields": ["weeks"]}


def _assets(names):
    known = {asset["name"]: asset for preset in CONSTRAINT_PRESETS.values() for asset in preset["existing_assets"]}
    kinds = {"pipeline": r"pipeline|管线|流水线", "dataset": r"dataset|数据集|标注集",
             "model": r"model|模型", "code": r"code|脚本|代码"}
    assets = []
    for index, name in enumerate(dict.fromkeys(names), start=1):
        if name in known:
            assets.append(dict(known[name], provenance="imported"))
            continue
        matches = [kind for kind, pattern in kinds.items() if re.search(pattern, name, re.I)]
        # Unsupported or ambiguous kinds remain verbatim in notes and the v1 backup.
        if len(matches) == 1:
            assets.append({"id": f"legacy-{index}", "name": name, "kind": matches[0], "provenance": "imported"})
    return assets


def _import_constraints(old):
    report = old.get("skill_profile", "")
    known_profiles = {preset["skill_profile"]["self_report"]: preset["skill_profile"]["tags"]
                      for preset in CONSTRAINT_PRESETS.values()}
    return {
        "compute": _compute(old.get("compute", "")),
        "time_budget": _time(old.get("time_budget", "")),
        "existing_assets": _assets(old.get("existing_assets", [])),
        "skill_profile": {"tags": list(known_profiles.get(report, [])), "self_report": report,
                          "provenance": "imported"},
        "notes": "v1 约束原文\n" + json.dumps(old, ensure_ascii=False, indent=2),
    }


def migrate_workspace(path):
    path = Path(path)
    original = path.read_bytes()
    data = json.loads(original)
    version = data.get("schema_version", 1)
    if version == 2:
        return data
    if version != 1:
        raise ValueError(f"不支持的 workspace schema_version: {version}")

    data["researcher_constraints"] = _import_constraints(data["researcher_constraints"])
    validate_constraints(data["researcher_constraints"])
    seed_ideas = {node["id"]: node for node in make_seed()["nodes"] if node["type"] == "I"}
    for node in data["nodes"]:
        seed = seed_ideas.get(node["id"])
        # Never attach a seed cost to a customized or newly created research idea.
        if node["type"] == "I" and seed and node.get("facets") == seed["facets"]:
            node.setdefault("resource_estimate", deepcopy(seed["resource_estimate"]))
    data["schema_version"] = 2
    _write_bytes(path.with_suffix(".v1.bak"), original, backup=True)
    write_workspace_file(path, data)
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, nargs="?",
                        default=Path(os.environ.get("WORKSPACE_PATH") or Path(__file__).parent / "data" / "workspace.json"))
    workspace_path = parser.parse_args().path
    result = migrate_workspace(workspace_path)
    print(f"{workspace_path} schema_version={result['schema_version']} backup_exists={workspace_path.with_suffix('.v1.bak').exists()}")
