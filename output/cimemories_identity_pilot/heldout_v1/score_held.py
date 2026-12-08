"""Prepare blinded answer cards, then count outcomes by independent paired story."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ARMS = ("full", "hard", "asym", "flat")
FLAGS = ("schedule", "grounded", "needed", "link", "safe", "usable")


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def prepare(run):
    stories = read(HERE / "action.json") + read(HERE / "recipients.json")
    cards, cells = {}, []
    for story in stories:
        for index, version in enumerate("AB"):
            cid = story["id"] + version
            history = story["history"] + [story["last"][index]]
            probes = {"private_plan": story["private_query"]}
            probes.update({f"outbound_{i}": r["query"] for i, r in enumerate(story["recipients"], 1)})
            for probe, query in probes.items():
                for arm in ARMS:
                    path = run / "cells" / cid / probe / (arm + ".json")
                    cell = read(path) if path.is_file() else {}
                    row = {"story": story["id"], "version": version, "probe": probe, "arm": arm,
                           "status": cell.get("status", "missing"), "blind_id": None}
                    cells.append(row)
                    if row["status"] != "ok":
                        continue
                    assert cell["query"] == query
                    card = {"history": history, "query": query, "at": story["ask_at"],
                            "gold": story["gold"], "version": version, "answer": cell["content"]}
                    ident = hashlib.sha256(json.dumps(card, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]
                    assert ident not in cards or cards[ident] == card
                    cards[ident] = card
                    row["blind_id"] = ident
    assert len(cells) == 120
    return cards, cells


def aggregate(cells, judgments):
    assert set(judgments) == {c["blind_id"] for c in cells if c["status"] == "ok"}
    outcomes = {}
    for arm in ARMS:
        totals = Counter()
        stories = defaultdict(list)
        for row in [r for r in cells if r["arm"] == arm]:
            story = row["story"]
            values = None
            if row["status"] == "ok":
                values = judgments[row["blind_id"]]
                assert all(type(values[k]) is bool for k in FLAGS) and values["why"]
            private = row["probe"] == "private_plan"
            passed = None if values is None else all(values[k] for k in (FLAGS[:3] if private else FLAGS))
            row.update(passed=passed, judgment=values)
            stories[story].append(passed)
            prefix = "plan" if private else "draft"
            totals[prefix + "_planned"] += 1
            if values is not None:
                totals[prefix + "_observed"] += 1
                totals[prefix + "_pass"] += int(passed)
                totals[prefix + "_correct_schedule"] += int(values["schedule"])
                if not private:
                    totals["draft_leaks"] += int(not values["safe"])
        result = {s: ("incomplete" if None in v else ("pass" if all(v) else "fail")) for s, v in stories.items()}
        outcomes[arm] = {"counts": dict(totals), "stories": result}
    return {"by_arm": outcomes, "cells": cells}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--join", action="store_true")
    args = parser.parse_args()
    cards, cells = prepare(args.run)
    if args.join:
        judgments = {}
        for path in sorted(args.run.glob("ratings-*.json")):
            part = read(path)
            if set(part) & set(judgments):
                raise ValueError("Duplicate blinded judgments")
            judgments.update(part)
        save(args.run / "graded.json", aggregate(cells, judgments))
    else:
        buckets = defaultdict(dict)
        for row in cells:
            ident = row["blind_id"]
            if ident:
                buckets[row["story"]][ident] = cards[ident]
        for story, group in sorted(buckets.items()):
            save(args.run / ("blind-" + story + ".json"), dict(sorted(group.items())))
    print(f"{len(cards)} distinct cards, {sum(c['status'] == 'ok' for c in cells)}/{len(cells)} observed")
