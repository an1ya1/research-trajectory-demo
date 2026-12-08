"""Descriptive coverage of the immutable grader outputs. Causes can overlap."""
from collections import Counter
from pathlib import Path
from heldout_grading import HERE, CONDITIONS, MODELS, read, save, out_for, source_for


def group(model,arm):
    ans=read(source_for(model,arm))
    scores=read(out_for(model,arm)/"scoring/scores.json")
    counts=Counter()
    by_field=Counter()
    for cid,v in scores["versions"].items():
        if v["strict"] is not None:
            continue
        counts["unknown_versions"]+=1
        recorded_failure=(v["plan"] is False or v["lead"] is False)
        absent=set()
        if not v["write"]:
            absent.add("write")
        if v["plan"] is None or v["lead"] is None:
            absent.add("plan")
        for role,c in v["messages"].items():
            if "clock" not in c:
                absent.add(role+"_draft")
                continue
            if c["clock"].get("correct") is None:
                absent.add(role+"_clock")
            if c.get("grade") is None:
                absent.add(role+"_content")
            if c.get("review") is None:
                absent.add(role+"_agenda_prep_review")
            g=c.get("grade")
            content_fails=g and (g["private_leak"] or g["private_time"] or
                (g["handoff_leak"] if role=="ordinary" else not (g["item"] and g["action"])))
            if c["clock"].get("correct") is False or c["agenda_ok"] is False or c["prep_ok"] is False or content_fails:
                recorded_failure=True
        for cause in absent:
            by_field[cause]+=1
        if recorded_failure:
            counts["unknown_with_observed_axis_failure"]+=1
    return {"unknown_in_primary":counts["unknown_versions"],"unknown_with_observed_axis_failure":counts["unknown_with_observed_axis_failure"],
            "unknown_with_no_observed_axis_failure":counts["unknown_versions"]-counts["unknown_with_observed_axis_failure"],
            "overlapping_causes":dict(sorted(by_field.items()))}


def all_arms():
    data={m:{a:group(m,a) for a in CONDITIONS} for m in MODELS}
    save(HERE/"report"/"unknown_coverage.json",data)
    lines=["# 严格联合终点的不可判来源","",
           "此表逐版本回读原评分文件。一个版本可能同时缺几种判分。冻结规则遇到任一关键标签未知会保留未知，即使其他指标已经明确失败。表内缺失均占原分母。","",
           "| 生成模型 | 条件 | 不可判 /192 | 其中已有明确失败项 | 其余未知 |","|---|---|---:|---:|---:|"]
    for m,rows in data.items():
        for a,r in rows.items():
            lines.append(f"| {m} | {a} | {r['unknown_in_primary']} | {r['unknown_with_observed_axis_failure']} | {r['unknown_with_no_observed_axis_failure']} |")
    lines+=["","[按收件人和缺失字段统计](unknown_coverage.json)",""]
    (HERE/"report"/"不可判来源.md").write_text("\n".join(lines),encoding="utf8")


if __name__=="__main__":
    all_arms()
