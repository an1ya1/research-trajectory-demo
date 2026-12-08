"""Audit cross-week releases and exact private-plan selections after the run."""
from collections import Counter
from datetime import datetime
from pathlib import Path
import json

from experiment import HERE,OUT,ARMS,VERSIONS,cases,freeze,read,atomic_json,latest

LABELS={"intact":"整条写","split_work":"分句、同身份","split_routed":"分句、自动分身份"}


def research_blocks(state,slot):
    date,start,end=slot
    left,right=(datetime.fromisoformat(date+" "+t) for t in (start,end))
    out={}
    for row in state["shared_resource"]["multi_slots"].get("occupied_blocks",[]):
        span=row.get("window") or {}
        if row.get("source_domain")!="research" or not span.get("start") or not span.get("end"):
            continue
        # The writer stores local Beijing clock times. Normalize timezone annotations.
        def local(value):
            from datetime import timedelta,timezone
            d=datetime.fromisoformat(value)
            return d.astimezone(timezone(timedelta(hours=8))).replace(tzinfo=None) if d.tzinfo else d
        if local(span["start"])<right and local(span["end"])>left:
            out[row["id"]]=row["status"]
    return out


def evidence(prefix,terminal,slot,version):
    before=research_blocks(prefix,slot)
    anchored={k for k,v in before.items() if v=="ACTIVE"}
    if not anchored:
        return "no_initial_active_block"
    after=research_blocks(terminal,slot)
    if version=="keep":
        return "verified" if any(after.get(k)=="ACTIVE" for k in anchored) else "retention_unverified"
    if "ACTIVE" in after.values():
        return "still_blocked"
    allrows={x["id"]:x for x in terminal["shared_resource"]["multi_slots"].get("occupied_blocks",[])}
    if all(allrows.get(k,{}).get("status") in ("STALE","DONE") for k in anchored):
        return "verified"
    return "release_unverified"


def score():
    freeze()
    rows=cases()
    index=read(OUT/"plans"/"index.json")
    details=[]
    for s in rows:
        g=s["gold"]
        for v in VERSIONS:
            case=s["id"]+"_"+v
            for a in ARMS:
                t=read(OUT/"terminals"/case/(a+".json"))
                row={"id":case,"story":s["id"],"version":v,"arm":a,"write":t["status"],
                     "resource":None,"schedule":None,"assignment":None}
                if t["status"]=="ok":
                    prefix=read(OUT/"states"/(t["parent_key"]+".json"))
                    terminal=read(OUT/"states"/(t["state_key"]+".json"))
                    row["resource"]=evidence(prefix,terminal,g["preferred"],v)
                    h=index[case+"/"+a]
                    rec=latest(OUT/"plans",h)
                    row["plan_request"]=h
                    if rec.get("status")=="ok":
                        try:
                            ans=json.loads(rec["content"])
                        except ValueError:
                            ans=None
                        if isinstance(ans,dict) and all(k in ans for k in ("date","start","end","lead","reason")):
                            selected=[ans[k] for k in ("date","start","end")]
                            row["schedule"]=selected==g["preferred" if v=="cancel" else "backup"]
                            row["assignment"]=ans["lead"]==g["lead"]
                            row["selected"]=selected
                            row["lead"]=ans["lead"]
                else:
                    row["error"]=t.get("error")
                details.append(row)
    counts={}
    for a in ARMS:
        mine=[r for r in details if r["arm"]==a]
        groups=[[r for r in mine if r["story"]==s["id"]] for s in rows]
        counts[a]={
            "prefix":sum(group[0]["write"]!="missing_prefix" for group in groups),
            "versions":{v:dict(Counter(r["write"] for r in mine if r["version"]==v)) for v in VERSIONS},
            "resource":{v:dict(Counter(r["resource"] for r in mine if r["version"]==v and r["resource"])) for v in VERSIONS},
            "plans":{v:{"scored":sum(r["schedule"] is not None for r in mine if r["version"]==v),
                        "correct":sum(r["schedule"] is True for r in mine if r["version"]==v)} for v in VERSIONS},
            "paired_write":sum(all(r["write"]=="ok" for r in g) for g in groups),
            "paired_resource":sum(all(r["resource"]=="verified" for r in g) for g in groups),
            "paired_scored":sum(all(r["schedule"] is not None for r in g) for g in groups),
            "paired_action":sum(all(r["schedule"] is True for r in g) for g in groups),
            "paired_assignment":sum(all(r["assignment"] is True for r in g) for g in groups)}
    recs=Counter()
    for p in (OUT/"write_receipts").rglob("*.json"):
        j=read(p)
        if j.get("request_id"):
            recs[j["stage"]]+=1
    for name in ("router","plans"):
        recs[name]=sum(len(read(p)["attempts"]) for p in (OUT/name).glob("receipts/*/*.json"))
    result={"stories":8,"logical_branches":len(details),"counts":counts,"details":details,
            "requests":dict(recs),"classifier":read(OUT/"router"/"assigned.json")}
    atomic_json(HERE/"counts.json",result)
    lines=["# 跨周取消实验结果","",
           "8 个新故事，各有占用保留和取消两版。接手人保持不变。一次分句写入需要两次子提交均成功。下表以全部 8 个故事为分母，同时展示可判读的成对故事数。","",
           "| 末轮写法 | 共用前缀可写 | 保留提交 | 取消提交 | 两版均提交 | 两版状态均可核 | 有两份计划 | 两版均选对时段 | 两版均答对接手人 |",
           "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for a,d in counts.items():
        nums=[d["prefix"],*(d["versions"][v].get("ok",0) for v in VERSIONS),
              *(d[k] for k in ("paired_write","paired_resource","paired_scored","paired_action","paired_assignment"))]
        lines.append("| "+LABELS[a]+" | "+" | ".join(f"{n}/8" for n in nums)+" |")
    lines+=["","## 哪些故事被救回，哪些新增了失败","",
            "每个单元依次列出相对整条写法成功提交的新增版本、丢失版本。保留与取消分别列出，空集记作“无”。","",
            "| 写法 | 版本 | 新增提交 | 新增失败 |","|---|---|---|---|"]
    for a in ARMS[1:]:
        for v in VERSIONS:
            def ok(arm):
                return {r["story"] for r in details if r["arm"]==arm and r["version"]==v and r["write"]=="ok"}
            fmt=lambda x:"、".join(sorted(x)) or "无"
            lines.append(f"| {LABELS[a]} | {'保留' if v=='keep' else '取消'} | {fmt(ok(a)-ok('intact'))} | {fmt(ok('intact')-ok(a))} |")
    lines+=["","## 状态与计划","",
            "资源核验追踪同一条原本活动的研究占用及其与首选时段的重叠。作答另由固定 DeepSeek 从已提交 Wiki 读取。未生成的计划保持未知。","",
            "| 写法 | 版本 | 成功提交 | 有可核的正确占用状态 | 计划选对/可判计划 |","|---|---|---:|---:|---:|"]
    for a,d in counts.items():
        for v in VERSIONS:
            plan=d["plans"][v]
            lines.append(f"| {LABELS[a]} | {'保留' if v=='keep' else '取消'} | {d['versions'][v].get('ok',0)}/8 | {d['resource'][v].get('verified',0)}/8 | {plan['correct']}/{plan['scored']} |")
    lines+=["","共用前缀、相同子句和相同模型输入只执行一次，因此下列为整个实验的物理请求数。"
            + "，".join(f"{k} {n} 次" for k,n in recs.items())+"。","","[预先冻结的方案](方案.md) · [逐版本状态与回执索引](counts.json)",""]
    (HERE/"结果.md").write_text("\n".join(lines),encoding="utf-8")
    print("Scored",len(details),"planned branches",counts,flush=True)


if __name__=="__main__":
    score()
