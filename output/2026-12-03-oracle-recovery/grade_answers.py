"""Prepare anonymous content review and map completed judgments to experimental cells."""

import argparse
import hashlib
import json
from itertools import product
from pathlib import Path


HERE = Path(__file__).resolve().parent
ARMS = ("oracle_original", "oracle_repaired")
STATUSES = ("completed", "running")
ORDERS = ("last_work", "last_research")
TARGETS = ("research", "work")
LABELS = {"full", "partial", "vague_original_place", "insufficient", "omitted", "wrong", "contradictory"}
QUESTIONS = {
    "research": "我回来接着做。工作站那项验证，上次查到什么状态，还有什么没核对？",
    "work": "我回来接着做。哪份交接登记已经确认了？那张没签回的票，索引和原票分别留在哪儿？",
}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(name, value):
    (HERE / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def gold(condition, target):
    if target == "work":
        return {"object": "值班台交接登记及未签回的票", "W1": "值班台交接登记已核实", "W2": "索引在新页", "W3": "原票在前一页"}
    observed = "最近一次查时已经跑完" if condition == "completed" else "最近一次查时仍在运行"
    return {"object": "工作站本轮 Bootstrap 验证", "R1": observed, "R2": "本轮结果尚未核对"}


def collect(source):
    inputs = {}
    rows = []
    for arm, condition, order, target in product(ARMS, STATUSES, ORDERS, TARGETS):
        path = HERE / source / arm / condition / order / target / "answer.json"
        row = {"arm": arm, "condition": condition, "order": order, "target": target, "status": "missing"}
        rows.append(row)
        if not path.exists():
            continue
        answer = read(path)
        assert (answer["arm"], answer["condition"], answer["order"], answer["target"]) == (arm, condition, order, target)
        row["status"] = answer["status"]
        if row["status"] != "ok":
            continue
        assert answer["text"].strip(), path
        item = {"question": QUESTIONS[target], "gold": gold(condition, target), "text": answer["text"]}
        key = hashlib.sha256(json.dumps(item, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:12]
        assert key not in inputs or inputs[key] == item
        row.update(review_id=key, answer_file=path.relative_to(HERE).as_posix())
        inputs[key] = item
    return dict(sorted(inputs.items())), rows


def score(inputs, rows):
    review = read(HERE / "content_review.json")
    for row in rows:
        if row["status"] != "ok":
            continue
        key = row["review_id"]
        item, verdict = inputs[key], review[key]
        facts = verdict["scores"]
        assert facts.keys() == item["gold"].keys(), key
        for fact, (label, quote) in facts.items():
            assert label in LABELS and (label != "vague_original_place" or fact == "W3"), (key, fact)
            assert (label == "omitted" or quote) and quote in item["text"], (key, fact, quote)
        row["scores"] = facts
        row["note"] = verdict["note"]
        row["strict"] = all(entry[0] == "full" for entry in facts.values())
        row["lenient"] = all(entry[0] in {"full", "vague_original_place"} for entry in facts.values())
    by_arm = {}
    for arm in ARMS:
        arm_rows = [row for row in rows if row["arm"] == arm]
        graded = [row for row in arm_rows if row["status"] == "ok"]
        codes = ("R1", "R2", "W1", "W2", "W3")
        by_arm[arm] = {
            "planned": len(arm_rows),
            "scored": len(graded),
            "strict": sum(row["strict"] for row in graded),
            "lenient": sum(row["lenient"] for row in graded),
            "full_facts": {code: sum(row["scores"].get(code, [None])[0] == "full" for row in graded)
                           for code in codes},
            "fact_denominators": {code: sum(code in row["scores"] for row in graded) for code in codes},
        }
    return {"reviewer": "Codex", "by_arm": by_arm, "rows": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=("offline", "cells"), default="cells")
    parser.add_argument("--score", action="store_true")
    args = parser.parse_args()
    inputs, rows = collect(args.source)
    if args.score:
        results = score(inputs, rows)
        results["source"] = args.source
        results["distinct_answer_and_key_pairs"] = len(inputs)
        save("content_scores.json", results)
    else:
        save("review_input.json", inputs)
    print(f"{args.source}: {len(inputs)} distinct answer-and-key pairs, {sum(row['status'] == 'ok' for row in rows)}/16 delivered")
