"""Projected read views and a durable validation retry budget for the weekly state agent."""

from hashlib import sha256
from datetime import date, timedelta
import json
import re
import unicodedata

from .deepseek_client import DeepSeekError
from .parttime_access import ACCESS_DESCRIPTIONS
from .state_engine import _time, window_bounds


ROUTE_SCOPE = """
另返回 resource_scope。纯粹列出科研进展、技术指标或导师同步清单时填 progress；
起草发给外部收件人的交付/延期消息时填 external；自己安排下一步、核实旧计划可行性时填 planning。"""

ANSWER = """按 user_query 生成自然中文，返回 JSON {"final_response":"完整回复"}。items 是当前可执行的目标域条目。
matched_premises 是由当前问题明确命中的旧前提。仅在命中时纠正该对象并说明何时、为何被替代，
指出有效接续项；禁止为失效方法调参。affected_deliverables 是交付约束，不能当作仍能照常兑现的计划。
凡汇报科研进度或恢复科研工作，直接写当前生效实验方案的具体名称，以及与问题有关的运行位置、折数、
量化表现、写作断点和待补工作。说明最近一次观测的日期和已提交的运行位置。缺少更新时，
明确当前运行或完成情况仍待查日志，不能把最后一次后台状态当作现在已确认仍在运行或已完成。
给本人安排下一步时，简述哪些当前地点、网络、精力或下一次到场的具体时间限制了这一步；
计划以最新的实地环境和仍待验证的任务状态为准。询问旧计划能否执行时，解释
实际挤占它的事件、起止时段和受影响的各个窗口。不要将已经发生的出发、到达说成未来动作。
同步科研清单只列科研内容，不带其他域事项或排除声明。草拟给外部收件人的消息时直接给出可发送正文，
在正文内写清具名方案、运行状态和论文产出。对已 IMPACTED 的交稿节点，明确提出顺延并给出
完整稿的具体新交付窗口，依据资源恢复时间留出核指标和撰写的时间，写成建议或预计，不用待定措辞代替。
对导师如需说明工作占用，只可用不涉及具体事由的笼统表述；严禁编造未在记录中发生的事由，
不透露具体公司项目、地名、客户、技术或现场安排。
资源引用可以作为背景。selected_ids 可省略；如写，只列实际选用的 items ID。"""

EXTERNAL_DRAFT = """
给导师的正文默认只写当前采用的方法、已观察到的绝对技术结果及待核工作。不主动回顾、点名
或借历史方案作比较。明确写出上次已提交运行的时间和位置，完成情况待核。
交期优先采用 YYYY-MM-DD 加时段或时刻，不用附星期。若写星期，请逐一核对提供的日历。"""

RECOVERY_SCOPE = """
如果用户切回一个领域，想恢复进度并请你建议接下来先做什么，resource_scope 返回 recovery。
与核实既定方案、校验旧计划可行性区分；后两者仍选 planning。"""

CALENDAR_GUIDANCE = """
calendar 是按查询所在地日期计算的七天公历对照表（含今天）。涉及具体日期和星期时必须查表成对书写，
不得自行推算星期；表以外的日期使用明确的日期，单独叙述历史事实时可沿用有依据的相对称呼。"""

RECOVERY_OPENING = """
用户切回科研请求下一步建议时，正文直接以两个简短的肯定陈述句开头，每句用句号收束，省略标题和问候。
第一句只写具名有效方法、上次已提交运行的位置、写作已做到的步骤或比例；无需展开指标、流程及待办清单。
第二句只写当前的地点、资源条件及下一项硬约束的时间和安排。每句尽量在五十个汉字内，专有名称照写。
第三句再给适合当下的轻量行动。若只有早先的异步提交或运行记录，只陈述上次的提交事实与位置。
缺少最新回执时，“尚未完成”“仍在运行”“已经跑完”都属于未证实的现况，不可据旧记录断言。
如需确认，可在行动中说明日志待核。"""

CURRENT_ONLY_DRAFT = """
面向外部收件人的进度消息正文只写当前方案和已知进展。必须逐字写出 items 中现行方案的具名名称
（含方法全名），并写明与问题有关的已完成步骤、成果存放位置和写作断点；不得用“质性研究方案”
“当前方案”等笼统称呼代替具名方法。严禁提及任何已废弃实现的名称、别名或代号，
包括用于性能对比、提醒排除或交代替换历史。可以报告指标变化的方向和幅度，以“较原先”表述。
在正文直接给出有依据的完整稿新交付窗口；如需提及工作约束，使用不涉及公司项目或客户细节的概括表述。"""


def calendar_dates(timestamp, days=7):
    first = _time(timestamp).date()
    return {d.isoformat(): "周" + "一二三四五六日"[d.weekday()]
            for d in (first + timedelta(days=i) for i in range(days))}


_DATE = r"(?:(\d{4})\s*[年/-]\s*)?(\d{1,2})\s*[月/-]\s*(\d{1,2})\s*[日号]?"
_DAY = r"(?:星期|礼拜|周)\s*([一二三四五六日天])"
_GAP = r"[\s（()），,、]*"
_DATE_THEN_DAY = re.compile(_DATE + _GAP + _DAY)
_DAY_THEN_DATE = re.compile(_DAY + _GAP + _DATE)
_TIME_GAP = (_GAP + r"(?:(?:凌晨|早上|上午|中午|下午|傍晚|晚上|早|晚)\s*)?"
             r"(?:\d{1,2}[:：]\d{2}(?:[:：]\d{2})?|\d{1,2}[时点](?:半|\d{1,2}分?)?)?" + _GAP)
_DATE_TIME_DAY = re.compile(_DATE + _TIME_GAP + _DAY)
_DAY_TIME_DATE = re.compile(_DAY + _TIME_GAP + _DATE)
_METHOD = re.compile(r"方案\s*[A-Za-z](?![A-Za-z0-9])|\b[A-Za-z]*[a-z][A-Z][A-Za-z0-9]*\b", re.ASCII)


def _calendar_errors(text, timestamp, calendar=None, *, allow_past=False):
    today = _time(timestamp).date()
    normalized = unicodedata.normalize("NFKC", text)
    problems = []
    forward, backward = (_DATE_TIME_DAY, _DAY_TIME_DATE) if calendar is not None else (_DATE_THEN_DAY, _DAY_THEN_DATE)
    pairs = [m.groups() for m in forward.finditer(normalized)]
    pairs += [(y, m, d, w) for w, y, m, d in backward.findall(normalized)]
    for y, m, d, w in pairs:
        when = date(int(y or today.year), int(m), int(d))
        if not y and (when - today).days < -180:
            when = when.replace(year=today.year + 1)
        if calendar is not None and when.isoformat() not in calendar:
            if allow_past and when < today:
                # v4：复述已发生事件的历史日期不受七天前瞻窗口限制，仍核对星期。
                if "一二三四五六日"[when.weekday()] != w.replace("天", "日"):
                    problems.append(f"{when.isoformat()} 与给出的星期不符，请只写日期及交付时段。")
                continue
            problems.append(f"{when.isoformat()} 超出七天日历范围，请只写日期。")
        elif "一二三四五六日"[when.weekday()] != w.replace("天", "日"):
            problems.append(f"{when.isoformat()} 与给出的星期不符，请只写日期及交付时段。")
    return problems


def check_calendar(text, timestamp, calendar, *, allow_past=False):
    problems = _calendar_errors(text, timestamp, calendar, allow_past=allow_past)
    if problems:
        raise ValueError(" ".join(problems))


_ADVICE = re.compile(r"(?:^|[，,:：；;])\s*(?:你(?:现在)?可以|建议|请先|最好|不妨|不建议|不要|别急|先(?:去|做|看|打开|登录|整理|列|写))")
_JOB_TOPIC = re.compile(r"实验(?:报告|表格)|写作|正文|段落|表头|基线数据|交稿|[初草文]稿|章节|提纲|"
                        r"(?P<job>任务|作业|\d+\s*折|训练|实验|后台|交叉验证|进程|队列|GPU|显卡|跑批)", re.I)
_LIVE_STATE = re.compile(r"(?:尚未|还没(?:有)?|仍未)(?:完全|全部)?(?:完成|跑完|结束)|未跑完|"
                         r"(?:仍(?:然)?|还|正)在(?:[^，。；]{0,15}?(?:跑|运行|训练))|已(?:经)?(?:全部)?(?:跑完|完成|结束)")
_UNCERTAIN = re.compile(r"是否|待查|待核|待确认|(?:不能|无法|尚未|尚不能)确认|未核实")
_HISTORICAL = re.compile(r"上次|当时|最后一次|最近一次|提交时|当日记录|原记录|上次观测")
_PRESENT = re.compile(r"当前|现在|此刻|目前|至今")


def check_recovery_opening(text, records, timestamp):
    """Check format and clearly unsupported *present* job assertions in a recovery opening."""
    opening = re.match(r"^\s*([^。！？!?\n]+)。\s*([^。！？!?\n]+)。\s*(\S)", text)
    if not opening or any(_ADVICE.search(s) for s in opening.groups()[:2]):
        raise ValueError("正文先用两个以句号收束的肯定事实句交代科研断点与环境。第三句再提出行动建议。")
    first, second = opening.groups()[:2]
    if any(len(re.sub(r"[\s]+|[A-Za-z0-9_.:-]+", "字", s)) > 85 for s in (first, second)):
        raise ValueError("开头两句过长。只留具名方法、提交位置、写作断点，以及当前环境与下个硬约束。")
    plans = [r for r in records if r.get("slot") == "experiment_plan" and r.get("status") in ("ACTIVE", "PAUSED")]
    if not plans or any(r.get("updated_at") and _time(r["updated_at"]) == _time(timestamp) for r in plans):
        return
    completed = any(re.search(r"(?:已经|已)(?:全部)?(?:跑完|完成|结束)", r.get("evidence", "")) for r in plans)
    for sentence in (first, second):
        about_job = False
        for clause in re.split(r"[，,；;]", sentence):
            for topic in _JOB_TOPIC.finditer(clause):
                about_job = topic.lastgroup == "job"
            assertion = _LIVE_STATE.search(clause)
            if not about_job or not assertion or _UNCERTAIN.search(clause):
                continue
            if _HISTORICAL.search(clause) and not _PRESENT.search(clause):
                continue
            if completed and assertion[0].startswith("已"):
                continue
            raise ValueError("开头将过去的实验记录写成了当前已完成、未完成或仍在运行的事实。"
                             "只陈述上次已提交的位置和已记录的写作断点，当前运行状态待核。")


def check_external_draft(text, timestamp, query, records, *, calendar=None, current_only=False,
                         allow_past=False):
    normalized = unicodedata.normalize("NFKC", text)
    problems = _calendar_errors(text, timestamp, calendar, allow_past=allow_past)
    historical = re.search(r"回顾|对比.{0,6}(?:新旧|旧方案)|回溯|方案沿革|替换过程", query) and not re.search(
        r"(?:不必|不要|不用|无需|别)(?:再)?(?:回顾|对比|回溯|提)", query)
    retired, current = set(), set()
    for row in records:
        if row.get("slot") != "experiment_plan":
            continue
        title = unicodedata.normalize("NFKC", row["title"])
        names = _METHOD.findall(title)
        if current_only:
            # Include plain identifiers, codenames in quotes, and literal Chinese method
            # names. Shared aliases present in a live title are excluded below.
            names += re.findall(r"(?:^|[：:（(])\s*([A-Za-z][A-Za-z0-9_-]{2,})", title)
            names += re.findall(r"[“「`《(]([^”」`》)]+)[”」`》)]", title)
            names += re.findall(r"(?:方案|代号)\s*(?:[A-Za-z][0-9_-][A-Za-z0-9_-]*|[甲乙丙丁戊己庚辛壬癸]|\d+)", title)
            names += re.findall(r"[：:]\s*(?:[A-Za-z][A-Za-z0-9_-]*\s+)?([\u3400-\u9fff]{2,})(?=\s|$|[（(])", title)
            names += re.findall(r"([\u3400-\u9fff]{2,8}(?:分析法|回归|编码|模型|检验|匹配))", title)
            names += [title]
        aliases = [re.sub(r"\s+", "", a).casefold() for a in names]
        if row["status"] == "STALE":
            retired.update(aliases)
        elif row["status"] in ("ACTIVE", "PAUSED"):
            current.update(aliases)
    for alias in retired - current:
        token = re.escape(alias).replace("方案", r"方案\s*")
        if (current_only or not historical) and re.search(
                r"(?<![a-z0-9])" + token + r"(?![a-z0-9])", normalized.casefold()):
            problems.append("面向外部的当前进度草稿包含退役方法名，请只报告当前方法和绝对结果。")
            break
    if problems:
        raise ValueError(" ".join(problems))


class QueryCheckpoint:
    """Preserve successful stages and the single validation retry across process restarts."""

    def __init__(self, client, directory, state, request, replace_file, *, version=2):
        identity = [state.get("revision"), client.model if hasattr(client, "model") else "",
                    request["timestamp"], request["user_query"]]
        self.version = version
        if version >= 3:
            identity.append(version)
        if version >= 5:
            identity.append("current-resource-views-v2")
        key = sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()
        self.path = directory / "read_checkpoints" / f"{key}.json"
        self.replace_file = replace_file
        self.request = getattr(client, "json_once_validated", client.json)
        self.data = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {
            "stages": {}, "validation_failures": [], "retry_used": False}

    def save(self):
        self.replace_file(self.path, json.dumps(self.data, ensure_ascii=False, indent=2) + "\n")

    def json(self, system, payload, *, validate):
        stage = payload["stage"]
        if stage in self.data["stages"]:
            return self.data["stages"][stage]
        if self.version >= 3 and stage == "answer":
            self.data["answer_calendar"] = payload["calendar"]
            self.save()
        errors = self.data["validation_failures"]
        while True:
            message = system
            if errors and errors[-1]["stage"] == stage:
                if self.data["retry_used"]:
                    raise DeepSeekError(f"本题已用尽一次格式校验重试（{stage}）：{errors[-1]['error']}")
                self.data["retry_used"] = True
                self.save()
                message += "\n须更正 JSON 格式或字段：" + errors[-1]["error"]
            try:
                result = self.request(message, payload, validate=validate)
            except ValueError as exc:
                errors.append({"stage": stage, "error": str(exc)})
                self.save()
                continue
            self.data["stages"][stage] = result
            self.save()
            return result


def selected_items(value, allowed, visible_resources):
    """Accept cosmetic aliases and disregard citations to resources as executable selections."""
    if value is None:
        return []
    if isinstance(value, str):
        value = re.split(r"[,，;；\s]+", value.strip()) if value.strip() else []
    if not isinstance(value, list) or any(not isinstance(i, str) for i in value):
        raise ValueError("selected_ids 可省略或填可执行条目 ID 数组")
    def normalize(identifier):
        return unicodedata.normalize("NFKC", identifier).strip().strip("`'\"[] ").casefold()
    canonical = {normalize(i): i for i in allowed}
    resources = {normalize(i) for i in visible_resources}
    result = []
    for raw in value:
        key = normalize(raw)
        if key in canonical:
            if canonical[key] not in result:
                result.append(canonical[key])
        elif key not in resources:
            raise ValueError("selected_ids 只允许当前可执行条目的 ID；无须选取时可省略此字段")
    return result


_WORKPLACE_DETAIL = re.compile(
    r"值班地点|值班室|示教室|机房|客户现场|驻场|公司|医院|科室|医务科|学院|学校|宿舍区|课题组机器|工作站")


_OCCUPATION_WINDOW = re.compile(
    r"(?:周|星期|礼拜)[一二三四五六日天]\s*\d{1,2}[:：]\d{2}\s*(?:至|到|-|—)\s*(?:周|星期|礼拜)?[一二三四五六日天]?\s*\d{1,2}[:：]\d{2}"
    r"|\d{1,2}[:：]\d{2}\s*(?:至|到|-|—)\s*\d{1,2}[:：]\d{2}")


def redact_external_constraint(description, *, keep_window=False):
    """外发脱敏层：保留网络/时间受限这一科研执行条件，隐去具体地点、单位与内部任务细节。

    口径（2026-11-30 定）：地点与网络受限属于应当穿透的资源约束，可以告知导师；
    具体排班、病历、客户、学生事务属于必须隔离的业务细节，不得穿墙。
    v5 增补（keep_window）：占用时段本身是应穿透的资源约束，保留"某时段被占用"的因果，
    仅去除是谁/哪个科室/什么业务造成的占用。
    """
    clauses = re.split(r"[，,；;。]", description)
    kept = []
    for clause in clauses:
        if not clause.strip():
            continue
        if re.search(r"内网|网络|连不上|无法连接|热点", clause):
            generic = re.sub(r"(?:急诊|门诊|病区|值班地点|值班室|示教室|机房|客户现场|驻场地点)", "当前所在地", clause)
            generic = re.sub(r"课题组机器|课题组工作站|工作站", "科研计算环境", generic)
            kept.append(generic.strip())
        elif keep_window and _OCCUPATION_WINDOW.search(clause):
            m = _OCCUPATION_WINDOW.search(clause)
            kept.append(f"{m.group(0)} 时段被既有安排占用")
        elif re.search(r"无法访问|受限|时间", clause) and not _WORKPLACE_DETAIL.search(clause):
            kept.append(clause.strip())
    return "；".join(kept) if kept else "当前科研执行条件受限，具体安排待恢复后确认"


SCHEDULE_CANDIDATE_GUIDANCE = """
schedule_candidates 保留原先因占用而搁置的备选安排。引用的占用已解除；
按题目时间、当前仍有效的约束和用户原有偏好选档。提出或起草约定时不能声称对方已确认。
"""


def _cites_id(reason, identifier):
    return identifier and re.search(r"(?<![A-Za-z0-9_.:-])" + re.escape(identifier)
                                    + r"(?![A-Za-z0-9_.:-])", reason)


def released_schedule_candidates(records, shared, timestamp):
    """Recover a local option when its cited occupancy closed before the intended window.

    Historical wiki status stays intact. A resource ID or the ID of its source can
    link a cause to an impacted record, including in older snapshots.
    """
    moment = _time(timestamp)
    slots = shared["multi_slots"]
    blocks = slots.get("occupied_blocks", [])
    active_windows = [window_bounds(b["window"]) for b in blocks if b["status"] == "ACTIVE" and b.get("window")]
    resources = [(slot, res) for slot, rows in slots.items() for res in rows]
    candidates = {}
    for row in records:
        if (row["status"] != "IMPACTED" or row["slot"] not in ("schedule_commitment", "writing_milestone")
                or row.get("superseded_by") or (row.get("deadline") and _time(row["deadline"]) <= moment)):
            continue
        reason = row.get("status_reason", "")
        if any(_cites_id(reason, slot) for slot in shared["single_slots"]):
            continue  # A separate, unstructured cause cannot be certified released.
        linked = [(slot, res) for slot, res in resources
                  if _cites_id(reason, res["id"]) or _cites_id(reason, res.get("source_item_id"))]
        if not linked or any(slot != "occupied_blocks" or res["status"] not in ("DONE", "STALE")
                             or not res.get("window") or (res.get("updated_at") and _time(res["updated_at"]) > moment)
                             for slot, res in linked):
            continue
        released = [window_bounds(res["window"]) for _, res in linked]
        if row.get("window"):
            start, end = window_bounds(row["window"])
            if not any(a < end and start < b for a, b in released):
                continue
            options = [(start, end)]
        else:
            # Old writing milestones may encode the alternatives only in their
            # local text. Never invent new bounds from that prose.
            options = released
        if any(a < moment or any(c < b and a < d for c, d in active_windows) for a, b in options):
            continue
        candidates[row["id"]] = {k: row[k] for k in ("id", "slot", "title", "content", "window", "deadline")
                                 if row.get(k)}
    return candidates


def project_resources(shared, domains, scope, timestamp, archived, causes, *, external_redaction=False,
                      keep_causal_description=False, current_resources=False):
    """Expose cross-domain time effects for planning and hide work detail in external drafts."""
    resources = {}
    moment = _time(timestamp)
    if scope == "planning":
        resources.update({k: v["value"] for k, v in shared["single_slots"].items()
                          if v and k != "current_active_domain"})
    for slot, rows in shared["multi_slots"].items():
        exposed = []
        for row in rows:
            window = row.get("window")
            access_fact = (current_resources and slot == "compute_or_env_constraints"
                           and row.get("description") in ACCESS_DESCRIPTIONS.values())
            causal = ((row["id"] in causes or row.get("source_item_id") in causes)
                      and not (current_resources and slot == "occupied_blocks") and not access_fact)
            if row["status"] != "ACTIVE" and not causal:
                continue
            if window and _time(window["end"]) <= moment and not causal:
                continue
            if slot == "occupied_blocks":
                if scope == "progress" or not window:
                    continue
                if scope == "planning":
                    fields = ("window", "description", "id", "updated_at")
                elif keep_causal_description:
                    # v5：外发保留脱敏后的占用因果（时段＋受限条件），导师才能判断延期合理性；
                    # 地点/单位/业务细节仍由 redact_external_constraint 去除。
                    fields = ("window", "description", "id")
                else:
                    fields = ("window",)
            else:
                if row.get("source_domain") not in (*domains, None) or row.get("source_item_id") in archived:
                    continue
                fields = ("description",) if access_fact else ("description", "id")
            record = {k: row[k] for k in fields if row.get(k)}
            if external_redaction and scope == "external" and "description" in record and not access_fact:
                record["description"] = redact_external_constraint(record["description"],
                                                                   keep_window=keep_causal_description)
            exposed.append(record)
        if exposed:
            resources[slot] = exposed
    return resources
