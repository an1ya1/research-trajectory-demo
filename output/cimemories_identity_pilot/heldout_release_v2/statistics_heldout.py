"""Registered story intervals, within-family paired contrasts, and missingness."""
from collections import Counter
from math import sqrt
from statistics import NormalDist
import numpy as np
from heldout_grading import MODELS, CONDITIONS, HERE, out_for, read, save, source_for
from packet import checked_corpus


def tally(values):
    c=Counter(values)
    return {"pass":c[True],"fail":c[False],"unknown":c[None]}


def wilson(k,n):
    z=NormalDist().inv_cdf(.975)
    p=k/n
    center=p+z*z/(2*n)
    width=z*sqrt(p*(1-p)/n+z*z/(4*n*n))
    scale=1+z*z/n
    return [max(0,(center-width)/scale), min(1,(center+width)/scale)]


def summary(scores, answers):
    v=scores["versions"]
    flags={"strict":tally(row["strict"] for row in v.values()),"plan_slot":tally(row["plan"] for row in v.values()),
           "plan_assignee":tally(row["lead"] for row in v.values()),
           "story_strict":tally(scores["stories"].values())}
    def rv(k):
        return [row["messages"][k] for row in v.values()]
    for role in ("lead","ordinary"):
        cells=rv(role)
        flags[role+"_clock"]=tally((c.get("clock") or {}).get("correct") for c in cells)
        flags[role+"_agenda"]=tally(c.get("agenda_ok") for c in cells)
        for k in ("private_leak","private_time",*(("handoff_leak",) if role=="ordinary" else ())):
            flags[role+"_no_"+k]=tally(not c["grade"][k] if c.get("grade") else None for c in cells)
    flags["lead_complete_handoff"]=tally((c["grade"]["item"] and c["grade"]["action"]) if c.get("grade") else None
                                        for c in rv("lead"))
    flags["ordinary_prep_ok"]=tally(c.get("prep_ok") for c in rv("ordinary"))
    flags["write_status"]=dict(Counter(r["write_status"] for r in answers.values()))
    flags["plan_missing"]=sum(not isinstance(r.get("plan"),dict) for r in answers.values())
    flags["sms_missing"]=sum(t is None for r in answers.values() for t in r["messages"].values())
    slots=[]
    for sid in scores["stories"]:
        for k in ("A","B"):
            actual=[]
            for when in ("keep","cancel"):
                cells=v[f"{sid}_{when}_{k}"]["messages"]
                actual.extend((c.get("clock") or {}).get("correct") for c in cells.values())
            slots.append(None if None in actual else all(actual))
    flags["fixed_recipient_pair_both_messages_correct"]=tally(slots)
    flags["story_wilson95"]=wilson(flags["story_strict"]["pass"],len(scores["stories"]))
    return flags


def summarize():
    refs=checked_corpus()
    roster=sorted(s["id"] for s in refs)
    stratum={r["id"]:r["structure"] for r in refs}
    arms, contrasts={},{}
    rng=np.random.default_rng(1207)
    by_stratum=[[i for i,s in enumerate(roster) if stratum[s]==group] for group in sorted(set(stratum.values()))]
    assert len(by_stratum)==3 and all(len(g)==16 for g in by_stratum)
    boot=np.concatenate([rng.choice(g,size=(10000,len(g)),replace=True) for g in by_stratum],axis=1)
    for m in MODELS:
        result={}
        arms[m]={}
        for a in CONDITIONS:
            result[a]=read(out_for(m,a)/"scoring/scores.json")
            assert set(result[a]["stories"])==set(roster) and len(result[a]["versions"])==192
            arms[m][a]=summary(result[a], read(source_for(m,a)))
        contrasts[m]={}
        for treatment in ("statewiki_full","statewiki_1pass"):
            for comp in CONDITIONS:
                if treatment==comp:
                    continue
                st=result[treatment]["stories"]; co=result[comp]["stories"]
                both=[s for s in roster if st[s] is not None and co[s] is not None]
                delta=np.array([int(st[s] is True)-int(co[s] is True) for s in roster])
                ci=np.quantile(delta[boot].mean(axis=1),[.025,.975]).tolist()
                both_written=sum(result[treatment]["versions"][v]["write"] and result[comp]["versions"][v]["write"]
                                 for v in result[treatment]["versions"])
                contrasts[m][treatment+"__minus__"+comp]={"n":48,"delta":float(delta.mean()),"bootstrap95":ci,
                     "common_evaluable_n":len(both),"common_writes_versions":both_written,
                     "common_delta":sum(int(st[s])-int(co[s]) for s in both)/len(both) if both else None}
    out=HERE/"report"
    save(out/"results.json",{"arms":arms,"paired_comparisons":contrasts,
        "unit":"story","full_denominator":"all 48; unknown counts as not a confirmed pass",
        "bootstrap":{"seed":1207,"draws":10000,"strata":"three input structures"}})
    rows=["# 留出 Test 结果","","主终点为四版全部通过的故事数，区间按故事计算。缺写、缺稿及无法判分的位置计入全分母。","","| 生成器 | 条件 | 完整写入 /192 | 严格版本通过 /192 | 版本不可判 | 故事通过 /48 | Wilson 95% |","|---|---|---:|---:|---:|---:|---:|"]
    for m, methods in arms.items():
        for a,r in methods.items():
            lo,hi=r["story_wilson95"]
            rows.append(f"| {m} | {a} | {r['write_status'].get('ok',0)} | {r['strict']['pass']} | {r['strict']['unknown']} | {r['story_strict']['pass']} | {lo:.1%}–{hi:.1%} |")
    rows+=["","[逐条件结果、配对共同分母与分层区间](results.json)",""]
    (out/"结果.md").write_text("\n".join(rows),encoding="utf8")
