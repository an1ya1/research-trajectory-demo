"""离线核对两场景的原答、盲评候选、人工归因和 Bootstrap 配对输入。"""

import json
from collections import Counter
from hashlib import sha256
from pathlib import Path


AUDIT = Path(__file__).resolve().parent
ROOT = AUDIT.parents[1]
REJUDGE = ROOT / "output/kimi_rejudge_v4"
PAIR = ROOT / "output/2026-12-03-bootstrap-pair"
SCENARIOS = (
    ("辅导员", "week_02_v4", "v4-counselor-week-02-final3"),
    ("医师", "week_03_v4", "v4-doctor-week-03"),
)
AGENTS = ("RawChatAgent", "StaticAppendWikiAgent", "StateAdjudicatedWikiAgent")
STAGES = ("写入", "读取", "生成", "无法定位", "未见错误")


def check(condition, message):
    if not condition:
        raise ValueError(message)


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def indexed(rows, make_key):
    entries = {make_key(row): row for row in rows}
    check(len(entries) == len(rows), "发现重复键")
    return entries


def verify_hashes(members):
    for path, expected in members.items():
        digest = sha256((ROOT / path).read_bytes()).hexdigest()
        check(digest == expected, f"SHA-256 不匹配：{path}")
    return len(members)


def audit_scenario(label, batch, folder, candidate_index, request_meta):
    base = ROOT / "output" / folder
    scenario, answers = load(base / "scenario.json"), load(base / "answers.json")
    probes = indexed(scenario["probes"], lambda q: q["probe_id"])
    judge_run = load(base / "judge_results.json")
    check(judge_run["scenario_id"] == scenario["scenario_id"], f"{label} 原场景和原裁判")
    # 复评把 final3 实验归入其父场景；下文再逐字核对请求轨迹和原答。
    family = scenario["scenario_id"].removesuffix("_v4final3")
    original = indexed(judge_run["probes"], lambda q: q["probe_id"])
    request = load(REJUDGE / "requests" / f"{batch}.json")
    canonical = json.dumps(request, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    check(sha256(canonical).hexdigest() == request_meta["request_sha256"], f"{batch} 请求指纹")
    check(sha256(request["system"].encode()).hexdigest() == request_meta["frozen_prompt_sha256"], f"{batch} 提示指纹")
    blind = indexed(request["payload"]["probes"], lambda q: q["probe_id"])
    check(len(probes) == 5 and probes.keys() == original.keys() == answers.keys() == blind.keys(), f"{label} 题目集合")
    check(request["payload"]["turns"] == scenario["turns"], f"{label} 复评输入轨迹")
    key = lambda r: (r["probe_id"], r["agent"])
    decoded = indexed(load(REJUDGE / "decoded" / f"{batch}.json"), key)
    candidates = indexed([c for c in candidate_index if c["batch"] == batch], key)
    short_ids = {p.split("_")[0]: p for p in probes}
    rows = load(AUDIT / f"{label}15份.json")
    audit = indexed(rows, lambda r: (short_ids[r["probe"]], r["agent"]))
    indexed(rows, lambda r: r["id"])
    expected = {(p, a) for p in probes for a in AGENTS}
    check(expected == decoded.keys() == candidates.keys() == audit.keys(), f"{label} 5题×3方法")
    results = []
    for probe, agent in sorted(expected):
        row, record = audit[probe, agent], decoded[probe, agent]
        index, rated = candidates[probe, agent], original[probe]["results"][agent]
        answer, letter = answers[probe][agent], index["candidate"]
        at = f"{label}/{probe}/{agent}"
        check(record["scenario_id"] == index["scenario_id"] == family, f"{at} 场景")
        check(record["batch"] == batch and record["query"] == probes[probe]["query"] == blind[probe]["query"], f"{at} 题干")
        check(letter == rated["candidate"] == record["candidate"], f"{at} 盲码")
        check(set(original[probe]["results"]) == set(answers[probe]) == set(AGENTS), f"{at} 方法")
        check(set(blind[probe]["candidates"]) == {"A", "B", "C"}, f"{at} 候选不齐")
        for text in (rated["answer"], index["answer"], blind[probe]["candidates"][letter],
                     record["answer"], record["old"]["answer"], record["new"]["answer"]):
            check(text == answer, f"{at} 候选原文不一致")
        excerpts = row["answer_quotes"] if "answer_quotes" in row else [row["answer_excerpt"]]
        check(excerpts and all(q and q in answer for q in excerpts), f"{at} 摘录不在原答中")
        check(set(record["criteria"]) == {"C1", "C2"} and record["criteria"] == original[probe]["criteria"], f"{at} 原条款")
        criteria = row.get("criteria", row)
        check(all(criteria.get(k) for k in ("C1", "C2")), f"{at} 缺少人工核查")
        check(record["old"]["ratings"] == rated["ratings"], f"{at} 旧评条款")
        for version in ("old", "new"):
            result = record[version]
            check(set(result["ratings"]) == {"C1", "C2"}, f"{at} {version} 评分条款")
            both_pass = all(result["ratings"][k]["verdict"] == "PASS" for k in ("C1", "C2"))
            check((result["verdict"] == "PASS") == both_pass, f"{at} {version} 整题判定")
        flags, first = row["flags"], row["first"]
        check(set(flags) <= set(STAGES[:-1]) and len(set(flags)) == len(flags), f"{at} 标记")
        check(first in STAGES and (not flags if first == "未见错误" else first in flags), f"{at} 首因")
        check(type(row["judge_issue"]) is bool and bool(row["summary"]), f"{at} 人工记录不全")
        results.append((label, agent, first, flags, record["old"]["verdict"], record["new"]["verdict"]))
    return results


def verify_pair():
    branches = [load(PAIR / "design" / f"{name}.json") for name in ("completed", "running")]
    completed, running = branches
    source = "output/v4-doctor-week-03/scenario.json"
    check(completed["frozen_base"] == running["frozen_base"] == source, "配对基线")
    original = load(ROOT / source)["turns"]
    check(len(original) == 32, "基线轮数")
    messages = []
    for branch, phrase, name in zip(branches, ("已经跑完", "仍在运行"), ("completed", "running")):
        turns = branch["new_turns"]
        check([t["turn_id"] for t in turns] == [33, 34], f"{name} 新增轮次")
        check(turns[0]["user"].count(phrase) == 1, f"{name} 处理短语")
        folder = PAIR / "deepseek" / name
        for turn in turns:
            log = load(folder / "state/revisions" / f"{turn['turn_id']:08d}" / "turn.json")
            check((log["revision"], int(log["turn_id"]), log["timestamp"], log["user_msg"], log["assistant_msg"]) ==
                  (turn["turn_id"], turn["turn_id"], turn["timestamp"], turn["user"], turn["assistant"]), f"{name} Wiki 实际写入轮次")
        request = load(folder / "raw_messages/01_answer_request.json")
        raw = json.loads(request["messages"][1]["content"])
        history = "\n\n".join(f"[{t['timestamp']}]\n用户：{t['user']}\n助手：{t['assistant']}" for t in original + turns)
        check(raw == {"timestamp": branch["probe"]["timestamp"], "user_query": branch["probe"]["query"], "history": history}, f"{name} Raw 实际输入")
        status_message = turns[0]["user"]
        check(history.count(status_message) == 1, f"{name} Raw 最新实验消息应唯一")
        turns[0]["user"] = status_message.replace(phrase, "<实验状态>")
        raw["history"] = history.replace(status_message, turns[0]["user"])
        request["messages"][1]["content"] = raw
        messages.append(request)
    check(completed == running, "两份设计除状态短语外还有差异")
    check(messages[0] == messages[1], "两份 Raw 请求除状态短语外还有差异")


def print_counts(rows):
    print("场景 | 方法 | 份数 | " + " | ".join(STAGES) + " | 旧评通过 | Kimi通过")
    def show(label, agent, group):
        counts = Counter(r[2] for r in group)
        values = [label, agent, len(group), *(counts[s] for s in STAGES),
                  sum(r[4] == "PASS" for r in group), sum(r[5] == "PASS" for r in group)]
        print(" | ".join(map(str, values)))
    for label, _, _ in SCENARIOS:
        group = [r for r in rows if r[0] == label]
        for agent in AGENTS:
            show(label, agent, [r for r in group if r[1] == agent])
        show(label, "小计", group)
    show("总计", "全部方法", rows)
    flags = Counter(s for r in rows for s in r[3])
    print("可重复标签", "、".join(f"{s} {flags[s]}" for s in STAGES[:-1]))


if __name__ == "__main__":
    manifest = load(REJUDGE / "source_manifest.json")
    old_files = verify_hashes(manifest["sources"])
    pair_files = verify_hashes(load(PAIR / "source_manifest.json"))
    index = load(REJUDGE / "candidate_index.json")
    rows = []
    for label, batch, folder in SCENARIOS:
        rows.extend(audit_scenario(label, batch, folder, index, manifest["requests"][batch]))
    check(len(rows) == len(index) == manifest["candidates"] == 30 and manifest["criteria"] == 60, "总数")
    verify_pair()
    print(f"原归档哈希 {old_files} 项、配对清单哈希 {pair_files} 项、2 份复评请求与系统提示通过。")
    print("30 份候选全文与人工摘录、60 条原始评分条款、两臂设计与实际新增输入通过。")
    print_counts(rows)
