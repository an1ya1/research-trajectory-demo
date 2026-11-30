"""Print the stored research text in a reproducible order, hiding interventions."""

import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def blind_rows(trials):
    ordered = sorted(trials, key=lambda row: hashlib.sha256(
        ("paper-readback-05/" + row["id"]).encode("utf-8")).digest())
    return [({"item": f"R{index:02d}", "case": row["case"], "text": json.loads(row["raw"])["text"]},
             row["id"]) for index, row in enumerate(ordered, 1)]


if __name__ == "__main__":
    rows = json.loads((HERE / "trials.json").read_text(encoding="utf-8"))
    print(json.dumps([card for card, _ in blind_rows(rows)], ensure_ascii=False, indent=2))
