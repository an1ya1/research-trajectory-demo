"""Paired persona-driven memory experiment built on the Wiki state runner."""

import copy
import json
import os
import shutil
from pathlib import Path

from . import prompts
from .agent import WikiStateAgent, _ask, _required_string, live_model
from .baseline_runner import BaselineAgent
from .persona_fixture import (
    B, DAYS, EVENTS, PERSONA_PROFILE, PROBES, evidence_spans,
    scripted_agent_model, scripted_persona_model,
)
from .state_engine import StateEngine

CONDITIONS = ("full_history", "recent_history", "flat_notes", "wiki")
CONDITION_LABELS = {
    "full_history": "完整对话",
    "recent_history": "最近两条",
    "flat_notes": "普通便签",
    "wiki": "状态 Wiki",
}
PERSONA_PAYLOAD_KEYS = {
    "stage", "event_id", "timestamp", "record_kind", "persona", "source_text", "evidence_spans",
}


class PersonaSimulator:
    def __init__(self, model):
        self.model = model
        self.calls = []

    def speak(self, record):
        payload = {
            "stage": "persona", "event_id": record["event_id"], "timestamp": record["timestamp"],
            "record_kind": record["kind"], "persona": PERSONA_PROFILE,
            "source_text": record["user_msg"], "evidence_spans": evidence_spans(record),
        }
        self.calls.append(copy.deepcopy(payload))
        result = self.model(prompts.PERSONA, payload)
        if not isinstance(result, dict):
            raise ValueError("persona 需要返回 JSON 对象。")
        message = result.get("user_msg")
        if not isinstance(message, str) or not message.strip():
            raise ValueError("persona 输出缺少 user_msg。")
        message = message.strip()
        missing = [quote for quote in payload["evidence_spans"] if quote not in message]
        if missing:
            raise ValueError(f"persona 改写了必须保留的事实片段：{missing}")
        return message


def _flat_notes(snapshot):
    lines = []
    for domain in ("research", "work"):
        for item in snapshot[domain]["items"]:
            parts = [
                item["updated_at"], domain, item["title"], item["content"],
                f"状态：{item['status']}", item.get("status_reason", ""),
            ]
            if item.get("superseded_by"):
                parts.append(f"替代项：{item['superseded_by']}")
            checkpoint = item.get("checkpoint")
            if checkpoint:
                parts.extend((f"停在：{checkpoint['stopped_at']}", f"下一步：{checkpoint['next_action']}",
                              f"预计用时：{checkpoint['estimated_effort']}"))
            lines.append("；".join(part for part in parts if part))
    shared = snapshot["shared_resource"]
    for slot, record in shared["single_slots"].items():
        lines.append(f"{record['updated_at']}；共享资源；{slot}：{record['value']}")
    for records in shared["multi_slots"].values():
        for record in records:
            lines.append(f"{record['updated_at']}；共享资源；{record['description']}；状态：{record['status']}")
    return "\n".join(lines)


def _matches_required_groups(response, groups):
    return [list(group) for group in groups if not any(term in response for term in group)]


def _observation(probe, response, *, grounded=None):
    missing = _matches_required_groups(response["final_response"], probe["required_term_groups"])
    forbidden = [term for term in probe["forbidden_terms"] if term in response["final_response"]]
    return {
        "passed": not missing and not forbidden and grounded is not False,
        "missing_required_groups": missing,
        "forbidden_terms_found": forbidden,
        "grounded_in_required_wiki_ids": grounded,
    }


def _paired(condition, inputs, prefix, recent_window, notes):
    if condition in ("full_history", "recent_history"):
        expected = prefix if condition == "full_history" else prefix[-recent_window:]
        return len(inputs) == 1 and inputs[0].get("stage") == "baseline" and inputs[0].get("history") == expected
    if condition == "flat_notes":
        return (len(inputs) == 1 and inputs[0].get("stage") == "notes"
                and inputs[0].get("notes") == notes and "history" not in inputs[0])
    return bool(inputs) and all(
        call.get("stage") in ("audit", "answer") and "history" not in call and "notes" not in call
        for call in inputs
    )


def _passed_summary(records):
    passed = sum(bool(record["passed"]) for record in records)
    total = len(records)
    return {"passed": passed, "total": total, "rate": round(passed / total, 4) if total else None}


def _metrics(queries):
    metrics = {}
    for condition in CONDITIONS:
        rows = [(probe, probe["observations"][condition]) for probe in queries]
        recovery = [observation for probe, observation in rows if probe["category"] == "recovery"]
        premise = [observation for probe, observation in rows if probe["category"] == "premise"]
        contaminated = sum(bool(observation["forbidden_terms_found"]) for _, observation in rows)
        result = {
            "all_probes": _passed_summary([observation for _, observation in rows]),
            "recovery": _passed_summary(recovery),
            "premise_handling": _passed_summary(premise),
            "cross_domain_contamination": {
                "count": contaminated, "total": len(rows),
                "rate": round(contaminated / len(rows), 4) if rows else None,
            },
        }
        if condition == "wiki":
            result["wiki_grounding"] = _passed_summary([
                {"passed": observation["grounded_in_required_wiki_ids"]} for _, observation in rows
            ])
        metrics[condition] = result
    return metrics


def _comparison(report):
    lines = [
        "# Persona 驱动的工作/科研切换对照", "",
        f"运行模式 · {report['mode']} / {report['model']}", "", report["description"], "",
        "固定 3 天、12 次更新、8 次双向切换和 6 个只读探针。四组共用同一人物消息与查询版本。", "",
        "自动核查只判断预登记词组、禁用细节和 Wiki ID；在线回答仍需人工复核语义与建议质量。", "",
        "| 记忆条件 | 恢复探针 | 前提探针 | 跨域污染 | 全部探针 | Wiki 依据 |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for condition in CONDITIONS:
        metric = report["metrics"][condition]
        grounding = metric.get("wiki_grounding")
        grounding_text = f"{grounding['passed']}/{grounding['total']}" if grounding else "—"
        lines.append(
            f"| {CONDITION_LABELS[condition]} | {metric['recovery']['passed']}/{metric['recovery']['total']} "
            f"| {metric['premise_handling']['passed']}/{metric['premise_handling']['total']} "
            f"| {metric['cross_domain_contamination']['count']}/{metric['cross_domain_contamination']['total']} "
            f"| {metric['all_probes']['passed']}/{metric['all_probes']['total']} | {grounding_text} |"
        )
    for query in report["queries"]:
        lines.extend([
            "", f"## {query['event_id']} · {query['user_query']}", "",
            f"领域：{query['domain']}；类型：{query['category']}；Wiki 版本：{query['revision']}。", "",
        ])
        for condition in CONDITIONS:
            observation = query["observations"][condition]
            lines.extend([
                f"### {CONDITION_LABELS[condition]}", "", query["answers"][condition]["final_response"], "",
                f"- 自动核查：{'通过' if observation['passed'] else '未通过'}",
                f"- 缺失词组：{json.dumps(observation['missing_required_groups'], ensure_ascii=False)}",
                f"- 跨域细节：{json.dumps(observation['forbidden_terms_found'], ensure_ascii=False)}", "",
            ])
    counterfactual = report["counterfactual"]
    lines.extend([
        "## Wiki 反事实核查", "",
        "只把 Wiki 中的下一步改为核对访谈编号，其他条件不变。", "",
        counterfactual["response"]["final_response"], "",
        f"- 结果：{'观察到新下一步且引用正确条目' if counterfactual['passed'] else '需要复核'}", "",
        "## 结构核查", "",
    ])
    lines.extend(f"- [{'x' if check['passed'] else ' '}] {check['name']}" for check in report["checks"])
    return "\n".join(lines) + "\n"


def _run_counterfactual(directory, original_query, call, set_condition):
    counter_directory = directory / "counterfactual_wiki"
    shutil.copytree(directory / "wiki", counter_directory)
    engine = StateEngine(counter_directory)
    message = "计划有变：接下来只核对附录中的访谈编号，预计 5 分钟。"
    decision = {"reasoning": "反事实条件只改变当前恢复点。", "ops": [{
        "op": "REFINE_ITEM", "domain": "research", "target_id": B,
        "fields": {"checkpoint": {
            "stopped_at": "原定对比图工作已暂停。",
            "next_action": "只核对附录中的访谈编号。",
            "estimated_effort": "约 5 分钟",
        }, "evidence": message},
    }]}
    snapshot = engine.apply_turn(
        "2026-11-30T18:02:00+08:00", message, "",
        {"source": "counterfactual_wiki_edit"}, decision, engine.snapshot()["revision"],
        "counterfactual-wiki-edit",
    )
    set_condition("wiki")
    response = WikiStateAgent(engine, call).query(
        "2026-11-30T18:03:00+08:00", original_query["user_query"], "research",
    )
    set_condition(None)
    missing = _matches_required_groups(response["final_response"], (("访谈编号",), ("5 分钟", "5分钟")))
    grounded = B in response["selected_ids"]
    changed = response["final_response"] != original_query["answers"]["wiki"]["final_response"]
    return {
        "revision": snapshot["revision"], "response": response,
        "missing_required_groups": missing, "grounded_in_required_wiki_ids": grounded,
        "changed_from_original": changed,
        "passed": not missing and grounded and changed,
    }


def run_persona(output_dir, *, live=False, recent_window=2, persona_model=None, agent_model=None):
    """Run one event-constrained persona with four information-matched memory conditions."""
    if type(recent_window) is not int or recent_window < 1:
        raise ValueError("recent_window 必须是正整数。")
    directory = Path(output_dir)
    directory.mkdir(parents=True, exist_ok=True)
    if any(directory.iterdir()):
        raise ValueError("实验需要独立的空输出目录，请指定其他目录。")
    if live and not os.getenv("OPENAI_API_KEY", "").strip():
        raise ValueError("在线对照实验需要设置 OPENAI_API_KEY。")
    persona = PersonaSimulator(persona_model or (live_model if live else scripted_persona_model))
    reader_model = agent_model or (live_model if live else scripted_agent_model)
    engine = StateEngine(directory / "wiki")
    active_condition = None
    reader_inputs = {condition: [] for condition in CONDITIONS}

    def call(system, payload):
        if active_condition is not None:
            reader_inputs[active_condition].append(copy.deepcopy(payload))
        return reader_model(system, payload)

    def set_condition(condition):
        nonlocal active_condition
        active_condition = condition

    full_history = BaselineAgent(call)
    recent_history = BaselineAgent(call, history_limit=recent_window)
    wiki = WikiStateAgent(engine, call)
    report = {
        "mode": "live" if live else "scripted",
        "model": (os.getenv("OPENAI_MODEL") or "gpt-4o-mini") if live else "scripted-persona-and-agent",
        "description": (
            "人物与 agent 使用独立调用。正确 Wiki 由隐藏事件账本写入；四组只改变查询时可读记忆。"
            if live else
            "离线人物和 agent 均为确定性回包，只验证事件驱动、输入配对、领域隔离、Wiki 接地和指标计算；不构成模型效果证据。"
        ),
        "persona": {
            **PERSONA_PROFILE, "days": len(DAYS), "updates": len(EVENTS),
            "domain_switches": sum(record["domain_switch"]["occurred"] for record in EVENTS),
            "recent_window": recent_window, "conditions": list(CONDITIONS),
        },
        "turns": [], "queries": [],
    }
    prefix = []
    for position, record in enumerate(EVENTS, start=1):
        message = persona.speak(record)
        turn = {"timestamp": record["timestamp"], "user_msg": message, "assistant_msg": ""}
        snapshot = engine.apply_turn(
            turn["timestamp"], message, "",
            {"event_id": record["event_id"], "detected_domain": record["detected_domain"],
             "domain_switch": record["domain_switch"]},
            copy.deepcopy(record["decision"]), engine.snapshot()["revision"], record["event_id"],
        )
        full_history.write(**turn)
        recent_history.write(**turn)
        prefix.append(turn)
        report["turns"].append({
            "event_id": record["event_id"], **turn, "revision": snapshot["revision"],
            "detected_domain": record["detected_domain"], "domain_switch": record["domain_switch"],
            "decision": copy.deepcopy(record["decision"]),
        })
        for probe in PROBES:
            if probe["position"] != position:
                continue
            query_message = persona.speak(probe)
            reader_inputs = {condition: [] for condition in CONDITIONS}
            answers = {}
            set_condition("full_history")
            answers["full_history"] = full_history.query(probe["timestamp"], query_message, probe["domain"])
            set_condition("recent_history")
            answers["recent_history"] = recent_history.query(probe["timestamp"], query_message, probe["domain"])
            notes = _flat_notes(engine.snapshot())
            set_condition("flat_notes")
            notes_result = _ask(
                call, prompts.NOTES, "notes", timestamp=probe["timestamp"], user_query=query_message,
                domain=probe["domain"], notes=notes,
            )
            answers["flat_notes"] = {"final_response": _required_string(notes_result, "final_response")}
            set_condition("wiki")
            answers["wiki"] = wiki.query(probe["timestamp"], query_message, probe["domain"])
            set_condition(None)
            observations = {
                condition: _observation(
                    probe, answers[condition],
                    grounded=(set(probe["required_ids"]) <= set(answers["wiki"]["selected_ids"])
                              if condition == "wiki" else None),
                ) for condition in CONDITIONS
            }
            saved_inputs = copy.deepcopy(reader_inputs)
            pairing = {
                condition: _paired(condition, saved_inputs[condition], prefix, recent_window, notes)
                for condition in CONDITIONS
            }
            visible_wiki_input = json.dumps(saved_inputs["wiki"], ensure_ascii=False)
            report["queries"].append({
                "event_id": probe["event_id"], "timestamp": probe["timestamp"],
                "user_query": query_message, "domain": probe["domain"], "category": probe["category"],
                "revision": snapshot["revision"], "answers": answers, "observations": observations,
                "reader_inputs": saved_inputs, "paired_inputs": pairing,
                "wiki_read_isolated": all(term not in visible_wiki_input for term in probe["forbidden_terms"]),
                "expectations": {
                    "required_ids": probe["required_ids"],
                    "required_term_groups": [list(group) for group in probe["required_term_groups"]],
                    "forbidden_terms": list(probe["forbidden_terms"]),
                },
            })
    report["metrics"] = _metrics(report["queries"])
    reader_inputs = {condition: [] for condition in CONDITIONS}
    report["counterfactual"] = _run_counterfactual(
        directory, report["queries"][-1], call, set_condition,
    )
    report["counterfactual"]["reader_inputs"] = copy.deepcopy(reader_inputs["wiki"])
    report["checks"] = [
        {"name": "人物模拟仅接收当前事件与必须保留的事实片段",
         "passed": len(persona.calls) == len(EVENTS) + len(PROBES)
         and all(set(call) == PERSONA_PAYLOAD_KEYS for call in persona.calls)},
        {"name": "剧本包含三天和八次双向切换",
         "passed": report["persona"]["domain_switches"] == 8 and len(DAYS) == 3},
        {"name": "四种条件使用正确且配对的输入",
         "passed": all(all(query["paired_inputs"].values()) for query in report["queries"])},
        {"name": "Wiki 查询未读到另一领域的具体细节",
         "passed": all(query["wiki_read_isolated"] for query in report["queries"])},
        {"name": "Wiki 回答引用探针所需条目",
         "passed": all(query["observations"]["wiki"]["grounded_in_required_wiki_ids"]
                       for query in report["queries"])},
        {"name": "修改 Wiki 恢复点能改变后续回答",
         "passed": report["counterfactual"]["passed"]},
    ]
    (directory / "comparison.md").write_text(_comparison(report), encoding="utf-8")
    (directory / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    return report
