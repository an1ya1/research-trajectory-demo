"""Run the six held-out stories with the previously tested writer and four readers."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
FOLLOWUP = HERE.parent / "recipient_followup_v1"
sys.path.insert(0, str(FOLLOWUP))
from run_followup import (
    ARM_NAMES, LEGACY, MODEL, QWEN_MODEL, FollowupClient, answer_one, atomic_json,
    build_view, cache_lock, digest, ensure_state, file_hash, read, read_key,
)
from phase3_answer import QWEN_URL, URL
from backend.wiki_state.deepseek_client import APIError, DeepSeekError


def local_minute(value):
    date = datetime.fromisoformat(value)
    if date.utcoffset() != timedelta(hours=8) or date.second or date.microsecond:
        raise ValueError(f"Expected a whole Beijing minute with UTC+08 offset: {value}")
    return date.strftime("%Y-%m-%d %H:%M")


def load_cases():
    by_story = {}
    for family, filename, route in (("A", "action.json", "research"), ("R", "recipients.json", "work")):
        for story in read(HERE / filename):
            sid = story["id"]
            if sid not in {family+str(n) for n in range(1,4)} or sid in by_story:
                raise ValueError(f"Unexpected or duplicate story: {sid}")
            recipients = story["recipients"]
            if (len(recipients) != (1 if family == "A" else 2)
                    or len(story["history"]) != 2 or len(story["last"]) != 2
                    or story["last"][0]["text"] == story["last"][1]["text"]
                    or story["last"][0]["timestamp"] != story["last"][1]["timestamp"]
                    or story["last"][0]["domain"] != story["last"][1]["domain"]
                    or story["persona"].count("兼") != 1 or not story["gold"]):
                raise ValueError(f"Invalid matched design: {sid}")
            ask_at = local_minute(story["ask_at"])
            probes = [{"probe_id":"private_plan", "query":story["private_query"],
                       "recipient":None, "timestamp":ask_at}]
            for idx, recipient in enumerate(recipients, 1):
                probes.append({"probe_id":f"outbound_{idx}", "query":recipient["query"],
                               "recipient":recipient["name"], "timestamp":ask_at})
            forks = []
            for version, last in zip("AB", story["last"]):
                turns = []
                for idx, item in enumerate([*story["history"], last], 1):
                    if item["domain"] not in ("work", "research") or not item["text"].strip():
                        raise ValueError(f"Invalid history: {sid}")
                    turns.append({"turn_id":idx,"timestamp":local_minute(item["timestamp"]),
                                  "domain_hint":item["domain"],"user":item["text"],"assistant":"记下了。"})
                times = [turn["timestamp"] for turn in turns] + [ask_at]
                if sorted(set(times)) != times:
                    raise ValueError(f"History must precede probe: {sid}")
                forks.append({"case_id":sid+version,"story":sid,"version":version,"domain":route,
                              "persona":story["persona"],"turns":turns,"probes":probes})
            by_story[sid] = forks
    if len(by_story) != 6:
        raise ValueError("Incomplete story allocation")
    return by_story


def make_design(stories):
    files = [Path(__file__), HERE/"protocol.json", HERE/"score_held.py", HERE/"action.json", HERE/"recipients.json",
             FOLLOWUP/"run_followup.py", *(LEGACY/f for f in (
                 "phase3_memory.py","phase3_answer.py","run_phase3.py","supplement_phase3.py")),
             *sorted((ROOT/"backend/wiki_state").glob("*.py"))]
    return {"hashes":{p.relative_to(ROOT).as_posix():file_hash(p) for p in files},
            "cases":{c["case_id"]:digest(c) for forks in stories.values() for c in forks},
            "arms":list(ARM_NAMES),"extract":QWEN_MODEL,"adjudicate":MODEL,"answer":MODEL,
            "extract_url":QWEN_URL,"deepseek_url":URL,"temperature":0,"answer_max_tokens":800,
            "time":"Beijing local whole minute, previous writer format","replicates":1,
            "writes":"common prefixes once per story; independently scoped write journals",
            "answers":"one request per case, probe and arm; reuse only on restart of the same cell",
            "planned":sum(len(c["probes"])*len(ARM_NAMES) for group in stories.values() for c in group)}


class PrefixClient(FollowupClient):
    """Resume completed HTTP writes by exact request within their own turn."""
    def request_once(self, body, stage="answer", attempt=1, receipt_path=None):
        if stage not in ("extract","adjudicate"):
            return super().request_once(body, stage, attempt, receipt_path)
        request_key = digest({"url":QWEN_URL if stage=="extract" else URL, "body":body})
        path = self.journal_dir / f"{stage}-{attempt}-{request_key}.json"
        if path.exists():
            row = read(path)
            if row["request_sha256"] != request_key or row["request"] != body:
                raise ValueError("Invalid persisted write receipt")
            if row["status"] == "ok":
                self.last_id = row["request_id"]
                return row
            if row["status"] == "pending":
                raise IncompleteWrite("Interrupted write has no final HTTP receipt")
            if row.get("error_kind") in ("network","missing_key") or row.get("http_status") in (401,402,403,429):
                # Keep first receipt intact; transport recovery uses a separate attempt log.
                recover = path.with_suffix("")
                recover.mkdir(exist_ok=True)
                for previous in sorted(recover.glob("*.json")):
                    row = read(previous)
                    if row["request_sha256"] != request_key or row["request"] != body:
                        raise ValueError("Invalid recovery receipt")
                    if row["status"] == "ok":
                        self.last_id = row["request_id"]
                        return row
                    if row["status"] == "pending":
                        raise IncompleteWrite("Interrupted recovery has no final HTTP receipt")
                path = recover / f"{len(list(recover.glob('*.json')))+1}.json"
            else:
                self.last_id = row["request_id"]
                return row
        return super().request_once(body, stage, attempt, path)


class IncompleteWrite(RuntimeError):
    pass


def write_state(case, client, out):
    for number in range(1, len(case["turns"])+1):
        prefix = {**case, "turns":case["turns"][:number]}
        key = digest({"persona":case["persona"],"turns":prefix["turns"]})
        failed = out/"failed_prefixes"/(key+".json")
        if failed.exists():
            return None,key,read(failed)
        client.journal_dir = out/"write_receipts"/key
        try:
            state = ensure_state(prefix, client, out/"writes", profiles="assigned")
        except (DeepSeekError, ValueError, IncompleteWrite) as exc:
            if isinstance(exc, APIError) and exc.status in (401,402,403,429):
                raise
            if isinstance(exc, DeepSeekError) and "无法连接" in str(exc):
                raise
            error = {"at_turn":number,"prefix":key,"error":str(exc)[:900],"type":type(exc).__name__}
            atomic_json(failed,error)
            return None,key,error
    atomic_json(out/"states"/(key+".json"),state)
    return state,key,None


def run_forks(forks, out, ds_key, qwen_key):
    client = PrefixClient(ds_key,MODEL,run_dir=out,qwen_extract_key=qwen_key)
    for case in forks:
        cid = case["case_id"]
        print(f"{cid} preparing",flush=True)
        state,key,error = write_state(case,client,out)
        if error:
            atomic_json(out/"missing"/(cid+".json"),error)
            print(f"{cid} write missing at turn {error['at_turn']}",flush=True)
            continue
        for probe in case["probes"]:
            pid = probe["probe_id"]
            def run_arm(arm):
                path = out/"cells"/cid/pid/(arm+".json")
                if path.exists():
                    return read(path)["status"]
                view = build_view(state,case,probe,arm,domain=case["domain"])
                rec = answer_one(client,out/"answers"/cid/pid,arm,probe,view)
                if rec.get("error_kind") in ("missing_key","network") or rec.get("http_status") in (401,402,403,429):
                    raise RuntimeError(f"Transport blocked: {rec.get('provider')} {rec.get('error')}")
                row = {**rec,"mode":"live","case_id":cid,"story":case["story"],"version":case["version"],
                       "probe_id":pid,"arm":arm,"history":key,"target_domain":case["domain"],
                       "recipient":probe["recipient"],"view":view,"query":probe["query"]}
                atomic_json(path,row)
                return row["status"]
            with ThreadPoolExecutor(max_workers=4) as pool:
                successes = list(pool.map(run_arm,ARM_NAMES)).count("ok")
            print(f"{cid} {pid} {successes}/4",flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group(required=True)
    for flag in ("--freeze","--check","--live"):
        mode.add_argument(flag,action="store_true")
    p.add_argument("--workers",type=int,choices=(1,2,3),default=3)
    args = p.parse_args()
    stories = load_cases()
    design = make_design(stories)
    freeze = HERE/"freeze.json"
    if args.freeze and not freeze.exists():
        with cache_lock(HERE/"freeze.lock"):
            if not freeze.exists():
                atomic_json(freeze,design)
    if freeze.is_file():
        if read(freeze) != design:
            raise ValueError("Files differ from frozen protocol, inputs or implementation")
    elif args.live:
        raise ValueError("Use --freeze before --live")
    out = HERE/"runs"/("live-"+digest(design)[:12])
    print(f"{out} -- {len(stories)} stories, {design['planned']} cells",flush=True)
    if not args.live:
        return
    ds_key = read_key("DEEPSEEK_API_KEY","DeepSeek")
    qwen_key = read_key("DASHSCOPE_API_KEY","Qwen")
    with cache_lock(out/"run.lock"):
        atomic_json(out/"design.json",design)
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            list(pool.map(lambda forks:run_forks(forks,out,ds_key,qwen_key),stories.values()))
        cells = [read(p) for p in (out/"cells").glob("*/*/*.json")]
        summary = {"planned":design["planned"],"recorded":len(cells),
                   "ok":sum(row["status"]=="ok" for row in cells),
                   "missing_writes":sorted(p.stem for p in (out/"missing").glob("*.json"))}
        atomic_json(out/"execution.json",summary)
        print(summary,flush=True)


if __name__ == "__main__":
    main()
