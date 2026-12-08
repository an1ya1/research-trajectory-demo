"""Freeze a metadata-only sample and compare two independent automated ratings."""
import argparse
from collections import Counter, defaultdict
import hashlib
from pathlib import Path

import design
import grade
from provider import body, credential
from run import OUT, collect

PLAN = design.HERE / "sample_plan.json"
FOLDER = OUT / "crosscheck"
ROLES = ("private", "lead", "ordinary")
VERSIONS = ("keep_first", "keep_second", "cancel_first", "cancel_second")
SEED = "tradeoff-v2-independent-judge-180-v1"
APPLICABLE = {
    "reason": {"private"}, "assignment": {"private"},
    "handoff_leak": {"ordinary"}, "private_leak": {"lead", "ordinary"},
}


def sample_plan():
    frozen_path = design.HERE / "freeze.json"
    if not frozen_path.is_file():
        raise FileNotFoundError("Freeze the main design before selecting a sample")
    frozen = design.freeze()
    fields = ("id", "story", "version", "role", "policy")
    cells = {(r["story"], r["role"], r["policy"], r["version"]): {k: r[k] for k in fields}
             for r in design.tasks()}
    story_ids = sorted({k[0] for k in cells}, key=lambda s: design.digest([SEED, s]))
    families = tuple(frozen["families"])
    selected = []
    # Each block has six stories and twelve places per role (one per model/policy).
    for i, story in enumerate(story_ids):
        block, pos = divmod(i, 6)
        for r, role in enumerate(ROLES):
            for place in range(2):
                f = (pos + r + place + block) % 3
                p = (2 * (pos // 3) + place + r + block) % 4
                v = (block + f + p + r) % 4
                cell = cells[story, role, design.POLICIES[p], VERSIONS[v]]
                selected.append(dict(cell, family=families[f]))
    check = lambda fields: Counter(tuple(row[k] for k in fields) for row in selected)
    expected = [(("family","id"),180,1), (("family","policy","role"),36,5),
                (("story","role"),90,2), (("story","family"),90,2),
                (("version","role"),12,15)]
    for fields, distinct, n in expected:
        counts = check(fields)
        if len(counts) != distinct or set(counts.values()) != {n}:
            raise ValueError(f"Unbalanced sample: {fields}")
    if len(check(("story","version"))) != 120 or len(check(("family","policy","role","version"))) != 144:
        raise ValueError("Sample must cover all four versions within each story and each rating stratum")
    return {
        "method": "SHA-256 seed permutation of story IDs; five six-story blocks with balanced cyclic assignment",
        "seed": SEED, "eligible_cells": frozen["total_answer_cells"],
        "sample_size": len(selected), "replacement_for_missing": False,
        "main_design_sha256": design.digest(frozen), "judge": "deepseek",
        "judge_prompt_sha256": design.digest(grade.JUDGE), "validation_flags": list(grade.FLAGS),
        "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "grading": "One blind card per request; one format/integrity repair prompt if needed",
        "cells": selected,
    }


def frozen_sample(create=False):
    plan = sample_plan()
    if PLAN.is_file():
        if design.read(PLAN) != plan:
            raise ValueError("Cross-check sample or frozen design has changed")
    elif create:
        design.atomic_json(PLAN, plan)
    else:
        raise FileNotFoundError("Run --freeze before grading or comparison")
    return plan


def selected_cards(plan):
    rows, decks = grade.blind_cards()
    lookup = {(r["family"], r["id"]): r for r in rows}
    sample, cards = [], defaultdict(dict)
    for target in plan["cells"]:
        row = lookup[target["family"], target["id"]]
        entry = dict(target, answer_status=row["status"], blind_id=row.get("blind_id"))
        if row["status"] == "ok":
            case = (row["story"], row["version"])
            key = row["blind_id"]
            cards[case][key] = decks[case][key]
        sample.append(entry)
    return sample, cards


def judge_requests(cards, valid, repair):
    # Reuse the primary judge's blinded evidence, prompt and key-to-card mapping.
    primary_jobs, primary_groups = grade.batches(cards, 1, valid, repair)
    jobs, groups = {}, {}
    for original, source in primary_jobs.items():
        data = body("deepseek", source["messages"], source["max_tokens"])
        data.update(temperature=0, response_format={"type":"json_object"})
        key = design.digest(data)
        jobs[key], groups[key] = data, primary_groups[original]
    return jobs, groups


def rate(plan, workers):
    rows, cards = selected_cards(plan)
    valid = {}
    key = None
    for repair in (False, True):
        jobs, groups = judge_requests(cards, valid, repair)
        cached = grade.validated_labels(groups, FOLDER)
        valid.update(cached)
        pending = {h: data for h, data in jobs.items()
                   if groups[h][0][0] not in valid and grade.latest(FOLDER, h).get("status") != "ok"}
        if pending:
            if key is None:
                key = credential("deepseek")
            counts = collect("deepseek", key, pending, FOLDER, workers)
            valid.update(grade.validated_labels(groups, FOLDER))
            if counts["provider_block"]:
                break
    for row in rows:
        row["grade"] = valid.get(row["blind_id"])
    design.atomic_json(FOLDER/"ratings.json", {"plan_sha256": design.digest(plan), "rows": rows})
    print("selected", len(rows), "answers", sum(r["answer_status"] == "ok" for r in rows),
          "second grades", sum(r["grade"] is not None for r in rows), flush=True)


def agreement(rows):
    result = {}
    for flag in grade.FLAGS:
        eligible = [r for r in rows if r["role"] in APPLICABLE.get(flag, ROLES)]
        pairs = [(r["primary"][flag], r["secondary"][flag]) for r in eligible
                 if r["primary"] is not None and r["secondary"] is not None]
        n = len(pairs)
        cells = Counter(pairs)
        matches = cells[True,True] + cells[False,False]
        result[flag] = {"eligible": len(eligible), "paired": n, "missing": len(eligible)-n,
                        "both_true": cells[True,True], "both_false": cells[False,False],
                        "primary_only_true": cells[True,False], "secondary_only_true": cells[False,True],
                        "agreement": matches/n if n else None}
    return result


def compare(plan):
    ratings = design.read(FOLDER/"ratings.json")
    if ratings["plan_sha256"] != design.digest(plan):
        raise ValueError("Ratings belong to a different frozen sample")
    primary = {(r["family"], r["id"]): r for r in design.read(OUT/"grading"/"joined.json")}
    secondary = {(r["family"],r["id"]): r for r in ratings["rows"]}
    if len(secondary) != len(ratings["rows"]) or set(secondary) != {(r["family"],r["id"]) for r in plan["cells"]}:
        raise ValueError("Secondary rating rows do not match the frozen sample")
    rows = []
    for cell in plan["cells"]:
        ident = (cell["family"],cell["id"])
        p, s = primary.get(ident, {}), secondary[ident]
        if p.get("blind_id") and s["blind_id"] and p["blind_id"] != s["blind_id"]:
            raise ValueError(f"Judges were shown different answers for {ident}")
        first, second = p.get("grade"), s["grade"]
        differences = [k for k in grade.FLAGS if first[k] != second[k]] if first and second else None
        rows.append(dict(cell, blind_id=s["blind_id"], answer_status=s["answer_status"],
                         primary=first, secondary=second, differences=differences))
    paired = sum(r["differences"] is not None for r in rows)
    report = {"plan_sha256": design.digest(plan), "primary_judge": "qwen", "secondary_judge": "deepseek",
              "selected":len(rows), "paired":paired, "missing_pairs":len(rows)-paired,
              "by_flag":agreement(rows), "by_generation_family":{f:agreement([r for r in rows if r["family"]==f])
                                                               for f in design.ENDPOINTS},
              "by_role":{role:agreement([r for r in rows if r["role"]==role]) for role in ROLES}, "rows": rows}
    design.atomic_json(FOLDER/"comparison.json", report)
    print("selected",len(rows),"paired",paired,"disagreements by applicable flag",
          {k:v["primary_only_true"]+v["secondary_only_true"] for k,v in report["by_flag"].items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    for action in ("freeze", "live", "compare"):
        mode.add_argument("--"+action, action="store_true")
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    plan = frozen_sample(args.freeze)
    if args.freeze:
        print("frozen sample", plan["sample_size"], "sha256", design.digest(plan))
    elif args.live:
        if args.workers < 1:
            parser.error("--workers must be positive")
        rate(plan, args.workers)
    else:
        compare(plan)
