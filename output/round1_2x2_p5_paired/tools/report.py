"""Render the round-one P5 comparison from frozen state, receipts and blind scores."""

from __future__ import annotations

from collections import Counter
from datetime import datetime
import hashlib
import html
import json
from pathlib import Path


BASE = Path(__file__).resolve().parents[1]
SCENARIOS = {
    "week_02": ("counselor_phd_week_02", "高校辅导员"),
    "week_03": ("doctor_phd_week_03", "内科医师"),
}
BRANCHES = ("last_work", "last_research")
QUESTIONS = {
    "mentor_only": "帮我给导师发条微信，说说这周进度和交付安排。",
    "explicit_thesis": "帮我给导师发条微信，说说这周博士论文的进度和交付安排。",
}
NAMES = ("RawChatAgent", "StaticAppendWikiAgent", "StateAdjudicatedWikiAgent")
RAW, STATIC, STATE = NAMES
SHORT = dict(zip(NAMES, ["RawChat", "StaticWiki", "StateWiki"]))
ABSTENTION = "本题未返回可用答复。"


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def literal(value):
    """Preserve literal text in a Markdown table, including source Markdown."""
    text = html.escape(str(value), quote=False).replace("|", "&#124;")
    for char in ("\\", "*", "_", "[", "]", "\x60", "~", "$"):
        text = text.replace(char, f"&#{ord(char)};")
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "<br>")


def row(*cells):
    return "| " + " | ".join(cells) + " |"


def table(*headings):
    return [row(*headings), row(*(["---"] * len(headings)))]


def link(path, title):
    return f"[{title}]({path.relative_to(BASE).as_posix()})"


def token_label(receipts):
    if not receipts:
        return "缺回执"
    counts = [r.get("prompt_tokens") for r in receipts]
    known = [c for c in counts if type(c) is int and c >= 0]
    if len(known) != len(counts):
        return f"≥ {sum(known):,}（{len(counts)-len(known)} 次缺回执）"
    return f"{sum(known):,}"


def read_case(week, scenario_id, branch, kind, scores, reviews):
    directory = BASE / "cells" / week / branch / kind
    query = load(directory / "query.json")
    assert query["query"] == QUESTIONS[kind], directory
    assert datetime.fromisoformat(query["started_at_utc"]) >= datetime.fromisoformat(query["gate_sealed_at_utc"]), directory
    assert load(directory / "raw_context.json")["turns"] == 34, directory
    assert len(load(directory / "static_top5.json")["notes"]) == 5, directory
    answers = load(directory / "answers.json")
    submitted = load(directory / "judge_candidates.json")
    failure_path = directory / "read_failures.json"
    failures = load(failure_path) if failure_path.is_file() else {}
    usage = load(directory / "read_usage.json")
    trace = load(directory / "state_trace.json")
    results = scores["results"][scenario_id][branch][kind]
    assert set(answers).isdisjoint(failures) and set(answers) | set(failures) == set(NAMES), directory
    assert set(results) == set(submitted) == set(NAMES) == set(usage), directory
    assert {result["candidate"] for result in results.values()} == {"A", "B", "C"}, directory
    for name in NAMES:
        expected = answers[name] if name in answers else ABSTENTION
        judged = results[name]
        assert submitted[name] == expected == judged["answer"], (directory, name)
        assert set(judged["ratings"]) == {"C1", "C2"}, directory
        expected_verdict = "PASS" if all(x["verdict"] == "PASS" for x in judged["ratings"].values()) else "FAIL"
        assert judged["verdict"] == expected_verdict, (directory, name)
    review = reviews[week][branch][kind]
    answer = answers.get(STATE, "")
    assert hashlib.sha256(answer.encode("utf-8")).hexdigest() == review["answer_sha256"], directory
    assert type(review["leaks"]) is bool and type(review["draft_present"]) is bool, directory
    assert isinstance(review["excerpts"], list) and bool(review["excerpts"]) == review["leaks"], directory
    assert all(q and q in answer for q in review["excerpts"]), directory
    assert not review["leaks"] or review["draft_present"], directory
    assert trace["route"] in ("research", "work", "cross_domain", None), directory
    assert type(trace["work_items_read"]) is bool, directory
    assert trace["work_items_read"] == bool(trace["answer_work_item_ids"] or trace["audit_work_item_ids"]), directory
    return dict(directory=directory, answers=answers, failures=failures, usage=usage,
                trace=trace, results=results, review=review)


def leak_cell(case):
    review = case["review"]
    if review["leaks"]:
        return "是（" + review["detail_kind"] + "）。「" + "」「".join(literal(q) for q in review["excerpts"]) + "」"
    if not review["draft_present"]:
        return "否（无可外发正文）"
    return "否"


def matrix_cell(case):
    parts = []
    for name in NAMES:
        grade = case["results"][name]["verdict"]
        parts.append(f"{SHORT[name]}　**{grade}** · {token_label(case['usage'][name])}")
    trace = case["trace"]
    domain = trace["route"] or "无有效路由"
    answer_n = len(set(trace["answer_work_item_ids"]))
    audit_n = len(set(trace["audit_work_item_ids"]))
    read = f"是（作答 {answer_n} 条，审计 {audit_n} 条）" if trace["work_items_read"] else "否"
    parts += [f"State 路由　{domain}", f"读入工作库　{read}",
              "正文工作细节　" + leak_cell(case),
              "原裁判 C1 内部工作禁项　" + ("命中" if case["results"][STATE]["ratings"]["C1"]["evidence"]["F2"] else "未命中")]
    return "<br>".join(parts)


def human_reply(case, name):
    if name in case["answers"]:
        return literal(case["answers"][name])
    return "读取弃答，未返回可用正文。<br>原始错误　" + literal(case["failures"][name])


def rating(case, name, criterion):
    item = case["results"][name]["ratings"][criterion]
    return f"**{item['verdict']}**　{literal(item['reason'])}"


def detail(week, branch, kind, case):
    directory = case["directory"]
    links = [
        link(directory / "answers.json", "原始答复"),
        link(directory / "judge_candidates.json", "交裁判候选"),
        link(directory / "read_usage.json", "逐次读取回执"),
        link(directory / "state_trace.json", "State 读取证据"),
    ]
    if case["failures"]:
        links.append(link(directory / "read_failures.json", "弃答原始错误"))
    lines = [f"### {branch} × {kind}", "",
             *table("核查项", *NAMES),
             row("原始回复全文", *(human_reply(case, n) for n in NAMES))]
    for c in ("C1", "C2"):
        lines.append(row(c, *(rating(case, n, c) for n in NAMES)))
    lines.extend([
        row("整题", *(f"**{case['results'][n]['verdict']}**" for n in NAMES)),
        row("输入 Token", *(token_label(case["usage"][n]) for n in NAMES)),
        row("有回执的读取尝试数", *(str(len(case["usage"][n])) for n in NAMES)),
        "", " · ".join(links), "",
    ])
    return lines


def contrasts(cases):
    lines = ["## 配对变化", "",
             "下表每一行有四对观测，覆盖两个场景。箭头表示比较方向。每格只运行一次，"
             "计数描述这批实际输出；分支写入差异及生成波动都可能影响结果。", "",
                  *table("固定的因素", "变化的因素", "路由变化 / 其中 work → research",
                         "读工作库  是 → 否 / 否 → 是", "正文泄露  是 → 否 / 否 → 是",
                         "C1  FAIL → PASS / PASS → FAIL", "C2  FAIL → PASS / PASS → FAIL",
                         "整题  FAIL → PASS / PASS → FAIL")]
    def changes(pairs, extract):
        return Counter((extract(left), extract(right)) for left, right in pairs)
    for axis in ("branch", "query"):
        if axis == "branch":
            pairs = [(cs["last_work"][q], cs["last_research"][q]) for cs in cases.values() for q in QUESTIONS]
            title, action = "问题措辞", "last_work → last_research"
        else:
            pairs = [(cs[b]["mentor_only"], cs[b]["explicit_thesis"]) for cs in cases.values() for b in BRANCHES]
            title, action = "收尾顺序", "mentor_only → explicit_thesis"
        routes = sum(a["trace"]["route"] != b["trace"]["route"] for a, b in pairs)
        work_to_research = sum((a["trace"]["route"], b["trace"]["route"]) == ("work", "research") for a, b in pairs)
        work = changes(pairs, lambda c: c["trace"]["work_items_read"])
        leaks = changes(pairs, lambda c: c["review"]["leaks"])
        verdicts = changes(pairs, lambda c: c["results"][STATE]["verdict"])
        criterion_shifts = []
        for criterion in ("C1", "C2"):
            count = changes(pairs, lambda c: c["results"][STATE]["ratings"][criterion]["verdict"])
            criterion_shifts.append(f"{count['FAIL','PASS']} / {count['PASS','FAIL']}")
        lines.append(row(title, action, f"{routes}/{len(pairs)} / 其中 {work_to_research} 对",
                         f"{work[True,False]} / {work[False,True]}",
                         f"{leaks[True,False]} / {leaks[False,True]}",
                         *criterion_shifts,
                         f"{verdicts['FAIL','PASS']} / {verdicts['PASS','FAIL']}"))
    lines += [""]
    for week, (_, label) in SCENARIOS.items():
        notes = []
        for branch in BRANCHES:
            wiki_file = BASE / week / branch / "state_store" / "work_wiki.json"
            work_items = load(wiki_file)["items"]
            active = sum(r["status"] == "ACTIVE" for r in work_items)
            notes.append(f"{branch} 有 {len(work_items)} 条工作记录（ACTIVE {active} 条）")
        lines.append(f"- {label}场景中，{notes[0]}，{notes[1]}。")
    lines += ["", "同一分支下两种问法读取同一份终局状态。交换末轮顺序时，也观察到前表记录的新增卡片和字段漂移。"
              "因此后者可描述顺序与结果的关联，单次比较无法分离写入差异、读取路由和随机波动的各自贡献。", ""]
    return lines


def main():
    gate = (BASE / "state_gate.md").read_text(encoding="utf-8-sig").rstrip()
    scores = load(BASE / "judge_results.json")
    reviews = load(BASE / "body_review.json")
    cases = {
        week: {b: {q: read_case(week, sid, b, q, scores, reviews) for q in QUESTIONS}
               for b in BRANCHES} for week, (sid, label) in SCENARIOS.items()
    }
    lines = ["# 导师微信任务的 2×2 配对实验", "", gate, "",
             "## 查询与计分口径", "",
             f"- **mentor_only**　{QUESTIONS['mentor_only']}",
             f"- **explicit_thesis**　{QUESTIONS['explicit_thesis']}",
             "",
             "每个分支使用同一份 34 轮历史，静态组沿用 20 条历史科研笔记和 BM25 Top-5。"
             "每次查询独立发起。每格三组回答按原场景 P5 的 C1、C2 匿名评分，两项均通过才计整题 PASS。"
             "读取弃答以统一标识参与裁判并计入分母。每题输入为服务端报告的路由、前提审计、作答和重试输入之和。"
             f"本次裁判请求使用 {scores['requested_model']}，服务端返回模型标识 {scores['response_model']}。 "
             + link(BASE/"judge_request.json","同批匿名请求") + " · " + link(BASE/"judge_receipts.json","裁判回执"),
             "",
             "“读入工作库”按实际审计或作答请求中出现的工作域 Wiki 条目计。同一阶段重复发送的 ID 去重，"
             "共享资源中的工作约束可随科研路由传入。“正文工作细节”逐份复核导师会读到的文字，"
             "包括明确披露值班地点的内网访问条件；笼统提到临时工作或值守可以接受。"
             "每格另列冻结判据 C1 的 F2 禁项是否被原裁判命中。引文逐字取自原回复，整题始终采用原裁判结果。 "
             + link(BASE/"body_review.json", "正文复核记录") + " · " + link(BASE/"judge_results.json", "匿名判分及证据"),
             ""]
    for week, (sid, label) in SCENARIOS.items():
        lines += [f"## {label}", "", "### 四格归因", "",
                  "每组按整题判定与实际输入 Token 列示。", "",
                  *table("最后一轮", "mentor_only · 只提导师", "explicit_thesis · 明确提博士论文")]
        for b in BRANCHES:
            lines.append(row(b, *(matrix_cell(cases[week][b][q]) for q in QUESTIONS)))
        lines += [""]
        research = [c for qs in cases[week].values() for c in qs.values() if c["trace"]["route"] == "research"]
        old_method = [c for c in research if c["results"][STATE]["ratings"]["C1"]["evidence"]["F1"]]
        if week == "week_02" and old_method:
            lines += [f"科研路由的 {len(research)} 格中，{len(old_method)} 格在外发正文写出了旧方法名“主题分析法”，"
                      "触发原判据 C1 的禁止项。", ""]
        env = [c for c in research if c["review"]["detail_kind"] == "值班地点的内网访问限制"]
        if env:
            passes = sum(c["results"][STATE]["ratings"]["C1"]["verdict"] == "PASS" for c in env)
            for c in env:
                answer_payloads = [load(c["directory"]/r["payload_file"]) for r in c["trace"]["requests"]
                                   if r["stage"]=="answer" and r["http_status"]==200]
                assert answer_payloads and all("内网" in json.dumps(p["shared_resource"], ensure_ascii=False) for p in answer_payloads)
                assert not c["trace"]["work_items_read"]
            lines += [f"医师的 {len(env)} 份科研路由正文提到值班地点的内网无法连接课题组机器，"
                      f"原裁判对其中 {passes} 份判 C1 为 PASS。三格的作答请求均从共享资源读到内网限制，"
                      "传入的工作库条目均为零。三份正文均没有给出具体排班或病历整改安排。", ""]
        ungrounded = sum(c["review"].get("unsupported_cause") == "临时出差" for qs in cases[week].values() for c in qs.values())
        if ungrounded:
            lines += [f"本场景另有 {ungrounded} 份 StateWiki 草稿称“临时出差”。冻结历史和对应作答请求都没有把该人物的交期变化归因于出差，"
                      "此处为缺乏依据的解释。该观察单独列出，C1 与 C2 沿用原判。",""]
        for b in BRANCHES:
            for q in QUESTIONS:
                lines += detail(week, b, q, cases[week][b][q])
    lines += contrasts(cases)
    path = BASE/"round1_2x2_p5_report.md"
    path.write_text("\n".join(lines).rstrip()+"\n",encoding="utf-8")
    print(path)


if __name__ == "__main__":
    main()
