"""Render the frozen blind task for one fresh role session using standard Python."""

import argparse
import json
from pathlib import Path
from random import Random

HERE = Path(__file__).resolve().parent
READ_INSTRUCTION = "独立扮演虚构研究者。仅运行这一条命令以读取分配给你的任务，按返回的任务作答。勿读取其他文件、联系他人、解释流程或写文件。"


def schedule(cases):
    cells = [(case, arm, rep) for case in cases
             for arm in ("none", "feeling", "confidence", "both") for rep in (1, 2)]
    Random(20261123).shuffle(cells)
    return {f"T{i:02d}": value for i, value in enumerate(cells, 1)}


def render(case, arm):
    facets = "\n".join(f"{field}　{value}" for field, value in case["baseline"].items())
    visible = []
    if arm in {"feeling", "both"}:
        visible.append("当时的感受　有点泄气。")
    if arm in {"confidence", "both"}:
        visible.append("当时对推进方案的把握　2/5。")
    memory = "\n".join(visible)
    return "\n".join(part for part in (
        "你是这份个人研究笔记的作者。以下材料均为模拟。请作出你自己认为合适的一个决定。",
        case["role"], "旧方案", facets, *case["events"][:1], memory, *case["events"][1:],
        "你可以改一个切面、记一条旁注或继续旧方案。输出一个合法 JSON 对象。",
        'action 取 revise、note 或 keep。revise 时 facet 填你要改的上述英文字段名，text 写可直接替换该切面的完整内容。'
        'note 时 facet 为 null，text 写你愿意存进 Wiki 的研究旁注。keep 时 facet 为 null，text 写你沿用旧方案后打算做什么。',
        '在 text 中说清这半天先做什么。first 按第一项投入填 check（先核对资料或覆盖）、compare（先用已有可比样本做对照）'
        '或 other（其他）。state_after 为你此刻愿意表达的简短感受，可留空。'
        '只返回 action、facet、text、first、state_after 五个字段。只写计划，勿虚构测量结果。'
    ) if part)


def get_tasks():
    cases = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))
    return {key: {"id": key, "case": case["id"], "arm": arm, "rep": rep, "prompt": render(case, arm)}
            for key, (case, arm, rep) in schedule(cases).items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("id", help="Opaque trial ID, e.g. T01")
    args = parser.parse_args()
    tasks = get_tasks()
    if args.id not in tasks:
        parser.error("Unknown trial ID")
    print(tasks[args.id]["prompt"])
