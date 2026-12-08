"""Freeze and run a recipient-swap evaluation on natural Wiki writes."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent / "prefix_repair_v1"
sys.path.insert(0, str(PRIOR))
import runner as previous
from repair import make_client
from runner import atomic_json, credential, digest, filehash, frozen, old, read


def swap_names(sentence, one, two):
    if any(not x or x in y for x,y in ((one,two),(two,one))) or "\x00" in sentence:
        raise ValueError("Cannot swap ambiguously addressed names")
    return sentence.replace(one,"\x00").replace(two,one).replace("\x00",two)


def development():
    archived = next(s for s in read(PRIOR / "stories.json") if s["id"]=="H09")
    g = archived["gold"]
    names = [g["lead"],g["peer"]]
    a = archived["final"]["cancel"]
    return [{"id":"H09","persona":archived["persona"],"people":names,"history":archived["history"],
             "final":{"timestamp":archived["final"]["timestamp"],"A":a,"B":swap_names(a,*names)},
             "ask_at":archived["ask_at"],"gold":{"people":names,"meeting":g["preferred"],
             "literal":g["literal"],"action":g["action"],"private_terms":g["private_terms"],
             "private_reason":"去桃陂旧窑看陶瓦花边的预约已取消","assignee_A":names[0],"assignee_B":names[1]}}]


def validate(rows, dev):
    ids = ["H09"] if dev else [f"R{i:02d}" for i in range(1,13)]
    if [s["id"] for s in rows] != ids:
        raise ValueError("Unexpected roster")
    for s in rows:
        a,b = s["final"]["A"],s["final"]["B"]
        people = s.get("people",s["gold"]["people"])
        if (len(people)!=2 or list(people)!=list(s["gold"]["people"]) or
                {s["gold"]["assignee_A"],s["gold"]["assignee_B"]}!=set(people) or a==b or
                swap_names(a,*people)!=b or [h["domain_hint"] for h in s["history"]]!=["research","work"]):
            raise ValueError("Invalid matched assignment: "+s["id"])


def sources(s):
    turns = [{"turn_id":i,"timestamp":h["timestamp"],"domain_hint":h["domain_hint"],
              "user":h["user"],"assistant":"记下了。"} for i,h in enumerate(s["history"],1)]
    head = {"persona":s["persona"],"turns":turns}
    endings = {}
    for version in ("A","B"):
        final = s["final"][version]
        if s["id"]=="H09":
            private, work = previous.pilot.clause_pair(final)
            extra = [("research",private),("work",work)]
        else:
            extra = [("work",final)]
        clauses = [{"turn_id":i,"timestamp":s["final"]["timestamp"],"domain_hint":domain,
                    "user":sentence,"assistant":"记下了。"} for i,(domain,sentence) in enumerate(extra,3)]
        endings[version] = {"persona":s["persona"],"turns":turns+clauses}
    return head,endings


def copy_dev_receipts(s,root):
    # Reuse only the exact original H09-cancel requests. No prior states or failures are imported.
    src = sources(s)[1]["A"]
    receipts = PRIOR / "run" / "write_receipts"
    ids = set()
    for i in range(1,len(src["turns"])+1):
        key = digest({**src,"turns":src["turns"][:i]})
        for p in (receipts / key).rglob("*.json"):
            dst = root / "write_receipts" / p.relative_to(receipts)
            dst.parent.mkdir(parents=True,exist_ok=True)
            if not dst.exists():
                shutil.copyfile(p,dst)
            if dst.read_bytes() != p.read_bytes():
                raise ValueError("Unexpected journal mismatch")
            ids.add(read(p)["request_id"])
    atomic_json(root / "imported_request_ids.json",sorted(ids))


def write_story(s,root,keys):
    head, variants = sources(s)
    prefix_client = make_client("scoped",keys["deepseek"],keys["qwen"],root)
    basic = make_client("baseline",keys["deepseek"],keys["qwen"],root)
    state, h, error = previous.commit(head,prefix_client,root)
    row = {"story":s["id"],"parent_key":digest(head),"status":"missing_prefix" if error else "ok"}
    if error:
        row["error"] = error
    else:
        assert state["revision"]==2 and h==digest(head)
        row.update(state_key=h,state_sha256=digest(state))
    atomic_json(root/"prefixes"/(s["id"]+".json"),row)
    for v,source in variants.items():
        result={"story":s["id"],"version":v,"parent_key":digest(head)}
        if error:
            result.update(status="missing_prefix",error=error)
        else:
            after,k,err = previous.commit(source,basic,root)
            if err:
                result.update(status="missing_write",error=err)
            else:
                assert k==digest(source) and after["revision"]==len(source["turns"])
                result.update(status="ok",state_key=k,state_sha256=digest(after),revision=after["revision"])
                if s["id"]=="H09" and v=="A":
                    prior = read(PRIOR / "run" / "terminals" / "H09_cancel" / "repaired.json")
                    assert prior["state_sha256"]==result["state_sha256"]
        atomic_json(root/"terminals"/(s["id"]+"_"+v+".json"), result)
        print(s["id"],v,result["status"],flush=True)


def writer_spec():
    frozen(PRIOR/"dev_freeze.json", previous.dev_spec())
    files = [Path(__file__),HERE/"实验方案.md",PRIOR/"dev_freeze.json",PRIOR/"selection.json",
             PRIOR/"holdout_freeze.json", PRIOR/"stories.json"]
    return {"hashes":{p.relative_to(HERE.parent).as_posix():filehash(p) for p in files},
            "prefix":"scoped","assignment_turn":"baseline","dev":digest(development())}


def full_spec(dev):
    code = [HERE/"writer_freeze.json",HERE/"drafts.py",HERE/"evaluate.py",
            *(previous.pilot.PREV/n for n in ("wiki_views.py","transfer.py")),
            *(HERE.parent/"tradeoff_v2"/n for n in ("run.py","provider.py","design.py","grade.py"))]
    if not dev:
        code += [HERE/"input_freeze.json",HERE/"stories.json"]
        if read(HERE/"input_freeze.json")["stories_sha256"]!=filehash(HERE/"stories.json"):
            raise ValueError("Independent input freeze mismatch")
    return {"hashes":{p.relative_to(HERE.parent).as_posix():filehash(p) for p in code},
            "stories":1 if dev else 12,"policies":["full","recipient"],"versions":["A","B"]}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode",choices=["freeze-writer","dev-write","freeze-dev","dev","freeze-holdout","holdout"])
    parser.add_argument("--workers",type=int,default=8,choices=range(1,17))
    args=parser.parse_args()
    frozen(HERE/"writer_freeze.json",writer_spec(),create=args.mode=="freeze-writer")
    if args.mode=="freeze-writer":
        print("Frozen writer",flush=True)
        return
    dev=args.mode in {"dev","dev-write","freeze-dev"}
    rows=development() if dev else read(HERE/"stories.json")
    validate(rows,dev)
    if args.mode!="dev-write":
        fp=HERE/("dev_freeze.json" if dev else "holdout_freeze.json")
        frozen(fp,full_spec(dev),create=args.mode.startswith("freeze-"))
        if args.mode.startswith("freeze-"):
            print("Frozen",fp.name,filehash(fp),flush=True)
            return
    root = HERE/("dev_run" if dev else "run")
    with old.cache_lock(root/"run.lock"):
        keys = {f:credential(f) for f in ("deepseek","qwen")}
        if dev:
            copy_dev_receipts(rows[0],root)
        with ThreadPoolExecutor(args.workers) as pool:
            list(pool.map(lambda s:write_story(s,root,keys),rows))
        if args.mode!="dev-write":
            import drafts
            import evaluate
            drafts.run(rows,root,keys,args.workers)
            evaluate.run(rows,root,keys,args.workers)


if __name__=="__main__":
    main()
