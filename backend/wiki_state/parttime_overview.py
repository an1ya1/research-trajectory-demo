"""Keep a project's current summary consistent with its adjudicated child items."""

import re
import unicodedata

from .state_engine import DOMAINS, _time


ADJUDICATE_OVERVIEW = """
active_project 的 content 是当前项目总览，反映子条目变更后的状态。用户明确启动具名课题时，使用同一课题的
active_project 单值条目，title 取稳定课题名称。请将同项目新建的实验方案、写作里程碑、执行窗口等子条目用可选字段
item.project_id 指向该域对应 active_project 的 ID；已有归属沿用，独立事项不用强行挂到别的项目。
每当同一项目的 experiment_plan 从 ACTIVE/PAUSED 变为 STALE，或时间安排/交付节点变为 IMPACTED，
在同一批 ops 中增加 REFINE_ITEM，target_id 是该 active_project。fields 只需 content：
用一段简短的当前进度覆盖原字段，写明仍有效的具名实验方案、已有进展和未完目标；移除已废弃方法的名称、
代号和失效的具体时刻/窗口。有受影响的时间子项才写相应窗口或交期待重排；仅替换实验方法时，
分别核对执行时段与交付子项。它们仍然 ACTIVE/PAUSED 且没有重排证据时，总览保留有效安排，
或仅简述未完目标，禁止暗示它们已延期、受影响、待重排。具体历史及因果保存在子条目。
工作经共享资源打到科研节点时也做这一次 REFINE_ITEM，fields 严格只含 content。只有子条目的 status_reason
保留通知、差旅及业务事件、原时段。父卡只交代科研自身当前进展和需要重新安排的目标，省略已失效
时段的具体日期、星期、早晚及时刻；不要在父卡引用工作原话、业务术语或其他领域待办。"""

_LIVE = {"ACTIVE", "PAUSED"}
_TIMED = {"schedule_commitment", "writing_milestone", "milestone"}
_IDENTIFIERS = re.compile(r"(?:方案|方法|路线)\s*[A-Za-z0-9]+|[a-zA-Z][a-zA-Z0-9_-]{2,}")
_RESCHEDULE = re.compile(r"待.{0,6}(?:定|排|调|议|确认)|重.{0,4}(?:排|定|约)|顺延|延期|延后|调整|改期|"
                         r"受.{0,2}影响|失效|无法|不再|另.{0,3}(?:排|约|定)|IMPACTED", re.I)
_NAMED_PROJECT = re.compile(r"(?:推进|启动|开展|开始|立项|负责)[^，。；！？]{0,32}"
                            r"(?:《[^》]+》|论文第[一二三四五六七八九十百\d]+章|名为[“「].+?[”」])")
_TIMING = re.compile(r"排期|安排|日[期程]|时[间段限]|期限|截止|窗口|交[稿期付]|节点|里程碑|计划")
_CHANGED_TIMING = re.compile(r"待(?:重新)?(?:重排|调整|定|排期|确认|协商)|重排|重新(?:排期|安排|确定)|"
                             r"改期|延期|推迟|顺延|延后|推后|暂缓|作废|失效|受(?:到)?影响|无法(?:履行|执行)|"
                             r"另(?:行)?(?:安排|排期|约定)|impacted")
_NEGATED_CHANGE = re.compile(r"(?:未(?:曾|被)?|无须|无需|不(?:必|用|需|会|受)|没有|并无)(?:重新)?"
                             r"(?:受(?:到)?影响|影响|改期|延期|推迟|顺延|延后|重排|调整|失效|作废|安排|排期)")


def _claims_reschedule(text):
    for clause in re.split(r"[，。；！？;\n]", _compact(text)):
        if _TIMING.search(clause) and _CHANGED_TIMING.search(_NEGATED_CHANGE.sub("", clause)):
            return True
    return False


def _compact(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text)).casefold()


def _names(row):
    title = row["title"]
    names = [title, *_IDENTIFIERS.findall(title), *re.findall(r"[《「“]([^》」”]+)[》」”]", title)]
    return {_compact(n) for n in names if n}


def _contains(text, term):
    end = r"(?![a-z0-9])" if term[-1].isascii() and term[-1].isalnum() else ""
    return re.search(re.escape(term) + end, text) is not None


def _schedule_clocks(row):
    window = row.get("window") or {}
    times = (row.get("deadline"), window.get("start"), window.get("end"))
    moments = [_time(value) for value in times if value]
    return {(m.hour, m.minute) for m in moments}


def _chinese_number(n):
    digits = "零一二三四五六七八九"
    if n < 10:
        return digits[n]
    tens, ones = divmod(n, 10)
    return (digits[tens] if tens != 1 else "") + "十" + (digits[ones] if ones else "")


def _mentions_clock(summary, h, m):
    if re.search(rf"(?<!\d)0?{h}:{m:02}(?!\d)", summary):
        return True
    hour = rf"(?:0?{h}|{_chinese_number(h)})"
    if m:
        minute = rf"(?:0?{m}|{_chinese_number(m)})分?" + (r"|半" if m == 30 else "")
    else:
        minute = r"(?:整|正|零分|00分)?(?![零一二三四五六七八九十\d半刻])"
    return bool(re.search(rf"(?<![\d零一二三四五六七八九十]){hour}[点时](?:{minute})", summary))


def _daypart(row):
    start = row.get("deadline") or (row.get("window") or {}).get("start")
    if not start:
        return None
    stamp = _time(start)
    period = (r"(?:凌晨|深夜)" if stamp.hour < 5 else r"(?:上午|早晨|早上|一早|早)" if stamp.hour < 12
              else r"(?:下午|午后|中午)" if stamp.hour < 18 else r"(?:晚间|晚上|傍晚|晚)")
    day = "一二三四五六日"[stamp.weekday()]
    return rf"(?<!下)(?<!下个)(?:周|星期|礼拜){'[日天]' if day == '日' else day}{period}"


def validate_overview(before, after, extraction, decision, turn=None):
    """Validate actual transitions after all ops, returning precisely the permitted parent refresh IDs."""
    allowed = set()
    for domain in DOMAINS:
        rows = after[domain]["items"]
        projects = [r for r in rows if r["slot"] == "active_project"]
        active = next((r for r in projects if r["status"] in _LIVE), None)
        if not active:
            slots = {c["slot"] for c in extraction.get("state_candidates", []) if c["target_domain"] == domain}
            established_project = (domain == "research" and turn and _NAMED_PROJECT.search(turn["user"])
                                   and "experiment_plan" in slots and "writing_milestone" in slots)
            if not projects and ("active_project" in slots or established_project):
                raise ValueError("本轮已明确启动具名课题并规划子项，请用 ADD_ITEM 建立该项目的 active_project 总览。")
            continue
        pid = active["id"]
        old = {r["id"]: r for r in before[domain]["items"]}
        legacy = len(projects) == 1 and not any("project_id" in r for r in old.values())
        children = [r for r in rows if r["slot"] != "active_project" and
                    (r.get("project_id") == pid or (legacy and r["id"] in old and "project_id" not in r))]
        if pid not in old and turn and _NAMED_PROJECT.search(turn["user"]):
            for r in rows:
                if (r["id"] not in old and r["slot"] in (_TIMED | {"experiment_plan"})
                        and r["status"] in _LIVE and "project_id" not in r):
                    raise ValueError(f"本轮明确建立课题和子项。请在同项目子项 {r['id']} 的 ADD_ITEM.item 写入 project_id={pid}。")
        retired = [r for r in children if r["slot"] == "experiment_plan" and r["status"] == "STALE"
                   and old.get(r["id"], {}).get("status") in _LIVE]
        impacted = [r for r in children if r["status"] == "IMPACTED"
                    and (r["slot"] in _TIMED or r.get("deadline") or r.get("window"))]
        changed = bool(retired or any(old.get(r["id"], {}).get("status") != "IMPACTED" for r in impacted))
        edits = [o for o in decision["ops"] if o.get("domain") == domain and o.get("target_id") == pid
                 and o["op"] == "REFINE_ITEM" and o.get("fields", {}).get("content")]
        if not changed and not edits:
            continue
        if changed and pid in old and (not edits or _compact(old[pid]["content"]) == _compact(active["content"])):
            raise ValueError(f"子项状态已变更；请在同一批增加 REFINE_ITEM {pid} 并更新 fields.content。")
        for r in retired:
            successor = r.get("superseded_by")
            if successor and not any(child["id"] == successor for child in children):
                raise ValueError(f"替换原方案 {r['id']} 的 {successor} 必须保留同项目的 project_id={pid}。")
        summary = _compact(active["content"])
        plans = [r for r in children if r["slot"] == "experiment_plan" and r["status"] in _LIVE]
        live_names = {n for r in plans for n in _names(r)}
        for r in children:
            if r["slot"] == "experiment_plan" and r["status"] == "STALE":
                stale = [n for n in _names(r) - live_names if _contains(summary, n)]
                if stale:
                    raise ValueError(f"{pid} 当前总览仍含退役方法 {stale}。请仅保留在用方法。")
        if live_names and not any(_contains(summary, n) for n in live_names):
            raise ValueError(f"{pid} 的当前总览须用技术名称或代号标出在用方案：{[r['title'] for r in plans]}。")
        if not impacted and _claims_reschedule(summary):
            timed = [r for r in children if r["slot"] in _TIMED or r.get("deadline") or r.get("window")]
            changed_timing = any(r["id"] in old and (
                (r["status"] == "STALE" and old[r["id"]]["status"] in _LIVE)
                or any(r.get(k) != old[r["id"]].get(k) for k in ("window", "deadline"))) for r in timed)
            if not changed_timing:
                raise ValueError(f"{pid} 的时间子项没有受影响、撤销或调整时段。请保留原有效安排，"
                                 "不要在总览中写交期或窗口待重排。")
        if impacted:
            if not _RESCHEDULE.search(summary):
                raise ValueError(f"{pid} 总览须交代受影响节点需要重排。")
            live_clocks = set().union(*(_schedule_clocks(r) for r in children if r["status"] in _LIVE))
            retired_clocks = set().union(*(_schedule_clocks(r) for r in children if r["status"] == "IMPACTED"))
            for h, m in retired_clocks - live_clocks:
                if _mentions_clock(summary, h, m):
                    raise ValueError(f"{pid} 的总览残留已受影响节点的 {h:02}:{m:02}；详细旧时段保存在子项中。")
            live_periods = {_daypart(r) for r in children if r["status"] in _LIVE}
            for period in {_daypart(r) for r in impacted} - live_periods - {None}:
                if re.search(period, summary):
                    raise ValueError(f"{pid} 当前总览仍引用已失效的周内执行时段。仅保留目标及当前排期状态。")
        if changed and edits:
            allowed.add(pid)
    return allowed
