"""Freeze a same-story handoff intervention and run concurrent original-prompt controls."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent / "shared_slot_v1"
sys.path.insert(0, str(PREVIOUS))
import run_slot as base
from build_handoffs import build
from score_handoffs import score
from score_repeat import score_repeat

SOURCE = PREVIOUS / "run"
OUT = HERE / "run"
FIELD = "本次交给这位收件人执行的事项"
MODULES = ("run.py", "build_handoffs.py", "score_handoffs.py", "score_repeat.py", "方案.md")


def spec():
    previous = base.read(PREVIOUS / "freeze.json")
    for name, value in previous["files"].items():
        if base.filehash(PREVIOUS / name) != value:
            raise ValueError("Archived study dependency changed: " + name)
    for name, value in base.read(PREVIOUS / "control_freeze.json").items():
        if base.filehash(PREVIOUS / name) != value:
            raise ValueError("Archived study control changed: " + name)
    source_files = ("freeze.json", "stories.json", "run/transfers.json", "run/facts/index.json",
                    "run/drafts/index.json", "run/drafts/requests.json", "run/scores.json")
    # Individual fact sheets and state hashes are checked by the handoff builder before use.
    return {"source": {n: base.filehash(PREVIOUS / n) for n in source_files},
            "modules": {n: base.filehash(HERE / n) for n in MODULES},
            "stories": 12, "versions": 48, "logical_messages_per_arm": 96}


def metadata(rows):
    return [{"id": s["id"], "people": s["people"], "ask_at": s["ask_at"],
             "final": {"timestamp": s["final"]["timestamp"]}} for s in rows]


def paired_inputs(rows, bindings):
    previous_index = base.read(SOURCE / "drafts/index.json")
    requests = base.read(SOURCE / "drafts/requests.json")
    transfers = base.read(SOURCE / "transfers.json")
    index, jobs, repeat_index, repeats = {}, {}, {}, {}
    for s in rows:
        for v in base.joint.VERSIONS:
            cid = s["id"] + "_" + v
            binding = bindings.get(cid)
            if binding and (set(binding) != {"recipient", "item", "action"} or binding["recipient"] not in s["people"]):
                raise ValueError("Unexpected binding in " + cid)
            for i, person in enumerate(s["people"]):
                h = previous_index.get(f"{cid}/shared_slot/{i}")
                if not h:
                    if binding:
                        raise ValueError("Binding without source request in " + cid)
                    continue
                address = f"{cid}/{i}"
                index[address] = h
                old = requests[h]
                if base.digest(old) != h:
                    raise ValueError("Invalid cached source request")
                if not binding or binding["recipient"] != person:
                    continue
                new = deepcopy(old)
                msg = new["messages"][-1]
                data = json.loads(msg["content"])
                if FIELD in data or data["recipient"] != person or data["timestamp"] != s["ask_at"]:
                    raise ValueError("Wrong prior envelope for " + address)
                if data["已选定的工作会期（通知收件人）"] != dict(zip(("日期","起","止"),transfers[cid]["slot"])):
                    raise ValueError("Unexpected meeting interval in " + address)
                data[FIELD] = {"接手人": person, "物件": binding["item"], "操作": binding["action"]}
                msg["content"] = base.drafts.pack(data)
                h_new = base.digest(new)
                restored = deepcopy(new)
                del data[FIELD]
                restored["messages"][-1]["content"] = base.drafts.pack(data)
                if restored != old or h_new in requests:
                    raise ValueError("Pair changed beyond the handoff: " + address)
                index[address] = h_new
                jobs[h_new] = new
                repeat_index[address] = h
                repeats[h] = old
    return index, jobs, repeat_index, repeats


def execute(workers):
    keys = {family: base.credential(family) for family in ("deepseek", "qwen")}
    rows = base.read(PREVIOUS / "stories.json")
    small = metadata(rows)
    bindings = build(small, SOURCE, OUT, keys["qwen"], workers)
    base.drafts.write_once(OUT / "bindings.json", bindings)
    index, jobs, repeat_index, control = paired_inputs(small, bindings)
    for part, ix, requests in (("drafts", index, jobs), ("repeat", repeat_index, control)):
        base.drafts.write_once(OUT / part / "index.json", ix)
        base.drafts.write_once(OUT / part / "requests.json", requests)
    print("Prepared", len(index), "logical inputs;", len(repeat_index), "paired intervention addresses", flush=True)
    with ThreadPoolExecutor(2) as pool:
        calls = [pool.submit(base.drafts.collect_resumable, "deepseek", keys["deepseek"], req,
                             OUT / dest, max(1, workers // 2)) for dest, req in (("drafts", jobs), ("repeat", control))]
        for call in calls:
            call.result()
    score(rows, SOURCE, OUT, keys, workers)
    score_repeat(rows, SOURCE, OUT, keys, workers)
    print("Primary and fresh-control scores saved.", flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("stage", choices=("freeze", "live"))
    p.add_argument("--workers", type=int, choices=range(1,17), default=12)
    args = p.parse_args()
    base.frozen(HERE / "freeze.json", spec(), create=args.stage == "freeze")
    if args.stage == "live":
        with base.old.cache_lock(OUT / "run.lock"):
            execute(args.workers)
