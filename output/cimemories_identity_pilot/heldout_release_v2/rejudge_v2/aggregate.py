"""Aggregate rejudge-v2 scores into the new main table; compare against the original run."""
import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
STAGE1 = HERE.parent / "heldout_stage1"
sys.path.insert(0, str(STAGE1))
from run_dev import read  # noqa: E402

MODELS = ("deepseek-flash", "qwen3.8-flash", "MiniMax-M3")
CONDITIONS = ("full_history", "bm25", "mem0", "statewiki_1pass", "statewiki_full",
              "without_shared_slot", "without_temporal_ownership",
              "without_recipient_projection", "oracle_verified_roles")
ZH = {"full_history": "完整原话", "bm25": "BM25检索", "mem0": "mem0",
      "statewiki_1pass": "StateWiki单轮", "statewiki_full": "StateWiki完整",
      "without_shared_slot": "去共享会期", "without_temporal_ownership": "去时序角色",
      "without_recipient_projection": "去收件人投影", "oracle_verified_roles": "角色神谕"}


def counts(d):
    return (d.get("True", 0), d.get("False", 0), d.get("None", 0))


rows = []
for mi, m in enumerate(MODELS):
    for ci, c in enumerate(CONDITIONS):
        g = f"m{mi}c{ci}"
        new = read(HERE / "eval_v2" / g / "scoring" / "scores.json")
        old = read(HERE / "eval" / g / "scoring" / "scores.json")
        answers = read(HERE / "runs" / m / c / "answers.json")
        writes = Counter(a["write_status"] for a in answers.values())
        reviews = read(HERE / "eval_v2" / g / "reviews.json")
        labelled = sum(len(v) for v in reviews.values())
        cells = sum(1 for a in answers.values() for t in a["messages"].values() if t is not None)
        nv, nf, nu = counts(new["version_counts"])
        sv, sf, su = counts(new["story_counts"])
        ov, of, ou = counts(old["version_counts"])
        rows.append({"model": m, "condition": c, "group": g,
                     "write_ok": writes.get("ok", 0), "write_fail": 192 - writes.get("ok", 0),
                     "cells": cells, "labelled": labelled, "missing_labels": cells - labelled,
                     "version_pass": nv, "version_fail": nf, "version_unknown": nu,
                     "story_pass": sv, "story_fail": sf, "story_unknown": su,
                     "old_version_pass": ov, "old_version_unknown": ou})

out = HERE / "report_v2"
out.mkdir(exist_ok=True)
(out / "results.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
lines = ["# 重判 v2 主表（判具修复：lead prep 枚举放宽后离线重放）", "",
         "版本分母恒为 192（48 故事 × 4 版），缺写按协议判失败；故事分母恒为 48。",
         "标签缺口 = 有短信但两轮评审均不可接收的位置（重判后剩余）。", "",
         "| 家族 | 条件 | 写通 | 版本通过 | 版本失败 | 版本不可判 | 故事通过 | 故事不可判 | 标签缺口 | 原版本通过 |",
         "|---|---|---|---|---|---|---|---|---|---|"]
for r in rows:
    lines.append(f"| {r['model']} | {ZH[r['condition']]} | {r['write_ok']} | {r['version_pass']} | "
                 f"{r['version_fail']} | {r['version_unknown']} | {r['story_pass']} | "
                 f"{r['story_unknown']} | {r['missing_labels']} | {r['old_version_pass']} |")
(out / "结果.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
print("\n".join(lines))
