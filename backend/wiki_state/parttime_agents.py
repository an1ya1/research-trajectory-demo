"""Three memory conditions for the part-time PhD comparison."""

import json
from contextlib import nullcontext
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from uuid import uuid4

from . import (
    parttime_access, parttime_capacity, parttime_cause, parttime_gate,
    parttime_overview, parttime_reader, parttime_release, prompts,
)
from .deepseek_client import DeepSeekError
from .parttime_retrieval import retrieve_notes
from .agent import (
    DOMAINS, QUERY_DOMAINS, WikiStateAgent, _required_string,
    _strings, _validate_decision, _validate_extraction, llm_service,
)
from .state_engine import JSON_FILES, VIEW_FILES, StateEngine, project_ops
from .write_recovery import recover_candidates, recover_decision
from .parttime_write import (
    CHOICE_GUIDANCE, pending_slot_choice, reconcile_scheduling_task, schedule_review_ids,
    validate_choice_decision, validate_choice_extraction,
    validate_plan_decision, validate_plan_deduplication, validate_plan_extraction,
)


DIRECT_ANSWER = "请依据提供的记录，用中文直接、准确地回答 user_query。区分记录中的事实和建议。"
WRITE_DETAILS = """
将任务本身与执行它的时间承诺分开存储，分别维护后续动作、窗口与依赖。
保留用户明确给出的方案名称、量化结果、已做到的步骤及下一步。改变方法与改变执行时段是两种独立变化。
在首次出现明确领域时设置 current_active_domain。ID 使用 ASCII 字母、数字、下划线或连字符。
跨域共享的资源描述只保留时段、负荷、容量等影响；领域专属的任务名称和交付细节留在来源域。
对 schedule_review_ids 的每个 ID，比较本轮工作占用及该科研执行计划可用的连续窗口，在顶层返回
schedule_review 数组，每项为 {"target_id":"原 ID","conflict":true 或 false}。空清单对应空数组。
包含明确日期时间的 window 从 extraction 原样复制到 schedule_commitment.item 或 occupied_blocks 资源记录。
窗口重叠或严重压缩必须在 ops 里将相应计划变为 IMPACTED，在理由中给出具体占用及资源 ID。
用户只替换方法时，独立的写作目标及执行窗口继续有效；工作占用结束时，已过期的旧安排仍需重新排期。"""

DEDUPLICATE_PLANS = """
去重规则：同一实验方案的实施、后台运行状态及其自然的下一步，均保存在同一个 experiment_plan 条目及其
checkpoint 中。在新增或细化前先核对现有条目，优先 REFINE_ITEM。禁止换个标题在 task 槽位再建一条描述
同一实验进展的 ACTIVE 记录。只有能独立验收、能与实验方案分别完成或取消的行动才适合另建 task。
独立写作交付和具体执行窗口仍分别落在 writing_milestone 和 schedule_commitment。"""


def _question(probe):
    return {"timestamp": probe["timestamp"], "user_query": probe["query"]}


def _read_resources(shared, domains, matched_premises):
    """Expose time/capacity effects across domains and the cause of a matched conflict."""
    resources = {"single_slots": {key: rec["value"] for key, rec in shared["single_slots"].items()
                                   if rec}, "multi_slots": {}}
    impact_resources = []
    reasons = [row["status_reason"] for row in matched_premises if row["status"] == "IMPACTED"]
    for slot, rows in shared["multi_slots"].items():
        resources["multi_slots"][slot] = []
        for row in rows:
            fields = ("id", "description", "source_domain", "status", "window")
            if slot == "occupied_blocks" and any(
                re.search(r"(?<![A-Za-z0-9_])" + re.escape(ref) + r"(?![A-Za-z0-9_])", reason)
                for ref in (row["id"], row.get("source_item_id")) if ref for reason in reasons
            ):
                # Closing a block changes its status, but its original window is still causal evidence.
                impact_resources.append({k: row[k] for k in fields if k in row})
            if row["status"] != "ACTIVE":
                continue
            if row.get("source_domain") and row["source_domain"] not in domains:
                if not row.get("window"):
                    continue
                fields = ("source_domain", "status", "window")
            resources["multi_slots"][slot].append({k: row[k] for k in fields if k in row})
    return resources, impact_resources


def _checked_json(client, system, payload, check):
    # The shared Wiki validators use LLMError; the JSON client retries ValueError.
    def validate(result):
        try:
            check(result)
        except (llm_service.LLMError, TypeError, KeyError) as exc:
            raise ValueError(str(exc)) from exc

    return client.json(system, payload, validate=validate)


def _align_release_status(extraction, release, turn):
    """Use the resolved block's closed status for a model echo of the same release."""
    if release.get("slot") != "occupied_blocks" or release.get("occupancy_status") != "DONE":
        return
    for index, model in enumerate(extraction["state_candidates"]):
        if not isinstance(model, dict) or model.get("target_domain") != "shared_resource":
            continue
        if model.get("slot") != "occupied_blocks" or model.get("occupancy_status") != "STALE":
            continue
        # resolve() identified a single active block; it also rejected competing
        # events and checked the rest of the sentence for a reversal.
        quote = model.get("evidence")
        if (not isinstance(quote, str) or quote not in turn["user"] or not quote.startswith(release["evidence"])
                or model.get("source_domain", release["source_domain"]) != release["source_domain"]
                or model.get("window") not in (None, release["window"])
                or any(model.get(k) for k in ("id", "target_id", "source_item_id", "resource_id"))):
            continue
        trace = extraction["resource_reconciliation"]
        trace.setdefault("original_occupancy_status_by_index", {})[str(index)] = model["occupancy_status"]
        model["occupancy_status"] = release["occupancy_status"]


def _merge_resource_ops(proposed, required, before):
    """Commit explicit receipts alongside any independent changes from the same turn."""
    extras = [op for op in proposed if op not in required]
    updates = []
    for op in required:
        if op["op"] == "UPDATE_STATUS":
            related = [other for other in extras if isinstance(other, dict)
                       and other.get("op") == "UPDATE_STATUS" and other.get("domain") == op["domain"]
                       and other.get("target_id") == op["target_id"]]
            for other in related:
                fields = other.get("fields", {})
                if fields.get("status") != op["fields"]["status"]:
                    raise ValueError("同一条目的状态与本轮明确回执冲突，请只补充其他事实。")
                op = {**op, "fields": {**fields, **op["fields"]}}
                extras.remove(other)
        elif op["op"] == "UPDATE_SHARED" and "remaining_time_window" in op.get("single_updates", {}):
            # The model can report a second, independent constraint in this turn.
            # Reconcile the closure against that newer summary instead of overwriting it.
            for other in reversed(extras):
                single = other.get("single_updates") if isinstance(other, dict) else None
                if isinstance(single, dict) and isinstance(single.get("remaining_time_window"), str):
                    block_id = op["multi_add"][0]["id"]
                    block = next(b for b in before["shared_resource"]["multi_slots"]["occupied_blocks"]
                                 if b["id"] == block_id)
                    updated = parttime_release.released_summary(single["remaining_time_window"], block, same_turn=True)
                    op = {**op, "single_updates": {**op["single_updates"], "remaining_time_window": updated}}
                    break
        updates.append(op)
    return extras + updates


def _replace_file(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as temp:
        draft = Path(temp) / path.name
        with draft.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
        draft.replace(path)


class RawChatAgent:
    def __init__(self, client, output_dir):
        self.client = client
        self.history = []

    def ingest(self, turn):
        self.history.append(f"[{turn['timestamp']}]\n用户：{turn['user']}\n助手：{turn['assistant']}")

    def answer(self, probe):
        return self.client.text(DIRECT_ANSWER, {**_question(probe), "history": "\n\n".join(self.history)})


class StaticAppendWikiAgent:
    def __init__(self, client, output_dir, *, use_bm25=False, seed_notes=()):
        self.client = client
        self.use_bm25 = use_bm25
        self.notes = []
        root = Path(output_dir)
        root.mkdir(parents=True, exist_ok=True)
        self.retrieval_path = root / "static_retrieval.json"
        self.files = {domain: root / f"static_{domain}.md" for domain in DOMAINS}
        for path in self.files.values():
            # A resumed experiment replays all turns from the shared input.
            _replace_file(path, "")
        for note in seed_notes:
            self._append(note)

    def _append(self, note):
        heading = note["timestamp"]
        if self.use_bm25:
            self.notes.append(note)
            heading += f" · {note['note_id']}"
        path = self.files[note["domain_hint"]]
        with path.open("a", encoding="utf-8", newline="\n") as file:
            file.write(f"## {heading}\n\n{note['content']}\n\n")

    def ingest(self, turn):
        self._append({"note_id": f"turn_{turn['turn_id']}", "timestamp": turn["timestamp"],
                      "domain_hint": turn["domain_hint"], "content": turn["user"]})

    def answer(self, probe, *, trace_id=None):
        if self.use_bm25:
            hits = retrieve_notes(probe["query"], self.notes)
            if trace_id is not None:
                traces = (json.loads(self.retrieval_path.read_text(encoding="utf-8"))
                          if self.retrieval_path.exists() else {})
                traces[trace_id] = [
                    {"note_id": note["note_id"], "timestamp": note["timestamp"],
                     "domain_hint": note["domain_hint"], "score": score} for note, score in hits]
                _replace_file(self.retrieval_path, json.dumps(traces, ensure_ascii=False, indent=2) + "\n")
            excerpts = [{k: note[k] for k in ("domain_hint", "timestamp", "content")} for note, _ in hits]
            return self.client.text(DIRECT_ANSWER, {**_question(probe), "notes": excerpts})
        notes = {p.name: p.read_text(encoding="utf-8") for p in self.files.values()}
        return self.client.text(DIRECT_ANSWER, {**_question(probe), "notes": notes})


class StateAdjudicatedWikiAgent:
    def __init__(self, client, output_dir, *, deduplicate_plans=False, anchored=False, state_version=2,
                 handoff_id=None, handoff_people=(), handoff_client=None):
        from . import handoffs
        self.client = client
        self.root = Path(output_dir)
        self.anchored = anchored
        self.state_version = state_version
        profiles = parttime_gate.DOMAIN_PROFILES if anchored else None
        self.handoff_id = handoff_id
        def read_role(snapshot, text, timestamp):
            data = handoffs.extraction_input(snapshot, handoff_id, handoff_people, text)
            raw = (handoff_client or client).json(handoffs.PROMPT, data, validate=lambda value: None)
            return handoffs.operation(handoff_id, handoff_people, text, raw)
        self.engine = StateEngine(self.root, domain_profiles=profiles,
                                  handoff_resolver=read_role if handoff_id is not None else None)
        self.deduplicate_plans = deduplicate_plans

    def ingest(self, turn):
        from . import ingest_turns
        return ingest_turns.ingest(self,turn)

    def ingest_trace(self, turn_id):
        from . import ingest_turns
        return ingest_turns.trace(self.engine,turn_id)

    def _ingest_one(self, turn):
        from . import appointment_reference
        resource_candidates = []
        resource_ops = []
        appointment_ops = None
        choice = pending_slot_choice(turn["user"]) if self.anchored and self.state_version >= 5 else None

        def write_model(prompt, payload):
            if payload["stage"] == "extract":
                if self.anchored:
                    before = self.engine.snapshot()
                    prompt += parttime_gate.EXTRACT_GATE + parttime_capacity.EXTRACT_CAPACITY
                    payload = {**payload, **parttime_gate.extraction_context(turn, before)}
                    if self.state_version >= 3:
                        prompt += ("\n区分有起点的执行占用与预计恢复的时间。仅预估何时返程或解除占用时，"
                                   "在该段占用的摘要中保留原话，不要以推算边界另建整段占用。")
                    if self.state_version >= 5:
                        route = payload["project_route"]
                        if turn.get("_clause_domain") and turn.get("_excluded_context") and route=="research":
                            sources=appointment_reference.resource_context(before,self.engine.history(),turn["user"],route,turn["timestamp"])
                            if sources:
                                payload={**payload,"clause_source_history":sources}
                                prompt+=("\n本次处理一个已经分域的独立子句。clause_source_history 是已有占用及写入该资源的旧用户原话，"
                                         "只供消解当前指代。只能引用 user_msg 作为本轮事实，不得把旧背景或话题开场新增为目标。"
                                         "按本次 project_route 归域，current_active_domain 只表示此前处理的项目。"
                                         "确认或取消既有出席时，使用对应占用的真实来源、ID和窗口。没有直接依据的别项照旧。")
                        for resolve in (parttime_release.resolve, parttime_access.resolve):
                            update = resolve(before, turn, route)
                            if update is not None:
                                candidates, ops = update
                                resource_candidates.extend(candidates if isinstance(candidates, list) else [candidates])
                                resource_ops.extend(ops)
                        resources = before["shared_resource"]["multi_slots"]
                        payload["existing_resources"] = [
                            {k: row[k] for k in ("id", "description", "source_domain", "window") if k in row}
                            for slot in ("occupied_blocks", "compute_or_env_constraints")
                            for row in resources[slot] if row["status"] == "ACTIVE"
                        ]
                        prompt += ("\nexisting_resources 是已有记录，可用于辨认‘那场’‘工单’等指代。"
                                   "本轮若确认接手人、取消占用或更新权限，提取变化并引用本轮原话。"
                                   "只收到申请或受理回执时，权限仍待确认。")
                def validate(extraction):
                    nonlocal appointment_ops
                    recover_candidates(extraction, turn["user"], turn["timestamp"], before if self.anchored else None)
                    if turn.get("_clause_domain") and self.anchored and self.state_version>=5:
                        hist=self.engine.history()
                        ref=appointment_reference.proof(before,hist,turn["user"],turn["_clause_domain"],turn["timestamp"])
                        if not ref and turn["_clause_domain"]=="research":
                            ref=appointment_reference.referenced_change(before,hist,turn["user"],turn["_clause_domain"],turn["timestamp"])
                        appointment_ops=appointment_reference.reconcile(extraction,ref,payload["current_active_domain"])
                    if resource_candidates and isinstance(extraction.get("state_candidates"), list):
                        # The stored extraction preserves which candidates came from
                        # the model (the prefix) and which were added from direct evidence.
                        extraction["resource_reconciliation"] = {
                            "model_candidate_count": len(extraction["state_candidates"]),
                            "model_detected_domain": extraction.get("detected_domain"),
                        }
                        if extraction.get("detected_domain") == "chitchat" and not extraction["state_candidates"]:
                            extraction["detected_domain"] = route
                            current = payload["current_active_domain"]
                            switched = bool(current and current != route)
                            extraction["domain_switch"] = {"occurred": switched,
                                "from_domain": current if switched else None, "to_domain": route if switched else None}
                        for candidate in resource_candidates:
                            _align_release_status(extraction, candidate, turn)
                            if candidate not in extraction["state_candidates"]:
                                extraction["state_candidates"].append(candidate)
                    _validate_extraction(extraction, turn["user"], payload["current_active_domain"])
                    if turn.get("_clause_domain") and (not extraction["state_candidates"] or
                            extraction["detected_domain"]!=turn["_clause_domain"]):
                        details=""
                        if turn["_clause_domain"]=="research" and self.anchored:
                            sources=appointment_reference.resource_context(before,self.engine.history(),turn["user"],"research",turn["timestamp"])
                            if sources:
                                details=" 本子句项目为research。旧资源及来源原话仅供消解当前指代："+json.dumps(sources,ensure_ascii=False)
                        raise ValueError("拆出的事实必须在对应领域找到本轮原文证据，不能作为闲聊或空事务。"+details)
                    if choice:
                        reconcile_scheduling_task(extraction, turn, payload["project_route"], choice)
                    if self.anchored:
                        parttime_gate.validate_extraction_gate(extraction, turn, before)
                        parttime_capacity.validate_capacity_extraction(extraction, turn)
                    if choice:
                        validate_choice_extraction(extraction, choice, payload["project_route"])
                    validate_plan_extraction(extraction, turn, pending_choice=choice)

                if choice:
                    prompt += CHOICE_GUIDANCE
                return _checked_json(self.client, prompt, {**payload, "domain_hint": turn["domain_hint"]}, validate)

            state = payload["state"]
            current = state["shared_resource"]["single_slots"].get("current_active_domain", {}).get("value")
            review_ids = schedule_review_ids(state, payload["extraction"], turn["domain_hint"])
            if self.anchored:
                review_ids += parttime_capacity.deadline_review_ids(state, payload["extraction"], turn)
                payload = {**payload, "user_msg": turn["user"]}
                prompt += parttime_gate.ADJUDICATE_GATE + parttime_capacity.ADJUDICATE_CAPACITY
            if self.state_version >= 3:
                payload["impact_source"] = parttime_cause.cause_context(turn)
                intervals = [c["window"] for c in payload["extraction"]["state_candidates"]
                             if c["slot"] == "occupied_blocks" and c.get("window")
                             and (self.state_version < 5 or c.get("occupancy_status", "ACTIVE") == "ACTIVE")]
                if intervals:
                    payload["occupied_windows_to_apply"] = intervals
                    prompt += ("\noccupied_windows_to_apply 是本轮待落盘的全部占用时段。"
                               "请在 UPDATE_SHARED.multi_add 中用各自稳定且不同的 id 一一写入"
                               "完整 window，复制对应的 start/end。修正其中一段时仍须返回所有其余时段。")
                prompt += parttime_overview.ADJUDICATE_OVERVIEW + parttime_cause.ADJUDICATE_CAUSE

            required = [*resource_ops,*(appointment_ops or [])]
            if required and payload["extraction"]["domain_switch"]["occurred"]:
                required.append({"op": "UPDATE_SHARED", "single_updates": {
                    "current_active_domain": payload["extraction"]["domain_switch"]["to_domain"]}})

            def validate(decision):
                recover_decision(decision, payload["extraction"], state, turn["user"], turn["timestamp"])
                if required and isinstance(decision.get("ops"), list):
                    # Known changes are committed with the rest of the turn, using the
                    # same validators. A model may also echo the proposed operations.
                    decision["ops"] = _merge_resource_ops(decision["ops"], required, state)
                if (self.state_version >= 4 and not review_ids
                        and not isinstance(decision.get("schedule_review"), list)):
                    # 空核对清单是确定性事实，模型漏交/置 null 时补齐，不烧重试预算。
                    decision["schedule_review"] = []
                _validate_decision(decision, payload["extraction"]["domain_switch"], current)
                if turn.get("_clause_domain") and not any(
                        op["op"]!="UPDATE_SHARED" or op.get("multi_add") or
                        set(op.get("single_updates",{}))-{"current_active_domain"} for op in decision["ops"]):
                    raise ValueError("本条独立事实须有可核查的操作；只切换领域不足以确认完成。")
                if self.state_version >= 3:
                    parttime_cause.retain_impact_causes(decision, state, payload["extraction"], turn)
                after = project_ops(state, turn["timestamp"], turn["user"], decision["ops"])
                validate_plan_decision(state, after, payload["extraction"], decision, review_ids, turn)
                if choice:
                    validate_choice_decision(after, decision, payload["extraction"]["detected_domain"], choice)
                if self.anchored and self.state_version >= 4:
                    # v4：聚合各校验器的全部问题一次反馈，避免模型逐条挤牙膏式修正。
                    problems, refreshed = [], set()
                    try:
                        refreshed = parttime_overview.validate_overview(state, after, payload["extraction"], decision, turn)
                    except (ValueError, llm_service.LLMError) as exc:
                        problems.append(str(exc))
                    try:
                        parttime_gate.validate_decision_gate(decision, payload["extraction"], turn, state,
                                                             refreshed_projects=refreshed)
                    except (ValueError, llm_service.LLMError) as exc:
                        problems.append(str(exc))
                    try:
                        parttime_capacity.validate_capacity_decision(state, after, payload["extraction"], decision, turn)
                    except (ValueError, llm_service.LLMError) as exc:
                        problems.append(str(exc))
                    if problems:
                        raise ValueError(" ".join(problems))
                elif self.anchored:
                    refreshed = (parttime_overview.validate_overview(state, after, payload["extraction"], decision, turn)
                                 if self.state_version >= 3 else set())
                    parttime_gate.validate_decision_gate(decision, payload["extraction"], turn, state,
                                                         refreshed_projects=refreshed)
                    parttime_capacity.validate_capacity_decision(state, after, payload["extraction"], decision, turn)
                if self.deduplicate_plans:
                    validate_plan_deduplication(after)

            instructions = prompt + WRITE_DETAILS + (DEDUPLICATE_PLANS if self.deduplicate_plans else "")
            if choice:
                instructions += CHOICE_GUIDANCE
            if "scheduling_task_reconciliation" in payload["extraction"]:
                instructions += ("\nscheduling_task_reconciliation 保存了原模型分类的审计记录。"
                                 "以已校验的 state_candidates 作为写入依据，按其 target_domain 存放择时待办。")
            if required:
                if (payload["extraction"]["state_candidates"] == resource_candidates or appointment_ops) and not review_ids:
                    decision = {"ops": [], "schedule_review": [],
                                "reasoning": "依据本轮明确的状态变化和可唯一定位的既有记录，更新对应资源。"}
                    validate(decision)
                    return decision
                payload = {**payload, "required_resource_ops": required}
                instructions += ("\n系统会把 required_resource_ops 与你的操作一起校验并提交。"
                                 "你的 ops 只补充同轮其他变化，照常核对 schedule_review_ids。")
            try:
                decision = _checked_json(self.client, instructions,
                                         {**payload, "schedule_review_ids": review_ids}, validate)
            except DeepSeekError:
                if self.state_version < 4 or not self.anchored:
                    raise
                fallback = self._implicit_replacement_fallback(turn, payload, validate)
                if fallback is None:
                    raise
                return fallback
            if self.state_version >= 4 and self.anchored and self._splices_replacement(decision, payload, turn):
                # 模型把新方法缝进旧条目（week_02 病根）：拒绝缝合，改走确定性替换。
                fallback = self._implicit_replacement_fallback(turn, payload, validate)
                if fallback is not None:
                    return fallback
                raise ValueError("本轮用户原话构成隐式方法替换，不得把新方法进展缝合进旧方案条目；"
                                 "请同批 ADD_ITEM 新方法、UPDATE_STATUS 旧方案 STALE＋superseded_by、"
                                 "REFINE_ITEM 项目总览改用新方法名。")
            return decision

        snapshot = WikiStateAgent(self.engine, write_model).write(
            turn["timestamp"], turn["user"], turn["assistant"], str(turn["turn_id"]))
        revision = snapshot["revision"]
        decision = self.engine.receipt(revision)["decision"]
        views = self.engine.views(revision)
        from .ingest_turns import digest
        raw_id=str(turn["turn_id"])
        log = self.root / "logs" / ("turn_"+(str(int(raw_id)) if raw_id.isdecimal() else digest(raw_id)))
        _replace_file(log / "ops.json", json.dumps(decision["ops"], ensure_ascii=False, indent=2) + "\n")
        _replace_file(log / "reasoning.txt", decision["reasoning"] + "\n")
        _replace_file(log / "Research_Wiki.md", views["research"])
        if revision != self.engine.snapshot()["revision"]:
            return  # Replaying an old turn must not roll the current views back.
        for key, name in JSON_FILES.items():
            _replace_file(self.root / "state_store" / name,
                          json.dumps(snapshot[key], ensure_ascii=False, indent=2) + "\n")
        for key, name in VIEW_FILES.items():
            _replace_file(self.root / "wiki_views" / name, views[key])

    def _splices_replacement(self, decision, payload, turn):
        """检测“隐式替换成立，但模型只把新方法缝进旧条目”的 week_02 病根形态。"""
        state = payload["state"]
        text = turn["user"]
        retired_ids = {op.get("target_id") for op in decision["ops"]
                       if op["op"] == "UPDATE_STATUS" and op.get("fields", {}).get("status") == "STALE"}
        for previous in state["research"]["items"]:
            if previous.get("slot") != "experiment_plan" or previous.get("status") not in ("ACTIVE", "PAUSED"):
                continue
            if previous["id"] in retired_ids:
                continue
            if not parttime_gate._same_experiment(previous, text, parttime_gate.DOMAIN_PROFILES["research"]):
                continue
            new_names = parttime_gate._cn_methods(text) - parttime_gate._cn_methods(previous.get("title", ""))
            if not new_names:
                continue
            for op in decision["ops"]:
                if op["op"] == "REFINE_ITEM" and op.get("target_id") == previous["id"]:
                    content = op.get("fields", {}).get("content", "")
                    if any(name in content for name in new_names):
                        return True
                # 变体：把新方法写成新建条目（task、其他槽位或“并行”experiment_plan），
                # 旧方案仍挂 ACTIVE——隐式替换成立时不允许以并行名义保留旧主线。
                if op["op"] == "ADD_ITEM" and op.get("domain") == "research":
                    item = op.get("item", {})
                    text_fields = " ".join(str(item.get(k, "")) for k in ("title", "content"))
                    if any(name in text_fields for name in new_names):
                        return True
        return False

    def _implicit_replacement_fallback(self, turn, payload, validate):
        """v4 兜底：模型反复漏交隐式替换四件套时，由确定性规则补全同批操作。

        只在写入门禁确认隐式替换成立时构造；补丁仍须通过全部校验器，否则返回 None。
        """
        state = payload["state"]
        text = turn["user"]
        candidates = payload["extraction"]["state_candidates"]
        plan_candidates = [c for c in candidates
                           if c["target_domain"] == "research" and c["slot"] == "experiment_plan"]
        for previous in state["research"]["items"]:
            if previous.get("slot") != "experiment_plan" or previous.get("status") not in ("ACTIVE", "PAUSED"):
                continue
            if not parttime_gate._same_experiment(previous, text, parttime_gate.DOMAIN_PROFILES["research"]):
                continue
            new_names = parttime_gate._cn_methods(text) - parttime_gate._cn_methods(previous.get("title", ""))
            if not new_names:
                continue
            new_name = max(new_names, key=len)
            evidence = plan_candidates[0]["evidence"] if plan_candidates else None
            if not evidence or evidence not in text:
                span = parttime_gate._COMPLETED.search(text)
                if not span:
                    continue
                start = max(0, text.rfind("，", 0, span.start()) + 1)
                evidence = text[start:text.find("。", span.end()) + 1 if "。" in text[span.end():] else len(text)]
            # 中性 ID：旧条目 ID 常含旧方法名（如 exp_thematic_analysis），
            # 沿用会把退役名带进 ACTIVE 条目的标识，诱导读取模型颠倒替换方向。
            from hashlib import sha256 as _sha
            new_id = "exp_v4_" + _sha(new_name.encode("utf-8")).hexdigest()[:10]
            # 保留本轮原话中的后续计划（如“等周末核对理论饱和度”），否则待办随兜底丢失。
            followup = ""
            m = re.search(r"[。；;]\s*([^。；;]*(?:等|下一步|接下来|随后|再|待)[^。；;]*[。]?)", text)
            if m:
                followup = m.group(1).strip()
            full_evidence = evidence if evidence in text else text
            content = evidence + ("；" + followup if followup and followup not in evidence else "")
            checkpoint = None
            if followup:
                checkpoint = {"stopped_at": evidence.rstrip("。"),
                              "next_action": followup.rstrip("。"), "estimated_effort": "待确认"}
            item = {"id": new_id, "slot": "experiment_plan", "cardinality": previous.get("cardinality", "single"),
                    "title": new_name, "content": content, "status": "ACTIVE",
                    "status_reason": "用户报告已按新方法完成同一研究对象的核心步骤，隐式替换旧方案",
                    "evidence": evidence, "checkpoint": checkpoint, "superseded_by": None}
            if previous.get("project_id"):
                item["project_id"] = previous["project_id"]
            ops = [{"op": "ADD_ITEM", "domain": "research", "item": item},
                   {"op": "UPDATE_STATUS", "domain": "research", "target_id": previous["id"],
                    "fields": {"status": "STALE", "status_reason": f"已被 {new_name} 隐式替换",
                               "checkpoint": None, "superseded_by": new_id}}]
            pid = previous.get("project_id")
            parent = next((r for r in state["research"]["items"]
                           if r["id"] == pid and r.get("slot") == "active_project"), None)
            if parent:
                content = parent.get("content", "").replace(
                    previous.get("title", "").split("整理")[0], new_name)
                if new_name not in content:
                    content = (content.rstrip("。") + "；现行方法为" + new_name + "。")
                ops.append({"op": "REFINE_ITEM", "domain": "research", "target_id": pid,
                            "fields": {"content": content}})
            switch = payload["extraction"].get("domain_switch", {})
            if switch.get("occurred") and switch.get("to_domain") == "research":
                ops.append({"op": "UPDATE_SHARED",
                            "single_updates": {"current_active_domain": "research"}})
            decision = {"reasoning": "v4 确定性兜底：隐式替换四件套由规则补全，证据为用户原话。", "ops": ops}
            if not plan_candidates:
                # 校验闭包引用外层 payload 的 extraction；补齐候选须就地更新该列表。
                candidates.append({"target_domain": "research", "slot": "experiment_plan",
                                   "summary": f"已按 {new_name} 完成核心步骤", "evidence": evidence})
            try:
                validate(decision)
            except (ValueError, llm_service.LLMError, TypeError, KeyError):
                if not plan_candidates:
                    candidates.pop()
                return None
            return decision
        return None

    def _handoff_reply(self, system, payload, check, select=None):
        from .handoffs import feedback_messages
        directory = self.root / "read_receipts" / uuid4().hex
        def store(name, value):
            _replace_file(directory / (name + ".json"), json.dumps(value, ensure_ascii=False, indent=2) + "\n")
        delivered = [{"role":"system","content":system},
                     {"role":"user","content":json.dumps(payload, ensure_ascii=False)}]
        phase, calls = "initial", []
        def received(record):
            calls.append(phase)
            store(f"{phase}_http_{len(calls)}",record)
        observer = getattr(self.client,"observe_read_receipts",None)
        with observer(received) if observer else nullcontext():
            first = self.client.text(system,payload)
            feedback = check(payload["records"], first)
            store("initial", {"messages":delivered,"response":first,"feedback":feedback})
            if not feedback:
                return first
            phase = "correction"
            messages = feedback_messages(delivered, first, feedback)
            converse = getattr(self.client,"text_messages_once",None)
            if converse:
                store("correction_request",{"messages":messages})
                second = converse(messages)
            else:
                # Preserve the existing system/text interface for custom clients.
                followup = {**payload,"previous_reply":first,"feedback":messages[-1]["content"]}
                store("correction_request",{"system":system,"payload":followup})
                second = self.client.text(system,followup)
            chosen = select(payload["records"], first, second) if select else "revised"
            returned = first if chosen == "initial" else second
            store("correction", {"response":second,"remaining_feedback":check(payload["records"],second),
                                 "selected":chosen,"selected_feedback":check(payload["records"],returned)})
            return returned

    def answer(self, probe):
        from . import handoffs
        request = _question(probe)
        state = self.engine.snapshot()
        def addressed_draft():
            context = handoffs.public_meeting_context(state, self.handoff_id, self.engine.history())
            records = handoffs.outbound_records(state, self.handoff_id, probe.get("recipient"),
                                                probe.get("selected_slot"), meeting_context=context)
            return self._handoff_reply(handoffs.DRAFT_INSTRUCTIONS_ZH,
                                       {"timestamp":probe["timestamp"],"recipient":probe.get("recipient"),"records":records},
                                       handoffs.draft_feedback, handoffs.select_draft)
        def meeting_plan():
            context = handoffs.build_private_plan_context(state, self.handoff_id, self.engine.history(),
                                                          as_of=probe["timestamp"])
            return self._handoff_reply(handoffs.PRIVATE_PLAN_INSTRUCTIONS_ZH,
                                       {"timestamp":probe["timestamp"],"question":probe["query"],"records":context},
                                       handoffs.plan_feedback)
        if self.handoff_id is not None and ("recipient" in probe or probe.get("purpose") == "external"):
            return addressed_draft()
        if self.handoff_id is not None and probe.get("purpose") == "private_plan":
            return meeting_plan()
        shared = state["shared_resource"]
        current = shared["single_slots"].get("current_active_domain", {}).get("value")
        anchored = self.anchored
        version = self.state_version
        revised = anchored and version >= 3
        client = (parttime_reader.QueryCheckpoint(self.client, self.root, state, request, _replace_file,
                                                   version=version)
                  if anchored else self.client)

        def check_route(result):
            if result.get("target_domain") not in QUERY_DOMAINS:
                raise ValueError("target_domain 必须属于 research、work 或 cross_domain")
            scopes = ("planning", "external", "progress", "recovery") if revised else ("planning", "external", "progress")
            if anchored and result.get("resource_scope") not in scopes:
                raise ValueError("resource_scope 必须属于 " + "、".join(scopes))
            if any(ref not in request["user_query"] for ref in _strings(result, "premise_references")):
                raise ValueError("premise_references 必须逐字摘自本题 user_query")

        # Identify references before the model sees any Wiki records.
        route_system = prompts.PARTTIME_ROUTE + (parttime_reader.ROUTE_SCOPE if anchored else "")
        if revised:
            route_system += parttime_reader.RECOVERY_SCOPE
        route = _checked_json(client, route_system, {
            **request, "stage": "route", "current_active_domain": current,
        }, check_route)
        target = route["target_domain"]
        if version >= 4 and target != "research" and re.search(r"导师|审稿人|期刊", request["user_query"]):
            # v4 角色绑定：对外学术收件人无条件锁科研域，切断近因惯性。
            target = "research"
        scope = route.get("resource_scope", "planning")
        if self.handoff_id is not None and scope == "external":
            return addressed_draft()
        if (self.handoff_id is not None and scope == "planning" and target in ("work","cross_domain") and
                re.search(r"会期|开会|工作会|碰头|约见|商谈|会议|会面|接手人", request["user_query"])):
            return meeting_plan()
        recovery = scope == "recovery"
        if recovery:
            scope = "planning"
        references = route["premise_references"]
        domains = DOMAINS if target == "cross_domain" else (target,)
        records = [row for d in domains for row in state[d]["items"]]
        candidates = (parttime_reader.released_schedule_candidates(records, shared, request["timestamp"])
                      if anchored and version >= 5 and scope in ("planning", "external") else {})
        archived = {row["id"]: row for row in records if row["status"] in ("STALE", "IMPACTED")}
        if anchored:
            index = [{k: row[k] for k in ("id", "slot", "title", "content", "status") if row.get(k)}
                     for row in archived.values()]
        else:
            index = [{k: row[k] for k in ("id", "slot", "title", "content", "status", "evidence", "window") if k in row}
                     for row in records if references or row["id"] not in archived]
        request["target_domain"] = target

        def check_audit(result):
            if not isinstance(result.get("matches"), list):
                raise ValueError("matches 应为数组")
            for match in result["matches"]:
                if not isinstance(match, dict) or match.get("id") not in archived:
                    raise ValueError("前提校验只能引用目标领域的 STALE 或 IMPACTED 条目")
                if match.get("reference") not in references:
                    if version >= 4 and isinstance(match.get("reference"), str):
                        # v4：模型常把引用改写为条目措辞。若改写与某已提取片段
                        # 高度重叠且该片段逐字在问句中，确定性归位到该片段。
                        raw = re.sub(r"\s+", "", match["reference"])
                        best, best_ratio = None, 0.0
                        for ref in references:
                            compact = re.sub(r"\s+", "", ref)
                            if not compact or not raw:
                                continue
                            overlap = sum(1 for ch in set(raw) if ch in compact) / max(len(set(raw)), 1)
                            if overlap > best_ratio:
                                best, best_ratio = ref, overlap
                        if best is not None and best_ratio >= 0.8:
                            match["reference"] = best
                        else:
                            raise ValueError("每个前提命中都必须对应本题已提取的逐字片段")
                    else:
                        raise ValueError("每个前提命中都必须对应本题已提取的逐字片段")
                item = archived[match["id"]]
                quote = _required_string(match, "item_quote")
                if not any(quote in item[k] for k in ("title", "content", "evidence")):
                    raise ValueError("item_quote 应逐字标识命中条目里的同一个对象")

        audit = {"matches": []}
        if not anchored or (references and archived):
            audit = _checked_json(client, prompts.PARTTIME_AUDIT, {
                **request, "stage": "audit", "items": index, "premise_references": references,
            }, check_audit)
        matched_premises = [{**archived[m["id"]], "query_reference": m["reference"]}
                            for m in audit["matches"]]

        items = []
        for row in records:
            if row["status"] in ("ACTIVE", "PAUSED"):
                item = {k: row[k] for k in ("id", "status", "slot", "title", "content", "checkpoint", "deadline",
                                            "window", "evidence", "updated_at")
                        if k in row}
                # Predecessors are labels for explaining a change of course, never executable tasks.
                item["replaces"] = [old["title"] for old in archived.values() if old["superseded_by"] == row["id"]]
                if anchored:
                    item = {k: v for k, v in item.items() if v and k != "evidence"
                            and (k != "replaces" or matched_premises)}
                    # Project summaries can predate a method replacement. Its live plan and
                    # individual deliverables carry the authoritative technical details.
                    if row["slot"] == "active_project":
                        item = {k: item[k] for k in ("id", "status", "slot", "title")}
                items.append(item)
        allowed = {row["id"] for row in items}

        def check_answer(result):
            reply = _required_string(result, "final_response")
            if anchored:
                if scope == "external":
                    parttime_reader.check_external_draft(reply, request["timestamp"], request["user_query"], records,
                                                         calendar=calendar if revised else None, current_only=revised,
                                                         allow_past=version >= 5)
                elif revised:
                    parttime_reader.check_calendar(reply, request["timestamp"], calendar,
                                                   allow_past=version >= 4)
                    if target == "research" and recovery:
                        parttime_reader.check_recovery_opening(reply, records, request["timestamp"])
                if "selected_ids" in result:
                    result["selected_ids"] = parttime_reader.selected_items(result["selected_ids"], allowed, resource_ids)
                return
            invalid = set(_strings(result, "selected_ids")) - allowed
            if invalid:
                raise ValueError(f"selected_ids 只能引用提供的 ACTIVE 或 PAUSED 条目。无效 ID：{sorted(invalid)}。"
                                 f"可选 ID：{sorted(allowed)}。匹配到的失效前提仅用于解释；"
                                 "本回答不选择任何可执行条目时返回空数组。")

        answer_payload = {**request, "stage": "answer", "items": items}
        if self.handoff_id is not None and scope == "planning":
            answer_payload["current_work_handoff"] = handoffs.private_records(state, self.handoff_id)
        if candidates:
            answer_payload["schedule_candidates"] = list(candidates.values())
        if anchored:
            still_affected = [r for r in archived.values() if r["status"] == "IMPACTED" and r["id"] not in candidates]
            affected = [r for r in still_affected if r.get("deadline")
                        and r["slot"] == "writing_milestone"]
            if version >= 5 and scope == "external":
                # v5：外发草稿须能交代"原计划是什么、为何失效"；IMPACTED 的执行承诺同样附入，
                # 带 status_reason 供模型说明因果，但不作为可执行条目。
                affected += [r for r in still_affected if r["slot"] == "schedule_commitment" and r not in affected]
            fields = ("title", "status", "deadline", "content")
            if scope == "planning" or (version >= 5 and scope == "external"):
                fields += ("status_reason",)
            affected_rows = [{k: r[k] for k in fields if r.get(k)} for r in affected]
            if version >= 5 and scope == "external":
                # v5：失效原因可穿透，但其中的工作业务细节（排班/病历/地点）仍须脱敏。
                for row in affected_rows:
                    if row.get("status_reason"):
                        row["status_reason"] = parttime_reader.redact_external_constraint(
                            row["status_reason"], keep_window=True)
            answer_payload["affected_deliverables"] = affected_rows
            detail = ("id", "title", "content", "updated_at", "status", "status_reason", "deadline", "window")
            if scope != "planning":
                detail = tuple(k for k in detail if k != "status_reason")
            answer_payload["matched_premises"] = []
            for r in matched_premises:
                match = {k: r[k] for k in detail if r.get(k)}
                if r["id"] in candidates:
                    match["current_disposition"] = "原占用已解除，此条说明此前的冲突。"
                answer_payload["matched_premises"].append(match)
            causal_text = " ".join(r["status_reason"] for r in affected + matched_premises if r["status"] == "IMPACTED")
            causal_ids = set(re.findall(r"[A-Za-z0-9_-]+", causal_text))
            resources = parttime_reader.project_resources(shared, domains, scope, request["timestamp"], archived, causal_ids,
                                                          external_redaction=version >= 4,
                                                          keep_causal_description=version >= 5,
                                                          current_resources=version >= 5)
            resource_ids = {r["id"] for rows in resources.values() if isinstance(rows, list) for r in rows if "id" in r}
            resource_ids.update(candidates)
            answer_payload["shared_resource"] = resources
            answer_system = parttime_reader.ANSWER
            if candidates:
                answer_system += parttime_reader.SCHEDULE_CANDIDATE_GUIDANCE
            if revised:
                calendar = parttime_reader.calendar_dates(request["timestamp"])
                answer_payload["calendar"] = calendar
                answer_system += parttime_reader.CALENDAR_GUIDANCE
            if scope == "external":
                if revised:
                    answer_system += parttime_reader.CURRENT_ONLY_DRAFT
                else:
                    answer_payload["calendar"] = parttime_reader.calendar_dates(request["timestamp"], days=10)
                    answer_system += parttime_reader.EXTERNAL_DRAFT
            if scope == "planning" and not revised:
                answer_system += (
                    "\n切回任务时先用一两句定位断点：写清已做到的具体位置和原记录给出的完成比例，"
                    "区分已经抵达的地点、当下条件和随后要发生的安排，再建议最小可行动作。"
                    "核实一个早先计划时，按记录交代新占用何时出现、何时实际开始和如何影响截止；"
                    "资源 updated_at 是该占用的记录更新时间，window 是执行时间。"
                    "原计划后来更换过的方法不要说成最初就采用。"
                )
            elif scope == "progress":
                answer_system += "\n若范围内无交付受影响的原因，简述交期状态即可，不要推测技术原因。"
            if version >= 4 and scope in ("progress", "external"):
                answer_system += ("\n方法的替代方向以条目状态为准：items 中的 ACTIVE 条目是现行方法，"
                                  "STALE 条目是被替代的旧方法。只报告现行方法及其进展，"
                                  "不得把旧方法说成现行、也不得把替代方向写反。")
            if revised and scope == "planning":
                answer_system += ("\n核实失效安排时，引用 status_reason 保留的首次跨域记录，"
                                  "说明何时被通知、因何事临时改派，再分别交代出发或执行时刻、后续占用和原交期。"
                                  "若资料只保留早先的时间和交付，复述这两者即可，不把后来采用的技术方法回填到原计划。")
                # Apply the recovery instruction to the fallback planning route as well.
                if target == "research" and (recovery or not references):
                    answer_system += parttime_reader.RECOVERY_OPENING
        else:
            resources, causes = _read_resources(shared, domains, matched_premises)
            answer_payload.update(shared_resource=resources, matched_premises=matched_premises, impact_resources=causes)
            answer_system = prompts.PARTTIME_ANSWER
        answer = _checked_json(client, answer_system, answer_payload, check_answer)
        return answer["final_response"]
