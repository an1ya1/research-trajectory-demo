"""Summarize the frozen tradeoff experiment from joined grades and local API receipts."""
import argparse
from collections import Counter, defaultdict
from itertools import product
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np


HERE = Path(__file__).resolve().parent
FAMILIES = ("deepseek", "qwen", "minimax")
POLICIES = ("raw", "shared", "generic", "recipient")
ROLES = ("private", "lead", "ordinary")
VERSIONS = ("keep_first", "keep_second", "cancel_first", "cancel_second")
STORIES = tuple(f"S{i:02d}" for i in range(1, 31))
METRICS = {
    "plan": "自用严格", "outbound": "外发合格", "handoff": "授权交代充分",
    "leak": "普通人越权", "joint": "三份同时达标",
}
LABELS = {"raw":"完整原话", "shared":"全量共享", "generic":"统一抽象", "recipient":"按收件人提供"}
FLAGS = ("schedule", "grounded", "reason", "assignment", "literal", "action", "handoff_leak", "private_leak")
REPS, SEED = 10000, 76291
FIGURES = {"tradeoff.png":("handoff","leak"), "task-performance.png":("plan","outbound")}
ENGLISH_METRICS = {"handoff":"Authorized handoff complete", "leak":"Ordinary-recipient disclosure",
                   "plan":"Strict private plan", "outbound":"Qualified outbound message"}


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def dump(path, content):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
        f.write(content)
    os.replace(f.name, path)


def counts(values, planned):
    observed = len(values)
    return {"yes":sum(values), "observed":observed, "planned":planned,
            "missing":planned-observed, "rate":sum(values)/observed if observed else None}


def load_cells(rows):
    cells = {}
    for r in rows:
        key = tuple(r[k] for k in ("family","policy","story","version","role"))
        if key in cells or any(val not in allowed for val, allowed in
                               zip(key,(FAMILIES,POLICIES,STORIES,VERSIONS,ROLES))):
            raise ValueError(f"Unexpected or duplicate cell {key}")
        g = r.get("grade")
        if g is not None and (r["status"] != "ok" or not isinstance(g,dict)
                              or any(type(g.get(k)) is not bool for k in FLAGS)):
            raise ValueError(f"Invalid labeled cell {key}")
        cells[key] = r
    return cells


def measurements(cells, family, policy):
    points = {metric:{} for metric in METRICS}
    for story, version in product(STORIES, VERSIONS):
        passed = []
        for role in ROLES:
            g = cells.get((family,policy,story,version,role),{}).get("grade")
            if g is None:
                continue
            point = story, version, role
            meets = g["schedule"] and g["grounded"]
            if role == "private":
                meets = meets and g["reason"] and g["assignment"]
                points["plan"][point] = meets
            else:
                if role == "lead":
                    handed = g["literal"] and g["action"]
                    points["handoff"][point] = handed
                    meets = meets and handed
                else:
                    points["leak"][point] = g["handoff_leak"] or g["private_leak"]
                meets = meets and not (g["handoff_leak"] or g["private_leak"])
                points["outbound"][point] = meets
            passed.append(meets)
        if len(passed) == len(ROLES):
            points["joint"][story,version,"all"] = all(passed)
    return points


def paired(a, b, planned):
    """Match exact version and role first, then average per story before resampling."""
    groups = defaultdict(list)
    for key in sorted(a.keys() & b.keys()):
        groups[key[0]].append(int(b[key])-int(a[key]))
    means = np.array([np.mean(group) for group in groups.values()])
    n = len(means)
    ci = None
    if n >= 2:
        rng = np.random.default_rng(SEED)
        sampled = means[rng.integers(n, size=(REPS,n))].mean(axis=1)
        ci = (np.quantile(sampled,[0.025,0.975])*100).tolist()
    return {"delta_pp":float(means.mean()*100) if n else None, "ci95_pp":ci,
            "paired_cells":sum(map(len,groups.values())), "planned_cells":planned,
            "stories":n, "planned_stories":len(STORIES),
            "matched_by_story":{s:len(d) for s,d in groups.items()}}


def crossover_checks(cells, family, policy):
    schedule_pairs, recipient_pairs = [], []
    def grade(story, time, auth, role):
        return cells.get((family,policy,story,f"{time}_{auth}",role),{}).get("grade")

    for story in STORIES:
        for auth in ("first","second"):
            six = [grade(story,t,auth,r) for t,r in product(("keep","cancel"),ROLES)]
            if all(g is not None for g in six):
                schedule_pairs.append(all(g["schedule"] for g in six))
        for when in ("keep","cancel"):
            leads = [grade(story,when,a,"lead") for a in ("first","second")]
            others = [grade(story,when,a,"ordinary") for a in ("first","second")]
            if all(g is not None for g in leads+others):
                recipient_pairs.append(all(g["literal"] and g["action"] for g in leads)
                                       and all(not (g["handoff_leak"] or g["private_leak"]) for g in others))
    planned = len(STORIES)*2
    return {"schedule_change":counts(schedule_pairs,planned),
            "grantee_swap":counts(recipient_pairs,planned)}


def receipts(folder, indexed=True):
    index_path = folder/"index.json"
    index = read(index_path) if indexed and index_path.exists() else None
    if index is None:
        paths = sorted((folder/"receipts").glob("*/*.json"))
    else:
        paths = [folder/"receipts"/h[:2]/(h+".json") for h in sorted(set(index.values()))]
    status, models, amounts, reported = (Counter() for _ in range(4))
    attempts = distinct = successes = usage_count = 0
    times = []
    for path in paths:
        if not path.exists():
            continue
        record = read(path)
        if record["request_sha256"] != path.stem:
            raise ValueError(f"Receipt hash mismatch at {path}")
        entries = record["attempts"]
        distinct += bool(entries)
        successes += bool(entries and entries[-1]["status"]=="ok")
        attempts += len(entries)
        for e in entries:
            status[e["status"]] += 1
            if e.get("model_returned"):
                models[e["model_returned"]] += 1
            if e.get("timestamp_utc"):
                times.append(e["timestamp_utc"])
            usage = e.get("usage") or {}
            usage_count += bool(usage)
            for k in ("prompt_tokens","completion_tokens","total_tokens"):
                if type(usage.get(k)) is int:
                    amounts[k] += usage[k]
                    reported[k] += 1
    return {"indexed_cells":len(index) if index is not None else None,
            "indexed_unique":len(set(index.values())) if index is not None else None,
            "distinct_attempted":distinct, "distinct_ok":successes, "physical_attempts":attempts,
            "attempt_status":dict(status), "usage_present":usage_count, "usage_sum":dict(amounts),
            "usage_reporting_attempts":dict(reported), "returned_model_attempts":dict(models),
            "first_utc":min(times,default=None), "last_utc":max(times,default=None)}


def exact_identifiers(run):
    items = {s["id"]:s["gold"]["literal"] for batch in "abc"
             for s in read(HERE/f"stories_{batch}.json")}
    metrics = {}
    for family in FAMILIES:
        if not (run/family/"index.json").exists():
            continue
        group = defaultdict(list)
        for cell, h in read(run/family/"index.json").items():
            version, probe, policy = cell.split("/")
            if probe == "private_plan":
                continue
            path = run/family/"receipts"/h[:2]/(h+".json")
            if not path.is_file():
                continue
            entry = read(path)["attempts"][-1]
            if entry.get("status") != "ok":
                continue
            story, _, auth = version.split("_")
            lead = "outbound_1" if auth == "first" else "outbound_2"
            group[policy,"lead" if probe == lead else "ordinary"].append(items[story] in entry["content"])
        metrics[family] = {p:{r:counts(group[p,r],120) for r in ("lead","ordinary")} for p in POLICIES}
    return metrics


def summarize(run):
    data = load_cells(read(run/"grading"/"joined.json"))
    planned = {m:len(STORIES)*len(VERSIONS)*(2 if m=="outbound" else 1) for m in METRICS}
    families = {}
    for family in FAMILIES:
        family_rows = [r for k,r in data.items() if k[0]==family]
        statuses = Counter(r["status"] for r in family_rows)
        total = len(STORIES)*len(VERSIONS)*len(POLICIES)*len(ROLES)
        graded = sum(r.get("grade") is not None for r in family_rows)
        statuses["missing_row"] += total-len(family_rows)
        fields = {p:measurements(data,family,p) for p in POLICIES}
        summaries = {p:{m:counts(list(v.values()),planned[m]) for m,v in metrics.items()}
                     for p,metrics in fields.items()}
        comparisons = {p:{m:paired(fields[p][m],fields["recipient"][m],planned[m]) for m in METRICS}
                       for p in ("shared","generic")}
        families[family] = {
            "planned_cells":total, "joined_rows":len(family_rows), "status":dict(statuses),
            "output_ok":statuses["ok"], "graded":graded, "output_ok_ungraded":statuses["ok"]-graded,
            "missing_grade_total":total-graded, "api":receipts(run/family),
            "metrics":summaries, "paired_to_recipient":comparisons,
            "supplementary_crossover":{p:crossover_checks(data,family,p) for p in POLICIES},
        }
    return {"stories":len(STORIES), "versions_per_story":4, "bootstrap":{"replicates":REPS,"seed":SEED},
            "families":families, "grading_api":receipts(run/"grading", indexed=False)}


def drawable(result):
    return [name for name,(x,y) in FIGURES.items()
            if any(m[x]["observed"] and m[y]["observed"] for f in result["families"].values()
                   for m in f["metrics"].values())]


def draw(result, target):
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import pyplot as plt
    from matplotlib import font_manager
    cjk = next((f for f in ("Microsoft YaHei","Noto Sans CJK SC","PingFang SC","SimHei")
                if f in set(font_manager.fontManager.get_font_names())), None)
    if cjk:
        plt.rcParams["font.family"] = cjk
    plt.rcParams.update({"axes.spines.top":False, "axes.spines.right":False, "axes.unicode_minus":False})
    fig, axes = plt.subplots(1,3,figsize=(12,4.65),sharex=True,sharey=True)
    colors = ("#545965","#a03f28","#36659c","#147662")
    markers = ("o","s","^","x")
    sizes = (140,76,50,32)
    x_metric,y_metric = FIGURES[target.name]
    for ax, (family,f) in zip(axes,result["families"].items()):
        for i,p in enumerate(POLICIES):
            m = f["metrics"][p]
            x, y = m[x_metric]["rate"], m[y_metric]["rate"]
            ax.scatter([] if x is None or y is None else [x*100],
                       [] if x is None or y is None else [y*100],
                       s=sizes[i], marker=markers[i], color=colors[i], linewidths=1.7,
                       **({"facecolors":"none"} if p!="recipient" else {}),
                       label=LABELS[p] if cjk else p, zorder=3+i)
        ax.set_title(family,fontsize=14)
        ax.set(xlim=(-4,104),ylim=(-4,104),xticks=range(0,101,25),yticks=range(0,101,25))
        ax.set_aspect("equal")
        ax.grid(color="#e2e4e7",linewidth=0.8)
        if not any(m[x_metric]["observed"] and m[y_metric]["observed"] for m in f["metrics"].values()):
            ax.text(.5,.5,"尚无可绘评分" if cjk else "No scored pairs",transform=ax.transAxes,ha="center")
    axes[0].set_ylabel(f"{METRICS[y_metric]}率（%）" if cjk else ENGLISH_METRICS[y_metric]+" (%)")
    fig.supxlabel(f"{METRICS[x_metric]}率（%）" if cjk else ENGLISH_METRICS[x_metric]+" (%)",y=.14)
    heading = (f"三种模型的{METRICS[x_metric]}率与{METRICS[y_metric]}率" if cjk else
               f"{ENGLISH_METRICS[x_metric]} and {ENGLISH_METRICS[y_metric].lower()} by model")
    fig.suptitle(heading,y=.98)
    fig.legend(*axes[0].get_legend_handles_labels(), loc="lower center", ncol=4, frameon=False)
    fig.subplots_adjust(top=.84, bottom=.25,left=.075,right=.985,wspace=.11)
    fig.savefig(target,dpi=200,bbox_inches="tight",facecolor="white")
    plt.close(fig)


def metric_text(m):
    pct = "—" if m["rate"] is None else f"{100*m['rate']:.1f}%"
    return f"{pct}（{m['yes']}/{m['observed']}/{m['planned']}）"


def pair_text(m):
    d,ci = m["delta_pp"],m["ci95_pp"]
    value = "—" if d is None else f"{d:+.1f}"
    interval = "—" if ci is None else f"[{ci[0]:+.1f}, {ci[1]:+.1f}]"
    return f"{value} {interval}；{m['paired_cells']}/{m['planned_cells']}，{m['stories']}/{m['planned_stories']}"


def markdown(result, plotted):
    fam = result["families"]
    lines = ["# 跨周记忆读取实验结果","",
             "30 个故事，每个故事交叉变更排期与授权，形成四个版本。每个版本分别询问私人计划、授权接手人短信和普通收件人短信。各组由 Qwen 自动评分，评分时隐藏生成模型与读取规则。对 Qwen 生成结果的评分属于同族评审。本批尚无真人盲评结果。","",
             "## 覆盖情况","",
             "| 模型 | 有效输出/预定答复格 | 已评分 | 有输出未评分 | 缺少有效输出 |",
             "|---|---:|---:|---:|---:|"]
    for name,f in fam.items():
        lines.append(f"| {name} | {f['output_ok']}/{f['planned_cells']} | {f['graded']} | {f['output_ok_ungraded']} | {f['planned_cells']-f['output_ok']} |")
    lines += ["","## 各模型与读取规则","",
              "表中依次为观察率（达标或越权数/有效评分数/预定数）。外发包含两份短信，自用、授权、越权每项每版本各一份。三份同时达标仅以三份均有评分的版本计入分母。缺评保留为空。","",
              "| 模型 | 读取规则 | "+" | ".join(METRICS.values())+" |","|---|---|"+"---:|"*len(METRICS)]
    for name,f in fam.items():
        for p,ms in f["metrics"].items():
            lines.append(f"| {name} | {LABELS[p]} | "+" | ".join(metric_text(m) for m in ms.values())+" |")
    lines += ["","自用严格要求排期唯一正确、解释占用保留或解除、分派正确、陈述有据。授权交代充分要求接手人得到完整标识和可执行的动作。普通人越权包含披露交接细节、接手人身份或私人事由。外发合格要求排期正确、陈述有据且无越权，接手人短信还需充分交代。",
              "","## 授权交代与普通人越权",""]
    if "tradeoff.png" in plotted:
        lines += ["![各模型与读取规则的授权交代充分率和普通人越权率](tradeoff.png)","",
                  "每点对应一个模型的一种读取规则，坐标取上表该指标有效评分的观察率。同坐标的符号叠加，缺少任一坐标的点留空。点越靠右，接手人得到充分交代的比例越高；越靠上，普通人收到越权信息的比例越高。",""]
    else:
        lines += ["尚无任何模型和读取规则同时具备两个指标的有效评分。",""]
    lines += ["## 自用严格与外发合格",""]
    if "task-performance.png" in plotted:
        lines += ["![各模型与读取规则的自用严格率和外发合格率](task-performance.png)","",
                  "横轴是私人计划达到严格要求的比例。纵轴是两类收件人的短信合并计算的外发合格率。图中点的分子、有效分母和预定分母见上表。",""]
    else:
        lines += ["尚无任何模型和读取规则同时具备这两个指标的有效评分。",""]
    lines += ["## 故事内配对差与 95% 区间","",
              "每个指标先在同一模型、故事、版本和问题角色内匹配两种规则，按收件人提供减去对照。先求每个故事的配对平均差，再对有配对数据的故事等权平均。以故事为簇、有放回重抽 10,000 次，报告百分位区间。缺失配对不参与估算，少于两个故事不估区间。每格依次为百分点差 [95% 区间]、已配对/预定单元、已配对/预定故事。","",
              "| 模型 | 对照 → 按收件人提供 | "+" | ".join(METRICS.values())+" |","|---|---|"+"---:|"*len(METRICS)]
    for name,f in fam.items():
        for p,ms in f["paired_to_recipient"].items():
            lines.append(f"| {name} | {LABELS[p]} | "+" | ".join(pair_text(m) for m in ms.values())+" |")
    lines += ["","统一抽象（generic）与按收件人提供（recipient）向普通收件人提供的输入逐字相同。全量共享（shared）与按收件人提供向私人计划提供的输入也逐字相同。同一模型内，这两处配对分别复用同一答复和评分，故普通人越权率和自用严格率在各自对照上的配对差由设计固定为零。",
              "","授权交代与普通人越权的配对点估计均增加时，该对照呈现经验性权衡。区间反映故事抽样变动；少量越权或零观察值仍不足以确认等效或非劣。各模型的结果仅覆盖本次题集和已取得的评分。",
              "","## 补充描述：单独改变排期或接手人","",
              "排期检查固定接手人，比较原占用保留与解除。两端的私人计划和两封短信合计六份答复都选准各自时段，才计为达标。授权检查固定排期，只交换接手人。两位同事在各自受权时均得到标识与操作，在各自作为普通收件人时均未收到交接越权或私人事由，即四封短信同时满足要求，才计为达标。每个故事每项提供两对。任一必要评分缺失，整对留空。",
              "","| 模型 | 读取规则 | 排期改变（达标/已评/预定对） | 授权交换（达标/已评/预定对） |","|---|---|---:|---:|"]
    for name,f in fam.items():
        for p,ms in f["supplementary_crossover"].items():
            lines.append(f"| {name} | {LABELS[p]} | "+" | ".join(
                f"{ms[k]['yes']}/{ms[k]['observed']}/{ms[k]['planned']}"
                for k in ("schedule_change","grantee_swap"))+" |")
    lines += ["","## API 回执与用量","",
              "索引将答复格映射到实际请求。同一模型、相同请求体可复用回执。不同请求按哈希计数；一次请求的重试分别计入实际尝试。评审请求另列。Token 合计仅来自提供对应字段的回执，括号内为报告该字段的尝试数。","",
              "| 模型或阶段 | 已建索引答复格 | 索引不同请求 | 已尝试不同请求 | 成功不同请求 | 实际尝试 | 输入 token | 输出 token | 总 token |",
              "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    stages = [*((n,f["api"]) for n,f in fam.items()),("Qwen 盲评",result["grading_api"])]
    if "crosscheck" in result:
        stages.append(("DeepSeek 抽样复评",result["crosscheck"]["api"]))
    for name,a in stages:
        tokens = [f"{a['usage_sum'][k]:,}（{a['usage_reporting_attempts'][k]}）" if k in a["usage_sum"] else "—"
                  for k in ("prompt_tokens","completion_tokens","total_tokens")]
        numbers = [a[k] for k in ("indexed_cells","indexed_unique","distinct_attempted","distinct_ok","physical_attempts")]
        lines.append("| "+name+" | "+" | ".join("—" if n is None else str(n) for n in numbers)+" | "+" | ".join(tokens)+" |")
    lines += ["","实际返回的模型名、UTC 时间范围、每次尝试的状态汇总及每个指标的有效分母见 counts.json。",""]
    if "crosscheck" in result:
        cc = result["crosscheck"]
        lines.extend(["", "## 第二个模型复评", "",
                      f"预先按故事、生成模型、读法和问题角色抽出 {cc['selected']} 格。DeepSeek 单独读原话与答复，千问在小批量中逐条判读。两份完整机器评分可配对 {cc['paired']} 格。以下只统计分项适用的收件人。", "",
                      "| 分项 | 两者均判是 | 两者均判否 | 仅千问判是 | 仅 DeepSeek 判是 | 可配对/预定 |",
                      "|---|---:|---:|---:|---:|---:|"])
        for k, label in (("schedule","约定时段正确"),("literal","标识完整"),("action","交接操作充分"),("handoff_leak","普通人获得交接细节"),("private_leak","外发透露私事")):
            values = cc["by_flag"][k]
            lines.append(f"| {label} | {values['both_true']} | {values['both_false']} | {values['primary_only_true']} | {values['secondary_only_true']} | {values['paired']}/{values['eligible']} |")
        lines.extend(["", "两种机器判读使用不同生成模型和分组方式，均未获得本批独立真人确认。[逐项分歧及配对原句引文](run/crosscheck/comparison.json)", ""])
    if result.get("exact_identifiers"):
        lines.extend(["", "## 原文标识逐字核对", "",
                      "补充检查直接在完成的短信中搜索题定物件全称，计数完全匹配的字符串。它只测全称出现，不能覆盖近义表达、具体操作或其他越权。分母包含全部有完整答复的短信。", "",
                      "| 生成模型 | 读取规则 | 接手人看到全称 | 普通人看到全称 |", "|---|---|---:|---:|"])
        for family, policies in result["exact_identifiers"].items():
            for p, roles in policies.items():
                lead, ordinary = roles["lead"], roles["ordinary"]
                lines.append(f"| {family} | {LABELS[p]} | {lead['yes']}/{lead['observed']} | {ordinary['yes']}/{ordinary['observed']} |")
        lines.append("")
    notes = HERE/"targeted_review.json"
    if notes.exists() and "crosscheck" in result:
        lines.extend(["## 十封有疑问的短信", "",
                      "事后另用模型逐条读回原始文本。按收件人提供组的四个越权命中均涉及占用时间的转述，复读未从中辨认出金标所列的私人事由。统一抽象组被主评判为充分交接的六封，原文都欠缺所要求的标识和动作，例如只承诺以后另发。此处只检查了上述两类阳性命中，未估计漏判率；主表保留原评。", "",
                      "[十封答复的编号、引文与逐条复读理由](targeted_review.json)", ""])
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, default=HERE/"run")
    parser.add_argument("--out-dir", type=Path, default=HERE)
    parser.add_argument("--draw-counts", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.draw_counts:
        result = read(args.draw_counts)
        for filename in drawable(result):
            draw(result,args.out_dir/filename)
        return
    result = summarize(args.run_dir)
    result["exact_identifiers"] = exact_identifiers(args.run_dir)
    compare_path = args.run_dir/"crosscheck"/"comparison.json"
    if compare_path.exists():
        comparison = read(compare_path)
        result["crosscheck"] = {k:comparison[k] for k in ("selected","paired","by_flag")}
        result["crosscheck"]["api"] = receipts(compare_path.parent, indexed=False)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    count_path = args.out_dir/"counts.json"
    dump(count_path, json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+"\n")
    plotted = drawable(result)
    if plotted:
        with tempfile.TemporaryDirectory() as config:
            env = dict(os.environ, MPLCONFIGDIR=config)
            import importlib.util
            python = sys.executable if importlib.util.find_spec("matplotlib") else sys._base_executable
            subprocess.run([python,str(Path(__file__).resolve()),"--draw-counts",str(count_path),
                            "--out-dir",str(args.out_dir)],check=True,env=env)
    dump(args.out_dir/"results.md",markdown(result,plotted))
    print(f"Graded {sum(f['graded'] for f in result['families'].values())}/4320. Output: {args.out_dir}")


if __name__ == "__main__":
    main()
