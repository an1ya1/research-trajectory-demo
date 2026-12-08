"""Post-rejudge sensitivity: H21 exclusion, story-level paired gaps, label-gap accounting."""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE.parent / "heldout_stage1"))
from run_dev import read  # noqa: E402

MODELS = ("deepseek-flash", "qwen3.8-flash", "MiniMax-M3")
CONDITIONS = ("full_history", "bm25", "mem0", "statewiki_1pass", "statewiki_full",
              "without_shared_slot", "without_temporal_ownership",
              "without_recipient_projection", "oracle_verified_roles")

out = {}
for mi, m in enumerate(MODELS):
    per = {}
    for ci, c in enumerate(CONDITIONS):
        s = read(HERE / "eval_v2" / f"m{mi}c{ci}" / "scoring" / "scores.json")
        stories = s["stories"]
        full_pass = sum(1 for v in stories.values() if v is True)
        no_h21 = {k: v for k, v in stories.items() if not k.startswith("H21")}
        per[c] = {"story_pass": full_pass,
                  "story_pass_no_h21": sum(1 for v in no_h21.values() if v is True),
                  "stories_no_h21": len(no_h21)}
    fh, sw = per["full_history"], per["statewiki_full"]
    # story-level paired gap full_history vs statewiki_full
    sf = read(HERE / "eval_v2" / f"m{mi}c0" / "scoring" / "scores.json")["stories"]
    ss = read(HERE / "eval_v2" / f"m{mi}c4" / "scoring" / "scores.json")["stories"]
    both = sum(1 for k in sf if sf[k] is True and ss[k] is True)
    only_f = sum(1 for k in sf if sf[k] is True and ss[k] is not True)
    only_s = sum(1 for k in sf if ss[k] is True and sf[k] is not True)
    out[m] = {"conditions": per, "paired_full_vs_statewiki": {"both_pass": both, "only_full": only_f, "only_statewiki": only_s}}

# label gap accounting across 27 groups
summary = read(HERE / "report_v2" / "results.json")
out["label_gaps"] = {"total_missing": sum(r["missing_labels"] for r in summary),
                     "per_model": {m: sum(r["missing_labels"] for r in summary if r["model"] == m) for m in MODELS}}
dest = HERE / "report_v2" / "敏感性与配对.json"
dest.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps(out, ensure_ascii=False, indent=1))
