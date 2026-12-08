"""Resolve an explicit release against one existing, dated personal time block."""

from datetime import timedelta
import re

from .state_engine import _time, window_bounds


# Require a statement about the user's own attendance or a confirmed cancellation.
# A manager assigning someone responsibility does not by itself excuse the user.
_HANDOVER = re.compile(
    r"(?P<ref>[^，,。！？；;\n]+?)(?:改)?由(?:同事|同组同事|队友|搭档|别人)"
    r"(?:接手|负责|代班|代为参加)[了]?\s*[，,]\s*我(?:不用|无需|不必|不再需要)"
    r"(?:再)?(?:到场|参加|过去|去|值班)(?:了)?(?=[。！；;\n]|$)"
)
_SUBSTITUTE = re.compile(
    r"(?P<ref>[^，,。！？；;\n]+?)(?:改)?(?:由)?(?:同事|队友|搭档)(?:会)?(?:替我|代我)"
    r"(?:到场|参加|过去|去|值班)(?:了)?(?=[。！；;\n]|$)"
)
_CANCELLED = re.compile(
    r"(?P<ref>[^，,。！？；;\n]+?)(?:已(?:经)?(?:正式)?取消|正式取消|取消了)"
    r"(?=[。，,！；;\n]|$)"
)
_UNCERTAIN = re.compile(
    r"[?？“”「」『』\"']|如果|假如|万一|是否|有没有|是不是|可能|或许|好像|听说|据说|"
    r"还没|没有确认|未确认|待确认|不确定|尚未|并未|并非|并没|不能确定|不一定|暂定|假设|"
    r"又改|仍需|仍要|仍得|仍然要|还要参加|还得参加|照常|原定不变|但是|不过|的话"
)
_REFERENCE = re.compile(
    r"^(?:上周|之前|前几天)给我(?:排|定|安排)的"
)
_DAY = re.compile(r"^(今天|今晚|明天|明晚|后天|今早|明早|(?:本|下)?周[一二三四五六日天])")
_PART = re.compile(r"^(上午|下午|晚上|早上)")
_DEICTIC = re.compile(r"^(?:的)?(?:我的|我原定的|那场|这场|那次|这次|那项|这项|那趟|这趟)?")


def _reference(text, now):
    name = _REFERENCE.sub("", text.strip(), count=1)
    day = _DAY.match(name)
    date = part = None
    if day:
        label = day.group()
        name = name[day.end():]
        if "周" in label:
            weekday = "一二三四五六日".index(label[-1].replace("天", "日"))
            date = now.date() + timedelta(days=weekday-now.weekday() + (7 if label.startswith("下") else 0))
        else:
            date = now.date() + timedelta(days={"今": 0, "明": 1, "后": 2}[label[0]])
            if label[-1] in "晚早":
                part = "晚上" if label[-1] == "晚" else "早上"
    part_match = _PART.match(name)
    if part_match:
        part = part_match.group()
        name = name[part_match.end():]
    name = _DEICTIC.sub("", name, count=1)
    # Labels such as "这次安排" cannot identify which event has been released.
    if len(name) < 2 or name in {"活动", "安排", "项目", "事情", "工作", "任务", "时段", "时间", "占用"}:
        return None
    return name, date, part


def released_summary(old, block, *, same_turn=False):
    start, end = window_bounds(block["window"])
    update = f"{start:%Y-%m-%d %H:%M} 至 {end:%Y-%m-%d %H:%M} 的这项个人占用已解除"
    if not old:
        return update
    # Free text may describe unrelated obligations. Replace an individually
    # identifiable clause only; preserve a compound or opaque note as dated history.
    clauses = re.split(r"(?<=[；;。])", old)
    # Only an isolated occupancy statement may be replaced. Compound clauses,
    # or text mentioning independent constraints, are kept verbatim below.
    range_text = re.escape(start.strftime("%H:%M")) + r"\s*[-~～至到–—]\s*" + re.escape(end.strftime("%H:%M"))
    known_clause = re.compile(
        r"\s*(?:\d{4}-\d\d-\d\d \d\d:\d\d起[:：])?"
        r"(?:\d{4}-\d\d-\d\d|\d{1,2}月\d{1,2}日|(?:本|下)?周[一二三四五六日天]|今[天晚早]|明[天晚早])?"
        r"\s*" + range_text + r"\s*被[^，、；;。()（）且及与和]{1,35}占用[（(]" + re.escape(block["id"]) +
        r"[）)](?:[，,](?:不可用|不能使用|无法参加))?\s*(?=[，,；;。]|$)"
    )
    targets = [i for i, clause in enumerate(clauses) if known_clause.match(clause)]
    if len(targets) == 1:
        idx = targets[0]
        clauses[idx] = known_clause.sub(update, clauses[idx], count=1)
        return "".join(clauses)
    label = "本轮其他窗口记录" if same_turn else "此前的窗口记录"
    return f"{label}：{old}\n本轮更新：{update}。其余安排沿用记录。"


def resolve(state, turn, route):
    """Return an evidence-backed candidate and native ops, or defer to the model."""
    text = turn["user"]
    if route not in ("research", "work") or _UNCERTAIN.search(text):
        return None
    matches = [m for pattern in (_HANDOVER, _SUBSTITUTE, _CANCELLED) for m in pattern.finditer(text)]
    if len(matches) != 1:
        return None
    matched = matches[0]
    # A later correction, reassignment or condition can reverse this clause.
    # Let extraction/adjudication handle such turns as a whole. Accept the
    # common explicit restatement that the time freed up.
    tail = text[matched.end():].strip(" \t\n。，,！；;")
    if tail and not re.fullmatch(r"(?:我(?:的)?)?(?:那|这)(?:一小时|个?时段|段时间)(?:已经|现在)?空出来了", tail):
        return None
    now = _time(turn["timestamp"])
    ref = _reference(matched["ref"], now)
    if not ref:
        return None
    name, date, part = ref
    items = {row["id"]: row for row in state[route]["items"]}
    shared = state["shared_resource"]
    matches = []
    for row in shared["multi_slots"]["occupied_blocks"]:
        if row["status"] != "ACTIVE" or row.get("source_domain") != route or not row.get("window"):
            continue
        source = items.get(row.get("source_item_id"))
        if not source or not any(name in value for value in (row["description"], source["title"])):
            continue
        start, end = window_bounds(row["window"])
        if (start.tzinfo is None) != (now.tzinfo is None):
            continue
        local = start.astimezone(now.tzinfo) if now.tzinfo else start
        if start < now or (date and local.date() != date):
            continue
        hours = {"上午": (0, 12), "早上": (0, 12), "下午": (12, 18), "晚上": (18, 24)}
        if part and not hours[part][0] <= local.hour < hours[part][1]:
            continue
        matches.append((row, source, start, end))
    if len(matches) != 1:
        return None
    block, source, start, end = matches[0]
    quote = matched.group()
    candidate = {"target_domain": "shared_resource", "slot": "occupied_blocks", "source_domain": route,
                 "occupancy_status": "DONE", "window": dict(block["window"]), "evidence": quote,
                 "summary": "解除原有的个人占用", "potential_invalidation": True}
    ops = [{"op": "UPDATE_SHARED",
            "single_updates": {"remaining_time_window": released_summary(
                (shared["single_slots"].get("remaining_time_window") or {}).get("value", ""), block)},
            "multi_add": [{"slot": "occupied_blocks", "id": block["id"], "status": "DONE",
                           "description": block["description"] + "（此项个人占用已解除）"}]}]
    if source["status"] in ("ACTIVE", "PAUSED"):
        independent = not any(other["id"] != block["id"] and other["status"] == "ACTIVE"
                              and other.get("source_item_id") == source["id"]
                              for other in shared["multi_slots"]["occupied_blocks"])
        if (source["slot"] == "schedule_commitment" and source.get("window")
                and window_bounds(source["window"]) == (start, end) and independent):
            ops.append({"op": "UPDATE_STATUS", "domain": route, "target_id": source["id"],
                        "fields": {"status": "STALE", "status_reason": quote}})
            if route == "research":
                schedule = {"target_domain": route, "slot": "schedule_commitment", "window": dict(block["window"]),
                            "summary": "本人不再参加原定时段", "evidence": quote, "potential_invalidation": True}
                candidate = [candidate, schedule]
        elif source["slot"] in ("task", "schedule_commitment"):
            # Team work can continue after the user is reassigned. Preserve the
            # task and any other duties it describes, qualifying only attendance.
            ops.append({"op": "REFINE_ITEM", "domain": route, "target_id": source["id"],
                        "fields": {"content": source["content"] + f"\n{turn['timestamp']} 更新：{quote}"}})
    return candidate, ops
