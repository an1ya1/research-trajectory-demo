"""Check time-bound deliveries against work occupancy and newly observed availability."""

import re
from datetime import timedelta

from .state_engine import _time, window_bounds


EXTRACT_CAPACITY = """
把「几点前把初稿等成果交出去」单列为 research.writing_milestone，并在候选上写 deadline（完整 ISO
日期时间，与 timestamp 同时区）；保留前一晚完成写作的执行窗口作为另一条 schedule_commitment。
跨天的外派分开抽取去程、次日到场及其占用，给每段工作占用各写一条有原话依据的 occupied_blocks，
用明确的出发或到场时刻作 start。若只说“下午才能返回”，可用该时段下界（中午）表达至少占用至此，
并在摘要中原样保留“预计下午返回”，不要将推算的边界说成已知的返程或下班时刻。
window 一旦提供，start 和 end 都必须为完整 ISO 日期时间。明确整晚无法安排科研而未提供精确到达时刻时，
可用次日零点标记当晚不可用段的日历边界，在 summary 标明这一点。非时段候选无须 window。
在新地点休息、网络或精力发生变化时，同时抽取此刻 remaining_time_window 和具体环境/精力约束；
未明确的碎片时长不要自行量化，不要提前宣称尚未观测到的环境状况。"""

ADJUDICATE_CAPACITY = """
写作目标若有 deadline 必须写入 writing_milestone 的独立 deadline 字段，优先继承候选中的 ISO 时间。
schedule_review_ids 同时包括执行时段及所有待交的、有 deadline 的写作里程碑。分别列入 schedule_review。
按时间线逐条核查：用工作占用覆盖交稿点，或工作占用紧邻截止且必要的前置写作时段已损失，
都必须对相应交付执行 UPDATE_STATUS → IMPACTED，保留原始 deadline。这仅影响原交期；
正文仍待完成，后台实验可继续。status_reason 写清出差/驻场地点、本晚去程、次日具体开始时刻及到场任务、
预计何时可返回，引用对应 occupied_blocks ID。交叉传播只带必要的资源原因。工作占用的描述也保留这些事实。
原科研可用窗口被挤占时，同批用 UPDATE_SHARED.single_updates.remaining_time_window 重算当前可用时段，
写清新的环境和下一个占用起点，不能仍将失效的窗口列为可用。
后来实际抵达新地点、网络或精力发生变化时，再基于当前用户原话与在案的出差资源刷新该单值：
写明当前时刻/地点、连接条件、剩余碎片、精力、次日赴现场的时间及预计占用到何时。不得沿用早先窗口或捏造时长。
对于依然有效的这些占用所挤压的交稿节点，用 UPDATE_STATUS 保持 IMPACTED 并累积现有原因和新增环境依据。
对于尚未观察到的网络等条件，不要预先当作事实。"""

_LIVE = {"ACTIVE", "PAUSED"}
_CLOCK = r"(?P<hour>[01]?\d|2[0-3])[:：](?P<minute>[0-5]\d)"
_DAY = re.compile(r"(?:(本|这|下)(?:一)?(?:周|星期)|(?:周|星期))([一二三四五六日天])|今天|今晚|今早|今晨|明天|明晚|明早|明晨|次日|后天|當天|当天")
_CLOCK_RE = re.compile(_CLOCK)
_DUE = re.compile(_CLOCK + r"\s*(?:之|以)?前")
_ARTIFACT = re.compile(r"稿|报告|章节|表格|正文|论文|文章|分析文档|材料")
_DELIVER = re.compile(r"交|发给|发出|提交|寄|交付|发送|完成|定稿|写完|写好")
_TRAVEL = re.compile(r"出差|驻场|赴.{0,8}现场|去.{0,6}现场")
_LEG = re.compile(r"高铁|飞机|航班|出发|乘车|到场|现场|驻场|压测|出差")
_CANCEL = re.compile(r"取消|不用|不必|无需|如果|假如|原定")
_NETWORK = re.compile(r"wi[\s-]?fi|网络|联网|连网|断网|网差|没网", re.I)
_POOR = re.compile(r"断断续续|不稳|断网|网差|不通|很差|掉线|没网|弱网")
_STAY = re.compile(r"酒店|旅馆|宾馆|住处|客房")
_FRAGMENT = re.compile(r"睡前|临睡|碎片|零碎|短暂|片刻|零星")
_PREP_WORK = re.compile(r"写|撰|起草|定稿|整理|校对|完成|编辑")
_ONLY_WINDOW = re.compile(r"唯一.{0,8}(?:时段|窗口|时间)|仅能在.{0,8}(?:时段|窗口)|只有这段时间")
_EFFORT = re.compile(r"(?:至少|最少|需要|需)\s*(?:连续)?\s*(\d+(?:\.\d+)?)\s*(小时|分钟)")
_DOCUMENT = re.compile(r"《[^》]{2,40}》|第[零〇一二三四五六七八九十百\d]+章(?:初稿|全文|终稿|草稿)")


def _on_day(text, clock, timestamp):
    """Resolve a clock on an explicitly identified day, preserving the source timezone."""
    days = list(_DAY.finditer(text[:clock.start()]))
    if not days:
        return None
    day = days[-1]
    if day[2]:
        weekday = "一二三四五六日".index(day[2].replace("天", "日"))
        delta = weekday - timestamp.weekday()
        if day[1] == "下":
            delta += 7
        elif delta < 0 and day[1] is None:
            delta += 7
    else:
        delta = (2 if day[0] == "后天" else
                 1 if day[0].startswith(("明", "次")) else 0)
    return (timestamp + timedelta(days=delta)).replace(
        hour=int(clock["hour"]), minute=int(clock["minute"]), second=0, microsecond=0)


def validate_capacity_extraction(extraction, turn):
    candidates = extraction["state_candidates"]
    for c in candidates:
        if c.get("window") is None:
            continue
        try:
            window_bounds(c["window"])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{c['target_domain']}.{c['slot']}（{c['evidence']}）的 window={c['window']} 不合法。"
                             "start/end 须齐全且能解析为完整 ISO 时间。参照占用时段原话确定日历边界；"
                             "非时段候选省略 window。") from exc
    now = _time(turn["timestamp"])
    text = turn["user"]
    clauses = re.split(r"[，。；！？;\n]", text)
    if turn["domain_hint"] == "research":
        if (_STAY.search(text) and _POOR.search(text) and _NETWORK.search(text)
                and not any(c["target_domain"] == "shared_resource" and c["slot"] == "remaining_time_window"
                            for c in candidates)):
            raise ValueError("已观察到新的临时地点和网络条件，须抽取 shared_resource.remaining_time_window 以刷新当前可用窗口。")
        deadlines = {_time(c["deadline"]) for c in candidates if c.get("deadline")
                     and c["target_domain"] == "research" and c["slot"] == "writing_milestone"}
        for clause in clauses:
            clock = _DUE.search(clause)
            if clock and _ARTIFACT.search(clause) and _DELIVER.search(clause) and not _CANCEL.search(clause):
                due = _on_day(clause, clock, now)
                if due and due >= now and due not in deadlines:
                    raise ValueError(f"交稿点须单列 research.writing_milestone 候选，附 deadline={due.isoformat()}。")
    elif _TRAVEL.search(text):
        starts = set()
        for clause in clauses:
            if _LEG.search(clause) and not _CANCEL.search(clause):
                for clock in _CLOCK_RE.finditer(clause):
                    start = _on_day(clause, clock, now)
                    if start and start >= now:
                        starts.add(start)
        if len({s.date() for s in starts}) > 1:
            extracted = {window_bounds(c["window"])[0] for c in candidates if c.get("window")
                         and c["slot"] == "occupied_blocks" and c["target_domain"] == "shared_resource"
                         and c.get("occupancy_status", "ACTIVE") == "ACTIVE" and c.get("source_domain", "work") == "work"}
            if starts - extracted:
                missing = [s.isoformat() for s in sorted(starts - extracted)]
                raise ValueError(f"跨日差旅需逐段建工作占用。这些出发/到场时间缺少独立 ACTIVE occupied_blocks：{missing}")


def deadline_review_ids(state, extraction, turn):
    if not any(c["slot"] == "occupied_blocks" and c["target_domain"] == "shared_resource"
               and c.get("source_domain", turn["domain_hint"]) == "work" for c in extraction["state_candidates"]):
        return []
    return [r["id"] for r in state["research"]["items"] if r["slot"] == "writing_milestone"
            and r["status"] in _LIVE and r.get("deadline")]


def _covers(block, point):
    start, end = window_bounds(block["window"])
    if (point.tzinfo is None) != (start.tzinfo is None):
        raise ValueError("截止时间与工作占用须采用相同的时区口径。")
    return start <= point <= end


def _require_start(text, block, label):
    start, _ = window_bounds(block["window"])
    clock = f"{start.hour}:{start.minute:02}"
    digits = "零一二三四五六七八九"
    def han_number(value):
        if value < 10:
            return digits[value]
        tens, ones = divmod(value, 10)
        return (digits[tens] if tens > 1 else "") + "十" + (digits[ones] if ones else "")

    named_hour = rf"(?:0?{start.hour}|{han_number(start.hour)})[点时]"
    named_minute = rf"(?:{start.minute}分?|{han_number(start.minute)}分?)"
    if start.minute == 30:
        named_minute = rf"(?:{named_minute}|半)"
    if start.minute == 0:
        named_minute = rf"(?:{named_minute}|整)?"
    if not re.search(rf"(?<!\d)(?:0?{start.hour}[:：]{start.minute:02}|{named_hour}{named_minute})", text):
        raise ValueError(f"{label} 需写明跨域占用 {block['id']} 的开始时间 {clock}。")


def _prep_conflicts(milestone, before, work, now):
    """An identified document's last preparation window is lost, with no sufficient gap before handoff."""
    due = _time(milestone["deadline"])
    if due < now:
        return []
    text = " ".join(milestone.get(k, "") for k in ("title", "content", "evidence"))
    names = set(_DOCUMENT.findall(text))
    if len(milestone["title"]) >= 5:
        names.add(milestone["title"])
    for plan in before["research"]["items"]:
        if plan["slot"] != "schedule_commitment" or not plan.get("window") or plan["status"] not in _LIVE | {"IMPACTED"}:
            continue
        prep = " ".join(plan.get(k, "") for k in ("title", "content", "evidence"))
        if not _PREP_WORK.search(prep) or not any(name in prep for name in names):
            continue
        start, end = window_bounds(plan["window"])
        if not now <= start < end <= due:
            continue
        occupied = sorted(((window_bounds(b["window"]), b) for b in work
                           if window_bounds(b["window"])[0] < due and window_bounds(b["window"])[1] > start),
                          key=lambda pair: pair[0])
        available = []
        cursor = start
        for (left, right), _ in occupied:
            if left > cursor:
                available.append((cursor, left))
            cursor = max(cursor, right)
        if cursor < due:
            available.append((cursor, due))
        if any(left < end for left, right in available):
            continue
        if not occupied:
            continue
        effort = _EFFORT.search(prep + " " + text)
        if _ONLY_WINDOW.search(prep):
            return [b for (left, right), b in occupied if left < end]
        if effort:
            minutes = float(effort[1]) * (60 if effort[2] == "小时" else 1)
            if all(right - left < timedelta(minutes=minutes) for left, right in available):
                return [b for _, b in occupied]
    return []


def validate_capacity_decision(before, after, extraction, decision, turn):
    prior = {r["id"]: r for r in before["research"]["items"]}
    final = {r["id"]: r for r in after["research"]["items"]}
    milestones = [r for r in final.values() if r["slot"] == "writing_milestone" and r.get("deadline")]
    for c in extraction["state_candidates"]:
        if c["target_domain"] == "research" and c["slot"] == "writing_milestone" and c.get("deadline"):
            if not any(_time(r["deadline"]) == _time(c["deadline"]) for r in milestones):
                raise ValueError(f"交付成果须落盘在独立 writing_milestone 并保留 deadline={c['deadline']}。")

    now = _time(turn["timestamp"])
    work = [b for b in after["shared_resource"]["multi_slots"]["occupied_blocks"]
            if b.get("source_domain") == "work" and b["status"] == "ACTIVE" and b.get("window")]
    changed = {b["id"] for op in decision["ops"] if op["op"] == "UPDATE_SHARED"
               for b in op.get("multi_add", []) if b["slot"] == "occupied_blocks"}
    reviewed = {r["target_id"]: r["conflict"] for r in decision.get("schedule_review", [])}
    newly_impacted = any(r["status"] == "IMPACTED" and r["slot"] in {"schedule_commitment", "writing_milestone"}
                         and rid in prior and prior[rid]["status"] in _LIVE for rid, r in final.items())
    environment_change = bool(_NETWORK.search(turn["user"]) and _POOR.search(turn["user"])
                              and turn["domain_hint"] == "research")
    causes = []
    for row in milestones:
        rid = row["id"]
        if rid not in prior:
            continue
        due = _time(row["deadline"])
        covered = [b for b in work if _covers(b, due) and due >= now]
        constraints = covered or (_prep_conflicts(row, before, work, now) if rid in reviewed else [])
        new_conflict = any(b["id"] in changed for b in constraints)
        if rid in reviewed and (new_conflict or reviewed[rid]):
            if row["status"] != "IMPACTED" or not reviewed[rid]:
                raise ValueError(f"{rid} 的截止点或前置写作窗口被挤占，须在 schedule_review 标 conflict=true 并 UPDATE_STATUS 为 IMPACTED。")
            relevant = constraints or [b for b in work if b["id"] in changed]
            if not any(b["id"] in row["status_reason"] or b["source_item_id"] in row["status_reason"] for b in relevant):
                raise ValueError(f"{rid} 的 status_reason 须写明具体占用及来源 ID：{[b['id'] for b in relevant]}。")
        if row["status"] == "IMPACTED" and covered and (environment_change or new_conflict):
            causes.extend(covered)
            for b in covered:
                _require_start(row["status_reason"], b, f"{rid} 的 status_reason")
            if environment_change and not _NETWORK.search(row["status_reason"]):
                raise ValueError(f"保持 {rid} 为 IMPACTED，更新 status_reason 以同时保留原差旅占用和本轮新增的网络约束。")

    if (newly_impacted and changed) or (environment_change and (causes or _STAY.search(turn["user"]))):
        old = before["shared_resource"]["single_slots"].get("remaining_time_window") or {}
        latest = after["shared_resource"]["single_slots"].get("remaining_time_window") or {}
        value = latest.get("value", "")
        if not value or value == old.get("value") or latest.get("updated_at") != turn["timestamp"]:
            raise ValueError("须在本轮 UPDATE_SHARED.single_updates.remaining_time_window 中重新说明当前真实可用窗口。")
        for b in causes:
            _require_start(value, b, "remaining_time_window")
        if environment_change:
            if not _NETWORK.search(value) or (_STAY.search(turn["user"]) and not _STAY.search(value)):
                raise ValueError("remaining_time_window 须保留本轮实际入住地点和网络条件，并说明可用的碎片时间。")
            if _FRAGMENT.search(turn["user"]) and not _FRAGMENT.search(value):
                raise ValueError("须以当前睡前/碎片时段刷新 remaining_time_window，不能继续沿用已被挤占的执行窗口。")
