"""Blindly grade sealed outputs with the unchanged published Dev instruments."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
STAGE1 = HERE.parent / "heldout_stage1"
sys.path.insert(0, str(STAGE1))
from run_dev import common, digest, provider, quality, read, save, scorer, transport, api_call
from verify_protocol import verify

ROOT = HERE / "eval"
CORPUS = HERE / "corpus"
PROTOCOL = verify()
MODELS = tuple(PROTOCOL["model_registry"]["generator_ids"])
CONDITIONS = tuple(PROTOCOL["comparison_matrix"]["conditions"])


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def artifacts():
    files = [Path(__file__), HERE / "packet.py", HERE / "review.html", HERE / "statistics_heldout.py"]
    return {f.name: sha(f) for f in files}


def source_for(model, arm):
    return HERE / "runs" / model / arm / "answers.json"


def out_for(model, arm):
    return ROOT / f"m{MODELS.index(model)}c{CONDITIONS.index(arm)}"


def pooled_call(family, key, data):
    endpoint = provider.ENDPOINTS[family][2]
    rid = digest([endpoint, data])
    dest = ROOT / "pool" / rid[:2] / (rid+".json")
    with transport.cache_lock(dest.with_suffix(".lock")):
        if dest.is_file():
            old = read(dest)
            assert old["endpoint"]==endpoint and old["request"]==data
            return {**old["response"],"cache_source":rid}
        rec = api_call(family,key,data)
        if rec["status"] in ("ok","incomplete"):
            save(dest, {"endpoint":endpoint, "request":data, "response":rec})
        return rec


def grade(refs, subjects, answers, out, key, workers):
    cells = []
    for s in refs:
        for variant,r in s["versions"].items():
            cid = s["id"]+"_"+variant
            for person, text in answers[cid]["messages"].items():
                if text is not None:
                    cells.append({"story":s["id"],"version":cid,"person":person,"text":text,
                                  "role":"lead" if person==r["assignee"] else "ordinary"})
    with (patch.object(quality,"HERE",out), patch.object(quality,"cells_by_arm",lambda _:cells),
          patch.object(quality,"references",lambda:{sid:{"subject":v} for sid,v in subjects.items()})):
        quality.measure(key,workers,("external",))
    labels=read(out/"quality/external/labels.json")
    reviews={}
    for c in cells:
        v=labels.get(c["version"]+"/"+c["role"])
        if v is not None:
            reviews.setdefault(c["version"],{})[c["person"]]={**v,"text_sha256":digest(c["text"])}
    save(out/"reviews.json",reviews)
    return scorer.run(refs,answers,reviews,out/"scoring",key,workers)


def smoke():
    dev=STAGE1/"dev_run"
    method=dev/"full_history"
    old=read(method/"scoring/scores.json")
    receipts={f.stem:read(f)["attempts"][-1] for f in method.rglob("receipts/*/*.json")}
    def replay(family,key,data):
        return receipts[digest(data)]
    with TemporaryDirectory() as tmp, patch.object(transport,"call",replay):
        result=grade(read(dev/"scoring_only/reference.json"),read(dev/"scoring_only/agenda.json"),
                     read(method/"answers.json"), Path(tmp), "", 4)
        assert old==result
    print("Exact reproduction of 8 original unamended Dev scores with archived model receipts.",flush=True)


def grade_arm(model,arm,key,workers):
    target=out_for(model,arm)
    answers=source_for(model,arm)
    refpath=CORPUS/"sealed_reference.json"
    pubpath=CORPUS/"public_inputs.json"
    identity={"model":model,"condition":arm,"reference_file_sha256":sha(refpath),
              "public_file_sha256":sha(pubpath),"answer_file_sha256":sha(answers),"instrument":artifacts()}
    save(target/"source.json",identity)
    if (target/"finished.json").is_file():
        done=read(target/"finished.json")
        assert sha(target/"scoring/scores.json")==done["score_file_sha256"] and done["source"]==identity
        return
    refs=read(refpath)
    pub=read(pubpath)
    subjects={}
    for s in refs:
        topics={pub[s["id"]+"_"+v]["topic"] for v in s["versions"]}
        assert len(topics)==1
        subjects[s["id"]]=topics.pop()
    data=read(answers)
    assert len(refs)==48 and len(data)==192
    with patch.object(transport,"call",pooled_call):
        scores=grade(refs,subjects,data,target,key,workers)
    save(target/"finished.json",{"source":identity,"score_file_sha256":sha(target/"scoring/scores.json"),
                "strict":scores["version_counts"],"strict_stories":scores["story_counts"]})
    print(model,arm,scores["version_counts"],scores["story_counts"],flush=True)


def watch(workers):
    from packet import select_packet, render
    from statistics_heldout import summarize
    check_lock()
    key=provider.credential("qwen")
    while not (CORPUS/"corpus.lock.json").is_file():
        time.sleep(5)
    from packet import checked_corpus
    checked_corpus()
    select_packet()
    combos=[(m,a) for m in MODELS for a in CONDITIONS]
    done=set()
    with transport.cache_lock(ROOT/"watch.lock"):
        while len(done)<len(combos):
            progress=False
            for model,arm in combos:
                if (model,arm) not in done and source_for(model,arm).is_file():
                    grade_arm(model,arm,key,workers)
                    done.add((model,arm))
                    progress=True
            if len(done)<len(combos) and not progress:
                time.sleep(5)
        render()
        summarize()


def check_lock():
    if artifacts()!=read(HERE/"scoring_lock.json"):
        raise ValueError("Held-out scoring orchestration differs from its pre-run lock")


if __name__=="__main__":
    arg=argparse.ArgumentParser(description=__doc__)
    arg.add_argument("stage",choices=("smoke","lock","watch","select","report"))
    arg.add_argument("--workers",type=int,default=16,choices=range(1,65))
    args=arg.parse_args()
    if args.stage=="smoke":
        smoke()
    elif args.stage=="lock":
        smoke()
        save(HERE/"scoring_lock.json",artifacts())
    elif args.stage=="watch":
        watch(args.workers)
    else:
        check_lock()
        from packet import select_packet, render
        select_packet()
        if args.stage=="report":
            from statistics_heldout import summarize
            render()
            summarize()
