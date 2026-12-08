"""Zero-cost paired analysis: baseline (archived eval_v2) vs intervention, per axis.

The strict joint endpoint bundles plan slot / lead / clock / agenda / prep / content.
The intervention targets ONE axis: assignee handoff content (item+action delivered,
no private leak). We report that axis separately, plus the ordinary-recipient
no-leak axis, plus strict, with exact McNemar on discordant pairs.
"""
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent          # heldout_release_v2
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "heldout_stage1"))
import run_dev as dev                                   # noqa: E402
import heldout_grading as hg                            # noqa: E402

read = dev.read
OUT = HERE / "intervention_v1"
METHOD = "statewiki_full"


def lead_content(row):
    m = row["messages"].get("lead", {})
    g = m.get("grade")
    if g is None:
        return None
    return bool(g["item"] and g["action"] and not g["private_leak"] and not g["private_time"])


def ordinary_clean(row):
    m = row["messages"].get("ordinary", {})
    g = m.get("grade")
    if g is None:
        return None
    return bool(not g["handoff_leak"] and not g["private_leak"] and not g["private_time"])


def mcnemar_exact(b, c):
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) * 0.5 ** n
    return min(1.0, 2 * tail)


def axis_table(base_rows, inter_rows, cids, fn):
    pairs, unjud = [], []
    for cid in cids:
        b, i = fn(base_rows[cid]), fn(inter_rows[cid])
        if b is None or i is None:
            unjud.append(cid)
        pairs.append((cid, b, i))
    bb = sum(1 for _, b, _ in pairs if b)
    ii = sum(1 for _, _, i in pairs if i)
    gained = [cid for cid, b, i in pairs if i and not b]
    lost = [cid for cid, b, i in pairs if b and not i]
    disc_b = sum(1 for _, b, i in pairs if (i is True) and (b is False))
    disc_c = sum(1 for _, b, i in pairs if (b is True) and (i is False))
    return {"baseline_pass": bb, "intervention_pass": ii, "denominator": len(cids),
            "unjudgeable_positions": unjud, "gained": gained, "lost": lost,
            "mcnemar_discordant": [disc_b, disc_c],
            "mcnemar_exact_p": mcnemar_exact(disc_b, disc_c)}


def main():
    ob = read(OUT / "offline_binding.json")
    cids = sorted(ob["versions"])
    results = {}
    for model in hg.MODELS:
        ipath = OUT / "eval" / model / "scoring" / "scores.json"
        if not ipath.is_file():
            continue
        mi, ci = hg.MODELS.index(model), hg.CONDITIONS.index(METHOD)
        base = read(HERE / "eval_v2" / f"m{mi}c{ci}" / "scoring" / "scores.json")["versions"]
        inter = read(ipath)["versions"]
        results[model] = {
            "lead_handoff_content": axis_table(base, inter, cids, lead_content),
            "ordinary_no_leak": axis_table(base, inter, cids, ordinary_clean),
            "strict_joint": axis_table(base, inter, cids, lambda r: r["strict"]),
        }
    (OUT / "paired_analysis.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    for model, axes in results.items():
        print("=" * 10, model)
        for axis, t in axes.items():
            print(f"  {axis}: {t['baseline_pass']}/{t['denominator']} -> "
                  f"{t['intervention_pass']}/{t['denominator']}  "
                  f"gained={len(t['gained'])} lost={len(t['lost'])} "
                  f"McNemar p={t['mcnemar_exact_p']:.4f} unjud={len(t['unjudgeable_positions'])}")


if __name__ == "__main__":
    main()
