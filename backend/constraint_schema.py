"""Validation of the v2 researcher_constraints JSON object, shared by storage and API."""

import math


PROVENANCES = ("user_reported", "imported", "synthetic")
ASSET_KINDS = ("pipeline", "dataset", "code", "model")


def nonnegative_number(value):
    return type(value) in (int, float) and value >= 0 and (
        type(value) is int or math.isfinite(value)
    )


def string_list(value):
    return isinstance(value, list) and all(isinstance(s, str) and s.strip() for s in value)


def normalize_estimate(value):
    """Retain known measurements and mark each missing or malformed requirement as unknown."""
    fields = {"required_vram_gb": nonnegative_number, "train_weeks": nonnegative_number,
              "required_assets": string_list, "skill_tags": string_list}
    source = value if isinstance(value, dict) else {}
    return {key: source[key] if valid(source.get(key)) else None for key, valid in fields.items()}


def _require(condition, path, expected):
    if not condition:
        raise ValueError(f"{path} 必须是{expected}。")


def _object(value, path, keys, optional=()):
    _require(isinstance(value, dict), path, "对象")
    missing = set(keys) - value.keys()
    extra = value.keys() - set(keys) - set(optional)
    if missing or extra:
        raise ValueError(f"{path} 字段错误：缺少 {sorted(missing)}，未定义 {sorted(extra)}。")


def _block(value, path, keys, unknown_allowed=()):
    _object(value, path, (*keys, "provenance"), ("unknown_fields",) if unknown_allowed else ())
    _require(value["provenance"] in PROVENANCES, f"{path}.provenance", "有效来源")
    unknown = value.get("unknown_fields", [])
    _require(string_list(unknown) and set(unknown) <= set(unknown_allowed),
             f"{path}.unknown_fields", "待补充字段名列表")


def validate_constraints(value):
    """Raise ValueError with the failing field path. Never coerce a JSON value."""
    _object(value, "researcher_constraints",
            ("compute", "time_budget", "existing_assets", "skill_profile", "notes"))
    compute = value["compute"]
    _block(compute, "compute", ("vram_gb", "gpu_count", "max_trainable_params_b", "has_cluster"),
           ("vram_gb", "gpu_count", "has_cluster", "max_trainable_params_b"))
    _require(nonnegative_number(compute["vram_gb"]), "compute.vram_gb", "非负有限数值")
    _require(type(compute["gpu_count"]) is int and compute["gpu_count"] >= 0,
             "compute.gpu_count", "非负整数")
    params = compute["max_trainable_params_b"]
    _require(params is None or nonnegative_number(params), "compute.max_trainable_params_b", "非负有限数值或 null")
    _require(isinstance(compute["has_cluster"], bool), "compute.has_cluster", "布尔值")
    budget = value["time_budget"]
    _block(budget, "time_budget", ("weeks",), ("weeks",))
    _require(nonnegative_number(budget["weeks"]), "time_budget.weeks", "非负有限数值")

    assets = value["existing_assets"]
    _require(isinstance(assets, list), "existing_assets", "数组")
    ids = set()
    for i, asset in enumerate(assets):
        path = f"existing_assets[{i}]"
        _block(asset, path, ("id", "name", "kind"))
        for field in ("id", "name"):
            _require(isinstance(asset[field], str) and asset[field].strip(), f"{path}.{field}", "非空文本")
        _require(asset["kind"] in ASSET_KINDS, f"{path}.kind", "有效资产类别")
        _require(asset["id"] not in ids, f"{path}.id", "唯一资产 ID")
        ids.add(asset["id"])
    skills = value["skill_profile"]
    _block(skills, "skill_profile", ("tags", "self_report"))
    _require(string_list(skills["tags"]), "skill_profile.tags", "文本数组")
    _require(isinstance(skills["self_report"], str), "skill_profile.self_report", "文本")
    _require(isinstance(value["notes"], str), "notes", "文本")
