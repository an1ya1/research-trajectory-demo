"""Build a condition-blind packet, or join the completed judgements to the 12 cells."""
import argparse
import json
import random
from itertools import product
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ORDERS = ("last_research", "last_work")
FACTS = {"research": ("R1", "R2"), "work": ("W1", "W2")}
SYSTEMS = {"raw": "全历史", "static": "静态 Wiki", "state": "状态 Wiki"}
DOMAINS = {"research": "科研", "work": "工作"}
STATUS = {"full": "完整", "partial": "部分", "missing": "遗漏", "unsupported": "答称缺证",
          "wrong": "错误", "contradictory": "矛盾", "undelivered": "未交付"}


def read(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8-sig"))


def save(name, value):
    (ROOT / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def cells():
    for order, question, system in product(ORDERS, FACTS, SYSTEMS):
        path = f"cells/{order}/{question}/{system}/answer.json"
        result = read(path)
        if result["status"] not in {"ok", "validation_abstention"}:
            raise ValueError(f"Execution is incomplete at {path}")
        delivered = result["status"] == "ok"
        if delivered != bool(result["text"].strip()):
            raise ValueError(f"Unexpected delivery text at {path}")
        yield dict(order=order, question=question, system=system, path=path), dict(
            question=question, delivered=delivered, text=result["text"])


def prepare():
    cases = list(cells())
    paths = [meta["path"] for meta, _ in cases]
    if (ROOT / "blind_key.json").exists():
        key = read("blind_key.json")
        if len(key) != len(cases) or set(key.values()) != set(paths):
            raise ValueError("Existing blind key does not match this design")
    else:
        random.SystemRandom().shuffle(paths)
        key = {f"C{i:02}": path for i, path in enumerate(paths, 1)}
        save("blind_key.json", key)
    answers = {meta["path"]: row for meta, row in cases}
    prompts = read("protocol.json")["questions"]
    packet = [dict(id=i, prompt=prompts[answers[path]["question"]], **answers[path]) for i, path in key.items()]
    if (ROOT / "blind_answers.json").exists() and read("blind_answers.json") != packet:
        raise ValueError("The existing packet differs from the current source")
    save("blind_answers.json", packet)


def validate(row):
    if set(row["facts"]) != set(FACTS[row["question"]]):
        raise ValueError(f"Unexpected fact keys at {row['id']}")
    for fact in row["facts"].values():
        status, quote = fact["status"], fact["quote"]
        if status not in STATUS or (status == "undelivered") == row["delivered"]:
            raise ValueError(f"Unexpected status at {row['id']}")
        if quote not in row["text"] or (status not in {"undelivered", "missing"} and not quote):
            raise ValueError(f"Unmatched fact quote at {row['id']}")
    for finding in row["extra_errors"]:
        if not finding["quote"] or finding["quote"] not in row["text"]:
            raise ValueError(f"Unmatched extra-error quote at {row['id']}")
    if bool(row["cross_domain_quote"]) != row["cross_domain"] or row["cross_domain_quote"] not in row["text"]:
        raise ValueError(f"Unmatched cross-domain quote at {row['id']}")
    if any(type(row[k]) != bool for k in ["on_target", "cross_domain", "same_domain_confusion"]):
        raise ValueError(f"Unexpected flags at {row['id']}")


def report():
    # Refuse to join a stale packet or silently discard a missing judgement.
    prepare()
    packet = {d["id"]: d for d in read("blind_answers.json")}
    grades = read("blind_grades.json")
    if set(grades) != set(packet):
        raise ValueError("Expected one judgement for each blind ID")
    key = read("blind_key.json")
    meta = {d["path"]: d for d, _ in cells()}
    rows = []
    for i, case in packet.items():
        row = dict(case, **grades[i])
        validate(row)
        row.update(meta[key[i]])
        row["strict"] = row["delivered"] and row["on_target"] and all(f["status"] == "full" for f in row["facts"].values())
        rows.append(row)
    rows.sort(key=lambda r: (list(SYSTEMS).index(r["system"]), r["question"], r["order"]))
    summary = {}
    for system in SYSTEMS:
        group = [r for r in rows if r["system"] == system]
        summary[system] = {"cells": len(group), **{k: sum(r[k] for r in group) for k in (
            "delivered", "strict", "cross_domain", "same_domain_confusion")},
            "full_facts": sum(f["status"] == "full" for r in group for f in r["facts"].values()),
            "target_facts": sum(len(r["facts"]) for r in group)}
    save("scores.json", {"rows": rows, "summary": summary})
    write_markdown(rows, summary)


def write_markdown(rows, summary):
    protocol = read("protocol.json")
    parts = ["# 辅导员终局的 12 格盲评", "", "Codex 按预先冻结的判据评阅匿名终答，逐项保存引文，再按系统与收尾条件揭盲。尚未经过独立人工复评。原始回复在每格标题中链接。", "",
             "| 系统 | 交付 | 所问两项严格全对 | 完整事实 | 同域事项混淆 | 带入另一领域事务 |",
             "|---|---:|---:|---:|---:|---:|"]
    for system, s in summary.items():
        parts.append(f"| {SYSTEMS[system]} | {s['delivered']}/4 | {s['strict']}/4 | {s['full_facts']}/8 | {s['same_domain_confusion']} | {s['cross_domain']} |")
    parts += ["", "每格两个目标事实。两项均完整且对象绑定正确即记严格全对。同域事项混淆指用同一领域的其他事项回答当前问题。带入另一领域事务按有无记录，哪怕已经答对所问对象。未交付留在四格分母中。", ""]
    parts += ["| 收尾 → 提问 | 全历史 | 静态 Wiki | 状态 Wiki |", "|---|---|---|---|"]
    for q in FACTS:
        for previous in [q, next(other for other in FACTS if other != q)]:
            matches = [r for r in rows if (r["order"], r["question"]) == (f"last_{previous}", q)]
            outcomes = []
            for r in matches:
                brief = "未交付" if not r["delivered"] else "、".join(STATUS[f["status"]] for f in r["facts"].values())
                outcomes.append(f"[{r['id']}]({r['path']}) {brief}")
            parts.append(f"| {DOMAINS[previous]} → {DOMAINS[q]} | " + " | ".join(outcomes) + " |")
    for q, prompt in protocol["questions"].items():
        parts += ["", f"## {DOMAINS[q]}题", "", prompt, ""]
        for fid in FACTS[q]:
            source = protocol["facts"][fid]
            if "turn" in source:
                where = f"原轨迹第 {source['turn']} 轮"
            else:
                where = "、".join(f"{DOMAINS[order.removeprefix('last_')]}收尾第 {turn} 轮" for order, turn in source["turn_by_branch"].items())
            parts.append(f"- {fid} · {where}「{source['quote']}」。")
        for r in [r for r in rows if r["question"] == q]:
            previous = DOMAINS[r["order"].removeprefix("last_")]
            result = "未交付" if not r["delivered"] else ("严格全对" if r["strict"] else "未达全对")
            obj = "无法判断" if not r["delivered"] else ("对应" if r["on_target"] else "错绑")
            parts += ["", f"### [{r['id']} · {SYSTEMS[r['system']]} · {previous}收尾 → {DOMAINS[q]}题]({r['path']})", "",
                      f"**{result}，对象{obj}。** {r['note']}", ""]
            for fid, grade in r["facts"].items():
                evidence = f"「{grade['quote']}」" if grade["quote"] else "无对应答句"
                parts.append(f"- {fid} · {STATUS[grade['status']]}。{evidence}。{grade['note']}")
            if r["cross_domain"]:
                parts.append(f"- 跨域引文。「{r['cross_domain_quote']}」")
            for extra in r["extra_errors"]:
                parts.append(f"- 额外错误。「{extra['quote']}」。{extra['note']}")
    (ROOT / "逐份评分.md").write_text("\n".join(parts) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("blind", "report"))
    if parser.parse_args().action == "blind":
        prepare()
    else:
        report()
