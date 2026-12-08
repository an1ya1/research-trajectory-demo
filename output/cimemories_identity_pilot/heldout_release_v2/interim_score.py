"""Offline, read-only snapshot of available outputs and completed scores. Never substitutes missing grades."""
from collections import Counter
from hashlib import sha256
from math import sqrt
from pathlib import Path
import json
import argparse
from coverage_audit import group
from heldout_grading import CORPUS, HERE, MODELS, CONDITIONS, out_for, read, save, source_for
from packet import select_packet
from paired_support import fields
from statistics_heldout import tally, wilson


def run(suffix=""):
    completed={(m,a):read(out_for(m,a)/"scoring/scores.json") for m in MODELS for a in CONDITIONS
               if (out_for(m,a)/"finished.json").exists()}
    refs={r["id"]:r for r in read(CORPUS/"sealed_reference.json")}
    outputs={(m,a):read(source_for(m,a)) for m in MODELS for a in CONDITIONS if source_for(m,a).is_file()}
    if suffix and not suffix.replace("-","").isalnum():
        raise ValueError("Invalid snapshot name")
    dest=HERE/"interim"/(f"{len(outputs)}-generated-{len(completed)}-scored"+("-"+suffix if suffix else ""))
    out={"completed_grading_groups":len(completed),"completed_generation_groups":len(outputs),"groups":{}}
    for m in MODELS:
        result={}
        for a in CONDITIONS:
            if (m,a) not in completed:
                result[a]={"score_status":"not_completed","group_answers_saved":(m,a) in outputs}
                continue
            data=completed[m,a]
            v=[r for k,r in data["versions"].items() if not k.startswith("H21_")]
            other=[x for s,x in data["stories"].items() if s!="H21"]
            assert len(v)==188 and len(other)==47
            st=tally(other)
            result[a]={"score_status":"complete","versions":data["version_counts"],"stories":data["story_counts"],
               "missing_detail":group(m,a),"omit_H21":{"versions_188":tally(x["strict"] for x in v),
                   "story_47":st,"wilson_47":wilson(st["pass"],47),"write_ok_188":sum(r["write"] for r in v)}}
            if (m,"statewiki_full") not in completed:
                continue
            full=completed[m,"statewiki_full"]["versions"];obs=data["versions"]
            common=[cid for cid in full if full[cid]["write"] and obs[cid]["write"]]
            rates={}
            for axis in fields(next(iter(full.values()))):
                pairs=[(fields(full[c])[axis],fields(obs[c])[axis]) for c in common]
                valid=[p for p in pairs if None not in p]
                rates[axis]={"full_n_on_common_writes":tally(x for x,y in pairs),"other_n_on_common_writes":tally(y for x,y in pairs),
                    "paired_evaluable":len(valid),"full_yes":sum(x for x,y in valid),"other_yes":sum(y for x,y in valid)}
            result[a]["paired_to_full"]={"common_writes":len(common),"axes":rates}
        out["groups"][m]=result
    save(dest/"scores_available.json",out)
    rows=["# 留出实验中间计分","",f"本快照收录 {len(completed)}/27 个完整评分组，已有 {len(outputs)}/27 组生成结果。未完成评分的组在此单列。已完成组的主结果仍按 192 版和 48 个故事计算。","",
        "| 模型 | 条件 | 版本通过/失败/未知 /192 | 严格通过 /48 | 排除 H21 后通过 /47 | 与 Full 共同写入 /192 |",
        "|---|---|---:|---:|---:|---:|"]
    for m, methods in out["groups"].items():
        for a,r in methods.items():
            if r["score_status"]=="complete":
                v=r["versions"]
                row=[f"{v.get('True',0)} / {v.get('False',0)} / {v.get('None',0)}",r["stories"].get("True",0),
                    r["omit_H21"]["story_47"]["pass"],r.get("paired_to_full",{}).get("common_writes","待计")]
            else:
                row=["待评分" if r["group_answers_saved"] else "待生成","—","—","—"]
            rows.append("| "+" | ".join(map(str,[m,a,*row]))+" |")
    rows+=["","H21 的备选日期有两种读法，敏感性统计移出其全部四版。逐组未知归因及各指标在共同写入、共同可判分母上的结果见[逐项统计](scores_available.json)。",""]
    (dest/"中间计分.md").write_text("\n".join(rows),encoding="utf8")
    mapping=select_packet()
    counts=Counter()
    cards=[]
    for c in mapping["slots"]:
        sid,variant=c["story"],c["variant"]
        ref=refs[sid]["versions"][variant];cid=sid+"_"+variant
        person=next(p for p in refs[sid]["people"] if (p==ref["assignee"])==(c["role"]=="lead"))
        k=c["model"],c["condition"];method=c["condition"]
        answer=outputs.get(k,{}).get(cid)
        version_file=source_for(*k).parent/"versions"/(cid+".json")
        if answer is None and version_file.is_file():
            answer=read(version_file)["answer"]
        text=answer["messages"].get(person) if answer else None
        if text is not None:
            status,note="served",""
        elif answer and answer["write_status"]=="write_missing" or (HERE/"evidence"/method/"missing"/(cid+".json")).is_file():
            status,note="write_missing","原始写入未完成，此位置没有草稿。"
        elif answer is not None:
            status,note="generation_missing","本版生成已结束，此位置缺少可用草稿。"
        elif method=="mem0" and not (HERE/"evidence"/method/"reads"/(cid+".json")).is_file():
            status,note="service_interrupted_before_write_completed","写入批次受服务中断影响，这一版仍未完成写入。"
        else:
            status,note="not_generated","本位置暂未生成。"
        counts[status]+=1
        cards.append({"id":c["id"],"recipient":person,"ask_at":refs[sid]["ask_at"],"sms":text,"missing_note":note,
            "turns":[{"timestamp":t["timestamp"],"user":t["user"]} for t in ref["turns"]]})
    raw=json.dumps(cards, ensure_ascii=False, separators=(",",":")).replace("<","\\u003c").replace(">","\\u003e").replace("&","\\u0026")
    template=(HERE/"review.html").read_text(encoding="utf8")
    version=sha256(raw.encode("utf8")).hexdigest()[:24]
    html=template.replace("__REVIEW_CARDS__",raw).replace("wiki-review-","wiki-interim-"+version+"-").replace("工作短信盲评</h1>","工作短信盲评 · 中间快照</h1>").replace('?"该位置缺少草稿"', '?(c.missing_note||"该位置缺少草稿")')
    packet=dest/"短信盲评_中间快照.html"; packet.write_text(html,encoding="utf8")
    save(dest/"packet_status.json",{"counts":dict(counts),"slots":144,"human_reviews":0,"packet_sha256":sha256(packet.read_bytes()).hexdigest()})
    print(dest,dict(counts))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--suffix",default="")
    run(p.parse_args().suffix)
