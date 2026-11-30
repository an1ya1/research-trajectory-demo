"""Keep the observed trigger of a cross-domain impact separate from execution times."""

import re

from .state_engine import _time, window_bounds


ADJUDICATE_CAUSE = """
跨域事实首次使任一条目变为 IMPACTED 时，为该条目的 status_reason 交代「何时得知、为何临时改变、
何时执行、后续占用与预计何时可恢复」。impact_source.recorded_at 是用户报告的时刻，切勿用发车、
开会或次日到场的时刻冒充最初获知时刻。若原话明确事件发生在更早时间，保留该原话并区分记录时间。
为每个新受影响的目标在返回对象顶层的 impact_causes 中填写依据，例如 {"条目ID":[1,3,5]}。
数字是 impact_source.clauses 中该次触发的原话编号，依次选出接到通知/派遣等起因、相应执行占用与
多段行程中的次日到场、预计返回。只选与该事件相关的必要语句，跳过客户标识、内部技术和事故细节。
同一事件同时挤占多个目标时，每个目标都引用同一发起安排及主要执行占用，保留该次事件完整后续行程；
不同事件单独引用，不能因来自同一通通知而混并。
没有新的跨域失效时可省略 impact_causes；后续入住、网络等新观察补充原 status_reason，不改变首次触发。
未知的发生时刻不要补造，边界估计不能当成已约定的精确结束时间。
"""

_REPORTED = re.compile(r"接到|收到|获知|告知|通知|临时|临近才|紧急|突发|突然|派我|被派|指派|调派|要求我|安排我|让我")
_ASSIGNMENT = re.compile(r"派我|被派|指派|调派|要求我|安排我|让我|临时.{0,8}(?:开会|出差|加班|改期|增派|调度)")
_INCIDENT = re.compile(r"故障|宕机|因|中断|停电|取消|变更|推迟|提前|受阻|受损|崩了|告警")
_APPROX_RETURN = re.compile(r"(?:预计|可能|估计|大约|最早|才).{0,35}(?:回来|返程|返回|抵达|到家|结束)")
_CLOCK = re.compile(r"(?<!\d)([01]?\d|2[0-3])[:：]([0-5]\d)")
_ORIGIN = "首次跨域触发记录（"
_SPLIT = "。裁决依据："


def cause_context(turn, extraction=None):
    """Number original clauses so the adjudicator can reference exact evidence without retyping it."""
    if extraction is not None and not any(
            c.get("target_domain") == "shared_resource" or c.get("potential_invalidation")
            for c in extraction["state_candidates"]):
        return {}
    moment = _time(turn["timestamp"])
    hour = moment.hour
    period = "凌晨" if hour < 6 else "上午" if hour < 12 else "中午" if hour < 14 else "下午" if hour < 18 else "晚上"
    weekday = "周" + "一二三四五六日"[moment.weekday()]
    clauses = [s.strip() for s in re.split(r"[，,。！？!?；;\n]+", turn["user"]) if s.strip()]
    return {"recorded_at": turn["timestamp"], "weekday_period": weekday + period,
            "clauses": {str(i): s for i, s in enumerate(clauses, 1)}}


def _linked_citations(decision, before, extraction, turn, source):
    """Share citations only across siblings citing the same notice and concrete occupancy."""
    mapping = decision.get("impact_causes")
    if not isinstance(mapping, dict) or len(mapping) < 2:
        return {}
    clauses = cause_context(turn)["clauses"]
    notices = {int(i) for i, text in clauses.items() if _REPORTED.search(text)}
    assignments = {int(i) for i, text in clauses.items() if _ASSIGNMENT.search(text)}
    active_blocks = [c["evidence"] for c in extraction["state_candidates"]
                     if c["slot"] == "occupied_blocks" and c.get("window")
                     and c.get("occupancy_status", "ACTIVE") == "ACTIVE"]
    concrete = {int(i) for i, text in clauses.items() if _CLOCK.search(text)
                and any(text in quote or quote in text for quote in active_blocks)}
    groups = {}
    for op in decision["ops"]:
        if not isinstance(op, dict) or op.get("op") != "UPDATE_STATUS":
            continue
        fields = op.get("fields")
        if not isinstance(fields, dict) or fields.get("status") != "IMPACTED":
            continue
        domain, key = op.get("domain"), op.get("target_id")
        if domain not in ("research", "work") or domain == source:
            continue
        if not any(r["id"] == key and r["status"] != "IMPACTED" for r in before[domain]["items"]):
            continue
        refs = mapping.get(key)
        if not isinstance(refs, list) or not all(type(i) is int and str(i) in clauses for i in refs):
            continue
        refs = set(refs)
        triggers = frozenset(assignments & refs or notices & refs)
        if not triggers:
            continue
        # A second notice denotes a different/composite event. Its extra legs
        # cannot migrate to a target citing just the first notice.
        for occupancy in concrete & refs:
            groups.setdefault((triggers, occupancy), []).append((key, refs))
    linked = {}
    for siblings in groups.values():
        if len(siblings) > 1:
            citations = set.union(*(refs for _, refs in siblings))
            for key, _ in siblings:
                linked.setdefault(key, set()).update(citations)
    return linked


def _evidence(decision, key, turn, extraction, reason, linked):
    context = cause_context(turn)
    clauses = context["clauses"]
    mapping = decision.get("impact_causes")
    refs = mapping.get(key) if isinstance(mapping, dict) else None
    if not isinstance(refs, list) or not refs or any(type(i) is not int or str(i) not in clauses for i in refs):
        raise ValueError(f"新跨域失效 {key} 需在顶层 impact_causes 提供本轮起因及占用的原话编号数组。")
    selected_ids = set(refs) | linked.get(key, set())
    selected = [clauses[str(i)] for i in sorted(selected_ids)]
    only_execution_times = all((_CLOCK.search(s) or _APPROX_RETURN.search(s))
                               and not (_REPORTED.search(s) or _INCIDENT.search(s)) for s in selected)
    if only_execution_times and any(_REPORTED.search(s) for s in clauses.values()):
        raise ValueError(f"impact_causes[{key}] 遗漏本轮获知事件/安排的起因，不能只选执行时段。")

    # A trip can have several blocks with one source task. Keep their explicit
    # times and estimated return even when only one block overlaps this target.
    blocks = [b for op in decision["ops"] if isinstance(op, dict) and op.get("op") == "UPDATE_SHARED"
              for b in op.get("multi_add", []) if isinstance(b, dict) and b.get("slot") == "occupied_blocks"
              and b.get("source_item_id") and b.get("window") and b.get("status", "ACTIVE") == "ACTIVE"]
    refs_in_reason = set(re.findall(r"[A-Za-z0-9_.:-]+", reason))
    sources = {b["source_item_id"] for b in blocks if {b["id"], b["source_item_id"]} & refs_in_reason}
    linked_windows = {window_bounds(b["window"]) for b in blocks if b["source_item_id"] in sources}
    for c in extraction["state_candidates"]:
        if c["slot"] != "occupied_blocks" or c.get("occupancy_status", "ACTIVE") != "ACTIVE":
            continue
        quote = c["evidence"]
        group = c.get("window") and window_bounds(c["window"]) in linked_windows
        if not group and not any(s in quote or quote in s for s in selected):
            continue
        for i, text in clauses.items():
            if (text in quote or quote in text) and (_CLOCK.search(text) or _APPROX_RETURN.search(text)):
                selected_ids.add(int(i))
    selected = [clauses[str(i)] for i in sorted(selected_ids)]
    return f"{_ORIGIN}{context['recorded_at']}，{context['weekday_period']}）：" + "，".join(selected)


def retain_impact_causes(decision, before, extraction, turn):
    """Bind the model's cited source clauses to its ops before projection and journaling."""
    source = extraction.get("detected_domain")
    if source not in ("research", "work"):
        source = turn["domain_hint"]
    linked = _linked_citations(decision, before, extraction, turn, source)
    for op in decision["ops"]:
        if not isinstance(op, dict) or op.get("op") != "UPDATE_STATUS":
            continue
        fields, target, domain = op.get("fields"), op.get("target_id"), op.get("domain")
        if not isinstance(fields, dict) or fields.get("status") != "IMPACTED" or domain not in ("research", "work"):
            continue
        previous = next((row for row in before[domain]["items"] if row["id"] == target), None)
        if previous is None:
            continue  # project_ops reports unknown targets.
        reason = fields.get("status_reason")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError(f"IMPACTED 条目 {target} 缺少具体 status_reason。")
        old_reason = previous.get("status_reason", "")
        if previous["status"] == "IMPACTED" and old_reason.startswith(_ORIGIN) and _SPLIT in old_reason:
            origin = old_reason.partition(_SPLIT)[0]
        elif previous["status"] != "IMPACTED" and domain != source:
            origin = _evidence(decision, target, turn, extraction, reason, linked)
        else:
            continue
        if reason.startswith(_ORIGIN) and _SPLIT in reason:
            reason = reason.partition(_SPLIT)[2]
        fields["status_reason"] = origin + _SPLIT + reason
