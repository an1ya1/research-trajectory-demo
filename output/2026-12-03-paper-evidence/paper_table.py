"""Join stored/visible evidence to the actual delivered scores shown in the paper."""
from pathlib import Path
import json
import os


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BASE = HERE.parent / "2026-12-03-bidirectional-recovery"
PATCH = HERE.parent / "2026-12-03-state-route-memory-ablation"
ORACLE = HERE.parent / "2026-12-03-oracle-recovery"
LABELS = {
    "recorded_original": "原选库，原记忆", "recorded_repaired": "原选库，补记忆",
    "designated_original": "指定正确库，原记忆", "designated_repaired": "指定正确库，补记忆",
}


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def coord(row):
    return row["condition"], row["order"], row["target"]


def link(file):
    return os.path.relpath(file, HERE).replace(os.sep, "/")


def main():
    evidence = load(HERE / "evidence.json")
    base = load(BASE / "scoring.json")["rows"]
    edits = load(PATCH / "scores.json")["rows"]
    oracle = load(ORACLE / "content_scores.json")["rows"]
    receipts = {row["cell"]: row for row in load(ORACLE / "provenance.json")["rows"]}
    scores = {}
    for row in base:
        if row["system"] == "state":
            scores["recorded_original", coord(row)] = (
                row["core_full"], row["items"], BASE / row["answer_path"])
    for row in edits:
        if row["arm"] == "memory_only":
            scores["recorded_repaired", coord(row)] = (
                row["core_full"], row["items"], PATCH / row["answer"])
    for row in oracle:
        snapshot = row["arm"].removeprefix("oracle_")
        items = {k: v[0] for k, v in row["scores"].items() if k != "object"}
        assert row["status"] == "ok"
        scores["designated_" + snapshot, coord(row)] = (
            row["strict"], items, ORACLE / row["answer_file"])
    assert len(scores) == len(evidence["rows"]) == 32
    details = []
    totals = {arm: [0] * 5 for arm in LABELS}
    for row in evidence["rows"]:
        arm = row["routing"] + "_" + row["memory"]
        coords = row["status"], row["order"], row["question"]
        full, items, answer = scores[arm, coords]
        assert answer.exists() and items.keys() == row["facts"].keys()
        if row["routing"] == "designated":
            cell = "/".join(("oracle_" + row["memory"], *coords))
            replay = load(ROOT / row["request_file"])
            calls = [c for c in receipts[cell]["calls"] if c["stage"] == "answer"]
            first = load(ROOT / calls[0]["source"]["request"]["path"])
            assert replay == {k: v for k, v in first.items() if k not in ("stage", "attempt")}
            final = load(ROOT / calls[-1]["source"]["request"]["path"])
            assert final["messages"][1:] == replay["messages"][1:]
        present = [k for k, f in row["facts"].items() if f["stored"]]
        visible = [k for k, f in row["facts"].items() if f["visible_in_answer_request"]]
        expressed = [k for k, mark in items.items() if mark in ("完整", "full")]
        values = [len(present), len(visible), len(expressed), int(len(visible) == len(items)), int(full)]
        totals[arm] = [a + b for a, b in zip(totals[arm], values)]
        direction = ("工作" if row["order"] == "last_work" else "科研") + "→" + ("科研" if row["question"] == "research" else "工作")
        details.append((arm, row["id"], direction, ", ".join(present), ", ".join(visible),
                        ", ".join(expressed), full, link(answer)))
    lines = [
        "# 医师配对实验的论文表与逐题证据", "",
        "8 道题来自同一名合成医师的 4 份相关终局。每组有 20 个题内事实核对机会。前三列按事实计数，后两列按题计数。每个分数均可沿下表链接查到实际交付的回答。", "",
        "| 条件 | 库中已存 | 输入可见 | 完整答出 | 全部事实可见的题 | 严格整题全对 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for arm, counts in totals.items():
        check = evidence["by_arm"][arm]
        assert (counts[0], counts[1], counts[3]) == (check["facts_stored"], check["facts_visible"], check["all_facts_visible"])
        numbers = [f"{n}/{d}" for n, d in zip(counts, (20, 20, 20, 8, 8))]
        lines.append("| " + " | ".join([LABELS[arm], *numbers]) + " |")
    lines.extend(["", "R1 是最近观测的运行状态，R2 是整轮结果尚未核验。W1 是值班台登记已确认，W2 是索引在新页，W3 是原票在前一页。表内只列完整满足的项。", ""])
    for arm, label in LABELS.items():
        lines.extend([f"## {label}", "", "| 编号 | 接续方向 | 已存 | 可见 | 答出 | 严格全对 |", "|---|---|---|---|---|---|"])
        for group, cid, direction, stored, visible, expressed, full, path in details:
            if group == arm:
                lines.append(f"| [{cid}]({path}) | {direction} | {stored or '—'} | {visible or '—'} | {expressed or '—'} | {'是' if full else '否'} |")
        lines.append("")
    lines.extend(["[逐事实的源对话、快照条目与入模证据](evidence.json) · [指定库答复的逐字评分](../2026-12-03-oracle-recovery/content_scores.json) · [请求、重试和共用答复记录](../2026-12-03-oracle-recovery/provenance.json)"])
    (HERE / "逐题证据表.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
