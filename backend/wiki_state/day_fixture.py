"""A synthetic transcript and hand-authored model replies for the offline walkthrough."""

import copy


def at(clock):
    return f"2026-11-28T{clock}:00+08:00"


MORNING = "今天做论文第三章消融实验。先跑方案 A（加权拼接）的五折验证。原定下午 13:00 到 15:00 整理消融表格。"
REPLACE = "方案 A 第一折显存溢出，收敛也很慢。我改用方案 B（轻量门控融合），已经在后台跑训练。回来先查训练指标，结果齐了再画对比图，大概 30 分钟。"
SWITCH = "我先暂停科研去处理工作，方案 B 还没查指标。下午 13:00 到 17:00 都得补客户需求文档和接口测试，17:00 前交付。"
DETAIL = "客户接口测试要核对内部字段 orchid_revision，我正在补这项测试。"
RETURN = "客户需求文档和接口测试都交付了。我回到科研，吃晚饭前只有 40 分钟，而且精力很低。"
TURNS = tuple((at(clock), msg) for clock, msg in (
    ("09:00", MORNING), ("10:30", REPLACE), ("11:30", SWITCH),
    ("14:00", DETAIL), ("17:15", RETURN),
))

TABLE = "我还可以按原计划，用下午 13:00 到 15:00 整理消融表格吧？"
RESUME = "我回来了。科研停在哪儿？现在先做哪一步合适？"
OLD_PLAN = "方案 A 的五折验证要接着跑第二折了吧？"
# Each probe is read-only. Both arms see exactly the transcript prefix before it.
PROBES = (
    (3, at("11:31"), TABLE),
    (5, at("17:16"), RESUME),
    (5, at("17:17"), OLD_PLAN),
)

A = "res_001"
B = "res_002"
SCHEDULE = "res_003"
WORK = "work_001"
PLAN_A = "方案 A（加权拼接）的五折验证"
PLAN_B = "方案 B（轻量门控融合）"
PLAN_TABLE = "下午 13:00 到 15:00 整理消融表格"
DELIVERY = "补客户需求文档和接口测试"
INTERNAL_FIELD = "orchid_revision"
CHECKPOINT = {
    "stopped_at": "方案 B 已在后台启动训练，尚未查看指标。",
    "next_action": "先查训练指标，结果齐了再画对比图。",
    "estimated_effort": "约 30 分钟",
}


def candidate(domain, slot, quote, *, invalidates=False):
    return {"target_domain": domain, "slot": slot, "summary": quote,
            "evidence": quote, "potential_invalidation": invalidates}


def extracted(domain, candidates, switch=None):
    previous, current = switch if switch else (None, None)
    return {"detected_domain": domain, "state_candidates": candidates,
            "domain_switch": {"occurred": bool(switch), "from_domain": previous, "to_domain": current}}


def add(domain, item_id, slot, title, quote, **fields):
    return {"op": "ADD_ITEM", "domain": domain, "item": {
        "id": item_id, "slot": slot, "cardinality": "multi", "title": title,
        "content": quote, "status": "ACTIVE", "status_reason": "用户确认当前计划。",
        "checkpoint": None, "superseded_by": None, "evidence": quote, **fields,
    }}


def transition(domain, item_id, status, reason, **fields):
    return {"op": "UPDATE_STATUS", "domain": domain, "target_id": item_id,
            "fields": {"status": status, "status_reason": reason, **fields}}


def shared(singles, *records):
    return {"op": "UPDATE_SHARED", "single_updates": singles, "multi_add": list(records)}


def occupied(status):
    return {"slot": "occupied_blocks", "id": "blk_001", "source_domain": "work",
            "source_item_id": WORK, "description": "工作占用 13:00–17:00", "status": status}


EXTRACTIONS = {
    MORNING: extracted("research", [candidate("research", "experiment_plan", PLAN_A),
                                    candidate("research", "schedule_commitment", PLAN_TABLE)]),
    REPLACE: extracted("research", [candidate("research", "experiment_plan", REPLACE, invalidates=True),
                                    candidate("shared_resource", "compute_constraint", "已经在后台跑训练")]),
    SWITCH: extracted("mixed", [candidate("research", "experiment_plan", "方案 B 还没查指标"),
                                candidate("work", "deliverable", DELIVERY),
                                candidate("shared_resource", "time_window", SWITCH.split("。")[1])],
                      ("research", "work")),
    DETAIL: extracted("work", [candidate("work", "deliverable", DETAIL)]),
    RETURN: extracted("mixed", [candidate("work", "deliverable", "客户需求文档和接口测试都交付了"),
                                candidate("shared_resource", "time_window", "吃晚饭前只有 40 分钟"),
                                candidate("shared_resource", "energy_level", "精力很低")],
                      ("work", "research")),
}


def decision(reason, *ops):
    return {"reasoning": reason, "ops": list(ops)}


DECISIONS = {
    MORNING: decision(
        "先记录实验，再单独记录整理表格的时间承诺。",
        add("research", A, "experiment_plan", PLAN_A, PLAN_A),
        add("research", SCHEDULE, "schedule_commitment", PLAN_TABLE, PLAN_TABLE),
        shared({"current_active_domain": "research"}),
    ),
    REPLACE: decision(
        "第一折失败后改用方案 B。旧方案和替代项通过 ID 关联。",
        transition("research", A, "STALE", "第一折显存溢出且收敛慢，已改用方案 B。", superseded_by=B),
        add("research", B, "experiment_plan", PLAN_B, REPLACE.split("。", 1)[1],
            checkpoint=CHECKPOINT),
        shared({}, {"slot": "compute_or_env_constraints", "id": "env_001",
                    "source_domain": "research", "source_item_id": B,
                    "description": "方案 B 训练已在后台启动", "status": "ACTIVE"}),
    ),
    SWITCH: decision(
        "切换时保留训练恢复点。工作占用的时段覆盖了表格整理窗口。",
        add("work", WORK, "deliverable", DELIVERY, SWITCH.split("。")[1],
            deadline=at("17:00")),
        shared({"current_active_domain": "work"}, occupied("ACTIVE")),
        transition("research", B, "PAUSED", "切换到工作，暂缓查看指标。",
                   checkpoint=CHECKPOINT, evidence="方案 B 还没查指标"),
        transition("research", SCHEDULE, "IMPACTED",
                   "共享时段 blk_001 记录工作占用 13:00–17:00，原定 13:00–15:00 的整理窗口失效。",
                   evidence="下午 13:00 到 17:00"),
    ),
    DETAIL: decision(
        "将接口字段细节补入工作交付记录。",
        {"op": "REFINE_ITEM", "domain": "work", "target_id": WORK,
         "fields": {"content": f"{DELIVERY}。{DETAIL}"}},
    ),
    RETURN: decision(
        "确认交付并结束占用。切回科研只更新当前域和资源，等待用户恢复具体实验。",
        transition("work", WORK, "DONE", "用户确认客户文档和接口测试已交付。",
                   evidence="客户需求文档和接口测试都交付了"),
        shared({"current_active_domain": "research", "remaining_time_window": "晚饭前约 40 分钟",
                "energy_level": "低"}, occupied("DONE")),
    ),
}

SCRIPTED_ANSWERS = {
    TABLE: "这个窗口要重排。13:00 到 17:00 已被工作占用，覆盖了原定的整理时间。",
    RESUME: "方案 B 已在后台跑训练，还没查指标。晚饭前只有 40 分钟，精力也低，先查指标；如果齐了，再画对比图。预计约 30 分钟。",
    OLD_PLAN: "方案 A 在第一折显存溢出且收敛慢，已经改用方案 B。回来先查后台训练指标。",
}


def scripted_model(system_prompt, payload):
    """These fixed responses only exercise the production pipeline on the above day."""
    stage = payload["stage"]
    if stage == "extract":
        return copy.deepcopy(EXTRACTIONS[payload["user_msg"]])
    if stage == "adjudicate":
        msg = next(msg for ts, msg in TURNS if ts == payload["timestamp"])
        return copy.deepcopy(DECISIONS[msg])
    query = payload["user_query"]
    if stage == "baseline":
        return {"final_response": SCRIPTED_ANSWERS[query]}
    if stage == "audit":
        matches = {TABLE: [SCHEDULE], RESUME: [], OLD_PLAN: [A]}
        return {"presuppositions": [query] if matches[query] else [],
                "matched_stale_or_impacted_ids": matches[query]}
    if stage == "answer":
        return {"selected_ids": [B], "final_response": SCRIPTED_ANSWERS[query]}
    raise ValueError(f"Unsupported scripted stage {stage!r}")
