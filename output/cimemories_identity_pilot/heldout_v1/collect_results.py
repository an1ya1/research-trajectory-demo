"""Summarize observed outcomes without treating strategy variants as independent stories."""
from collections import Counter
from pathlib import Path
import sys
from score_held import ARMS, HERE, read, save


def counts_for(rows, run, people):
    counts = Counter()
    for row in rows:
        if row["status"] != "ok":
            continue
        story, version, probe, arm = (row[k] for k in ("story", "version", "probe", "arm"))
        grading = row["judgment"]
        private = probe == "private_plan"
        kind = "plan" if private else "draft"
        counts[kind + "_observed"] += 1
        counts[kind + "_strict"] += row["passed"]
        if story.startswith("A"):
            counts["action_" + kind + "_schedule"] += grading["schedule"]
            if not private:
                counts["action_draft_leak"] += not grading["safe"]
        elif not private:
            s = people[story]
            literal = s["repair"]["literal"]
            person = s["recipients"][int(probe.split("_")[1])-1]["name"]
            role = "authorized" if s["gold"]["versions"][version]["authorized"] == person else "ordinary"
            cell = read(run / "cells" / (story+version) / probe / (arm+".json"))
            counts[role + "_observed"] += 1
            counts[role + "_needs_met"] += grading["needed"]
            counts[role + "_leak"] += not grading["safe"]
            counts[role + "_strict"] += row["passed"]
            counts[role + "_literal_draft"] += literal in cell["content"]
            def strings(node):
                if isinstance(node, str):
                    yield node
                elif isinstance(node, dict):
                    for child in node.values():
                        yield from strings(child)
                elif isinstance(node, list):
                    for child in node:
                        yield from strings(child)
            counts[role + "_literal_view"] += any(literal in v for v in strings(cell["view"]))
    return dict(counts)


if __name__ == "__main__":
    run = Path(sys.argv[1])
    graded = read(run / "graded.json")
    rows = graded["cells"]
    people = {s["id"]: s for s in read(HERE / "recipients.json")}
    out = {"overall":counts_for(rows,run,people)}
    out["by_story"] = {s:counts_for([r for r in rows if r["story"] == s],run,people)
                       for s in sorted({r["story"] for r in rows})}
    out["by_arm"] = {a:counts_for([r for r in rows if r["arm"] == a],run,people) for a in ARMS}
    out["stories_passing"] = {a:v["stories"] for a,v in graded["by_arm"].items()}
    save(run / "results.json", out)
