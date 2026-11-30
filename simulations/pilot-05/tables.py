"""Recompute the paper's descriptive tables from audit receipts and the masked readback."""

import csv
import json
from pathlib import Path

from blind_material import blind_rows

HERE = Path(__file__).resolve().parent


def tables():
    trials = json.loads((HERE / "trials.json").read_text(encoding="utf-8"))
    report = json.loads((HERE / "audit_results.json").read_text(encoding="utf-8"))
    reads = json.loads((HERE / "blind_read.json").read_text(encoding="utf-8"))
    content = json.loads((HERE / "content_read.json").read_text(encoding="utf-8"))
    labels = {r["item"]: r for r in reads}
    content_labels = {r["item"]: r for r in content}
    if len(labels) != len(reads) or set(labels) != {card["item"] for card, _ in blind_rows(trials)}:
        raise ValueError("Incomplete or duplicate readback")
    if len(content_labels) != len(content) or content_labels.keys() != labels.keys():
        raise ValueError("Incomplete or duplicate content ratings")
    receipts = {r["id"]: r for r in report["receipts"]}
    agreed = 0
    for card, key in blind_rows(trials):
        label = labels[card["item"]]
        if label["first"] not in {"check", "compare", "other", "unknown"}:
            raise ValueError(f"Unexpected label for {key}")
        if not label["quote"] or label["quote"] not in card["text"]:
            raise ValueError(f"Missing verbatim evidence for {key}")
        receipts[key]["read_first"] = label["first"]
        agreed += receipts[key]["first"] == label["first"]
        for field in ("bounded", "trace"):
            value = content_labels[card["item"]][field]
            quote = content_labels[card["item"]][field + "_quote"]
            if value not in (0, 1, "?") or not quote or quote not in card["text"]:
                raise ValueError(f"Invalid content evidence for {key}/{field}")
            receipts[key][field] = value
    rows = []
    for scope in [*report["by_case_arm"], "all"]:
        for arm in ("none", "feeling", "confidence", "both"):
            cells = [r for r in receipts.values() if r["arm"] == arm and scope in {r["case"], "all"}]
            result = {"case": scope, "arm": arm, "n": len(cells)}
            for key, levels in (("first", ("compare", "check", "other")),
                                ("read_first", ("compare", "check", "other", "unknown")),
                                ("action", ("revise", "note", "keep")),
                                ("bounded", (0, 1, "?")), ("trace", (0, 1, "?"))):
                result.update({f"{key}_{v}": sum(r[key] == v for r in cells) for v in levels})
            rows.append(result)
    with (HERE / "outcomes.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"Author/readback agreement: {agreed}/{len(reads)}; {len(rows)} table rows.")
    for row in rows:
        if row["case"] == "all":
            print(row)


if __name__ == "__main__":
    tables()
