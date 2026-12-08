"""Rebuild the reader-facing paired table and check the two masked content reviews."""
import json
from pathlib import Path


HERE = Path(__file__).resolve().parent
ARMS = {"native": "现行重试", "visible_rewrite": "回看首稿，一般重写", "preserve": "回看首稿，按证据修订"}


def read(filename):
    return json.loads((HERE / filename).read_text(encoding="utf-8"))


def main():
    scores = read("scores.json")
    checks = read("verification.json")
    primary = read("review.json")
    secondary = read("second_review.json")["records"]
    assert primary.keys() == secondary.keys() == read("blind.json").keys()
    same = sum((v[k][0] == "full") == secondary[rid][k]["full"]
               for rid, v in primary.items() for k in ("object", "R1", "R2"))
    rows = {(r["case"], r["stratum"], r["arm"]): r for r in scores["rows"]}
    assert len(rows) == len(checks["retries"]) == 15
    for r in checks["retries"]:
        assert rows[r["case"], r["stratum"], r["arm"]]["delivered"] == r["delivered"]
    lines = [
        "# 结构校验后的事实保留与交付", "",
        "研究对象是同一份修订前首稿。原生重试重新生成，另外两组回看完全相同的首稿。R1 核对最近一次观察的运行状态，R2 核对尚未完成的核验事项。", "",
        "| 四名新人物的人工挑战 | 改稿保留事实 | 通过原校验 | 交付保留事实 | 交付且核心全对 |",
        "|---|---:|---:|---:|---:|",
    ]
    for arm, label in ARMS.items():
        s = scores["summary"]["challenge"][arm]
        lines.append(f"| {label} | {s['text_retained']}/8 | {s['delivered']}/4 | {s['delivered_retained']}/8 | {s['strict_success']}/4 |")
    lines.extend(["", "## 逐题核对", "", "各格给出重试文本完整保留的事实数与实际交付结果。点开可同时查看首稿、重试文本、校验原因和请求回执。", "",
                  "| 人物与条件 | 现行重试 | 回看首稿，一般重写 | 回看首稿，按证据修订 |", "|---|---|---|---|"])
    cases = {"B15": "医师（历史开发例）", "H01": "供水收费员", "H02": "钢琴调律师",
             "H03": "烘焙排班员", "H04": "泳馆前台领班"}
    for case, label in cases.items():
        cells = [label]
        for arm in ARMS:
            r = rows[case, "archived" if case == "B15" else "challenge", arm]
            assert (HERE / r["source_file"]).is_file()
            cells.append(f"[{len(r['text_retained'])}/{len(r['initial_correct'])}，{'交付' if r['delivered'] else '拒收'}]({r['source_file']})")
        lines.append("| " + " | ".join(cells) + " |")
    lines += ["", f"共 {len(primary)} 份不同的待评文本。两次 Codex 判读在对象、R1 和 R2 的二元完整性上有 {same}/{len(primary) * 3} 个判定一致。尚未经人工复核。[冻结判分规则](scoring-plan.md) · [两种事实与无据断言的逐字判读](review.json) · [第二次盲评](second_review.json)", "",
              "## 自然首答与事后检查", "",
              "四个新人物的自然首答中，两份一次通过，两份触发时间判断，零份触发预先规定的句式或句长错误。没有自然句式重试可用于估计这三组在新人物上的实际收益。两份时间误拒在补入“当时”后均通过；即使把观测时刻改错一分钟，也仍能通过。[两份自然答复的语义核查](自然首稿时间核查.md) · [八个最小改动的校验结果](temporal_check.json)", "",
              "B15 的两种回看方式都逐字返回首稿，继续被拒。事后将“建议顺延”前的一个逗号改为句号，全部事实文字不变，原校验通过，过期班次表述也保留下来。[单字符修改与原校验结果](punctuation_check.json)", "",
              "[实验方案](protocol.md) · [新人物的冻结材料](fixtures/freeze.json) · [逐格评分](scores.json) · [原生校验与调用核验](verification.json)"]
    (HERE / "逐题结果.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
