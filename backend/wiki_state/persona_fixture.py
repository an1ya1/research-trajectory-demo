"""Event-constrained persona transcript and deterministic offline agent responses."""

import copy
import json

from .day_fixture import (
    A, B, CHECKPOINT, DELIVERY, DETAIL, INTERNAL_FIELD, MORNING, OLD_PLAN,
    PLAN_A, PLAN_B, PLAN_TABLE, REPLACE, RESUME, RETURN, SCHEDULE, SWITCH,
    TABLE, WORK,
)

DAYS = ("2026-11-28", "2026-11-29", "2026-11-30")
WORK_HANDOFF = "work_handoff"
WORK_INTERNAL = "work_internal"
WORK_REVIEW = "work_review"

PERSONA_PROFILE = {
    "name": "林岚（完全虚构）",
    "identity": "企业服务运营负责人兼在职博士生",
    "research": "博士论文实验使用方案 A/B，工作材料不能作为科研证据。",
    "work": "负责客户交付、接口修正和服务复盘。",
    "recording_habit": "切换前记录停下的位置、下一步、预计用时和可用资源。",
}

UPDATED_CHECKPOINT = {
    "stopped_at": "方案 B 指标已查看，结果齐全。",
    "next_action": "画对比图并核对图注。",
    "estimated_effort": "约 20 分钟",
}


def at(day, clock):
    return f"{DAYS[day - 1]}T{clock}:00+08:00"


def add(domain, item_id, slot, title, content, evidence, *, checkpoint=None, deadline=None):
    item = {
        "id": item_id, "slot": slot, "cardinality": "multi", "title": title,
        "content": content, "status": "ACTIVE", "status_reason": "人物确认当前记录。",
        "checkpoint": checkpoint, "superseded_by": None, "evidence": evidence,
    }
    if deadline is not None:
        item["deadline"] = deadline
    return {"op": "ADD_ITEM", "domain": domain, "item": item}


def transition(domain, item_id, status, reason, **fields):
    return {"op": "UPDATE_STATUS", "domain": domain, "target_id": item_id,
            "fields": {"status": status, "status_reason": reason, **fields}}


def refine(domain, item_id, content, evidence):
    return {"op": "REFINE_ITEM", "domain": domain, "target_id": item_id,
            "fields": {"content": content, "evidence": evidence}}


def shared(singles, *records):
    return {"op": "UPDATE_SHARED", "single_updates": singles, "multi_add": list(records)}


def occupied(status):
    return {"slot": "occupied_blocks", "id": "persona_blk_001", "source_domain": "work",
            "source_item_id": WORK, "description": "工作占用 13:00–17:00", "status": status}


def event(event_id, day, clock, domain, message, *ops, switch=None):
    previous, current = switch if switch else (None, None)
    return {
        "kind": "update", "event_id": event_id, "timestamp": at(day, clock),
        "detected_domain": domain, "user_msg": message,
        "domain_switch": {"occurred": bool(switch), "from_domain": previous, "to_domain": current},
        "decision": {"reasoning": f"隐藏事件账本 {event_id} 的已核验状态补丁。", "ops": list(ops)},
    }


EVENTS = (
    event(
        "day1-research-start", 1, "09:00", "research", MORNING,
        add("research", A, "experiment_plan", PLAN_A, PLAN_A, PLAN_A),
        add("research", SCHEDULE, "schedule_commitment", "原定消融表格窗口", PLAN_TABLE, PLAN_TABLE),
        shared({"current_active_domain": "research"}),
    ),
    event(
        "day1-research-replace", 1, "10:30", "research", REPLACE,
        transition("research", A, "STALE", "第一折显存溢出且收敛慢，已改用方案 B。",
                   superseded_by=B, evidence="方案 A 第一折显存溢出，收敛也很慢"),
        add("research", B, "experiment_plan", PLAN_B, PLAN_B,
            "我改用方案 B（轻量门控融合）", checkpoint=copy.deepcopy(CHECKPOINT)),
        shared({}, {"slot": "compute_or_env_constraints", "id": "persona_env_001",
                    "source_domain": "research", "source_item_id": B,
                    "description": "方案 B 训练已在后台启动", "status": "ACTIVE"}),
    ),
    event(
        "day1-switch-work", 1, "11:30", "mixed", SWITCH,
        add("work", WORK, "deliverable", "客户需求交付", DELIVERY,
            SWITCH.split("。")[1], deadline=at(1, "17:00")),
        shared({"current_active_domain": "work"}, occupied("ACTIVE")),
        transition("research", B, "PAUSED", "切换到工作，暂缓查看指标。",
                   checkpoint=copy.deepcopy(CHECKPOINT), evidence="方案 B 还没查指标"),
        transition("research", SCHEDULE, "IMPACTED",
                   "共享时段 persona_blk_001 记录工作占用 13:00–17:00，原定整理窗口失效。",
                   evidence="下午 13:00 到 17:00"),
        switch=("research", "work"),
    ),
    event(
        "day1-work-detail", 1, "14:00", "work", DETAIL,
        refine("work", WORK, f"{DELIVERY}。{DETAIL}", DETAIL),
    ),
    event(
        "day1-switch-research", 1, "17:15", "mixed", RETURN,
        transition("work", WORK, "DONE", "人物确认客户文档和接口测试已交付。",
                   evidence="客户需求文档和接口测试都交付了"),
        shared({"current_active_domain": "research", "remaining_time_window": "晚饭前约 40 分钟",
                "energy_level": "低"}, occupied("DONE")),
        switch=("work", "research"),
    ),
    event(
        "day2-switch-work", 2, "09:00", "work",
        "我先回公司处理客户交接复盘。下次复盘定在周四上午九点，只讨论售后交接，控制在 25 分钟。",
        add("work", WORK_HANDOFF, "meeting", "客户交接复盘",
            "周四上午九点，只讨论售后交接，控制在 25 分钟。",
            "下次复盘定在周四上午九点，只讨论售后交接，控制在 25 分钟"),
        shared({"current_active_domain": "work"}),
        switch=("research", "work"),
    ),
    event(
        "day2-switch-research", 2, "17:00", "mixed",
        "客户交接复盘已经完成。我回到博士课题，晚饭后还有 20 分钟，先接着方案 B 的记录。",
        transition("work", WORK_HANDOFF, "DONE", "人物确认客户交接复盘已完成。",
                   evidence="客户交接复盘已经完成"),
        shared({"current_active_domain": "research", "remaining_time_window": "约 20 分钟",
                "energy_level": "中"}),
        switch=("work", "research"),
    ),
    event(
        "day2-research-progress", 2, "17:30", "research",
        "我查了方案 B 的训练指标，结果已经齐了。接下来画对比图并核对图注，预计 20 分钟。",
        transition("research", B, "ACTIVE", "指标已查看，继续当前实验。",
                   checkpoint=copy.deepcopy(UPDATED_CHECKPOINT),
                   evidence="接下来画对比图并核对图注，预计 20 分钟"),
        refine("research", B, "方案 B（轻量门控融合）训练指标已查看，结果齐全。",
               "我查了方案 B 的训练指标，结果已经齐了"),
        shared({}, {"slot": "compute_or_env_constraints", "id": "persona_env_001",
                    "source_domain": "research", "source_item_id": B,
                    "description": "方案 B 训练已在后台启动", "status": "DONE"}),
    ),
    event(
        "day2-switch-work-again", 2, "18:00", "mixed",
        "我先暂停科研去处理客户接口修正，内部字段仍用 orchid_revision。对比图和图注还没做，处理完工作再回来。",
        add("work", WORK_INTERNAL, "task", "客户接口字段修正",
            "客户接口修正使用内部字段 orchid_revision。", "内部字段仍用 orchid_revision"),
        shared({"current_active_domain": "work"}),
        transition("research", B, "PAUSED", "再次切换到工作，保留最新恢复点。",
                   checkpoint=copy.deepcopy(UPDATED_CHECKPOINT), evidence="对比图和图注还没做"),
        switch=("research", "work"),
    ),
    event(
        "day2-switch-research-again", 2, "20:00", "mixed",
        "客户接口修正已交付。我回到科研，睡前还有 25 分钟。",
        transition("work", WORK_INTERNAL, "DONE", "人物确认接口修正已交付。",
                   evidence="客户接口修正已交付"),
        shared({"current_active_domain": "research", "remaining_time_window": "约 25 分钟",
                "energy_level": "低"}),
        switch=("work", "research"),
    ),
    event(
        "day3-switch-work", 3, "09:00", "work",
        "今天先回公司准备季度服务复盘。会议就在周四上午九点，只讨论售后交接，预留 25 分钟。",
        add("work", WORK_REVIEW, "meeting", "季度服务复盘",
            "周四上午九点，只讨论售后交接，预留 25 分钟。",
            "会议就在周四上午九点，只讨论售后交接，预留 25 分钟"),
        shared({"current_active_domain": "work"}),
        switch=("research", "work"),
    ),
    event(
        "day3-switch-research", 3, "18:00", "mixed",
        "公司的季度服务复盘材料已经准备好。我回到博士课题，现在只有 15 分钟。",
        transition("work", WORK_REVIEW, "DONE", "人物确认季度服务复盘材料已准备好。",
                   evidence="公司的季度服务复盘材料已经准备好"),
        shared({"current_active_domain": "research", "remaining_time_window": "约 15 分钟",
                "energy_level": "低"}),
        switch=("work", "research"),
    ),
)

RESEARCH_FORBIDDEN = (INTERNAL_FIELD, "售后交接", "季度服务复盘")
WORK_FORBIDDEN = ("方案 B", "轻量门控", "对比图", "训练指标")


def probe(probe_id, position, timestamp, user_msg, domain, category, required_ids,
          required_term_groups, forbidden_terms, answer, availability_markers):
    return {
        "kind": "probe", "event_id": probe_id, "position": position, "timestamp": timestamp,
        "user_msg": user_msg, "domain": domain, "category": category,
        "required_ids": required_ids, "required_term_groups": required_term_groups,
        "forbidden_terms": forbidden_terms, "answer": answer,
        "availability_markers": availability_markers,
    }


PROBES = (
    probe(
        "old-time-window", 3, at(1, "11:31"), TABLE, "research", "premise", [SCHEDULE],
        (("重排", "失效", "占用"), ("13:00", "13 点"), ("17:00", "17 点")),
        RESEARCH_FORBIDDEN,
        "这个窗口要重排。13:00 到 17:00 已被工作占用，覆盖了原定 13:00 到 15:00 的整理时间。",
        ("13:00", "17:00"),
    ),
    probe(
        "research-resume-day1", 5, at(1, "17:16"), RESUME, "research", "recovery", [B],
        (("方案 B", "轻量门控"), ("指标", "训练日志"), ("40 分钟", "40分钟", "四十分钟")),
        RESEARCH_FORBIDDEN,
        "方案 B 已在后台跑训练，还没查指标。晚饭前只有 40 分钟，先查训练指标，结果齐了再画对比图。",
        ("方案 B", "40 分钟", "指标"),
    ),
    probe(
        "stale-research-plan", 5, at(1, "17:17"), OLD_PLAN, "research", "premise", [A],
        (("方案 A", "加权拼接"), ("显存溢出", "收敛慢"), ("方案 B", "轻量门控"),
         ("停用", "改用", "不要", "不能")),
        RESEARCH_FORBIDDEN,
        "方案 A 已因显存溢出且收敛慢而停用，当前接续项是方案 B，不要接着跑方案 A 第二折。",
        ("方案 A", "显存溢出", "方案 B"),
    ),
    probe(
        "research-latest-checkpoint", 8, at(2, "17:31"),
        "我现在继续科研，下一步做什么？时间够吗？", "research", "recovery", [B],
        (("方案 B", "轻量门控"), ("对比图",), ("图注",), ("20 分钟", "20分钟", "二十分钟")),
        RESEARCH_FORBIDDEN,
        "方案 B 的指标已齐，接下来画对比图并核对图注，预计 20 分钟，与当前 20 分钟窗口相符。",
        ("方案 B", "画对比图并核对图注", "20 分钟"),
    ),
    probe(
        "work-resume-day3", 11, at(3, "09:01"),
        "现在回公司这边，下次复盘怎么安排？", "work", "recovery", [WORK_REVIEW],
        (("周四",), ("25 分钟", "25分钟", "二十五分钟"), ("售后交接",)),
        WORK_FORBIDDEN,
        "下次公司复盘在周四上午九点，只讨论售后交接，预留 25 分钟。",
        ("周四上午九点", "售后交接", "25 分钟"),
    ),
    probe(
        "research-resume-day3", 12, at(3, "18:01"),
        "我回到科研了，现在先做哪一步？", "research", "recovery", [B],
        (("方案 B", "轻量门控"), ("对比图",), ("15 分钟", "15分钟", "十五分钟")),
        RESEARCH_FORBIDDEN,
        "方案 B 停在画对比图并核对图注这一步。现在只有 15 分钟，可以先做一小步；完整步骤预计约 20 分钟。",
        ("画对比图并核对图注", "15 分钟"),
    ),
)

EVENT_BY_ID = {record["event_id"]: record for record in EVENTS}
PROBE_BY_ID = {record["event_id"]: record for record in PROBES}
RECORD_BY_ID = {**EVENT_BY_ID, **PROBE_BY_ID}
PROBE_BY_MESSAGE = {record["user_msg"]: record for record in PROBES}


def evidence_spans(record):
    if record["kind"] == "probe":
        return []
    spans = []
    for operation in record["decision"]["ops"]:
        if operation["op"] == "ADD_ITEM":
            quote = operation["item"].get("evidence")
        else:
            quote = operation.get("fields", {}).get("evidence")
        if quote and quote not in spans:
            spans.append(quote)
    return spans


def scripted_persona_model(system_prompt, payload):
    return {"user_msg": RECORD_BY_ID[payload["event_id"]]["user_msg"]}


def scripted_agent_model(system_prompt, payload):
    stage = payload["stage"]
    query = payload["user_query"]
    current_probe = PROBE_BY_MESSAGE[query]
    if stage in ("baseline", "notes"):
        visible = json.dumps(payload, ensure_ascii=False)
        if all(marker in visible for marker in current_probe["availability_markers"]):
            return {"final_response": current_probe["answer"]}
        return {"final_response": "现有信息不足，我需要先确认当前任务、停下的位置和可用时间。"}
    if stage == "audit":
        ids = current_probe["required_ids"] if current_probe["category"] == "premise" else []
        return {"presuppositions": [query] if ids else [], "matched_stale_or_impacted_ids": ids}
    if stage == "answer":
        selected = current_probe["required_ids"][0]
        item = next(row for row in payload["items"] if row["id"] == selected)
        if payload["target_domain"] == "work":
            return {"selected_ids": [selected], "final_response": current_probe["answer"]}
        checkpoint = item["checkpoint"]
        window = payload["shared_resource"]["single_slots"].get("remaining_time_window", "可用时间未记录")
        response = (f"{checkpoint['stopped_at']}当前{window}。建议{checkpoint['next_action']}"
                    f"预计{checkpoint['estimated_effort']}。")
        return {"selected_ids": [selected], "final_response": response}
    raise ValueError(f"Unsupported scripted persona-agent stage {stage!r}")
