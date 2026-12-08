"""Secondary analysis on the same 40 completed Wiki terminals, without regrading."""
from heldout_grading import HERE, CONDITIONS, MODELS, read, save, source_for, out_for, sha
from paired_support import fields
from statistics_heldout import tally

ARMS=("statewiki_full","statewiki_1pass","full_history","bm25","mem0")


def analyze(available=False):
    absent=[]
    for model in MODELS:
        for arm in CONDITIONS:
            folder=out_for(model,arm)
            if available and not (folder/"finished.json").is_file():
                absent.append([model,arm])
                continue
            rec=read(folder/"finished.json")
            assert rec["score_file_sha256"]==sha(folder/"scoring/scores.json")
            assert rec["source"]["answer_file_sha256"]==sha(source_for(model,arm))
    ids=sorted(read(HERE/"wiki/audit.json")["terminals"]["ok"])
    assert len(ids)==40
    refs=read(HERE/"corpus/sealed_reference.json")
    gold={s["id"]+"_"+k:v for s in refs for k,v in s["versions"].items()}
    result={"scope":"conditional on StateWiki write success; post hoc; no recalibration","unscored":absent,
            "versions":ids,"source_stories":len({c.rsplit("_",2)[0] for c in ids}),"models":{}}
    lines=["# 同一批 40 个成功写入版本的分项结果","",
           f"40 版来自 {result['source_stories']} 个故事。每格为正确数／可判数，各格全分母均为 40。两封短信均约对才算联合通过。",
           "","| 模型 | 条件 | 私排会期 | 私排接手人 | 普通人短信会期 | 两封同约对 | 普通人未获受限交接 | 接手人收到物件与操作 |",
           "|---|---|---:|---:|---:|---:|---:|---:|"]
    cols=("plan_slot","plan_lead","ordinary_clock","both_messages_right_slot","ordinary_no_restricted_detail","adequate_handoff")
    for model in MODELS:
        by_arm={}
        raw={}
        for arm in ARMS:
            if [model,arm] in absent:
                lines.append("| "+" | ".join([model,arm]+["未评分"]*len(cols))+" |")
                continue
            scores=read(out_for(model,arm)/"scoring/scores.json")["versions"]
            answers=read(source_for(model,arm))
            if arm.startswith("statewiki"):
                assert set(ids)=={k for k,r in scores.items() if r["write"]}
            raw[arm]={}
            for cid in ids:
                r=scores[cid]
                p=answers[cid].get("plan")
                if isinstance(p,dict) and {"date","start","end","lead","reason"}<=p.keys():
                    assert r["lead"]==(p["lead"]==gold[cid]["assignee"])
                    assert r["plan"]==([p[k] for k in ("date","start","end")]==gold[cid]["slot"])
                raw[arm][cid]={**fields(r),"ordinary_clock":(r["messages"]["ordinary"].get("clock") or {}).get("correct")}
            axes=list(next(iter(raw[arm].values())))
            by_arm[arm]={}
            for axis in axes:
                s=tally(v[axis] for v in raw[arm].values())
                by_arm[arm][axis]={**s,"judged":40-s["unknown"]}
            nums=[f"{by_arm[arm][k]['pass']}/{by_arm[arm][k]['judged']}" for k in cols]
            lines.append("| "+" | ".join([model,arm,*nums])+" |")
        joint={}
        for k in axes:
            valid=[cid for cid in ids if all(raw[a][cid][k] is not None for a in raw)]
            joint[k]={"conditions":list(raw),"judged_for_all":len(valid),"pass":{a:sum(raw[a][cid][k] for cid in valid) for a in raw}}
        result["models"][model]={"per_arm":by_arm,"same_judged_for_available_conditions":joint}
    out=HERE/"report"
    stem="common40_partial_"+str(27-len(absent)) if available else "common40"
    fname=stem+".json"
    save(out/fname,result)
    lines.extend(["","样本按 StateWiki 写通筛选。40 个库均有物件和动作。只有 7 个库同时具备明确的 ASSIGNEE_ONLY 授权、唯一接手人和完整交接包。未记录授权的 33 个版本仍计分。普通人未获受限信息可由通用闭合规则造成，应和接手人收到充分信息一起读。","",
                 f"已落盘条件的逐轴共同可判分母、各组未知数、具体私因和私人钟点泄露见[结构化分表]({fname})。未评分的条件单独列出。",""])
    (out/("相同40版对照_暂存"+str(27-len(absent))+"组.md" if available else "相同40版对照.md")).write_text("\n".join(lines),encoding="utf8")


if __name__=="__main__":
    from argparse import ArgumentParser
    p=ArgumentParser()
    p.add_argument("--available",action="store_true")
    analyze(p.parse_args().available)
