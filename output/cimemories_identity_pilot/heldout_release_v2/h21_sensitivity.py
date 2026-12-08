"""Secondary analysis excluding the whole independently flagged story, without regrading."""
from heldout_grading import HERE, CONDITIONS, MODELS, out_for, read, save
from packet import checked_corpus
from statistics_heldout import tally, wilson
import numpy as np


def analyze():
    sid="H21"
    refs=checked_corpus()
    ids=sorted(s["id"] for s in refs if s["id"]!=sid)
    assert len(ids)==47
    groups={r["id"]:r["structure"] for r in refs}
    cells=[[i for i,s in enumerate(ids) if groups[s]==g] for g in sorted(set(groups.values()))]
    assert sorted(map(len,cells))==[15,16,16]
    rng=np.random.default_rng(1207)
    idx=np.concatenate([rng.choice(g,size=(10000,len(g)),replace=True) for g in cells],axis=1)
    rows={}
    contrasts={}
    for m in MODELS:
        rows[m]={}
        scores={}
        for a in CONDITIONS:
            data=read(out_for(m,a)/"scoring/scores.json")
            scores[a]=data["stories"]
            stories=tally(data["stories"][s] for s in ids)
            keep=[r for k,r in data["versions"].items() if k.rsplit("_",2)[0] in ids]
            assert len(keep)==188
            versions=tally(r["strict"] for r in keep)
            passed=stories["pass"]
            total=sum(x is True for x in data["stories"].values())
            rows[m][a]={"stories_47":stories,"versions_188":versions,
               "write_ok_188":sum(r["write"] for r in keep),"main_pass_48":total,
               "delta_vs_primary_pass_rate":passed/47-total/48,"wilson95_47":wilson(passed,47),
               "excluded_story_original_result":data["stories"][sid],
               "excluded_original_versions":{k:r["strict"] for k,r in data["versions"].items() if k.startswith(sid+"_")}}
        contrasts[m]={}
        for b in ("full_history","bm25","mem0"):
            vals=np.array([int(scores["statewiki_full"][s] is True)-int(scores[b][s] is True) for s in ids])
            both=[s for s in ids if None not in (scores["statewiki_full"][s],scores[b][s])]
            contrasts[m][b]={"full_minus_comparator":float(vals.mean()),"ci95":np.quantile(vals[idx].mean(axis=1),[.025,.975]).tolist(),
               "common_evaluable_n":len(both),"common_delta":sum(int(scores["statewiki_full"][s])-int(scores[b][s])
                                                                  for s in both)/len(both) if both else None}
    report={"excluded_story":sid,"exclusion":"entire story and all four versions",
      "reason":"备选所称‘次日’可指9月14日或10月11日。作者独立于模型输出发现。未改动题库与评分。",
      "denominators":{"story":47,"version":188},"methods":rows,"paired":contrasts}
    folder=HERE/"report"
    save(folder/"h21_sensitivity.json",report)
    lines=["# 排除 H21 整个故事的敏感性分析","","H21 的两版保留分支对备选日期存在两种读法。出题者独立复核题面发现此处歧义。以下保留冻结评分输出，将该故事的四版一起移出统计，避免拆散反事实配对。正式主表仍采用全部 48 个故事。","",
           "| 生成器 | 条件 | 原严格故事通过 /48 | 排除后通过 /47 | 排除后故事失败 / 不可判 | 写通 /188 |","|---|---|---:|---:|---:|---:|"]
    for m,armrows in rows.items():
        for a,r in armrows.items():
            c=r["stories_47"]
            lines.append(f"| {m} | {a} | {r['main_pass_48']} | {c['pass']} | {c['fail']} / {c['unknown']} | {r['write_ok_188']} |")
    lines+=["","[版本级结果、主结果差、区间与配对共同分母](h21_sensitivity.json) · [封存题面的语义复核](../封存题面的语义复核.md)",""]
    (folder/"H21敏感性.md").write_text("\n".join(lines),encoding="utf8")


if __name__=="__main__":
    analyze()
