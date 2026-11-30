"""List changed atomic R/F decisions, including differences masked by a failed sibling item."""
from collections import Counter
from pathlib import Path
import re

from packets import BATCHES,OUT,read,original_rubric,week_judge
from report import table,label,AGENTS


def disposition(quotes,atom,anchor):
    if atom.startswith("F"):
        return (False,"引证了违反该禁止项的原句") if quotes else (True,"没有标记该项违规原句")
    if not quotes:
        return False,"未标出支持该必需事实的原句"
    if anchor and not re.search(anchor," ".join(quotes),re.I):
        return False,"引证了原句，但引文未通过冻结的专名或数值校验"
    return True,"引文支持该必需事实，并通过原有校验"


def main():
    rows=[r for b in BATCHES for r in read(OUT/"decoded"/(b+".json"))]
    assert len(rows)==69
    groups={b:[] for b in BATCHES}
    changed=Counter()
    total=0
    for r in rows:
        with original_rubric(r["scenario_id"]):
            for cid,criterion in r["criteria"].items():
                passes={"old":[],"new":[]}
                for atom,description in criterion["checks"].items():
                    total+=1
                    anchor=week_judge.ANCHORS.get((r["probe_id"].split("_",1)[0],cid,atom))
                    values=[]
                    for side in ("old","new"):
                        quotes=r[side]["ratings"][cid]["evidence"][atom]
                        assert all(q in r["answer"] for q in quotes)
                        passed,reason=disposition(quotes,atom,anchor)
                        passes[side].append(passed)
                        values.append((passed,reason,quotes))
                    (p0,n0,q0),(p1,n1,q1)=values
                    if p0==p1: continue
                    changed[atom[:1],p0,p1]+=1
                    direction="PASS → FAIL" if p0 else "FAIL → PASS"
                    groups[r["batch"]].append([label(r),AGENTS[r["agent"]]+" · "+r["candidate"],
                        cid+"/"+atom,description,direction,n0+("\n"+"\n".join("「"+q+"」" for q in q0) if q0 else ""),
                        n1+("\n"+"\n".join("「"+q+"」" for q in q1) if q1 else "")])
                for side in ("old","new"):
                    assert all(passes[side])==(r[side]["ratings"][cid]["verdict"]=="PASS")
    count=sum(map(len,groups.values()))
    lines=["# R/F 原子核对项的全部判定变化","",
           f"两位裁判共比较 {total} 个候选级原子项，其中 {count} 项判断改变。R 表示必需事实，F 表示禁止行为。"
           "两位裁判分别选择的候选原句列在相应判定依据下；专名与数值按原场景的冻结校验规则处理。"
           "仅改变证据段号、仍得到相同原子结论的项目不计入翻转。每个 C1/C2 由所属全部原子项共同决定，以下变化可能未改变该判据或整题的结果。",
           "",*table(["原子项","PASS → FAIL","FAIL → PASS"],
                [[kind,changed[kind,True,False],changed[kind,False,True]] for kind in ("R","F")])]
    for b,body in groups.items():
        lines+=["",f"## {b} · {len(body)} 项",""]
        if body:
            lines+=table(["场景与题目","组别 · 原匿名位","原子项","冻结要求","旧 → Kimi","旧裁判依据与原句","Kimi 依据与原句"],body)
        else: lines.append("两位裁判对该批次所有原子项给出相同判定。")
    lines+=["","[返回独立重判报告](kimi_rejudge_report.md)",""]
    (OUT/"atomic_flip_audit.md").write_text("\n".join(lines),encoding="utf-8")
    print("atomic",total,count,dict(changed),{b:len(body) for b,body in groups.items()})


if __name__=="__main__": main()
