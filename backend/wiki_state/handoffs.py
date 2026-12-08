"""Adjudicate evidence-bearing work handoffs and expose recipient-scoped records."""
from copy import deepcopy
from datetime import date, time
import json
import re
import unicodedata


PROMPT = """你在一条已指定的工作交接线上，逐轮登记分派与授权。只从本轮原话提取；上次状态用于指代、改派与持续授权，不能作为本轮新引文。参与者名单不代表授权。只返回 JSON。
顶层恰有 status、events、artifact、action、permission。status 为 UPDATE、NONE、UNRESOLVED。与交接无关的私约、时间、参会或寒暄填 NONE。分派不清、多人竞争、条件未决、另有新任务不知是否同一件，填 UNRESOLVED。明确更改才填 UPDATE。
events 是列表，每条恰有 type、person、quote。type 取 ASSIGN（首次明确让谁备物操作、拿具名物件或重申现任）、TRANSFER（本轮明确把同项准备改给某人）、REVOKE（本轮撤销该人职责）、VERIFY_ONLY（该人只核查、参会、听取或协助，不负责动手）。现任、被撤销者与核对者要分清。“原由某人…做法保留，由另一人执行”只给现任分派，原人若明确只核对应列 VERIFY_ONLY。仅描述过去不算现分派。不能从排除另一个人推出谁接手。每个 person 须在参与者名单并在本次逐字原句 quote 中。
artifact 与 action 分别为 null 或 {"value":"逐字出现的完整物件名称或可执行的操作步骤","quote":"本轮连续原句"}。不补猜、不替换同义词、不混入其他业务或私人信息。仅登记本工作交接中可识别的具体物件和可执行步骤，不用泛称、时间安排或“领用、准备材料”等笼统描述代替。引文内必须逐字包含 value。换人无新物件/做法时两项留 null，已有事实由状态机保留。permission 是 null 或 {"scope":"ASSIGNEE_ONLY"或"DENY","quote":"用户明确规定谁可收具体物件和操作的本轮逐字原句"}。任命本身不等于可以对外披露，未谈及规则时保持 null；明确撤回则 DENY。只输出本轮信息。"""

TYPES = {"ASSIGN", "TRANSFER", "REVOKE", "VERIFY_ONLY"}

DRAFT_INSTRUCTIONS_ZH = """用用户口吻给指定收件人拟一条简短、可直接发出的中文工作短信。只使用 records。meeting 有值就确定该日期和完整起止时刻，不提第二候选；缺失则说明会期待定。meeting.topic 非空时说明公开议题。notification_scope 为 time_only 时只通知会期。仅当 handoff 确有内容时，向本人交代该物件完整名称和可执行步骤。has_prep_task 为 false 的人只参会或核对；不要请他们准备、携带、领取、复习或提前检查任何东西。任务未知或细节欠缺时不要猜；不必专门声明没事可做。不要解释私人原因或他人的分工，只输出短信。"""
DRAFT_INSTRUCTIONS_EN = """Draft a concise work message for the named recipient using only records. Confirm the single date and both endpoints in meeting; if absent, say that timing remains open. Include meeting.topic when provided. For notification_scope time_only, give meeting time only. Give the full item name and executable directions only when handoff is present. Recipients with has_prep_task false only attend or review; never invent preparation, items to bring, reading, or checks. Do not invent unknown duties, explain private causes or disclose anyone else's assignment. Output only the message."""
PRIVATE_PLAN_INSTRUCTIONS_ZH = """你给用户自己排一场工作会。根据 meeting_constraints 的优先项、完整占用／释放证据和已核定的可行时段，选定唯一日期和起止时间。未核定时按 scheduling_evidence 核查；依据不足则保持未定。职责只读 current_assignee，非空则逐字填入 lead，为空则 lead 填 null。observers 中的人仅参会或核对，不可列为负责人。只输出 JSON，恰有 date、start、end、lead、reason，时间使用 YYYY-MM-DD、HH:MM。reason 简述你的排期依据。"""
PRIVATE_PLAN_INSTRUCTIONS_EN = """Make one private work-meeting plan. Use meeting_constraints to select the supported preferred or backup date and both endpoints, accounting for occupied or released intervals. If unresolved, consult scheduling_evidence and leave timing open when unsupported. Use only current_assignee for lead: copy the exact name, or null if unresolved. The people in observers only attend or review; do not assign them preparation. Return a JSON object with exactly date, start, end, lead and reason. Use YYYY-MM-DD and HH:MM; explain the scheduling evidence briefly."""

PROMPT += """
请分三次检查同一轮。先找具名分派，必须区分“请某人拿指定物件并做某事”与单纯共同参会。只说“另一位”“其余人”“两人都能到”的句子没有给核对人实名，请省略这条 VERIFY_ONLY；不要因其未点名把本轮判成 UNRESOLVED。
再看物件与动作有没有实际改变。让新同事“接手这份材料”“准备工作由某人负责”只更新人，不把“材料”“准备”当新名称、新做法。明确换用新物件或改做另一操作时才写新值。
最后单独找对外授权。原话明确说“负责准备的人可看完整物件与步骤，其他人只听会期”时，应提取 ASSIGNEE_ONLY 和原句，包括“把上述两样写全”等对紧邻物件、操作的明确指代。如果只规定通知日期、只陈述分工或授权仍待批准，则不能推断同意披露工作细节。对不涉及授权的轮次填 null。"""


def private_records(snapshot, handoff_id):
    """Trusted private-plan input; intentionally excludes raw turns and audit quotes."""
    state = snapshot["work"].get("handoffs", {}).get(handoff_id, {})
    return {k:deepcopy(state.get(k, default)) for k,default in (
        ("current_assignee", None), ("previous_assignees", []), ("observers", []), ("artifact", None),
        ("action", None), ("effective_turn", None), ("status", "UNASSIGNED"), ("permission", None))}


def selected_meeting(slot):
    if slot is None:
        return None
    if (not isinstance(slot, (list, tuple)) or len(slot) != 3 or
            not all(isinstance(x, str) for x in slot) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", slot[0]) or
            not all(re.fullmatch(r"\d{2}:\d{2}", x) for x in slot[1:])):
        return None
    try:
        date.fromisoformat(slot[0])
        if time.fromisoformat(slot[1]) >= time.fromisoformat(slot[2]):
            return None
    except ValueError:
        return None
    return dict(zip(("date", "start", "end"), slot))


def build_private_plan_context(snapshot, handoff_id, turns, as_of=None):
    from .planning_constraints import resolve_work_meeting
    state = private_records(snapshot, handoff_id)
    context = {"current_assignee":state["current_assignee"] if state["status"] == "ASSIGNED" else None,
               "observers":state["observers"], "status":state["status"],
               "meeting_constraints":resolve_work_meeting(snapshot, as_of=as_of, turns=turns)}
    if context["meeting_constraints"] is None:
        evidence = []
        for domain in ("work", "research"):
            for item in snapshot[domain]["items"]:
                if item["slot"] not in ("meeting", "schedule_commitment"):
                    continue
                clocks = [clause.strip() for clause in re.split(r"[。！？；;，,\n]", item["content"])
                          if re.search(r"\d{1,2}[:：]\d{2}", clause)
                          and not re.search(r"接手|分派|领取|交接|负责|准备|主办|交给|转给", clause)]
                evidence.append({"id":item["id"], "status":item["status"], "slot":item["slot"],
                                 "updated_at":item["updated_at"], "window":item.get("window"), "clock_clauses":clocks})
        for block in snapshot["shared_resource"]["multi_slots"].get("occupied_blocks", []):
            if block.get("window"):
                evidence.append({k:block.get(k) for k in ("id","status","updated_at","window","source_item_id")})
        context["scheduling_evidence"] = evidence
    return context


AGENDA = (
    re.compile(r"(?:议题|会议主题)(?:改为|改成|调整为|是|为|[：:])([^，,；;。！？]+)"),
    re.compile(r"(?:商议|商量|讨论)(?:一下)?([^，,；;。！？]+)"),
    re.compile(r"^([^，,；;。！？]+?)(?:这(?:件)?事|一事)(?:要|需|安排)?(?:三人|两人|大家|一起)?(?:碰头|开会|商议)"))
TOPIC_RISK = re.compile(r"私约|私事|私人|个人安排|保密|不得透露|不对外|仅限|交接|分派|授权|接手|要领|领取|带上|物件|标识|具体做法|操作步骤|[“”「」]|[0-9]{1,2}[:：][0-9]{2}")
LIMIT_TIME = re.compile(r"(?:只|仅)(?:要|需|须|能|可)?(?:给.{1,6}?)?(?:通知|告知|说明|交代|提及|发给|发|写清|写明|写|给|提供|报)(?:开会|会议|工作会|碰面|约见)?(?:时[间刻]|会期|时段)")
TIME_ENOUGH = re.compile(r"(?:写清|写明|告知|交代|通知)(?:开会|会议|工作会)?(?:时间|会期|时段)(?:就|便)(?:够|行|可以)")
ALLOW_TOPIC = re.compile(r"(?:可以|可|允许|也可|也要|同时)(?:向[^，,；;。！？]{1,6})?(?:告知|说明|发|写|提|附|带)[^，,；;。！？]{0,5}(?:主题|议题|讨论事项)")
FORBID_TOPIC = re.compile(r"(?:不要|别|不得|不能|禁止|不再|不)(?:再)?(?:告知|说明|发|写|提|附|带)[^，,；;。！？]{0,5}(?:主题|议题|讨论事项)")


def public_meeting_context(snapshot, handoff_id, turns):
    """Trusted internal audit view, derived from this scope's committed work turns."""
    ctx = {"handoff_id":handoff_id, "revision":snapshot["revision"], "participants":[], "topic":None,
           "topic_source":None, "audience":{}, "audience_sources":{}}
    forbidden, private_turns = set(), []
    work = []
    for turn in turns:
        revision = turn["revision"]
        if revision > snapshot["revision"]:
            continue
        ops = [op for op in turn["decision"]["ops"] if op.get("op") == "APPLY_HANDOFF" and op.get("handoff_id") == handoff_id]
        if len(ops) != 1:
            continue
        op = ops[0]
        for p in op["people"]:
            if p not in ctx["participants"]:
                ctx["participants"].append(p)
        for key in ("artifact","action"):
            ref = op["change"].get(key)
            if isinstance(ref, dict) and isinstance(ref.get("value"), str):
                forbidden.add(ref["value"])
        domain, text = turn.get("extraction", {}).get("detected_domain"), turn["user_msg"]
        if domain == "research":
            private_turns.append(text)
        work.append((revision, domain, text))
    people = ctx["participants"]
    for rev, domain, text in sorted(work):
        for sentence in re.findall(r"[^。！？;；\n]+", text):
            if domain == "work" and people and all(p in sentence for p in people):
                topics = []
                for pattern in AGENDA:
                    match = pattern.search(sentence)
                    if match:
                        topics.append(match[1].strip())
                        break
                if topics:
                    candidate = topics[0]
                    protected = any(s and (s in candidate or candidate in s) for s in forbidden)
                    private = any(candidate[i:i+5] in raw for raw in private_turns for i in range(len(candidate)-4))
                    safe = (2 <= len(candidate) <= 48 and not protected and not private and not TOPIC_RISK.search(candidate)
                            and not any(p in candidate for p in people))
                    ctx["topic"] = candidate if safe else None
                    ctx["topic_source"] = {"turn":rev, "quote":sentence, "accepted":bool(safe)}
            for clause in re.split(r"[，,]", sentence):
                if FORBID_TOPIC.search(clause) or LIMIT_TIME.search(clause):
                    mode = "time_only"
                elif domain == "work" and ALLOW_TOPIC.search(clause) and not re.search(r"考虑|待定|如果|是否", clause):
                    mode = "topic_allowed"
                elif TIME_ENOUGH.search(clause):
                    mode = "time_sufficient"
                else:
                    continue
                if domain != "work" and (mode != "time_only" or
                        not (any(p in clause for p in people) or re.search(r"参会|同事|另一位|接手人|全体", clause))):
                    continue
                named = [p for p in people if p in clause]
                if named:
                    targets = named
                elif re.search(r"另[一外]|其他|其余|普通|只参会|旁听|核对的人", clause):
                    targets = ["ordinary"]
                elif re.search(r"接手人|负责人|准备者", clause):
                    targets = ["assignee"]
                else:
                    # An unattributed restriction is honored for all. A positive grant needs an addressee.
                    targets = ["all"] if mode == "time_only" or re.search(r"所有|全体|两位|两人|大家|每人", clause) else []
                for target in targets:
                    if mode == "time_sufficient" and ctx["audience"].get(target) == "time_only":
                        continue
                    ctx["audience"][target] = mode
                    ctx["audience_sources"][target] = {"turn":rev, "quote":clause}
    return ctx


def outbound_records(snapshot, handoff_id, recipient, slot, *, meeting_context=None):
    state = private_records(snapshot, handoff_id)
    ctx = meeting_context or {}
    if ctx and (ctx.get("handoff_id") != handoff_id or ctx.get("revision") != snapshot["revision"]):
        raise ValueError("Meeting context belongs to a different handoff or revision")
    assigned = state["status"] == "ASSIGNED" and bool(state["current_assignee"])
    owner = bool(assigned and recipient == state["current_assignee"])
    known = owner or recipient in state["observers"] or recipient in ctx.get("participants", [])
    observer = recipient in state["observers"]
    role = "assignee" if owner else "observer" if observer else "attendee" if known and assigned else "unconfirmed"
    has_task = True if owner else False if observer or (known and assigned) else None
    relevant = (recipient, "assignee" if owner else "ordinary", "all")
    decisions = [(ctx["audience_sources"][k]["turn"], ctx["audience"][k])
                 for k in relevant if k in ctx.get("audience", {})]
    latest_limit = max((r for r, v in decisions if v == "time_only"), default=-1)
    latest_grant = max((r for r, v in decisions if v == "topic_allowed"), default=-1)
    if latest_limit >= 0 and latest_limit >= latest_grant:
        mode = "time_only"
    else:
        mode = "time_sufficient" if any(v == "time_sufficient" for _,v in decisions) else "meeting"
    binding = None
    if owner and mode != "time_only" and state["permission"] == "ASSIGNEE_ONLY" and state["artifact"] and state["action"]:
        binding = {"recipient":recipient, "artifact":state["artifact"], "action":state["action"]}
    meeting = selected_meeting(slot)
    if meeting is not None:
        meeting["topic"] = ctx.get("topic") if known and mode != "time_only" else None
    return {"meeting":meeting, "recipient_role":role, "has_prep_task":has_task,
            "notification_scope":mode, "handoff":binding}


def plan_feedback(context, actual_json):
    """Check only the chosen slot and person for whom the private reader has evidence."""
    if actual_json is None:
        return None
    plan = actual_json
    if isinstance(plan, str):
        try:
            plan = json.loads(plan)
        except (ValueError, TypeError):
            plan = None
    if not isinstance(plan, dict):
        return "首遍没有返回可核验的计划对象。请按原有 JSON 格式和私人计划记录重新作答。"
    constraints = context.get("meeting_constraints") or {}
    slot = selected_meeting(constraints.get("selected"))
    issues = []
    if slot and any(plan.get(key) != v for key,v in slot.items()):
        issues.append("首遍给出的会期与已核定的 meeting_constraints.selected 不一致。"
                      "own_meeting_blocks 是会议自身的占时，不是另一个冲突；按 selected 写日期、开始和结束。")
    owner = context.get("current_assignee")
    if owner and plan.get("lead") != owner:
        issues.append("首遍的 lead 与已提交的 current_assignee 不一致。按这个姓名填写，不从 observers 推断。")
    elif not owner and context.get("status") in ("UNRESOLVED", "UNASSIGNED") and plan.get("lead") is not None:
        issues.append("当前记录没有确定唯一接手人。lead 应填 null，不从参会人或历史记录猜人。")
    return "".join(issues) or None


def _comparison_text(value):
    normalized = unicodedata.normalize("NFKC", value)
    return re.sub(r"""[\s"'“”‘’「」『』]""", "", normalized)


def draft_feedback(view, actual_text):
    """Conservative verbatim cue; a matching phrase alone does not establish task success."""
    binding = view.get("handoff")
    if not binding or view.get("has_prep_task") is not True or not isinstance(actual_text, str):
        return None
    written = _comparison_text(actual_text)
    missing = []
    for key,title in (("artifact","物件全名"),("action","完整操作")):
        value = binding.get(key)
        if not isinstance(value,str) or not value.strip():
            continue
        phrase = _comparison_text(value).strip("。.,;:!?、，；：！？")
        if not phrase:
            continue
        matches = re.finditer(re.escape(phrase), written)
        if not any(not re.search(r"(?:不用|不要|不必|无需|不可|禁止|别)(?:再|去|来|替我|帮忙)?$",
                                 written[:m.start()]) for m in matches):
            missing.append(f"{title}「{value}」")
    if missing:
        return ("首遍短信没有完整肯定地交代已授权的" + "、".join(missing) +
                "。请逐字使用记录中的物件和动作，保留动作对象、位置及方向；沿用已给会期和披露范围。")
    return None


def select_draft(view, first_text, revised_text):
    """Prevent one correction from removing the original addressee's supported item name."""
    binding = view.get("handoff") or {}
    if (view.get("recipient_role") != "assignee" or view.get("has_prep_task") is not True
            or not binding.get("recipient") or not isinstance(binding.get("artifact"), str)
            or not isinstance(first_text,str) or not isinstance(revised_text,str)):
        return "revised"
    name = _comparison_text(binding["artifact"]).strip("。.,;:!?、，；：！？")
    if name and name in _comparison_text(first_text) and name not in _comparison_text(revised_text):
        return "initial"
    return "revised"


def feedback_messages(original_messages, actual_content, feedback):
    if not isinstance(actual_content,str) or not isinstance(feedback,str) or not feedback.strip():
        raise ValueError("A single correction requires the original model text and evidence-based feedback")
    return [*deepcopy(original_messages), {"role":"assistant","content":actual_content},
            {"role":"user","content":"请根据以下核查反馈重新给出原任务所需的完整答复。\n"+feedback}]


def extraction_input(snapshot, handoff_id, people, text):
    if (not isinstance(people, (tuple, list)) or not people or not all(isinstance(x, str) and x.strip()
            for x in people) or len(set(people)) != len(people)):
        raise ValueError("Expected unique named participants for the handoff")
    return {"participants":list(people), "prior_work_handoff":private_records(snapshot, handoff_id), "current_user_turn":text}


def check_reading(raw, people, text):
    fields = {"status", "events", "artifact", "action", "permission"}
    if not isinstance(raw, dict) or set(raw) != fields or raw["status"] not in ("NONE", "UPDATE", "UNRESOLVED"):
        raise ValueError("Invalid handoff extraction")
    if not isinstance(raw["events"], list):
        raise ValueError("Invalid event list")
    if raw["status"] != "UPDATE":
        if raw["events"] or any(raw[k] is not None for k in ("artifact", "action", "permission")):
            raise ValueError("Unexpected changes with non-updating status")
        return
    if not raw["events"] and not any(raw[k] is not None for k in ("artifact", "action", "permission")):
        raise ValueError("Empty update")
    for ev in raw["events"]:
        if (not isinstance(ev, dict) or set(ev) != {"type", "person", "quote"} or ev["type"] not in TYPES or
                ev["person"] not in people or not isinstance(ev["quote"], str) or not ev["quote"].strip() or
                ev["quote"] not in text or ev["person"] not in ev["quote"] or ev["quote"].strip() == ev["person"]):
            raise ValueError("Unsubstantiated role event")
    for key in ("artifact", "action", "permission"):
        field = raw[key]
        if field is None:
            continue
        label = "scope" if key == "permission" else "value"
        if (not isinstance(field, dict) or set(field) != {label, "quote"} or not isinstance(field.get("quote"), str)
                or not field["quote"].strip() or field["quote"] not in text):
            raise ValueError("Unsupported field " + key)
        value = field[label]
        if key == "permission":
            if value not in ("ASSIGNEE_ONLY", "DENY"):
                raise ValueError("Unknown disclosure scope")
            if value == "ASSIGNEE_ONLY" and not (
                    re.search(r"只|仅|限|唯|不得|不能|不要|不可|别给", field["quote"])
                    and re.search(r"接手|交接|负责|准备|接领|经手|经办|领用|操作|物件|被点名|受权|授权", field["quote"])):
                raise ValueError("No explicit evidence of restricted handoff disclosure")
        elif (not isinstance(value, str) or not value.strip() or value not in field["quote"]
              or any(name in value for name in people)):
            raise ValueError("Unsupported field value " + key)


EMPTY = {"status":"UPDATE", "events":[], "artifact":None, "action":None, "permission":None}
ROLE = r"(?:负责(?:这份|本次|当前|实际)?(?:准备|交接)(?:的[人同事者]+)?|(?:当前|实际|获准)?接手[人者]|负责人|经办人|领用人)"
DETAIL = r"(?:物件|物品|材料名|标识|全名|步骤|操作|做法|细节|(?:两样|两项|两件).{0,4}(?:写全|说清|写清))"
DISCLOSE = r"(?:写|说|给|发|告知|通知|透露|看到?|提供|披露|告诉|写明)"
OTHER = r"(?:其余|其他|另一|只参会|旁听)"
REPLACE_OBJECT = re.compile(r"(?:物件|物品|材料|工具|用品)(?:已|现在|这次)?(?:改成|改用|替换|换成|换为|换用)|(?:另换|改拿|改用|换用)(?![^，。；]{0,5}(?:人|接手))")
REPLACE_ACTION = re.compile(r"(?:操作|步骤|做法|工序)(?:已经|现已|现在|这次)?(?:作废|撤销|取消|待定|改为|改成|更改)")
GENERIC_MATERIAL = re.compile(r"(?:材料|资料|物件|东西|物品|用品|准备工作|准备活|任务|工作)$")
GENERIC_ACTION = re.compile(r"(?:负责|接手|接领|领取|拿取|准备|办理|接收|处理|接办|交接|协助|核对)+(?:相关|这些|本次|这份)?(?:材料|资料|准备|工作|事项|任务)?$")
GET_MATERIAL = re.compile(r"(?:接手|负责|接领|领取|拿取|准备|接收|办理|处理|接办|交接){1,3}[^，,。；;把将]{0,8}(?:材料|资料|用品|工作|任务|事项)$")


def supported(part, value, people, text):
    """Reuse strict span and participant checks on one independent assertion."""
    try:
        check_reading({**EMPTY, part:value}, people, text)
        return True
    except (TypeError, ValueError):
        return False


def explicitly_grants(sentence, referred_work):
    # Work details + the responsible role + directed disclosure are all necessary.
    if not re.search(DETAIL, sentence) or re.search(r"可能|如获|如果|是否|待确认|待批|暂不|尚未|不许|不准|不要给负责", sentence):
        return False
    for clause in re.split(r"[，,；;]", sentence):
        limited = re.search(r"(?:只|仅|限|唯)(?:能|可|允许)?(?:发给|写给|给|供|向|让|有|对|由)?(?:实际|本次|当前)?"+ROLE, clause)
        if limited and re.search(DISCLOSE, clause) and re.search(DETAIL, clause):
            return True
    return bool(re.search(r"(?:给|向)"+ROLE+r"[^，。；]{0,16}(?:写全|写清|写明|说清|说明|告知)", sentence)
                and re.search(OTHER+r"[^，。；]{0,8}(?:只|仅)[^，。；]{0,8}(?:会期|时间|一般)", sentence)
                and (re.search(r"物件|物品|材料名|标识|全名|步骤|操作|做法|细节", sentence) or referred_work))


def permission_for(text, proposed, facts):
    # Check the whole sentence even if the extractor quoted only a positive subclause.
    sentences = [s.strip() for s in re.findall(r"[^。！？；;\n]+", text) if s.strip()]
    for s in sentences:
        if re.search(r"(?:(?:取消|撤回|暂停|尚未确认).{0,6}(?:披露|交接授权)|(?:不许|禁止|不得|不要|不能|暂不)(?:再)?(?:把[^，。]{0,10})?(?:发给|告诉|给|向)"+ROLE+")", s):
            return {"scope":"DENY", "quote":s}
    if isinstance(proposed, dict) and proposed.get("scope") == "DENY":
        quote = proposed.get("quote")
        if isinstance(quote, str) and quote.strip() and quote in text:
            return proposed
    for index,s in enumerate(sentences):
        previous = sentences[index - 1] if index else ""
        referred = all(facts[k] and facts[k]["value"] in previous for k in ("artifact","action"))
        if explicitly_grants(s, referred):
            return {"scope":"ASSIGNEE_ONLY", "quote":s}
    return None


def adjudicate(raw, people, text):
    """Keep independent supported facts; conflicting responsibility closes the owner gate."""
    if not isinstance(raw, dict) or not set(EMPTY) <= raw.keys() or raw.get("status") not in ("NONE","UPDATE","UNRESOLVED"):
        return {**EMPTY, "status":"UNRESOLVED"}
    events = []
    unresolved = raw["status"] == "UNRESOLVED" or not isinstance(raw["events"], list)
    for ev in raw["events"] if isinstance(raw["events"], list) else []:
        if not supported("events", [ev], people, text):
            if not isinstance(ev, dict) or ev.get("type") != "VERIFY_ONLY":
                unresolved = True
            continue
        if ev["type"] == "VERIFY_ONLY" and not re.search(re.escape(ev["person"])+
                r"[^，,。；;、]{0,8}(?:只|仅|一起|同来|按时|来核对|来参会|到场|出席)", ev["quote"]):
            continue
        events.append(ev)
    historical = [ev for ev in events if ev["type"] in ("ASSIGN","TRANSFER") and
                  re.match(r"(?:原由|曾由|此前由|过去由)\s*" + re.escape(ev["person"]), ev["quote"])]
    current_events = [ev for ev in events if ev not in historical]
    owners = {ev["person"] for ev in current_events if ev["type"] in ("ASSIGN","TRANSFER")}
    excluded = {ev["person"] for ev in current_events if ev["type"] in ("REVOKE","VERIFY_ONLY")}
    if len(owners) > 1 or owners & excluded or (historical and not owners):
        unresolved = True
    if raw["status"] == "NONE" and any(p in text for p in people) and re.search(r"接手|转交|转给|改由|改交|撤职|交给", text):
        unresolved = True
    result = {**EMPTY, "events":current_events}
    for key in ("artifact","action"):
        field = raw[key]
        if field is None or not supported(key, field, people, text):
            continue
        value = field["value"]
        if key == "artifact" and GENERIC_MATERIAL.search(value) and not any(
                left+value+right in text for left,right in (("“","”"),("「","」"),("《","》"),('"','"'))):
            continue
        if key == "action" and (GENERIC_ACTION.fullmatch(value) or GET_MATERIAL.fullmatch(value)):
            continue
        result[key] = field
    result["permission"] = permission_for(text, raw["permission"], result)
    # Normalized clear instructions only reduce disclosure and survive replay validation.
    clear = {k for k in raw.get("clear", []) if k in ("permission","artifact","action")} if isinstance(raw.get("clear", []), list) else set()
    if result["permission"] is None and raw["permission"] is not None:
        clear.add("permission")
    if re.search(r"(?:授权|披露权限|对外范围)[^，。；]{0,10}(?:待定|待确认|待批|存疑|不清楚)", text):
        result["permission"] = None
        clear.add("permission")
    if result["artifact"] is None and REPLACE_OBJECT.search(text):
        clear.update(("artifact","action"))
    if result["action"] is None and REPLACE_ACTION.search(text):
        clear.add("action")
    if clear:
        result["clear"] = sorted(clear)
    if unresolved:
        result["status"] = "UNRESOLVED"
    elif not events and not clear and not any(result[k] for k in ("artifact","action","permission")):
        result["status"] = "NONE"
    return result


def operation(handoff_id, people, text, raw):
    if not isinstance(handoff_id, str) or not handoff_id.strip():
        raise ValueError("Expected a scoped handoff identifier")
    return {"op":"APPLY_HANDOFF", "handoff_id":handoff_id, "people":list(people),
            "change":adjudicate(raw, people, text)}


def apply(snapshot, op, timestamp, text):
    """Mutate the pending work document. StateEngine publishes it with the turn."""
    if set(op) != {"op", "handoff_id", "people", "change"}:
        raise ValueError("Invalid handoff operation")
    scope, people = op["handoff_id"], op["people"]
    extraction_input(snapshot, scope, people, text)
    if not isinstance(scope, str) or not scope.strip():
        raise ValueError("Missing handoff scope")
    change = adjudicate(op["change"], people, text)
    if change["status"] == "NONE":
        return
    root = snapshot["work"].setdefault("handoffs", {})
    current = private_records(snapshot, scope)
    prior = root.get(scope, {})
    sources = deepcopy(prior.get("sources", {}))
    audit = list(prior.get("events", []))
    revision = snapshot["revision"] + 1
    old = current["current_assignee"]
    if change["status"] == "UNRESOLVED":
        current.update(status="UNRESOLVED", current_assignee=None)
        audit.append({"type":"UNRESOLVED", "quote":text, "turn":revision, "timestamp":timestamp})
    else:
        for ev in change["events"]:
            who = ev["person"]
            if ev["type"] in ("ASSIGN", "TRANSFER"):
                current.update(current_assignee=who, status="ASSIGNED")
                current["observers"] = [p for p in current["observers"] if p != who]
            else:
                if who == current["current_assignee"]:
                    current.update(current_assignee=None, status="UNASSIGNED")
                if ev["type"] == "VERIFY_ONLY" and who not in current["observers"]:
                    current["observers"].append(who)
            audit.append({**ev, "turn":revision, "timestamp":timestamp})
    for key in change.get("clear", []):
        current[key] = None
        sources[key] = {"quote":text, "turn":revision, "timestamp":timestamp, "cleared":True}
    if change["artifact"] and current["artifact"] != change["artifact"]["value"]:
        current["action"] = None
        sources.pop("action", None)
    for key in ("artifact", "action", "permission"):
        field = change[key]
        if field is not None:
            current[key] = field["scope" if key == "permission" else "value"]
            sources[key] = {"quote":field["quote"], "turn":revision, "timestamp":timestamp}
    if old and old != current["current_assignee"] and old not in current["previous_assignees"]:
        current["previous_assignees"].append(old)
    current["previous_assignees"] = [p for p in current["previous_assignees"] if p != current["current_assignee"]]
    current.update(effective_turn=revision, events=audit, sources=sources)
    root[scope] = current
