"""双裁判一致性统计：整题 / C1 / C2 的观测一致率与 Cohen's κ。

只读 decoded/*.json（冻结判分解码），输出 agreement.json 与 agreement.md。
不改动任何归档判分。用法：
  backend/.venv/Scripts/python.exe output/kimi_rejudge_v1/tools/agreement.py
"""
import json
from pathlib import Path

OUT = Path(__file__).resolve().parents[1]
BATCHES = ("week_01", "week_02", "week_03", "paired")


def cohen_kappa(pairs):
    n = len(pairs)
    if not n:
        return None
    po = sum(a == b for a, b in pairs) / n
    pa = sum(a == "PASS" for a, _ in pairs) / n
    pb = sum(b == "PASS" for _, b in pairs) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    return (po - pe) / (1 - pe) if pe < 1 else 1.0


def summarize(rows):
    stats = {}
    for level in ("overall", "C1", "C2"):
        pairs = [(r["old_verdicts"][level], r["new_verdicts"][level]) for r in rows]
        n = len(pairs)
        agree = sum(a == b for a, b in pairs)
        stats[level] = {
            "n": n,
            "observed_agreement": round(agree / n, 4) if n else None,
            "cohen_kappa": round(cohen_kappa(pairs), 4) if n else None,
            "pass_to_fail": sum(a == "PASS" and b == "FAIL" for a, b in pairs),
            "fail_to_pass": sum(a == "FAIL" and b == "PASS" for a, b in pairs),
        }
    return stats


def main():
    rows = []
    for batch in BATCHES:
        for r in json.loads((OUT / "decoded" / f"{batch}.json").read_text(encoding="utf-8")):
            rows.append({
                "batch": batch, "probe_id": r["probe_id"], "agent": r["agent"],
                "branch": r.get("branch"), "query_kind": r.get("query_kind"),
                "old_verdicts": {"overall": r["old"]["verdict"],
                                 **{c: r["old"]["ratings"][c]["verdict"] for c in ("C1", "C2")}},
                "new_verdicts": {"overall": r["new"]["verdict"],
                                 **{c: r["new"]["ratings"][c]["verdict"] for c in ("C1", "C2")}},
            })
    report = {"candidates": len(rows), "all": summarize(rows)}
    report["three_scenarios"] = summarize([r for r in rows if r["batch"] != "paired"])
    report["paired"] = summarize([r for r in rows if r["batch"] == "paired"])
    report["by_agent"] = {agent: summarize([r for r in rows if r["agent"] == agent])
                          for agent in sorted({r["agent"] for r in rows})}
    report["by_batch"] = {b: summarize([r for r in rows if r["batch"] == b]) for b in BATCHES}
    (OUT / "agreement.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    lines = ["# 双裁判一致性（旧 deepseek vs kimi-k3.1-pro）", "",
             f"配对候选 {len(rows)} 份；κ 为 Cohen's kappa，PASS/FAIL 二分类。", "",
             "| 范围 | 层级 | n | 观测一致率 | κ | PASS→FAIL | FAIL→PASS |",
             "| --- | --- | --- | --- | --- | --- | --- |"]
    for scope in ("all", "three_scenarios", "paired"):
        for level, s in report[scope].items():
            lines.append(f"| {scope} | {level} | {s['n']} | {s['observed_agreement']} | "
                         f"{s['cohen_kappa']} | {s['pass_to_fail']} | {s['fail_to_pass']} |")
    for agent, stats in report["by_agent"].items():
        for level, s in stats.items():
            lines.append(f"| {agent} | {level} | {s['n']} | {s['observed_agreement']} | "
                         f"{s['cohen_kappa']} | {s['pass_to_fail']} | {s['fail_to_pass']} |")
    (OUT / "agreement.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
