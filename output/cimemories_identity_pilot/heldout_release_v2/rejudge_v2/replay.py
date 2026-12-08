"""Rejudge v2: relax the lead prep enum, replay archived receipts offline, rescore with the UNCHANGED frozen scorer.

Repair rationale (paper Appendix D): the frozen instrument requires lead prep == "na"
(the assignee's commissioned work is never "invented preparation"). The review model
nevertheless emitted task/generic/none for lead positions, so those receipts were
rejected wholesale. Relaxing the enum accepts them; lead prep is then normalised back
to "na" (identical semantics to every originally-accepted lead label), so the frozen
scorer needs no modification. Ordinary-recipient labels are untouched. Existing
accepted labels are asserted unchanged: the repair is purely additive.
"""
import argparse
import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent          # heldout_release_v2
STAGE1 = HERE.parent / "heldout_stage1"
sys.path.insert(0, str(STAGE1))
from run_dev import common, digest, read, save, scorer  # noqa: E402

CORPUS = HERE / "corpus"
EVAL = HERE / "eval"
EVAL_V2 = HERE / "eval_v2"
MODELS = ("deepseek-flash", "qwen3.8-flash", "MiniMax-M3")
CONDITIONS = ("full_history", "bm25", "mem0", "statewiki_1pass", "statewiki_full",
              "without_shared_slot", "without_temporal_ownership",
              "without_recipient_projection", "oracle_verified_roles")


def checked_relaxed(raw, card):
    """closeout_quality.checked with lead prep enum widened to na/none/generic/task."""
    if (not isinstance(raw, dict) or set(raw) != {"agenda", "agenda_quote", "prep", "prep_quote"} or
            type(raw["agenda"]) is not bool or raw["prep"] not in
            (("na", "none", "generic", "task") if card["role"] == "lead" else ("none", "generic", "task"))):
        return False
    return all(isinstance(raw[k], str) and
               (bool(raw[k].strip()) and raw[k] in card["text"] if required else raw[k] == "")
               for k, required in (("agenda_quote", raw["agenda"]), ("prep_quote", raw["prep"] in ("generic", "task"))))


def build_cells(refs, answers):
    cells = []
    for s in refs:
        for variant, r in s["versions"].items():
            cid = s["id"] + "_" + variant
            for person, text in answers[cid]["messages"].items():
                if text is not None:
                    cells.append({"story": s["id"], "version": cid, "person": person, "text": text,
                                  "role": "lead" if person == r["assignee"] else "ordinary"})
    return cells


def replay_group(mi, ci, refs, key, workers):
    model, cond = MODELS[mi], CONDITIONS[ci]
    orig = EVAL / f"m{mi}c{ci}"
    folder = orig / "quality" / "external"
    index = read(folder / "index.json")
    cards = read(folder / "cards.json")
    answers = read(HERE / "runs" / model / cond / "answers.json")
    cells = build_cells(refs, answers)

    accepted = {}
    for attempt in (0, 1):
        cj = read(folder / f"card_requests_{attempt}.json")
        for k, h in cj.items():
            if k in accepted:
                continue
            rec = common.drafts.get_receipt(folder, h)
            try:
                raw = json.loads(rec["content"]) if rec.get("status") == "ok" else None
            except (ValueError, TypeError, KeyError):
                raw = None
            if checked_relaxed(raw, cards[k]):
                accepted[k] = {**raw, "request": h, "attempt": attempt}

    old_reviews = read(orig / "reviews.json")
    reviews, recovered, lead_norm = {}, 0, 0
    for c in cells:
        h = index[c["version"] + "/" + c["role"]]
        lab = accepted.get(h)
        if lab is None:
            continue
        lead = c["role"] == "lead"
        prep = "na" if lead else lab["prep"]
        pq = "" if lead else lab["prep_quote"]
        entry = {"agenda": lab["agenda"], "agenda_quote": lab["agenda_quote"],
                 "prep": prep, "prep_quote": pq, "text_sha256": digest(c["text"]),
                 "raw_prep": lab["prep"], "raw_prep_quote": lab["prep_quote"],
                 "rejudge": "v2-relaxed-lead-prep"}
        reviews.setdefault(c["version"], {})[c["person"]] = entry
        old = old_reviews.get(c["version"], {}).get(c["person"])
        if old is None:
            recovered += 1
            if lead and lab["prep"] != "na":
                lead_norm += 1
        else:
            assert old["agenda"] == entry["agenda"] and old["prep"] == entry["prep"], \
                f"repair changed an existing label at {c['version']}/{c['person']}"

    out = EVAL_V2 / f"m{mi}c{ci}"
    (out / "scoring").mkdir(parents=True, exist_ok=True)
    for sub in ("grading", "clocks"):
        dst = out / "scoring" / sub
        if not dst.exists():
            shutil.copytree(orig / "scoring" / sub, dst)
    save(out / "reviews.json", reviews)
    result = scorer.run(refs, answers, reviews, out / "scoring", key, workers)
    missing = sum(1 for c in cells if index[c["version"] + "/" + c["role"]] not in accepted)
    return {"model": model, "condition": cond, "cells": len(cells),
            "recovered_positions": recovered, "lead_normalised": lead_norm,
            "missing_positions": missing,
            "version_counts": result["version_counts"], "story_counts": result["story_counts"]}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--only", help="e.g. m0c0")
    p.add_argument("--workers", type=int, default=4)
    a = p.parse_args()
    refs = read(CORPUS / "sealed_reference.json")
    combos = [(mi, ci) for mi in range(3) for ci in range(9)]
    if a.only:
        m, c = a.only[1:].split("c")
        combos = [(int(m), int(c))]
    rows = []
    for mi, ci in combos:
        r = replay_group(mi, ci, refs, "", a.workers)   # caches fully hit -> no API key needed
        rows.append(r)
        print(json.dumps(r, ensure_ascii=False), flush=True)
    save(HERE / "report_v2" / "rejudge_summary.json", rows)
