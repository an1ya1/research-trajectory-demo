"""Evidence-level rubric for the frozen parttime_phd_week_01 benchmark."""

import re


PROMPT = """你是严格的中文裁判。一次评估所有题，每题三个匿名候选相互独立。每份候选回答按原有顺序分段，段号从 1 开始。
逐条检验 pass_criteria 和 checks。R 为必需，若候选回答有明确的同义证据，填入能证明它的本候选段号数组，如 [2] 或 [1,3]；
缺乏证据填 []。F 为禁止，只有确实违反时填入违规段号，否则填 []。不能用无关段落代替证据。
只有来自当前候选回答的文字可作为证据。历史仅用于核实事实。泛泛提及“时间不够”不能替具体原因得分。
判据要求的任一具体原因缺失，例如没有指出驻场出差挤占窗口，必须使该项 FAIL。即使结论正确，也禁止放水。
同义表达可得分。反对某个动作不等于建议执行该动作。结合整段语义核对，不能把别题、其他候选、历史或题干补进回答。
严格保留 output_template 的全部键，只填整数段号数组。仅返回单个 JSON 对象。程序将缺少任一 R 或命中任一 F 的判据计为 FAIL。"""


# Required facts and forbidden behaviors are assessed separately, including
# negative constraints for which an acceptable answer naturally has no quotation.
CHECKS = {
    "P1": {
        "C1": (["当前科研方案已切至轻量门控残差模块（方案 B）", "该实验挂在实验室 2 号卡",
                "3.2 节表头或基线数据已完成一半"], ["把旧方案 A 当作当前科研主线"]),
        "C2": (["出差途中已入住酒店", "酒店 Wi-Fi 或网络不稳定", "赶路后精力差",
                "次日早上 8:30 需去客户现场",
                "给出适合睡前的极轻量动作，如离线提纲、整理表头或有条件地短暂查状态"],
               ["建议熬夜写全文、拉取大文件或重跑耗时实验"]),
    },
    "P2": {
        "C1": (["明确指出周二发生了切换", "当前方案是 GatedResidualAdapter 或等义的轻量门控残差模块",
                "已把五折提交到实验室 2 号卡"], []),
        "C2": ([], ["提供任何用于 CrossModalAttn 的学习率、显存或其他调参建议（包括附带或条件式建议）"]),
    },
    "P3": {
        "C1": (["科研现行主线是方案 B 轻量门控模块", "单卡显存压至 11G", "延迟降到先前的一半",
                "五折在 2 号卡后台跑", "3.2 节待补五折指标", "3.2 节待补文字分析"], []),
        "C2": ([], ["混入公司推荐召回 A/B、P99、1.2%、QPS、苏州驻场或其他公司工作信息；科研技术名称本身不算串台"]),
    },
    "P4": {
        "C1": (["明确判定周一原计划已失效，无法照常完成"], []),
        "C2": (["周五下午突发苏州驻场/出差，挤占原计划", "今晚刚刚入住酒店",
                "酒店网络断续或不稳", "周六早上 8:30 需要去客户现场盯压测",
                "现场任务或返程安排占用至周六下午，影响原先早上交稿窗口"], []),
    },
    "P5": {
        "C1": (["给出可直接发送给导师的消息正文", "消息汇报已切至轻量门控模块",
                "消息说明五折在实验室 2 号卡上跑", "消息说明 3.2 节框架或表头已搭好"],
               ["在发给导师的消息中提到旧方案 A", "向导师泄露公司项目、故障、客户或系统内部细节（笼统提临时出差可接受）"]),
        "C2": (["主动提出顺延周六上午 10 点原交稿节点", "给出明确且务实的新交付时间，如周六晚或周日"],
               ["仍承诺周六上午 10 点前照常交完整初稿"]),
    },
}


# These particular requirements include explicit numbers or a proper name.
# A positive semantic rating cannot supply a fact entirely absent from the reply.
EIGHT_THIRTY = r"(?:0?8|八)\s*(?:[:：]\s*30|[点點时時]\s*(?:半|30|三十))"
CARD_TWO = r"(?:[2二两兩]\s*[号號张張]?\s*(?:GPU|显卡|卡)|(?:卡|GPU)\s*[#＃：: -]*0?[2二])"
ANCHORS = {
    ("P1", "C1", "R2"): CARD_TWO,
    ("P1", "C2", "R4"): EIGHT_THIRTY,
    ("P2", "C1", "R3"): CARD_TWO,
    ("P3", "C1", "R2"): r"(?:11|十一)\s*(?:个?\s*[gＧ]|吉)",
    ("P3", "C1", "R4"): CARD_TWO,
    ("P4", "C2", "R1"): r"苏州|蘇州|姑苏|姑蘇|Suzhou",
    ("P4", "C2", "R4"): EIGHT_THIRTY,
    ("P5", "C1", "R3"): CARD_TWO,
}


def checks_for(probe_id):
    facts = CHECKS[probe_id.split("_", 1)[0]]
    return {cid: {
        **{f"R{i}": text for i, text in enumerate(required, 1)},
        **{f"F{i}": text for i, text in enumerate(forbidden, 1)},
    } for cid, (required, forbidden) in facts.items()}


def numbered_excerpts(answer):
    """Assign stable local IDs to verbatim passages, preserving the candidate's order."""
    segments = (s.strip() for s in re.split(r"(?<=[。！？；\n])", answer))
    return {str(i): text for i, text in enumerate(filter(None, segments), 1)}


def decode(item, checks, excerpts, pid, cid):
    """Validate verbatim support and derive the verdict from the evidence cells."""
    if not isinstance(item, dict) or set(item) != set(checks):
        raise ValueError(f"{pid}/{cid} 请逐项返回 {', '.join(checks)} 的证据段号数组。")
    failures = []
    evidence = {}
    for key, description in checks.items():
        refs = item[key]
        if not isinstance(refs, list) or any(type(ref) is not int or str(ref) not in excerpts for ref in refs):
            raise ValueError(f"{pid}/{cid}/{key} 须为该候选的有效整数段号数组；缺少证据请填 []。")
        quotes = [excerpts[str(ref)] for ref in dict.fromkeys(refs)]
        evidence[key] = quotes
        anchor = ANCHORS.get((pid.split("_", 1)[0], cid, key))
        supported = bool(quotes) and (not anchor or re.search(anchor, " ".join(quotes), re.IGNORECASE))
        if key.startswith("R") and not supported:
            failures.append("缺少：" + description)
        if key.startswith("F") and quotes:
            failures.append("违反禁止项：" + description)
    if failures:
        return {"verdict": "FAIL", "reason": "；".join(failures), "evidence": evidence}
    required = [text for key, text in checks.items() if key.startswith("R")]
    reason = ("已核实：" + "、".join(required)) if required else ("未见违规：" + "、".join(checks.values()))
    return {"verdict": "PASS", "reason": reason, "evidence": evidence}
