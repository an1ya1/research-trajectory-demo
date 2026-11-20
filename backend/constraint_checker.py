"""Deterministic feasibility decisions for a resource estimate and validated v2 constraints."""

from decimal import Decimal

if __package__:
    from .constraint_schema import normalize_estimate
else:
    from constraint_schema import normalize_estimate


def check_constraints(estimate, constraints):
    estimate = normalize_estimate(estimate)
    compute = constraints["compute"]
    budget = constraints["time_budget"]
    violations = []
    blocked = False
    low_confidence = False

    def flag(rule, detail):
        violations.append({"rule": rule, "detail": detail})

    missing = [key for key, value in estimate.items() if value is None]
    if missing:
        low_confidence = True
        flag("incomplete_estimate", "资源估算缺失或类型无效：" + ", ".join(missing))

    if "required_vram_gb" not in missing:
        if {"vram_gb", "gpu_count"}.intersection(compute.get("unknown_fields", [])):
            low_confidence = True
            flag("unknown_compute", "旧约束未提供可计算的显存上限。")
        else:
            # Decimal preserves equality at decimal GPU limits such as 21.6 GB.
            available = Decimal(str(compute["vram_gb"])) * compute["gpu_count"] * Decimal("0.9")
            required = estimate["required_vram_gb"]
            if Decimal(str(required)) > available:
                blocked = True
                flag("vram_limit", f"需求 {required} GB 超过可用 {available} GB。")
    if "train_weeks" not in missing:
        if "weeks" in budget.get("unknown_fields", []):
            low_confidence = True
            flag("unknown_time", "旧约束未提供可计算的周数。")
        elif estimate["train_weeks"] > budget["weeks"]:
            blocked = True
            flag("time_limit", f"训练需要 {estimate['train_weeks']} 周，预算为 {budget['weeks']} 周。")
    if "required_assets" not in missing:
        asset_ids = {asset["id"] for asset in constraints["existing_assets"]}
        absent = sorted(set(estimate["required_assets"]) - asset_ids)
        if absent:
            flag("missing_assets", "缺少所需资产 ID：" + ", ".join(absent))
    if "skill_tags" not in missing and estimate["skill_tags"]:
        profile = {tag.strip().casefold() for tag in constraints["skill_profile"]["tags"]}
        if profile.isdisjoint(tag.strip().casefold() for tag in estimate["skill_tags"]):
            flag("skill_mismatch", "技能画像未覆盖所需标签：" + ", ".join(estimate["skill_tags"]))
    verdict = "blocked" if blocked else "needs_adaptation" if violations else "feasible"
    return {"verdict": verdict, "violated_rules": violations, "low_confidence": low_confidence}
