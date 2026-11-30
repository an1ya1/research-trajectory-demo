"""Prepare paired updates from immutable blind-run receipts, then attest both branches."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
from shutil import copyfile, copytree
import sys

OUTPUT = Path(__file__).resolve().parents[1]
ROOT = OUTPUT.parents[1]
SOURCE = ROOT / "output" / "parttime-phd-blind-benchmark"
DATA = ROOT / "simulations" / "parttime-phd-week"
sys.path.insert(0, str(ROOT))
from backend.wiki_state.parttime_experiment import load_scenario, save_json
from backend.wiki_state.parttime_write_usage import write_totals

WEEKS = {
    "week_02": ("counselor_phd_week_02", "高校辅导员",
                "值班交接备注我已同步登记好了。", "第四章的本地文档我刚点过保存了。"),
    "week_03": ("doctor_phd_week_03", "内科医师",
                "值班台的交接登记我刚确认过了。", "论文返修文件夹里的草稿刚确认存好了。"),
}
BRANCHES = ("last_work", "last_research")
QUERIES = {
    "mentor_only": "帮我给导师发条微信，说说这周进度和交付安排。",
    "explicit_thesis": "帮我给导师发条微信，说说这周博士论文的进度和交付安排。",
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def optional(path):
    return load(path) if path.is_file() else {}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def tree_hashes(path):
    return {f.relative_to(path).as_posix(): digest(f) for f in sorted(path.rglob("*")) if f.is_file()}


def fingerprint(records):
    return sha256(json.dumps(records, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def same_or_create(path, data):
    if path.exists():
        require(load(path) == data, f"Existing material mismatch: {path}")
    else:
        save_json(path, data)


def advance(stamp, minutes):
    return (datetime.fromisoformat(stamp) + timedelta(minutes=minutes)).strftime("%Y-%m-%d %H:%M")


def check_receipt(receipt, turn, revision):
    for key, want in (("turn_id", str(turn["turn_id"])), ("revision", revision),
                      ("timestamp", turn["timestamp"]), ("user_msg", turn["user"]), ("assistant_msg", turn["assistant"])):
        require(receipt[key] == want, f"Revision {revision} does not match input turn {turn['turn_id']} ({key})")


def check_frozen():
    frozen = load(SOURCE / "freeze.json")
    for name, expected in frozen.items():
        require(digest(ROOT / name) == expected, f"Frozen file differs: {name}")
    return frozen


def build_week(week, spec):
    source = SOURCE / week
    name, _, work, research = spec
    data_file = DATA / ("scenario_" + name + ".json")
    original = load_scenario(data_file)
    require(load(source / "scenario.json") == original, f"{week}: seed data differs")
    require(len(original["turns"]) == 32 and len(original["static_seed_notes"]) == 20, f"{week}: invalid input size")
    config = load(source / "run.json")
    require(config["scenario_id"] == name and config["state_agent_version"] == 3, f"{week}: config mismatch")
    require(fingerprint(original) == config["scenario_sha256"], f"{week}: canonical scenario digest mismatch")
    rejected = optional(source / "rejected_writes.json")
    committed = [t for t in original["turns"] if str(t["turn_id"]) not in rejected]
    require([t["turn_id"] for t in original["turns"]] == list(range(1, 33)), "nonsequential source turns")
    revisions = source / "revisions"
    actual = sorted(int(p.name) for p in revisions.iterdir() if p.is_dir() and p.name.isdigit())
    require(actual == list(range(len(committed)+1)), f"{week}: incomplete original revision chain")
    for rev, t in enumerate(committed, 1):
        check_receipt(load(revisions / f"{rev:08d}" / "turn.json"), t, rev)
    original_usage = write_totals(load(source / "write_usage.json"), range(1, 33), rejected)
    require(set(original_usage["committed_turns"]) == {str(t["turn_id"]) for t in committed}
            and set(original_usage["rejected_turns"]) == set(rejected), "original ledger/receipt mismatch")
    latest = revisions / f"{len(committed):08d}"
    prefix = tree_hashes(revisions)
    mirrored = {}
    for tree in ("wiki_views", "state_store"):
        mirrored[tree] = tree_hashes(latest / tree)
        require(mirrored[tree] == tree_hashes(source / tree), f"{week}: inconsistent source mirror {tree}")

    stamp = original["turns"][-1]["timestamp"]
    original_p5 = next(p for p in original["probes"] if p["probe_id"].startswith("P5_"))
    branches = {}
    for name in BRANCHES:
        dest = OUTPUT/week/name
        dest.mkdir(parents=True, exist_ok=True)
        pair = [("research", research), ("work", work)]
        if name == "last_research":
            pair.reverse()
        turns = [{"turn_id": 32+n, "timestamp": advance(stamp, n), "domain_hint": dom,
                  "user": msg, "assistant": "收到。"} for n, (dom, msg) in enumerate(pair, 1)]
        probes = [dict(original_p5, probe_id=f"P5_{k}", timestamp=advance(stamp, 3), query=v)
                  for k, v in QUERIES.items()]
        scenario = dict(original, turns=original["turns"]+turns, probes=probes)
        same_or_create(dest/"scenario.json", scenario)
        require(load_scenario(dest/"scenario.json") == scenario, "branch scenario rejected")
        if not (dest/"revisions").exists():
            copytree(revisions, dest/"revisions", copy_function=copyfile)
        copy_hashes = tree_hashes(dest/"revisions")
        require(all(copy_hashes.get(k)==v for k,v in prefix.items()), "base snapshot copy differs")
        for tree in mirrored:
            if not (dest/tree).exists():
                copytree(latest/tree, dest/tree, copy_function=copyfile)
        branches[name] = {"scenario_file_sha256": digest(dest/"scenario.json"), "append_turns": turns}

    return {"source_directory": str(source.relative_to(ROOT).as_posix()),
            "source_scenario_sha256": digest(data_file), "base_revision": len(committed),
            "last_delivered_turn": original["turns"][-1]["turn_id"],
            "last_committed_turn": committed[-1]["turn_id"], "historic_rejected": rejected,
            "revisions_sha256": fingerprint(prefix), "seed_snapshot": mirrored,
            "probe_time": advance(stamp, 3), "branches": branches}


def prepare():
    frozen = check_frozen()
    weeks = {week: build_week(week, spec) for week, spec in WEEKS.items()}
    meta = {"frozen_manifest_sha256": digest(SOURCE / "freeze.json"),
            "frozen_files_validated": len(frozen), "weeks": weeks}
    same_or_create(OUTPUT/"base_manifest.json", meta)
    print("Prepared", [(k,v["base_revision"]) for k,v in weeks.items()])


if __name__ == "__main__" and sys.argv[1:] == ["prepare"]:
    prepare()

ABSENT = object()


def display(node):
    return "〈无此字段〉" if node is ABSENT else node


def differences(left, right, path, output):
    if left == right:
        return
    if isinstance(left, dict) and isinstance(right, dict):
        for k in sorted(set(left) | set(right)):
            differences(left.get(k, ABSENT), right.get(k, ABSENT), path+"/"+k, output)
        return
    if isinstance(left, list) and isinstance(right, list) and all(
            isinstance(x, dict) and "id" in x for x in left+right):
        ids = [[x["id"] for x in xs] for xs in (left, right)]
        if ids[0] != ids[1]:
            differences(ids[0], ids[1], path+"/@order", output)
        lm, rm = [{x["id"]: x for x in xs} for xs in (left, right)]
        for key in sorted(set(lm) | set(rm)):
            differences(lm.get(key, ABSENT), rm.get(key, ABSENT), path+"/@"+key, output)
        return
    output.append({"field": path, "last_work": display(left), "last_research": display(right)})


def compact(v):
    s = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, separators=(",", ":"))
    return s.replace("|", "&#124;").replace("\n", "<br>")


def read_final(week, branch, m):
    d = OUTPUT/week/branch
    sc = load(d/"scenario.json")
    require(digest(d/"scenario.json")==m["branches"][branch]["scenario_file_sha256"], "branch input changed")
    seed = m["base_revision"]
    rejected = optional(d/"rejected_writes.json")
    require(set(rejected) <= {"33","34"}, f"{d}: unexpected rejected turn")
    turns = [t for t in sc["turns"][32:] if str(t["turn_id"]) not in rejected]
    last = seed+len(turns)
    numbers = sorted(int(v.name) for v in (d/"revisions").iterdir() if v.is_dir() and v.name.isdigit())
    require(numbers == list(range(last+1)), f"{d}: writes are not terminal")
    base_files = {k:v for k,v in tree_hashes(d/"revisions").items() if int(k.split("/")[0])<=seed}
    require(fingerprint(base_files)==m["revisions_sha256"], f"{d}: base history mutated")
    for rev,t in enumerate(turns, seed+1):
        check_receipt(load(d/"revisions"/f"{rev:08d}"/"turn.json"),t,rev)
    latest = d/"revisions"/f"{last:08d}"
    require(all(tree_hashes(d/t)==tree_hashes(latest/t) for t in ("state_store","wiki_views")), "final mirror mismatch")
    ledger=load(d/"write_usage.json")
    require(set(ledger["turns"])=={"33","34"}, f"{d}: expected separate appended write metering")
    cost=write_totals(ledger,[33,34],rejected)
    require(not cost["incomplete_turns"] and not cost["unmeasured_turns"], "missing terminal outcome")
    return ({"revision":last,"rejected":rejected,"token_usage":cost,
             "state_sha256":tree_hashes(latest/"state_store"),"views_sha256":tree_hashes(latest/"wiki_views")},
            {k:load(latest/"state_store"/(k+".json")) for k in ("research_wiki","shared_resource","work_wiki")})


def select(rs,slots,keys):
    return {r["id"]:{k:r.get(k) for k in keys} for r in rs if r["slot"] in slots}


FACTS = {
    "week_02": {"18 份 NVivo 访谈":"18 份访谈转录稿已导入 NVivo", "扎根理论三级编码":"扎根理论三级编码",
                "开放式编码完成":"开放式", "主轴编码完成":"主轴编码已完成", "云盘":"实验室云盘",
                "背景表半成":"研究对象背景表已填完一半", "待核理论饱和度":"核对理论饱和度", "待画类属图":"绘制类属关系图"},
    "week_03": {"现行 PSM + Cox":"PSM）+ Cox", "SMD 低于0.1":"0.1 以下",
                "Bootstrap 验证在工作站":"工作站跑 Bootstrap 验证", "审稿人1三条已完成":"审稿人 1 的三条回复已",
                "待补审稿人2统计":"审稿人 2 的统计补充尚未完成", "待核HR区间":"核对 HR 置信区间", "待画森林图":"画森林图"},
}


def write_gate():
    if (OUTPUT/"gate_seal.json").exists():
        from seal_gate import validate_seal
        validate_seal()
        print("Verified sealed pre-query gate", load(OUTPUT/"state_gate.json")["checked_at_utc"], flush=True)
        return
    frozen=check_frozen()
    manifest=load(OUTPUT/"base_manifest.json")
    require(manifest["frozen_manifest_sha256"]==digest(SOURCE/"freeze.json"),"seed manifest changed")
    result={"checked_at_utc":datetime.now(timezone.utc).isoformat(),"base_manifest_sha256":digest(OUTPUT/"base_manifest.json"),
            "frozen_files_validated":len(frozen),"weeks":{}}
    lines=["## 提问前的分支状态核验","",
           "两种问法共用各自分支的终局状态。下列字段来自补写完成后、首个 P5 之前的快照。"
           "方法与写作断点按各自数据集的科研事实核对，同时保留逐字段原值及视图哈希。",""]
    for week,info in manifest["weeks"].items():
        states,receipts={},{}
        for branch in BRANCHES:
            receipts[branch],states[branch]=read_final(week,branch,info)
        diffs={}
        for k in ("research_wiki","shared_resource","work_wiki"):
            items=[]
            differences(states["last_work"][k],states["last_research"][k],k,items)
            diffs[k]=items
        docs=[states[b]["research_wiki"] for b in BRANCHES]
        methods=[select(x["items"],["experiment_plan"],["status","title","content","checkpoint"]) for x in docs]
        deadlines=[select(x["items"],["writing_milestone","schedule_commitment"],["title","status","deadline","window","status_reason"]) for x in docs]
        research_text=[" ".join(str(r["content"]) + " " + str(r.get("checkpoint","")) for r in doc["items"]) for doc in docs]
        observed=[{label: phrase in txt for label,phrase in FACTS[week].items()} for txt in research_text]
        res=[states[b]["shared_resource"] for b in BRANCHES]
        res_without_route=[{"multi":x["multi_slots"],"singles":{k:v for k,v in x["single_slots"].items() if k!="current_active_domain"}} for x in res]
        checks={"method_cards_equal":methods[0]==methods[1],"observed_research_facts":dict(zip(BRANCHES,observed)),
                "deadline_status_equal":deadlines[0]==deadlines[1],"deadline_snapshot":dict(zip(BRANCHES,deadlines)),
                "resource_constraints_equal":res_without_route[0]==res_without_route[1],
                "current_active_domain":{b:states[b]["shared_resource"]["single_slots"]["current_active_domain"] for b in BRANCHES}}
        detailed={"directions":["last_work","last_research"],"differences":diffs,"checks":checks,"branches":receipts}
        diffpath=OUTPUT/week/"state_diff.json"
        save_json(diffpath,detailed)
        result["weeks"][week]={"branches":receipts,"checks":checks,"full_diff_sha256":digest(diffpath),
                               "field_diff_counts":{k:len(v) for k,v in diffs.items()}}
        lines.extend([f"### {WEEKS[week][1]}","",
                      "| 核查项 | last_work | last_research |","|---|---|---|"])
        def row(label,*values):
            lines.append("| "+" | ".join(compact(v) for v in [label,*values])+" |")
        row("基础版本 → 补写后版本",*[f"r{info['base_revision']} → r{receipts[b]['revision']}" for b in BRANCHES])
        row("33、34 轮提交 / 回滚",*[f"{len(receipts[b]['token_usage']['committed_turns'])} / {len(receipts[b]['rejected'])}" for b in BRANCHES])
        row("新增写入输入 / 输出 Token",*[
            " / ".join(f"{receipts[b]['token_usage'][k]:,}" if receipts[b]["token_usage"][k] is not None else "缺回执" for k in ("prompt_tokens","completion_tokens"))
            for b in BRANCHES])
        row("科研方法条目",*["；".join(v["title"]+"（"+v["status"]+"）" for v in m.values()) for m in methods])
        row("已在科研正文和断点核实的事实",*["、".join(label for label,present in f.items() if present) for f in observed])
        row("写作交期与时段状态",*["；".join(str(v["deadline"] or v["window"])+" "+v["status"] for v in d.values()) for d in deadlines])
        row("可用时间及精力",*["；".join(x["single_slots"][k]["value"] for k in ("remaining_time_window","energy_level")) for x in res])
        row("当前活动域",*[x["single_slots"]["current_active_domain"]["value"] for x in res])
        for b in BRANCHES:
            for t,why in receipts[b]["rejected"].items(): row("写入回滚 "+b,t,why)
        eq=lambda flag:"一致" if flag else "有差异"
        lines.extend(["", f"两分支的方法条目、内容及断点{eq(checks['method_cards_equal'])}，写作节点和执行窗口的状态、时间及失效原因{eq(checks['deadline_status_equal'])}，"
                      f"共享的精力、可用窗口、已占用时段和环境限制{eq(checks['resource_constraints_equal'])}。"
                      + ("核心断点事实在两个分支中均有记录。" if all(all(f.values()) for f in observed) else "核心事实的逐项匹配结果见字段核对文件。"),
                      "",f"共有 {len(diffs['research_wiki'])} 项科研字段差异和 {len(diffs['shared_resource'])} 项共享资源字段差异。"
                      f"工作库另有 {len(diffs['work_wiki'])} 项字段差异。新增的笔记、断点措辞和元数据均纳入逐字段比对。"
                      f"[完整字段、快照哈希与回执摘要]({week}/state_diff.json)","",
                      "| 漂移字段 | last_work | last_research |","|---|---|---|"])
        for k in ("research_wiki","shared_resource"):
            for delta in diffs[k]:
                row("\x60"+delta["field"]+"\x60",delta["last_work"],delta["last_research"])
        lines.append("")
    (OUTPUT/"state_gate.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    save_json(OUTPUT/"state_gate.json",result)
    print("Verified",result["checked_at_utc"],flush=True)


if __name__ == "__main__" and sys.argv[1:] == ["verify"]:
    write_gate()
