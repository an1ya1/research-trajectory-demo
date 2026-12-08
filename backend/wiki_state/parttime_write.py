"""Check the granularity and cross-domain effects of proposed wiki writes."""

from difflib import SequenceMatcher
import re

from .state_engine import _time, window_bounds


PLAN_SLOTS = {"experiment_plan", "writing_milestone", "schedule_commitment"}


def validate_plan_deduplication(state):
    """Catch near-verbatim copies across slots; independent follow-up tasks may share a method name."""
    current = [r for r in state["research"]["items"] if r["status"] == "ACTIVE"]
    plans = [r for r in current if r["slot"] == "experiment_plan"]
    tasks = [r for r in current if r["slot"] == "task"]
    for plan in plans:
        plan_text = re.sub(r"[\W_]+", "", plan["content"].casefold())
        for task in tasks:
            task_text = re.sub(r"[\W_]+", "", task["content"].casefold())
            if plan_text and (plan_text == task_text or (
                    min(len(plan_text), len(task_text)) >= 20
                    and SequenceMatcher(None, plan_text, task_text, autojunk=False).ratio() >= 0.95)):
                raise ValueError(f"任务 {task['id']} 重复记录了实验方案 {plan['id']} 的同一进展；"
                                 "请将运行状态和下一步保存在 experiment_plan 中")

_CLOCK = r"(?:[01]?\d|2[0-3])[:：][0-5]\d"
_RANGE = re.compile(_CLOCK + r"\s*(?:到|至|[-~～–—])\s*" + _CLOCK)
_CHOICE = re.compile(
    _RANGE.pattern + r"\s*(?:[、，,]|或者?|与)\s*" + _RANGE.pattern
    + r"\s*(?:里|中|之间)(?:面)?(?:选择|挑选|选|挑)"
    + r"(?:最早|最晚|较早|较晚|优先|可用|合适|方便|的|其中)*一(?:个时段|档|段|个)"
)
_BOOKING = re.compile(r"预留|占位|锁定|保留|已选|选了|已定|定了|已约|已订|敲定|确认了|已经确认|就定|都要|都占|有安排|值班|占用")


def pending_slot_choice(text):
    """A narrow signal for a request to choose between two listed time ranges."""
    match = _CHOICE.search(text)
    if match and len(_RANGE.findall(text)) == 2 and not _BOOKING.search(text):
        return match.group()
    return None


CHOICE_GUIDANCE = (
    "\n用户给出多个备选时段并委托择一。两档和选择条件保存在当前领域的待办事项中。"
    "尚未确认或预留的备选时段不能写成 occupied_blocks 或已承诺的 schedule_commitment；"
    "不能用第一档或覆盖多档的区间充当已安排的时段。"
)


def reconcile_scheduling_task(extraction, turn, route, choice):
    """Represent an explicitly self-assigned choice in the routed project's task slot."""
    candidates = extraction["state_candidates"]
    if (route != "research" or turn["domain_hint"] != route or extraction["detected_domain"] != route
            or len(candidates) != 1):
        return
    candidate = candidates[0]
    free_task_fields = {"target_domain", "slot", "summary", "evidence", "checkpoint_hint", "potential_invalidation"}
    if (candidate["target_domain"] != "work" or candidate["slot"] != "meeting"
            or candidate["potential_invalidation"] or set(candidate) - free_task_fields):
        return
    # A project can have meeting-related tasks even if its schema has no
    # meeting slot. A quoted choice made by somebody else is insufficient.
    duty = next((s for s in re.split(r"[。！？；\n]", turn["user"]) if s.startswith("我负责")
                 and choice in s and s in candidate["evidence"]), None)
    if not duty or re.search(r"不负责|负责不了|并非|并不|假如|如果|可能|原本|不再|取消", duty):
        return
    extraction["scheduling_task_reconciliation"] = {
        "original_candidate": candidate.copy(), "self_assigned_evidence": duty, "project_route": route,
    }
    candidates[0] = {**candidate, "target_domain": route, "slot": "task", "summary": duty}


def validate_choice_extraction(extraction, choice, domain):
    candidates = extraction["state_candidates"]
    ranges = _RANGE.findall(choice)
    if any(c["slot"] in ("occupied_blocks", "schedule_commitment")
           and any(window in c["evidence"] for window in ranges) for c in candidates):
        raise ValueError(CHOICE_GUIDANCE.strip())
    if not any(c["target_domain"] == domain and choice in c["evidence"] for c in candidates):
        raise ValueError("请在当前项目的待办候选中逐字引用两档及择一条件，保留待选择事项。")


def validate_choice_decision(after, decision, domain, choice):
    # The writer may use an existing task or add a new one. Preserve the
    # candidate times in content that the current-domain reader can actually see.
    changed = {op.get("target_id") or op.get("item", {}).get("id") for op in decision["ops"]
               if op.get("domain") == domain and op.get("op") in ("ADD_ITEM", "REFINE_ITEM")}
    def times(text):
        return [tuple(re.findall(_CLOCK, span.replace("：", ":"))) for span in _RANGE.findall(text)]

    options = set(times(choice))
    if not any(row["id"] in changed and row["status"] in ("ACTIVE", "PAUSED")
               and row["slot"] != "schedule_commitment"
               and options.issubset(times(row["content"]))
               for row in after[domain]["items"]):
        raise ValueError("请在已抽取的项目域中保留待选择事项，内容注明两个备选时段。")
    for op in decision["ops"]:
        if op["op"] == "ADD_ITEM" and op["item"]["slot"] == "schedule_commitment":
            if options.intersection(times(op["item"]["evidence"])):
                raise ValueError(CHOICE_GUIDANCE.strip())
    updated_ids = {entry["id"] for op in decision["ops"] for entry in op.get("multi_add", [])
                   if entry["slot"] == "occupied_blocks"}
    for block in after["shared_resource"]["multi_slots"]["occupied_blocks"]:
        if block["id"] in updated_ids and block["status"] == "ACTIVE":
            source = next(r for r in after[block["source_domain"]]["items"] if r["id"] == block["source_item_id"])
            if options.intersection(times(block["description"] + " " + source["evidence"])):
                raise ValueError(CHOICE_GUIDANCE.strip())
_PLAN = re.compile(r"打算|预计|计划|准备|安排在|定于|我会|我要|我想|将于")
_WRITING = re.compile(r"撰写|补写|写完|写好|写出|写作|写成|定稿|起草")
_ARTIFACT = re.compile(r"论文章节|论文|稿件|正文|章节|表格|图表|段落|附录|草稿")
_ONGOING = re.compile(r"加班|留在公司|出差|临时会议|紧急会议|紧急作战会|临时出会")
_UNTIL = re.compile(r"最早|直到|一直到|才能到家|才能离开|才能结束")
_CANCELLED_OR_PAST = re.compile(r"不用|不再|无需|不必|取消|改期|结束了|已经结束|已结束|昨天|昨晚|原本|原来|如果|假如")


def _affirmative_work_interval(turn):
    text = turn["user"]
    return (turn["domain_hint"] == "work" and _ONGOING.search(text)
            and not _CANCELLED_OR_PAST.search(text)
            and (_RANGE.search(text) or (_UNTIL.search(text) and re.search(_CLOCK, text))))


def _occupancy_status(candidate, turn):
    status = candidate.get("occupancy_status")
    if status is None and turn and _affirmative_work_interval(turn) and candidate.get("window"):
        if window_bounds(candidate["window"])[1] > _time(turn["timestamp"]):
            return "ACTIVE"
    return status


def validate_plan_extraction(extraction, turn, *, pending_choice=None):
    """Reject common omissions before the adjudicator has to rely on the extraction."""
    text = turn["user"]
    candidates = extraction["state_candidates"]
    research = {c["slot"] for c in candidates if c["target_domain"] == "research"}
    needed = set()
    if turn["domain_hint"] == "research" and _PLAN.search(text):
        if _RANGE.search(text) and not pending_choice:
            needed.add("schedule_commitment")
        if _WRITING.search(text) and _ARTIFACT.search(text):
            needed.add("writing_milestone")
        if re.search(r"方案|方法|算法|模型|策略", text) and re.search(r"实验|训练|验证|评测", text):
            needed.add("experiment_plan")
    if needed - research:
        raise ValueError("须将独立科研承诺拆分到 research 槽位：" + ", ".join(sorted(needed - research)))

    blocks = [c for c in candidates if c["target_domain"] == "shared_resource" and c["slot"] == "occupied_blocks"]
    for block in blocks:
        if block.get("occupancy_status", "ACTIVE") not in ("ACTIVE", "DONE", "STALE"):
            raise ValueError("occupied_blocks.occupancy_status 应为 ACTIVE、DONE 或 STALE")
    for c in candidates:
        window = c.get("window")
        if window is not None:
            start, end = window_bounds(window)
            offset = _time(turn["timestamp"]).utcoffset()
            if start.utcoffset() != offset or end.utcoffset() != offset:
                raise ValueError("window 的时区须与本轮 timestamp 一致")
        if c["slot"] == "schedule_commitment" and not window and _RANGE.search(c["evidence"]):
            raise ValueError("有起止时刻的执行承诺须包含 window.start、window.end（完整 ISO 日期时间）")
    if "schedule_commitment" in needed and not any(
            c["target_domain"] == "research" and c["slot"] == "schedule_commitment" and c.get("window")
            for c in candidates):
        raise ValueError("有起止时刻的科研安排须单列 schedule_commitment 并保留完整 window")
    if _affirmative_work_interval(turn) and not any(
            c.get("window") and c.get("source_domain", "work") == "work"
            and window_bounds(c["window"])[1] > _time(turn["timestamp"])
            and _occupancy_status(c, turn) == "ACTIVE" for c in blocks):
        raise ValueError("工作占用须单列为 ACTIVE 的 shared_resource.occupied_blocks，并写出有依据的未来截止时刻")


def _live_schedules(state):
    return [row for row in state["research"]["items"]
            if row["slot"] == "schedule_commitment" and row["status"] in ("ACTIVE", "PAUSED")]


def schedule_review_ids(state, extraction, domain_hint):
    if any(c["target_domain"] == "shared_resource" and c["slot"] == "occupied_blocks"
           and c.get("source_domain", domain_hint) == "work" for c in extraction["state_candidates"]):
        return [row["id"] for row in _live_schedules(state)]
    return []


def validate_plan_decision(before, after, extraction, decision, review_ids, turn=None):
    """A proposal missing a mandatory effect is retried before any revision is committed."""
    candidates = extraction["state_candidates"]
    rows = after["research"]["items"]
    research = {c["slot"] for c in candidates if c["target_domain"] == "research"}
    for slot in (research & PLAN_SLOTS):
        if not any(r["slot"] == slot for r in rows):
            raise ValueError(f"须为独立的 research.{slot} 候选生成该槽位的条目")
    before_by_id = {r["id"]: r for r in before["research"]["items"]}
    blocks = after["shared_resource"]["multi_slots"]["occupied_blocks"]
    changed_ids = {entry["id"] for op in decision["ops"] if op["op"] == "UPDATE_SHARED"
                   for entry in op.get("multi_add", []) if entry["slot"] == "occupied_blocks"}
    changed_blocks = [b for b in blocks if b["id"] in changed_ids]
    for c in candidates:
        if c["target_domain"] == "research" and c["slot"] == "schedule_commitment":
            relevant = [row for row in rows if row["slot"] == "schedule_commitment"]
        elif c["target_domain"] == "shared_resource" and c["slot"] == "occupied_blocks":
            source = c.get("source_domain", turn["domain_hint"] if turn else extraction.get("detected_domain"))
            relevant = [b for b in changed_blocks if source not in ("research", "work") or b["source_domain"] == source]
            status = _occupancy_status(c, turn)
            if status is not None:
                relevant = [b for b in relevant if b["status"] == status]
            if not relevant:
                raise ValueError(f"occupied_blocks 需要 UPDATE_SHARED 正确记录占用的来源 {source} 和状态 {status}")
        else:
            continue
        if not c.get("window"):
            continue
        if not any(r.get("window") and window_bounds(r["window"]) == window_bounds(c["window"])
                   for r in relevant):
            raise ValueError(f"{c['slot']} 条目或资源必须完整保留抽取的时段 {c['window']}")

    work_blocks = [b for b in changed_blocks if b["source_domain"] == "work" and b["status"] == "ACTIVE"]
    for row in rows:
        old = before_by_id.get(row["id"])
        if old and old["status"] in ("ACTIVE", "PAUSED") and row["slot"] in (
                "writing_milestone", "schedule_commitment") and row["slot"] not in research:
            if row["status"] in ("STALE", "DONE") or (
                    row["status"] == "IMPACTED" and "experiment_plan" in research and not work_blocks):
                raise ValueError(f"{row['id']} 的写作目标或执行窗口没有本轮直接变更证据，请保留原承诺")

    review = decision.get("schedule_review", [])
    if not isinstance(review, list) or not all(isinstance(v, dict) and isinstance(v.get("target_id"), str)
            and type(v.get("conflict")) is bool for v in review):
        raise ValueError("schedule_review 需逐项给出 target_id 和布尔值 conflict")
    by_id = {v["target_id"]: v["conflict"] for v in review}
    if set(review_ids) != set(by_id) or len(review) != len(by_id):
        raise ValueError(f"schedule_review 必须逐一核对这些时段承诺：{review_ids}")
    final = {row["id"]: row for row in rows}
    for schedule in _live_schedules(before):
        sid = schedule["id"]
        if sid in by_id and schedule.get("window") != final[sid].get("window"):
            raise ValueError(f"比对工作占用时须保留 {sid} 的原计划窗口。重排时间应另建承诺")
        conflicts = []
        if schedule.get("window"):
            start, end = window_bounds(schedule["window"])
            for block in work_blocks:
                if block.get("window"):
                    other_start, other_end = window_bounds(block["window"])
                    if (start.tzinfo is None) != (other_start.tzinfo is None):
                        raise ValueError("工作占用与科研窗口需使用一致的时区")
                    if start < other_end and other_start < end:
                        conflicts.append(block)
        if conflicts or by_id.get(sid):
            sources = conflicts or work_blocks
            refs = {ref for block in sources for ref in (block["id"], block["source_item_id"])}
            row = final[sid]
            if row["status"] != "IMPACTED" or not any(ref in row["status_reason"] for ref in refs):
                raise ValueError(f"工作时间与 {sid} 冲突。必须 UPDATE_STATUS 为 IMPACTED，"
                                 f"在 status_reason 写入来源 ID（{sorted(refs)}）和工作占用时段。")
            if sid in by_id and not by_id[sid]:
                raise ValueError(f"schedule_review 中 {sid} 的 window 与工作时间相交，conflict 应为 true")
        elif sid in by_id and final[sid]["status"] == "IMPACTED":
            raise ValueError(f"schedule_review 判定 {sid} 无冲突，资源裁决与 UPDATE_STATUS 不一致")
