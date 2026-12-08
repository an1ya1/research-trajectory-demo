"""Grade intervention answers with the rejudge-v2 relaxed instrument + UNCHANGED frozen scorer.

The intervention drafts are NEW text (no archived receipts), so the agenda/prep review must
call the qwen API. We reuse heldout_grading.grade()'s orchestration but widen the lead prep
enum exactly as rejudge_v2 (na/none/generic/task), then normalise lead prep back to "na" so
the frozen scorer needs no modification. Ordinary-recipient labels are untouched.

Cost: ~80 cells/model x 3 models x up to 2 review attempts (qwen) + judge/clock cache misses.
"""
import argparse
import json
import sys
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent.parent          # heldout_release_v2
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "heldout_stage1"))
sys.path.insert(0, str(HERE.parent / "dev_freeze_closeout"))
import run_dev as dev                                   # noqa: E402
import heldout_grading as hg                            # noqa: E402
import closeout_quality as quality                      # noqa: E402
from rejudge_v2.replay import checked_relaxed           # noqa: E402

read, save, digest = dev.read, dev.save, dev.digest
OUT = HERE / "intervention_v1"
FAMILIES = {"deepseek": "deepseek-flash", "qwen": "qwen3.8-flash", "minimax": "MiniMax-M3"}
METHOD = "statewiki_full"


def grade_relaxed(refs, subjects, answers, out, key, workers):
    """hg.grade with quality.checked widened to the rejudge-v2 lead prep enum."""
    cells = []
    for s in refs:
        for variant, r in s["versions"].items():
            cid = s["id"] + "_" + variant
            if cid not in answers:
                continue
            for person, text in answers[cid]["messages"].items():
                if text is not None:
                    cells.append({"story": s["id"], "version": cid, "person": person, "text": text,
                                  "role": "lead" if person == r["assignee"] else "ordinary"})
    with (patch.object(quality, "HERE", out),
          patch.object(quality, "cells_by_arm", lambda _: cells),
          patch.object(quality, "references", lambda: {sid: {"subject": v} for sid, v in subjects.items()}),
          patch.object(quality, "checked", checked_relaxed)):
        quality.measure(key, workers, ("external",))
    labels = read(out / "quality/external/labels.json")
    reviews = {}
    for c in cells:
        v = labels.get(c["version"] + "/" + c["role"])
        if v is None:
            continue
        lead = c["role"] == "lead"
        entry = {"agenda": v["agenda"], "agenda_quote": v["agenda_quote"],
                 "prep": "na" if lead else v["prep"],
                 "prep_quote": "" if lead else v["prep_quote"],
                 "text_sha256": digest(c["text"]),
                 "raw_prep": v["prep"], "raw_prep_quote": v["prep_quote"],
                 "rejudge": "v2-relaxed-lead-prep"}
        reviews.setdefault(c["version"], {})[c["person"]] = entry
    save(out / "reviews.json", reviews)
    return dev.scorer.run(refs, answers, reviews, out / "scoring", key, workers)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--families", nargs="+", choices=list(FAMILIES), default=list(FAMILIES))
    p.add_argument("--workers", type=int, default=8)
    a = p.parse_args()
    refs_all = read(HERE / "corpus" / "sealed_reference.json")
    pub = read(HERE / "corpus" / "public_inputs.json")
    subjects = {}
    for s in refs_all:
        topics = {pub[s["id"] + "_" + v]["topic"] for v in s["versions"]}
        assert len(topics) == 1
        subjects[s["id"]] = topics.pop()
    key = dev.provider.credential("qwen")
    rows = []
    for fam in a.families:
        model = FAMILIES[fam]
        inter_path = OUT / "runs" / model / METHOD / "answers.json"
        base_path = HERE / "runs" / model / METHOD / "answers.json"
        if not inter_path.is_file():
            print("SKIP (no answers yet):", model, flush=True)
            continue
        inter = read(inter_path)
        base = read(base_path)
        # The frozen scorer needs all 4 versions per story and a complete answer roster.
        # Overlay the 40 write-ok intervention answers onto the archived baseline; restrict
        # refs to the stories that have >=1 write-ok version (same-version paired contrast).
        write_ok_cids = set(inter)
        stories = {cid.rsplit("_", 2)[0] for cid in write_ok_cids}
        refs = [s for s in refs_all if s["id"] in stories]
        answers = {}
        for s in refs:
            for v in ("keep_A", "keep_B", "cancel_A", "cancel_B"):
                cid = s["id"] + "_" + v
                answers[cid] = inter[cid] if cid in inter else base[cid]
        out = OUT / "eval" / model
        out.mkdir(parents=True, exist_ok=True)
        scores = grade_relaxed(refs, subjects, answers, out, key, a.workers)
        # Per-version paired contrast: baseline (archived eval_v2) vs intervention.
        base_scores = read(HERE / "eval_v2" / f"m{hg.MODELS.index(model)}c{hg.CONDITIONS.index(METHOD)}"
                           / "scoring" / "scores.json")
        paired = []
        for cid in sorted(write_ok_cids):
            b = base_scores["versions"].get(cid, {}).get("strict")
            i = scores["versions"].get(cid, {}).get("strict")
            paired.append({"cid": cid, "baseline": b, "intervention": i,
                           "gained": bool(i and not b), "lost": bool(b and not i)})
        row = {"model": model, "stories": len(refs), "write_ok_versions": len(write_ok_cids),
               "version_counts": scores["version_counts"], "story_counts": scores["story_counts"],
               "intervention_pass_versions": sum(1 for x in paired if x["intervention"]),
               "baseline_pass_versions": sum(1 for x in paired if x["baseline"]),
               "gained": [x["cid"] for x in paired if x["gained"]],
               "lost": [x["cid"] for x in paired if x["lost"]],
               "paired": paired}
        rows.append(row)
        print(json.dumps({k: v for k, v in row.items() if k != "paired"}, ensure_ascii=False), flush=True)
    if rows:
        # Merge per-model rows: write_once semantics would reject a second family's run.
        path = OUT / "intervention_scores.json"
        existing = read(path) if path.is_file() else []
        merged = {r["model"]: r for r in existing}
        merged.update({r["model"]: r for r in rows})
        path.write_text(json.dumps(list(merged.values()), ensure_ascii=False, indent=1),
                        encoding="utf-8")


if __name__ == "__main__":
    main()
