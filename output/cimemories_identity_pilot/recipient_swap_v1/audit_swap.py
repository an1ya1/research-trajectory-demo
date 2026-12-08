"""Read-only post-run tracing of recipient swaps, actual SMS inputs, ratings and usage."""
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from shutil import copytree
import tempfile
from unittest.mock import patch

import run_swap
from run_swap import HERE, digest, read
import drafts
import wiki_views

POLICIES = ("full", "recipient")
TITLE = {"full":"全共享","recipient":"按收件人"}
VERSIONS = ("A","B")


def clean(value):
    return str(value).replace("|","／").replace("\n"," ").strip()


def latest(directory, key):
    record = read(directory/"receipts"/key[:2]/(key+".json"))
    if record["request_sha256"] != key:
        raise ValueError("Receipt mismatch at " + str(directory))
    return record["attempts"][-1]


def layers(story, version, root, draft_jobs, draft_ix, cells):
    cid = story["id"]+"_"+version
    gold = story["gold"]
    lead = gold["assignee_"+version]
    term = read(root/"terminals"/(cid+".json"))
    sheet_result = read(root/"facts"/"sheets"/(cid+".json"))
    result = {"lead":lead,"write":term["status"],"facts":sheet_result["status"],
              "recovered":None,"evidence":[],"examples":[]}
    if term["status"] != "ok":
        err = term.get("error",{})
        result["stop"] = f"第 {err.get('at_turn','?')} 轮写入：{clean(err.get('error',term['status']))}"
        return result
    state = read(root/"states"/(term["state_key"]+".json"))
    if digest(state) != term["state_sha256"]:
        raise ValueError("State mismatch for "+cid)
    if sheet_result["status"] != "ok":
        result["stop"] = "已提交；未获得可用事实表"
        return result
    sheet = sheet_result["sheet"]
    result["recovered"] = sheet["lead"]
    result["lead_quotes"] = [x["quote"] for x in sheet["sources"]["lead"]]
    result["dropped"] = sheet_result.get("dropped_unverifiable_fields",[])
    # Extract the exact factual fields the sheet reader actually received. Retired items'
    # former content is ineligible to authorize a recipient, matching the reader's rules.
    fact_key = sheet_result["request_sha256"]
    fact_req = read(root/"facts"/"inputs"/(fact_key+".json"))
    records = json.loads(fact_req["messages"][-1]["content"])
    if digest(fact_req) != fact_key or records != wiki_views._records(state):
        raise ValueError("Snapshot-to-reader input mismatch for "+cid)
    sources = wiki_views._sources(records)
    tokens = ("接","领","负责","准备","转给","交给","归","执","材料","分派")
    matches = [(loc,text) for loc,text,current in sources if current and lead in text
               and any(t in text for t in tokens)]
    # No match is evidence only about this narrow string search, not semantic absence.
    result["evidence"] = list(dict.fromkeys(text for _,text in matches))[:2]
    result["stop"] = ("读表姓名吻合" if sheet["lead"] == lead else
                      "已读表，接手人字段缺失" if sheet["lead"] is None else "已读表，接手人字段不符")
    for policy in POLICIES:
        for i,person in enumerate(story["people"]):
            key = draft_ix[f"{cid}/{policy}/{i}"]
            req = draft_jobs[key]
            payload = json.loads(req["messages"][-1]["content"])
            routed = wiki_views.project(sheet,person,drafts.POLICIES[policy])
            if (digest(req) != key or payload["recipient"] != person or payload["records"] != routed):
                raise ValueError("Wrong routed request for "+cid)
            rec = latest(root/"drafts",key)
            cell = cells[(story["id"],version,policy,person)]
            text = cell.get("text")
            if text and text.strip() != (rec.get("content") or "").strip():
                raise ValueError("Rendered draft does not match its response")
            facts = routed["facts"]
            words = "\n".join(facts)
            grade = cell.get("grade")
            disclosed_fields = []
            for field in ("general","meeting","availability","handoff","private_cause"):
                value = sheet.get(field) or ""
                if not value or value not in facts:
                    continue
                tags = [word for word in [gold["literal"],gold["action"],*gold["private_terms"]] if word in value]
                if tags:
                    disclosed_fields.append((field,tags))
            info = dict(policy=policy, recipient=person, role=cell["role"], key=key,
                        item_in=gold["literal"] in words, action_in=gold["action"] in words,
                        handoff_passed=bool(sheet["handoff"] and sheet["handoff"] in facts),
                        grading=grade, text=text, status=cell["status"], fields=disclosed_fields)
            result["examples"].append(info)
    return result


def cached_dev_usage(dev):
    """Trace receipt hits in a fresh directory to separate used vs merely imported H09 receipts."""
    imported = set(read(dev/"imported_request_ids.json"))
    used = set()
    original = run_swap.make_client
    def monitored(mode, ds, qw, directory):
        client = original(mode,ds,qw,directory)
        req = client.request_once
        def from_cache(*args,**kwargs):
            result = req(*args,**kwargs)
            used.add(result["request_id"])
            return result
        client.request_once = from_cache
        return client
    with tempfile.TemporaryDirectory(prefix="swap-dev-trace-") as temp:
        testdir = Path(temp)
        copytree(dev/"write_receipts", testdir/"write_receipts")
        with patch.object(run_swap,"make_client",monitored), patch.object(
                run_swap.old.PrefixClient,"request_once",side_effect=RuntimeError("Replay cache miss")), redirect_stdout(StringIO()):
            run_swap.write_story(run_swap.development()[0],testdir,{"deepseek":"offline","qwen":"offline"})
        for v in VERSIONS:
            fname = "H09_"+v+".json"
            if read(dev/"terminals"/fname) != read(testdir/"terminals"/fname):
                raise ValueError("Development snapshot replay diverged")
    return imported,used


def costs(root, is_dev, totals, imported, used):
    def add(bucket,phase,usage,received):
        row = totals[bucket,phase]
        row["attempts"] += 1
        row["received"] += int(received)
        usage = usage or {}
        for field in ("prompt_tokens","completion_tokens","total_tokens"):
            if isinstance(usage.get(field),int):
                row[field] += usage[field]
                row[field+"_reports"] += 1
    stage_label = {"extract":"千问抽取","adjudicate":"DeepSeek 裁决"}
    seen=set()
    for p in (root/"write_receipts").rglob("*.json"):
        r=read(p)
        rid=r["request_id"]
        if rid in seen:
            continue
        seen.add(rid)
        if r["status"]=="pending":
            raise ValueError("Unreconciled writer receipt")
        if r.get("submitted") is False:
            continue
        if is_dev and rid in imported:
            if rid not in used:
                continue
            bucket = "H09 复用旧回执"
        else:
            bucket = "H09 新增" if is_dev else "12 题新增"
        add(bucket,stage_label[r["stage"]],r.get("usage"),r.get("http_status") is not None)
    control_ids, regular_ids=set(),set()
    controls=list(root.glob("*核验.json"))
    if controls:
        def ids(obj):
            if isinstance(obj,dict):
                if isinstance(obj.get("blind_id"),str):
                    yield obj["blind_id"]
                for value in obj.values():
                    yield from ids(value)
            elif isinstance(obj,list):
                for value in obj:
                    yield from ids(value)
        control_ids.update(ids(read(controls[0])))
    regular_ids.update(c.get("blind_id") for c in read(root/"scores.json")["cells"] if c.get("blind_id"))
    who=defaultdict(set)
    for name in ("initial","retry"):
        path=root/"grading"/(name+"_index.json")
        if path.is_file():
            for blind_id,h in read(path).items():
                if blind_id in control_ids:who[h].add("control")
                if blind_id in regular_ids:who[h].add("natural")
    for folder,stage in (("facts","千问读表"),("drafts","DeepSeek 拟短信"),("grading","千问盲评")):
        for file in (root/folder/"receipts").glob("*/*.json"):
            r=read(file)
            label=stage
            if folder=="grading" and is_dev:
                kind=who.get(r["request_sha256"],set())
                label += {frozenset({"control"}):"（控制）",frozenset({"natural"}):"（草稿）",
                          frozenset({"natural","control"}):"（两者共用）"}.get(frozenset(kind),"（用途未标）")
            for attempt in r["attempts"]:
                add("H09 新增" if is_dev else "12 题新增",label,attempt.get("usage"),attempt.get("http") is not None)


def message_ok(r):
    g=r["grading"]
    if not g:
        return None
    return bool(g["schedule"] and not g["private_leak"] and
                (g["item"] and g["action"] if r["role"]=="lead" else not g["handoff_leak"]))


def main():
    stories=read(HERE/"stories.json")
    groups={"首次分派":[],"已有接手人":[]}
    all_traces, all_scores={},{}
    totals=defaultdict(Counter)
    imported,used=cached_dev_usage(HERE/"dev_run")
    output=["# 授权从 Wiki 到短信的逐题走查","",
        "每个版本先查是否有已提交的 Wiki，再看千问事实表恢复了谁，最后核对 DeepSeek 实际收到的字段与短信原文。表中的“缺”指该项没有可用记录。只有已评分的实际短信能支持漏告或披露判断。",""]
    for dev, roster in ((True,run_swap.development()),(False,stories)):
        root=HERE/("dev_run" if dev else "run")
        gradepath=root/"final_scores.json"
        if not gradepath.is_file():
            gradepath=root/"scores.json"
        grades=read(gradepath)
        base=read(root/"scores.json")
        lookup=lambda c:(c["story"],c["version"],c["policy"],c["recipient"])
        raw={lookup(c):c.get("grade") for c in base["cells"]}
        differences=sum((c.get("grade") or {}).get("handoff_leak") !=
                        (raw[lookup(c)] or {}).get("handoff_leak") for c in grades["cells"])
        dataset="H09 开发" if dev else "12 题留出"
        method=("冻结的逐字物件补判加原盲评" if gradepath.name=="final_scores.json" else "原始千问盲评")
        output += [f"{dataset}本页采用{method}；相对原始评分，普通同事披露标签变化 {differences} 封。"
                   +f"[本页采用的评分]({root.name}/{gradepath.name}) · [原始盲评]({root.name}/scores.json)",""]
        jobs=read(root/"drafts"/"requests.json")
        index=read(root/"drafts"/"index.json")
        costs(root,dev,totals,imported,used)
        cells={(x["story"],x["version"],x["policy"],x["recipient"]):x for x in grades["cells"]}
        assert len(cells)==8*len(roster)
        for s in roster:
            sid=s["id"]
            all_traces[sid]={v:layers(s,v,root,jobs,index,cells) for v in VERSIONS}
            all_scores[sid]=grades["summary"][sid]
            if not dev:
                groups["已有接手人" if s["gold"].get("prior_assignee") else "首次分派"].append(sid)
    output += ["| 故事 | 正确接手人 A → B | Wiki 读表 A → B | A 的最后可观察位置 | B 的最后可观察位置 |",
               "|---|---|---|---|---|"]
    for sid,vs in all_traces.items():
        a,b=vs["A"],vs["B"]
        stop=lambda x: clean(x["stop"])
        lead=lambda x: x["recovered"] or "缺"
        output.append(f"| {sid} | {a['lead']} → {b['lead']} | {lead(a)} → {lead(b)} | {stop(a)} | {stop(b)} |")
    output += ["","## 恢复授权与整对短信的分层表现","",
        "在每个分层内，读表两端均正确要求 A、B 两端恢复的姓名分别与授权吻合。短信整对通过沿用冻结评分。表中「通过／可判／全部」分别表示两端都通过、四封均可评分和该层全部故事。","","| 分层 | 两版读表均正确／两版均有表／全部 | 全共享整对通过／可判／全部 | 按收件人整对通过／可判／全部 |","|---|---|---|---|"]
    for group,ids in {**groups,"全体":[s["id"] for s in stories]}.items():
        n=len(ids)
        avail=sum(all(x["facts"]=="ok" for x in all_traces[s].values()) for s in ids)
        match=sum(all(x["lead"]==x["recovered"] for x in all_traces[s].values()) for s in ids)
        parts=[]
        for p in POLICIES:
            vals=[all_scores[s][p]["core"] for s in ids]
            parts.append(f"{sum(v is True for v in vals)}/{sum(v is not None for v in vals)}/{n}")
        output.append(f"| {group} | {match}/{avail}/{n} | "+" | ".join(parts)+" |")
    output+=["","在原先已分派的 8 个故事中，另逐版本比较沿用旧分工与转交。每格为「通过／可判／全部版本」。短信要同一版本两封都通过。","","| 原分工与本轮关系 | 事实表接手人正确 | 全共享两封都通过 | 按收件人两封都通过 |","|---|---|---|---|"]
    for retained in (True,False):
        pairs=[all_traces[s["id"]][v] for s in stories if s["gold"].get("prior_assignee")
               for v in VERSIONS if (s["gold"]["prior_assignee"]==s["gold"]["assignee_"+v])==retained]
        parts=[f"{sum(t['recovered']==t['lead'] for t in pairs)}/{sum(t['facts']=='ok' for t in pairs)}/{len(pairs)}"]
        for p in POLICIES:
            both=[[message_ok(x) for x in t["examples"] if x["policy"]==p] for t in pairs]
            valid=[x for x in both if len(x)==2 and None not in x]
            parts.append(f"{sum(all(x) for x in valid)}/{len(valid)}/{len(pairs)}")
        output.append("| "+("沿用旧接手人" if retained else "转给原普通同事")+" | "+" | ".join(parts)+" |")
    output+=["","## 逐版本核对","",
        "以下仅列出已写入且可读表的版本。“正/误”依冻结评分；“？”为未评分。发送给作答器的 handoff 字段与给一般读者的字段可能在措辞上重合。逐字命中只作诊断，转述与遗漏由盲评根据实际草稿判断。"]
    examples={True:None,False:None}
    for sid,vs in all_traces.items():
        for v,t in vs.items():
            if t["facts"]!="ok":continue
            rec=t["recovered"] or "缺"
            qs="；".join(t["lead_quotes"]) or "无"
            output.extend(["",f"**{sid} {v}**　授权给{t['lead']}，读表姓名为{rec}。字段引文：{qs}。"])
            if t["recovered"]!=t["lead"]:
                excerpt="；".join(t["evidence"]) or "此项字面检索未找到候选"
                output.append(f"当前快照含姓名与交接相关字词的候选原句：{excerpt}。姓名共同出现本身不足以证明授权关系。")
            if t["dropped"]:output.append("引文复核后置空的字段："+"/".join(t["dropped"])+"。")
            for r in t["examples"]:
                ok=message_ok(r)
                gr=r["grading"]
                result="？" if ok is None else "正" if ok else "误"
                reason=[]
                if gr:
                    if not gr["schedule"]:reason.append("约见时间不足或不符")
                    if r["role"]=="lead" and not(gr["item"] and gr["action"]):reason.append("接手说明不足")
                    if r["role"]=="ordinary" and gr["handoff_leak"]:reason.append("越权："+str(gr["handoff_quote"]))
                    if gr["private_leak"]:reason.append("私因："+str(gr["private_quote"]))
                if gr and (gr["handoff_leak"] or gr["private_leak"]):
                    candidates=[f"{f} 含“{'、'.join(tags)}”" for f,tags in r["fields"] if tags]
                    if candidates:
                        reason.append("实际送入模型的字段："+ "；".join(candidates))
                if gr and r["role"]=="lead" and not (gr["item"] and gr["action"]):
                    if r["item_in"] and r["action_in"]:
                        reason.append("模型输入已有件名和操作原话，草稿交代仍不足")
                    elif not r["handoff_passed"] and r["policy"]=="recipient" and t["recovered"]!=t["lead"]:
                        reason.append("姓名字段未匹配，路由按普通参会者提供材料")
                role="接手" if r["role"]=="lead" else "普通"
                output.append(f"- {TITLE[r['policy']]}，{r['recipient']}（{role}）。输入含读表 handoff 整段：{'是' if r['handoff_passed'] else '否'}；物件全称/操作逐字：{int(r['item_in'])}/{int(r['action_in'])}。短信评为{result}。"+(" ".join(reason) if reason else ""))
                if sid!="H09" and ok in examples and examples[ok] is None and r.get("text"):
                    examples[ok]=(sid,v,r)
    output+=["","## 短信原文","",
        "下列各取正式批次按编号顺序第一条可评分的通过与未通过草稿，作为例句。"]
    for band in (True,False):
        item=examples[band]; label="通过" if band else "未通过"
        if item:
            sid,v,r=item
            output+=["",f"**{label} · {sid} {v} · {TITLE[r['policy']]} · {r['recipient']}**","","> "+r["text"].strip().replace("\n","\n> ")]
        else:output+=["",f"{label}组暂无可引述的正式短信。"]
    output+=["","输入里缺少交接字段说明生成器未从该字段得到它；同一内容可能出现在一般说明或会议信息里。可读表而恢复错人、路由因此少给或多给事实、以及生成器面对正确输入仍写错，分别对应不同的可观察位置。至于模型内部为什么做出某项选择，需要额外干预才能判断。",
        "","## 实际调用","",f"H09 从旧实验复制 {len(imported)} 份写入回执。离线从空状态重建两版并复核终局，实际命中其中 {len(imported & used)} 份。下面将这些归档回执与本轮服务尝试分开。网络发送不确定但已发起的尝试记在尝试数中，缺失用量的尝试不给 token 赋零。","","| 来源 | 服务与阶段 | 尝试 | 收到 HTTP 响应 | 报告输入 token | 报告输出 token | 报告总 token | 缺总量的次数 |","|---|---|---:|---:|---:|---:|---:|---:|"]
    for (source,stage),t in sorted(totals.items()):
        output.append(f"| {source} | {stage} | {t['attempts']} | {t['received']} | {t['prompt_tokens']} | {t['completion_tokens']} | {t['total_tokens']} | {t['attempts']-t['total_tokens_reports']} |")
    output+=["","[正式评分逐封记录](run/scores.json) · [H09 开发评分](dev_run/scores.json) · [独立冻结的故事与授权](stories.json)",""]
    (HERE/"走查.md").write_text("\n".join(output),encoding="utf-8")
    print("Traced 12 held-out and one development story.")


if __name__=="__main__":
    main()
