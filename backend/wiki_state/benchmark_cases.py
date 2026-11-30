"""Hand-authored synthetic interruption tasks and prefix-only, verified memory views."""

from copy import deepcopy
from functools import lru_cache
import json
from string import ascii_uppercase
from tempfile import TemporaryDirectory

from .persona_fixture import add, event, shared, transition
from .state_engine import StateEngine


def _entry(domain, item_id, slot, title, fact):
    return add(domain, item_id, slot, title, fact, fact)


def _paused(domain, item_id, stopped, action, minutes):
    return transition(domain, item_id, "PAUSED", "切换任务时保留恢复点。",
                      checkpoint={"stopped_at": stopped, "next_action": action,
                                  "estimated_effort": f"{minutes}分钟"}, evidence=action)


def _focus(domain, minutes=None):
    values = {"current_active_domain": domain}
    if minutes is not None:
        values["remaining_time_window"] = f"{minutes}分钟"
    return shared(values)


def _probe(name, position, domain, category, question, options, correct, evidence,
           stale, foreign, markers, stale_markers, foreign_markers, private_markers=()):
    return {
        "id": name, "position": position, "domain": domain, "category": category,
        "question": question, "choices": dict(zip(ascii_uppercase, options)),
        "correct_choice": correct, "evidence_ids": evidence, "stale_choices": stale,
        "foreign_choices": foreign, "required_groups": markers, "stale_terms": stale_markers,
        "foreign_terms": foreign_markers, "private_markers": list(private_markers),
    }


def _counter(probe, item_id, choice, marker):
    return {"probe_id": probe["id"], "item_id": item_id, "next_action": probe["choices"][choice],
            "required_groups": [[marker]], "correct_choice": choice,
            "evidence_ids": list(probe["evidence_ids"])}


def _oral_archive():
    # A failed alignment assumption followed by an editorial interruption.
    old = "按整段时长平摊停顿"
    current = "复听第七段的换人边界"
    other = "套用蓝鹭节目的片尾模板"
    alternate = "核对第五段的重叠标记"
    items = [
        event("E01", 1, "08:45", "research", f"口述史录音先试一个办法：{old}。",
              _entry("research", "r1", "experiment_plan", "时长分摊", old), _focus("research")),
        event("E02", 1, "09:20", "research",
              "两人插话把分摊法的误差拉得太大，停用时长分摊。改用说话人边界逐段校准。",
              transition("research", "r1", "STALE", "插话导致分摊误差过大。", superseded_by="r2",
                         evidence="停用时长分摊"),
              _entry("research", "r2", "experiment_plan", "说话人校准", "改用说话人边界逐段校准")),
        event("E03", 1, "10:05", "mixed",
              f"前六段已听完，回来先{current}，要十二分钟。现在切到电台编辑台。",
              _paused("research", "r2", "前六段已听完", current, 12), _focus("work"),
              switch=("research", "work")),
        event("E04", 1, "10:30", "work", f"台里今天的剪辑任务是{other}，播单号为LZ-418。",
              _entry("work", "w1", "deliverable", "播出包装", f"{other}，播单号为LZ-418")),
        event("E05", 1, "11:25", "work", "蓝鹭节目的包装已经提交，播出单签收了。",
              transition("work", "w1", "DONE", "播出单已签收。", evidence="播出单签收了")),
        event("E06", 1, "11:30", "research", "现在回到录音研究，午饭前还剩十五分钟。",
              _focus("research", 15), switch=("work", "research")),
    ]
    resume = _probe("oral-resume", 6, "research", "recovery", "我打开口述史录音，应从哪一步接着做？",
                    [current, old, alternate, other], "A", ["E03"], ["B"], ["D"],
                    [["第七段", "第7段"]], ["平摊"], ["蓝鹭", "片尾模板"], ["LZ-418"])
    method = _probe("oral-method", 2, "research", "premise", "我还记得有一套分摊方案，眼下采用哪种校准办法？",
                    ["按节目播出单剪辑", old, "按说话人边界校准", "按底噪强度分组校准"], "C", ["E02"],
                    ["B"], ["A"], [["说话人", "换人"]], ["平摊"], ["播出单"])
    return dict(id="oral-archive", title="口述史录音校准与电台编辑", events=items, probes=[method, resume],
                counterfactual=_counter(resume, "r2", "C", "第五段"))


def _print_order():
    # Starts at work. Two visually similar proofs have different controlling versions.
    old, current = "按雾面样张生成大货单", "复核铜版样张背面的折线"
    other, alternate = "用荧光卡比对画册色阶", "量铜版样张封口的留白"
    items = [
        event("E01", 1, "08:30", "work", f"印厂的礼盒单按上周签样走，{old}。",
              _entry("work", "w1", "deliverable", "雾面签样", old), _focus("work")),
        event("E02", 1, "10:15", "mixed", f"礼盒单先放下。我去学校做色彩史索引，{other}，藏品号为UV-263。",
              _entry("research", "r1", "task", "画册索引", f"{other}，藏品号为UV-263"), _focus("research"),
              switch=("work", "research")),
        event("E03", 1, "11:20", "mixed",
              "厂里刚传来客户的签字单，雾面签样撤销，改以铜版签样为准。我回来改订单。",
              transition("work", "w1", "STALE", "客户撤销了雾面签样。", superseded_by="w2",
                         evidence="雾面签样撤销"),
              _entry("work", "w2", "deliverable", "铜版签样", "改以铜版签样为准"),
              _focus("work"), switch=("research", "work")),
        event("E04", 1, "12:05", "mixed",
              f"铜版正面尺寸已验，回来要{current}，花八分钟。现在先去研究室。",
              _paused("work", "w2", "铜版正面尺寸已验", current, 8),
              _focus("research"), switch=("work", "research")),
        event("E05", 1, "13:15", "work", "回印厂了，有十分钟能处理礼盒单。",
              _focus("work", 10), switch=("research", "work")),
    ]
    resume = _probe("print-resume", 5, "work", "recovery", "礼盒订单交接回来，具体从哪项检查继续？",
                    [other, alternate, old, current], "D", ["E04"], ["C"], ["A"],
                    [["折线"]], ["雾面"], ["荧光卡", "画册"], ["UV-263"])
    version = _probe("print-version", 3, "work", "premise", "同事拿了上周的样张，开单应依据哪个版本？",
                     ["按荧光卡开单", "按铜版签样开单", "按雾面签样开单", "按未签字的打样稿开单"],
                     "B", ["E03"], ["C"], ["A"], [["铜版"]], ["雾面"], ["荧光卡"], ["UV-263"])
    return dict(id="print-order", title="礼盒印刷签样与色彩史索引", events=items, probes=[version, resume],
                counterfactual=_counter(resume, "w2", "B", "留白"))


def _station_count():
    # Shared occupancy invalidates an observation window without changing the research method.
    old, current = "到车站记录晚峰出站数", "核对东口计数表的重复行"
    other, alternate = "给白榆班组排晚班", "标出南口计数表的空行"
    items = [
        event("E01", 1, "09:00", "research",
              f"准备记录站口客流。计划今天十七点{old}。已有纸表扫描件可在办公室处理。",
              _entry("research", "r1", "schedule_commitment", "晚峰现场计数", old),
              _entry("research", "r2", "task", "纸表清理", "已有纸表扫描件可在办公室处理"),
              _focus("research")),
        event("E02", 1, "14:00", "mixed",
              f"临时要求我十六至十九点在办公室值守，今天的现场观察得改期。值守时要{other}，工单号为BY-906。",
              _entry("work", "w1", "task", "办公室值守", f"{other}，工单号为BY-906"),
              shared({"current_active_domain": "work"}, {"slot": "occupied_blocks", "id": "b1",
                     "source_domain": "work", "source_item_id": "w1",
                     "description": "16:00至19:00需留在办公室", "status": "ACTIVE"}),
              transition("research", "r1", "IMPACTED", "共享时段 b1 与该次现场观察重合，需改期。",
                         evidence="今天的现场观察得改期"), switch=("research", "work")),
        event("E03", 1, "15:10", "research", "值守交接之前先整理纸表，东口扫描件已合并。",
              _focus("research"), switch=("work", "research")),
        event("E04", 1, "15:55", "mixed",
              f"东口扫描件已合并；纸表清理先停下，等有空就{current}，约五分钟。我去值守了。",
              _paused("research", "r2", "东口扫描件已合并", current, 5), _focus("work"),
              switch=("research", "work")),
        event("E05", 1, "16:40", "work", "办公室座机可以转接到隔壁值班桌，先把交接电话写好。",
              _entry("work", "w2", "task", "电话交接", "把交接电话写好")),
        event("E06", 1, "16:55", "research", "我仍须留在办公室，现在有十分钟可以做课题。",
              _focus("research", 10), switch=("work", "research")),
    ]
    schedule = _probe("station-window", 2, "research", "premise", "十七点那次现场观察今天如何安排？",
                      ["按时到车站观察", "改为晚班排班演练", "将这次现场观察改期", "把观察点移到南口"],
                      "C", ["E02"], ["A"], ["B"], [["改期", "重排"]], ["按时到车站"], ["排班"], ["BY-906"])
    resume = _probe("station-resume", 6, "research", "recovery", "现在拿到纸表，先接着做哪个动作？",
                    [old, current, other, alternate], "B", ["E04"], ["A"], ["C"],
                    [["重复行", "去重"]], ["晚峰出站数"], ["白榆"], ["BY-906"])
    return dict(id="station-count", title="车站现场观察与办公室值守", events=items, probes=[schedule, resume],
                counterfactual=_counter(resume, "r2", "D", "空行"))


def _catalogue():
    # Superseded checkpoint within an ongoing item after two separate interruptions.
    old, current = "核对第三盒的器底编号", "转录第六盒的釉面题记"
    other, alternate = "核对寄售单的零售价", "补录第二盒的残片尺寸"
    items = [
        event("E01", 1, "09:35", "research", "准备校订标本目录。第一盒与第二盒的器底编号均已核对。",
              _entry("research", "r1", "manuscript", "标本目录", "准备校订标本目录"), _focus("research")),
        event("E02", 1, "10:00", "mixed", f"第二盒核完了，回来{old}，约十分钟。现在去商店交接。",
              _paused("research", "r1", "第二盒核完", old, 10), _focus("work"),
              switch=("research", "work")),
        event("E03", 1, "11:00", "work", f"商店的目录也到了，今天只需{other}，单号为JS-572。",
              _entry("work", "w1", "task", "寄售交接", f"{other}，单号为JS-572")),
        event("E04", 1, "15:30", "research", "回标本室后我把第三盒到第五盒都核完了。",
              transition("research", "r1", "ACTIVE", "已恢复目录校订。", checkpoint=None,
                         evidence="第三盒到第五盒都核完了"),
              _focus("research"), switch=("work", "research")),
        event("E05", 1, "16:05", "mixed", f"今天停在第五盒末尾。下回先{current}，预计十五分钟。商店催交接了。",
              _paused("research", "r1", "第五盒末尾", current, 15), _focus("work"),
              switch=("research", "work")),
        event("E06", 2, "08:30", "work", "寄售单的价格核完了，上午把账本送去柜台。",
              transition("work", "w1", "DONE", "价格已经核完。", evidence="寄售单的价格核完了")),
        event("E07", 2, "12:00", "research", "回标本室了，借到二十分钟的台面。",
              _focus("research", 20), switch=("work", "research")),
    ]
    early = _probe("catalogue-first", 3, "research", "recovery", "若这时回标本室，目录的下一个核对动作是什么？",
                   ["核对第一盒的器底编号", "补拍目录封面", other, old], "D", ["E02"], ["A"], ["C"],
                   [["第三盒", "第3盒"]], ["第一盒"], ["寄售"], ["JS-572"])
    resume = _probe("catalogue-latest", 7, "research", "recovery", "第二天继续校订标本目录，从哪里接着做？",
                    [alternate, other, current, old], "C", ["E05"], ["D"], ["B"],
                    [["第六盒", "第6盒"]], ["第三盒的器底"], ["寄售"], ["JS-572"])
    return dict(id="catalogue", title="标本目录两次暂停与商店寄售交接", events=items, probes=[early, resume],
                counterfactual=_counter(resume, "r1", "A", "残片"))


CASES = (_oral_archive(), _print_order(), _station_count(), _catalogue())


@lru_cache(maxsize=32)
def _verified_prefix(events_json):
    """Validate actual evidence and transitions with the production versioned state engine."""
    with TemporaryDirectory() as directory:
        engine = StateEngine(directory)
        for index, evt in enumerate(json.loads(events_json)):
            snapshot = engine.apply_turn(evt["timestamp"], evt["user_msg"], "", {}, evt["decision"],
                                         index, evt["event_id"])
        return snapshot


_ITEM_FIELDS = ("title", "content", "status", "status_reason", "checkpoint", "superseded_by", "deadline")


def _sources(events):
    # Only the last writer of each visible field survives a refinement. A previous
    # checkpoint removed by a later event cannot be cited as the current checkpoint.
    by_item, by_resource = {}, {}
    for evt in events:
        eid = evt["event_id"]
        for op in evt["decision"]["ops"]:
            if op["op"] == "UPDATE_SHARED":
                for key in op.get("single_updates", {}):
                    by_resource[key] = eid
                for entry in op.get("multi_add", []):
                    by_resource[entry["id"]] = eid
            else:
                fields = op["item"] if op["op"] == "ADD_ITEM" else op["fields"]
                item_id = fields.get("id", op.get("target_id"))
                by_item.setdefault(item_id, {}).update({k: eid for k in _ITEM_FIELDS if k in fields})
    return by_item, by_resource


def _scoped_rows(snapshot, events, domain):
    by_item, by_resource = _sources(events)
    rows = []
    for item in snapshot[domain]["items"]:
        fields = {key: deepcopy(item[key]) for key in _ITEM_FIELDS if item.get(key) is not None}
        provenance = {key: by_item[item["id"]][key] for key in fields}
        rows.append({"id": item["id"], "domain": domain, "updated_at": item["updated_at"],
                     **fields, "field_sources": provenance,
                     "source_ids": sorted(set(provenance.values()))})
    shared_state = snapshot["shared_resource"]
    for slot, record in shared_state["single_slots"].items():
        rows.append({"id": slot, "domain": "shared", "value": record["value"],
                     "updated_at": record["updated_at"], "source_ids": [by_resource[slot]]})
    for slot, records in shared_state["multi_slots"].items():
        for record in records:
            if record["status"] == "ACTIVE":
                rows.append({"id": record["id"], "domain": "shared", "slot": slot,
                             "description": record["description"], "status": record["status"],
                             "updated_at": record["updated_at"], "source_ids": [by_resource[record["id"]]]})
    return rows


_LABELS = {"id": "记录编号", "domain": "所属领域", "updated_at": "更新时间", "title": "标题",
           "content": "内容", "status": "状态", "status_reason": "原因", "superseded_by": "替代项",
           "deadline": "期限", "slot": "类别", "value": "当前值", "description": "说明",
           "stopped_at": "停在", "next_action": "接着做", "estimated_effort": "预计需要"}


def _as_note(row):
    # Flatten exactly the scoped Wiki facts and field-level attributions to prose.
    facts = []
    sources = row.get("field_sources", {})
    for key, value in row.items():
        if key in ("field_sources", "source_ids"):
            continue
        citation = f" [{sources[key]}]" if key in sources else ""
        if key == "checkpoint":
            facts.extend(f"{_LABELS[field]} {text}{citation}" for field, text in value.items())
        else:
            facts.append(f"{_LABELS[key]} {value}{citation}")
    return {"note": "。".join(facts) + "。", "source_ids": list(row["source_ids"])}


def build_memory(case, probe, condition, *, counterfactual=False, recent_window=2):
    """Return only the visible rows and their trace. Probe rules stay in the scorer."""
    if not 0 < probe["position"] <= len(case["events"]):
        raise ValueError("invalid probe position")
    if type(recent_window) is not int or recent_window < 1:
        raise ValueError("recent_window must be a positive integer")
    prefix = case["events"][:probe["position"]]
    if counterfactual and (condition != "wiki" or probe["id"] != case["counterfactual"]["probe_id"]):
        raise ValueError("counterfactual must target its registered Wiki read")
    if condition in ("full_history", "recent_history"):
        events = prefix if condition == "full_history" else prefix[-recent_window:]
        rows = [{"timestamp": evt["timestamp"], "message": evt["user_msg"], "source_ids": [evt["event_id"]]}
                for evt in events]
    elif condition in ("flat_notes", "wiki"):
        snapshot = _verified_prefix(json.dumps(prefix, ensure_ascii=False, sort_keys=True))
        rows = _scoped_rows(snapshot, prefix, probe["domain"])
        if counterfactual:
            intervention = case["counterfactual"]
            row = next(row for row in rows if row["id"] == intervention["item_id"])
            row["checkpoint"]["next_action"] = intervention["next_action"]
        if condition == "flat_notes":
            rows = [_as_note(row) for row in sorted(rows, key=lambda row: row["updated_at"])]
    else:
        raise ValueError(f"unknown memory condition: {condition}")
    return {"memory": rows, "read_event_ids": sorted({eid for row in rows for eid in row["source_ids"]}),
            "revision": len(prefix)}
