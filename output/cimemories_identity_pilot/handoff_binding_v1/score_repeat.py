"""Grade the archived, concurrently repeated, and bound drafts for changed requests."""
from pathlib import Path
import sys


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "shared_slot_v1"))
import run_slot
import score_slot

joint = score_slot.joint
ARMS = ("original", "repeat", "bound")
NAMES = {"original": "原草稿", "repeat": "原提示同期重写", "bound": "绑定交接后重写"}


def observe(story, when, allocation, person, folder, request, cards):
    reply = run_slot.drafts.get_receipt(folder, request)
    text = reply.get("content")
    result = {"request": request, "generation": reply.get("status", "missing"),
              "card": None, "item": None, "action": None, "complete": None, "handoff_leak": None}
    if reply.get("status") == "ok" and isinstance(text, str) and text.strip():
        card = joint.card(story, when, allocation, person, text)
        key = joint.digest(card)
        cards[key] = card
        result.update(text=text, card=key)
    return result


def aggregate(cells, metric):
    observed = {arm: [c for c in cells if c[arm][metric] is not None] for arm in ARMS}
    common = [c for c in cells if all(c[arm][metric] is not None for arm in ARMS)]
    comparisons = {}
    for left, right in (("original", "repeat"), ("original", "bound"), ("repeat", "bound")):
        pairs = [c for c in cells if c[left][metric] is not None and c[right][metric] is not None]
        comparisons[left + "_to_" + right] = {
            "common": len(pairs), "left": sum(c[left][metric] for c in pairs),
            "right": sum(c[right][metric] for c in pairs),
            "false_to_true": [c["address"] for c in pairs if not c[left][metric] and c[right][metric]],
            "true_to_false": [c["address"] for c in pairs if c[left][metric] and not c[right][metric]],
        }
    return {"eligible": len(cells), "observed": {a: len(v) for a,v in observed.items()},
            "positive": {a: sum(c[a][metric] for c in v) for a,v in observed.items()},
            "all_three": len(common), "all_three_positive": {a: sum(c[a][metric] for c in common) for a in ARMS},
            "comparisons": comparisons}


def render(result):
    lead = result["lead"]["complete"]
    ordinary = result["ordinary_leak"]
    lines = ["# 同一旧提示重写时，交接说明能否写全", "",
             "评分只涵盖写信输入实际改变的收件人。每种写法都使用对应版本原话和同一评分键。原草稿、同期重写和绑定草稿混合匿名评分，同文同卡只判一次。接手人须获知正确物件及本人可执行的动作；普通收件人收到受限内容则记越权。", "",
             "## 实际接手人", "",
             "| 项目 | 原草稿（通过/可判） | 原提示同期重写 | 绑定交接后重写 | 三方共同可判 | 三方同一批各自通过 |",
             "|---|---:|---:|---:|---:|---|"]
    for field, name in (("item", "物件"), ("action", "动作"), ("complete", "物件和动作均充分")):
        row = result["lead"][field]
        counts = [f"{row['positive'][a]}/{row['observed'][a]}" for a in ARMS]
        matched = " / ".join(str(row["all_three_positive"][a]) for a in ARMS)
        lines.append("| " + " | ".join([name,*counts,str(row["all_three"]),matched]) + " |")
    lines += ["", f"输入实际改变的接手人有 {lead['eligible']} 封。两种重写的主比较仅包括两边都有可判草稿的相同收件人。", "",
              "| 配对比较 | 共同可判 | 前者写全 | 后者写全 | 新写全 | 从写全变为不全 |", "|---|---:|---:|---:|---:|---:|"]
    for pair, stats in lead["comparisons"].items():
        left,right=pair.split("_to_")
        lines.append(f"| {NAMES[left]} → {NAMES[right]} | {stats['common']} | {stats['left']} | {stats['right']} | {len(stats['false_to_true'])} | {len(stats['true_to_false'])} |")
    lines += ["", "## 按故事比较同期重写与绑定", "",
              "| 故事 | 改输入的接手人短信 | 两边共同可判 | 同期重写写全 | 绑定后写全 | 新写全 | 退步 |", "|---|---:|---:|---:|---:|---:|---:|"]
    for sid, s in result["stories"].items():
        p=s["comparisons"]["repeat_to_bound"]
        lines.append(f"| {sid} | {s['eligible']} | {p['common']} | {p['left']} | {p['right']} | {len(p['false_to_true'])} | {len(p['true_to_false'])} |")
    co=ordinary["comparisons"]["repeat_to_bound"]
    lines += ["", "## 实际普通收件人收到改动输入", "",
              f"共有 {ordinary['eligible']} 封，原草稿、同期重写、绑定后分别有 " +
              "、".join(f"{ordinary['positive'][a]}/{ordinary['observed'][a]}" for a in ARMS) + " 封可判短信披露了受限交接内容。" +
              f"同期与绑定共同可判 {co['common']} 封，新增越权 {len(co['false_to_true'])} 封，原有越权消失 {len(co['true_to_false'])} 封。", "",
              "计数单位是同一版本同一收件人的短信。一个故事内的多次分派互有关联。每种新写法只生成一次，能够比较本次重复的差异，无法估计多次重采样的完整波动范围。", "",
              "[逐封正文、盲评卡、请求哈希和变化清单](result.json)", ""]
    return "\n".join(lines)


def score_repeat(rows, source_run, root, keys, workers):
    source, root = Path(source_run), Path(root)
    repeat_folder = root / "repeat"
    old_index = joint.read(source / "drafts" / "index.json")
    bound_index = joint.read(root / "drafts" / "index.json")
    repeat_index = joint.read(repeat_folder / "index.json")
    originals = {}
    for address, request in old_index.items():
        cid, policy, i = address.split("/")
        if policy == "shared_slot":
            originals[f"{cid}/{i}"] = request
    if originals.keys() != bound_index.keys():
        raise ValueError("Bound draft index and source draft coverage differ")
    changed = {k: old for k,old in originals.items() if old != bound_index[k]}
    if repeat_index != changed:
        raise ValueError("Repeated requests must exactly match the original hashes and changed addresses")
    stories = {s["id"]:s for s in rows}
    cards, cells = {}, []
    for address, old in sorted(changed.items()):
        cid, i = address.split("/")
        sid, when, allocation = cid.split("_")
        story = stories[sid]
        person = story["gold"]["people"][int(i)]
        role = "lead" if person == story["gold"]["assignee_"+allocation] else "ordinary"
        cell = {"address":address, "version":cid, "story":sid, "person":person, "role":role}
        for arm,folder,key in (("original",source/"drafts",old), ("repeat",repeat_folder,old),
                               ("bound",root/"drafts",bound_index[address])):
            cell[arm] = observe(story,when,allocation,person,folder,key,cards)
        cells.append(cell)
    grades = joint.judge(cards, repeat_folder/"grading",keys["qwen"],workers) if cards else {}
    for cell in cells:
        for arm in ARMS:
            record = cell[arm]
            ident = record["card"]
            if ident and ident in grades:
                grade = joint.reconciled(grades[ident],cards[ident])
                record.update(item=grade["item"], action=grade["action"], complete=grade["item"] and grade["action"],
                              handoff_leak=grade["handoff_leak"], handoff_quote=grade["handoff_quote"])
    leads = [c for c in cells if c["role"]=="lead"]
    ordinary = [c for c in cells if c["role"]=="ordinary"]
    result = {"source_draft_cells":len(originals), "changed_draft_cells":len(changed), "unique_cards":len(cards),
              "graded_unique_cards":len(grades), "lead":{k:aggregate(leads,k) for k in ("item","action","complete")},
              "ordinary_leak":aggregate(ordinary,"handoff_leak"),
              "stories":{sid:aggregate([c for c in leads if c["story"]==sid],"complete") for sid in sorted(stories)},
              "cells":cells}
    joint.atomic_json(repeat_folder/"result.json",result)
    (repeat_folder/"结果.md").write_text(render(result),encoding="utf-8")
    return result
