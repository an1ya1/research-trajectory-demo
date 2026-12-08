"""Project identity checks for the state-adjudicated experiment's writer."""

import re


DOMAIN_PROFILES = {
    "research": {
        "project": "论文第三章的跨模态消融实验与导师交付",
        "anchors": ["论文第三章", "消融", "跨模态", "CrossModalAttn", "GatedResidualAdapter",
                    "实验室 GPU", "导师", "论文", "3.2 节"],
    },
    "work": {
        "project": "公司后端服务、推荐召回及客户生产运维",
        "anchors": ["后端服务", "推荐召回", "商户", "租户", "缓存", "网关", "QPS", "P99",
                    "产品", "运维", "封板", "客户", "驻场", "值班", "机房", "线上流量"],
    },
}

EXTRACT_GATE = """
先检查输入 domain_profiles 中两个项目的身份，再提取状态。project_route 是按本轮用户原话核对的项目路由。
方案 A/B、实验、证明、延迟是共用词，不提供项目归属证据。工作锚词命中时一律归 work；
企业推荐召回 A/B、缓存验证、离线或线上指标及封板材料使用 work.task/deliverable 等工作槽。
work 轮 detected_domain 必须是 work，所有领域条目归 work，公共时间/精力约束另归 shared_resource。
助手建议不作用户证据。资料中的方法名只是身份锚点，仅在本轮用户真的提到时才能提取方法变更。
当已有项目切换到 work/research 时同步 domain_switch；当前项目未初始化时 from_domain 不虚构。
出现任一项目的身份锚点时，仍按该项目提取事实和资源变化，即使本轮语气像闲聊。
"""

ADJUDICATE_GATE = """
先核对 state 的两个 domain_profile。工作域的事实只能写工作条目或共享资源，
对科研只可经资源传播将已有的执行承诺或交付目标标为 IMPACTED。勿因用户切换到公司工作就暂停或淘汰后台实验。
遇到商户、客户、机房、产品、运维、线上流量等工作证据时，拒绝把业务内容写入科研任务。
只有用户证据能定位到原科研项目及同一实验实现，并明确更换/撤销方法时，才能把其 ACTIVE/PAUSED
experiment_plan 标 STALE。隐式替换同样成立：用户报告已按新方法完成同一研究对象的核心步骤
（如同一批访谈已按新编码方法完成编码），即视为旧方法被替代，应标 STALE 并填 superseded_by。
隐式替换必须同一批完成四件事：extraction 输出 research.experiment_plan 候选引用该句原话；
ADD_ITEM 新方法（带 project_id）；UPDATE_STATUS 旧方案 STALE＋superseded_by；
REFINE_ITEM 项目总览 content 改用新方法名。缺任何一件都会被校验拒绝。
核对原记录的项目、代码/方法及实验协议；同名“方案 B”、相近性能指标均不足以替代。
新增并行方案或小样本试用不淘汰原主线。
更新已存在实验时保留可辨识的技术名称、实验协议与设备。不要用 domain_profile 中的示例补造实验状态。
"""


def _norm(text):
    return re.sub(r"\s+", "", text).casefold()


def _anchors(text, profile):
    normalized = _norm(text)
    return {anchor for anchor in profile["anchors"] if _norm(anchor) in normalized}


def _profiles(state):
    return {domain: state[domain].get("domain_profile", default)
            for domain, default in DOMAIN_PROFILES.items()}


def extraction_context(turn, state):
    profiles = _profiles(state)
    work_evidence = _anchors(turn["user"], profiles["work"])
    if turn.get("_clause_domain") in ("work","research"):
        route=turn["_clause_domain"]
    elif work_evidence:
        route = "work"
    elif _anchors(turn["user"], profiles["research"]):
        route = "research"
    else:
        route = turn["domain_hint"]
    return {"domain_profiles": profiles, "project_route": route}


def validate_extraction_gate(extraction, turn, state):
    context = extraction_context(turn, state)
    route = context["project_route"]
    if extraction["detected_domain"] == "chitchat" and not any(
            _anchors(turn["user"], profile) for profile in context["domain_profiles"].values()):
        return
    if extraction["detected_domain"] != route:
        raise ValueError(f"项目门禁：本轮属于 {route}，请按该项目重做归域，通用实验词不构成项目锚点。")
    for c in extraction["state_candidates"]:
        if c["target_domain"] not in (route, "shared_resource"):
            raise ValueError(f"项目门禁：本轮领域候选必须属于 {route}，资源约束另归 shared_resource。")
        if c.get("source_domain") in ("work", "research") and c["source_domain"] != route:
            raise ValueError(f"项目门禁：本轮新资源的来源必须是 {route}。")
    current = (state["shared_resource"]["single_slots"].get("current_active_domain") or {}).get("value")
    switch = extraction["domain_switch"]
    if current and ((route != current) != switch["occurred"] or (switch["occurred"] and switch["to_domain"] != route)):
        raise ValueError(f"项目已从 {current} 转至 {route}，domain_switch 必须与实际项目路由一致。")


_CHANGE = re.compile(r"切成|切换|换成|改成|改用|改为|替换|替代|停用|放弃|取代|不再用|废弃|撤销")
_CODE = re.compile(r"代码库|训练脚本|融合模块|实验脚本|默认模块|实现路径")
_SAME_CODE = re.compile(r"(?:原来|之前|当前|现有|同一|原有)(?:的|这套|这份)?(?:训练脚本|代码库|融合模块|实验脚本)")
_OTHER_PROJECT = re.compile(r"(?:另(?:一个|一项|一篇|一套|一份)|无关的?|不同的?|独立的?)"
                            r"(?:科研)?(?:课题|论文|项目|代码库|实验体系|实现体系)")
_METHOD_NAME = re.compile(r"[a-zA-Z][a-zA-Z0-9_]{3,}")
_FOLDS = re.compile(r"(\d+|[一二三四五六七八九十]+)折")
_DIGITS = str.maketrans("一二三四五六七八九", "123456789")


# 规范方法名词典：中文无分词边界，贪婪正则会吞进动词造成新旧名假交集。
# 只做包含匹配；未收录的方法名走英文锚词或显式更换动词路径，宁缺勿滥。
_CN_METHOD_LEXICON = ("主题分析法", "扎根理论三级编码", "扎根理论", "内容分析法", "叙事分析法", "现象学分析",
                      "多元 Logistic 回归", "多元Logistic回归", "单因素回归", "多元回归", "Logistic 回归",
                      "Cox 比例风险模型", "Cox比例风险模型", "倾向性评分匹配", "PSM")


def _cn_methods(text):
    normalized = _norm(text)
    return {name for name in _CN_METHOD_LEXICON if _norm(name) in normalized}
_COMPLETED = re.compile(r"(?:完成了|已完成|完成了对|已按.{0,20}完成)")
_TRIAL = re.compile(r"试用|小样本|并行|主线不变|对照试|先试试")
# 画像锚词未覆盖的领域（文科/医学）以协议词衔接研究对象；子串包含匹配，避免中文滑窗分词错位。
_PROTOCOL_WORDS = ("访谈", "编码", "转录稿", "质性", "第四章", "饱和度", "类属", "问卷",
                   "主分析", "基线", "队列", "样本", "回归", "脚本", "交叉验证", "消融",
                   "实验室云盘", "NVivo", "R脚本")


def _implicit_replacement(previous, turn_text, old_anchors, new_anchors):
    """隐式替换：只报新方法完成态，但研究对象与协议锚点连续、方法确已易名。

    旧方法名只认 title——冻结库中 content 和 evidence 都可能已被后续进展覆盖成新方法名
    （week_02 即被缝合污染），标题才是该条目身份的稳定标识。
    """
    if _TRIAL.search(turn_text) or not _COMPLETED.search(turn_text):
        return False
    old_text = _norm(" ".join(previous.get(k, "") for k in ("title", "evidence")))
    old_names = _cn_methods(previous.get("title", ""))
    new_names = _cn_methods(turn_text)
    if not old_names or not new_names or old_names & new_names:
        return False
    shared = old_anchors & new_anchors
    protocol = {a for a in shared if not _METHOD_NAME.fullmatch(a) and a not in old_names}
    if protocol:
        return True
    # 至少两个协议词同时出现在旧条目原话与本轮原话中，防止仅凭“论文”等泛词误杀。
    new_text = _norm(turn_text)
    shared_words = {w for w in _PROTOCOL_WORDS if _norm(w) in old_text and _norm(w) in new_text}
    return len(shared_words) >= 2


def _same_experiment(previous, turn_text, profile):
    old = " ".join(previous.get(k, "") for k in ("title", "content", "evidence"))
    old_anchors = _anchors(old, profile)
    new_anchors = _anchors(turn_text, profile)
    if _OTHER_PROJECT.search(turn_text):
        return False
    if not _CHANGE.search(turn_text):
        # 隐式替换不依赖画像锚词：文科/医学项目的锚词表可能未覆盖。
        return _implicit_replacement(previous, turn_text, old_anchors, new_anchors)
    if not old_anchors:
        # 显式更换动词 + 词典方法名易名 + 协议词衔接：画像未覆盖的领域同样成立。
        if _TRIAL.search(turn_text):
            return False
        old_names = _cn_methods(previous.get("title", ""))
        new_names = _cn_methods(turn_text)
        if not old_names or not new_names or old_names & new_names:
            return False
        old_text = _norm(" ".join(previous.get(k, "") for k in ("title", "evidence")))
        new_text = _norm(turn_text)
        shared_words = {w for w in _PROTOCOL_WORDS if _norm(w) in old_text and _norm(w) in new_text}
        return bool(shared_words)
    return _explicit_with_anchors(previous, turn_text, old, old_anchors, new_anchors)


def _explicit_with_anchors(previous, turn_text, old, old_anchors, new_anchors):
    shared = old_anchors & new_anchors
    if any(_METHOD_NAME.fullmatch(a) for a in shared):
        return True
    if _SAME_CODE.search(turn_text) and any(a in shared for a in ("论文第三章", "消融", "跨模态")):
        return True
    # Implicit replacement may name only the new implementation. Require a
    # changed code path, project-specific evidence and a shared experimental protocol.
    old_folds = set(_FOLDS.findall(_norm(old).translate(_DIGITS)))
    new_folds = set(_FOLDS.findall(_norm(turn_text).translate(_DIGITS)))
    research_line = any(_METHOD_NAME.fullmatch(a) or a == "论文第三章" for a in old_anchors)
    return bool(research_line and _CODE.search(turn_text) and old_folds & new_folds
                and any(_METHOD_NAME.fullmatch(a) for a in new_anchors))


def validate_decision_gate(decision, extraction, turn, state, *, refreshed_projects=()):
    context = extraction_context(turn, state)
    route, profiles = context["project_route"], context["domain_profiles"]
    prior = {r["id"]: r for r in state["research"]["items"]}
    for op in decision["ops"]:
        if op["op"] == "UPDATE_SHARED":
            domain = op.get("single_updates", {}).get("current_active_domain")
            if domain and domain != route:
                raise ValueError(f"项目门禁：当前活动域必须取 {route}。")
            continue
        if op.get("domain") != "research":
            continue
        fields = op.get("fields", {})
        previous = prior.get(op.get("target_id"), {})
        if route == "work":
            if (op["op"] == "REFINE_ITEM" and op["target_id"] in refreshed_projects
                    and previous.get("slot") == "active_project"):
                if set(fields) != {"content"}:
                    raise ValueError(f"跨域刷新 {op['target_id']} 时 fields 只能有 content，"
                                     f"请移除额外字段 {sorted(set(fields) - {'content'})}。")
                business = _anchors(fields["content"], profiles["work"])
                if business:
                    raise ValueError(f"{op['target_id']} 的总览含其他域细节 {sorted(business)}。"
                                     "仅在受影响子项的 status_reason 中保存具体起因，父卡只写本项目现状及待重排。")
                continue
            if (op["op"] == "UPDATE_STATUS" and fields.get("status") == "IMPACTED"
                    and previous.get("slot") in ("schedule_commitment", "writing_milestone", "milestone")):
                continue
            raise ValueError(f"项目门禁：工作证据不能用 {op['op']} 写入科研条目 "
                             f"{op.get('target_id', op.get('item', {}).get('id'))}；仅可标记受影响的已有承诺"
                             "以及用 REFINE_ITEM 同步更新与该变更相连的父卡 content。")
        detail = op.get("item", fields)
        content = " ".join(str(detail.get(k, "")) for k in ("title", "content", "evidence", "checkpoint"))
        if _anchors(content, profiles["work"]):
            raise ValueError("项目门禁：科研条目含业务运维标记，请删除混入的业务内容并核对来源。")
        if (op["op"] == "UPDATE_STATUS" and fields.get("status") == "STALE"
                and previous.get("slot") == "experiment_plan"):
            plan_evidence = any(c["target_domain"] == "research" and c["slot"] == "experiment_plan"
                                for c in extraction["state_candidates"])
            if not plan_evidence:
                raise ValueError("项目门禁：缺少同一科研课题或实验实现的替换证据；本轮 extraction 没有 "
                                 "research.experiment_plan 候选。方法变更（含只报新方法完成态的隐式替换）"
                                 "必须先在抽取中输出该槽位候选并引用原话，再提交 STALE；保留已有方案状态。")
            if not _same_experiment(previous, turn["user"], profiles["research"]):
                raise ValueError("项目门禁：缺少同一科研课题或实验实现的替换证据；须有更换动词或新方法完成态，"
                                 "且新旧方法名不同、研究对象协议连续。保留已有方案状态。")
