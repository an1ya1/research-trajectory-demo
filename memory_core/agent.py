"""Evidence extraction, adjudication, and domain-scoped premise verification."""

from uuid import uuid4

from . import prompts
from . import model_config
from .model_config import live_model
from .write_recovery import recover_candidates, recover_decision
from .state_engine import SLOT_NAMES

# 兼容旧引用名：历史代码以 llm_service.LLMError 引用同一错误类。
llm_service = model_config

DOMAINS = ("research", "work")
QUERY_DOMAINS = (*DOMAINS, "cross_domain")


def _ask(model, prompt, stage, **payload):
    result = model(prompt, {"stage": stage, **payload})
    if not isinstance(result, dict):
        raise llm_service.LLMError(f"{stage} 需要返回 JSON 对象。")
    return result


def _required_string(record, field):
    value = record.get(field)
    if not isinstance(value, str) or not value.strip():
        raise llm_service.LLMError(f"模型输出缺少 {field}。")
    return value.strip()


def _strings(record, field):
    values = record.get(field)
    if not isinstance(values, list) or any(not isinstance(v, str) or not v.strip() for v in values):
        raise llm_service.LLMError(f"模型输出的 {field} 必须是文本数组。")
    return list(dict.fromkeys(values))


def _validate_extraction(extraction, user_msg, current=None):
    if extraction.get("detected_domain") not in (*DOMAINS, "mixed", "chitchat"):
        raise llm_service.LLMError("抽取结果缺少有效领域。")
    switch = extraction.get("domain_switch")
    if not isinstance(switch, dict) or type(switch.get("occurred")) is not bool:
        raise llm_service.LLMError("抽取结果缺少领域切换标志。")
    if switch["occurred"] and (switch.get("from_domain") not in DOMAINS or
                               switch.get("to_domain") not in DOMAINS or
                               switch["from_domain"] == switch["to_domain"]):
        raise llm_service.LLMError("领域切换需要两个不同的有效领域。")
    if switch["occurred"] and current and current != switch["from_domain"]:
        raise llm_service.LLMError("抽取的切换起点与当前领域不一致。")
    candidates = extraction.get("state_candidates")
    if not isinstance(candidates, list):
        raise llm_service.LLMError("抽取结果缺少候选数组。")
    invalid_quotes = []
    for candidate in candidates:
        if not isinstance(candidate, dict) or candidate.get("target_domain") not in (*DOMAINS, "shared_resource"):
            raise llm_service.LLMError("状态候选缺少有效目标域。")
        if _required_string(candidate, "slot") not in SLOT_NAMES[candidate["target_domain"]]:
            raise llm_service.LLMError("状态候选使用了目标领域以外的槽位。")
        _required_string(candidate, "summary")
        quote = _required_string(candidate, "evidence")
        if quote not in user_msg:
            invalid_quotes.append(f"{candidate['slot']}「{quote}」")
        if type(candidate.get("potential_invalidation")) is not bool:
            raise llm_service.LLMError("状态候选缺少失效标志。")
    if invalid_quotes:
        raise llm_service.LLMError("状态证据必须来自本轮用户原话。以下引文不匹配：" + "、".join(invalid_quotes)
                                   + "。请从 user_msg 逐字复制能支持各项的较短连续片段，保留空格和标点。")
    if extraction["detected_domain"] == "chitchat" and (candidates or switch["occurred"]):
        raise llm_service.LLMError("闲聊标记与状态变化相互矛盾。")


def _validate_decision(decision, switch, current):
    _required_string(decision, "reasoning")
    ops = decision.get("ops")
    if not isinstance(ops, list):
        raise llm_service.LLMError("裁决缺少操作数组。")
    updates = [op["single_updates"]["current_active_domain"] for op in ops
               if isinstance(op, dict) and op.get("op") == "UPDATE_SHARED"
               and isinstance(op.get("single_updates"), dict)
               and "current_active_domain" in op["single_updates"]]
    if switch["occurred"] and (not updates or updates[-1] != switch["to_domain"]):
        raise llm_service.LLMError("裁决缺少与本轮领域切换相符的资源更新。")
    if not switch["occurred"] and current and updates and updates[-1] != current:
        raise llm_service.LLMError("裁决切换了领域，但本轮抽取没有领域切换记录。")


def _resources(shared):
    """Expose the shared bridge, including the timing of other-domain occupancy."""
    single = {key: value["value"] for key, value in shared["single_slots"].items() if value}
    multi = {}
    for slot, rows in shared["multi_slots"].items():
        active = []
        for row in rows:
            if row["status"] != "ACTIVE":
                continue
            active.append({k: row[k] for k in ("id", "status", "description", "source_domain") if k in row})
        multi[slot] = active
    return {"single_slots": single, "multi_slots": multi}


def _correct(matches, records):
    lines = []
    by_id = {row["id"]: row for row in records}
    mentioned = set()
    for row in matches:
        label = "已停用" if row["status"] == "STALE" else "原安排需要重排"
        lines.append(f"「{row['title']}」{label}（{row['updated_at']}）。{row['status_reason']}")
        successor = row.get("superseded_by")
        visited = {row["id"]}
        while successor in by_id and successor not in visited:
            visited.add(successor)
            current = by_id[successor]
            if current["status"] in ("ACTIVE", "PAUSED") and successor not in mentioned:
                mentioned.add(successor)
                checkpoint = current.get("checkpoint")
                if checkpoint:
                    lines.append(f"当前接续项是「{current['title']}」。{checkpoint['stopped_at']}")
                    lines.append(f"恢复时先做这一步：{checkpoint['next_action']}")
                else:
                    lines.append(f"当前接续项是「{current['title']}」。{current['content']}")
                break
            successor = current.get("superseded_by")
    return "\n".join(lines)


class WikiStateAgent:
    def __init__(self, engine, model=live_model):
        self.engine = engine
        self.model = model

    @property
    def root(self):
        return self.engine.root

    def ingest_trace(self,turn_id):
        from . import ingest_turns
        return ingest_turns.trace(self.engine,turn_id)

    def ingest(self,turn):
        from . import ingest_turns
        ingest_turns.ingest(self,turn)
        return self.engine.snapshot(self.ingest_trace(turn["turn_id"])["end_revision"])

    def _ingest_one(self,turn):
        domain=turn.get("_clause_domain")
        agent=self
        if domain:
            from . import appointment_reference
            snapshot=self.engine.snapshot()
            ref=appointment_reference.proof(snapshot,self.engine.history(),turn["user"],domain,turn["timestamp"])
            if not ref and domain=="research":
                ref=appointment_reference.referenced_change(snapshot,self.engine.history(),turn["user"],domain,turn["timestamp"])
            context=appointment_reference.resource_context(snapshot,self.engine.history(),turn["user"],domain,turn["timestamp"]) if turn.get("_excluded_context") else []
            resolved_ops=None
            def scoped_model(prompt,payload):
                nonlocal resolved_ops
                if payload["stage"]=="adjudicate" and resolved_ops:
                    ops=list(resolved_ops)
                    if payload["extraction"]["domain_switch"]["occurred"]:
                        ops.append({"op":"UPDATE_SHARED","single_updates":{"current_active_domain":domain}})
                    return {"ops":ops,"reasoning":"本轮原话和唯一历史预约指向相同资源，以已有时间窗记录状态。"}
                contextual={"clause_source_history":context} if context and payload["stage"]=="extract" else {}
                result=self.model(prompt+"\n只按当前原文切片处理。抽取和操作归入该来源领域，"
                                  "可同步来源于此领域的共享资源。旧消息只能消解指代，不作新增事实。", {**payload,"project_route":domain,**contextual})
                if payload["stage"]=="extract" and isinstance(result,dict):
                    resolved_ops=appointment_reference.reconcile(result,ref,payload["current_active_domain"])
                if payload["stage"]=="extract" and (result.get("detected_domain")!=domain or not result.get("state_candidates")):
                    raise llm_service.LLMError("独立子句缺少对应来源领域的直接事实。")
                if payload["stage"]=="extract" and any(c.get("target_domain") not in (domain,"shared_resource") or
                        c.get("source_domain") not in (None,domain) for c in result.get("state_candidates",[])):
                    raise llm_service.LLMError("子句的候选来源与已核实的项目不一致。")
                if payload["stage"]=="adjudicate":
                    ops=result.get("ops",[])
                    if any(op.get("domain",domain)!=domain for op in ops) or not any(
                            op.get("op")!="UPDATE_SHARED" or op.get("multi_add") or
                            set(op.get("single_updates",{}))-{"current_active_domain"} for op in ops):
                        raise llm_service.LLMError("子句需在正确来源域提交可核查的实质操作。")
                return result
            agent=WikiStateAgent(self.engine,scoped_model)
        return agent.write(turn["timestamp"],turn["user"],turn["assistant"],str(turn["turn_id"]))

    def write(self, timestamp, user_msg, assistant_msg="", turn_id=None):
        if not isinstance(user_msg, str) or not user_msg.strip() or not isinstance(assistant_msg, str):
            raise ValueError("请提供非空用户消息和文本形式的助手回复。")
        if turn_id is None:
            turn_id = str(uuid4())
        if not isinstance(turn_id, str) or not turn_id.strip():
            raise ValueError("turn_id 应为非空文本。")
        state = self.engine.snapshot()
        revision = state["revision"]
        if self.engine.find_turn(turn_id) is not None:
            return self.engine.apply_turn(timestamp, user_msg, assistant_msg, {}, {}, revision, turn_id)
        single = state["shared_resource"]["single_slots"]
        current = (single.get("current_active_domain") or {}).get("value")
        try:
            return self._propose(timestamp, user_msg, assistant_msg, state, revision, current, turn_id)
        except llm_service.LLMError as first:
            # 模型输出自相矛盾或引用缺失属瞬时故障：把校验反馈附在提示词后重抽一次。
            # 校验规则不放松；重试仍失败则抛出首次错误，由调用方呈现。
            feedback = ("\n\n上一次输出未通过校验：" + str(first)
                        + "\n请严格按格式与规则重新输出，修正上述问题。")

            def retry_model(prompt, payload):
                return self.model(prompt + feedback, payload)

            agent = WikiStateAgent(self.engine, retry_model)
            try:
                return agent._propose(timestamp, user_msg, assistant_msg, state, revision, current, turn_id)
            except llm_service.LLMError:
                raise first

    def _propose(self, timestamp, user_msg, assistant_msg, state, revision, current, turn_id):
        extraction = _ask(self.model, prompts.EXTRACT, "extract", timestamp=timestamp,
                          user_msg=user_msg, assistant_msg=assistant_msg, current_active_domain=current)
        recover_candidates(extraction, user_msg, timestamp, state)
        _validate_extraction(extraction, user_msg, current)
        switch = extraction["domain_switch"]
        if extraction["state_candidates"] or switch["occurred"]:
            decision = _ask(self.model, prompts.ADJUDICATE, "adjudicate", timestamp=timestamp,
                            extraction=extraction, state=state)
            recover_decision(decision, extraction, state, user_msg, timestamp)
        else:
            decision = {"ops": [], "reasoning": "本轮没有状态变化。"}
        _validate_decision(decision, switch, current)
        return self.engine.apply_turn(timestamp, user_msg, assistant_msg, extraction, decision, revision, turn_id)

    def query(self, timestamp, user_query, domain=None):
        if not isinstance(user_query, str) or not user_query.strip():
            raise ValueError("请提供非空查询。")
        state = self.engine.snapshot()
        shared = state["shared_resource"]
        current = (shared["single_slots"].get("current_active_domain") or {}).get("value")
        if domain is None:
            route = _ask(self.model, prompts.ROUTE, "route", timestamp=timestamp,
                         user_query=user_query, current_active_domain=current)
            domain = route.get("target_domain")
            if domain not in QUERY_DOMAINS:
                raise llm_service.LLMError("无法确定查询的目标领域。")
        elif domain not in QUERY_DOMAINS:
            raise ValueError("查询领域应为 research、work 或 cross_domain。")
        domains = DOMAINS if domain == "cross_domain" else (domain,)
        records = [row for d in domains for row in state[d]["items"]]
        index = [{k: row[k] for k in ("id", "slot", "title", "content", "status")} for row in records]
        request = dict(timestamp=timestamp, user_query=user_query, target_domain=domain)
        audit = _ask(self.model, prompts.AUDIT, "audit", **request, items=index)
        ids = _strings(audit, "matched_stale_or_impacted_ids")
        archived = {r["id"]: r for r in records if r["status"] in ("STALE", "IMPACTED")}
        if not set(ids) <= archived.keys():
            raise llm_service.LLMError("前提校验引用了无权读取或状态不符的条目。")
        matches = [archived[item_id] for item_id in ids]
        verdict = "SUPPORTED"
        if matches:
            verdict = "OUTDATED" if any(row["status"] == "STALE" for row in matches) else "IMPACTED"
        analysis = {"target_domain": domain, "presuppositions": _strings(audit, "presuppositions"),
                    "matched_stale_or_impacted_ids": ids, "premise_verdict": verdict}
        if matches:
            selected = [row["id"] for row in matches]
            response = _correct(matches, records)
        else:
            current_items = [
                {k: row[k] for k in ("id", "status", "slot", "title", "content", "checkpoint", "deadline")
                 if k in row}
                for row in records if row["status"] in ("ACTIVE", "PAUSED")
            ]
            answer = _ask(self.model, prompts.ANSWER, "answer", **request, items=current_items,
                          shared_resource=_resources(shared), premise_verdict=verdict)
            selected = _strings(answer, "selected_ids")
            if not set(selected) <= {row["id"] for row in current_items}:
                raise llm_service.LLMError("回答引用了当前状态以外的条目。")
            response = _required_string(answer, "final_response")
        return {"query_analysis": analysis, "selected_ids": selected, "final_response": response}
