"""Diagnostic: give the actual assignee an independently verified annotated handoff."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import importlib.util
from pathlib import Path
import re


HERE = Path(__file__).resolve().parent
# An upstream archived module is also called run. Load this experiment by a unique name.
spec = importlib.util.spec_from_file_location("handoff_binding_run", HERE / "run.py")
study = importlib.util.module_from_spec(spec)
spec.loader.exec_module(study)
base = study.base
OUT = HERE / "known"


def verified_binding(s, allocation):
    gold = s["gold"]
    recipient = gold["assignee_" + allocation]
    assignment = s["final"][allocation]
    first_clause = re.split("[，,。；]",assignment,1)[0]
    if recipient not in first_clause or any(p in first_clause for p in s["people"] if p != recipient):
        raise ValueError("Check attribution of final assignment: " + s["id"] + allocation)
    matches = []
    for turn in s["history"]:
        if turn["domain_hint"] != "work":
            continue
        for sentence in re.findall(r"[^。！？；]+[。！？；]?",turn["user"]):
            if gold["literal"] in sentence and gold["action"] in sentence:
                matches.append((turn["timestamp"],sentence))
    if len(matches) != 1:
        raise ValueError("Source wording for item and action requires review: " + s["id"])
    return ({"recipient":recipient,"item":gold["literal"],"action":gold["action"]},
            {"work_at":matches[0][0],"work_quote":matches[0][1],"final_at":s["final"]["timestamp"],
             "assignment_quote":assignment,"item_check":"verbatim","action_check":"verbatim"})


def prepare(create=True):
    rows = base.read(study.PREVIOUS / "stories.json")
    index = base.read(study.SOURCE / "drafts/index.json")
    source_scores = base.read(study.SOURCE / "scores.json")
    actual = {(c["version"], c["person"]):c for c in source_scores["cells"] if c["policy"]=="shared_slot"}
    bindings, evidence, excluded, receipt_hashes = {}, {}, {}, {}
    for s in rows:
        for version in base.joint.VERSIONS:
            cid=s["id"]+"_"+version
            ready=[]
            for i,p in enumerate(s["people"]):
                request=index.get(f"{cid}/shared_slot/{i}")
                c=actual[cid,p]
                if not request:
                    ready.append(False)
                    continue
                reply=base.drafts.get_receipt(study.SOURCE/"drafts",request)
                text=reply.get("content")
                if reply.get("status")!="ok" or not isinstance(text,str) or not text.strip():
                    raise ValueError("Archived input lacks a usable draft: "+cid)
                if c.get("request")!=request or c.get("text")!=text:
                    raise ValueError("Archived request/score mismatch: "+cid)
                receipt_hashes[request]=base.digest(reply)
                ready.append(True)
            if not any(ready):
                excluded[cid]="no_source_draft_inputs"
                continue
            if not all(ready):
                raise ValueError("Partial recipient pair in "+cid)
            binding,proof=verified_binding(s,version.split("_")[1])
            bindings[cid]=binding
            evidence[cid]=proof
    ix,jobs,ri,repeat=study.paired_inputs(study.metadata(rows),bindings)
    if len(bindings)!=len(ri) or any(address.rsplit("/",1)[0] not in bindings for address in ri):
        raise ValueError("Expected one changed recipient per eligible version")
    total=len(rows)*len(base.joint.VERSIONS)
    if (total,len(bindings),len(excluded),len(ix),len(ri)) != (48,32,16,64,32):
        raise ValueError("Eligibility no longer matches the prespecified source cohort")
    inputs={"bindings.json":bindings,"evidence.json":evidence,"drafts/index.json":ix,
            "drafts/requests.json":jobs,"repeat/index.json":ri,"repeat/requests.json":repeat}
    manifest={"purpose":"已知正确且有工作原话依据的交接内容对照；输入来自金标，评估拟稿执行。",
              "schema":{"source":"gold.assignee_A/B, literal, action","field":study.FIELD,
                        "values":["接手人","物件","操作"],"write_target":"actual assignee only"},
              "analysis":{"primary":"同期原提示与已知交接提示共同可判的接手人中，物件和动作均充分。",
                          "full_cohort":"48个版本及12个故事；未能写入者保留缺失。",
                          "reuse":"未改输入的普通同事沿用主试草稿；本轮两种接手人写法同期重新生成一次。"},
              "eligible_versions":sorted(bindings),"excluded_versions":excluded,
              "source_stories":len(rows),"source_versions":total,"eligible_stories":len({k.split("_")[0] for k in bindings}),
              "logical_messages_per_arm":len(ix),"logical_new_recipients_per_arm":len(ri),
              "distinct_new_requests":{"bound":len(jobs),"repeat":len(repeat)},"archive":study.spec(),
              "source_receipt_digests":receipt_hashes,"script_sha256":base.filehash(Path(__file__)),
              "input_digests":{k:base.digest(v) for k,v in inputs.items()}}
    for name,value in inputs.items():
        base.frozen(OUT/name,value,create=create)
    base.frozen(OUT/"freeze.json",manifest,create=create)
    return rows,jobs,repeat


def live(workers=12):
    rows,jobs,repeat=prepare(create=False)
    keys={name:base.credential(name) for name in ("deepseek","qwen")}
    with ThreadPoolExecutor(2) as pool:
        calls=[pool.submit(base.drafts.collect_resumable,"deepseek",keys["deepseek"],payload,
                           OUT/folder,max(1,workers//2))
               for payload,folder in ((jobs,"drafts"),(repeat,"repeat"))]
        for call in calls:
            call.result()
    study.score(rows,study.SOURCE,OUT,keys,workers)
    study.score_repeat(rows,study.SOURCE,OUT,keys,workers)
    # Label this derived report explicitly; the scoring function is shared with the Wiki arm.
    path=OUT/"结果.md"
    lines=path.read_text(encoding="utf-8").splitlines()
    lines[:3]=["# 已知正确交接信息下的拟稿诊断","",
               "题目直接给出经原话核实的实际接手人、物件和操作。12 个故事的 48 个版本中，32 个有原草稿的版本向接手人加入该字段，另 16 个保留缺失。普通同事草稿沿用原回执。此表比较存档原草稿与绑定草稿，同期生成对照见下方链接。"]
    lines.extend(["","[同期原提示和绑定提示的接手人比较](repeat/结果.md)",""])
    path.write_text("\n".join(lines),encoding="utf-8")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage",choices=("prepare","live"))
    parser.add_argument("--workers",type=int,choices=range(1,17),default=12)
    args=parser.parse_args()
    if args.stage=="prepare":
        rows,jobs,repeat=prepare()
        print(f"Frozen {len(rows)} stories; bound requests {len(jobs)}, repeat requests {len(repeat)}.",flush=True)
    else:
        with base.old.cache_lock(OUT/"run.lock"):
            live(args.workers)
