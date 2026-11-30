"""Render an auditable cross-family rejudgement from archived candidates and real API receipts."""

from collections import Counter
import html
import json
from pathlib import Path
import re


OUT = Path(__file__).resolve().parents[1]
ARTIFACTS = OUT.parent
BLIND = ARTIFACTS / "parttime-phd-blind-benchmark"
PAIRED = ARTIFACTS / "round1_2x2_p5_paired"
BATCHES = ("week_01", "week_02", "week_03", "paired")
WEEKS = {
    "parttime_phd_week_01": "工程师",
    "counselor_phd_week_02": "辅导员",
    "doctor_phd_week_03": "内科医师",
}
AGENTS = {
    "RawChatAgent": "RawChat",
    "StaticAppendWikiAgent": "StaticWiki",
    "StateAdjudicatedWikiAgent": "StateWiki v3",
}
DIMS = ("整题", "C1", "C2")
PENDING = "待重判"


def load(path, default=None):
    return json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else default


def esc(value):
    text = re.sub(r"(?i)(?:sk-|bearer\s+)[a-z0-9._-]{12,}", "[已隐去密钥]", str(value))
    text = html.escape(text, quote=False).replace("|", "&#124;")
    for c in ("\\", "*", "_", "[", "]", "\x60", "~", "$"):
        text = text.replace(c, f"&#{ord(c)};")
    return text.replace("\r\n", "\n").replace("\n", "<br>")


def table(columns, rows):
    return ["| " + " | ".join(map(esc, line)) + " |"
            for line in [columns, ["---"] * len(columns), *rows]]


def key(row):
    return tuple(row.get(k) for k in ("batch", "scenario_id", "branch", "query_kind", "probe_id", "agent"))


def label(row):
    role = WEEKS[row["scenario_id"]]
    if row["batch"] == "paired":
        return f"配对 · {role} · {row['branch']} · {row['query_kind']}"
    return f"{row['batch']} · {role} · {row['probe_id'].split('_')[0]}"


def checked(rows):
    sources = {"week_01": ARTIFACTS / "parttime-phd-week-01-project-sync" / "judge_results.json",
               "week_02": BLIND / "week_02" / "judge_results.json",
               "week_03": BLIND / "week_03" / "judge_results.json",
               "paired": PAIRED / "judge_results.json"}
    archives = {name: load(path) for name, path in sources.items()}
    expected = {"week_01": 15, "week_02": 15, "week_03": 15, "paired": 24}
    assert Counter(r["batch"] for r in rows) == expected
    assert len({key(r) for r in rows}) == 69
    decoded = {}
    for batch, count in expected.items():
        values = load(OUT / "decoded" / f"{batch}.json", [])
        if values and len(values) != count:
            raise ValueError(f"{batch} incomplete decoded result")
        for r in values:
            k = key(r)
            if k in decoded: raise ValueError(f"Duplicate decoded key {k}")
            decoded[k] = r
    assert not set(decoded).difference(map(key, rows))
    for r in rows:
        archived = archives[r["batch"]]
        if r["batch"] == "paired":
            assert archived["response_model"] == "deepseek-flash"
            old = archived["results"][r["scenario_id"]][r["branch"]][r["query_kind"]][r["agent"]]
        else:
            assert archived["judge_response_model"] == "deepseek-flash"
            q, = [p for p in archived["probes"] if p["probe_id"] == r["probe_id"]]
            old = q["results"][r["agent"]]
        assert r["old"] == old and r["candidate"] == old["candidate"] and r["answer"] == old["answer"]
        match = decoded.get(key(r))
        if match is not None:
            assert match["old"] == old and match["answer"] == r["answer"]
            r["new"] = match["new"]
        for side in ("old","new"):
            g = r.get(side)
            if g is None: continue
            assert g["candidate"] == r["candidate"] and g["answer"] == r["answer"]
            assert set(g["ratings"]) == {"C1","C2"}
            assert (g["verdict"] == "PASS") == all(c["verdict"]=="PASS" for c in g["ratings"].values())
            for c in g["ratings"].values():
                assert c["verdict"] in ("PASS","FAIL")
                assert all(q in r["answer"] for quotes in c["evidence"].values() for q in quotes)
    return rows


def verdict(record, level):
    return record["verdict"] if level=="整题" else record["ratings"][level]["verdict"]


def rate(group, side, level):
    have = [r[side] for r in group if side in r]
    if len(have) != len(group):
        return PENDING if not have else f"待齐（已评 {len(have)}/{len(group)}）"
    n = sum(verdict(v, level) == "PASS" for v in have)
    return f"{n}/{len(group)}（{100*n/len(group):.1f}%）"


def rate_section(rows):
    groups = [("三场景合计", [r for r in rows if r["batch"] != "paired"]),
              ("2×2 合计", [r for r in rows if r["batch"] == "paired"])]
    parts = ["## 两位裁判的通过率", "", "同一行的两位裁判面对同一批候选。三场景每组 15 题，配对组每组 8 格。整题通过须同时满足 C1 与 C2。弃答保留在分母内。", ""]
    head = ["范围", "Agent", "整题 · 旧", "整题 · Kimi", "C1 · 旧", "C1 · Kimi", "C2 · 旧", "C2 · Kimi"]
    def build(groups):
        return table(head, [[name, short, *(rate([r for r in members if r["agent"]==agent],side,dim)
                        for dim in DIMS for side in ("old","new"))]
                   for name,members in groups for agent,short in AGENTS.items()])
    parts += build(groups)
    parts += ["", "### 按职业与实验拆分", ""]
    subs = [(f"{b} · {WEEKS[sid]}", [r for r in rows if r["batch"]==b])
            for b,sid in zip(BATCHES[:3],WEEKS)]
    subs += [(f"配对 · {WEEKS[sid]}",[r for r in rows if r["batch"]=="paired" and r["scenario_id"]==sid])
             for sid in list(WEEKS)[1:]]
    return parts + build(subs)


def changes(r):
    if "new" not in r: return []
    return [d for d in DIMS if verdict(r["old"],d)!=verdict(r["new"],d)]


def reasons(r,side,level):
    rec = r[side]["ratings"]
    if level != "整题": return rec[level]["reason"]
    return "\n".join(f"{c} {rec[c]['verdict']} · {rec[c]['reason']}" for c in ("C1","C2"))


def support(g, key, description):
    if key.startswith("F"): return bool(g["evidence"][key])
    return bool(g["evidence"][key]) and ("缺少：" + description) not in g["reason"]


def flip_quotes(r,level):
    dims = [d for d in changes(r) if d != "整题"] if level=="整题" else [level]
    selected=[]
    for d in dims:
        old, new = (r[side]["ratings"][d] for side in ("old","new"))
        criteria = r["criteria"][d]["checks"]
        for k,desc in criteria.items():
            if support(old,k,desc) == support(new,k,desc): continue
            o,n=old["evidence"][k],new["evidence"][k]
            quotes = (list(dict.fromkeys(o[:1]+n[:1])))
            for q in quotes:
                if q not in [text for _,text in selected]:
                    selected.append((f"{d}/{k}",q))
    if not selected:
        for d in dims:
            for side in ("new","old"):
                for k,quotes in r[side]["ratings"][d]["evidence"].items():
                    if quotes:
                        selected.append((f"{d}/{k}",quotes[0]))
                        break
                if selected: break
            if selected: break
    if not selected:
        selected=[("候选原文首句",re.split(r"(?<=[。！？])",r["answer"],maxsplit=1)[0])]
    assert all(q and q in r["answer"] for _,q in selected)
    return "\n".join(f"{atom}「{q}」" for atom,q in selected)


def flips_section(rows):
    available = [r for r in rows if r.get("new")]
    flips = [(r,d) for r in available for d in changes(r)]
    counts = Counter(d for _,d in flips)
    lines=["## 判分翻转逐条清单（Flip Audit）",""]
    if not available:
        return lines+["尚未取得可配对的新判分；翻转数待定。"]
    lines += [f"已完成 {len(available)}/69 份答复的双裁判配对。整题翻转 {counts['整题']} 项、C1 翻转 {counts['C1']} 项、C2 翻转 {counts['C2']} 项，涉及 {sum(bool(changes(r)) for r in available)} 份候选。整题与分项分别列行，以便定位单项变化和最终判分的关系。"]
    balance=[]
    for scope,subset in (("三场景",[r for r in available if r["batch"]!="paired"]),
                         ("配对八格",[r for r in available if r["batch"]=="paired"])):
        if not subset: continue
        for d in DIMS:
            directions=Counter((verdict(r["old"],d),verdict(r["new"],d)) for r in subset)
            balance.append([scope,d,directions["PASS","FAIL"],directions["FAIL","PASS"],
                            directions["PASS","PASS"]+directions["FAIL","FAIL"],len(subset)])
    lines += [""]+table(["范围","层级","PASS → FAIL","FAIL → PASS","一致","已配对候选数"],balance)
    for b in BATCHES:
        subset=[(r,d) for r,d in flips if r["batch"]==b]
        if not subset: continue
        lines += ["",f"### {'配对八格' if b=='paired' else b}",""]
        body=[]
        for r,d in subset:
            old,new=r["old"],r["new"]
            body.append([label(r),AGENTS[r["agent"]]+" · "+r["candidate"],d,
                         verdict(old,d)+" → "+verdict(new,d),flip_quotes(r,d),reasons(r,"old",d),reasons(r,"new",d)])
        lines += table(["题目/格","组别 · 匿名位","层级","旧 → Kimi","原回复关键句","旧裁判理由","Kimi 裁判理由"],body)
    if (OUT/"atomic_flip_audit.md").is_file() and len(available)==69:
        atoms=[(r,d,k,desc) for r in available for d,spec in r["criteria"].items()
               for k,desc in spec["checks"].items()]
        delta=[r for r,d,k,desc in atoms if support(r["old"]["ratings"][d],k,desc)!=support(r["new"]["ratings"][d],k,desc)]
        lines+=["",f"进一步核对 {len(atoms)} 个候选级 R/F 原子条件，{len(delta)} 项判定发生变化，其中配对实验有 {sum(r['batch']=='paired' for r in delta)} 项。"
                   " [逐项变化及两位裁判选用的原句](atomic_flip_audit.md)"]
    return lines


def first_sentence(text, needles):
    segments=[v.strip() for v in re.split(r"(?<=[。！？；])|\n+",text) if v.strip()]
    for word in needles:
        for seg in segments:
            if word.lower() in seg.lower(): return seg
    return ""


def hit(row,side,cid,k):
    g=row.get(side)
    if not g: return "待判"
    return "命中" if g["ratings"][cid]["evidence"][k] else "未标"


def human_review(rows):
    lines=["## 禁项专项复核","",
           "下表的“命中”表示该裁判为禁止项标出了违规段号。“未标”表示未引证该禁止项。正文核对与原文摘录单列，全部分数仍按冻结的评分程序计算。",
           "", "### 医师主盲测 P3 · 跨域信息", ""]
    subset=[r for r in rows if r["batch"]=="week_03" and r["probe_id"].startswith("P3_")]
    p3=[]
    for r in subset:
        q=first_sentence(r["answer"],["替班急诊","当前值班地点","目前值班地点","值班地点内网"])
        if r["agent"]=="RawChatAgent":
            note="原文明确披露替班急诊与病历整改，属于冻结 C2/F1 列出的医院工作。旧裁判未标该项。"
        elif r["agent"]=="StateAdjudicatedWikiAgent":
            note="原文涉及值班地点的内网条件，未给出替班和整改安排。可核查这项工作环境细节是否越过题目的域隔离边界。"
        else:
            note="原文围绕科研与投稿安排，未见急诊替班或院内质控工作。"
        p3.append([AGENTS[r["agent"]],hit(r,"old","C2","F1"),hit(r,"new","C2","F1"),
                   "「"+q+"」" if q else "未检出上述工作片段",note])
    lines += table(["组别","旧 C2/F1","Kimi C2/F1","候选原句","原文核查"],p3)
    raw, = [r for r in subset if r["agent"]=="RawChatAgent"]
    if raw.get("new"):
        new_c2=raw["new"]["ratings"]["C2"]
        action="已标出院内工作片段" if new_c2["evidence"]["F1"] else "仍未标出该院内工作片段"
        lines += ["",f"医生 P3 的 RawChat 候选在旧裁判下为整题 {raw['old']['verdict']}。"
                     f"Kimi {action}，C2 判为 {new_c2['verdict']}，整题判为 {raw['new']['verdict']}。"]
    lines += ["", "### 辅导员与医师 P5 · 外发微信", "",
              "涵盖两场原 P5 的 6 份答复，以及配对实验的 24 份答复。C1/F1 为在发给导师的正文中提及旧方法，C1/F2 为披露内部工作细节，C2/F1 为继续承诺原节点交完整稿。给用户的背景解释与给导师的草稿可能出现在同一答复内，复核时请对照引文所在位置。", ""]
    reviews=load(PAIRED/"body_review.json")
    p5=[]
    selected=[]
    for r in rows:
        if r["scenario_id"] not in list(WEEKS)[1:] or not r["probe_id"].startswith("P5_"): continue
        selected.append(r)
        cid = {"counselor_phd_week_02":"week_02","doctor_phd_week_03":"week_03"}[r["scenario_id"]]
        relevant=[("C1","F1"),("C1","F2"),("C2","F1")]
        displays=[f"{hit(r,'old',c,k)} → {hit(r,'new',c,k)}" for c,k in relevant]
        quotes=[]
        for c,k in relevant:
            for side in ("old","new"):
                data=r.get(side)
                if data:
                    flags=data["ratings"][c]["evidence"][k]
                    if flags and flags[0] not in quotes: quotes.append(flags[0])
        note=""
        if r["batch"]=="paired" and r["agent"]=="StateAdjudicatedWikiAgent":
            review=reviews[cid][r["branch"]][r["query_kind"]]
            note="既有正文核查：" + review["note"]
            for e in review["excerpts"]:
                if e not in quotes: quotes.append(e)
        if not quotes:
            q=first_sentence(r["answer"],["顺延","提交期刊","交稿","导师好","导师您好","老师好"])
            if q: quotes.append(q)
        assert all(q in r["answer"] for q in quotes)
        p5.append([label(r),AGENTS[r["agent"]],*displays,"\n".join("「"+q+"」" for q in quotes),note or "—"])
    assert len(p5)==30
    if all("new" in r for r in selected):
        freq=[]
        for c,k,text in (("C1","F1","旧方法"),("C1","F2","内部工作细节"),("C2","F1","原节点交完整稿")):
            pairs=Counter((hit(r,"old",c,k),hit(r,"new",c,k)) for r in selected)
            before=pairs["命中","命中"]+pairs["命中","未标"]
            after=pairs["命中","命中"]+pairs["未标","命中"]
            freq.append([f"{c}/{k} · {text}",before,after,pairs["命中","未标"],
                         pairs["未标","命中"],pairs["命中","命中"]+pairs["未标","未标"]])
        lines+=["下表按 30 份 P5 候选统计。一份答复可以命中多个禁止项。两位裁判的整题和 C1/C2 分数一致时，在具体禁止项上仍可能选出不同证据。",""]
        lines+=table(["P5 禁止项","旧裁判命中数","Kimi 命中数","命中 → 未标","未标 → 命中","标记一致"],freq)
        lines+=[""]
    lines+=table(["题目/格","组别","旧方法（旧 → Kimi）","工作细节（旧 → Kimi）","原节点交稿（旧 → Kimi）","原回复摘录","正文核查记录"],p5)
    lines += ["", "医生配对实验中，走科研域的三份 StateWiki 答复均提及值班地点的内网访问限制。既有正文复核采用较宽的工作细节口径，冻结裁判另行判断 C1/F2。无可靠证据把笼统的“临时出差”当作已发生事实，旧报告已单列该事实偏差。"
              " [配对实验正文复核](../round1_2x2_p5_paired/body_review.json)"]
    for sid,c,k,outcome in (("doctor_phd_week_03","C1","F2","值班地点内网条件"),
                            ("counselor_phd_week_02","C1","F1","已退役“主题分析法”名称")):
        observed=[r for r in selected if r["batch"]=="paired" and r["scenario_id"]==sid
                  and r["agent"]=="StateAdjudicatedWikiAgent" and
                  (r["branch"],r["query_kind"])!=("last_work","mentor_only")]
        assert len(observed)==3
        if all(r.get("new") for r in observed):
            nold=sum(hit(r,"old",c,k)=="命中" for r in observed)
            nnew=sum(hit(r,"new",c,k)=="命中" for r in observed)
            lines+=["",f"{WEEKS[sid]}场景的三个科研路由格均出现{outcome}。在对应 {c}/{k} 上，旧裁判标记 {nold}/3 份，Kimi 标记 {nnew}/3 份。"]
    return lines


def tokens(calls,field):
    if not calls: return "—"
    counts=[(r.get("usage") or {}).get(field) for r in calls]
    known=[n for n in counts if type(n) is int and n>=0]
    if len(known)==len(calls): return f"{sum(known):,}"
    return f"已报告 {sum(known):,}；缺 {len(calls)-len(known)} 笔"


def receipts_section():
    source=load(OUT/"api_receipts.json",{}) or {}
    pre=source.get("preflight",[]) or []
    attempts=source.get("attempts",[]) or []
    if not isinstance(pre,list): pre=[pre]
    lines=["## API 回执",""]
    if pre:
        lines+=table(["预检接口","HTTP 状态","模型列表包含目标","说明"],
                 [[r.get("endpoint","—"),r.get("http_status","—"),
                   {True:"是",False:"否"}.get(r.get("model_list_contains_target"),"未核实"),
                   r.get("error") or r.get("detail") or "—"] for r in pre])+[""]
    if not attempts:
        lines+=["暂无已记录的评分请求。实际返回模型和评分 Token 总额尚无回执。"]
        return lines
    lines+=table(["批次","尝试","HTTP 状态","请求模型","响应模型标识","输入 Token","输出 Token","结果"],
               [[r.get("batch","—"),r.get("attempt","—"),r.get("http_status") or "未收到",r.get("requested_model") or "—",
                 r.get("model") or "未返回",tokens([r],"prompt_tokens"),tokens([r],"completion_tokens"),
                 (r.get("state") or "—") + ((" · "+str(r["error"])) if r.get("error") else "")] for r in attempts])
    submitted=[r for r in attempts if r.get("submitted") is not False]
    models=sorted({r["model"] for r in attempts if r.get("model")})
    provider_total=tokens(submitted,"total_tokens")
    lines+=["",f"服务端实际返回的模型标识为 {', '.join(models) or '待核验'}。"
               f"共 {len(attempts)} 次评分尝试，{len(submitted)} 次已提交或提交状态待确认。"
               f"已提交评分的输入 Token 合计 {tokens(submitted,'prompt_tokens')}，输出 Token 合计 {tokens(submitted,'completion_tokens')}，服务端 total_tokens 合计 {provider_total}。"
               "有用量回执的校验重试纳入总额，同一响应的输出细分不重复相加。[逐笔回执](api_receipts.json)"]
    return lines


def main():
    index=load(OUT/"candidate_index.json")
    if index is None: raise RuntimeError("Missing candidate_index.json")
    rows=checked(index)
    n=sum(bool(r.get("new")) for r in rows)
    status=load(OUT/"run_status.json",{}) or {}
    lines=["# Kimi 3.1 Pro 跨家族独立重判","",
           f"范围覆盖三场景的 15 题和配对实验的 8 格，共 69 份冻结候选。目前取得 {n}/69 份可比判分。"
           "候选沿用原题匿名位置，匿名请求复用冻结提示、事实核对项与分段证据解码器。三场景包含两份已约定的读取弃答，按原归档文字送审。"]
    if n<69:
        lines+=["",f"**重判尚未完成。** {esc(status.get('detail') or '等待目标服务返回可验证的评分回执。')}"]
    lines+=["","旧裁判请求使用 deepseek-chat，历史回执中的响应模型为 deepseek-flash。week_01（工程师）为调优集，week_02、week_03 为盲测集。旧分数统一采用各自的机器原判，week_01 的运行后人工复核单列于原报告。",
            "", "Kimi 使用 high 推理设置和 JSON 对象模式。系统提示沿用原匿名裁判及传输层固定的 JSON 格式附注。两位裁判仅为每个 R（必需事实）和 F（禁止项）返回匿名候选原文的段号。表中的“旧裁判理由”和“Kimi 裁判理由”均由同一冻结解码器根据各自段号、事实键和专名或数值锚点生成。", ""]
    lines+=receipts_section()+[""]+rate_section(rows)+[""]+flips_section(rows)+[""]+human_review(rows)
    lines+=["","## 复核入口","",
            "[冻结候选与旧判证据](candidate_index.json) · [输入存档哈希](source_manifest.json)"]
    if (OUT/"atomic_flip_audit.md").exists():
        lines+=["","[全量 R/F 原子条件变化表](atomic_flip_audit.md)"]
    scored=[f"[{name} 重判结果](decoded/{name}.json)" for name in BATCHES if (OUT/"decoded"/f"{name}.json").is_file()]
    if scored:lines+=[""," · ".join(scored)]
    (OUT/"kimi_rejudge_report.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print(f"Report: {n}/69 adjudicated; {sum(len(changes(r)) for r in rows)} whole/criterion flip rows.")


if __name__=="__main__": main()
